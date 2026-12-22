import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent_bus import AGENT_CHANNELS, build_agent_bus


class AgentBusTests(unittest.TestCase):
    def test_all_eight_agents_publish_to_coordinator(self):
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
        bus = build_agent_bus({"agents": agents}, {
            "runId": "run-1",
            "datasetSnapshotSha256": "f" * 64,
            "fixtureCount": 12,
            "forecastFixtureCount": 8,
        })
        self.assertEqual(bus["status"], "connected")
        self.assertEqual(bus["messagesPublished"], 8)
        self.assertEqual(bus["messagesReceived"], 8)
        self.assertEqual({m["from"] for m in bus["messages"]}, set(AGENT_CHANNELS))
        self.assertTrue(all(m["to"] == "quantum_master_coordinator" for m in bus["messages"]))
        self.assertEqual(bus["context"]["fixtureCount"], 12)
        self.assertFalse(bus["executionEnabled"])

    def test_unavailable_agents_are_explicit_not_silently_omitted(self):
        bus = build_agent_bus({"agents": {"quantbet": {"status": "executed", "output": {}}}})
        self.assertEqual(bus["messagesPublished"], 8)
        self.assertEqual(bus["messagesReceived"], 8)
        self.assertEqual(bus["statusCounts"]["unavailable"], 7)

    def test_bus_does_not_forward_peer_predictions(self):
        bus = build_agent_bus({"agents": {}})
        self.assertFalse(bus["routingPolicy"]["peerPredictionForwarding"])
        self.assertFalse(bus["routingPolicy"]["derivedProbabilitiesAreIndependentForecasts"])
        self.assertTrue(all(m["payload"]["realMoneyExecution"] is False for m in bus["messages"]))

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
