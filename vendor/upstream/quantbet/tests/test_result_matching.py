import json
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from quantbet.multileague import available_units
from quantbet.result_matching import reconcile
from quantbet.season_runner import SCHEMA, encoded

K = datetime(2026, 11, 29, 0, 0, tzinfo=UTC)
NOW = K + timedelta(days=1)


def fixture(
    event="event", minutes=0, home="Arsenal", away="Chelsea", league="EPL", season="2026-27"
):
    return dict(
        event_id=event,
        league=league,
        season=season,
        home=home,
        away=away,
        kickoff_at=(K + timedelta(minutes=minutes)).isoformat(),
        stage="fixture",
    )


def scoreboard(minutes=0, score=(2, 1), known=NOW, extra=None):
    games = {"espn-1": [(K + timedelta(minutes=minutes)).isoformat(), "Arsenal", "Chelsea", *score]}
    games.update(extra or {})
    return {"EPL": (dict(sport="eng.1", known_at=known.isoformat(), events=games), "a" * 64)}


def paper(con, event="event"):
    early = dict(fixture(event), stage="early", price_h=3.0, price_d=3.0, price_a=4.0)
    d = dict(
        fixture_id=event,
        policy="legacy",
        early=early,
        home="Arsenal",
        away="Chelsea",
        scheduled_kickoff=K.isoformat(),
        selection=0,
        decision="paper",
        paper_units=2,
    )
    con.execute(
        "insert into decisions values(?,?,?,?)", (event, "legacy", K.isoformat(), encoded(d))
    )


@pytest.fixture
def ledger():
    with sqlite3.connect(":memory:") as con:
        con.executescript(SCHEMA)
        paper(con)
        yield con


def run(con, rows, boards, epl=(), at=NOW):
    reconcile(con, rows, boards, (NOW.isoformat(), "b" * 64, epl), {}, at)
    return con.execute(
        "select reason,review from settlement_checks where event_id='event'"
    ).fetchone()


@pytest.mark.parametrize("listed,score", [(5, 0), (0, -5), (2, 5), (-2, -3)])
def test_small_clock_edits_idempotent_and_auditable(ledger, listed, score):
    before = ledger.execute("select * from decisions").fetchall()
    boards = scoreboard(score)
    for at in (NOW, NOW + timedelta(minutes=1)):
        assert run(ledger, [fixture(minutes=listed)], boards, at=at) == ("MATCHED", 0)
    result, proof = ledger.execute(
        "select e.payload,p.detail from evaluations e join settlement_proofs p "
        "on p.event_id=e.event_id and p.policy=e.policy and p.result_hash=e.evidence_hash"
    ).fetchone()
    assert json.loads(result) == dict(hg=2, ag=1, outcome=0, pnl_units=4.0)
    assert json.loads(proof)["verified_at"] == NOW.isoformat()
    assert json.loads(proof)["sources"][0]["source_event_id"] == "espn-1"
    assert ledger.execute("select count(*) from evaluations").fetchone() == (1,)
    assert available_units(ledger) == 104
    assert ledger.execute("select * from decisions").fetchall() == before


@pytest.mark.parametrize(
    "roster,boards,reason",
    [
        ([fixture(minutes=6)], scoreboard(), "KICKOFF_CHANGED"),
        ([fixture(minutes=1440)], scoreboard(), "KICKOFF_CHANGED"),
        ([fixture(minutes=5)], scoreboard(-1), "SCORE_KICKOFF_DIFFERS"),
        ([fixture()], scoreboard(20), "SCORE_KICKOFF_DIFFERS"),
        ([fixture(away="Liverpool")], scoreboard(), "FIXTURE_IDENTITY_CHANGED"),
        ([fixture(home="Chelsea", away="Arsenal")], scoreboard(), "FIXTURE_IDENTITY_CHANGED"),
        ([fixture(season="2025-26")], scoreboard(), "FIXTURE_IDENTITY_CHANGED"),
        ([fixture(league="another competition")], scoreboard(), "FIXTURE_IDENTITY_CHANGED"),
        ([fixture(), fixture(minutes=5)], scoreboard(), "AMBIGUOUS_FIXTURE"),
        ([fixture(), fixture("replacement")], scoreboard(), "AMBIGUOUS_FIXTURE"),
        ([], scoreboard(), "FIXTURE_MISSING"),
        (
            [fixture()],
            scoreboard(extra={"espn-2": [K.isoformat(), "Arsenal", "Chelsea", 2, 1]}),
            "AMBIGUOUS_SCORE",
        ),
    ],
)
def test_does_not_guess_when_identity_is_uncertain(ledger, roster, boards, reason):
    assert run(ledger, roster, boards) == (reason, 1)
    assert available_units(ledger) == 98
    assert ledger.execute("select count(*) from evaluations").fetchone() == (0,)


def test_replacement_cannot_claim_score_from_an_absent_decision(ledger):
    paper(ledger, event="removed")
    assert run(ledger, [fixture()], scoreboard()) == ("AMBIGUOUS_FIXTURE", 1)


def test_late_and_future_scores_are_retried(ledger):
    assert run(ledger, [fixture()], scoreboard(), at=K - timedelta(minutes=1)) == (
        "AWAITING_KICKOFF",
        0,
    )
    assert run(ledger, [fixture()], scoreboard(known=NOW + timedelta(hours=1))) == (
        "WAITING_FOR_SCORE",
        0,
    )
    assert run(ledger, [fixture()], {}) == ("WAITING_FOR_SCORE", 0)
    assert run(ledger, [fixture()], scoreboard()) == ("MATCHED", 0)


def test_disagreements_after_settlement_reserve_stake_then_retry(ledger):
    row = K, "Arsenal", "Chelsea", 1, 0
    assert run(ledger, [fixture()], scoreboard()) == ("MATCHED", 0)
    assert run(ledger, [fixture()], scoreboard(), [row]) == ("SOURCES_DISAGREE", 1)
    assert available_units(ledger) == 98
    assert run(ledger, [fixture()], scoreboard(), [(*row[:3], 2, 1)]) == ("MATCHED", 0)
    assert available_units(ledger) == 104
    run(ledger, [fixture()], scoreboard(score=(1, 0)), [row])
    assert ledger.execute("select count(*) from evaluations").fetchone() == (2,)
    assert available_units(ledger) == 98


def test_late_refresh_revisits_missing_days_beyond_initial_lookback(tmp_path):
    from quantbet.competition_scores import pending_dates

    path = tmp_path / "ledger.sqlite"
    with sqlite3.connect(path) as con:
        con.executescript(SCHEMA)
        paper(con)
        run(con, [fixture()], {})
    expected = {K.date() + timedelta(days=n) for n in (-1, 0, 1)}
    assert pending_dates(path, NOW + timedelta(days=10)) == {"eng.1": expected}
    with sqlite3.connect(path) as con:
        run(con, [fixture()], scoreboard())
    assert pending_dates(path, NOW + timedelta(days=10)) == {}


def test_verified_result_survives_listing_expiry_and_still_sees_corrections(ledger):
    assert run(ledger, [fixture(minutes=5)], scoreboard()) == ("MATCHED", 0)
    assert run(ledger, [], scoreboard()) == ("MATCHED", 0)
    assert available_units(ledger) == 104
    run(ledger, [], scoreboard(score=(0, 1)))
    assert ledger.execute("select count(*) from evaluations").fetchone() == (2,)
    assert available_units(ledger) == 98


def test_missing_score_after_verification_reserves_pending_exposure(ledger):
    run(ledger, [fixture()], scoreboard())
    assert run(ledger, [fixture()], {}) == ("SCORE_WITHDRAWN", 1)
    assert available_units(ledger) == 98
    assert run(ledger, [fixture()], scoreboard()) == ("MATCHED", 0)
    assert available_units(ledger) == 104
    assert run(ledger, [fixture()], scoreboard(score=(0, 2))) == ("CONFLICTING_EVIDENCE", 1)
    assert available_units(ledger) == 98


def test_one_unproven_evaluation_cannot_fund_another_pick(ledger):
    run(ledger, [fixture()], scoreboard())
    ledger.execute("delete from settlement_proofs")
    assert available_units(ledger) == 98
