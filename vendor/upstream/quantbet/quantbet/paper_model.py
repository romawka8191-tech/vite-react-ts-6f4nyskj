"""CPU-only paper inference. Standard library only; no PyTorch install on the VM."""

import gzip
import json
import math
from pathlib import Path

from .epl import digest
from .support import FROZEN, MAPPING, WEIGHTS, frozen_support

CONTRACT = {
    "version": 1,
    "sequence": [5, 4],
    "hidden": 16,
    "gates": "ifgo",
    "continuous": [
        "home_points",
        "away_points",
        "home_mean_gd",
        "away_mean_gd",
        "home_importance",
        "away_importance",
    ],
    "importance": 0.5,
    "gd_clip": 4,
    "outcomes": ["home", "draw", "away"],
}


def export_runtime(weights, mappings, dest):
    import torch  # export on the training host only

    raw = Path(weights).read_bytes()
    maps = Path(mappings).read_bytes()
    net = torch.load(weights, map_location="cpu", weights_only=True)
    payload = {
        "schema": 2,
        "contract": CONTRACT,
        "weights_sha256": digest(raw),
        "mappings_sha256": digest(maps),
        "maps": json.loads(maps),
        "weights": {k: v.tolist() for k, v in net.items() if not k.endswith("num_batches_tracked")},
    }
    dest = Path(dest)
    dest.write_bytes(
        gzip.compress(
            json.dumps(payload, separators=(",", ":"), allow_nan=False).encode(),
            mtime=0,
        )
    )


def linear(x, w, b):
    return [
        sum(a * v for a, v in zip(row, x, strict=True)) + bias
        for row, bias in zip(w, b, strict=True)
    ]


def sigmoid(x):
    return 1 / (1 + math.exp(-max(-500, min(500, x))))


class Runtime:
    def __init__(self, path):
        raw = Path(path).read_bytes()
        p = json.loads(gzip.decompress(raw))
        if p["schema"] not in (1, 2) or (p["schema"] == 2 and p.get("contract") != CONTRACT):
            raise ValueError("unknown runtime")
        self.contract = p.get("contract", CONTRACT)
        self.version = digest(raw)
        self.m, self.w = p["maps"], p["weights"]
        legacy = (p["weights_sha256"], p["mappings_sha256"]) == (WEIGHTS, MAPPING)
        self.support = (
            frozen_support() if self.version == FROZEN or legacy else self.m.get("support")
        )
        if self.m.get("variant", "full") != "full":
            raise ValueError("Ablation models are offline diagnostics")
        if (
            len(self.w["lstm.weight_ih_l0"]) != 64
            or len(self.w["lstm.weight_hh_l0"][0]) != 16
            or not math.isfinite(self.m["temperature"])
            or self.m["temperature"] <= 0
        ):
            raise ValueError("Incompatible inference parameters")
        self.origin = {k: p[k] for k in ("weights_sha256", "mappings_sha256")}

    def predict(self, home, away, feature, league_id="39"):
        if (
            len(feature["seq"]) != 5
            or any(len(step) != 4 for step in feature["seq"])
            or len(feature["raw"]) != 4
        ):
            raise ValueError("Invalid feature shape")
        m, w = self.m, self.w
        teams = m["teams"]
        if (
            self.support is not None
            and "<UNK>" not in teams
            and any(self.support.get(t, {}).get("count", 0) == 0 for t in (home, away))
        ):
            return None
        idx = [teams.get(t, teams.get("<UNK>")) for t in (home, away)]
        if None in idx:
            return None
        hidden = [0.0] * 16
        cell = [0.0] * 16
        for step in feature["seq"]:
            ih = linear(step, w["lstm.weight_ih_l0"], w["lstm.bias_ih_l0"])
            hh = linear(hidden, w["lstm.weight_hh_l0"], w["lstm.bias_hh_l0"])
            gates = [a + b for a, b in zip(ih, hh, strict=True)]
            cell = [
                sigmoid(gates[16 + j]) * cell[j] + sigmoid(gates[j]) * math.tanh(gates[32 + j])
                for j in range(16)
            ]
            hidden = [sigmoid(gates[48 + j]) * math.tanh(cell[j]) for j in range(16)]
        raw = feature["raw"][:]
        raw[2:] = [max(-4, min(4, v)) for v in raw[2:]]
        cont = [
            (x - u) / s for x, u, s in zip(raw, m["scaler_mean"], m["scaler_scale"], strict=True)
        ] + [0.5, 0.5]
        x = (
            w["team_embed.weight"][idx[0]]
            + w["team_embed.weight"][idx[1]]
            + w["league_embed.weight"][m["leagues"][league_id]]
            + hidden
            + cont
        )
        for layer, bn in [(0, 1), (4, 5)]:
            layer_key, b = "fc_layers." + str(layer), "fc_layers." + str(bn)
            x = linear(x, w[layer_key + ".weight"], w[layer_key + ".bias"])
            x = [
                max(0.0, (v - u) / math.sqrt(var + 1e-5) * g + c)
                for v, u, var, g, c in zip(
                    x,
                    w[b + ".running_mean"],
                    w[b + ".running_var"],
                    w[b + ".weight"],
                    w[b + ".bias"],
                    strict=True,
                )
            ]
        logits = linear(x, w["fc_layers.8.weight"], w["fc_layers.8.bias"])
        ex = [math.exp((v - max(logits)) / m["temperature"]) for v in logits]
        return [v / sum(ex) for v in ex]


def poisson(params, h, a):
    at, de = params["attack"], params["defence"]
    # Legacy MLE can diverge on zero counts. Pool both effects for that club
    # when either would multiply a scoring rate by over an order of magnitude.
    if not params.get("fit"):
        sparse = pooled_clubs(params)
        at = {k: v for k, v in at.items() if k not in sparse}
        de = {k: v for k, v in de.items() if k not in sparse}
    rates = (
        math.exp(params["mu"] + params["home_adv"] + at.get(h, 0) - de.get(a, 0)),
        math.exp(params["mu"] + at.get(a, 0) - de.get(h, 0)),
    )
    # Common exp(-lambda) factors cancel on normalization of the 0..10 grid.
    home_grid, away_grid = ([v**i / math.factorial(i) for i in range(11)] for v in rates)
    ans = [0.0, 0.0, 0.0]
    for i, p in enumerate(home_grid):
        for j, q in enumerate(away_grid):
            ans[0 if i > j else 1 if i == j else 2] += p * q
    return [v / sum(ans) for v in ans]


def pooled_clubs(params):
    if params.get("fit"):
        return []
    return sorted(
        {
            name
            for effect in ("attack", "defence")
            for name, v in params[effect].items()
            if abs(v) > math.log(10)
        }
    )
