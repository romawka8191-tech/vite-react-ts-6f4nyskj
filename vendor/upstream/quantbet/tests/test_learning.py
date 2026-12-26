import json
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from quantbet.epl import digest
from quantbet.learning import Calibration, current, run, step, verified
from quantbet.season_runner import SCHEMA, encoded

NOW = datetime(2026, 12, 5, tzinfo=UTC)
BASE = "model-a"


@pytest.fixture
def ledger():
    with sqlite3.connect(":memory:") as con:
        con.executescript(SCHEMA)
        yield con


def settle(con, start, count, *, home_win=True, paper=True, days=5, prefix="old"):
    active, trial = current(con, BASE)
    raw = [0.42, 0.28, 0.30]
    for i in range(count):
        event = f"{prefix}-{i}"
        at = start + timedelta(days=i % days)
        kickoff = at + timedelta(hours=36)
        d = dict(
            fixture_id=event,
            decision_at=at.isoformat(),
            scheduled_kickoff=kickoff.isoformat(),
            frozen_id=BASE,
            decision="paper" if paper else "threshold_pass",
            market_probs=[0.33, 0.34, 0.33],
            early=dict(price_h=3.0, price_d=3.0, price_a=3.0),
            model_probs=active.apply(raw),
        )
        if trial or active.version:
            d["learning"] = dict(
                active=active.version,
                base_probs=raw,
                trial=trial.version if trial else None,
                trial_probs=trial.apply(raw) if trial else None,
            )
        result = encoded(dict(hg=2 if home_win else 0, ag=1, outcome=0 if home_win else 2))
        sha = digest(result.encode())
        proof = encoded(
            dict(
                fixture_id=event,
                sources=[dict(hg=2 if home_win else 0, ag=1)],
                verified_at=(kickoff + timedelta(hours=3)).isoformat(),
            )
        )
        con.execute(
            "INSERT INTO decisions VALUES (?,'policy',?,?)", (event, at.isoformat(), encoded(d))
        )
        con.execute("INSERT INTO settlement_checks VALUES (?,'policy','MATCHED',0,'{}')", (event,))
        con.execute("INSERT INTO settlement_proofs VALUES (?,'policy',?,?)", (event, sha, proof))
        con.execute(
            "INSERT INTO evaluations VALUES (?,'policy','regulation_result',?,?)",
            (event, sha, result),
        )


def test_only_unique_verified_predictions_and_no_refitting(ledger):
    settle(ledger, NOW - timedelta(days=9), 44)
    ledger.execute("UPDATE settlement_checks SET review=1 WHERE event_id='old-0'")
    ledger.execute("DELETE FROM settlement_proofs WHERE event_id='old-1'")
    ledger.execute(
        "INSERT INTO evaluations VALUES ('old-2','policy','regulation_result','conflict','{}')"
    )
    ledger.execute(
        "UPDATE decisions SET detail=json_set(detail,'$.model_probs',null) WHERE event_id='old-3'"
    )
    ledger.execute("UPDATE settlement_checks SET reason='WAITING_FOR_SCORE' WHERE event_id='old-4'")
    assert run(ledger, BASE, NOW)["fresh"] == 39
    assert run(ledger, "other", NOW)["eligible"] == 0
    ledger.execute("UPDATE settlement_checks SET review=0 WHERE event_id='old-0'")
    first = run(ledger, BASE, NOW)
    assert first["trained"] == 40
    snapshot = ledger.execute("SELECT * FROM learning_rounds").fetchall()
    assert run(ledger, BASE, NOW)["tested"] == 0
    assert ledger.execute("SELECT * FROM learning_rounds").fetchall() == snapshot
    assert current(ledger, BASE)[0] == Calibration()
    assert current(ledger, "other") == (Calibration(), None)


@pytest.mark.parametrize("better", [True, False])
def test_forward_only_promotion_and_warm_start(ledger, better):
    settle(ledger, NOW - timedelta(days=9), 40)
    run(ledger, BASE, NOW)
    original, candidate = current(ledger, BASE)
    assert candidate.apply([0.42, 0.28, 0.30])[0] > 0.42
    settle(ledger, NOW + timedelta(days=1), 49, prefix="new", home_win=better)
    later = NOW + timedelta(days=10)
    assert run(ledger, BASE, later)["tested"] == 49
    settle(ledger, NOW + timedelta(days=6), 1, prefix="extra", home_win=better)
    result = run(ledger, BASE, later)
    assert result["assessment"] == ("recommended" if better else "rejected")
    if better:
        assert run(ledger, BASE, later)["action"] == "awaiting_approval"
        assert current(ledger, BASE)[0] == original
        assert run(ledger, BASE, later, approve_trial=candidate.version)["assessment"] == "promoted"
    active, next_trial = current(ledger, BASE)
    assert active == (candidate if better else original)
    assert next_trial.version != candidate.version
    inputs = verified(ledger, BASE, later)
    new = [v for k, v in inputs.items() if not k.startswith("old-")]
    assert next_trial == Calibration(next_trial.version, **step(active, new))
    assert run(ledger, BASE, later)["tested"] == 0
    batches = [
        set(json.loads(r[0])) for r in ledger.execute("SELECT training FROM learning_rounds")
    ]
    assert len(batches) == 2 and batches[0].isdisjoint(batches[1])
    if better:
        ledger.execute("UPDATE settlement_checks SET review=1 WHERE event_id='old-5'")
        assert run(ledger, BASE, later)["invalidated"] == [1, 2]
        assert current(ledger, BASE) == (original, None)


def test_pick_and_date_gates_and_disagreement_with_overall_gain(ledger):
    settle(ledger, NOW - timedelta(days=10), 40)
    run(ledger, BASE, NOW)
    after = NOW + timedelta(days=1)
    later = NOW + timedelta(days=10)
    settle(ledger, after, 75, prefix="pass", paper=False)
    assert run(ledger, BASE, later)["action"] == "testing"
    settle(ledger, after, 25, prefix="loss", home_win=False, days=1)
    assert run(ledger, BASE, later)["pick_dates"] == 1
    settle(ledger, after, 5, prefix="more", home_win=False)
    result = run(ledger, BASE, later)
    overall = result["metrics"]["all"]
    assert overall["candidate"]["log_loss"] < overall["active"]["log_loss"]
    assert result["assessment"] == "rejected"


def test_market_superior_prevents_promotion(ledger):
    settle(ledger, NOW - timedelta(days=10), 40)
    run(ledger, BASE, NOW)
    settle(ledger, NOW + timedelta(days=1), 50, prefix="test")
    ledger.execute(
        """update decisions set detail=json_set(detail,'$.market_probs',json('[0.9,0.05,0.05]')) where event_id like 'test-%'"""
    )
    assert run(ledger, BASE, NOW + timedelta(days=12))["assessment"] == "rejected"


def test_improvement_does_not_automatically_promote(ledger):
    settle(ledger, NOW - timedelta(days=10), 40)
    run(ledger, BASE, NOW)
    settle(ledger, NOW + timedelta(days=1), 50, prefix="test")
    run(ledger, BASE, NOW + timedelta(days=12))
    assert current(ledger, BASE)[0].version == 0


def test_withdrawal_blocks_pending_approval(ledger):
    settle(ledger, NOW - timedelta(days=10), 40)
    run(ledger, BASE, NOW)
    settle(ledger, NOW + timedelta(days=1), 50, prefix="test")
    later = NOW + timedelta(days=12)
    assert run(ledger, BASE, later)["assessment"] == "recommended"
    ledger.execute("UPDATE settlement_checks set review=1 where event_id='test-1'")
    assert run(ledger, BASE, later, approve_trial=1)["action"] == "approval_blocked"
    assert current(ledger, BASE)[0].version == 0


def test_changed_parameters_block_approval(ledger):
    settle(ledger, NOW - timedelta(days=10), 40)
    run(ledger, BASE, NOW)
    settle(ledger, NOW + timedelta(days=1), 50, prefix="test")
    later = NOW + timedelta(days=12)
    assert run(ledger, BASE, later)["assessment"] == "recommended"
    ledger.execute("update learning_rounds set parameters=json_set(parameters,'$.scale',.9)")
    assert run(ledger, BASE, later, approve_trial=1)["action"] == "approval_blocked"


def test_reassessment_precedes_new_predictions(ledger):
    from quantbet.learning import review_evidence

    settle(ledger, NOW - timedelta(days=10), 40)
    run(ledger, BASE, NOW)
    ledger.execute("update settlement_checks set review=1 where event_id='old-0'")
    review_evidence(ledger, BASE, NOW)
    assert current(ledger, BASE) == (Calibration(), None)
