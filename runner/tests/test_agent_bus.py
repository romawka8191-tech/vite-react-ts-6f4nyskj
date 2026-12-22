import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent_bus import AGENT_CHANNELS, build_agent_bus, coordinate_messages


class AgentBusTests(unittest.TestCase):
    def test_all_top_level_agents_and_additional_runtime_nodes_are_routed(self):
        agents = {
            key: {
                "agentName": key,
                "status": "executed",
                "singleResponsibility": "test role",
                "sourceCommit": "abc123",
                "output": {"independentForecasts": 1 if key == "quantbet" else 0},
            }
            for key in AGENT_CHANNELS
        }
        bus = build_agent_bus(
            {"agents": agents},
            {"runId": "run-1", "datasetSnapshotSha256": "f" * 64,
             "fixtureCount": 12, "forecastFixtureCount": 8},
            engine_results={
                "quantbet_safe": {"status": "executed"},
                "quantbet_value": {"status": "executed"},
                "quantbet_neural": {"status": "executed", "independentForecasts": 1,
                                    "profiles": {"safe": {"status": "executed"}}},
                "forecasting_calibration": {"status": "executed"},
            },
            specialist_results={"sportsdata_agents": {"status": "executed"}},
            sources=[{"id": "smart_odds", "status": "source_checkout_compiled",
                      "commit": "deadbeef", "role": "market feed"}],
            master_model={"status": "evaluated_forecast_only"},
            strategies={"market_favorite": {"status": "evaluated"}},
            research_components={"multi_sport_calibration": {"status": "evaluated"}},
            pipeline_components={"point_in_time_guard": {"status": "verified"}, "downstream": {"status": "evaluated", "dependsOn": ["pipeline:point_in_time_guard"]}},
        )
        senders = {m["from"] for m in bus["messages"]}
        self.assertEqual(bus["agentsExpected"], 8)
        self.assertIn("engine:quantbet_safe", senders)
        self.assertIn("engine:quantbet_value", senders)
        self.assertIn("engine:quantbet_neural", senders)
        self.assertIn("engine:forecasting_calibration", senders)
        self.assertIn("strategy:quantbet_neural:safe", senders)
        self.assertIn("specialist:sportsdata_agents", senders)
        self.assertIn("source:smart_odds", senders)
        self.assertIn("model:quantum_master", senders)
        self.assertIn("strategy:legacy:market_favorite", senders)
        self.assertIn("research:multi_sport_calibration", senders)
        self.assertEqual(bus["messagesPublished"], bus["messagesReceived"])
        self.assertEqual(bus["messagesReceived"], bus["messagesAcknowledged"])
        self.assertEqual(bus["coordinator"]["status"], "all_acknowledged")
        self.assertEqual(bus["coordinator"]["messagesRejected"], 0)
        self.assertEqual(bus["coordinator"]["unresolvedDependencies"], [])
        self.assertEqual(bus["coordinator"]["componentsWithResults"] + bus["coordinator"]["componentsWithoutResults"], bus["runtimeComponentsDiscovered"])
        self.assertIn("pipeline:point_in_time_guard", senders)
        self.assertIn("pipeline:downstream", senders)
        self.assertTrue(any(e["from"] == "pipeline:point_in_time_guard" and e["to"] == "pipeline:downstream" and e["resolved"] for e in bus["coordinator"]["dependencyEdges"]))
        self.assertTrue(any(e["from"] == "source:smart_odds" and e["to"] == "agent:smart_odds" and e["resolved"] for e in bus["coordinator"]["dependencyEdges"]))
        self.assertTrue(all(m["to"] == "quantum_master_coordinator" for m in bus["messages"]))
        self.assertFalse(bus["executionEnabled"])

    def test_unavailable_agents_are_explicit_not_silently_omitted(self):
        bus = build_agent_bus({"agents": {"quantbet": {"status": "executed", "output": {}}}})
        statuses = [m["payload"]["status"] for m in bus["messages"] if m["from"].startswith("agent:")]
        self.assertEqual(len(statuses), 1)
        self.assertEqual(statuses[0], "executed")

    def test_derived_probabilities_and_profiles_are_not_independent_forecasts(self):
        bus = build_agent_bus(
            {"agents": {}},
            engine_results={"quantbet_neural": {"status": "executed",
                                                "profiles": {"safe": {"status": "executed"}}}},
            master_model={"status": "evaluated_forecast_only"},
        )
        by_id = {n["nodeId"]: n for n in bus["nodes"]}
        self.assertEqual(by_id["strategy:quantbet_neural:safe"]["independentForecasts"], 0)
        self.assertEqual(by_id["model:quantum_master"]["independentForecasts"], 0)
        self.assertFalse(bus["routingPolicy"]["peerPredictionForwarding"])
        self.assertTrue(all(m["payload"]["realMoneyExecution"] is False for m in bus["messages"]))


    def test_coordinator_rejects_tampered_or_wrong_context_messages(self):
        agents = {key: {"status": "executed", "output": {}} for key in AGENT_CHANNELS}
        bus = build_agent_bus({"agents": agents}, {"runId": "run-2"})
        messages = [dict(message) for message in bus["messages"]]
        messages[0] = {**messages[0], "contextId": "wrong-context"}
        receipt = coordinate_messages(messages, bus["nodes"], bus["contextId"])
        self.assertEqual(receipt["status"], "partial")
        self.assertEqual(receipt["messagesRejected"], 1)
        self.assertEqual(receipt["rejected"][0]["reason"], "context_mismatch")
        self.assertEqual(receipt["messagesReceived"], len(messages) - 1)

    def test_context_and_message_ids_are_deterministic(self):
        agents = {key: {"status": "executed", "output": {}} for key in AGENT_CHANNELS}
        team = {"agents": agents}
        context = {"runId": "same-run", "fixtureCount": 3}
        first = build_agent_bus(team, context)
        second = build_agent_bus(team, context)
        self.assertEqual(first["contextId"], second["contextId"])
        self.assertEqual([m["messageId"] for m in first["messages"]],
                         [m["messageId"] for m in second["messages"]])


if __name__ == "__main__":
    unittest.main()
