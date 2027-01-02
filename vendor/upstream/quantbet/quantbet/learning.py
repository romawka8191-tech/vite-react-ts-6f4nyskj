"""Incremental three-way calibration on verified, pre-match paper forecasts."""

import argparse
import json
import math
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .epl import digest, utc
from .multileague import POLICY, verified_score
from .strategy import VALUE
from .support import FROZEN


def cohort(base):
    return f"{base}/{POLICY}" if base == FROZEN else base


MIN_TRAIN = 40
MIN_TEST = 50
MIN_PICKS = 25
MIN_DATES = 5
MIN_GAIN = 0.005

# Each candidate has one fixed, forward-only trial. The promotion history doubles
# as a rollback log if a result used in a round is later disputed.
SCHEMA = """
CREATE TABLE IF NOT EXISTS learning_rounds (
    id INTEGER PRIMARY KEY, base TEXT NOT NULL, parent INTEGER NOT NULL,
    created_at TEXT NOT NULL, parameters TEXT NOT NULL, training TEXT NOT NULL,
    status TEXT NOT NULL, assessed_at TEXT, validation TEXT, metrics TEXT,
    invalidated_at TEXT
)
"""


@dataclass(frozen=True)
class Calibration:
    version: int = 0
    scale: float = 1.0
    bias: tuple = (0.0, 0.0, 0.0)

    def apply(self, probs):
        if not self.version or probs is None:
            return probs
        values = [p**self.scale * math.exp(b) for p, b in zip(probs, self.bias, strict=True)]
        total = sum(values)
        return [v / total for v in values]


def current(con, base):
    """Called inside the paper runner's transaction, before any new decisions."""
    active, trial = Calibration(), None
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='learning_rounds'").fetchone():
        return active, trial
    for version, status, raw in con.execute(
        """SELECT id,status,parameters FROM learning_rounds
           WHERE base=? AND status IN ('promoted','testing') ORDER BY id""",
        (cohort(base),),
    ):
        model = Calibration(version, **json.loads(raw))
        if status == "promoted":
            active = model
        else:
            trial = model
    return active, trial


@dataclass(frozen=True)
class Forecast:
    evidence: str
    raw: list
    outcome: int
    paper: bool
    date: str
    decided: datetime
    active: int
    trial: int | None
    actual: list
    parallel: list | None
    market: list
    trial_pick: bool


def verified(con, base, now):
    rows = con.execute("""
        SELECT d.event_id, d.decided_at, d.detail, e.evidence_hash, e.payload, p.detail
        FROM decisions d
        JOIN settlement_checks s USING(event_id,policy)
        JOIN evaluations e USING(event_id,policy)
        JOIN settlement_proofs p ON p.event_id=d.event_id AND p.policy=d.policy
            AND p.result_hash=e.evidence_hash
        WHERE s.review=0 AND s.reason='MATCHED' AND e.kind='regulation_result'
          AND (SELECT count(*) FROM evaluations x WHERE x.event_id=d.event_id
               AND x.kind='regulation_result')=1
          AND (SELECT count(*) FROM settlement_proofs x WHERE x.event_id=d.event_id AND x.policy=d.policy)=1
          AND (SELECT count(*) FROM decisions x WHERE x.event_id=d.event_id)=1
        ORDER BY d.event_id
    """)
    forecasts = {}
    for event, stamp, detail, sha, payload, proof in rows:
        d = json.loads(detail)
        if d.get("frozen_id") != base or d["model_probs"] is None:
            continue
        meta = d.get("learning", {})
        raw = meta.get("base_probs", d["model_probs"])
        decided, kickoff = utc(stamp), utc(d["scheduled_kickoff"])
        if base == FROZEN and d.get("policy") != POLICY:
            continue
        result = verified_score(event, d, sha, payload, proof)
        market = d.get("market_probs")
        if (
            not result
            or not market
            or len(market) != 3
            or not all(0 < p < 1 for p in market)
            or not math.isclose(sum(market), 1, abs_tol=1e-6)
        ):
            continue
        outcome = result["outcome"]
        expected = 0 if result["hg"] > result["ag"] else 2 if result["hg"] < result["ag"] else 1
        if not (
            d["fixture_id"] == event
            and utc(d["decision_at"]) == decided
            and decided < kickoff < utc(json.loads(proof)["verified_at"]) <= now
            and digest(payload.encode()) == sha
            and outcome == expected
            and len(raw) == 3
            and all(0 < p < 1 for p in raw)
            and math.isclose(sum(raw), 1, abs_tol=1e-6)
        ):
            continue
        forecasts[event] = Forecast(
            digest(detail.encode() + sha.encode()),
            raw,
            outcome,
            d["decision"] == "paper",
            kickoff.date().isoformat(),
            decided,
            meta.get("active", 0),
            meta.get("trial"),
            d["model_probs"],
            meta.get("trial_probs"),
            market,
            any(
                VALUE.accepts(prob, float(d["early"][key]))
                for prob, key in zip(
                    meta.get("trial_probs") or [], ("price_h", "price_d", "price_a"), strict=False
                )
            ),
        )
    return forecasts


def step(active, batch):
    # One averaged log-loss gradient step from the approved calibration. The
    # neural weights are read-only. Bound both the step and cumulative drift.
    errors = [0.0, 0.0, 0.0]
    scale_error = 0.0
    for row in batch:
        for i, prob in enumerate(active.apply(row.raw)):
            residual = (i == row.outcome) - prob
            errors[i] += residual
            scale_error += residual * math.log(row.raw[i])

    def update(value, total, low, high):
        change = max(-0.08, min(0.08, 0.5 * total / len(batch)))
        return max(low, min(high, value + change))

    return {
        "scale": update(active.scale, scale_error, 0.75, 1.25),
        "bias": [update(b, e, -0.20, 0.20) for b, e in zip(active.bias, errors, strict=True)],
    }


def scores(rows, field):
    loss = brier = 0.0
    for row in rows:
        p = getattr(row, field)
        loss -= math.log(p[row.outcome])
        brier += sum((v - (i == row.outcome)) ** 2 for i, v in enumerate(p))
    return {"log_loss": loss / len(rows), "brier": brier / len(rows)}


def assess(rows, picks, selected):
    metrics = {}
    passed = True
    for name, sample in (("all", rows), ("picks", picks), ("trial_picks", selected)):
        before, after = scores(sample, "actual"), scores(sample, "parallel")
        market = scores(sample, "market")
        metrics[name] = {"n": len(sample), "active": before, "candidate": after, "market": market}
        if after["log_loss"] >= market["log_loss"] or after["brier"] >= market["brier"]:
            passed = False
        if after["log_loss"] > before["log_loss"] - MIN_GAIN or after["brier"] >= before["brier"]:
            passed = False
    return ("recommended" if passed else "rejected"), metrics


def evidence(rows):
    return json.dumps({event: row.evidence for event, row in rows.items()}, sort_keys=True)


def review_evidence(con, base, now):
    """Caller holds a single write transaction shared with the decision runner."""
    con.execute(SCHEMA)
    stamp = now.isoformat()
    rows = verified(con, base, now)
    report = {"eligible": len(rows), "paper": sum(r.paper for r in rows.values())}
    used, invalid = set(), set()
    for version, parent, status, train, test, parameters in con.execute(
        """SELECT id,parent,status,training,validation,parameters FROM learning_rounds
           WHERE base=? ORDER BY id""",
        (cohort(base),),
    ).fetchall():
        training = json.loads(train)
        used.update(training)
        if status not in ("testing", "promoted", "recommended"):
            continue
        validation = json.loads(test or "{}")
        inputs = training | validation
        candidate = Calibration(version, **json.loads(parameters))
        changed = any(
            k in rows and candidate.apply(rows[k].raw) != rows[k].parallel for k in validation
        )
        if (
            changed
            or parent in invalid
            or any(k not in rows or rows[k].evidence != v for k, v in inputs.items())
        ):
            invalid.add(version)
            con.execute(
                "UPDATE learning_rounds SET status='invalidated',invalidated_at=? WHERE id=?",
                (stamp, version),
            )
    if invalid:
        report["invalidated"] = sorted(invalid)

    return rows, used, report


def run(con, base, now, *, approve_trial=None):
    rows, used, report = review_evidence(con, base, now)
    stamp = now.isoformat()
    pending = con.execute(
        "select id,parent from learning_rounds where base=? and status='recommended'",
        (cohort(base),),
    ).fetchall()
    active, trial = current(con, base)
    if approve_trial is not None:
        if pending != [(approve_trial, active.version)] or trial:
            return dict(report, action="approval_blocked", active=active.version)
        con.execute("update learning_rounds set status='promoted' where id=?", (approve_trial,))
        con.execute(
            "create table if not exists learning_approvals(trial integer primary key, approved_at text)"
        )
        con.execute("insert into learning_approvals values(?,?)", (approve_trial, stamp))
        active, trial = current(con, base)
        report["assessment"] = "promoted"
    elif pending:
        return dict(report, action="awaiting_approval", trial=pending[0][0], active=active.version)
    report["active"] = active.version
    if trial:
        started = utc(
            con.execute(
                "SELECT created_at FROM learning_rounds WHERE id=?", (trial.version,)
            ).fetchone()[0]
        )
        sample = {
            k: r
            for k, r in rows.items()
            if r.trial == trial.version
            and r.active == active.version
            and r.decided > started
            and r.parallel == trial.apply(r.raw)
            and r.actual == active.apply(r.raw)
        }
        picks = [r for r in sample.values() if r.paper]
        dates = len({r.date for r in picks})
        report.update(trial=trial.version, tested=len(sample), picks=len(picks), pick_dates=dates)
        selected = [r for r in sample.values() if r.trial_pick]
        report["trial_picks"] = len(selected)
        if (
            len(sample) < MIN_TEST
            or len(picks) < MIN_PICKS
            or dates < MIN_DATES
            or len(selected) < MIN_PICKS
            or len({r.date for r in selected}) < MIN_DATES
        ):
            return dict(report, action="testing")
        status, metrics = assess(sample.values(), picks, selected)
        con.execute(
            """UPDATE learning_rounds SET status=?,assessed_at=?,validation=?,metrics=?
                       WHERE id=?""",
            (status, stamp, evidence(sample), json.dumps(metrics), trial.version),
        )
        report.update(assessment=status, metrics=metrics)
        if status == "recommended":
            return dict(report, action="awaiting_approval")
        active, _ = current(con, base)
        report["active"] = active.version

    fresh = {k: r for k, r in rows.items() if k not in used}
    if len(fresh) < MIN_TRAIN:
        return dict(report, action="waiting", fresh=len(fresh))
    params = step(active, fresh.values())
    version = con.execute(
        """
        INSERT INTO learning_rounds(base,parent,created_at,parameters,training,status)
        VALUES(?,?,?,?,?,'testing')
    """,
        (cohort(base), active.version, stamp, json.dumps(params), evidence(fresh)),
    ).lastrowid
    return dict(report, action="started_trial", trial=version, trained=len(fresh), tested=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--approve-trial", type=int)
    args = parser.parse_args()
    runtime = Path(__file__).resolve().parents[1] / "models/frozen-v2-runtime.json.gz"
    base = digest(runtime.read_bytes())
    with sqlite3.connect(args.ledger.resolve().as_uri() + "?mode=rw", uri=True, timeout=15) as con:
        con.execute("BEGIN IMMEDIATE")
        report = run(con, base, datetime.now(UTC), approve_trial=args.approve_trial)
    print(json.dumps(report, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
