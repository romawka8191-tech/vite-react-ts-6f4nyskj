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

def build_agent_bus(agent_team, run_context=None, engine_results=None,
                    specialist_results=None, sources=None, master_model=None,
                    strategies=None, research_components=None):
    """Discover all runtime nodes and publish one immutable envelope per node."""
    run_context = run_context or {}
    engine_results = engine_results or {}
    specialist_results = specialist_results or {}
    sources = sources or []
    strategies = strategies or {}
    research_components = research_components or {}
    team_agents = (agent_team or {}).get("agents") or {}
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
        register(
            "agent:" + agent_id, agent.get("agentName", agent_id),
            agent.get("singleResponsibility") or channel[1], output,
            agent.get("status", "unavailable"), agent.get("sourceCommit"),
            "top_level_agent",
            output.get("independentForecasts", 0) if isinstance(output, dict) else 0,
            ["run:shared_dataset"],
            agent.get("limitations", []),
        )

    # All native engine adapters, including QuantBet SAFE/VALUE/NEURAL etc.
    for engine_id, output in engine_results.items():
        register(
            "engine:" + engine_id, engine_id, "native_engine_output", output,
            _status(output), None, "native_engine",
            output.get("independentForecasts", 0) if isinstance(output, dict) else 0,
            ["run:shared_dataset"],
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
        register(
            "specialist:" + specialist_id, specialist_id,
            "specialist_quality_or_data_task", output, _status(output),
            None, "specialist", 0, ["run:shared_dataset"],
        )

    for source in sources:
        source_id = source.get("id")
        if not source_id:
            continue
        source_status = source.get("integrationStatus") or source.get("testStatus") or source.get("status") or "unavailable"
        register(
            "source:" + source_id, source.get("name", source_id),
            source.get("role", "data_or_code_source"), None, source_status,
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

    register(
        "run:shared_dataset", "Shared immutable run context",
        "common_point_in_time_input_snapshot", context, "ready",
        None, "run_context", 0, [],
    )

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

    counts = {}
    types = {}
    for node in nodes.values():
        counts[node["status"]] = counts.get(node["status"], 0) + 1
        types[node["nodeType"]] = types.get(node["nodeType"], 0) + 1

    return {
        "schemaVersion": "2.0",
        "status": "connected" if messages else "empty",
        "mode": "paper_research_only",
        "context": context,
        "contextId": context_id,
        "agentsExpected": len(team_agents),
        "runtimeComponentsDiscovered": len(nodes) - 1,
        "messagesPublished": len(messages),
        "messagesReceived": len(messages),
        "statusCounts": counts,
        "componentTypeCounts": types,
        "nodes": list(nodes.values()),
        "messages": messages,
        "routingPolicy": {
            "topology": "dynamic_component_registry_shared_snapshot_fan_out_coordinator_fan_in",
            "inventoryScope": ["top_level_agents", "native_engines", "strategy_profiles",
                               "specialists", "source_adapters", "master_model",
                               "legacy_strategies", "research_components"],
            "peerPredictionForwarding": False,
            "derivedProbabilitiesAreIndependentForecasts": False,
            "reason": "All components publish provenance-tagged results to the coordinator; derived models and strategy profiles cannot masquerade as independent forecasts.",
        },
        "executionEnabled": False,
        "realMoneyExecution": False,
    }
