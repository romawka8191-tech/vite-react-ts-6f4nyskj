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
