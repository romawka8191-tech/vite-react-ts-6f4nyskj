#!/usr/bin/env python3
"""Evaluate immutable prospective QBA forecasts from exported JSONL ledgers.

Inputs are separate append-only files: forecasts, odds snapshots, settlements.
Pending forecasts are never included in score or ROI denominators.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

WEIGHT_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
FROZEN_BASELINE_WEIGHTS_SHA256 = "7793f1ff115925238d5c97aaf5d8adb08491ba0af84582a5133649f280e17cf2"
DEFAULT_COMMISSION_PCT = 2.0
DEFAULT_SLIPPAGE_BPS = 50
DEFAULT_BOOTSTRAPS = 2000
DEFAULT_SEED = 18473
OUTCOMES = ("home", "draw", "away")


def parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not re.search(r"(?:Z|[+-]\d{2}:?\d{2})$", value.strip(), re.I):
        return None
    try:
        result = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if result.tzinfo is None:
            return None
        return result.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    rows = []
    with Path(path).open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSONL at {path}:{line_number}: {exc}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"Expected JSON object at {path}:{line_number}")
            rows.append(row)
    return rows


def _forecast_key(row: dict[str, Any]) -> tuple[str, str]:
    return str(row.get("canonicalEventId") or ""), str(row.get("modelVersion") or "")


def _cluster_key(row: dict[str, Any]) -> str:
    kickoff = parse_time(row["kickoffUtc"])
    competition = str(row.get("competition") or row.get("sportKey") or "unknown").strip().lower()
    return f"{competition}|{kickoff.date().isoformat()}"


def _valid_probability_vector(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    probs = [value.get(k) for k in OUTCOMES]
    return all(isinstance(p, (int, float)) and math.isfinite(p) and 0 <= p <= 1 for p in probs) and abs(sum(probs) - 1) <= 1e-8


def _interval(samples: list[float]) -> dict[str, Any] | None:
    if len(samples) < 2:
        return None
    values = sorted(samples)
    low_i = max(0, min(len(values) - 1, math.floor(0.025 * (len(values) - 1))))
    high_i = max(0, min(len(values) - 1, math.floor(0.975 * (len(values) - 1))))
    return {"low": values[low_i], "high": values[high_i]}


def cluster_bootstrap(rows: list[dict[str, Any]], metric: str, iterations: int = DEFAULT_BOOTSTRAPS, seed: int = DEFAULT_SEED) -> dict[str, Any]:
    clusters: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        clusters[row["cluster"]].append(row)
    keys = sorted(clusters)
    if len(keys) < 2:
        return {"low": None, "high": None, "clusters": len(keys), "samples": 0,
                "reason": "fewer_than_two_competition_utc_day_clusters", "method": "cluster_percentile_bootstrap"}

    rng = random.Random(seed)
    values = []
    for _ in range(iterations):
        sample = []
        for _ in keys:
            sample.extend(clusters[keys[rng.randrange(len(keys))]])
        if metric == "roi":
            stake = sum(x["stake"] for x in sample)
            total = sum(x["pnl"] for x in sample)
            if stake:
                values.append(total / stake)
        elif metric == "brier":
            values.append(sum(x["brier"] for x in sample) / len(sample))
        elif metric == "log_loss":
            values.append(sum(x["log_loss"] for x in sample) / len(sample))
        else:
            raise ValueError(f"Unsupported bootstrap metric: {metric}")
    interval = _interval(values)
    return {**(interval or {"low": None, "high": None}), "clusters": len(keys),
            "samples": len(values), "iterations": iterations, "method": "competition_x_utc_game_day_cluster_percentile_bootstrap", "seed": seed}


def evaluate_forecast_ledgers(
    forecasts: list[dict[str, Any]],
    odds_snapshots: list[dict[str, Any]],
    settlements: list[dict[str, Any]],
    commission_pct: float = DEFAULT_COMMISSION_PCT,
    slippage_bps: int = DEFAULT_SLIPPAGE_BPS,
    bootstrap_iterations: int = DEFAULT_BOOTSTRAPS,
    seed: int = DEFAULT_SEED,
) -> dict[str, Any]:
    if not 0 <= commission_pct <= 20 or not 0 <= slippage_bps <= 500:
        raise ValueError("Invalid cost settings")
    forecasts_by_key = {}
    invalid_forecasts = 0
    for row in forecasts:
        if row.get("recordType") != "independent_model_forecast" or row.get("status") != "published" or row.get("immutable") is not True:
            invalid_forecasts += 1
            continue
        event_id, model_version = _forecast_key(row)
        kickoff, published = parse_time(row.get("kickoffUtc")), parse_time(row.get("publishedAt"))
        weights_sha = str(row.get("weightsSha256") or "")
        feature_sha = str(row.get("featureSnapshotSha256") or "")
        if not event_id or not model_version or kickoff is None or published is None or published >= kickoff or not _valid_probability_vector(row.get("probabilities")) or not WEIGHT_SHA256_RE.fullmatch(weights_sha) or not WEIGHT_SHA256_RE.fullmatch(feature_sha):
            invalid_forecasts += 1
            continue
        if (event_id, model_version) in forecasts_by_key:
            raise ValueError(f"Duplicate immutable forecast for {event_id} / {model_version}")
        forecasts_by_key[(event_id, model_version)] = row

    settlements_by_key = {}
    for row in settlements:
        if row.get("recordType") != "forecast_settlement" or row.get("verified") is not True or row.get("outcome") not in OUTCOMES:
            continue
        key = _forecast_key(row)
        if key in settlements_by_key:
            raise ValueError(f"Duplicate settlement for {key[0]} / {key[1]}")
        settled_at, kickoff = parse_time(row.get("settledAt")), parse_time(row.get("kickoffUtc"))
        score = row.get("finalScore") or {}
        if settled_at is None or kickoff is None or settled_at < kickoff or not all(isinstance(score.get(k), int) and score.get(k) >= 0 for k in ("home", "away")):
            continue
        actual = "home" if score["home"] > score["away"] else "away" if score["home"] < score["away"] else "draw"
        if actual != row.get("outcome"):
            raise ValueError(f"Settlement outcome / score mismatch for {key[0]}")
        settlements_by_key[key] = row

    quotes_by_event_outcome: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    invalid_quotes = 0
    for row in odds_snapshots:
        if row.get("recordType") != "odds_snapshot" or not row.get("canonicalEventId") or row.get("selection") not in OUTCOMES:
            invalid_quotes += 1
            continue
        capture, updated, kickoff = (parse_time(row.get(k)) for k in ("capturedAt", "quoteUpdatedAt", "kickoffUtc"))
        odds = row.get("decimalOdds")
        if capture is None or updated is None or kickoff is None or not isinstance(odds, (int, float)) or not math.isfinite(odds) or odds <= 1 or capture >= kickoff or updated > capture or (capture - updated).total_seconds() > 20 * 60:
            invalid_quotes += 1
            continue
        quotes_by_event_outcome[(str(row["canonicalEventId"]), str(row["selection"]))].append(row)

    scored = []
    roi_rows = []
    pending = 0
    missing_prices = 0
    matched_settlements = 0
    model_groups: dict[tuple[str, str], dict[str, Any]] = {}
    for forecast in forecasts_by_key.values():
        group_key = (str(forecast["modelVersion"]), str(forecast["weightsSha256"]))
        group = model_groups.setdefault(group_key, {
            "forecastRecords": 0, "settled": [], "roiRows": [],
            "pendingForecasts": 0, "missingPrices": 0,
        })
        group["forecastRecords"] += 1

    for key, forecast in forecasts_by_key.items():
        group_key = (str(forecast["modelVersion"]), str(forecast["weightsSha256"]))
        group = model_groups[group_key]
        settlement = settlements_by_key.get(key)
        if settlement is None:
            pending += 1
            group["pendingForecasts"] += 1
            continue
        matched_settlements += 1
        actual = settlement["outcome"]
        probs = forecast["probabilities"]
        brier = sum((probs[outcome] - (1.0 if outcome == actual else 0.0)) ** 2 for outcome in OUTCOMES)
        log_loss = -math.log(max(1e-15, min(1.0, probs[actual])))
        base = {
            "cluster": _cluster_key(forecast), "brier": brier, "log_loss": log_loss,
            "modelVersion": group_key[0], "weightsSha256": group_key[1],
        }
        scored.append(base)
        group["settled"].append(base)

        chosen = max(OUTCOMES, key=lambda outcome: probs[outcome])
        published = parse_time(forecast["publishedAt"])
        eligible_prices = [
            q for q in quotes_by_event_outcome.get((key[0], chosen), [])
            if parse_time(q["capturedAt"]) <= published and parse_time(q["quoteUpdatedAt"]) <= published
            and (published - parse_time(q["quoteUpdatedAt"])).total_seconds() <= 20 * 60
            and parse_time(q["kickoffUtc"]) == parse_time(forecast["kickoffUtc"])
        ]
        if not eligible_prices:
            missing_prices += 1
            group["missingPrices"] += 1
            continue
        best = max(eligible_prices, key=lambda q: float(q["decimalOdds"]))
        effective_odds = float(best["decimalOdds"]) * (1.0 - slippage_bps / 10000.0)
        if effective_odds <= 1:
            missing_prices += 1
            group["missingPrices"] += 1
            continue
        stake = 1.0
        won = chosen == actual
        gross = stake * (effective_odds - 1.0) if won else -stake
        pnl = gross * (1.0 - commission_pct / 100.0) if won else gross
        roi_row = {**base, "stake": stake, "pnl": pnl, "odds": float(best["decimalOdds"]), "chosen": chosen, "won": won}
        roi_rows.append(roi_row)
        group["roiRows"].append(roi_row)

    total_stake = sum(row["stake"] for row in roi_rows)
    total_pnl = sum(row["pnl"] for row in roi_rows)
    model_results = []
    for (model_version, weights_sha), group in sorted(model_groups.items()):
        group_scored = group["settled"]
        group_roi = group["roiRows"]
        group_stake = sum(row["stake"] for row in group_roi)
        group_pnl = sum(row["pnl"] for row in group_roi)
        model_results.append({
            "modelVersion": model_version,
            "weightsSha256": weights_sha,
            "isFrozenBaseline": weights_sha == FROZEN_BASELINE_WEIGHTS_SHA256,
            "forecastRecords": group["forecastRecords"],
            "settledForecasts": len(group_scored),
            "pendingForecasts": group["pendingForecasts"],
            "brier": sum(row["brier"] for row in group_scored) / len(group_scored) if group_scored else None,
            "logLoss": sum(row["log_loss"] for row in group_scored) / len(group_scored) if group_scored else None,
            "brierClusterBootstrap95": cluster_bootstrap(group_scored, "brier", bootstrap_iterations, seed) if group_scored else None,
            "logLossClusterBootstrap95": cluster_bootstrap(group_scored, "log_loss", bootstrap_iterations, seed) if group_scored else None,
            "roi": group_pnl / group_stake if group_stake else None,
            "roiBets": len(group_roi),
            "roiMissingVerifiedPreKickoffPrices": group["missingPrices"],
            "roiClusterBootstrap95": cluster_bootstrap(group_roi, "roi", bootstrap_iterations, seed) if group_roi else None,
        })
    return {
        "status": "evaluated" if scored else "waiting_for_settled_forecasts",
        "modelVersions": sorted({key[1] for key in forecasts_by_key}),
        "weightsSha256": sorted({str(row["weightsSha256"]) for row in forecasts_by_key.values()}),
        "frozenBaselineWeightsSha256": FROZEN_BASELINE_WEIGHTS_SHA256,
        "modelResults": model_results,
        "pooledAcrossModelVersions": len(model_groups) > 1,
        "forecastRecords": len(forecasts),
        "validProspectiveForecasts": len(forecasts_by_key),
        "invalidForecastRecords": invalid_forecasts,
        "settledForecasts": len(scored),
        "pendingForecasts": pending,
        "unmatchedVerifiedSettlements": max(0, len(settlements_by_key) - matched_settlements),
        "brier": sum(row["brier"] for row in scored) / len(scored) if scored else None,
        "logLoss": sum(row["log_loss"] for row in scored) / len(scored) if scored else None,
        "brierClusterBootstrap95": cluster_bootstrap(scored, "brier", bootstrap_iterations, seed) if scored else None,
        "logLossClusterBootstrap95": cluster_bootstrap(scored, "log_loss", bootstrap_iterations, seed) if scored else None,
        "roi": total_pnl / total_stake if total_stake else None,
        "roiBets": len(roi_rows),
        "roiProfitUnits": total_pnl if roi_rows else None,
        "roiStakedUnits": total_stake if roi_rows else None,
        "roiMissingVerifiedPreKickoffPrices": missing_prices,
        "roiClusterBootstrap95": cluster_bootstrap(roi_rows, "roi", bootstrap_iterations, seed) if roi_rows else None,
        "invalidOddsSnapshots": invalid_quotes,
        "costs": {"commissionPctOnPositiveWinnings": commission_pct, "slippageBps": slippage_bps, "stakeUnitsPerForecast": 1.0},
        "roiPolicy": "One fixed 1-unit paper selection per settled forecast: highest model probability; use best bookmaker decimal price captured no later than forecast publication; 50 bps slippage haircut and 2% commission on positive winnings.",
        "clusterPolicy": "competition x UTC kickoff day; bootstrap resamples complete clusters, not individual matches",
        "bootstrapIterations": bootstrap_iterations,
        "paperOnly": True,
        "realMoneyExecution": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--forecasts", required=True, help="Forecast ledger JSONL")
    parser.add_argument("--odds", required=True, help="Separate odds snapshots JSONL")
    parser.add_argument("--settlements", required=True, help="Settlement ledger JSONL")
    parser.add_argument("--out", required=True, help="Output JSON report")
    args = parser.parse_args()
    report = evaluate_forecast_ledgers(read_jsonl(args.forecasts), read_jsonl(args.odds), read_jsonl(args.settlements))
    Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "settled": report["settledForecasts"], "pending": report["pendingForecasts"], "brier": report["brier"], "logLoss": report["logLoss"], "roi": report["roi"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
