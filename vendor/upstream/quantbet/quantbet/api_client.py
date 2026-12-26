"""HTTP clients for the stats API (api-football) and the Odds API.

All requests go through one Session with retries and a hard timeout; the
original code had neither, so a single hung socket could stall the nightly
cron forever.
"""

import logging
import math
from datetime import UTC, datetime, timedelta

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .config import (
    LEAGUE_MAP,
    NAME_OVERRIDES,
    ODDS_API_KEY,
    ODDS_URL,
    REQUEST_TIMEOUT,
    STATS_API_KEY,
    STATS_URL,
)
from .epl import canon, utc
from .features import SEQ_LEN, pad_history

log = logging.getLogger(__name__)

FINISHED_STATUSES = ("FT", "AET", "PEN")

_session = requests.Session()
_session.mount(
    "https://",
    HTTPAdapter(
        max_retries=Retry(total=3, backoff_factor=1, status_forcelist=[429, 500, 502, 503])
    ),
)


def _stats_get(path: str, params: dict) -> dict:
    r = _session.get(
        f"{STATS_URL}/{path}",
        headers={"x-rapidapi-key": STATS_API_KEY},
        params=params,
        timeout=REQUEST_TIMEOUT,
    )
    r.raise_for_status()
    payload = r.json()
    if payload.get("errors"):
        raise RuntimeError("Stats provider rejected the request")
    return payload


def current_season(league_id: int, today: datetime | None = None) -> int:
    """Season label for a league. European seasons are labelled by their start
    year (a March 2026 fixture belongs to season 2025); calendar-year leagues
    (e.g. Brazilian Série A) use the year itself. Computed locally instead of
    burning an API call per league per run."""
    today = today or datetime.now(UTC)
    if LEAGUE_MAP.get(league_id, {}).get("calendar_season"):
        return today.year
    return today.year if today.month >= 7 else today.year - 1


def get_upcoming_fixtures(league_id: int, season: int, days_ahead: int = 3) -> list[dict]:
    now = datetime.now(UTC)
    data = _stats_get(
        "fixtures",
        {
            "league": league_id,
            "season": season,
            "from": now.strftime("%Y-%m-%d"),
            "to": (now + timedelta(days=days_ahead)).strftime("%Y-%m-%d"),
            "timezone": "UTC",
        },
    )
    return data.get("response", [])


def get_team_recent_stats(team_id, league_id, at):
    """Use only completed regulation matches from the same competition."""
    fixtures = _stats_get(
        "fixtures",
        {"team": team_id, "league": league_id, "last": 20, "status": "-".join(FINISHED_STATUSES)},
    ).get("response", [])
    history = {}
    for f in fixtures:
        fixture = f["fixture"]
        if f["league"]["id"] != league_id or fixture["status"]["short"] not in FINISHED_STATUSES:
            continue
        t = utc(fixture["date"])
        if t + timedelta(days=1) > at:
            continue
        score = (f.get("score") or {}).get("fulltime") or {}
        gf, ga = score.get("home"), score.get("away")
        if any(type(x) is not int or x < 0 for x in (gf, ga)):
            continue
        if team_id == f["teams"]["away"]["id"]:
            gf, ga = ga, gf
        elif team_id != f["teams"]["home"]["id"]:
            continue
        history[fixture["id"]] = (t, gf, ga)
    side = sorted(history.values())[-SEQ_LEN:]
    if not side:
        return None
    return [
        sum(3 if g > a else int(g == a) for _, g, a in side),
        sum(g - a for _, g, a in side) / len(side),
    ], pad_history([[g, a] for _, g, a in side])


def _names_match(search_name, api_name):
    return (
        canon(NAME_OVERRIDES.get(search_name, search_name)).casefold()
        == canon(NAME_OVERRIDES.get(api_name, api_name)).casefold()
    )


def exact_quote(events, home, away, kickoff, at):
    matches = [
        e
        for e in events
        if _names_match(home, e["home_team"])
        and _names_match(away, e["away_team"])
        and utc(e["commence_time"]) == kickoff
    ]
    if len(matches) != 1 or at >= kickoff or not matches[0].get("id"):
        return None
    event = matches[0]
    for book in event.get("bookmakers", []):
        markets = [m for m in book.get("markets", []) if m["key"] == "h2h"]
        if len(markets) != 1 or not book.get("key"):
            continue
        market = markets[0]
        stamp = market.get("last_update") or book.get("last_update")
        if not stamp or not timedelta() <= at - utc(stamp) <= timedelta(minutes=15):
            continue
        outcomes = market.get("outcomes", [])
        prices = {o["name"]: o["price"] for o in outcomes}
        names = (event["home_team"], "Draw", event["away_team"])
        if len(outcomes) != 3 or set(prices) != set(names):
            continue
        odds = [prices[n] for n in names]
        if all(type(o) in (float, int) and math.isfinite(o) and o > 1.01 for o in odds):
            return dict(
                event_id=event["id"],
                book=book["key"],
                market="h2h",
                source_at=stamp,
                observed_at=at.isoformat(),
                odds=odds,
            )
    return None


def get_match_odds(sport_key, home_team, away_team, kickoff):
    r = _session.get(
        f"{ODDS_URL}/{sport_key}/odds",
        params={"apiKey": ODDS_API_KEY, "regions": "us", "markets": "h2h", "oddsFormat": "decimal"},
        timeout=REQUEST_TIMEOUT,
    )
    r.raise_for_status()
    events = r.json()
    if isinstance(events, list):
        return exact_quote(events, home_team, away_team, kickoff, datetime.now(UTC))
    return None
