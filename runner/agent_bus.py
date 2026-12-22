"""Typed, auditable message bus for the eight QBA engine agents.

The engines have different responsibilities. They share one immutable run
context and publish typed results to the coordinator; they are not allowed to
silently consume one another's predictions. This prevents circular validation
and accidental double-counting of derived probabilities as independent models.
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
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256(raw.encode("utf-8")).hexdigest()

def build_agent_bus(agent_team, run_context=None):
    """Build immutable message envelopes and coordinator fan-in for one Runner pass."""
    run_context = run_context or {}
    agents = (agent_team or {}).get("agents") or {}
    context = {
        "runId": str(run_context.get("runId") or "unversioned-run"),
        "datasetSnapshotSha256": run_context.get("datasetSnapshotSha256"),
        "fixtureCount": int(run_context.get("fixtureCount") or 0),
        "forecastFixtureCount": int(run_context.get("forecastFixtureCount") or 0),
        "mode": "paper_research_only",
    }
    context_id = _digest(context)
    messages = []
    for agent_id, (input_channel, output_channel) in AGENT_CHANNELS.items():
        agent = agents.get(agent_id) or {}
        output = agent.get("output")
        message_body = {
            "agentId": agent_id,
            "agentName": agent.get("agentName", agent_id),
            "status": agent.get("status", "unavailable"),
            "singleResponsibility": agent.get("singleResponsibility"),
            "sourceCommit": agent.get("sourceCommit"),
            "inputChannel": input_channel,
            "outputChannel": output_channel,
            "resultAvailable": output is not None,
            "independentForecasts": int(output.get("independentForecasts") or 0) if isinstance(output, dict) else 0,
            "executionEnabled": False,
            "realMoneyExecution": False,
        }
        messages.append({
            "messageId": _digest({"contextId": context_id, **message_body}),
            "contextId": context_id,
            "from": agent_id,
            "to": "quantum_master_coordinator",
            "type": "agent_result",
            "payload": message_body,
        })
    received = [m for m in messages if m["to"] == "quantum_master_coordinator"]
    counts = {}
    for message in received:
        status = message["payload"]["status"]
        counts[status] = counts.get(status, 0) + 1
    return {
        "schemaVersion": "1.0",
        "status": "connected" if len(received) == len(AGENT_CHANNELS) else "degraded",
        "mode": "paper_research_only",
        "context": context,
        "contextId": context_id,
        "agentsExpected": len(AGENT_CHANNELS),
        "messagesPublished": len(messages),
        "messagesReceived": len(received),
        "statusCounts": counts,
        "messages": messages,
        "routingPolicy": {
            "topology": "shared_snapshot_fan_out_then_coordinator_fan_in",
            "peerPredictionForwarding": False,
            "derivedProbabilitiesAreIndependentForecasts": False,
            "reason": "The eight engines have distinct roles; direct peer-to-peer prediction mixing would contaminate attribution and risk circular validation.",
        },
        "executionEnabled": False,
        "realMoneyExecution": False,
    }
