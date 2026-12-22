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
