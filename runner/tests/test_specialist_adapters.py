import unittest

from specialist_adapters import summarize_multisport_benchmark


class SpecialistAdapterTests(unittest.TestCase):
    def test_multisport_benchmark_is_executed_but_not_mislabeled_as_strategy_roi(self):
        result = summarize_multisport_benchmark(
            {
                "id": "multi_sport_odds",
                "status": "docs_only_source_pinned",
                "repository": "minmaxerdev/nba-nfl-mlb-nhl-odds-api",
                "commit": "132f17224995b5f3b468199d8a804e88495fd197",
            },
            {
                "status": "evaluated",
                "publisher": "TVEvents.org / Live2Sport.com",
                "datasetRevision": "ee2dd5c",
                "sourceChecksumVerified": True,
                "audit": {
                    "sourceRows": 331831,
                    "eligibleRows": 250000,
                    "sports": 26,
                    "competitions": 2559,
                    "eligibleSports": 20,
                    "eligibleCompetitions": 2000,
                },
                "overall": {
                    "train": {"matches": 175000, "logLoss": 1.0},
                    "test": {"matches": 75000, "logLoss": 1.1},
                },
            },
        )
        self.assertEqual(result["status"], "executed")
        self.assertEqual(result["separateBenchmark"]["sports"], 26)
        self.assertIsNone(result["bettingROI"])
        self.assertFalse(result["sourceActorExecuted"])
        self.assertEqual(result["independentForecasts"], 0)

    def test_missing_multisport_benchmark_stays_blocked(self):
        result = summarize_multisport_benchmark(
            {"status": "docs_only_source_pinned"},
            {"status": "unavailable"},
        )
        self.assertEqual(result["status"], "blocked")
        self.assertIsNone(result.get("bettingROI"))


if __name__ == "__main__":
    unittest.main()
