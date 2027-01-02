"""Build the historical odds dataset used by the backtest.

Walks each league season chronologically, tracks rolling 5-match form, and —
for matches inside the target window — fetches a pre-kickoff (T-2h) odds
snapshot from the Odds API's paid /historical endpoint. Matches without
5 games of prior form or without clean odds are skipped.

Note: historical odds credits are expensive; the window below is deliberately
narrow. Widen START/END only when you mean to spend the credits.
"""

import json
import logging
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import requests

from .api_client import exact_quote
from .config import (
    HISTORICAL_ODDS_JSON,
    LEAGUE_MAP,
    MAPPINGS_FILE,
    ODDS_API_KEY,
    REQUEST_TIMEOUT,
    STATS_API_KEY,
    STATS_URL,
)
from .epl import utc
from .features import Outcome, result_from_goals

log = logging.getLogger(__name__)

START = "2024-09-01"
END = "2024-10-31"
SEASON = 2024
FORM_WINDOW = 5


def get_finished_fixtures(league_id: int, season: int) -> list[dict]:
    r = requests.get(
        f"{STATS_URL}/fixtures",
        headers={"x-rapidapi-key": STATS_API_KEY},
        params={"league": league_id, "season": season},
        timeout=REQUEST_TIMEOUT,
    )
    r.raise_for_status()
    if r.json().get("errors"):
        raise RuntimeError("Stats provider rejected request")
    games = [
        g
        for g in r.json().get("response", [])
        if g["fixture"]["status"]["short"] in ("FT", "AET", "PEN")
    ]
    games.sort(key=lambda g: g["fixture"]["timestamp"])
    return games


def get_historical_odds(sport_key: str, home: str, away: str, kickoff_iso: str) -> dict | None:
    """1X2 odds snapshot two hours before kickoff."""
    kickoff = utc(kickoff_iso)
    asof = kickoff - timedelta(hours=2)
    snap = asof.strftime("%Y-%m-%dT%H:%M:%SZ")

    try:
        r = requests.get(
            f"https://api.the-odds-api.com/v4/historical/sports/{sport_key}/odds",
            params={
                "apiKey": ODDS_API_KEY,
                "regions": "eu",
                "markets": "h2h",
                "date": snap,
                "oddsFormat": "decimal",
            },
            timeout=REQUEST_TIMEOUT,
        )
        if r.status_code == 429:
            raise RuntimeError("Rate limit reached during historical collection")
        r.raise_for_status()
        body = r.json()
        if not body.get("timestamp") or utc(body["timestamp"]) > asof:
            raise ValueError("Unverified historical timestamp")
        return exact_quote(body["data"], home, away, kickoff, asof)
    except requests.RequestException:
        raise RuntimeError("Historical collection aborted") from None


def build() -> None:
    print(f"Building historical odds dataset: {START} .. {END}")
    with open(MAPPINGS_FILE) as f:
        team_map = json.load(f)["teams"]

    coverage = {}
    seen = set()
    dataset = []
    odds_calls = 0

    for league_id, info in LEAGUE_MAP.items():
        games = get_finished_fixtures(league_id, SEASON)
        if not games:
            raise ValueError("Missing league history")
        coverage[league_id] = {"eligible": 0, "priced": 0}
        history: dict[int, list[dict]] = {}
        saved = 0

        for g in games:
            home, away = g["teams"]["home"]["name"], g["teams"]["away"]["name"]

            h_id, a_id = g["teams"]["home"]["id"], g["teams"]["away"]["id"]
            history.setdefault(h_id, [])
            history.setdefault(a_id, [])

            fulltime = (g.get("score") or {}).get("fulltime") or {}
            h_goals, a_goals = fulltime.get("home"), fulltime.get("away")
            if any(type(v) is not int or v < 0 for v in (h_goals, a_goals)):
                raise ValueError("Missing regulation score")
            # Canonical encoding: 0=Home, 1=Draw, 2=Away — matching the model,
            # the training CSV and the odds array ordering.
            label = int(result_from_goals(h_goals, a_goals))

            fixture = g["fixture"]
            if fixture["id"] in seen:
                raise ValueError("Duplicate fixture")
            seen.add(fixture["id"])
            kickoff = utc(fixture["date"])
            date = kickoff.date().isoformat()
            cutoff = kickoff - timedelta(hours=26)
            h_form = [m for m in history[h_id] if m["kickoff"] <= cutoff][-FORM_WINDOW:]
            a_form = [m for m in history[a_id] if m["kickoff"] <= cutoff][-FORM_WINDOW:]
            if (
                len(h_form) >= FORM_WINDOW
                and len(a_form) >= FORM_WINDOW
                and START <= date <= END
                and home in team_map
                and away in team_map
            ):
                coverage[league_id]["eligible"] += 1
                quote = get_historical_odds(info["key"], home, away, g["fixture"]["date"])
                odds_calls += 1
                if quote:
                    odds = quote["odds"]
                    coverage[league_id]["priced"] += 1
                    dataset.append(
                        {
                            "features": {
                                "h_id": team_map[home],
                                "a_id": team_map[away],
                                "l_id": league_id,
                                "h_pts": sum(m["pts"] for m in h_form),
                                "h_gd": sum(m["gd"] for m in h_form) / FORM_WINDOW,
                                "a_pts": sum(m["pts"] for m in a_form),
                                "a_gd": sum(m["gd"] for m in a_form) / FORM_WINDOW,
                                "h_imp": 0.5,
                                "a_imp": 0.5,
                            },
                            "label": label,
                            "quote": quote,
                            "fixture_id": g["fixture"]["id"],
                            "odds": odds,
                            "meta": f"{home} vs {away} ({date})",
                        }
                    )
                    saved += 1
                time.sleep(0.5)  # respect rate limits

            h_pts = 3 if label == Outcome.HOME else (1 if label == Outcome.DRAW else 0)
            a_pts = 3 if label == Outcome.AWAY else (1 if label == Outcome.DRAW else 0)
            history[h_id].append({"kickoff": kickoff, "pts": h_pts, "gd": h_goals - a_goals})
            history[a_id].append({"kickoff": kickoff, "pts": a_pts, "gd": a_goals - h_goals})

        print(f"  {info['name']}: {saved} matches with odds")

    if not dataset:
        raise ValueError(f"Empty historical collection {coverage}")
    complete = all(v["eligible"] and v["priced"] == v["eligible"] for v in coverage.values())
    dataset.sort(key=lambda r: (r["meta"][-11:-1], r["meta"]))
    dest = Path(HISTORICAL_ODDS_JSON).parent / datetime.now(UTC).strftime("odds-%Y%m%dT%H%M%S%fZ")
    dest.mkdir()
    (dest / "coverage.json").write_text(json.dumps(coverage, indent=2))
    raw = json.dumps(dataset, indent=2, allow_nan=False)
    draft = dest / "incomplete.json"
    draft.write_text(raw)
    if not complete:
        raise ValueError(f"Partial historical collection retained for review in {dest}")
    draft.replace(dest / "prices.json")
    print(f"{len(dataset)} games in {dest} after {odds_calls} requests")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    build()
