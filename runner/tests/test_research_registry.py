import unittest

from research_registry import build_research_registry, REGISTRY_VERSION


class ResearchRegistryTests(unittest.TestCase):
    def test_registry_contains_recent_studies_without_changing_eight_engine_count(self):
        report = build_research_registry()
        self.assertEqual(report["version"], REGISTRY_VERSION)
        self.assertGreaterEqual(report["studyCount"], 7)
        self.assertEqual(report["strategyCount"], 8)
        self.assertTrue(report["newStudiesAreAdditionalResearchNotExtraEngines"])

    def test_negative_sports_quant_result_is_retained_as_benchmark_only(self):
        report = build_research_registry()
        study = next(x for x in report["studies"] if x["id"] == "sports_quant_nba_nfl_market_efficiency")
        self.assertEqual(study["sourceCommit"], "34d3ffef34e5c9fcd0e72c97a5a2e5f1bab57eca")
        self.assertEqual(study["evidence"]["nbaKalshiClosingOverlap"], 1556)
        self.assertAlmostEqual(study["evidence"]["nbaEnsembleLogLossWorseThanKalshiClose"], 0.0158)
        self.assertEqual(study["promotion"], "not_a_strategy; benchmark_only")

    def test_published_roi_is_never_imported_as_qba_strategy_roi(self):
        report = build_research_registry()
        xg = next(x for x in report["studies"] if x["id"] == "bundesliga_xg_skellam_2026")
        inplay = next(x for x in report["studies"] if x["id"] == "inplay_market_initialised_aft_2026")
        self.assertEqual(xg["promotion"], "watchlist_no_strategy_promotion")
        self.assertEqual(inplay["promotion"], "watchlist_no_strategy_promotion")
        self.assertTrue(report["promotionPolicy"]["noPromotionFromLiteratureROI"])
        self.assertTrue(report["promotionPolicy"]["noPromotionWithoutPointInTimePrices"])
        self.assertFalse(report["promotionPolicy"]["realMoneyExecution"])

    def test_market_methodology_and_multiple_testing_findings_are_in_experiment_queue(self):
        report = build_research_registry()
        ids = {x["id"] for x in report["studies"]}
        self.assertIn("soccer_devig_efficiency_method_2024", ids)
        self.assertIn("football_market_persistence_14_seasons_2024", ids)
        queue = {x["id"]: x for x in report["experimentQueue"]}
        self.assertEqual(queue["football_xg_skellam_shadow"]["status"],
                         "blocked_pending_licensed_point_in_time_xg_data")
        self.assertTrue(queue["asian_handicap_probability_mapping"]["not_promoted"])
        self.assertTrue(queue["inplay_aft_shadow"]["not_promoted"])

    def test_statsbomb_is_only_a_research_candidate_until_terms_are_reviewed(self):
        report = build_research_registry()
        source = next(x for x in report["dataSources"] if x["id"] == "statsbomb_open_data_xg")
        self.assertEqual(source["sourceCommit"], "4b73468fc5b0f1950f9f66fada70ad3a4f9327cb")
        self.assertEqual(source["spdxLicense"], "NOASSERTION")
        self.assertEqual(source["status"], "review_pending_user_agreement; not_downloaded")
        self.assertTrue(source["notAProductionFeed"])
        restricted = next(x for x in report["excludedOrRestrictedSources"] if x["id"] == "football-data-co-uk")
        self.assertEqual(restricted["status"], "manual_research_only")

    def test_study_sources_are_pinned_or_persistent_identifiers(self):
        report = build_research_registry()
        for study in report["studies"]:
            self.assertTrue(study.get("source") or study.get("doi"))
            self.assertTrue(study.get("published"))


if __name__ == "__main__":
    unittest.main()
