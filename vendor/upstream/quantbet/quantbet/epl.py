"""Completed EPL scores only. No fixture discovery, odds requests or future schedule."""

import csv
import hashlib
import io
import json
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo


def combine_sequences(home, away):
    def pad(side):
        return [[0.0, 0.0]] * (5 - len(side[-5:])) + [list(pair) for pair in side[-5:]]

    return [a + b for a, b in zip(pad(home), pad(away), strict=True)]


ALIASES = {
    "Man City": "Manchester City",
    "Man United": "Manchester United",
    "Nott'm Forest": "Nottingham Forest",
    "Nottingham Forest FC": "Nottingham Forest",
    "Brighton & Hove Albion": "Brighton",
    "Newcastle United": "Newcastle",
    "AFC Bournemouth": "Bournemouth",
    "Tottenham Hotspur": "Tottenham",
    "West Ham United": "West Ham",
    "Wolverhampton Wanderers": "Wolves",
    "Hull City": "Hull",
    "Coventry City": "Coventry",
    "Leeds United": "Leeds",
    "Ipswich Town": "Ipswich",
    "Leicester City": "Leicester",
    "Luton Town": "Luton",
}
FEATURE_VERSION = "epl-last5-regulation-neutral-importance-v1"


def canon(s):
    return ALIASES.get(s.strip(), s.strip())


def utc(s):
    t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError("timestamp requires an explicit UTC offset")
    return t.astimezone(UTC)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load_scores(paths, asof):
    """Read local football-data England E0 results files; never interpret quoted odds."""
    rows, files = {}, {}
    for path in paths:
        buf = Path(path).read_bytes()
        files[Path(path).name] = digest(buf)
        for r in csv.DictReader(io.StringIO(buf.decode("utf-8-sig"))):
            if r["Div"] != "E0" or not (r["FTHG"].isdigit() and r["FTAG"].isdigit()):
                continue
            kickoff = (
                datetime.strptime(r["Date"] + " " + r["Time"], "%d/%m/%Y %H:%M")
                .replace(tzinfo=ZoneInfo("Europe/London"))
                .astimezone(UTC)
            )
            # Conservative proxy for HISTORICAL reconstruction, never a live receipt.
            if kickoff + timedelta(days=1) > asof:
                continue
            score = tuple(map(int, (r["FTHG"], r["FTAG"])))
            if r["FTR"] != ("H" if score[0] > score[1] else "A" if score[0] < score[1] else "D"):
                raise ValueError("result and regulation score disagree")
            key = (kickoff, canon(r["HomeTeam"]), canon(r["AwayTeam"]))
            if key in rows and rows[key] != score:
                raise ValueError(f"conflicting result: {key}")
            rows[key] = score
    return [(*key, *rows[key]) for key in sorted(rows)], files


def features(rows, home, away, at):
    sides = defaultdict(list)
    for kick, h, a, hg, ag in rows:
        if kick + timedelta(days=1) > at:
            continue
        if h in (home, away):
            sides[h].append((kick.isoformat(), h, a, hg, ag, hg, ag))
        if a in (home, away):
            sides[a].append((kick.isoformat(), h, a, hg, ag, ag, hg))
    hs, aw = sides[home][-5:], sides[away][-5:]

    def summary(side):
        pts = sum(3 if x[-2] > x[-1] else int(x[-2] == x[-1]) for x in side)
        gd = sum(x[-2] - x[-1] for x in side) / max(1, len(side))
        return pts, gd

    hp, hg = summary(hs)
    ap, ag = summary(aw)
    return {
        "raw": [hp, ap, hg, ag],
        "seq": combine_sequences([x[-2:] for x in hs], [x[-2:] for x in aw]),
        "home_history": hs,
        "away_history": aw,
        "feature_version": FEATURE_VERSION,
    }


def serialize(rows):
    return [[k.isoformat(), h, a, hg, ag] for k, h, a, hg, ag in rows]


def load_snapshot(path):
    snap = json.loads(Path(path).read_bytes())
    if snap["schema"] != "epl-results-v1":
        raise ValueError("unknown results snapshot")
    rows = [(utc(k), h, a, hg, ag) for k, h, a, hg, ag in snap["rows"]]
    return snap, sorted(rows)


def snapshot(paths, out):
    from datetime import datetime

    now = datetime.now(UTC)
    rows, files = load_scores(paths, now)
    if not rows:
        raise ValueError("no completed results")
    obj = {
        "schema": "epl-results-v1",
        "known_at": now.isoformat(),
        "source_sha256": files,
        "rows": serialize(rows),
    }
    out = Path(out)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, separators=(",", ":")))
    tmp.replace(out)
    return obj
