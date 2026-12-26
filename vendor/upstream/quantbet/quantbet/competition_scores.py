"""Completed regulation scores by competition. The EPL scoreboard supplements settlement."""

import gzip
import hashlib
import json
import os
import sqlite3
import tempfile
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

SPORTS = {
    "Turkish Süper Lig": ("203", "tur.1"),
    "Brazilian Série A": ("71", "bra.1"),
    "UEFA Champions League": ("2", "uefa.champions"),
    "UEFA Europa League": ("3", "uefa.europa"),
}


SCOREBOARDS = {league: sport for league, (_, sport) in SPORTS.items()} | {"EPL": "eng.1"}


def read_day(sport, day):
    url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{sport}/scoreboard?dates={day:%Y%m%d}"
    for attempt in range(3):
        try:
            with urlopen(url, timeout=20) as response:
                raw = response.read(5000001)
            break
        except (URLError, TimeoutError):
            if attempt == 2:
                raise
            time.sleep(2**attempt)
    if len(raw) > 5000000:
        raise ValueError("Oversized scoreboard")
    if raw.startswith(b"\x1f\x8b"):
        raw = gzip.decompress(raw)
    data = json.loads(raw)
    if not any(league.get("slug") == sport for league in data["leagues"]):
        raise ValueError(f"Unexpected competition for {sport}")
    rows = {}
    for event in data["events"]:
        (c,) = event["competitions"]
        status = c["status"]
        if not status["type"]["completed"]:
            continue
        sides = {t["homeAway"]: t for t in c["competitors"]}
        h, a = sides["home"], sides["away"]
        if status["type"]["name"] == "STATUS_FULL_TIME" and status["period"] == 2:
            hg, ag = int(h["score"]), int(a["score"])
        else:
            # After extra time or penalties, use only explicit first/second-half goals.
            def regulation(team):
                parts = {p.get("period"): p.get("value") for p in team.get("linescores", [])}
                if any(
                    type(parts.get(i)) not in (float, int) or int(parts[i]) != parts[i]
                    for i in (1, 2)
                ):
                    return None
                return int(parts[1] + parts[2])

            if status["type"]["name"] not in (
                "STATUS_FINAL_AET",
                "STATUS_FINAL_PEN",
                "STATUS_FULL_PEN",
                "STATUS_FULL_AET",
            ):
                continue
            hg, ag = regulation(h), regulation(a)
            if hg is None or ag is None:
                continue
        if min(hg, ag) < 0 or h["team"]["id"] == a["team"]["id"]:
            raise ValueError("Invalid regulation result")
        rows[event["id"]] = [
            c["date"],
            h["team"]["displayName"],
            a["team"]["displayName"],
            hg,
            ag,
        ]
    return rows


def atomic(path, raw):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def pending_dates(ledger, now, *, include_matched=False):
    """Rotate through late results after they have fallen outside the rolling refresh."""
    if not ledger or not Path(ledger).exists():
        return {}
    days = {}
    with sqlite3.connect(Path(ledger).resolve().as_uri() + "?mode=ro", uri=True) as con:
        if not con.execute("select 1 from sqlite_master where name='settlement_checks'").fetchone():
            return {}
        for league, scheduled, reason in con.execute("""
            select json_extract(d.detail,'$.early.league'), json_extract(d.detail,'$.scheduled_kickoff'), c.reason
            from decisions d join settlement_checks c using(event_id,policy)
            where c.reason in ('WAITING_FOR_SCORE','SCORE_WITHDRAWN','MATCHED','SOURCES_DISAGREE')
        """):
            if (reason == "MATCHED") != include_matched:
                continue
            day = datetime.fromisoformat(scheduled.replace("Z", "+00:00")).astimezone(UTC).date()
            if league in SCOREBOARDS and day < now.date() - timedelta(days=2):
                days.setdefault(SCOREBOARDS[league], set()).add(day)
    # Up to three older scoreboard dates per sport per six-hour refresh.
    rotation = int(now.timestamp()) // (86400 if include_matched else 21600)
    result = {}
    for sport, dates in days.items():
        ordered = sorted(dates)
        result[sport] = {ordered[rotation % len(ordered)] + timedelta(days=n) for n in (-1, 0, 1)}
    return result


def merge_completed(previous, received, interior_days):
    """Only retire omissions on fully covered days, away from timezone edges."""
    omitted = {
        eid: v
        for eid, v in previous.items()
        if eid not in received
        and datetime.fromisoformat(v[0]).astimezone(UTC).date().isoformat() in interior_days
    }
    return {**{eid: v for eid, v in previous.items() if eid not in omitted}, **received}, omitted


def refresh_one(root, sport, older_dates=()):
    latest = root / (sport + ".json")
    today = datetime.now(UTC).date()
    previous = json.loads(latest.read_bytes()) if latest.exists() else {}
    first = (
        date.fromisoformat(previous["through"]) - timedelta(days=3)
        if previous
        else today - timedelta(days=14 if sport == "eng.1" else 100)
    )
    # The feed's calendar day need not equal UTC kickoff day. Key by ESPN event ID.
    rows = previous.get("events", {}).copy()
    dates = {first + timedelta(days=n) for n in range((today - first).days + 1)}
    dates.update(older_dates)
    received = {}
    for day in sorted(dates):
        received.update(read_day(sport, day))
    interior = {
        d.isoformat()
        for d in dates
        if d - timedelta(days=1) in dates and d + timedelta(days=1) in dates
    }
    rows, missing = merge_completed(rows, received, interior)
    withdrawn = {**previous.get("withdrawn", {}), **missing}
    for event in received:
        withdrawn.pop(event, None)
    if not rows and not withdrawn:
        raise ValueError(f"No completed regulation scores for {sport}")
    observed = datetime.now(UTC).isoformat()
    last_seen = dict(previous.get("last_seen", {}))
    for event in received:
        last_seen[event] = observed
    raw = json.dumps(
        dict(
            source="ESPN scoreboard",
            last_seen=last_seen,
            sport=sport,
            known_at=datetime.now(UTC).isoformat(),
            through=today.isoformat(),
            events=rows,
            withdrawn=withdrawn,
        ),
        separators=(",", ":"),
        sort_keys=True,
    ).encode()
    target = root / "snapshots" / (hashlib.sha256(raw).hexdigest() + ".json")
    target.parent.mkdir(exist_ok=True)
    if not target.exists():
        atomic(target, raw)
    atomic(latest, raw)
    print(sport, len(rows), "completed regulation scores", flush=True)


def refresh(directory, ledger=None):
    from concurrent.futures import ThreadPoolExecutor

    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)
    older = pending_dates(ledger, now)
    # Audit one settled day per sport periodically, with timezone guard days.
    if now.hour == 4:
        audit = pending_dates(ledger, now, include_matched=True)
        for sport, days in audit.items():
            older.setdefault(sport, set()).update(days)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(
            pool.map(
                lambda sport: refresh_one(root, sport, older.get(sport, ())), SCOREBOARDS.values()
            )
        )


if __name__ == "__main__":
    import sys

    refresh(sys.argv[1])
