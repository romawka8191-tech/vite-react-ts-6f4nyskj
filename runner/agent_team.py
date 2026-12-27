"""Eight isolated engine-agent contracts and the master coordinator summary."""
from __future__ import annotations

AGENT_SPECS = [
    ("smart_odds", "OddsQuant Agent", "Value and market-price analysis", "smart_odds",
     "Uses the licensed OddsQuant adapter on matched historical fixtures."),
    ("sportsdata_agents", "SportsData Agent", "Offline orchestration and typed agent-contract validation", None,
     "Executes the native packaged agent-spec loader and linter offline; no provider credentials, live calls or independent forecast."),
    ("odds_harvester", "OddsHarvester Agent", "Odds parser regression and bookmaker normalization", None,
     "Executes the native parser on a pinned archived fixture captured after kickoff; QA only, never a live feed or ROI evidence."),
    ("backtestbuddy", "BacktestBuddy Agent", "Sequential bankroll backtesting", "backtestbuddy",
     "Runs the native BacktestBuddy library on the common QBA fixture set."),
    ("betting_backtester", "BettingBacktester Agent", "Walk-forward event-ledger backtesting", "betting_backtester",
     "Runs the native betting-backtester library on the common QBA fixture set."),
    ("forecasting_platform", "Forecasting Platform Agent", "Probability calibration research", "forecasting_calibration",
     "Current adapter calibrates external probabilities; it is not the upstream full feature model."),
    ("multi_sport_odds", "Multi-Sport Data Agent", "Multi-sport market-probability calibration and coverage audit", None,
     "Executes the separate checksum-pinned CC BY 4.0 Live2Sport benchmark; not the upstream Apify Actor, not an independent forecast, and not a betting ROI strategy."),
    ("quantbet", "QuantBet Agent", "Native model and SAFE/VALUE strategy research", "quantbet",
     "Runs available native SAFE/VALUE/neural adapters; unavailable submodels remain explicit."),
]

def build_agent_team(sources, engine_results, data_status, master_model=None, specialist_results=None):
    by_source = {x.get("id"): x for x in sources}
    specialist_results = specialist_results or {}
    agents = {}
    for source_id, name, task, result_key, limitation in AGENT_SPECS:
        source = by_source.get(source_id, {})
        result = engine_results.get(result_key) if result_key else None
        if result is None:
            specialist = specialist_results.get(source_id)
            if specialist and specialist.get("status") == "executed":
                result = specialist
        if source_id == "quantbet":
            result = {k: v for k, v in engine_results.items() if k.startswith("quantbet_")} or None
        if result is not None:
            status, output = "executed", result
        elif source.get("integrationStatus") == "blocked_dependencies_not_installed":
            status, output = "blocked_dependencies", None
        elif source.get("integrationStatus") == "adapter_execution_failed":
            status, output = "execution_failed", None
        elif source.get("testStatus") == "upstream_tests_passed":
            status, output = "contract_tested_not_executed", None
        elif source.get("status") == "docs_only_source_pinned":
            status, output = "reference_only", None
        elif source.get("status"):
            status, output = "source_checked_not_executed", None
        else:
            status, output = "unavailable", None
        agents[source_id] = {
            "agentName": name, "status": status, "singleResponsibility": task,
            "sourceRepository": source.get("repository"), "sourceCommit": source.get("commit"),
            "sourceProbe": source.get("status"), "testStatus": source.get("testStatus"),
            "integrationStatus": source.get("integrationStatus"),
            "output": output, "limitations": [limitation],
            "paperOnly": True, "executionEnabled": False, "realMoneyExecution": False,
        }
    counts = {}
    for agent in agents.values():
        counts[agent["status"]] = counts.get(agent["status"], 0) + 1
    executed = counts.get("executed", 0)
    model_status = (master_model or {}).get("status", "not_started")
    coordinator = {
        "name": "Quantum Master Coordinator",
        "status": "ensemble_evaluated" if model_status == "evaluated_insufficient_sample" else ("collecting_engine_outputs" if executed else "waiting_for_engine_outputs"),
        "agentsTotal": len(agents), "agentsExecuted": executed,
        "statusCounts": counts, "dataStatus": data_status,
        "aggregationStatus": model_status,
        "model": "Quantum Master Model",
        "reason": (master_model or {}).get("limitations", ["No validated ensemble output yet."])[0],
        "nextGate": "expand_independent_forecast_overlap_and_pass_out_of_sample_promotion_gate",
        "paperOnly": True, "executionEnabled": False, "realMoneyExecution": False,
    }
    return {"agents": agents, "coordinator": coordinator,
            "paperOnly": True, "executionEnabled": False, "realMoneyExecution": False}
