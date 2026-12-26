"""Fit an isolated EPL challenger, alongside a Poisson benchmark. Never overwrites v2."""

import hashlib
import json
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import torch

from .baselines import PoissonBaseline, outcome_probs_from_lambdas
from .epl import FEATURE_VERSION, digest, features, load_snapshot, utc
from .features import make_continuous
from .model import Mappings, SuperSoccerNet
from .support import training_support
from .train import evaluate, fit_temperature, set_seed

UNKNOWN = "<UNK>"


def poisson_probs(params, h, a):
    attack, defence = params["attack"], params["defence"]
    return outcome_probs_from_lambdas(
        math.exp(params["mu"] + params["home_adv"] + attack.get(h, 0) - defence.get(a, 0)),
        math.exp(params["mu"] + attack.get(a, 0) - defence.get(h, 0)),
    )


def fit(history, output, stop_from, cal_from, test_from):
    out = Path(output)
    if out.exists():
        raise FileExistsError("choose a new bundle path; trained bundles are immutable")
    snap, rows = load_snapshot(history)
    boundaries = [utc(s) for s in (stop_from, cal_from, test_from)]
    if not boundaries[0] < boundaries[1] < boundaries[2] <= utc(snap["known_at"]):
        raise ValueError("expected ordered train / early-stop / calibration / test cutoffs")
    samples = [[] for _ in range(4)]
    for k, h, a, hg, ag in rows:
        # Replay a fixed forecast horizon. Outcomes are eligible conservatively at kickoff+24h.
        decision = k - timedelta(hours=36)
        i = sum(decision >= b for b in boundaries)
        if i < 3 and k + timedelta(days=1) >= boundaries[i]:
            continue
        feat = features(rows, h, a, decision)
        if (
            feat["home_history"]
            and feat["away_history"]
            and k + timedelta(days=1) <= utc(snap["known_at"])
        ):
            samples[i].append((k, h, a, hg, ag, feat))
    if any(len(s) < 8 for s in samples):
        raise ValueError("insufficient eligible fixtures in at least one time window")
    torch.set_num_threads(1)
    set_seed()
    tr = samples[0]
    teams = {v: i for i, v in enumerate([UNKNOWN] + sorted({t for s in tr for t in s[1:3]}))}
    raw = np.array([s[5]["raw"] for s in tr], dtype=float)
    raw[:, 2:] = np.clip(raw[:, 2:], -4, 4)
    scale = raw.std(0)
    scale[scale == 0] = 1
    m = Mappings(teams, {39: 0}, raw.mean(0), scale)

    m.support = training_support(
        (dict(home_team=h, away_team=a, date=k) for k, h, a, *_ in tr), teams
    )

    def pack(ss):
        cats = torch.tensor([[teams.get(h, 0), teams.get(a, 0)] for _, h, a, *_ in ss])
        seq = torch.tensor([s[5]["seq"] for s in ss], dtype=torch.float)
        cont = torch.from_numpy(
            np.array([make_continuous(*s[5]["raw"], m.scaler_mean, scale) for s in ss])
        )
        y = torch.tensor([0 if hg > ag else 2 if ag > hg else 1 for _, _, _, hg, ag, _ in ss])
        return cats, seq, cont, y

    datasets = [pack(s) for s in samples]
    net = SuperSoccerNet(len(teams), 1)
    opt = torch.optim.Adam(net.parameters(), lr=0.0005, weight_decay=1e-5)

    def forward(data, ix=None, mask=False):
        cats, seq, cont, y = data
        if ix is not None:
            cats, seq, cont, y = (v[ix] for v in data)
        if mask:
            cats = cats.masked_fill(torch.rand(cats.shape) < 0.08, 0)
        logits = net(cats[:, 0], cats[:, 1], torch.zeros(len(cats), dtype=torch.long), seq, cont)
        return logits, y

    best = float("inf")
    for epoch in range(120):
        net.train()
        for idx in torch.randperm(len(tr)).split(96):
            if len(idx) < 2:
                continue
            loss = torch.nn.functional.cross_entropy(*forward(datasets[0], idx, True))
            opt.zero_grad()
            loss.backward()
            opt.step()
        net.eval()
        with torch.no_grad():
            val = float(torch.nn.functional.cross_entropy(*forward(datasets[1])))
        if val < best - 1e-4:
            best, chosen, state = (
                val,
                epoch,
                {k: v.detach().clone() for k, v in net.state_dict().items()},
            )
        if epoch - chosen >= 12:
            break
    net.load_state_dict(state)
    with torch.no_grad():
        z, y = forward(datasets[2])
        tz, ty = forward(datasets[3])
    if len(y.unique()) != 3:
        raise ValueError("calibration slice lacks an outcome")
    m.temperature = fit_temperature(z, y)
    if not math.isfinite(m.temperature) or m.temperature <= 0:
        raise ValueError("invalid temperature")
    p = PoissonBaseline(sorted(set(teams) - {UNKNOWN}))
    p.fit(
        pd.DataFrame(
            [s[:5] for s in tr],
            columns=["date", "home_team", "away_team", "home_goals", "away_goals"],
        )
    )
    params = {
        "fit": "regularized-poisson-v2",
        "support": m.support,
        "mu": p.mu.item(),
        "home_adv": p.home_adv.item(),
        "attack": {t: p.attack[i].item() for t, i in p.team_idx.items()},
        "defence": {t: p.defence[i].item() for t, i in p.team_idx.items()},
    }
    pp = np.array([poisson_probs(params, s[1], s[2]) for s in samples[3]])
    out.mkdir(parents=True)
    torch.save(state, out / "weights.pth")
    m.save(out / "mappings.json")
    (out / "poisson.json").write_text(json.dumps(params, sort_keys=True))
    metrics = {
        "raw": evaluate(tz, ty),
        "calibrated": evaluate(tz, ty, m.temperature),
        "poisson": evaluate(torch.tensor(np.log(np.clip(pp, 1e-15, 1))), ty),
    }
    report = {
        "scope": "EPL 90-minute 1X2, shadow only",
        "created_at": datetime.now(UTC).isoformat(),
        "feature_version": FEATURE_VERSION,
        "training_seed": 42,
        "best_epoch": chosen + 1,
        "window_cutoffs": [b.isoformat() for b in boundaries],
        "windows": [
            {
                "n": len(s),
                "first_kickoff": s[0][0].isoformat(),
                "last_kickoff": s[-1][0].isoformat(),
            }
            for s in samples
        ],
        "temperature": m.temperature,
        "holdout": metrics,
        "history_sha256": digest(Path(history).read_bytes()),
        "original_results_sha256": snap["source_sha256"],
        "files": {
            name: hashlib.sha256((out / name).read_bytes()).hexdigest()
            for name in ("weights.pth", "mappings.json", "poisson.json")
        },
    }
    (out / "manifest.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return report
