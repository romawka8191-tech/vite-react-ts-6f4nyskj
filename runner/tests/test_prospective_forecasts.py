import importlib.util
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("qba_prospective_eval", ROOT / "evaluate_prospective_forecasts.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

WEIGHTS = "0b10b74ad3c4abdc03cbcc62a669030e7fe18f8c748c03912dfffd4a3e731f29"
FEATURES = "a" * 64
MODEL = "quantbet-supersoccernet-frozen-v2.0.0"


def forecast(event="m1", kickoff="2026-12-25T17:00:00Z", published="2026-12-25T10:00:00Z", competition="Premier League", probabilities=None):
    return {
        "recordType": "independent_model_forecast", "status": "published", "immutable": True,
        "canonicalEventId": f"the-odds-api:soccer_epl:{event}", "modelVersion": MODEL,
        "weightsSha256": WEIGHTS, "featureSnapshotSha256": FEATURES,
        "kickoffUtc": kickoff, "publishedAt": published, "competition": competition, "sportKey": "soccer_epl",
        "probabilities": probabilities or {"home": 0.6, "draw": 0.2, "away": 0.2},
    }


def settlement(row, outcome="home", score=None):
    score = score or {"home": 2, "away": 1} if outcome == "home" else score or {"home": 1, "away": 1} if outcome == "draw" else score or {"home": 0, "away": 1}
    return {
        "recordType": "forecast_settlement", "verified": True,
        "canonicalEventId": row["canonicalEventId"], "modelVersion": row["modelVersion"],
        "kickoffUtc": row["kickoffUtc"], "settledAt": row["kickoffUtc"].replace("17:00:00", "19:00:00"), "outcome": outcome, "finalScore": score,
    }


def quote(row, odds=2.1, captured="2026-12-25T09:59:00Z", updated="2026-12-25T09:58:30Z", selection="home"):
    return {
        "recordType": "odds_snapshot", "canonicalEventId": row["canonicalEventId"], "selection": selection,
        "decimalOdds": odds, "capturedAt": captured, "quoteUpdatedAt": updated, "kickoffUtc": row["kickoffUtc"],
    }


class ProspectiveForecastTests(unittest.TestCase):
    def test_pending_predictions_are_excluded_and_metrics_remain_null(self):
        report = mod.evaluate_forecast_ledgers([forecast()], [], [])
        self.assertEqual(report["pendingForecasts"], 1)
        self.assertIsNone(report["brier"])
        self.assertIsNone(report["logLoss"])
        self.assertIsNone(report["roi"])

    def test_pre_kickoff_odds_are_costed_and_post_kickoff_quotes_are_rejected(self):
        f = forecast()
        s = settlement(f, "home")
        good = quote(f, odds=2.1)
        late = quote(f, odds=100, captured="2026-12-25T18:00:00Z", updated="2026-12-25T17:59:00Z")
        report = mod.evaluate_forecast_ledgers([f], [good, late], [s], bootstrap_iterations=2000)
        self.assertEqual(report["settledForecasts"], 1)
        self.assertEqual(report["roiBets"], 1)
        # Effective odds 2.1 * 0.995; positive profit then 2% commission.
        expected_pnl = (2.1 * 0.995 - 1) * 0.98
        self.assertAlmostEqual(report["roi"], expected_pnl, places=10)
        self.assertEqual(report["invalidOddsSnapshots"], 1)

    def test_quote_must_still_be_fresh_at_forecast_publication(self):
        f = forecast()
        s = settlement(f, "home")
        stale = quote(f, odds=2.1, captured="2026-12-25T09:30:00Z", updated="2026-12-25T09:29:00Z")
        report = mod.evaluate_forecast_ledgers([f], [stale], [s])
        self.assertEqual(report["settledForecasts"], 1)
        self.assertEqual(report["roiBets"], 0)
        self.assertIsNone(report["roi"])
        self.assertEqual(report["roiMissingVerifiedPreKickoffPrices"], 1)

    def test_missing_price_still_contributes_to_brier_and_log_loss_only(self):
        f = forecast()
        report = mod.evaluate_forecast_ledgers([f], [], [settlement(f, "home")])
        self.assertEqual(report["settledForecasts"], 1)
        self.assertIsNotNone(report["brier"])
        self.assertIsNotNone(report["logLoss"])
        self.assertIsNone(report["roi"])
        self.assertEqual(report["roiMissingVerifiedPreKickoffPrices"], 1)

    def test_cluster_intervals_are_null_with_only_one_cluster(self):
        f = forecast()
        report = mod.evaluate_forecast_ledgers([f], [quote(f)], [settlement(f)], bootstrap_iterations=2000)
        self.assertEqual(report["brierClusterBootstrap95"]["clusters"], 1)
        self.assertIsNone(report["brierClusterBootstrap95"]["low"])
        self.assertEqual(report["roiClusterBootstrap95"]["clusters"], 1)
        self.assertIsNone(report["roiClusterBootstrap95"]["low"])

    def test_cluster_bootstrap_resamples_competition_utc_days(self):
        rows = []
        for i, day in enumerate(("2026-12-25", "2026-12-26", "2026-12-27")):
            f = forecast(event=f"m{i}", kickoff=f"{day}T17:00:00Z", published=f"{day}T10:00:00Z")
            s = settlement(f, "home")
            q = quote(f, captured=f["kickoffUtc"][:10] + "T09:59:00Z", updated=f["kickoffUtc"][:10] + "T09:58:30Z")
            rows.append((f, s, q))
        report = mod.evaluate_forecast_ledgers([x[0] for x in rows], [x[2] for x in rows], [x[1] for x in rows], bootstrap_iterations=2000)
        self.assertEqual(report["brierClusterBootstrap95"]["clusters"], 3)
        self.assertEqual(report["roiClusterBootstrap95"]["clusters"], 3)
        self.assertIsNotNone(report["roiClusterBootstrap95"]["low"])

    def test_duplicate_forecasts_or_settlements_are_rejected(self):
        f = forecast()
        with self.assertRaisesRegex(ValueError, "Duplicate immutable forecast"):
            mod.evaluate_forecast_ledgers([f, dict(f)], [], [])
        with self.assertRaisesRegex(ValueError, "Duplicate settlement"):
            mod.evaluate_forecast_ledgers([f], [], [settlement(f), settlement(f)])

    def test_probability_or_weight_hash_contract_is_validated(self):
        bad = forecast(probabilities={"home": 0.8, "draw": 0.3, "away": 0.1})
        report = mod.evaluate_forecast_ledgers([bad], [], [])
        self.assertEqual(report["validProspectiveForecasts"], 0)
        self.assertEqual(report["invalidForecastRecords"], 1)
        bad_hash = {**forecast(), "weightsSha256": "not-a-sha256"}
        report = mod.evaluate_forecast_ledgers([bad_hash], [], [])
        self.assertEqual(report["invalidForecastRecords"], 1)

    def test_metrics_are_separated_by_model_version_and_exact_weight_hash(self):
        baseline = {**forecast(event="base"), "modelVersion": "quantbet-frozen-baseline",
                    "weightsSha256": mod.FROZEN_BASELINE_WEIGHTS_SHA256}
        experimental = {**forecast(event="experiment"), "modelVersion": "quantbet-experimental-v1",
                        "weightsSha256": "b" * 64}
        report = mod.evaluate_forecast_ledgers(
            [baseline, experimental], [],
            [settlement(baseline, "home"), settlement(experimental, "away")],
            bootstrap_iterations=2000,
        )
        self.assertTrue(report["pooledAcrossModelVersions"])
        self.assertEqual(len(report["modelResults"]), 2)
        by_version = {row["modelVersion"]: row for row in report["modelResults"]}
        self.assertTrue(by_version["quantbet-frozen-baseline"]["isFrozenBaseline"])
        self.assertFalse(by_version["quantbet-experimental-v1"]["isFrozenBaseline"])
        self.assertEqual(by_version["quantbet-frozen-baseline"]["weightsSha256"],
                         mod.FROZEN_BASELINE_WEIGHTS_SHA256)
        self.assertEqual(by_version["quantbet-frozen-baseline"]["settledForecasts"], 1)
        self.assertEqual(by_version["quantbet-experimental-v1"]["settledForecasts"], 1)
    def test_settlement_must_match_final_score_and_be_after_kickoff(self):
        f = forecast()
        bad = settlement(f, "away", score={"home": 2, "away": 1})
        with self.assertRaisesRegex(ValueError, "outcome / score mismatch"):
            mod.evaluate_forecast_ledgers([f], [], [bad])
        early = {**settlement(f), "settledAt": "2026-12-25T16:59:00Z"}
        report = mod.evaluate_forecast_ledgers([f], [], [early])
        self.assertEqual(report["pendingForecasts"], 1)


if __name__ == "__main__":
    unittest.main()
