#!/usr/bin/env python3
"""Isolated, paper-only audit of independent native forecast models.

This file is intentionally separate from engine_runner.py. It does not change
the production runner, its adapters, the UI, Shield, or any live execution path.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import math
import os
import random
import re
import subprocess
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RUNNER_DIR = ROOT / "runner"
OUT_DIR = Path(os.environ.get("QBA_NATIVE_AUDIT_OUT", ROOT / "runner" / "native_model_audit_output"))
UPSTREAM = Path(os.environ.get("QBA_UPSTREAM_DIR", "/tmp/qba-upstreams"))
sys.path.insert(0, str(RUNNER_DIR))
import engine_runner as er  # noqa: E402


def parse_dt(value: Any) -> dt.datetime | None:
    try:
        x = dt.datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        if x.tzinfo is None or x.utcoffset() is None:
            return None
        return x.astimezone(dt.timezone.utc)
    except Exception:
        return None


def as_iso(x: Any) -> str:
    if not x:
        return ""
    return x.isoformat() if hasattr(x, "isoformat") else str(x)


def stable_hash(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def safe_float(value: Any) -> float | None:
    try:
        x = float(str(value).strip())
        return x if math.isfinite(x) else None
    except Exception:
        return None


def normalize_outcome(value: Any) -> str | None:
    return {"1": "home", "home": "home", "h": "home",
            "x": "draw", "draw": "draw", "d": "draw",
            "2": "away", "away": "away", "a": "away"}.get(str(value or "").strip().lower())


def score_outcome(home_goals: int, away_goals: int) -> str:
    return "home" if home_goals > away_goals else "away" if home_goals < away_goals else "draw"


def normalize_team(value: Any) -> str:
    s = unicodedata.normalize("NFKD", str(value or "").lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"\b(fc|afc|cf|sc|club|football club)\b", " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())


def competition_id(row: dict[str, Any]) -> str:
    league = str(row.get("league") or "").strip().lower()
    country = str(row.get("country") or "").strip().lower()
    return f"{country}|{league}"


def build_foot_events(raw_rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    audit = defaultdict(int)
    valid: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for raw in raw_rows:
        audit["source_rows"] += 1
        if str(raw.get("market", "")).strip().lower() != "1x2":
            audit["not_1x2"] += 1
            continue
        ko = parse_dt(raw.get("kickoff_utc"))
        published = parse_dt(raw.get("published_at"))
        settled = parse_dt(raw.get("settled_at"))
        hg_f, ag_f = safe_float(raw.get("home_goals")), safe_float(raw.get("away_goals"))
        probs = [safe_float(raw.get(k)) for k in ("p_home", "p_draw", "p_away")]
        actual = normalize_outcome(raw.get("actual"))
        if (
            not ko or not published or published >= ko or
            hg_f is None or ag_f is None or
            int(hg_f) != hg_f or int(ag_f) != ag_f or
            actual not in {"home", "draw", "away"} or
            any(p is None or p <= 0 or p >= 1 for p in probs) or
            abs(sum(probs) - 1.0) > 0.02 or
            score_outcome(int(hg_f), int(ag_f)) != actual or
            not raw.get("home_team") or not raw.get("away_team") or not raw.get("league")
        ):
            audit["invalid_or_inconsistent"] += 1
            continue
        correct = str(raw.get("correct", "")).strip().lower()
        predicted = normalize_outcome(raw.get("predicted"))
        if ((correct in {"true", "1", "yes"} and predicted != actual) or
            (correct in {"false", "0", "no"} and predicted == actual)):
            audit["correct_flag_mismatch"] += 1
            continue
        item = {
            "kickoff": ko,
            "published_at": published,
            "settled_at": settled,
            "home": str(raw["home_team"]).strip(),
            "away": str(raw["away_team"]).strip(),
            "home_norm": normalize_team(raw["home_team"]),
            "away_norm": normalize_team(raw["away_team"]),
            "league": str(raw["league"]).strip(),
            "country": str(raw.get("country") or "").strip(),
            "competition_id": competition_id(raw),
            "home_goals": int(hg_f),
            "away_goals": int(ag_f),
            "actual": actual,
            "p": {"home": probs[0], "draw": probs[1], "away": probs[2]},
            "model_version": str(raw.get("model_version") or ""),
            "market": "1x2",
        }
        key = (item["home_norm"], item["away_norm"], item["league"].lower(), ko.date().isoformat())
        previous = valid.get(key)
        if previous is None or published > previous["published_at"]:
            if previous is not None:
                audit["duplicate_fixture_rows_replaced"] += 1
            valid[key] = item
        else:
            audit["duplicate_fixture_rows_dropped"] += 1

    events = sorted(valid.values(), key=lambda x: (x["kickoff"], x["home_norm"], x["away_norm"]))
    for i, row in enumerate(events):
        row["fixture_id"] = stable_hash({
            "kickoff": as_iso(row["kickoff"]),
            "home": row["home_norm"],
            "away": row["away_norm"],
            "league": row["league"].lower(),
        })[:20]
        row["event_order"] = i
    audit["eligible_unique_1x2"] = len(events)
    audit["missing_settlement_time"] = sum(x["settled_at"] is None for x in events)
    return events, dict(audit)


def load_verified_quotes(foot_events: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, int], str]:
    ledger_path = RUNNER_DIR / "tipsaudit_first_appearance.csv"
    if not ledger_path.exists():
        raise FileNotFoundError(f"Runner first-appearance evidence missing: {ledger_path}")
    accepted: dict[tuple[str, str], dict[str, Any]] = {}
    with ledger_path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if str(row.get("accepted", "")).lower() != "true":
                continue
            if str(row.get("hash_format_valid", "")).lower() != "true":
                continue
            if str(row.get("csv_hash_match", "")).lower() != "true":
                continue
            accepted[(str(row.get("fixture_id", "")).strip(),
                      str(row.get("record_hash", "")).strip().lower())] = row

    tips_rows, tips_raw = er.fetch_csv(er.TIPS_URL)
    by_teams: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    stats = defaultdict(int)
    stats["accepted_evidence_hashes"] = len(accepted)
    for row in tips_rows:
        stats["tips_csv_rows"] += 1
        rid = str(row.get("id", "")).strip()
        record_hash = str(row.get("record_hash", "")).strip().lower()
        evidence = accepted.get((rid, record_hash))
        if not evidence:
            stats["not_in_accepted_first_appearance_evidence"] += 1
            continue
        ko = parse_dt(row.get("kickoff_utc"))
        quote_time = parse_dt(evidence.get("quote_timestamp"))
        first_public = parse_dt(evidence.get("first_public_commit_at"))
        if (
            not ko or not quote_time or quote_time >= ko or
            not first_public or not (quote_time < first_public < ko) or
            str(evidence.get("logged_before_kickoff", "")).lower() not in {"true", "1"} or
            str(row.get("teams_reversed_after_logging", "")).lower() in {"true", "1", "yes"}
        ):
            stats["failed_timestamp_or_team_guard"] += 1
            continue
        result = {"1": "home", "x": "draw", "2": "away"}.get(str(row.get("result", "")).strip().lower())
        fair = [safe_float(row.get(k)) for k in ("fair_prob_home", "fair_prob_draw", "fair_prob_away")]
        odds = [safe_float(row.get(k)) for k in ("pin_open_home", "pin_open_draw", "pin_open_away")]
        if (
            result is None or any(x is None or x <= 0 for x in fair) or
            any(x is None or x <= 1 for x in odds) or
            not row.get("home") or not row.get("away")
        ):
            stats["invalid_quote_or_market_fields"] += 1
            continue
        total = sum(fair)
        fair = [x / total for x in fair]
        item = {
            "tip_id": rid,
            "record_hash": record_hash,
            "kickoff": ko,
            "quote_timestamp": quote_time,
            "first_public_commit_at": first_public,
            "first_public_commit_sha": evidence.get("first_public_commit_sha", ""),
            "home": str(row["home"]).strip(),
            "away": str(row["away"]).strip(),
            "home_norm": normalize_team(row["home"]),
            "away_norm": normalize_team(row["away"]),
            "league": str(row.get("league") or ""),
            "country": str(row.get("country") or ""),
            "actual": result,
            "market_p": {"home": fair[0], "draw": fair[1], "away": fair[2]},
            "odds": {"home": odds[0], "draw": odds[1], "away": odds[2]},
        }
        by_teams[(item["home_norm"], item["away_norm"])].append(item)
        stats["eligible_pinnacle_quotes"] += 1

    joined: dict[str, dict[str, Any]] = {}
    used_ids: set[str] = set()
    ambiguous = 0
    for event in foot_events:
        candidates = [
            q for q in by_teams.get((event["home_norm"], event["away_norm"]), [])
            if abs((q["kickoff"] - event["kickoff"]).total_seconds()) <= 6 * 3600
            and q["actual"] == event["actual"]
            and q["tip_id"] not in used_ids
        ]
        if not candidates:
            continue
        candidates.sort(key=lambda q: abs((q["kickoff"] - event["kickoff"]).total_seconds()))
        if len(candidates) > 1:
            ambiguous += 1
            first_dist = abs((candidates[0]["kickoff"] - event["kickoff"]).total_seconds())
            second_dist = abs((candidates[1]["kickoff"] - event["kickoff"]).total_seconds())
            if first_dist == second_dist:
                continue
        chosen = candidates[0]
        used_ids.add(chosen["tip_id"])
        joined[event["fixture_id"]] = chosen
    stats["ambiguous_candidate_fixtures"] = ambiguous
    stats["joined_unique_fixtures"] = len(joined)
    stats["tip_ids_reused"] = len(used_ids) - len(set(used_ids))
    return joined, dict(stats), hashlib.sha256(tips_raw.encode("utf-8")).hexdigest()


def split_events(events: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dt.datetime]:
    if len(events) < 100:
        raise ValueError(f"Too few eligible FootInsights matches: {len(events)}")
    split_index = int(len(events) * 0.70)
    split_index = max(1, min(len(events) - 1, split_index))
    cutoff = events[split_index]["kickoff"]
    train = [x for x in events if x["kickoff"] < cutoff and x["settled_at"] and x["settled_at"] < cutoff]
    test = [x for x in events if x["kickoff"] >= cutoff]
    return train, test, cutoff


def metric_rows(rows: list[dict[str, Any]], probs_by_id: dict[str, dict[str, Any]]) -> dict[str, Any]:
    scores = []
    for event in rows:
        prediction = probs_by_id.get(event["fixture_id"])
        if not prediction or prediction.get("status") != "predicted":
            continue
        p = prediction["p"]
        actual = event["actual"]
        brier = sum((p[k] - (1.0 if k == actual else 0.0)) ** 2 for k in ("home", "draw", "away"))
        logloss = -math.log(max(1e-12, min(1.0, p[actual])))
        favorite = max(("home", "draw", "away"), key=lambda k: p[k])
        scores.append({"fixture_id": event["fixture_id"], "brier": brier, "log_loss": logloss,
                       "favorite_correct": int(favorite == actual), "event": event, "prediction": prediction})
    if not scores:
        return {"n": 0, "coverage": 0.0, "brier": None, "log_loss": None, "favorite_accuracy": None}
    return {
        "n": len(scores),
        "coverage": len(scores) / len(rows) if rows else 0.0,
        "brier": sum(x["brier"] for x in scores) / len(scores),
        "log_loss": sum(x["log_loss"] for x in scores) / len(scores),
        "favorite_accuracy": sum(x["favorite_correct"] for x in scores) / len(scores),
    }


def bootstrap_mean(values: list[float], seed: int = 7319, samples: int = 2000) -> dict[str, float] | None:
    if len(values) < 2:
        return None
    rng = random.Random(seed)
    n = len(values)
    stats = []
    for _ in range(samples):
        stats.append(sum(values[rng.randrange(n)] for _ in range(n)) / n)
    stats.sort()
    return {"low": stats[int(0.025 * (samples - 1))], "high": stats[int(0.975 * (samples - 1))]}


def cluster_bootstrap_mean(rows: list[dict[str, Any]], metric: str, seed: int = 18473,
                           samples: int = 2000) -> dict[str, Any]:
    groups: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        if "event" in row:
            event = row["event"]
            competition = event["competition_id"]
            kickoff = event["kickoff"]
        else:
            competition = row["competition_id"]
            kickoff = row["kickoff"]
        parsed_kickoff = parse_dt(kickoff) if isinstance(kickoff, str) else kickoff
        day = parsed_kickoff.date().isoformat() if parsed_kickoff else "unknown"
        groups[f'{competition}|{day}'].append(float(row[metric]))
    if len(groups) < 2:
        return {"low": None, "high": None, "clusters": len(groups), "method": "unavailable"}
    keys = sorted(groups)
    rng = random.Random(seed)
    values = []
    for _ in range(samples):
        chosen = [keys[rng.randrange(len(keys))] for _ in keys]
        sample = [v for key in chosen for v in groups[key]]
        values.append(sum(sample) / len(sample))
    values.sort()
    return {"low": values[int(0.025 * (samples - 1))],
            "high": values[int(0.975 * (samples - 1))],
            "clusters": len(groups), "samples": samples,
            "method": "competition + UTC kickoff day cluster bootstrap"}


def strategy_ledger(test_events: list[dict[str, Any]], quote_map: dict[str, dict[str, Any]],
                    predictions: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    ledger = []
    for event in test_events:
        pred = predictions.get(event["fixture_id"])
        quote = quote_map.get(event["fixture_id"])
        if not pred or pred.get("status") != "predicted" or not quote:
            continue
        adjusted = {k: float(quote["odds"][k]) * 0.995 for k in ("home", "draw", "away")}
        evs = {k: float(pred["p"][k]) * adjusted[k] - 1.0 for k in ("home", "draw", "away")}
        chosen = max(evs, key=evs.get)
        if evs[chosen] <= 0:
            continue
        won = chosen == event["actual"]
        gross = adjusted[chosen] - 1.0 if won else -1.0
        pnl = gross - (max(0.0, gross) * 0.02)
        ledger.append({
            "fixture_id": event["fixture_id"],
            "competition_id": event["competition_id"],
            "kickoff": as_iso(event["kickoff"]),
            "cluster": f'{event["competition_id"]}|{parse_dt(event["kickoff"]).date().isoformat() if parse_dt(event["kickoff"]) else "unknown"}',
            "selected_outcome": chosen,
            "model_ev": evs[chosen],
            "stake_units": 1.0,
            "actual": event["actual"],
            "won": won,
            "net_pnl": pnl,
            "adjusted_odds": adjusted[chosen],
            "quote_id": quote["tip_id"],
            "quote_hash": quote["record_hash"],
            "quote_timestamp": as_iso(quote["quote_timestamp"]),
        })
    return ledger


def roi_summary(ledger: list[dict[str, Any]], seed: int = 7319) -> dict[str, Any]:
    if not ledger:
        return {"bets": 0, "stake_units": 0, "profit_units": 0, "roi": None,
                "hit_rate": None, "iid_bootstrap95": None, "cluster_bootstrap95": None}
    stake = sum(x["stake_units"] for x in ledger)
    pnl = sum(x["net_pnl"] for x in ledger)
    iid = []
    rng = random.Random(seed)
    for _ in range(2000):
        sample = [ledger[rng.randrange(len(ledger))] for _ in ledger]
        s = sum(x["stake_units"] for x in sample)
        iid.append(sum(x["net_pnl"] for x in sample) / s)
    iid.sort()
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in ledger:
        groups[row["cluster"]].append(row)
    cluster_values = []
    if len(groups) >= 2:
        keys = sorted(groups)
        crng = random.Random(18473)
        for _ in range(2000):
            sample = [row for key in [keys[crng.randrange(len(keys))] for _ in keys] for row in groups[key]]
            s = sum(x["stake_units"] for x in sample)
            cluster_values.append(sum(x["net_pnl"] for x in sample) / s)
        cluster_values.sort()
    return {
        "bets": len(ledger), "stake_units": stake, "profit_units": pnl, "roi": pnl / stake,
        "hit_rate": sum(bool(x["won"]) for x in ledger) / len(ledger),
        "iid_bootstrap95": {"low": iid[49], "high": iid[1949]},
        "cluster_bootstrap95": ({"low": cluster_values[49], "high": cluster_values[1949],
                                 "clusters": len(groups), "samples": 2000}
                                if cluster_values else {"low": None, "high": None, "clusters": len(groups)}),
    }


def prediction_record(source_id: str, event: dict[str, Any], p: dict[str, float],
                      feature_hash: str, model_version: str, training_cutoff: str,
                      feature_sources: str, status: str = "predicted", extra: dict[str, Any] | None = None) -> dict[str, Any]:
    canonical_p = {k: round(float(p[k]), 12) for k in ("home", "draw", "away")}
    ph = stable_hash({
        "source_id": source_id, "fixture_id": event["fixture_id"],
        "kickoff": as_iso(event["kickoff"]), "probabilities": canonical_p,
        "feature_hash": feature_hash, "model_version": model_version,
    })
    return {
        "source_id": source_id, "status": status, "p": canonical_p if status == "predicted" else None,
        "prediction_hash": ph, "feature_hash": feature_hash,
        "model_version": model_version, "training_cutoff": training_cutoff,
        "feature_sources": feature_sources, **(extra or {}),
    }


def ensure_native_envs() -> dict[str, str]:
    """Install only the four pinned native model packages; no upstream test suites."""
    import venv

    errors: dict[str, str] = {}
    manifest_specs = {x["id"]: x for x in er.MANIFEST["sources"]}
    source_manifest_path = UPSTREAM / "SOURCES.json"
    if not source_manifest_path.exists():
        raise FileNotFoundError(f"Pinned upstream source manifest missing: {source_manifest_path}")
    source_manifest = json.loads(source_manifest_path.read_text(encoding="utf-8"))
    included = {x["id"]: x for x in source_manifest.get("included", [])}
    needed = ("smart_odds", "betting_backtester", "forecasting_platform", "quantbet")

    for source_id in needed:
        spec = manifest_specs[source_id]
        source = UPSTREAM / source_id
        try:
            archive_entry = included.get(source_id)
            if not source.is_dir() or not archive_entry:
                raise FileNotFoundError(f"Pinned source checkout missing: {source}")
            if archive_entry.get("commit") != spec.get("commit"):
                raise ValueError(
                    f"Pinned commit mismatch for {source_id}: "
                    f"archive={archive_entry.get('commit')} manifest={spec.get('commit')}"
                )
            env_dir = UPSTREAM / f"{source_id}-venv"
            venv.EnvBuilder(with_pip=True, clear=True).create(env_dir)
            py = env_dir / "bin" / "python"
            if source_id == "quantbet":
                pre = subprocess.run(
                    [str(py), "-m", "pip", "install", "--disable-pip-version-check",
                     "torch>=2.0", "--extra-index-url",
                     "https://download.pytorch.org/whl/cpu"],
                    capture_output=True, text=True, timeout=2400,
                )
                if pre.returncode != 0:
                    raise RuntimeError((pre.stdout + "\n" + pre.stderr)[-5000:])
            project_root = source / spec.get("projectDir", "")
            install_target = str(project_root)
            install = subprocess.run(
                [str(py), "-m", "pip", "install", "--disable-pip-version-check",
                 "-e", install_target],
                capture_output=True, text=True, timeout=2400,
            )
            if install.returncode != 0:
                raise RuntimeError((install.stdout + "\n" + install.stderr)[-6000:])
        except Exception as exc:
            errors[source_id] = str(exc)[:6000]
    return errors


def run_worker(model: str, input_path: Path, output_path: Path) -> tuple[bool, str]:
    env = os.environ.copy()
    env["OMP_NUM_THREADS"] = "2"
    env["OPENBLAS_NUM_THREADS"] = "2"
    env["MKL_NUM_THREADS"] = "2"
    source_id = {
        "oddsquant": "smart_odds",
        "betting_backtester": "betting_backtester",
        "forecasting_platform": "forecasting_platform",
        "quantbet": "quantbet",
    }[model]
    py = UPSTREAM / f"{source_id}-venv" / "bin" / "python"
    if not py.exists():
        return False, f"Missing pinned upstream virtual environment: {py}"
    source = UPSTREAM / source_id
    env["PYTHONPATH"] = str(source / ("backend" if model == "oddsquant" else "src" if model == "forecasting_platform" else "")) + os.pathsep + env.get("PYTHONPATH", "")
    cmd = [str(py), str(__file__), "--worker", model, "--input", str(input_path), "--output", str(output_path)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3 * 3600, env=env)
    except subprocess.TimeoutExpired:
        return False, f"{model} timed out after 180 minutes"
    if proc.returncode != 0 or not output_path.exists():
        return False, (proc.stdout + "\n" + proc.stderr)[-8000:]
    return True, proc.stdout[-2000:]


def worker_oddsquant(data: dict[str, Any]) -> dict[str, Any]:
    from app.quant.team_strength import HistoricalScore, fit_poisson_team_strength
    from app.quant.poisson import score_matrix, derive_market

    train = data["train"]
    test = data["test"]
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in train:
        grouped[row["competition_id"]].append(row)
    fitted = {}
    meta = {}
    for comp, rows in grouped.items():
        if len(rows) < 20:
            continue
        training_data_hash = stable_hash([{
            "kickoff": x["kickoff"], "home": x["home"], "away": x["away"],
            "home_goals": x["home_goals"], "away_goals": x["away_goals"]
        } for x in sorted(rows, key=lambda z: (z["kickoff"], z["fixture_id"]))])
        teams = sorted({normalize_team(x["home"]) for x in rows} | {normalize_team(x["away"]) for x in rows})
        ids = {name: i + 1 for i, name in enumerate(teams)}
        scores = [HistoricalScore(ids[normalize_team(x["home"])], ids[normalize_team(x["away"])],
                                  int(x["home_goals"]), int(x["away_goals"])) for x in rows]
        try:
            model = fit_poisson_team_strength(scores, shrinkage_matches=5.0)
            fitted[comp] = (model, ids)
            meta[comp] = {"training_matches": len(rows), "teams": len(teams), "training_data_hash": training_data_hash, "method": "OddsQuant Poisson team-strength native baseline"}
        except Exception as exc:
            meta[comp] = {"training_matches": len(rows), "status": "fit_failed", "error": str(exc)[:300]}
    out = {}
    for event in test:
        comp = event["competition_id"]
        fit = fitted.get(comp)
        if not fit:
            out[event["fixture_id"]] = {"status": "abstain", "reason": "unsupported_or_insufficient_competition_history"}
            continue
        model, ids = fit
        home_id, away_id = ids.get(normalize_team(event["home"])), ids.get(normalize_team(event["away"]))
        if not home_id or not away_id:
            out[event["fixture_id"]] = {"status": "abstain", "reason": "unseen_team"}
            continue
        try:
            lh, la = model.expected_goals(home_id, away_id)
            matrix = score_matrix(lh, la, max_goals=20)
            probs = derive_market(matrix, "MATCH_RESULT")
            p = {"home": float(probs["HOME"]), "draw": float(probs["DRAW"]), "away": float(probs["AWAY"])}
            feature_hash = stable_hash({"lambda_home": lh, "lambda_away": la, "training": meta[comp]})
            out[event["fixture_id"]] = prediction_record(
                "oddsquant_poisson", event, p, feature_hash,
                "oddsquant-poisson-team-strength-v1", data["cutoff"],
                "same-competition settled scores; no FootInsights probabilities or odds as model inputs",
                extra={"expected_goals_home": lh, "expected_goals_away": la,
                       "training_matches": meta[comp]["training_matches"]})
        except Exception as exc:
            out[event["fixture_id"]] = {"status": "abstain", "reason": str(exc)[:300]}
    return {"source_id": "oddsquant_poisson", "predictions": out, "training": meta}


def worker_betting_backtester(data: dict[str, Any]) -> dict[str, Any]:
    from betting_backtester.dixon_coles import TrainingMatch, DixonColesModel

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in data["train"]:
        if row.get("settled_at"):
            grouped[row["competition_id"]].append(row)
    fitted = {}
    meta = {}
    cutoff = parse_dt(data["cutoff"])
    for comp, rows in grouped.items():
        if len(rows) < 20:
            continue
        training_data_hash = stable_hash([{
            "kickoff": x["kickoff"], "settled_at": x.get("settled_at"),
            "home": x["home"], "away": x["away"],
            "home_goals": x["home_goals"], "away_goals": x["away_goals"]
        } for x in sorted(rows, key=lambda z: (z["kickoff"], z["fixture_id"]))])
        training = [
            TrainingMatch(home_team=str(x["home"]), away_team=str(x["away"]),
                          home_goals=int(x["home_goals"]), away_goals=int(x["away_goals"]),
                          settled_at=parse_dt(x["settled_at"]))
            for x in rows if parse_dt(x["settled_at"]) and parse_dt(x["settled_at"]) < cutoff
        ]
        if len(training) < 20:
            continue
        try:
            model = DixonColesModel(l2_reg=0.001, decay_rate=0.0019)
            model.fit(training, anchor_time=cutoff)
            fitted[comp] = model
            meta[comp] = {"training_matches": len(training), "teams": len(model.known_teams()),
                          "training_data_hash": training_data_hash,
                          "method": "native BettingBacktester DixonColesModel"}
        except Exception as exc:
            meta[comp] = {"status": "fit_failed", "training_matches": len(training), "error": str(exc)[:300]}
    out = {}
    for event in data["test"]:
        model = fitted.get(event["competition_id"])
        if not model:
            out[event["fixture_id"]] = {"status": "abstain", "reason": "unsupported_or_insufficient_competition_history"}
            continue
        try:
            p_obj = model.predict(str(event["home"]), str(event["away"]))
            p = {"home": float(p_obj.home), "draw": float(p_obj.draw), "away": float(p_obj.away)}
            feature_hash = stable_hash({"home": event["home"], "away": event["away"],
                                        "known_teams": sorted(model.known_teams()),
                                        "training_data_hash": meta[event["competition_id"]]["training_data_hash"],
                                        "anchor_time": data["cutoff"]})
            out[event["fixture_id"]] = prediction_record(
                "betting_backtester_dixon_coles", event, p, feature_hash,
                "betting-backtester-dixon-coles-lite-v1", data["cutoff"],
                "native Dixon-Coles training on regulation-time scores; no FootInsights probabilities",
                extra={"training_matches": meta[event["competition_id"]]["training_matches"]})
        except Exception as exc:
            out[event["fixture_id"]] = {"status": "abstain", "reason": str(exc)[:300]}
    return {"source_id": "betting_backtester_dixon_coles", "predictions": out, "training": meta}


def worker_forecasting_platform(data: dict[str, Any]) -> dict[str, Any]:
    import numpy as np
    import polars as pl
    from sklearn.base import BaseEstimator, ClassifierMixin
    from bip.sports import FixtureData
    from bip.sports.football.features import FeatureEngineer
    from bip.train.stacking import StackedEnsemble, _align_proba
    from bip.train.calibration import calibrate

    class EnsembleWrapper(ClassifierMixin, BaseEstimator):
        _estimator_type = "classifier"
        def __init__(self, ensemble):
            self.ensemble = ensemble
            self.classes_ = np.asarray([0, 1, 2])
        def predict_proba(self, X):
            base = np.mean([_align_proba(m, X) for m in self.ensemble._final_base], axis=0)
            raw = self.ensemble._meta.predict_proba(base)
            aligned = np.zeros((len(raw), 3), dtype=float)
            for j, c in enumerate(self.ensemble._meta.classes_):
                aligned[:, int(c)] = raw[:, j]
            sums = aligned.sum(axis=1, keepdims=True)
            sums[sums == 0] = 1.0
            return aligned / sums
        def predict(self, X):
            return np.argmax(self.predict_proba(X), axis=1)

    all_rows = sorted(data["all"], key=lambda x: (x["kickoff"], x["fixture_id"]))
    by_comp_hist: dict[str, list[dict[str, Any]]] = defaultdict(list)
    unsettled = sorted([x for x in all_rows if x.get("settled_at")],
                       key=lambda x: (x["settled_at"], x["fixture_id"]))
    pointer = 0
    engineer = FeatureEngineer()
    feature_map: dict[str, dict[str, float]] = {}
    feature_hashes: dict[str, str] = {}
    for event in all_rows:
        ko = parse_dt(event["kickoff"])
        while pointer < len(unsettled) and parse_dt(unsettled[pointer]["settled_at"]) < ko:
            prior = unsettled[pointer]
            if parse_dt(prior["kickoff"]) < ko:
                by_comp_hist[prior["competition_id"]].append(prior)
            pointer += 1
        hist = by_comp_hist[event["competition_id"]]
        hist_df = None
        if hist:
            hist_df = pl.DataFrame({
                "kickoff_utc": [parse_dt(x["kickoff"]) for x in hist],
                "home_team": [x["home"] for x in hist],
                "away_team": [x["away"] for x in hist],
                "home_goals": [int(x["home_goals"]) for x in hist],
                "away_goals": [int(x["away_goals"]) for x in hist],
            })
        fixture = FixtureData(
            fixture_id=int(event["event_order"] + 1),
            league=event["league"], sport="football",
            home_team=event["home"], away_team=event["away"],
            kickoff_utc=ko,
        )
        fm = engineer.build_features_for_fixture(
            fixture, raw_stats={"response": []}, raw_lineups={"response": []},
            computed_at=ko, historical_matches=hist_df,
        )
        feature_map[event["fixture_id"]] = dict(fm.features)
        feature_hashes[event["fixture_id"]] = stable_hash(fm.features)

    train = data["train"]
    test = data["test"]
    grouped_train: dict[str, list[dict[str, Any]]] = defaultdict(list)
    grouped_test: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in train:
        grouped_train[row["competition_id"]].append(row)
    for row in test:
        grouped_test[row["competition_id"]].append(row)

    out = {}
    meta = {}
    for comp, train_rows in grouped_train.items():
        test_rows = grouped_test.get(comp, [])
        train_rows = sorted(train_rows, key=lambda x: (x["kickoff"], x["fixture_id"]))
        test_rows = sorted(test_rows, key=lambda x: (x["kickoff"], x["fixture_id"]))
        if not test_rows or len(train_rows) < 100:
            for event in test_rows:
                out[event["fixture_id"]] = {"status": "abstain", "reason": "insufficient_native_training_rows"}
            continue
        feature_cols = sorted({k for row in train_rows for k in feature_map[row["fixture_id"]]})
        if not feature_cols:
            continue
        def matrix(rows):
            return np.asarray([[float(feature_map[r["fixture_id"]].get(k, 0.0)) for k in feature_cols]
                               for r in rows], dtype=np.float32)
        labels = {"home": 0, "draw": 1, "away": 2}
        y = np.asarray([labels[r["actual"]] for r in train_rows], dtype=int)
        if len(set(y.tolist())) < 3:
            for event in test_rows:
                out[event["fixture_id"]] = {"status": "abstain", "reason": "training_window_missing_one_or_more_classes"}
            continue
        cal_n = max(30, int(len(train_rows) * 0.20))
        fit_rows, cal_rows = train_rows[:-cal_n], train_rows[-cal_n:]
        if len(fit_rows) < 80 or len({labels[r["actual"]] for r in fit_rows}) < 3 or len({labels[r["actual"]] for r in cal_rows}) < 3:
            for event in test_rows:
                out[event["fixture_id"]] = {"status": "abstain", "reason": "insufficient_chronological_fit_or_calibration_classes"}
            continue
        X_fit, y_fit = matrix(fit_rows), np.asarray([labels[r["actual"]] for r in fit_rows], dtype=int)
        X_cal, y_cal = matrix(cal_rows), np.asarray([labels[r["actual"]] for r in cal_rows], dtype=int)
        X_test = matrix(test_rows)
        dates_fit = np.asarray([parse_dt(r["kickoff"]) for r in fit_rows], dtype=object)
        training_hash = stable_hash([x["fixture_id"] for x in train_rows])
        try:
            ensemble = StackedEnsemble()
            ensemble.fit_fold(X_fit, y_fit, X_cal, dates_fit, n_inner=5)
            estimator = EnsembleWrapper(ensemble)
            try:
                calibrated = calibrate(estimator, X_cal, y_cal)
                probabilities = calibrated.predict_proba(X_test)
                cal_method = "native source Platt/isotonic calibration"
            except Exception:
                probabilities = estimator.predict_proba(X_test)
                cal_method = "native stacker; calibration skipped due source calibration guard"
            for event, p_arr in zip(test_rows, probabilities, strict=True):
                p = {"home": float(p_arr[0]), "draw": float(p_arr[1]), "away": float(p_arr[2])}
                out[event["fixture_id"]] = prediction_record(
                    "sports_forecasting_native_stacker", event, p, feature_hashes[event["fixture_id"]],
                    f"sports-forecasting-platform-xgb-catboost-lightgbm-stacker-{training_hash[:12]}", data["cutoff"],
                    "source FeatureEngineer: rolling form/rest/H2H from settled historical scores; no market probabilities, prices, or FootInsights p inputs",
                    extra={"training_matches": len(fit_rows), "calibration_matches": len(cal_rows),
                           "feature_count": len(feature_cols), "calibration": cal_method})
            meta[comp] = {"status": "fitted", "training_matches": len(fit_rows),
                          "calibration_matches": len(cal_rows), "test_matches": len(test_rows),
                          "training_data_hash": training_hash,
                          "feature_count": len(feature_cols), "base_models": ["XGBoost", "CatBoost", "LightGBM"],
                          "calibration": cal_method}
        except Exception as exc:
            meta[comp] = {"status": "fit_failed", "error": str(exc)[:500]}
            for event in test_rows:
                out[event["fixture_id"]] = {"status": "abstain", "reason": str(exc)[:300]}
    return {"source_id": "sports_forecasting_native_stacker", "predictions": out, "training": meta,
            "feature_scope": "source-native FeatureEngineer with score-derived rolling form, rest and H2H only; provider stats/lineups/odds/motivation are absent"}


def worker_quantbet(data: dict[str, Any], repo: Path) -> dict[str, Any]:
    import csv as csv_module
    import numpy as np
    from quantbet.model import Mappings, load_model, predict_proba
    from quantbet.features import make_continuous
    from quantbet.epl import canon, features as build_features

    model_path = repo / "models" / "soccer_model_full.pth"
    mappings_path = repo / "models" / "mappings.json"
    checkpoint_sha = hashlib.sha256(model_path.read_bytes()).hexdigest()
    mapping_sha = hashlib.sha256(mappings_path.read_bytes()).hexdigest()
    mappings = Mappings.load(mappings_path)
    net = load_model(model_path, mappings)
    league_names = {
        39: {"premier league", "english premier league", "epl"},
        2: {"uefa champions league", "champions league"},
        3: {"uefa europa league", "europa league"},
        203: {"super lig", "super ligue", "süper lig", "turkey super league"},
        71: {"serie a", "campeonato brasileiro serie a", "brazil serie a"},
    }
    def q_league(event):
        league = normalize_team(event.get("league", ""))
        country = normalize_team(event.get("country", ""))
        for lid, names in league_names.items():
            if league in {normalize_team(x) for x in names}:
                if lid != 71 or "brazil" in country:
                    return lid
        if "premier league" in league and ("england" in country or "united kingdom" in country):
            return 39
        return None
    def team_key(s):
        v = unicodedata.normalize("NFKD", str(s or "").lower())
        v = "".join(ch for ch in v if not unicodedata.combining(ch))
        v = re.sub(r"\b(fc|afc|cf|sc|club|football club)\b", " ", v)
        v = re.sub(r"[^a-z0-9]+", " ", v)
        return " ".join(v.split())
    lookup = {}
    ambiguous = set()
    for name in mappings.teams:
        k = team_key(canon(name))
        if k in lookup and lookup[k] != name:
            ambiguous.add(k)
        else:
            lookup[k] = name
    for k in ambiguous:
        lookup.pop(k, None)
    def resolve(name):
        return lookup.get(team_key(canon(str(name or ""))))

    source_history: dict[int, list[tuple[dt.datetime, str, str, int, int]]] = defaultdict(list)
    source_csv = repo / "data" / "soccer_data_full.csv"
    source_dataset_sha = hashlib.sha256(source_csv.read_bytes()).hexdigest()
    with source_csv.open("r", encoding="utf-8", newline="") as f:
        for row in csv_module.DictReader(f):
            try:
                kickoff = parse_dt(row["date"])
                lid = int(row["league_id"])
                home, away = resolve(row["home_team"]), resolve(row["away_team"])
                hg, ag = int(row["home_goals"]), int(row["away_goals"])
                if kickoff and home and away:
                    source_history[lid].append((kickoff, home, away, hg, ag))
            except Exception:
                continue
    for lid in source_history:
        source_history[lid].sort(key=lambda x: x[0])

    test_events = data["test"]
    events_by_comp: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for history_event in data["all"]:
        events_by_comp[history_event["competition_id"]].append(history_event)
    old_predictions, new_predictions = {}, {}
    updated_rows_used = 0
    feature_differences = []
    for event in test_events:
        lid = q_league(event)
        home, away = resolve(event["home"]), resolve(event["away"])
        if lid is None or lid not in mappings.leagues or not mappings.supported(home) or not mappings.supported(away):
            reason = "unsupported_competition_or_team"
            old_predictions[event["fixture_id"]] = {"status": "abstain", "reason": reason}
            new_predictions[event["fixture_id"]] = {"status": "abstain", "reason": reason}
            continue
        kickoff = parse_dt(event["kickoff"])
        asof = kickoff - dt.timedelta(hours=36)
        old_hist = list(source_history.get(lid, []))
        fresh_hist = list(old_hist)
        source_keys = {(x[0], x[1], x[2]) for x in fresh_hist}
        added = 0
        for past in events_by_comp.get(event["competition_id"], []):
            if past["fixture_id"] == event["fixture_id"]:
                continue
            pko = parse_dt(past["kickoff"])
            settled = parse_dt(past.get("settled_at"))
            if not pko or not settled or pko >= asof or settled > asof:
                continue
            ph, pa = resolve(past["home"]), resolve(past["away"])
            if not ph or not pa:
                continue
            key = (pko, ph, pa)
            if key not in source_keys:
                fresh_hist.append((pko, ph, pa, int(past["home_goals"]), int(past["away_goals"])))
                source_keys.add(key)
                added += 1
        fresh_hist.sort(key=lambda x: x[0])
        old_feature = build_features(old_hist, home, away, asof)
        new_feature = build_features(fresh_hist, home, away, asof)
        if not old_feature["home_history"] or not old_feature["away_history"] or not new_feature["home_history"] or not new_feature["away_history"]:
            old_predictions[event["fixture_id"]] = {"status": "abstain", "reason": "missing_pre_match_team_history"}
            new_predictions[event["fixture_id"]] = {"status": "abstain", "reason": "missing_pre_match_team_history"}
            continue
        h_idx, a_idx, l_idx = mappings.teams[home], mappings.teams[away], mappings.leagues[lid]
        def to_prediction(feat, src_id, history_updates_added):
            cont = make_continuous(*feat["raw"], mappings.scaler_mean, mappings.scaler_scale)
            vector = predict_proba(net, mappings, h_idx, a_idx, l_idx, feat["seq"], cont)
            p = {"home": float(vector[0]), "draw": float(vector[1]), "away": float(vector[2])}
            fh = stable_hash({"seq": feat["seq"], "raw": feat["raw"], "continuous": cont.tolist(),
                              "source_history_sha": source_dataset_sha,
                              "checkpoint_sha": checkpoint_sha, "mapping_sha": mapping_sha})
            return prediction_record(
                src_id, event, p, fh,
                f"quantbet-supersoccernet-{checkpoint_sha[:10]}-{mapping_sha[:10]}",
                data["cutoff"],
                "native QuantBet SuperSoccerNet; model weights fixed; same-source history vs source history plus settled FootInsights results",
                extra={"history_matches_used": len(feat["home_history"]) + len(feat["away_history"]),
                       "history_updates_added": history_updates_added})
        old_predictions[event["fixture_id"]] = to_prediction(old_feature, "quantbet_neural_stale_features", 0)
        new_predictions[event["fixture_id"]] = to_prediction(new_feature, "quantbet_neural_refreshed_features", added)
        if old_feature["seq"] != new_feature["seq"] or old_feature["raw"] != new_feature["raw"]:
            feature_differences.append({
                "fixture_id": event["fixture_id"], "added_history_rows": added,
                "old_home_history": len(old_feature["home_history"]),
                "new_home_history": len(new_feature["home_history"]),
                "old_away_history": len(old_feature["away_history"]),
                "new_away_history": len(new_feature["away_history"]),
                "old_feature_hash": old_predictions[event["fixture_id"]]["feature_hash"],
                "new_feature_hash": new_predictions[event["fixture_id"]]["feature_hash"],
            })
            updated_rows_used += added
    return {
        "source_id": "quantbet_super_soccer_net",
        "predictions": {
            "quantbet_neural_stale_features": old_predictions,
            "quantbet_neural_refreshed_features": new_predictions,
        },
        "feature_history_comparison": {
            "test_fixtures_with_feature_change": len(feature_differences),
            "settled_history_rows_added_total": updated_rows_used,
            "fixture_details": feature_differences,
            "model_weights_changed": False,
            "comparison": "same pinned SuperSoccerNet weights; stale source-only form history vs source history plus point-in-time settled FootInsights match results",
        },
        "training_dataset": str(source_csv),
        "training_dataset_sha256": source_dataset_sha,
        "checkpoint_sha256": checkpoint_sha,
        "mapping_sha256": mapping_sha,
    }


def run_worker_mode(model: str, input_path: Path, output_path: Path) -> None:
    data = json.loads(input_path.read_text(encoding="utf-8"))
    if model == "oddsquant":
        result = worker_oddsquant(data)
    elif model == "betting_backtester":
        result = worker_betting_backtester(data)
    elif model == "forecasting_platform":
        result = worker_forecasting_platform(data)
    elif model == "quantbet":
        result = worker_quantbet(data, UPSTREAM / "quantbet")
    else:
        raise ValueError(f"unknown worker: {model}")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", choices=["oddsquant", "betting_backtester", "forecasting_platform", "quantbet"])
    parser.add_argument("--input", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.worker:
        if not args.input or not args.output:
            raise SystemExit("--worker requires --input and --output")
        run_worker_mode(args.worker, args.input, args.output)
        return

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    raw_foot, foot_text = er.fetch_csv(er.FOOT_URL)
    events, foot_audit = build_foot_events(raw_foot)
    if not events:
        raise RuntimeError("No admissible FootInsights 1X2 fixtures were available")
    train, test, cutoff = split_events(events)
    quote_map, quote_audit, tips_sha = load_verified_quotes(events)
    source_report = json.loads((RUNNER_DIR / "latest.json").read_text(encoding="utf-8")) if (RUNNER_DIR / "latest.json").exists() else {}
    cutoff_iso = as_iso(cutoff)
    data = {
        "cutoff": cutoff_iso,
        "all": [{
            **{k: v for k, v in row.items() if k not in {"kickoff", "published_at", "settled_at"}},
            "kickoff": as_iso(row["kickoff"]), "published_at": as_iso(row["published_at"]),
            "settled_at": as_iso(row["settled_at"]),
        } for row in events],
        "train": [{
            **{k: v for k, v in row.items() if k not in {"kickoff", "published_at", "settled_at"}},
            "kickoff": as_iso(row["kickoff"]), "published_at": as_iso(row["published_at"]),
            "settled_at": as_iso(row["settled_at"]),
        } for row in train],
        "test": [{
            **{k: v for k, v in row.items() if k not in {"kickoff", "published_at", "settled_at"}},
            "kickoff": as_iso(row["kickoff"]), "published_at": as_iso(row["published_at"]),
            "settled_at": as_iso(row["settled_at"]),
        } for row in test],
        "quotes": {
            k: {**{a: b for a, b in q.items() if a not in {"kickoff", "quote_timestamp", "first_public_commit_at"}},
                "kickoff": as_iso(q["kickoff"]), "quote_timestamp": as_iso(q["quote_timestamp"]),
                "first_public_commit_at": as_iso(q["first_public_commit_at"])}
            for k, q in quote_map.items()
        },
    }
    foot_sha = hashlib.sha256(foot_text.encode("utf-8")).hexdigest()
    input_path = OUT_DIR / "native_model_input.json"
    input_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    worker_results = {}
    worker_errors = {}
    env_errors = ensure_native_envs()
    worker_source_ids = {
        "oddsquant": "smart_odds",
        "betting_backtester": "betting_backtester",
        "forecasting_platform": "forecasting_platform",
        "quantbet": "quantbet",
    }
    for worker in ("oddsquant", "betting_backtester", "forecasting_platform", "quantbet"):
        if worker_source_ids[worker] in env_errors:
            worker_errors[worker] = env_errors[worker]
            continue
        output_path = OUT_DIR / f"{worker}_native_predictions.json"
        ok, detail = run_worker(worker, input_path, output_path)
        if ok:
            worker_results[worker] = json.loads(output_path.read_text(encoding="utf-8"))
        else:
            worker_errors[worker] = detail

    predictions: dict[str, dict[str, Any]] = {}
    native_meta = {}
    for worker, result in worker_results.items():
        if worker == "quantbet":
            for source_id, values in result["predictions"].items():
                predictions[source_id] = values
            native_meta[worker] = {k: v for k, v in result.items() if k != "predictions"}
        else:
            source_id = result["source_id"]
            predictions[source_id] = result["predictions"]
            native_meta[worker] = {k: v for k, v in result.items() if k != "predictions"}

    # FootInsights is the external baseline, not an additional QBA adapter vote.
    fi_preds = {}
    for event in test:
        p = event["p"]
        fi_preds[event["fixture_id"]] = prediction_record(
            "footinsights_baseline", event, p,
            stable_hash({"published_at": as_iso(event["published_at"]), "model_version": event["model_version"]}),
            event["model_version"] or "FootInsights-published-model",
            cutoff_iso, "published pre-kickoff FootInsights probabilities; baseline only",
        )
    predictions["footinsights_baseline"] = fi_preds

    metrics = {}
    roi_ledgers = {}
    source_ids = sorted(predictions)
    test_serialized = data["test"]
    for source_id in source_ids:
        by_id = predictions[source_id]
        scored = metric_rows(test_serialized, by_id)
        metric_values = []
        for event in test:
            pred = by_id.get(event["fixture_id"])
            if pred and pred.get("status") == "predicted":
                p = pred["p"]
                actual = event["actual"]
                metric_values.append({
                    "fixture_id": event["fixture_id"],
                    "competition_id": event["competition_id"],
                    "kickoff": event["kickoff"],
                    "brier": sum((p[k] - (1.0 if k == actual else 0.0)) ** 2 for k in ("home", "draw", "away")),
                    "log_loss": -math.log(max(1e-12, p[actual])),
                })
        brier_values = [x["brier"] for x in metric_values]
        ll_values = [x["log_loss"] for x in metric_values]
        metrics[source_id] = {
            **scored,
            "brier_iid_bootstrap95": bootstrap_mean(brier_values, seed=7319),
            "log_loss_iid_bootstrap95": bootstrap_mean(ll_values, seed=7321),
            "brier_cluster_bootstrap95": cluster_bootstrap_mean(metric_values, "brier", seed=18473),
            "log_loss_cluster_bootstrap95": cluster_bootstrap_mean(metric_values, "log_loss", seed=18475),
        }
        roi_ledgers[source_id] = strategy_ledger(test_serialized, data["quotes"], by_id)

    # Pair every native probability source with FootInsights on the exact same fixtures.
    paired_forecast_metrics = {}
    baseline_predictions = predictions["footinsights_baseline"]
    for source_id, source_predictions in sorted(predictions.items()):
        if source_id == "footinsights_baseline":
            continue
        shared_rows = [
            event for event in test_serialized
            if baseline_predictions.get(event["fixture_id"], {}).get("status") == "predicted"
            and source_predictions.get(event["fixture_id"], {}).get("status") == "predicted"
        ]
        if not shared_rows:
            paired_forecast_metrics[source_id] = {
                "matched_fixtures": 0,
                "baseline": None,
                "model": None,
                "delta_model_minus_baseline": None,
            }
            continue
        baseline_score = metric_rows(shared_rows, baseline_predictions)
        model_score = metric_rows(shared_rows, source_predictions)
        deltas = []
        for event in shared_rows:
            fid = event["fixture_id"]
            bp = baseline_predictions[fid]["p"]
            mp = source_predictions[fid]["p"]
            actual = event["actual"]
            brier_baseline = sum((bp[k] - (1.0 if k == actual else 0.0)) ** 2
                                 for k in ("home", "draw", "away"))
            brier_model = sum((mp[k] - (1.0 if k == actual else 0.0)) ** 2
                              for k in ("home", "draw", "away"))
            ll_baseline = -math.log(max(1e-12, bp[actual]))
            ll_model = -math.log(max(1e-12, mp[actual]))
            deltas.append({
                "event": event,
                "brier_delta": brier_model - brier_baseline,
                "log_loss_delta": ll_model - ll_baseline,
            })
        paired_forecast_metrics[source_id] = {
            "matched_fixtures": len(shared_rows),
            "baseline": baseline_score,
            "model": model_score,
            "delta_model_minus_baseline": {
                "brier": sum(x["brier_delta"] for x in deltas) / len(deltas),
                "log_loss": sum(x["log_loss_delta"] for x in deltas) / len(deltas),
                "brier_iid_bootstrap95": bootstrap_mean([x["brier_delta"] for x in deltas], seed=7411),
                "log_loss_iid_bootstrap95": bootstrap_mean([x["log_loss_delta"] for x in deltas], seed=7413),
                "brier_cluster_bootstrap95": cluster_bootstrap_mean(deltas, "brier_delta", seed=18481),
                "log_loss_cluster_bootstrap95": cluster_bootstrap_mean(deltas, "log_loss_delta", seed=18483),
                "negative_delta_is_better": True,
            },
        }

    # Fair paired comparisons use exactly the fixtures with a verified quote and every source forecast.
    core_sources = ["footinsights_baseline", "oddsquant_poisson", "betting_backtester_dixon_coles",
                    "sports_forecasting_native_stacker", "quantbet_neural_stale_features",
                    "quantbet_neural_refreshed_features"]
    paired_ids = []
    for event in test:
        fid = event["fixture_id"]
        if fid not in data["quotes"]:
            continue
        if all(predictions.get(src, {}).get(fid, {}).get("status") == "predicted" for src in core_sources):
            paired_ids.append(fid)
    paired_roi = {}
    for source_id in core_sources:
        subset = [event for event in test if event["fixture_id"] in set(paired_ids)]
        subset_quotes = {event["fixture_id"]: data["quotes"][event["fixture_id"]] for event in subset}
        paired_roi[source_id] = roi_summary(strategy_ledger(subset, subset_quotes, predictions[source_id]))

    # Per-source ROI is shown with the same quote and fee rules, while the paired cohort is kept separate.
    per_source_roi = {source_id: roi_summary(ledger) for source_id, ledger in roi_ledgers.items()}

    journal_path = OUT_DIR / "match_level_prediction_journal.csv"
    fields = [
        "fixture_id", "split", "kickoff_utc", "decision_cutoff_utc", "league", "country",
        "home_team", "away_team", "home_goals", "away_goals", "actual", "source_id", "model_version",
        "prediction_status", "p_home", "p_draw", "p_away", "prediction_hash", "feature_hash",
        "feature_sources", "training_cutoff_utc", "quote_fixture_id", "quote_record_hash",
        "quote_timestamp_utc", "quote_first_public_commit_at_utc", "pin_open_home", "pin_open_draw",
        "pin_open_away", "market_p_home", "market_p_draw", "market_p_away", "selected_outcome",
        "model_ev", "stake_units", "won", "net_pnl_units", "quote_status",
    ]
    event_by_id = {x["fixture_id"]: x for x in test}
    with journal_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for source_id, by_id in sorted(predictions.items()):
            for event in test:
                fid = event["fixture_id"]
                pred = by_id.get(fid, {"status": "abstain", "reason": "no_native_prediction"})
                quote = data["quotes"].get(fid)
                selected = None
                model_ev = None
                stake = 0.0
                won = None
                pnl = 0.0
                if quote and pred.get("status") == "predicted":
                    adjusted = {k: quote["odds"][k] * 0.995 for k in ("home", "draw", "away")}
                    evs = {k: pred["p"][k] * adjusted[k] - 1.0 for k in ("home", "draw", "away")}
                    selected = max(evs, key=evs.get)
                    model_ev = evs[selected]
                    if model_ev > 0:
                        stake = 1.0
                        won = selected == event["actual"]
                        gross = adjusted[selected] - 1.0 if won else -1.0
                        pnl = gross - max(0.0, gross) * 0.02
                    else:
                        selected = None
                row = {
                    "fixture_id": fid, "split": "test", "kickoff_utc": as_iso(event["kickoff"]),
                    "decision_cutoff_utc": as_iso(event["kickoff"]), "league": event["league"],
                    "country": event["country"], "home_team": event["home"], "away_team": event["away"],
                    "home_goals": event["home_goals"], "away_goals": event["away_goals"], "actual": event["actual"],
                    "source_id": source_id, "model_version": pred.get("model_version", ""),
                    "prediction_status": pred.get("status", "abstain"),
                    "p_home": pred.get("p", {}).get("home") if pred.get("p") else "",
                    "p_draw": pred.get("p", {}).get("draw") if pred.get("p") else "",
                    "p_away": pred.get("p", {}).get("away") if pred.get("p") else "",
                    "prediction_hash": pred.get("prediction_hash", ""),
                    "feature_hash": pred.get("feature_hash", ""),
                    "feature_sources": pred.get("feature_sources", pred.get("reason", "")),
                    "training_cutoff_utc": pred.get("training_cutoff", cutoff_iso),
                    "quote_fixture_id": quote.get("tip_id", "") if quote else "",
                    "quote_record_hash": quote.get("record_hash", "") if quote else "",
                    "quote_timestamp_utc": quote.get("quote_timestamp", "") if quote else "",
                    "quote_first_public_commit_at_utc": quote.get("first_public_commit_at", "") if quote else "",
                    "pin_open_home": quote.get("odds", {}).get("home", "") if quote else "",
                    "pin_open_draw": quote.get("odds", {}).get("draw", "") if quote else "",
                    "pin_open_away": quote.get("odds", {}).get("away", "") if quote else "",
                    "market_p_home": quote.get("market_p", {}).get("home", "") if quote else "",
                    "market_p_draw": quote.get("market_p", {}).get("draw", "") if quote else "",
                    "market_p_away": quote.get("market_p", {}).get("away", "") if quote else "",
                    "selected_outcome": selected or "", "model_ev": model_ev if model_ev is not None else "",
                    "stake_units": stake, "won": won if won is not None else "", "net_pnl_units": pnl,
                    "quote_status": "verified_pinnacle_pre_kickoff" if quote else "no_verified_quote",
                }
                writer.writerow(row)

    # Model lineage: strategy wrappers and calibrators are not counted as separate forecast votes.
    report = {
        "schema_version": "1.0",
        "mode": "paper_research_only",
        "main_branch_modified": False,
        "execution_enabled": False,
        "real_money_execution": False,
        "dataset": {
            "footinsights_url": er.FOOT_URL, "footinsights_sha256": foot_sha,
            "footinsights_source_rows": len(raw_foot), "footinsights_audit": foot_audit,
            "tipsaudit_url": er.TIPS_URL, "tipsaudit_sha256": tips_sha,
            "tipsaudit_quote_audit": quote_audit,
            "first_appearance_ledger_sha256": hashlib.sha256((RUNNER_DIR / "tipsaudit_first_appearance.csv").read_bytes()).hexdigest(),
            "runner_report_run_at": source_report.get("runAt"),
            "runner_report_version": source_report.get("runnerVersion"),
            "pinned_runner_artifact_run_id": 51003448285,
            "pinned_upstream_source_archive": "qba-upstream-sources artifact from Runner #174",
            "unique_eligible_footinsights_events": len(events),
            "training_matches": len(train), "test_matches": len(test),
            "holdout_cutoff_utc": cutoff_iso, "test_quote_coverage": sum(x["fixture_id"] in quote_map for x in test),
        },
        "native_model_results": metrics,
        "paired_forecast_comparison_vs_footinsights": paired_forecast_metrics,
        "strategy_roi_fixed_unit_same_rules": per_source_roi,
        "paired_roi_same_test_fixtures_and_verified_quotes": {
            "shared_fixtures": len(paired_ids), "sources": paired_roi,
            "note": "One unit per match, best model EV after 50 bps Pinnacle price haircut, 2% commission on positive winnings; this is a common audit overlay, not each library's native staking policy."
        },
        "training_and_feature_metadata": native_meta,
        "worker_errors": worker_errors,
        "quantum_master_model_policy": {
            "same_signal_rule": "A FootInsights probability vector is one external baseline forecast. Reusing it in several backtest, EV, Kelly, or calibration adapters does not create additional forecast votes.",
            "independent_native_generators_candidate": [
                "OddsQuant Poisson team-strength native model",
                "BettingBacktester Dixon-Coles native model",
                "Sports Forecasting Platform XGBoost/CatBoost/LightGBM stacker on source-native historical-score features",
                "QuantBet SuperSoccerNet on its pinned weights with refreshed point-in-time form history",
            ],
            "derived_or_strategy_only_excluded": [
                "Smart Odds EV/edge overlay fed by FootInsights",
                "BacktestBuddy PredictionBacktest fed by FootInsights",
                "BettingBacktester ValueStrategy fed by FootInsights",
                "Forecasting Platform calibration-only and profitability meta-model fed by FootInsights/market inputs",
                "QuantBet SAFE and VALUE profile replays fed by FootInsights",
            ],
            "weights": "disabled; no ensemble or majority vote is promoted from this audit",
            "dependence_caveat": "The native models are separate forecasting algorithms but share historical match outcomes as labels; they are not independent datasets or independent replications."
        },
        "limitations": [
            "Only one pre-match 1X2 event per normalized fixture is retained; source corrections and model versions are not merged into duplicate matches.",
            "ROI is possible only for test fixtures with a matching accepted first-public TipsAudit hash and timezone-aware pre-kickoff Pinnacle pin_open quote.",
            "The master model uses a common fixed-unit overlay for comparability; native Kelly or source policy staking is not compared here.",
            "Sports Forecasting Platform feature coverage is intentionally limited to source-native score-derived form, rest and H2H because historical raw stats, lineups, tactical and standings snapshots are not jointly available.",
            "Poisson and Dixon-Coles model fit is per competition; unsupported or thin competitions abstain rather than borrow FootInsights probabilities.",
            "QuantBet refreshed history is a feature-only update with fixed source checkpoint weights; it does not retrain the neural network."
        ],
        "artifacts": {
            "match_level_journal": journal_path.name,
            "prediction_rows": sum(len(test) for _ in predictions),
            "sources": sorted(predictions),
        },
    }
    report_path = OUT_DIR / "native_model_audit_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "status": "completed_with_worker_errors" if worker_errors else "completed",
        "train": len(train), "test": len(test), "cutoff": cutoff_iso,
        "verified_quotes_test": report["dataset"]["test_quote_coverage"],
        "sources": metrics, "paired_roi_fixtures": len(paired_ids),
        "worker_errors": {k: v[-1000:] for k, v in worker_errors.items()},
        "report": str(report_path), "journal": str(journal_path),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
