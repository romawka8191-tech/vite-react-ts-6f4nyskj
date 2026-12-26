"""Rebuild a versioned local comparison. Run from the repository root as a module."""

import argparse
import hashlib
import json
import random
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

import torch

from quantbet.backtest import run_backtest
from quantbet.baselines import run_baseline
from quantbet.config import HISTORICAL_ODDS_JSON, HISTORY_FILE, TRAINING_CSV
from quantbet.report import calibration_buckets, ledger_stats
from quantbet.train import SEED, train


def history_stats(rows):
    settled = [r for r in rows if r["status"] in ("won", "lost")]
    grouped = defaultdict(list)
    for r in settled:
        grouped[r["timestamp"][:10]].append(r)
    rng = random.Random(SEED)
    blocks = list(grouped.values())
    if not blocks:
        return {"settled": 0}
    roi = sorted(
        ledger_stats([r for b in rng.choices(blocks, k=len(blocks)) for r in b])["roi"]
        for _ in range(2000)
    )
    return dict(
        ledger_stats(rows),
        log_dates=len(blocks),
        log_day_bootstrap_95=[roi[49], roi[1949]],
        team_pair_log_day_groups=len(
            {(r["home_id"], r["away_id"], r["timestamp"][:10]) for r in settled}
        ),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    dest = parser.parse_args().output
    if dest.exists():
        raise FileExistsError(dest)
    torch.set_num_threads(1)
    results = {
        "seed": SEED,
        "torch": str(torch.__version__),
        "sha256": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (TRAINING_CSV, HISTORICAL_ODDS_JSON, HISTORY_FILE)
        },
    }
    with TemporaryDirectory() as temp:
        for variant in ["full", "no_sequence", "form_only"]:
            maps = Path(temp) / (variant + ".json")
            results[variant] = train(TRAINING_CSV, Path(temp) / (variant + ".pth"), maps, variant)
            results["windows"] = json.loads(maps.read_bytes())["windows"]
    results["poisson"] = run_baseline()
    results["odds"] = run_backtest(plot=False)
    history = json.loads(HISTORY_FILE.read_bytes())
    results["ledger"] = {
        "total": history_stats(history),
        "1x2": history_stats([r for r in history if "DNB" not in r["bet_placed"]]),
        "dnb": history_stats([r for r in history if "DNB" in r["bet_placed"]]),
        "calibration_1x2": calibration_buckets(history),
    }
    with dest.open("x") as out:
        json.dump(results, out, sort_keys=True, allow_nan=False, indent=2)
        out.write("\n")


if __name__ == "__main__":
    main()
