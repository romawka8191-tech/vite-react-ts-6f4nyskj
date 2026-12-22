import unittest

from engine_runner import promotion_gate


class PromotionGateTests(unittest.TestCase):
    def test_positive_test_roi_does_not_promote_when_training_roi_is_negative(self):
        result = promotion_gate(
            {"roi": -0.01},
            {"bets": 200, "roi": 0.02, "maxDrawdownUnits": 12},
            {"low": -0.05, "high": 0.08, "clusters": 80, "method": "league + UTC kickoff date cluster bootstrap"},
        )
        self.assertEqual(result["status"], "exploratory")
        self.assertFalse(result["eligible"])
        self.assertIn("training ROI is not positive", result["advisory"])

    def test_promising_stage_requires_positive_train_and_test(self):
        result = promotion_gate(
            {"roi": 0.01},
            {"bets": 200, "roi": 0.02, "maxDrawdownUnits": 12},
            {"low": -0.05, "high": 0.08, "clusters": 80},
        )
        self.assertEqual(result["status"], "promising_paper_candidate")
        self.assertFalse(result["eligible"])

    def test_missing_drawdown_cannot_pass_stage_two(self):
        result = promotion_gate(
            {"roi": 0.02},
            {"bets": 200, "roi": 0.03},
            {"low": -0.01, "high": 0.08, "clusters": 100},
        )
        self.assertEqual(result["status"], "exploratory")
        self.assertIsNone(result["drawdownPctOfReferenceBank"])
        self.assertTrue(any("maximum drawdown is missing" in item for item in result["advisory"]))

    def test_500_bet_promotion_uses_cluster_interval_not_event_bootstrap(self):
        result = promotion_gate(
            {"roi": 0.02},
            {
                "bets": 600,
                "roi": 0.03,
                "maxDrawdownUnits": 10,
                # This positive ordinary interval must not be passed to the gate.
                "bootstrap95": {"low": 0.01, "high": 0.05},
            },
            {"low": -0.01, "high": 0.07, "clusters": 150, "method": "league + UTC kickoff date cluster bootstrap"},
            independent_datasets=2,
        )
        self.assertEqual(result["status"], "promising_paper_candidate")
        self.assertFalse(result["eligible"])
        self.assertIn("league-day cluster-bootstrap 95% lower bound is not above zero", result["advisory"])
        self.assertEqual(result["clusterBootstrap95"]["low"], -0.01)

    def test_manual_review_requires_positive_cluster_lower_bound(self):
        result = promotion_gate(
            {"roi": 0.02},
            {"bets": 600, "roi": 0.03, "maxDrawdownUnits": 10},
            {"low": 0.005, "high": 0.07, "clusters": 150, "method": "league + UTC kickoff date cluster bootstrap"},
            independent_datasets=2,
        )
        self.assertEqual(result["status"], "candidate_for_manual_paper_review")
        self.assertTrue(result["eligible"])

    def test_insufficient_clusters_cannot_unlock_manual_review(self):
        result = promotion_gate(
            {"roi": 0.02},
            {"bets": 600, "roi": 0.03, "maxDrawdownUnits": 10},
            {"low": None, "high": None, "clusters": 1, "method": "cluster bootstrap unavailable"},
            independent_datasets=2,
        )
        self.assertFalse(result["eligible"])
        self.assertEqual(result["status"], "promising_paper_candidate")


if __name__ == "__main__":
    unittest.main()
