#!/usr/bin/env python3
"""Attach the separately evaluated prospective ledger to the immutable Runner report."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from agent_bus import build_agent_bus


def attach_prospective_evaluation(report: dict[str, Any], evaluation: dict[str, Any]) -> dict[str, Any]:
    if report.get("schemaVersion") != "1.0":
        raise ValueError("Unsupported Runner report schema")
    if report.get("executionEnabled") is not False or report.get("realMoneyExecution") is not False:
        raise ValueError("Refusing to attach an evaluation to a non-paper-only report")
    if not isinstance(evaluation, dict):
        raise TypeError("Prospective evaluation must be a JSON object")
    if evaluation.get("realMoneyExecution", False) is not False or evaluation.get("paperOnly", True) is not True:
        raise ValueError("Prospective evaluation violates the paper-only contract")

    previous_bus = report.get("agentBus") or {}
    previous_nodes = previous_bus.get("nodes") or []
    if not previous_nodes:
        raise ValueError("Runner report does not contain its runtime component inventory")

    # Rehydrate the exact pipeline topology and readiness evidence from the
    # original report; do not infer readiness from transport acknowledgements.
    pipeline_components: dict[str, dict[str, Any]] = {}
    for node in previous_nodes:
        if node.get("nodeType") != "pipeline_component":
            continue
        node_id = str(node.get("nodeId") or "")
        if not node_id.startswith("pipeline:"):
            continue
        component_id = node_id.split(":", 1)[1]
        component = {
            "status": node.get("status") or "unavailable",
            "dependsOn": list(node.get("dependsOn") or []),
            "notes": list(node.get("notes") or []),
            "partialResultUsable": node.get("partialResultUsable") is True,
        }
        if node.get("partialResultNote"):
            component["partialResultNote"] = node["partialResultNote"]
        pipeline_components[component_id] = component

    context = dict(previous_bus.get("context") or {})
    context.setdefault("runId", report.get("runAt"))
    research_components = {
        "multi_sport_market_calibration": report.get("multiSportMarketCalibration"),
        "prospective_forecast_ledger": evaluation,
    }
    rebuilt = build_agent_bus(
        report.get("engineAgentTeam") or {},
        context,
        engine_results=report.get("upstreamEngineResults") or {},
        specialist_results=report.get("specialistResults") or {},
        sources=report.get("sources") or [],
        master_model=report.get("quantumMasterModel"),
        strategies=report.get("strategies") or {},
        research_components=research_components,
        pipeline_components=pipeline_components,
    )
    if rebuilt.get("executionEnabled") is not False or rebuilt.get("realMoneyExecution") is not False:
        raise ValueError("Rebuilt Agent Bus violated the paper-only contract")
    if rebuilt.get("readinessPolicy", {}).get("shieldUnlockCriteriaChanged") is not False:
        raise ValueError("Refusing to change Shield unlock policy")

    report["prospectiveForecastEvaluation"] = evaluation
    report["agentBus"] = rebuilt
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", required=True, help="Runner latest.json")
    parser.add_argument("--evaluation", required=True, help="Prospective evaluation JSON")
    args = parser.parse_args()

    report_path = Path(args.report)
    evaluation_path = Path(args.evaluation)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    evaluation = json.loads(evaluation_path.read_text(encoding="utf-8"))
    report = attach_prospective_evaluation(report, evaluation)
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\\n",
        encoding="utf-8",
    )
    bus = report["agentBus"]
    readiness = bus["runtimeReadiness"]
    print(json.dumps({
        "status": readiness["status"],
        "ready": readiness["componentsReady"],
        "partial": readiness["componentsPartiallyReady"],
        "blocked": readiness["componentsNotReady"],
        "prospectiveStatus": evaluation.get("status"),
        "messages": [bus["messagesPublished"], bus["messagesReceived"], bus["messagesAcknowledged"]],
        "paperOnly": report["executionEnabled"] is False and report["realMoneyExecution"] is False,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
