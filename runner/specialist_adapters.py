"""Offline executable adapters for the three non-strategy specialist agents.

These adapters deliberately do not use bookmaker accounts, external scraping,
LLM credentials, or paid Apify actors. Their outputs are operational QA/data
products, never independent betting selections.
"""
from __future__ import annotations

import html
import json
import os
import subprocess
from pathlib import Path


def _source_index(sources):
    return {item.get("id"): item for item in (sources or []) if item.get("id")}


def _python(source):
    path = source.get("_venvPath")
    if not path:
        return None
    candidate = Path(path) / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return str(candidate) if candidate.is_file() else None


def _run_python(source, code, timeout=120, extra_env=None):
    interpreter = _python(source)
    source_path = source.get("_sourcePath")
    if not interpreter or not source_path:
        return {"status": "blocked", "reason": "pinned source checkout or isolated interpreter unavailable"}
    env = os.environ.copy()
    env["PYTHONPATH"] = str(Path(source_path) / source.get("pythonPath", "")) + os.pathsep + env.get("PYTHONPATH", "")
    if extra_env:
        env.update({str(k): str(v) for k, v in extra_env.items()})
    try:
        result = subprocess.run(
            [interpreter, "-c", code],
            cwd=str(source_path),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {"status": "error", "reason": "specialist adapter timeout"}
    if result.returncode != 0:
        return {"status": "error", "returnCode": result.returncode, "stderr": (result.stderr or "")[-1600:]}
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    if not lines:
        return {"status": "error", "reason": "adapter produced no JSON output"}
    try:
        return json.loads(lines[-1])
    except json.JSONDecodeError:
        return {"status": "error", "reason": "adapter did not produce valid JSON", "stdout": result.stdout[-1200:]}


def run_sportsdata_agent_validation(source):
    """Run the upstream's real packaged agent-spec loader and cross-spec linter."""
    if source.get("testStatus") != "upstream_tests_passed":
        return {"status": "blocked", "reason": "upstream offline tests did not pass"}
    code = r'''
import json
from sportsdata_agents.agents.loader import load_builtin_specs, lint_specs
specs = load_builtin_specs()
problems = lint_specs(specs)
print(json.dumps({
    "status": "executed" if specs and not problems else "error",
    "agentSpecsLoaded": len(specs),
    "agentIds": sorted(specs),
    "lintProblems": problems,
    "checks": ["pydantic_spec_validation", "delegation_graph", "output_type_registry", "packaged_skill_presence"],
    "externalLLMCalls": 0,
    "liveProviderCalls": 0,
    "independentForecasts": 0,
    "interpretation": "Offline agent-orchestration contract validation; not a betting strategy or match predictor."
}))
'''
    result = _run_python(source, code)
    result.update({
        "agent": "SportsData Agent",
        "role": "provider orchestration and typed agent-contract validation",
        "sourceRepository": source.get("repository"),
        "sourceCommit": source.get("commit"),
    })
    return result


def run_oddsharvester_fixture_replay(source):
    """Execute the upstream OddsParser on its pinned archived football test fixture.

    The archived page snapshot was collected after its historical match kickoff.
    It validates parser/normalizer operation only; its prices are never accepted
    as pre-match or executable evidence and never enter ROI evaluation.
    """
    if source.get("testStatus") != "upstream_tests_passed":
        return {"status": "blocked", "reason": "upstream offline tests did not pass"}
    fixture = (
        Path(source.get("_sourcePath", ""))
        / "tests/integration/fixtures/football/premier-league/"
          "leicester-brentford-xQ77QTN0/1x2_full_time_all.json"
    )
    if not fixture.is_file():
        return {"status": "error", "reason": "pinned OddsHarvester 1X2 parser fixture is missing"}

    code = r'''
import json, os
from datetime import datetime, timezone
from pathlib import Path
from oddsharvester.core.market_extraction.odds_parser import OddsParser, parse_odds_value

fixture = json.loads(Path(os.environ["QBA_ODDS_FIXTURE_PATH"]).read_text(encoding="utf-8"))
if not isinstance(fixture, list) or len(fixture) != 1:
    raise ValueError("unexpected OddsHarvester fixture structure")
match = fixture[0]
market = match.get("1x2_market") or []
rows = []
for item in market:
    cells = "".join(
        '<td class="w-[var(--event-table-odd-col)]"><div class="font-bold"><p>'
        + html_value + '</p></div></td>'
        for html_value in (item.get("1", ""), item.get("X", ""), item.get("2", ""))
    )
    bookmaker = item.get("bookmaker_name", "")
    slug = bookmaker.lower().replace(" ", "-").replace(".", "-")
    rows.append(
        '<tr><td><a href="/proxy/bookmakers/' + slug + '/link/"><p>'
        + bookmaker + '</p></a></td>' + cells
        + '<td class="w-[68px]"><span>90.0%</span></td></tr>'
    )
page = "<main><div>navigation</div><main><table><tbody>" + "".join(rows) + "</tbody></table></main></main>"
parsed = OddsParser().parse_market_odds(page, "FullTime", ["1", "X", "2"])
if len(parsed) != len(market):
    raise AssertionError("OddsParser count differs from fixture market rows")
for actual, expected in zip(parsed, market, strict=True):
    if actual["bookmaker_name"] != expected["bookmaker_name"]:
        raise AssertionError("bookmaker normalization mismatch")
    for key in ("1", "X", "2"):
        if abs(parse_odds_value(actual[key]) - float(expected[key])) > 1e-9:
            raise AssertionError("parsed price mismatch")
kickoff = datetime.strptime(match["match_date"], "%Y-%m-%d %H:%M:%S UTC").replace(tzinfo=timezone.utc)
captured = datetime.strptime(match["scraped_date"], "%Y-%m-%d %H:%M:%S UTC").replace(tzinfo=timezone.utc)
print(json.dumps({
    "status": "executed",
    "fixtureMatch": match.get("home_team") + " vs " + match.get("away_team"),
    "competition": match.get("league_name"),
    "market": "1X2 FullTime",
    "bookmakerRowsParsed": len(parsed),
    "normalizedBookmakers": [row["bookmaker_name"] for row in parsed],
    "fixtureKickoffUtc": kickoff.isoformat(),
    "fixtureCapturedAtUtc": captured.isoformat(),
    "capturedBeforeKickoff": captured < kickoff,
    "roiEligible": False,
    "rejectionReason": "archived OddsHarvester fixture was captured after kickoff" if captured >= kickoff else None,
    "parserChecks": ["HTML table extraction", "bookmaker-name resolution", "three-way price parsing"],
    "externalRequests": 0,
    "liveOddsScraping": False,
    "independentForecasts": 0,
    "interpretation": "The native parser ran against its pinned regression fixture; this is not a live odds feed or a strategy backtest."
}))
'''
    result = _run_python(
        source,
        code,
        timeout=90,
        extra_env={"QBA_ODDS_FIXTURE_PATH": str(fixture)},
    )
    result.update({
        "agent": "OddsHarvester Agent",
        "role": "permitted odds-parser regression and canonical bookmaker normalization",
        "sourceRepository": source.get("repository"),
        "sourceCommit": source.get("commit"),
    })
    return result


def summarize_multisport_benchmark(source, benchmark):
    """Expose Live2Sport benchmark work without claiming the Apify Actor ran."""
    if not isinstance(benchmark, dict) or benchmark.get("status") != "evaluated":
        return {
            "status": "blocked",
            "agent": "Multi-Sport Data Agent",
            "sourceAdapterStatus": source.get("status", "unknown"),
            "reason": "independent multi-sport benchmark unavailable",
        }
    audit = benchmark.get("audit", {})
    return {
        "status": "executed",
        "agent": "Multi-Sport Data Agent",
        "role": "multi-sport data coverage and consensus-probability calibration audit",
        "sourceAdapterStatus": source.get("status", "unknown"),
        "sourceRepository": source.get("repository"),
        "sourceCommit": source.get("commit"),
        "separateBenchmark": {
            "publisher": benchmark.get("publisher"),
            "datasetRevision": benchmark.get("datasetRevision"),
            "sourceChecksumVerified": benchmark.get("sourceChecksumVerified"),
            "rows": audit.get("sourceRows"),
            "eligibleRows": audit.get("eligibleRows"),
            "sports": audit.get("sports"),
            "competitions": audit.get("competitions"),
            "eligibleSports": audit.get("eligibleSports"),
            "eligibleCompetitions": audit.get("eligibleCompetitions"),
            "train": benchmark.get("overall", {}).get("train"),
            "test": benchmark.get("overall", {}).get("test"),
        },
        "sourceActorExecuted": False,
        "sourceActorReason": "Upstream Apify Actor and its data are not licensed by the source repository license; it remains reference-only.",
        "independentForecasts": 0,
        "bettingROI": None,
        "interpretation": "Executed a separate CC BY 4.0 market-consensus calibration benchmark; no strategy ROI or independent forecast is inferred.",
    }


def run_specialist_adapters(sources, multisport_benchmark=None):
    by_id = _source_index(sources)
    results = {}
    results["sportsdata_agents"] = run_sportsdata_agent_validation(by_id.get("sportsdata_agents", {}))
    results["odds_harvester"] = run_oddsharvester_fixture_replay(by_id.get("odds_harvester", {}))
    results["multi_sport_odds"] = summarize_multisport_benchmark(
        by_id.get("multi_sport_odds", {}),
        multisport_benchmark,
    )
    return results
