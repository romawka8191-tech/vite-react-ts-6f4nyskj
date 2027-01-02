"""Serialized read-modify-write transactions for the legacy JSON paper ledger."""

import fcntl
import json
import math
import os
import tempfile
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .config import HISTORY_FILE


def load_ledger(path: Path = HISTORY_FILE) -> list[dict]:
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        return []
    with open(path) as f:
        return json.load(f)


def _atomic_write(path: Path, history: list[dict]) -> None:
    """Write via a temp file + rename so a crash mid-write can't corrupt the
    ledger (it holds the full live track record)."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(history, f, indent=4, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


@contextmanager
def edit_ledger(path=HISTORY_FILE):
    """Lock a stable sibling for the entire read/modify/replace operation."""
    with Path(str(path) + ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        rows = load_ledger(path)
        before = json.dumps(rows, sort_keys=True)
        yield rows
        if json.dumps(rows, sort_keys=True) != before:
            _atomic_write(path, rows)


def save_ledger(history: list[dict], path: Path = HISTORY_FILE) -> None:
    with edit_ledger(path) as existing:
        existing[:] = history


def append_bet(
    bet: dict,
    stake: float,
    feature_snapshot: dict | None = None,
    path: Path = HISTORY_FILE,
) -> dict:
    if not math.isfinite(stake) or stake <= 0:
        raise ValueError("Stake must be finite and positive")
    if not (math.isfinite(bet["odds"]) and bet["odds"] > 1 and 0 <= bet["prob"] <= 1):
        raise ValueError("Invalid odds or probability")
    record = {
        "timestamp": datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S"),
        "home_team": str(bet["h_name"]),
        "home_id": int(bet["h_id"]),
        "away_team": str(bet["a_name"]),
        "away_id": int(bet["a_id"]),
        "league_id": int(bet["l_id"]),
        "date": bet.get("date", ""),
        "bet_placed": str(bet["bet"]),
        "odds_taken": float(bet["odds"]),
        "stake": float(stake),
        "model_prob": float(bet["prob"]),
        "model_ev": float(bet["ev"]),
        "status": "pending",
        "profit": 0.0,
    }
    if feature_snapshot is not None:
        record["features"] = feature_snapshot
    with edit_ledger(path) as history:
        if bet.get("fixture_id") is not None:
            fixture_id = str(bet["fixture_id"])
            if any(str(r.get("fixture_id")) == fixture_id for r in history):
                raise ValueError("Fixture already logged")
            now = datetime.now(UTC)
            if datetime.fromisoformat(bet["date"]) <= now:
                raise ValueError("Kickoff has passed")
            quote = bet.get("quote")
            if quote is not None:
                src = datetime.fromisoformat(quote["source_at"])
                observed = datetime.fromisoformat(quote["observed_at"])
                if not src <= observed <= now <= src + timedelta(minutes=15):
                    raise ValueError("Quote expired")
                index = ("Home", "Draw", "Away").index(bet["bet"])
                if (
                    not quote.get("event_id")
                    or not quote.get("book")
                    or quote.get("market") != "h2h"
                    or len(quote["odds"]) != 3
                    or quote["odds"][index] != bet["odds"]
                ):
                    raise ValueError("Quote does not match the pick")
            record.update(fixture_id=fixture_id, quote=bet.get("quote"), timestamp=now.isoformat())
        history.append(record)
    return record
