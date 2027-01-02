"""Run against the staged QuantBet release with the QuantData dashboard importable."""

import json
import sqlite3
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from quantbet.competition_scores import SPORTS
from quantbet.learning import Calibration
from quantbet.multileague import POLICY, available_units, size_pick
from quantbet.season_runner import FIELDS, SCHEMA, tick

try:
    from quantdata.quantbet_view import export, report
except ModuleNotFoundError as exc:
    if exc.name != "quantdata":
        raise
    export = None


class PaperPolicyTest(unittest.TestCase):
    def test_one_pick_per_fixture_across_policies_and_variable_settlement(self):
        with tempfile.TemporaryDirectory() as temp:
            self.exercise(Path(temp))

    def test_trial_is_logged_but_only_the_approved_probabilities_drive_stakes(self):
        active = Calibration(1, 1.0, (-0.02, 0.01, 0.01))
        trial = Calibration(2, 1.0, (0.08, -0.04, -0.04))
        with (
            tempfile.TemporaryDirectory() as temp,
            patch("quantbet.season_runner.current", return_value=(active, trial)),
        ):
            self.exercise(Path(temp), active, trial)

    def exercise(self, root, active=None, trial=None):
        active = active or Calibration()
        now = datetime(2026, 11, 26, 12, tzinfo=UTC)
        kick = now + timedelta(hours=36)
        old = (now - timedelta(days=9)).isoformat()
        feed, sql, ledger = (root / n for n in ("feed.sqlite", "feed.sql", "ledger.sqlite"))
        sql.write_text("select * from evidence")
        cols = sorted(FIELDS)
        fixtures = [
            ("EPL", "Arsenal", "Chelsea"),
            ("Turkish Süper Lig", "Galatasaray", "Trabzonspor"),
            ("Brazilian Série A", "Flamengo", "Palmeiras"),
            ("UEFA Champions League", "Real Madrid", "Arsenal"),
            ("UEFA Europa League", "Juventus", "Celtic"),
        ]
        with sqlite3.connect(feed) as c:
            c.execute("create table evidence(" + ",".join(cols) + ")")
            for idx, (lg, home, away) in enumerate(fixtures):
                fid = str(idx)
                row = dict.fromkeys(cols)
                row.update(
                    event_id=fid,
                    league=lg,
                    season="2026" if idx == 2 else "2026-27",
                    home=home,
                    away=away,
                    kickoff_at=kick.isoformat(),
                    stage="fixture",
                )

                def insert(row=row):
                    c.execute(
                        "insert into evidence values(" + ",".join("?" for _ in cols) + ")",
                        [row[col] for col in cols],
                    )

                insert()
                row.update(
                    stage="early",
                    observation_id=fid + "-early",
                    raw_sha256="a" * 64,
                    mode="recorded",
                    book="pinnacle",
                    market="1x2_regulation",
                    available_at=now.isoformat(),
                    received_at=now.isoformat(),
                    source_at=now.isoformat(),
                    price_h=3 + idx / 4,
                    price_d=2,
                    price_a=2,
                )
                insert()
                close = kick - timedelta(minutes=5, seconds=5)
                row.update(
                    stage="t5",
                    observation_id=fid + "-t5",
                    available_at=close.isoformat(),
                    received_at=close.isoformat(),
                    source_at=close.isoformat(),
                )
                insert()
                scores = [[old, home, away, 1, 0]]
                if lg == "EPL":
                    (root / "latest.json").write_text(
                        json.dumps(
                            dict(
                                schema="epl-results-v1",
                                known_at=now.isoformat(),
                                rows=scores,
                            )
                        )
                    )
                else:
                    sport = SPORTS[lg][1]
                    (root / (sport + ".json")).write_text(
                        json.dumps(
                            dict(
                                sport=sport,
                                known_at=now.isoformat(),
                                events={"old": scores[0]},
                            )
                        )
                    )
        # Independent of whether today's model happens to pick these artificial prices.
        called = set()

        def probs(model, h, a, feat, league_id="39"):
            called.add(league_id)
            return [0.40, 0.30, 0.30]

        def run(at):
            return tick(feed, sql, ledger, root / "latest.json", clock=lambda: at)

        with patch("quantbet.paper_model.Runtime.predict", probs):
            self.assertEqual(run(now)["new_decisions"], 5)
            self.assertEqual(run(now)["new_decisions"], 0)
        self.assertEqual(called, {"39", "203", "71", "2", "3"})
        with sqlite3.connect(ledger) as c:
            ds = [
                json.loads(r[0])
                for r in c.execute("select detail from decisions order by event_id")
            ]
            stakes = [d["paper_units"] for d in ds]
            self.assertEqual(stakes[0], 2.23 if active.version else 2.5)
            self.assertEqual(len(set(stakes)), 5)
            self.assertAlmostEqual(available_units(c), 100 - sum(stakes))
            for d in ds:
                raw = [0.40, 0.30, 0.30]
                self.assertEqual(d["learning"]["base_probs"], raw)
                self.assertEqual(d["model_probs"], active.apply(raw))
                self.assertEqual(d["learning"]["trial_probs"], trial.apply(raw) if trial else None)
                self.assertEqual(d["learning"]["active"], active.version)
                self.assertEqual(d["policy"], POLICY)
                self.assertLessEqual(d["paper_units"], d["staking"]["available_before"] * 0.025)
        after = kick + timedelta(days=2)
        for idx, (lg, h, a) in enumerate(fixtures):
            final = [kick.isoformat(), h, a, 2 if idx % 2 == 0 else 0, 1]
            path = root / ("latest.json" if lg == "EPL" else SPORTS[lg][1] + ".json")
            snap = json.loads(path.read_text())
            if lg == "EPL":
                snap["rows"].append(final)
            else:
                snap["events"]["final"] = final
            snap["known_at"] = after.isoformat()
            path.write_text(json.dumps(snap))
        run(after)
        run(after)
        wins = sum(stakes[i] * (2 + i / 4) for i in [0, 2, 4])
        expected = wins - stakes[1] - stakes[3]
        if export:
            export(ledger, root / "published")
            view = report(root / "published", at=after)
            self.assertEqual(view["summary"]["invalid_records"], 0)
            self.assertEqual(view["summary"]["settled"], 5)
            self.assertEqual(view["summary"]["clv_count"], 5)
            self.assertAlmostEqual(view["summary"]["pnl_units"], expected)
        with sqlite3.connect(ledger) as c:
            self.assertAlmostEqual(available_units(c), 100 + expected)
            balances = c.execute(
                "select available_before,stake,available_after from balance_history order by id"
            ).fetchall()
            self.assertEqual(len(balances), 5)
            for before, stake, after_balance in balances:
                self.assertAlmostEqual(before - stake, after_balance)
        # The live migration must keep a v1 decision unique during an eligible window.
        with sqlite3.connect(ledger) as c:
            d = ds[0]
            d["policy"] = "epl-2627-early-v1"
            d["paper_units"] = 1
            c.execute(
                "update decisions set policy=?,detail=? where event_id='0'",
                (d["policy"], json.dumps(d)),
            )
        self.assertEqual(run(now)["new_decisions"], 0)

    def test_available_cash_excludes_unsettled_and_ambiguous_results(self):
        with sqlite3.connect(":memory:") as c:
            c.executescript(SCHEMA)
            c.execute(
                "insert into decisions values('a','legacy','t',?)",
                (json.dumps(dict(decision="paper", paper_units=1)),),
            )
            self.assertEqual(available_units(c), 99)
            for h, pnl in [("first", 2.5), ("revision", -1)]:
                c.execute(
                    "insert into evaluations values('a','legacy','regulation_result',?,?)",
                    (h, json.dumps(dict(pnl_units=pnl))),
                )
            self.assertEqual(available_units(c), 99)
        self.assertEqual(size_pick(0, 0.6, 2)[0], 0)
        self.assertEqual(size_pick(100, 0.30, 4)[0], 1.66)


if __name__ == "__main__":
    unittest.main()
