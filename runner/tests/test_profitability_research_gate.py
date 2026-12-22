import unittest

from upstream_adapter import profitability_research_gate


class ProfitabilityResearchGateTests(unittest.TestCase):
    def test_positive_holdout_does_not_promote_when_validation_roi_is_negative(self):
        result = profitability_research_gate(
            {"selectedMetrics": {"bets": 85, "roi": -0.2024}},
            {
                "bets": 181,
                "roi": 0.0762,
                "maxDrawdownUnits": 12.6,
                "clusterBootstrap95": {"low": -0.1087, "high": 0.2514, "clusters": 116},
            },
            independent_roi_datasets=1,
        )
        self.assertEqual(result["status"], "exploratory")
        self.assertFalse(result["eligible"])
        self.assertIn("chronological validation ROI is not positive", result["advisory"])
        self.assertAlmostEqual(result["validationRoi"], -0.2024)

    def test_promising_stage_requires_positive_validation_and_holdout(self):
        result = profitability_research_gate(
            {"selectedMetrics": {"bets": 80, "roi": 0.015}},
            {"bets": 180, "roi": 0.02, "maxDrawdownUnits": 12,
             "clusterBootstrap95": {"low": -0.04, "high": 0.08, "clusters": 100}},
            independent_roi_datasets=1,
        )
        self.assertEqual(result["status"], "promising_paper_candidate")
        self.assertFalse(result["eligible"])

    def test_positive_roi_but_less_than_100_holdout_bets_stays_exploratory(self):
        result = profitability_research_gate(
            {"selectedMetrics": {"bets": 128, "roi": 0.076}},
            {"bets": 60, "roi": 0.105, "maxDrawdownUnits": 8.2,
             "clusterBootstrap95": {"low": -0.31, "high": 0.58, "clusters": 40}},
            independent_roi_datasets=1,
        )
        self.assertEqual(result["status"], "exploratory")
        self.assertFalse(result["eligible"])
        self.assertEqual(result["sampleBets"], 60)

    def test_missing_validation_roi_blocks_stage_two(self):
        result = profitability_research_gate(
            {"selectedMetrics": {"bets": 0, "roi": None}},
            {"bets": 180, "roi": 0.03, "maxDrawdownUnits": 10},
            independent_roi_datasets=1,
        )
        self.assertEqual(result["status"], "exploratory")
        self.assertIn("chronological validation ROI is not positive", result["advisory"])

    def test_missing_drawdown_cannot_pass_stage_two(self):
        result = profitability_research_gate(
            {"selectedMetrics": {"bets": 100, "roi": 0.02}},
            {"bets": 150, "roi": 0.03},
            independent_roi_datasets=2,
        )
        self.assertEqual(result["status"], "exploratory")
        self.assertIsNone(result["drawdownPctOfReferenceBank"])
        self.assertTrue(any("maximum drawdown is missing" in item for item in result["advisory"]))

    def test_500_bet_manual_review_requires_positive_cluster_lower_bound(self):
        result = profitability_research_gate(
            {"selectedMetrics": {"bets": 120, "roi": 0.02}},
            {"bets": 600, "roi": 0.03, "maxDrawdownUnits": 10,
             "clusterBootstrap95": {"low": -0.01, "high": 0.07, "clusters": 150}},
            independent_roi_datasets=2,
        )
        self.assertEqual(result["status"], "promising_paper_candidate")
        self.assertFalse(result["eligible"])
        self.assertIn("league-day cluster-bootstrap 95% lower bound is not above zero", result["advisory"])

    def test_manual_review_only_when_validation_holdout_ci_and_drawdown_pass(self):
        result = profitability_research_gate(
            {"selectedMetrics": {"bets": 120, "roi": 0.02}},
            {"bets": 600, "roi": 0.03, "maxDrawdownUnits": 10,
             "clusterBootstrap95": {"low": 0.005, "high": 0.07, "clusters": 150}},
            independent_roi_datasets=2,
        )
        self.assertEqual(result["status"], "candidate_for_manual_paper_review")
        self.assertTrue(result["eligible"])


if __name__ == "__main__":
    unittest.main()
