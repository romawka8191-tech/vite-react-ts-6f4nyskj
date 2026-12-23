import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agent_bus import build_agent_bus
from attach_prospective_evaluation import attach_prospective_evaluation


class ProspectiveReportAttachmentTests(unittest.TestCase):
    def make_report(self):
        team = {"agents": {}}
        pipeline = {
            "source_checkout_and_license_probe": {"status": "completed"},
            "point_in_time_snapshot_verification": {
                "status": "partial", "partialResultUsable": True,
                "partialResultNote": "4065/9663 verified",
                "dependsOn": ["pipeline:source_checkout_and_license_probe"],
            },
            "quote_timestamp_validation": {
                "status": "partial", "partialResultUsable": True,
                "dependsOn": ["pipeline:point_in_time_snapshot_verification"],
            },
            "fixture_matching": {
                "status": "matched", "dependsOn": ["pipeline:quote_timestamp_validation"],
            },
            "forecast_input_validation": {
                "status": "evaluated", "dependsOn": ["run:shared_dataset"],
            },
            "forecast_evaluation": {
                "status": "evaluated", "dependsOn": ["pipeline:forecast_input_validation"],
            },
        }
        bus = build_agent_bus(
            team, {"runId": "test-run", "datasetSnapshotSha256": "a" * 64},
            pipeline_components=pipeline,
            research_components={"prospective_forecast_ledger": None},
        )
        return {
            "schemaVersion": "1.0",
            "runAt": "2026-12-22T23:06:27Z",
            "executionEnabled": False,
            "realMoneyExecution": False,
            "engineAgentTeam": team,
            "upstreamEngineResults": {},
            "specialistResults": {},
            "sources": [],
            "quantumMasterModel": None,
            "strategies": {},
            "multiSportMarketCalibration": {"status": "evaluated"},
            "agentBus": bus,
            "frozenWeightsSha256": "7793f1ff" + "0" * 56,
        }

    def test_prospective_result_is_added_to_report_and_bus_without_erasing_partial_path(self):
        report = self.make_report()
        frozen_sha = report["frozenWeightsSha256"]
        evaluation = {
            "status": "evaluated",
            "forecastRecords": 12,
            "settledForecasts": 4,
            "pendingForecasts": 8,
            "brier": 0.42,
            "logLoss": 0.81,
            "roi": None,
            "roiBets": 0,
            "paperOnly": True,
            "realMoneyExecution": False,
        }

        updated = attach_prospective_evaluation(report, evaluation)
        nodes = {node["nodeId"]: node for node in updated["agentBus"]["nodes"]}

        self.assertEqual(updated["prospectiveForecastEvaluation"], evaluation)
        self.assertEqual(nodes["research:prospective_forecast_ledger"]["status"], "evaluated")
        self.assertEqual(nodes["research:prospective_forecast_ledger"]["readinessMode"], "ready")
        self.assertEqual(nodes["pipeline:point_in_time_snapshot_verification"]["readinessMode"], "partial")
        self.assertEqual(nodes["pipeline:quote_timestamp_validation"]["readinessMode"], "partial")
        self.assertEqual(nodes["pipeline:fixture_matching"]["readinessMode"], "partial")
        self.assertEqual(updated["agentBus"]["runtimeReadiness"]["componentsPartiallyReady"], 3)
        self.assertEqual(updated["frozenWeightsSha256"], frozen_sha)
        self.assertFalse(updated["agentBus"]["executionEnabled"])
        self.assertFalse(updated["agentBus"]["realMoneyExecution"])
        self.assertFalse(updated["agentBus"]["readinessPolicy"]["shieldUnlockCriteriaChanged"])

    def test_unsettled_prospective_ledger_stays_blocked_not_falsely_ready(self):
        report = self.make_report()
        evaluation = {
            "status": "waiting_for_settled_forecasts",
            "forecastRecords": 12,
            "settledForecasts": 0,
            "pendingForecasts": 12,
            "paperOnly": True,
            "realMoneyExecution": False,
        }
        updated = attach_prospective_evaluation(report, evaluation)
        node = next(
            node for node in updated["agentBus"]["nodes"]
            if node["nodeId"] == "research:prospective_forecast_ledger"
        )
        self.assertEqual(node["readinessMode"], "blocked")
        self.assertIn("status_not_ready:waiting_for_settled_forecasts", node["readinessBlockers"])


if __name__ == "__main__":
    unittest.main()
