"""Pinned literature and open-research registry for QBA.

Research findings inform benchmark design and experiment priorities. They are not
imported as profitable strategies, and do not alter any of the eight engine
weights or promotion gates.
"""
from __future__ import annotations

from datetime import datetime, timezone

REGISTRY_VERSION = "2026-12-23.1"

STUDIES = [
    {
        "id": "sports_quant_nba_nfl_market_efficiency",
        "type": "open_source_research_platform",
        "title": "Do models beat the closing line? Probability models against exchange and sportsbook prices in the NBA and NFL",
        "authors": "RasmusCodes / sports-quant",
        "published": "2026-11",
        "source": "https://github.com/RasmusCodes/sports-quant",
        "sourceCommit": "34d3ffef34e5c9fcd0e72c97a5a2e5f1bab57eca",
        "license": "MIT (code); each underlying dataset retains its own terms",
        "evidence": {
            "nbaOutOfSampleGames": 14338,
            "nbaKalshiClosingOverlap": 1556,
            "nbaEnsembleLogLossWorseThanKalshiClose": 0.0158,
            "nbaEnsembleVsClose95CI": [0.0082, 0.0228],
            "nbaModelEncompassingWeight": -0.10,
            "nbaModelEncompassingSE": 0.17,
            "nflBookClosingGames": 3685,
            "nbaDayAheadPriceMovePoints": 1.06,
            "propsHeldOutGames": 728,
        },
        "result": "negative_market_edge_control",
        "interpretation": (
            "The model beat a FiveThirtyEight-style Elo benchmark over a long NBA panel, "
            "but lost to Kalshi closing prices on the matched market sample; model information "
            "did not encompass the close. Day-ahead drift was smaller than taker fee and spread. "
            "A registered props signal disappeared after correction to the exchange settlement rule."
        ),
        "limitations": [
            "The raw exchange/sports data and row-level panels are not committed; aggregate results and methods are committed.",
            "NBA market sample begins in 2024/25 and uses exchange markets, not full historical sportsbook coverage.",
            "The study is an external benchmark, not a QBA reproduction or a new live engine.",
        ],
        "qbaAction": [
            "Use the closing market as a mandatory benchmark wherever genuine time-stamped quotes exist.",
            "Require forecast-encompassing tests and CLV after fees, not just model-vs-outcome ROI.",
            "Replay the same-day leakage tests, first-price/ask execution logic and correct settlement handling.",
        ],
        "promotion": "not_a_strategy; benchmark_only",
    },
    {
        "id": "calibration_vs_accuracy_nba_2024",
        "type": "peer_reviewed_research",
        "title": "Machine learning for sports betting: Should model selection be based on accuracy or calibration?",
        "authors": "Christopher Walsh",
        "published": "2024-06-01",
        "doi": "10.1016/j.mlwa.2024.100539",
        "source": "https://doi.org/10.1016/j.mlwa.2024.100539",
        "license": "CC BY-NC",
        "evidence": {
            "sport": "NBA",
            "training": "multiple seasons",
            "bettingEvaluation": "single season",
            "reportedAverageROICalibrationSelection": 0.3469,
            "reportedAverageROIAccuracySelection": -0.3517,
        },
        "result": "calibration_first_hypothesis",
        "interpretation": (
            "The paper reports model selection by calibration outperforming selection by accuracy, "
            "but its betting experiment is limited to one season and the data are available on request."
        ),
        "limitations": [
            "One-season betting evaluation; reported ROI is not transferable to QBA markets.",
            "No open row-level dataset for independent replication was identified.",
        ],
        "qbaAction": [
            "Select and calibrate on chronological validation only.",
            "Report Log Loss, Brier, reliability bins and calibration slope alongside hit rate.",
        ],
        "promotion": "methodology_candidate_only",
    },
    {
        "id": "soccer_market_efficiency_two_markets_2025",
        "type": "peer_reviewed_research",
        "title": "Forecasting soccer matches with betting odds: A tale of two markets",
        "authors": "Tadgh Hegarty; Karl Whelan",
        "published": "2025",
        "doi": "10.1016/j.ijforecast.2024.06.013",
        "source": "https://doi.org/10.1016/j.ijforecast.2024.06.013",
        "license": "Publisher article; no code reuse assumed",
        "evidence": {
            "marketsCompared": ["traditional 1X2", "Asian handicap"],
            "finding": "traditional 1X2 market shows favourite-longshot bias; Asian handicap prices can generate efficient forecasts under the authors' probability mapping",
        },
        "result": "market_specific_benchmark",
        "interpretation": "Market structure matters; 1X2 and Asian handicap prices must not be pooled or converted with one untested formula.",
        "limitations": ["Full text access may be restricted; exact mapping must be derived from the paper before implementation."],
        "qbaAction": [
            "Keep 1X2, Asian handicap and player props as separate market families.",
            "Use normalized/de-vigged probabilities in market-efficiency regressions, not raw inverse decimal odds.",
            "Do not add an Asian-handicap strategy until line/quarter-line/settlement conversion tests exist.",
        ],
        "promotion": "methodology_candidate_only",
    },
    {
        "id": "football_market_persistence_14_seasons_2024",
        "type": "peer_reviewed_research",
        "title": "Are Betting Markets Inefficient? Evidence From Simulations and Real Data",
        "authors": "David Winkelmann; Marius Ötting; Christian Deutscher; Tomasz Makarewicz",
        "published": "2024-01",
        "doi": "10.1177/15270025231204997",
        "source": "https://doi.org/10.1177/15270025231204997",
        "license": "Publisher article; no code reuse assumed",
        "evidence": {
            "footballSeasons": 14,
            "finding": "inefficiencies sometimes appear in individual seasons but are not persistent or systematic across leagues",
        },
        "result": "multiple_testing_and_persistence_control",
        "interpretation": "A single profitable season or nominally significant subgroup can occur by chance under efficient markets.",
        "limitations": ["Study covers the markets/data sample described by the paper; not a test of QBA engines."],
        "qbaAction": [
            "Keep every engine and every losing result in the report.",
            "Use competition-by-day cluster intervals, multiple-testing correction, and season-by-season stability.",
            "Do not promote on a single hot streak or one league-season.",
        ],
        "promotion": "methodology_candidate_only",
    },
    {
        "id": "bundesliga_xg_skellam_2026",
        "type": "peer_reviewed_research",
        "title": "Can simple models predict football — and beat the odds? Lessons from the German Bundesliga",
        "authors": "Sascha Wilkens",
        "published": "2026-02-06",
        "doi": "10.1177/22150218261416681",
        "source": "https://doi.org/10.1177/22150218261416681",
        "license": "Open access article; source datasets retain their own terms",
        "evidence": {
            "competition": "German Bundesliga",
            "seasons": "2014/15-2024/25",
            "outOfSampleSeasons": "2016/17-2024/25",
            "model": "recent xG -> Skellam W/D/L -> rolling isotonic calibration",
            "pnlOptimisedRule": {"bets": 567, "roi": 0.095, "maxDrawdownUnits": 41.09},
            "roiOptimisedRule": {"bets": 124, "roi": 0.058, "maxDrawdownUnits": 16.68},
            "sharpeOptimisedRule": {"bets": 64, "roi": 0.129, "maxDrawdownUnits": 10.41},
            "awayWinRoiPnlOptimised": -0.166,
        },
        "result": "replication_candidate_high_variance",
        "interpretation": (
            "A rolling xG/Skellam model is an interesting football benchmark, but the reported ROI "
            "is before realistic execution frictions; season-to-season variation and maximum drawdown are high."
        ),
        "limitations": [
            "One league (Bundesliga), eleven seasons; not an all-league result.",
            "The paper explicitly notes omitted execution frictions, spreads, commissions, slippage and limits.",
            "Reported positive pooled ROI is not proof of a persistent executable edge.",
        ],
        "qbaAction": [
            "Add an xG/Skellam shadow benchmark for football only when a licensed, timestamped xG feed is available.",
            "Freeze the rolling calibration rule; evaluate chronological seasons and all outcomes, including losses.",
            "Re-run with executable pre-kickoff asks, fees, slippage and cluster intervals before any promotion.",
        ],
        "promotion": "watchlist_no_strategy_promotion",
    },
    {
        "id": "inplay_market_initialised_aft_2026",
        "type": "peer_reviewed_research",
        "title": "A market-initialised accelerated failure time model for in-play football forecasting",
        "authors": "Lawrence Clegg; Zixing Song; John Cartlidge",
        "published": "2026-11-27",
        "doi": "10.1515/jqas-2026-0103",
        "source": "https://doi.org/10.1515/jqas-2026-0103",
        "license": "Open access article; source data/exchange prices retain their own terms",
        "evidence": {
            "competition": "English Premier League",
            "matches": 280,
            "evaluatedMinutes": 27710,
            "modelAccuracy": 0.685,
            "BetfairAccuracy": 0.695,
            "modelRankedProbabilityScore": 0.1325,
            "BetfairRankedProbabilityScore": 0.1281,
            "simulatedBets": 37467,
            "reportedKellyROI": 0.01,
            "matchClustered95CI": [-0.038, 0.059],
            "fee": "2% commission on net match winnings",
        },
        "result": "inplay_shadow_candidate_not_promoted",
        "interpretation": (
            "Market initialisation helps goal-arrival models, but Betfair still forecasts better. "
            "The apparent +1.0% ROI has a match-clustered interval spanning zero and depends on last-traded prices."
        ),
        "limitations": [
            "Only 280 matches from one season; minute-level bets are highly dependent within a match.",
            "Last-traded prices may not have been executable, particularly around suspended markets.",
            "Authors explicitly call the returns preliminary and say no market-efficiency conclusion is possible.",
        ],
        "qbaAction": [
            "Keep in-play outside the pre-match engines until a live event-state and executable order-book feed exists.",
            "Use match-cluster bootstrap, not individual-minute resampling.",
            "Require the market benchmark and order executability at every decision time.",
        ],
        "promotion": "watchlist_no_strategy_promotion",
    },
    {
        "id": "soccer_devig_efficiency_method_2024",
        "type": "peer_reviewed_research",
        "title": "Comparing two methods for testing the efficiency of sports betting markets",
        "authors": "Tadgh Hegarty; Karl Whelan",
        "published": "2024-12",
        "doi": "10.1016/j.serev.2024.100042",
        "source": "https://doi.org/10.1016/j.serev.2024.100042",
        "license": "Publisher article; no code reuse assumed",
        "evidence": {
            "markets": ["soccer", "tennis"],
            "finding": "normalized probabilities give valid tests of strong market efficiency; inverse decimal odds can bias tests against finding favourite-longshot bias",
        },
        "result": "devig_regression_method",
        "interpretation": "A market-efficiency test should use normalized margin-free probabilities rather than raw reciprocal odds.",
        "limitations": ["Research concerns efficiency-test specification, not a standalone betting strategy."],
        "qbaAction": [
            "Audit the QBA soccer market baseline and ensure the same de-vig method is used across outcomes.",
            "Keep devig method versioned and include sensitivity tests across methods.",
        ],
        "promotion": "methodology_candidate_only",
    },
]


def build_research_registry():
    studies = [dict(item) for item in STUDIES]
    return {
        "version": REGISTRY_VERSION,
        "reviewedAt": datetime.now(timezone.utc).isoformat(),
        "sourceCount": len(studies),
        "studyCount": len(studies),
        "strategyCount": 8,
        "newStudiesAreAdditionalResearchNotExtraEngines": True,
        "dataSources": [
            {
                "id": "statsbomb_open_data_xg",
                "repository": "hudl/open-data",
                "sourceCommit": "4b73468fc5b0f1950f9f66fada70ad3a4f9327cb",
                "sourceUrl": "https://github.com/hudl/open-data",
                "spdxLicense": "NOASSERTION",
                "terms": "StatsBomb states that selected data are free for research projects and genuine interest in football analytics; published outputs require StatsBomb attribution and logo and users must comply with its User Agreement/registration.",
                "verifiedCoverageRows": 80,
                "verifiedEventFiles": 4235,
                "scope": "selected league/season data, including 1. Bundesliga 2015/16 and 2023/24; not a comprehensive current feed",
                "status": "review_pending_user_agreement; not_downloaded",
                "qbaUse": "possible narrow xG/shot-quality replication only after terms and coverage are reviewed; never use for current live predictions",
                "notAProductionFeed": True,
            }
        ],
        "excludedOrRestrictedSources": [
            {
                "id": "football-data-co-uk",
                "status": "manual_research_only",
                "reason": "The current fair-use page limits use to personal/academic research, manual or at most light twice-weekly downloads, and excludes automated bots/AI data-training projects; not used by the autonomous Runner."
            }
        ],
        "studies": studies,
        "portfolioConclusions": [
            "Calibration, proper scoring rules and forecast-encompassing are promotion metrics; hit rate alone is inadequate.",
            "Market prices are an independent benchmark and must be compared at the exact decision timestamp.",
            "Bookmaker/exchange quotes must be executable asks with costs and market-specific settlement rules.",
            "A single season, individual minute, player-absent prop or isolated positive ROI cannot establish an edge.",
            "Negative studies and losing engine results remain in the record; no selection bias by deleting weak results.",
        ],
        "experimentQueue": [
            {
                "id": "football_xg_skellam_shadow",
                "priority": 1,
                "status": "blocked_pending_licensed_point_in_time_xg_data",
                "markets": ["soccer_1x2"],
                "candidate": "recent xG attack/defence + Skellam W/D/L + rolling isotonic calibration",
                "requires": ["licensed xG history", "xG publication timestamps", "strict chronological split", "matched pre-kickoff executable prices", "StatsBomb User Agreement/registration review if that source is selected"],
                "not_promoted": True,
            },
            {
                "id": "asian_handicap_probability_mapping",
                "priority": 2,
                "status": "research_only_mapping_not_implemented",
                "markets": ["asian_handicap"],
                "candidate": "Asian handicap market-implied W/D/L probability mapping",
                "requires": ["full mapping specification", "quarter-line settlement unit tests", "timestamped prices", "independent replication"],
                "not_promoted": True,
            },
            {
                "id": "inplay_aft_shadow",
                "priority": 3,
                "status": "blocked_without_executable_live_orderbook",
                "markets": ["soccer_inplay"],
                "candidate": "market-initialised Weibull accelerated failure time goal-arrival model",
                "requires": ["minute-state event feed", "executable two-sided prices", "suspension/void handling", "match-cluster bootstrap"],
                "not_promoted": True,
            },
        ],
        "promotionPolicy": {
            "noPromotionFromLiteratureROI": True,
            "noPromotionFromSingleSeason": True,
            "noPromotionWithoutPointInTimePrices": True,
            "noPromotionWithoutNetOfCostEvidence": True,
            "noPromotionWithoutClusteredUncertainty": True,
            "retainAllEightExistingEngines": True,
            "paperOnly": True,
            "realMoneyExecution": False,
        },
    }
