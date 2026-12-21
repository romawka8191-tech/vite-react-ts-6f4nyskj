#!/usr/bin/env python3
"""Research-only calibration audit for Live2Sport's CC BY 4.0 multi-sport dataset.

This module deliberately does not calculate betting ROI: the source publishes
closing consensus odds without per-quote timestamps or complete market settlement
rules. It measures the calibration of the published market probabilities only.
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import json
import math
import os
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

DATASET_URL = (
    "https://huggingface.co/datasets/live2sport/global_sports_matches_2026/"
    "resolve/ee2dd5c/tvevents_global_sports_matches_2026.csv.gz"
)
DATASET_CARD = "https://huggingface.co/datasets/live2sport/global_sports_matches_2026"
PUBLISHER = "TVEvents.org / Live2Sport.com"
LICENSE = "CC BY 4.0"
ATTRIBUTION_URL = "https://tvevents.org/sports-api.php"
USER_AGENT = "Quantum-Betting-Analytics-Python-Runner/1.0"
DATASET_REVISION = "ee2dd5c"
EXPECTED_SHA256 = "321e44ea3a987077faec981469f5aac6982330d237449a78272bb1b95c6b50db"
PUBLISHER_DECLARED_ROWS = 331_831
PUBLISHER_DECLARED_SPORTS = 26
PUBLISHER_DECLARED_COMPETITIONS = 2_559
MAX_BYTES = 100 * 1024 * 1024


def _number(value):
    try:
        if value is None or str(value).strip() == "":
            return None
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def _parse_kickoff(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return None
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _outcome_from_scores(home, away):
    if home is None or away is None:
        return None
    if home > away:
        return "H"
    if home < away:
        return "A"
    return "D"


def _metric(rows):
    if not rows:
        return {"matches": 0, "favoriteAccuracy": None, "logLoss": None, "brierScore": None}
    correct = 0
    logloss = 0.0
    brier = 0.0
    for row in rows:
        probs = row["probabilities"]
        actual = row["outcome"]
        keys = ("H", "D", "A") if "D" in probs else ("H", "A")
        favorite = max(keys, key=lambda key: probs[key])
        correct += int(favorite == actual)
        logloss -= math.log(max(1e-12, probs[actual]))
        brier += sum((probs.get(key, 0.0) - (1.0 if key == actual else 0.0)) ** 2 for key in keys)
    n = len(rows)
    return {
        "matches": n,
        "marketFavoriteCorrect": correct,
        "favoriteAccuracy": correct / n,
        "logLoss": logloss / n,
        "brierScore": brier / n,
    }


def audit_rows(rows):
    seen = set()
    rejected = Counter()
    by_sport = defaultdict(list)
    league_counts = Counter()
    source_sport_counts = Counter()
    source_competitions = set()
    accepted = 0

    for row in rows:
        raw_sport = str(row.get("sport", "")).strip().lower()
        raw_league = str(row.get("league", "")).strip()
        if raw_sport:
            source_sport_counts[raw_sport] += 1
        if raw_sport and raw_league:
            source_competitions.add((raw_sport, raw_league))

        match_id = str(row.get("match_id", "")).strip()
        if not match_id:
            rejected["missing_match_id"] += 1
            continue
        if match_id in seen:
            rejected["duplicate_match_id"] += 1
            continue
        seen.add(match_id)

        kickoff = _parse_kickoff(row.get("kickoff_utc"))
        if kickoff is None:
            rejected["invalid_kickoff"] += 1
            continue

        outcome = str(row.get("outcome", "")).strip().upper()
        if outcome not in ("H", "D", "A"):
            rejected["missing_or_invalid_outcome"] += 1
            continue

        home_score = _number(row.get("home_score"))
        away_score = _number(row.get("away_score"))
        score_outcome = _outcome_from_scores(home_score, away_score)
        if score_outcome is not None and score_outcome != outcome:
            rejected["score_outcome_mismatch"] += 1
            continue

        raw = {
            "H": _number(row.get("implied_prob_home_pct")),
            "D": _number(row.get("implied_prob_draw_pct")),
            "A": _number(row.get("implied_prob_away_pct")),
        }
        has_draw = raw["D"] is not None
        keys = ("H", "D", "A") if has_draw else ("H", "A")
        if any(raw[key] is None or raw[key] <= 0 or raw[key] >= 100 for key in keys):
            rejected["missing_or_invalid_probability"] += 1
            continue
        total = sum(raw[key] for key in keys)
        if abs(total - 100.0) > 1.5:
            rejected["probability_sum_out_of_range"] += 1
            continue
        probabilities = {key: raw[key] / total for key in keys}
        if outcome not in probabilities:
            rejected["outcome_not_in_market_structure"] += 1
            continue

        sport = str(row.get("sport", "")).strip().lower()
        league = str(row.get("league", "")).strip()
        if not sport or not league:
            rejected["missing_sport_or_league"] += 1
            continue

        by_sport[sport].append({
            "kickoff": kickoff,
            "outcome": outcome,
            "probabilities": probabilities,
            "league": league,
        })
        league_counts[(sport, league)] += 1
        accepted += 1

    return by_sport, {
        "sourceRows": len(rows),
        "eligibleRows": accepted,
        "uniqueMatchIds": len(seen),
        "rejectedRows": dict(sorted(rejected.items())),
        "sports": len(source_sport_counts),
        "competitions": len(source_competitions),
        "sourceSports": len(source_sport_counts),
        "sourceCompetitions": len(source_competitions),
        "eligibleSports": len(by_sport),
        "eligibleCompetitions": len(league_counts),
        "sportCounts": dict(sorted(source_sport_counts.items())),
        "eligibleSportCounts": {key: len(value) for key, value in sorted(by_sport.items())},
        "sportsWithoutEligibleMarkets": sorted(set(source_sport_counts) - set(by_sport)),
    }


def evaluate(by_sport):
    sports = {}
    all_train = []
    all_test = []
    for sport, items in sorted(by_sport.items()):
        items.sort(key=lambda x: x["kickoff"])
        if len(items) < 20:
            sports[sport] = {
                "status": "insufficient_sample",
                "matches": len(items),
                "train": None,
                "test": None,
            }
            continue
        split_index = int(len(items) * 0.70)
        split_index = max(1, min(len(items) - 1, split_index))
        cutoff = items[split_index]["kickoff"]
        # Keep all simultaneous kickoffs on the same side of the chronological split.
        train = [x for x in items if x["kickoff"] < cutoff]
        test = [x for x in items if x["kickoff"] >= cutoff]
        all_train.extend(train)
        all_test.extend(test)
        sports[sport] = {
            "status": "evaluated",
            "matches": len(items),
            "train": _metric(train),
            "test": _metric(test),
            "testCutoff": cutoff.isoformat(),
            "competitions": len({x["league"] for x in items}),
        }

    return {
        "sports": sports,
        "overall": {"train": _metric(all_train), "test": _metric(all_test)},
        "method": (
            "Per-sport chronological 70/30 split by kickoff; market favorite is the "
            "highest vig-normalized published implied probability. Log Loss and "
            "multiclass Brier score evaluate the published market probabilities."
        ),
    }


def run(cache_path=None):
    path = Path(cache_path or os.environ.get(
        "QBA_MULTISPORT_CACHE", "/tmp/qba-multisport-2026.csv.gz"
    ))
    path.parent.mkdir(parents=True, exist_ok=True)
    headers = {}
    if not path.exists() or path.stat().st_size == 0:
        request = Request(DATASET_URL, headers={"User-Agent": USER_AGENT})
        with urlopen(request, timeout=180) as response:
            headers = {
                "etag": response.headers.get("ETag"),
                "lastModified": response.headers.get("Last-Modified"),
                "contentLength": response.headers.get("Content-Length"),
            }
            length = _number(headers["contentLength"])
            if length is not None and length > MAX_BYTES:
                raise ValueError("Dataset exceeds the 100 MB safety limit.")
            tmp = path.with_suffix(path.suffix + ".part")
            digest = hashlib.sha256()
            total = 0
            with tmp.open("wb") as output:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_BYTES:
                        raise ValueError("Dataset exceeds the 100 MB safety limit.")
                    digest.update(chunk)
                    output.write(chunk)
            tmp.replace(path)
            file_sha256 = digest.hexdigest()
    else:
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        file_sha256 = digest.hexdigest()

    if "file_sha256" not in locals():
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        file_sha256 = digest.hexdigest()

    checksum_verified = file_sha256.lower() == EXPECTED_SHA256
    if not checksum_verified:
        raise ValueError(
            "Dataset SHA-256 mismatch: expected pinned Live2Sport file "
            + EXPECTED_SHA256 + ", received " + file_sha256
        )

    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        required = {
            "match_id", "kickoff_utc", "sport", "league", "outcome",
            "implied_prob_home_pct", "implied_prob_draw_pct", "implied_prob_away_pct",
            "home_score", "away_score",
        }
        missing = sorted(required - set(reader.fieldnames or []))
        if missing:
            raise ValueError("Dataset schema missing required fields: " + ", ".join(missing))
        rows = list(reader)

    by_sport, audit = audit_rows(rows)
    results = evaluate(by_sport)
    return {
        "status": "evaluated",
        "publisher": PUBLISHER,
        "license": LICENSE,
        "attribution": PUBLISHER + " — " + ATTRIBUTION_URL,
        "datasetUrl": DATASET_CARD,
        "dataFileUrl": DATASET_URL,
        "datasetRevision": DATASET_REVISION,
        "expectedFileSha256": EXPECTED_SHA256,
        "sourceChecksumVerified": checksum_verified,
        "publisherDeclaredMatches": PUBLISHER_DECLARED_ROWS,
        "publisherDeclaredSports": PUBLISHER_DECLARED_SPORTS,
        "publisherDeclaredCompetitions": PUBLISHER_DECLARED_COMPETITIONS,
        "publishedRowCountMatches": audit["sourceRows"] == PUBLISHER_DECLARED_ROWS,
        "dateRange": ["2026-01-01", "2026-12-08"],
        "retrievedAt": datetime.now(timezone.utc).isoformat(),
        "fileBytes": path.stat().st_size,
        "fileSha256": file_sha256,
        "httpMetadata": headers,
        "audit": audit,
        **results,
        "limitations": [
            "The source describes closing consensus odds but provides no per-quote timestamp.",
            "No bookmaker-level executable prices, limits, or complete market settlement conventions are supplied.",
            "This report measures market-probability calibration only; it does not calculate betting ROI, CLV, or claim a strategy edge.",
            "Two-way and three-way market structures are kept separate; unsupported or inconsistent rows are rejected.",
            "The dataset is one calendar year and is not an independent multi-season validation set.",
        ],
        "executionEnabled": False,
        "realMoneyExecution": False,
    }


def main():
    try:
        report = run()
    except Exception as exc:
        report = {
            "status": "unavailable",
            "error": str(exc)[:600],
            "datasetUrl": DATASET_CARD,
            "license": LICENSE,
            "executionEnabled": False,
            "realMoneyExecution": False,
        }
    print(json.dumps(report, ensure_ascii=False))
    return report


if __name__ == "__main__":
    main()
