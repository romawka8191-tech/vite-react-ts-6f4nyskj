import csv
import gzip
import hashlib
import importlib.util
import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("qba_multisport_benchmark", ROOT / "multisport_benchmark.py")
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


def row(match_id, kickoff, sport="soccer", league="Premier League", outcome="H",
        home_score="2", away_score="1", home="50", draw="30", away="20"):
    return {
        "match_id": str(match_id),
        "kickoff_utc": kickoff,
        "sport": sport,
        "league": league,
        "outcome": outcome,
        "home_score": home_score,
        "away_score": away_score,
        "implied_prob_home_pct": home,
        "implied_prob_draw_pct": draw,
        "implied_prob_away_pct": away,
    }


class MultiSportBenchmarkTests(unittest.TestCase):
    def test_audits_three_way_and_two_way_markets_separately(self):
        rows = [
            row(1, "2026-01-01T12:00:00Z"),
            row(2, "2026-01-02T12:00:00Z", sport="basketball", league="NBA",
                outcome="A", home_score="90", away_score="95",
                home="45", draw="", away="55"),
        ]
        by_sport, audit = MOD.audit_rows(rows)
        self.assertEqual(audit["eligibleRows"], 2)
        self.assertEqual(set(by_sport), {"soccer", "basketball"})
        self.assertIn("D", by_sport["soccer"][0]["probabilities"])
        self.assertNotIn("D", by_sport["basketball"][0]["probabilities"])

    def test_rejects_duplicate_ids_score_mismatch_and_bad_probability_sum(self):
        rows = [
            row(1, "2026-01-01T12:00:00Z"),
            row(1, "2026-01-02T12:00:00Z"),
            row(2, "2026-01-03T12:00:00Z", outcome="A", home_score="2", away_score="1"),
            row(3, "2026-01-04T12:00:00Z", home="80", draw="10", away="5"),
        ]
        _, audit = MOD.audit_rows(rows)
        self.assertEqual(audit["eligibleRows"], 1)
        self.assertEqual(audit["rejectedRows"]["duplicate_match_id"], 1)
        self.assertEqual(audit["rejectedRows"]["score_outcome_mismatch"], 1)
        self.assertEqual(audit["rejectedRows"]["probability_sum_out_of_range"], 1)

    def test_chronological_per_sport_split_and_market_metrics(self):
        rows = []
        for i in range(30):
            outcome = "H" if i % 2 == 0 else "A"
            rows.append(row(i, f"2026-01-{(i % 28) + 1:02d}T12:00:00Z",
                            outcome=outcome, home_score="2" if outcome == "H" else "0",
                            away_score="0" if outcome == "H" else "2"))
        by_sport, _ = MOD.audit_rows(rows)
        result = MOD.evaluate(by_sport)
        sport = result["sports"]["soccer"]
        self.assertEqual(sport["status"], "evaluated")
        self.assertGreater(sport["train"]["matches"], 0)
        self.assertGreater(sport["test"]["matches"], 0)
        self.assertLess(sport["test"]["matches"], 30)
        self.assertIn("logLoss", sport["test"])
        self.assertNotIn("roi", sport["test"])

    def test_rejects_unpinned_checksum(self):
        rows = [row(1, "2026-01-01T12:00:00Z")]
        fields = list(rows[0].keys())
        with tempfile.TemporaryDirectory() as temp:
            path = pathlib.Path(temp) / "dataset.csv.gz"
            with gzip.open(path, "wt", encoding="utf-8", newline="") as output:
                writer = csv.DictWriter(output, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)
            original_expected = MOD.EXPECTED_SHA256
            MOD.EXPECTED_SHA256 = "0" * 64
            try:
                with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                    MOD.run(path)
            finally:
                MOD.EXPECTED_SHA256 = original_expected

    def test_reads_compressed_dataset_and_records_sha256(self):
        rows = []
        fields = list(row(0, "2026-01-01T12:00:00Z").keys())
        for i in range(25):
            outcome = "H" if i % 2 == 0 else "A"
            rows.append(row(i, f"2026-02-{(i % 25) + 1:02d}T12:00:00Z",
                            outcome=outcome, home_score="2" if outcome == "H" else "0",
                            away_score="0" if outcome == "H" else "2"))
        with tempfile.TemporaryDirectory() as temp:
            path = pathlib.Path(temp) / "dataset.csv.gz"
            with gzip.open(path, "wt", encoding="utf-8", newline="") as output:
                writer = csv.DictWriter(output, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)
            original_expected = MOD.EXPECTED_SHA256
            MOD.EXPECTED_SHA256 = hashlib.sha256(path.read_bytes()).hexdigest()
            try:
                result = MOD.run(path)
            finally:
                MOD.EXPECTED_SHA256 = original_expected
        self.assertEqual(result["status"], "evaluated")
        self.assertEqual(result["audit"]["eligibleRows"], 25)
        self.assertEqual(len(result["fileSha256"]), 64)
        self.assertEqual(result["license"], "CC BY 4.0")
        self.assertFalse(result["executionEnabled"])
        self.assertNotIn("roi", result["sports"]["soccer"]["test"])


if __name__ == "__main__":
    unittest.main()
