"""Read-only verification of an immutable QuantData paper snapshot."""

import argparse
import json
import math
import random
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

from .epl import digest, utc
from .multileague import POLICY, size_pick, verified_score
from .season_runner import encoded, score_prices
from .strategy import VALUE
from .support import frozen_support

PILOT = "epl-2627-early-v1"
V2 = "quantdata-early-quarter-kelly-v2"
AUDIT = "f139ac0c6c12263ec8df54e4395f0074e75ff45eea312b4c72cca1a1b6758c2f"


def snapshot(path, expected):
    data = json.loads(path.read_bytes())
    if (
        digest(encoded(data).encode()) != expected
        or data.get("usage_mode") != "paper"
        or data.get("schema") != "quantbet_dashboard_v1"
    ):
        raise ValueError("Unexpected paper snapshot or digest")
    return data


def verify_action(d):
    prices = score_prices(d["early"])
    probs = d["model_probs"]
    if d["policy"] not in (PILOT, V2, POLICY):
        raise ValueError("Unrecognized policy")
    if not all(math.isfinite(p) and p > 1 for p in prices):
        raise ValueError("Invalid market price")
    if probs is not None and (
        len(probs) != 3
        or any(not 0 <= p <= 1 for p in probs)
        or not math.isclose(sum(probs), 1, abs_tol=1e-6)
    ):
        raise ValueError("Invalid prediction")
    viable = [i for i in range(3) if probs and VALUE.accepts(probs[i], prices[i])]
    pick = max(viable, key=lambda i: prices[i] * probs[i], default=None)
    units = 0
    if pick is not None:
        units = (
            1
            if d["policy"] == PILOT
            else size_pick(d["staking"]["available_before"], probs[pick], prices[pick])[0]
        )
    decision = (
        "paper" if units else "insufficient_bankroll" if pick is not None else "threshold_pass"
    )
    if probs is None:
        if d["decision"] not in ("unknown_team", "unsupported_team", "no_form_history"):
            raise ValueError("Missing forecast without an abstention")
        decision = d["decision"]
    if (decision, pick if units else None, units) != (
        d["decision"],
        d["selection"],
        d["paper_units"],
    ):
        raise ValueError(f"Selector or stake mismatch for {d.get('fixture_id')}")


def long_price(rows, excluded):
    """One forward sample of whole UTC decision weeks, with equal fixture weight."""
    blocks = defaultdict(list)
    for d, y in rows:
        if d["policy"] != POLICY or d["fixture_id"] in excluded or d["model_probs"] is None:
            continue
        gaps = [
            (d["model_probs"][i] - (y == i)) ** 2 - (d["market_probs"][i] - (y == i)) ** 2
            for i, o in enumerate(score_prices(d["early"]))
            if o >= 3.5
        ]
        if gaps:
            blocks[utc(d["decision_at"]).isocalendar()[:2]].append(mean(gaps))
    n = sum(map(len, blocks.values()))
    info = dict(fixtures=n, weeks=len(blocks))
    if n < 100 or len(blocks) < 20:
        return dict(info, status="collecting")
    rng = random.Random(42)
    groups = list(blocks.values())
    sims = sorted(
        mean(x for week in rng.choices(groups, k=len(groups)) for x in week) for _ in range(2000)
    )
    return dict(
        info,
        status="exploratory",
        excess_brier=mean(x for week in groups for x in week),
        week_interval=[sims[49], sims[1949]],
    )


def comparison(rows):
    result = {}
    for key in ["model_probs", "market_probs", "shadow_probs", "poisson_probs", "blend"]:
        pairs = []
        for d, y in rows:
            if key == "blend":
                p = (
                    [
                        0.25 * a + 0.75 * b
                        for a, b in zip(d["model_probs"], d["market_probs"], strict=True)
                    ]
                    if d["model_probs"]
                    else None
                )
            else:
                p = d.get(key)
            if p is not None:
                pairs.append((p, y, d["market_probs"]))
        if not pairs:
            continue
        loss = [-math.log(p[y]) if p[y] else math.inf for p, y, _ in pairs]
        result[key] = dict(
            n=len(pairs),
            log_loss=mean(loss) if all(map(math.isfinite, loss)) else "infinite",
            brier=mean(sum((v - (i == y)) ** 2 for i, v in enumerate(p)) for p, y, _ in pairs),
            paired_market_loss=mean(-math.log(m[y]) for _, y, m in pairs),
            paired_market_brier=mean(
                sum((v - (i == y)) ** 2 for i, v in enumerate(m)) for _, y, m in pairs
            ),
        )
    return result


def audit(data, excluded):
    def key(r):
        return r["event_id"], r["policy"]

    def index(field):
        groups = defaultdict(list)
        for r in data[field]:
            if field != "evaluations" or r["kind"] == "regulation_result":
                groups[key(r)].append(r)
        return groups

    checks, proofs, results = map(index, ("settlement_checks", "settlement_proofs", "evaluations"))
    groups = defaultdict(list)
    counts = Counter()
    support = frozen_support()
    seen = set()
    settled = []
    pnl = flat = 0.0
    for entry in data["decisions"]:
        d = json.loads(entry["detail"])
        event, policy = k = key(entry)
        if (
            event in seen
            or (d["fixture_id"], d["policy"]) != k
            or entry["decided_at"] != d["decision_at"]
        ):
            raise ValueError("Duplicate or mismatched decision")
        seen.add(event)
        verify_action(d)
        counts["actions"] += 1
        counts["stakes"] += int(d["decision"] == "paper")
        status = (
            "missing"
            if any(t not in support for t in (d["home"], d["away"]))
            else (
                "zero"
                if any(support[t]["count"] == 0 for t in (d["home"], d["away"]))
                else "trained"
            )
        )
        counts[status] += 1
        if status == "zero" and d["model_probs"] is not None and policy == POLICY:
            raise ValueError("Unsupported team received a v3 primary forecast")
        if not (
            len(checks[k]) == len(proofs[k]) == len(results[k]) == 1
            and checks[k][0]["reason"] == "MATCHED"
            and checks[k][0]["review"] == 0
        ):
            counts["pending_or_review"] += 1
            continue
        result, proof = results[k][0], proofs[k][0]
        actual = verified_score(
            event, d, result["evidence_hash"], result["payload"], proof["detail"]
        )
        if not actual or result["evidence_hash"] != proof["result_hash"]:
            raise ValueError("Inconsistent settlement proof")
        counts["results"] += 1
        counts["clock_shifts"] += int(
            utc(json.loads(proof["detail"])["listed_kickoff"]) != utc(d["scheduled_kickoff"])
        )
        y = actual["outcome"]
        if d["selection"] is not None:
            counts["settled_picks"] += 1
            pnl += actual["pnl_units"]
            flat += actual["pnl_units"] / d["paper_units"]
        version = [
            d.get("league", "EPL"),
            policy,
            status,
            d["frozen_id"],
            d.get("learning", {}).get("active", 0),
            d.get("release_sha256"),
            d.get("challenger_manifest_sha256"),
            d.get("poisson_version"),
        ]
        groups[encoded(version)].append((d, y))
        settled.append((d, y))
    return dict(
        counts=counts,
        pnl_units=round(pnl, 8),
        flat_units=round(flat, 8),
        descriptive_all=comparison(settled),
        by_cohort={k: comparison(v) for k, v in groups.items()},
        long_price=long_price(settled, excluded),
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("baseline", type=Path, help="The pinned baseline snapshot")
    p.add_argument("--snapshot", type=Path)
    p.add_argument("--sha256")
    args = p.parse_args()
    baseline = snapshot(args.baseline, AUDIT)
    data = snapshot(args.snapshot, args.sha256) if args.snapshot else baseline
    result = audit(data, {v["event_id"] for v in baseline["decisions"]})
    print(json.dumps(result, sort_keys=True, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
