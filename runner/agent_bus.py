"""Dynamic, typed message bus for every QBA engine and research component.

The eight top-level agents are only one layer of the runtime. This bus also
registers source adapters, native sub-engines, strategy profiles, specialists,
the master model, and separate research benchmarks. Every result is routed to
the coordinator with provenance and explicit independence/execution metadata.
"""
from __future__ import annotations

from hashlib import sha256
import json

AGENT_CHANNELS = {
    "smart_odds": ("market_analysis", "strategy_research"),
    "sportsdata_agents": ("data_quality", "orchestration_contract"),
    "odds_harvester": ("odds_quality", "parser_validation"),
    "backtestbuddy": ("risk_simulation", "bankroll_backtest"),
    "betting_backtester": ("event_replay", "walk_forward_backtest"),
    "forecasting_platform": ("forecast_calibration", "derived_probability"),
    "multi_sport_odds": ("coverage_audit", "market_calibration"),
    "quantbet": ("native_forecast", "strategy_profiles"),
}

def _digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return sha256(raw.encode("utf-8")).hexdigest()

def _status(output, fallback="unavailable"):
    if isinstance(output, dict):
        return output.get("status") or ("executed" if output else fallback)
    return "executed" if output is not None else fallback


# A component is operationally ready only when it produced an evidence/result
# payload and its status is an explicitly accepted success state.
# Documentation-only pins are visible, but cannot activate dependent engines.
READY_STATUSES = frozenset({
    "ready", "loaded", "completed", "verified", "matched", "evaluated",
    "executed", "evaluated_forecast_only", "source_checkout_compiled",
    "upstream_tests_passed", "native_library_executed_on_qba_fixtures",
})
PARTIAL_READY_STATUSES = frozenset({"partial", "partial_or_unavailable"})


def _effective_readiness(node_id, nodes, memo, visiting):
    """Return ready/partial/None; partial feeds are allowed only for explicit safe subsets."""
    if node_id in memo:
        return memo[node_id]
    if node_id in visiting:
        return None
    node = nodes.get(node_id)
    if not node or not node.get("resultAvailable"):
        memo[node_id] = None
        return None

    status = node.get("status")
    own_partial = status in PARTIAL_READY_STATUSES and node.get("partialResultUsable") is True
    if status not in READY_STATUSES and not own_partial:
        memo[node_id] = None
        return None

    visiting.add(node_id)
    dependency_modes = [
        _effective_readiness(dependency, nodes, memo, visiting)
        if dependency in nodes else None
        for dependency in node.get("dependsOn", [])
    ]
    visiting.remove(node_id)
    if any(mode is None for mode in dependency_modes):
        memo[node_id] = None
    elif own_partial or any(mode == "partial" for mode in dependency_modes):
        memo[node_id] = "partial"
    else:
        memo[node_id] = "ready"
    return memo[node_id]


def coordinate_messages(messages, nodes, context_id):
    """Validate every envelope at the coordinator and issue explicit receipts."""
    node_ids = {node.get("nodeId") for node in nodes}
    accepted, rejected, seen = [], [], set()
    for envelope in messages:
        message_id = envelope.get("messageId")
        unsigned = {key: value for key, value in envelope.items() if key != "messageId"}
        sender = envelope.get("from")
        payload = envelope.get("payload") or {}
        reason = None
        if envelope.get("to") != "quantum_master_coordinator": reason = "wrong_recipient"
        elif envelope.get("contextId") != context_id: reason = "context_mismatch"
        elif sender not in node_ids: reason = "unknown_sender"
        elif payload.get("nodeId") != sender: reason = "sender_payload_mismatch"
        elif message_id != _digest(unsigned): reason = "message_digest_mismatch"
        elif sender in seen: reason = "duplicate_sender"
        elif payload.get("executionEnabled") is not False or payload.get("realMoneyExecution") is not False: reason = "unsafe_execution_flags"
        if reason:
            rejected.append({"messageId": message_id, "from": sender, "reason": reason})
            continue
        seen.add(sender)
        accepted.append({"messageId": message_id, "from": sender, "status": "acknowledged"})
    missing = sorted(node_ids - seen)
    return {"status": "all_acknowledged" if not rejected and not missing and len(accepted) == len(messages) else "partial",
            "messagesReceived": len(accepted), "messagesRejected": len(rejected),
            "messagesExpected": len(node_ids), "missingSenders": missing,
            "receipts": accepted, "rejected": rejected}


def build_agent_bus(agent_team, run_context=None, engine_results=None,
                    specialist_results=None, sources=None, master_model=None,
                    strategies=None, research_components=None, pipeline_components=None):
    """Discover all runtime nodes and publish one immutable envelope per node."""
    run_context = run_context or {}
    engine_results = engine_results or {}
    specialist_results = specialist_results or {}
    sources = sources or []
    strategies = strategies or {}
    research_components = research_components or {}
    pipeline_components = pipeline_components or {}
    team_agents = (agent_team or {}).get("agents") or {}
    source_ids = {source.get("id") for source in sources if isinstance(source, dict) and source.get("id")}
    context = {
        "runId": str(run_context.get("runId") or "unversioned-run"),
        "datasetSnapshotSha256": run_context.get("datasetSnapshotSha256"),
        "fixtureCount": int(run_context.get("fixtureCount") or 0),
        "forecastFixtureCount": int(run_context.get("forecastFixtureCount") or 0),
        "mode": "paper_research_only",
    }
    context_id = _digest(context)
    nodes = {}

    def register(node_id, name, role, output=None, status=None, source_commit=None,
                 node_type="module", independent_forecasts=0, depends_on=None,
                 notes=None):
        payload = {
            "nodeId": node_id,
            "name": name or node_id,
            "nodeType": node_type,
            "role": role,
            "status": status or _status(output),
            "resultAvailable": output is not None,
            "partialResultUsable": bool(output.get("partialResultUsable")) if isinstance(output, dict) else False,
            "partialResultNote": output.get("partialResultNote") if isinstance(output, dict) else None,
            "sourceCommit": source_commit,
            "independentForecasts": int(independent_forecasts or 0),
            "dependsOn": list(depends_on or []),
            "notes": list(notes or []),
            "executionEnabled": False,
            "realMoneyExecution": False,
        }
        nodes[node_id] = payload

    # Top-level agent contracts (these are not the whole runtime inventory).
    for agent_id, agent in team_agents.items():
        channel = AGENT_CHANNELS.get(agent_id, ("agent_input", "agent_result"))
        output = agent.get("output")
        agent_dependencies = ["run:shared_dataset"]
        agent_benchmark = output.get("separateBenchmark", {}) if isinstance(output, dict) else {}
        independent_verified_benchmark = (
            agent_id == "multi_sport_odds"
            and isinstance(agent_benchmark, dict)
            and agent_benchmark.get("sourceChecksumVerified") is True
            and output.get("sourceActorExecuted") is False
        )
        if agent_id in source_ids and not independent_verified_benchmark:
            agent_dependencies.append("source:" + agent_id)
        register(
            "agent:" + agent_id, agent.get("agentName", agent_id),
            agent.get("singleResponsibility") or channel[1], output,
            agent.get("status", "unavailable"), agent.get("sourceCommit"),
            "top_level_agent",
            output.get("independentForecasts", 0) if isinstance(output, dict) else 0,
            agent_dependencies,
            agent.get("limitations", []),
        )

    # All native engine adapters, including QuantBet SAFE/VALUE/NEURAL etc.
    for engine_id, output in engine_results.items():
        source_for_engine = ("forecasting_platform" if engine_id == "forecasting_calibration"
                             else "quantbet" if engine_id.startswith("quantbet_")
                             else engine_id)
        engine_dependencies = ["run:shared_dataset"]
        if source_for_engine in source_ids:
            engine_dependencies.append("source:" + source_for_engine)
        register(
            "engine:" + engine_id, engine_id, "native_engine_output", output,
            _status(output), None, "native_engine",
            output.get("independentForecasts", 0) if isinstance(output, dict) else 0,
            engine_dependencies,
        )
        # Profiles are separate policy modules, not independent forecast models.
        profiles = output.get("profiles", {}) if isinstance(output, dict) else {}
        for profile_id, profile in profiles.items():
            register(
                "strategy:" + engine_id + ":" + profile_id, profile_id,
                "strategy_selection_and_staking_profile", profile,
                _status(profile), None, "strategy_profile", 0,
                ["engine:" + engine_id],
                ["A strategy profile is not an independent forecast source."],
            )

    for specialist_id, output in specialist_results.items():
        dependencies = ["run:shared_dataset"]
        separate_benchmark = output.get("separateBenchmark", {}) if isinstance(output, dict) else {}
        # Live2Sport is a separately pinned CC BY 4.0 data benchmark. It is
        # deliberately not run through the docs-only Apify Actor source adapter.
        independent_verified_benchmark = (
            specialist_id == "multi_sport_odds"
            and isinstance(separate_benchmark, dict)
            and separate_benchmark.get("sourceChecksumVerified") is True
            and output.get("sourceActorExecuted") is False
        )
        if specialist_id in source_ids and not independent_verified_benchmark:
            dependencies.append("source:" + specialist_id)
        register(
            "specialist:" + specialist_id, specialist_id,
            "specialist_quality_or_data_task", output, _status(output),
            None, "specialist", 0, dependencies,
            ["Verified Live2Sport data is independent of the docs-only Apify Actor adapter."]
            if independent_verified_benchmark else [],
        )

    for source in sources:
        source_id = source.get("id")
        if not source_id:
            continue
        source_status = source.get("integrationStatus") or source.get("testStatus") or source.get("status") or "unavailable"
        register(
            "source:" + source_id, source.get("name", source_id),
            source.get("role", "data_or_code_source"), source, source_status,
            source.get("commit"), "source_adapter",
            0, ["run:shared_dataset"], source.get("notes", []),
        )

    if master_model is not None:
        register(
            "model:quantum_master", "Quantum Master Model",
            "diagnostic_forecast_ensemble", master_model,
            _status(master_model), None, "master_model",
            master_model.get("independentForecasts", 0) if isinstance(master_model, dict) else 0,
            ["engine:quantbet_neural", "engine:forecasting_calibration"],
            ["Diagnostic ensemble outputs are derived and are not independent forecasts."],
        )

    for strategy_id, strategy_output in strategies.items():
        register(
            "strategy:legacy:" + str(strategy_id), str(strategy_id),
            "legacy_strategy_backtest", strategy_output,
            _status(strategy_output), None, "strategy",
            0, ["run:shared_dataset"],
        )

    for component_id, component in research_components.items():
        register(
            "research:" + str(component_id), str(component_id),
            "research_dataset_or_calibration_component", component,
            _status(component), None, "research_component",
            0, ["run:shared_dataset"],
            ["Research calibration is not a betting strategy or independent model forecast."],
        )

    # Concrete pipeline stages are first-class nodes, separate from model outputs.
    for component_id, component in pipeline_components.items():
        register(
            "pipeline:" + str(component_id), str(component_id),
            "runtime_pipeline_stage", component,
            _status(component), None, "pipeline_component", 0,
            (component.get("dependsOn") or ["run:shared_dataset"]) if isinstance(component, dict) else ["run:shared_dataset"],
            (component.get("notes", []) if isinstance(component, dict) else []),
        )

    register(
        "run:shared_dataset", "Shared immutable run context",
        "common_point_in_time_input_snapshot", context, "ready",
        None, "run_context", 0, [],
    )

    # Compute transitive operational readiness separately from message delivery.
    # A partial node can feed downstream work only when its output explicitly
    # declares that the verified subset is safe to use; the partial state propagates.
    readiness = {}
    for node_id in nodes:
        _effective_readiness(node_id, nodes, readiness, set())
    for node_id, node in nodes.items():
        mode = readiness.get(node_id)
        blockers = []
        notes = []
        if not node["resultAvailable"]:
            blockers.append("result_unavailable")
        if mode is None:
            if node["status"] in PARTIAL_READY_STATUSES and not node["partialResultUsable"]:
                blockers.append("partial_result_not_approved_for_dependents")
            elif node["status"] not in READY_STATUSES:
                blockers.append("status_not_ready:" + str(node["status"]))
        if mode == "partial" and node.get("partialResultNote"):
            notes.append(str(node["partialResultNote"]))
        for dependency in node["dependsOn"]:
            if dependency not in nodes:
                blockers.append("missing_dependency:" + dependency)
            elif readiness.get(dependency) is None:
                blockers.append("dependency_not_ready:" + dependency)
            elif readiness.get(dependency) == "partial":
                notes.append("partial_dependency:" + dependency)
        node["readinessMode"] = mode or "blocked"
        node["readyForDependents"] = mode is not None
        node["readinessBlockers"] = blockers
        node["readinessNotes"] = notes

    messages = []
    for node_id, payload in nodes.items():
        envelope = {
            "contextId": context_id,
            "from": node_id,
            "to": "quantum_master_coordinator",
            "type": "component_result",
            "payload": payload,
        }
        envelope["messageId"] = _digest(envelope)
        messages.append(envelope)

    # The coordinator verifies envelopes and emits receipts; it does not mirror send counts.
    coordinator = coordinate_messages(messages, list(nodes.values()), context_id)
    dependency_edges = []
    unresolved_dependencies = []
    dependencies_not_ready = []
    for node in nodes.values():
        for dependency in node["dependsOn"]:
            dependency_exists = dependency in nodes
            dependency_ready = bool(readiness.get(dependency, False))
            dependency_mode = readiness.get(dependency)
            edge = {
                "from": dependency,
                "to": node["nodeId"],
                "resolved": dependency_exists,
                "dependencyReady": dependency_ready,
                "dependencyReadinessMode": dependency_mode or "blocked",
            }
            dependency_edges.append(edge)
            if not dependency_exists:
                unresolved_dependencies.append(edge)
            if dependency_mode is None:
                dependencies_not_ready.append(edge)
    coordinator["dependencyEdges"] = dependency_edges
    coordinator["unresolvedDependencies"] = unresolved_dependencies
    coordinator["dependenciesNotReady"] = dependencies_not_ready
    coordinator["status"] = ("all_acknowledged" if coordinator["status"] == "all_acknowledged"
                             and not unresolved_dependencies else "partial")
    runtime_nodes = [node for node in nodes.values() if node["nodeId"] != "run:shared_dataset"]
    coordinator["componentsWithResults"] = sum(1 for node in runtime_nodes if node["resultAvailable"])
    coordinator["componentsWithoutResults"] = sum(1 for node in runtime_nodes if not node["resultAvailable"])
    fully_ready_nodes = [node for node in runtime_nodes if readiness.get(node["nodeId"]) == "ready"]
    partially_ready_nodes = [node for node in runtime_nodes if readiness.get(node["nodeId"]) == "partial"]
    not_ready_nodes = [node for node in runtime_nodes if readiness.get(node["nodeId"]) is None]
    runtime_readiness = {
        "status": (
            "ready" if not partially_ready_nodes and not not_ready_nodes
            else "partial" if fully_ready_nodes or partially_ready_nodes
            else "blocked"
        ),
        "componentsReady": len(fully_ready_nodes),
        "componentsPartiallyReady": len(partially_ready_nodes),
        "componentsNotReady": len(not_ready_nodes),
        "componentsBlockedByDependencies": sum(
            1 for node in not_ready_nodes
            if any(readiness.get(dep) is None for dep in node["dependsOn"])
        ),
        "partialNodes": [
            {"nodeId": node["nodeId"], "status": node["status"],
             "partialResultNote": node.get("partialResultNote"),
             "readinessNotes": node["readinessNotes"]}
            for node in partially_ready_nodes
        ],
        "notReadyNodes": [
            {"nodeId": node["nodeId"], "status": node["status"],
             "readinessBlockers": node["readinessBlockers"]}
            for node in not_ready_nodes
        ],
    }

    counts = {}
    types = {}
    for node in nodes.values():
        counts[node["status"]] = counts.get(node["status"], 0) + 1
        types[node["nodeType"]] = types.get(node["nodeType"], 0) + 1

    return {
        "schemaVersion": "2.0",
        "status": "connected" if coordinator["status"] == "all_acknowledged" else ("partial" if messages else "empty"),
        "mode": "paper_research_only",
        "context": context,
        "contextId": context_id,
        "agentsExpected": len(team_agents),
        "runtimeComponentsDiscovered": len(nodes) - 1,
        "messagesPublished": len(messages),
        "messagesReceived": coordinator["messagesReceived"],
        "messagesRejected": coordinator["messagesRejected"],
        "messagesAcknowledged": len(coordinator["receipts"]),
        "coordinator": coordinator,
        "runtimeReadiness": runtime_readiness,
        "readinessPolicy": {
            "version": "1.0",
            "modes": ["ready", "partial", "blocked"],
            "partialStatuses": sorted(PARTIAL_READY_STATUSES),
            "partialResultRequiresExplicitFlag": "partialResultUsable is true",
            "partialReadinessPropagatesTransitively": True,
            "partialNodesAreNotCountedAsFullyReady": True,
            "transportConnectivityIsIndependent": True,
            "shieldUnlockCriteriaChanged": False,
        },
        "statusCounts": counts,
        "componentTypeCounts": types,
        "nodes": list(nodes.values()),
        "messages": messages,
        "routingPolicy": {
            "topology": "dynamic_component_registry_shared_snapshot_fan_out_coordinator_fan_in",
            "inventoryScope": ["top_level_agents", "native_engines", "strategy_profiles",
                               "specialists", "source_adapters", "master_model",
                               "legacy_strategies", "research_components", "pipeline_components"],
            "peerPredictionForwarding": False,
            "derivedProbabilitiesAreIndependentForecasts": False,
            "reason": "Every envelope is digest-checked and acknowledged; unresolved dependencies and missing results remain explicit. Derived models and strategy profiles are never counted as independent forecasts.",
        },
        "executionEnabled": False,
        "realMoneyExecution": False,
    }
