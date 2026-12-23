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
        self.assertTrue(any(e["from"] == "source:smart_odds" and e["to"] == "agent:smart_odds" and e["resolved"] and e["dependencyReady"] for e in bus["coordinator"]["dependencyEdges"]))
        self.assertTrue(next(n for n in bus["nodes"] if n["nodeId"] == "source:smart_odds")["resultAvailable"])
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


    def test_full_runtime_inventory_has_resolved_graph_and_coordinator_receipts(self):
        source_ids = list(AGENT_CHANNELS)
        sources = [{"id": source_id, "status": "source_checkout_compiled", "commit": "pinned-" + source_id}
                   for source_id in source_ids]
        agents = {source_id: {"agentName": source_id, "status": "executed",
                              "singleResponsibility": "isolated agent", "output": {"status": "executed"}}
                  for source_id in source_ids}
        engines = {
            "smart_odds": {"status": "executed"},
            "backtestbuddy": {"status": "executed"},
            "betting_backtester": {"status": "executed"},
            "forecasting_calibration": {"status": "executed"},
            "quantbet_safe": {"status": "executed"},
            "quantbet_value": {"status": "executed"},
            "quantbet_neural": {"status": "executed", "profiles": {"safe": {"status": "evaluated"}}},
        }
        pipeline = {
            "research_registry": {"status": "loaded"},
            "source_checkout_and_license_probe": {"status": "completed"},
            "point_in_time_snapshot_verification": {"status": "verified", "dependsOn": ["pipeline:source_checkout_and_license_probe"]},
            "quote_timestamp_validation": {"status": "verified", "dependsOn": ["pipeline:point_in_time_snapshot_verification"]},
            "fixture_matching": {"status": "matched", "dependsOn": ["pipeline:quote_timestamp_validation"]},
            "forecast_evaluation": {"status": "evaluated", "dependsOn": ["pipeline:fixture_matching"]},
            "strategy_backtests": {"status": "evaluated", "dependsOn": ["pipeline:fixture_matching"]},
            "native_engine_execution": {"status": "executed", "dependsOn": ["pipeline:fixture_matching", "pipeline:source_checkout_and_license_probe"]},
            "promotion_gates": {"status": "evaluated", "dependsOn": ["pipeline:native_engine_execution", "pipeline:strategy_backtests"]},
            "shield_safety_gate": {"status": "blocked", "executionEnabled": False, "realMoneyExecution": False,
                                   "dependsOn": ["pipeline:promotion_gates"]},
        }
        bus = build_agent_bus(
            {"agents": agents}, {"runId": "full-runtime", "fixtureCount": 40},
            engine_results=engines,
            specialist_results={"sportsdata_agents": {"status": "executed"},
                                 "odds_harvester": {"status": "executed"},
                                 "multi_sport_odds": {"status": "evaluated"}},
            sources=sources,
            master_model={"status": "evaluated_forecast_only"},
            strategies={"market_favorite": {"status": "evaluated"}},
            research_components={"multi_sport_market_calibration": {"status": "evaluated"},
                                 "prospective_forecast_ledger": {"status": "waiting_for_future_sample"}},
            pipeline_components=pipeline,
        )
        self.assertEqual(bus["status"], "connected")
        self.assertEqual(bus["messagesPublished"], bus["messagesAcknowledged"])
        self.assertEqual(bus["messagesRejected"], 0)
        self.assertEqual(bus["coordinator"]["unresolvedDependencies"], [])
        self.assertEqual(bus["coordinator"]["componentsWithResults"] + bus["coordinator"]["componentsWithoutResults"],
                         bus["runtimeComponentsDiscovered"])
        self.assertIn("engine:quantbet_neural", {node["nodeId"] for node in bus["nodes"]})
        self.assertIn("pipeline:shield_safety_gate", {node["nodeId"] for node in bus["nodes"]})
        self.assertFalse(bus["executionEnabled"])
        self.assertFalse(bus["realMoneyExecution"])

    def test_structural_connection_does_not_hide_unready_dependencies(self):
        bus = build_agent_bus(
            {"agents": {}},
            {"runId": "readiness-test"},
            pipeline_components={
                "upstream": {"status": "unavailable"},
                "downstream": {
                    "status": "evaluated",
                    "dependsOn": ["pipeline:upstream"],
                },
            },
        )
        edge = next(
            edge for edge in bus["coordinator"]["dependencyEdges"]
            if edge["from"] == "pipeline:upstream"
            and edge["to"] == "pipeline:downstream"
        )
        downstream = next(
            node for node in bus["nodes"]
            if node["nodeId"] == "pipeline:downstream"
        )
        self.assertTrue(edge["resolved"], "the dependency node exists structurally")
        self.assertFalse(edge["dependencyReady"], "an unavailable dependency is not operationally ready")
        self.assertEqual(bus["status"], "connected", "transport integrity remains a separate signal")
        self.assertFalse(downstream["readyForDependents"])
        self.assertIn("dependency_not_ready:pipeline:upstream", downstream["readinessBlockers"])
        self.assertEqual(bus["runtimeReadiness"]["status"], "blocked")
        self.assertGreater(bus["runtimeReadiness"]["componentsBlockedByDependencies"], 0)

    def test_usable_partial_data_propagates_as_partial_not_fully_ready(self):
        bus = build_agent_bus(
            {"agents": {}},
            {"runId": "partial-chain"},
            pipeline_components={
                "snapshot": {
                    "status": "partial",
                    "partialResultUsable": True,
                    "partialResultNote": "4 of 9 rows passed point-in-time checks",
                },
                "quotes": {
                    "status": "partial",
                    "partialResultUsable": True,
                    "dependsOn": ["pipeline:snapshot"],
                },
                "fixture_matching": {
                    "status": "matched",
                    "dependsOn": ["pipeline:quotes"],
                },
            },
        )
        nodes = {node["nodeId"]: node for node in bus["nodes"]}
        self.assertEqual(nodes["pipeline:snapshot"]["readinessMode"], "partial")
        self.assertTrue(nodes["pipeline:snapshot"]["readyForDependents"])
        self.assertEqual(nodes["pipeline:quotes"]["readinessMode"], "partial")
        self.assertEqual(nodes["pipeline:fixture_matching"]["readinessMode"], "partial")
        self.assertTrue(nodes["pipeline:fixture_matching"]["readyForDependents"])
        self.assertTrue(any(
            edge["from"] == "pipeline:snapshot"
            and edge["to"] == "pipeline:quotes"
            and edge["dependencyReady"]
            and edge["dependencyReadinessMode"] == "partial"
            for edge in bus["coordinator"]["dependencyEdges"]
        ))
        self.assertEqual(bus["runtimeReadiness"]["status"], "partial")
        self.assertEqual(bus["runtimeReadiness"]["componentsPartiallyReady"], 3)
        self.assertEqual(bus["runtimeReadiness"]["componentsNotReady"], 0)
        self.assertTrue(bus["readinessPolicy"]["partialReadinessPropagatesTransitively"])
        self.assertTrue(bus["readinessPolicy"]["transportConnectivityIsIndependent"])
        self.assertFalse(bus["readinessPolicy"]["shieldUnlockCriteriaChanged"])

    def test_partial_data_without_explicit_subset_approval_blocks_dependents(self):
        bus = build_agent_bus(
            {"agents": {}},
            {"runId": "unsafe-partial-chain"},
            pipeline_components={
                "snapshot": {"status": "partial", "partialResultUsable": False},
                "downstream": {
                    "status": "evaluated",
                    "dependsOn": ["pipeline:snapshot"],
                },
            },
        )
        nodes = {node["nodeId"]: node for node in bus["nodes"]}
        self.assertEqual(nodes["pipeline:snapshot"]["readinessMode"], "blocked")
        self.assertIn(
            "partial_result_not_approved_for_dependents",
            nodes["pipeline:snapshot"]["readinessBlockers"],
        )
        self.assertEqual(nodes["pipeline:downstream"]["readinessMode"], "blocked")
        self.assertIn(
            "dependency_not_ready:pipeline:snapshot",
            nodes["pipeline:downstream"]["readinessBlockers"],
        )
        self.assertEqual(bus["runtimeReadiness"]["status"], "blocked")

    def test_context_and_message_ids_are_deterministic(self):
        agents = {key: {"status": "executed", "output": {}} for key in AGENT_CHANNELS}
        team = {"agents": agents}
        context = {"runId": "same-run", "fixtureCount": 3}
        first = build_agent_bus(team, context)
        second = build_agent_bus(team, context)
        self.assertEqual(first["contextId"], second["contextId"])
        self.assertEqual([m["messageId"] for m in first["messages"]],
                         [m["messageId"] for m in second["messages"]])

    def test_verified_multisport_benchmark_does_not_depend_on_docs_only_actor_adapter(self):
        sources = [{
            "id": "multi_sport_odds",
            "status": "docs_only_source_pinned",
            "role": "historical odds data reference",
            "commit": "pinned-docs-only",
        }]
        specialist = {
            "status": "executed",
            "sourceActorExecuted": False,
            "separateBenchmark": {
                "status": "evaluated",
                "sourceChecksumVerified": True,
                "eligibleRows": 300687,
                "eligibleSports": 24,
            },
            "bettingROI": None,
            "independentForecasts": 0,
        }
        bus = build_agent_bus(
            {"agents": {"multi_sport_odds": {
                "agentName": "Multi-Sport Data Agent",
                "status": "executed",
                "singleResponsibility": "multi-sport market calibration",
                "output": specialist,
            }}},
            {"runId": "multisport-separate-benchmark"},
            specialist_results={"multi_sport_odds": specialist},
            sources=sources,
        )
        nodes = {node["nodeId"]: node for node in bus["nodes"]}
        self.assertEqual(nodes["specialist:multi_sport_odds"]["readinessMode"], "ready")
        self.assertEqual(nodes["specialist:multi_sport_odds"]["dependsOn"], ["run:shared_dataset"])
        self.assertEqual(nodes["agent:multi_sport_odds"]["readinessMode"], "ready")
        self.assertEqual(nodes["agent:multi_sport_odds"]["dependsOn"], ["run:shared_dataset"])
        self.assertEqual(nodes["source:multi_sport_odds"]["readinessMode"], "blocked")
        self.assertTrue(nodes["specialist:multi_sport_odds"]["resultAvailable"])
        self.assertTrue(any("docs-only Apify Actor" in note for note in nodes["specialist:multi_sport_odds"]["notes"]))
        self.assertFalse(bus["executionEnabled"])
        self.assertFalse(bus["realMoneyExecution"])


if __name__ == "__main__":
    unittest.main()
