import importlib.util
import pathlib
import unittest

ROOT=pathlib.Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("qba_engine_runner",ROOT/"engine_runner.py")
mod=importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

class RunnerTests(unittest.TestCase):
    def test_point_in_time_snapshot_stage_reads_first_appearance_audit_field(self):
        stage = mod.build_point_in_time_snapshot_stage({
            "csvRows": 9663,
            "csvRowsWithVerifiedPreKickoffFirstAppearance": 4065,
        })
        self.assertEqual(stage["status"], "partial")
        self.assertTrue(stage["partialResultUsable"])
        self.assertEqual(stage["csvRowsWithVerifiedPreKickoffAppearance"], 4065)
        self.assertIn("4065 из 9663", stage["partialResultNote"])

    def test_point_in_time_snapshot_stage_blocks_empty_or_inconsistent_evidence(self):
        empty = mod.build_point_in_time_snapshot_stage({
            "csvRows": 9663,
            "csvRowsWithVerifiedPreKickoffFirstAppearance": 0,
        })
        self.assertEqual(empty["status"], "unavailable")
        self.assertFalse(empty["partialResultUsable"])
        inconsistent = mod.build_point_in_time_snapshot_stage({
            "csvRows": 100,
            "csvRowsWithVerifiedPreKickoffFirstAppearance": 101,
        })
        self.assertEqual(inconsistent["status"], "unavailable")
        self.assertFalse(inconsistent["partialResultUsable"])

    def test_point_in_time_snapshot_stage_accepts_full_verification(self):
        stage = mod.build_point_in_time_snapshot_stage({
            "csvRows": 10,
            "csvRowsWithVerifiedPreKickoffFirstAppearance": 10,
        })
        self.assertEqual(stage["status"], "verified")
        self.assertFalse(stage["partialResultUsable"])



    def test_master_model_only_blends_matching_independent_forecasts(self):
        from datetime import datetime, timezone
        row={"home":"alpha","away":"beta","kickoff":datetime(2026,1,1,tzinfo=timezone.utc),
             "p":{"home":0.6,"draw":0.2,"away":0.2},"market_p":{"home":0.5,"draw":0.25,"away":0.25},
             "odds":{"home":2.0,"draw":3.5,"away":4.0},"actual":"home","pick":"home"}
        key="alpha|beta|2026-01-01T00:00:00+00:00"
        neural={"predictions":{"train":[{"fixtureKey":key,"probabilities":{"home":0.8,"draw":0.1,"away":0.1}}],
                               "test":[]}}
        model=mod.build_quantum_master_model([row],1,{"quantbet_neural":neural})
        self.assertEqual(model["train"]["matchedForecasts"],1)
        self.assertEqual(model["train"]["blend"]["n"],1)
        self.assertEqual(model["train"]["footInsightsBaseline"]["n"],1)
        self.assertTrue(model["paperOnly"])
        self.assertFalse(model["executionEnabled"])
        self.assertFalse(model["realMoneyExecution"])
        self.assertIn("verified timezone-aware pre-kickoff bookmaker prices are unavailable", model["promotionGate"]["reasons"])

    def test_eight_engine_agents_are_independent_and_execution_is_reported_separately(self):
        from agent_team import build_agent_team, AGENT_SPECS
        self.assertEqual(len(AGENT_SPECS),8)
        sources=[{"id":"smart_odds","repository":"sparegk/smart-odds","commit":"abc","status":"source_checkout_compiled","integrationStatus":"native_library_executed_on_qba_fixtures"}]
        team=build_agent_team(sources,{"smart_odds":{"train":{"roi":0.1},"test":{"roi":-0.1}}},"loaded")
        self.assertEqual(team["agents"]["smart_odds"]["status"],"executed")
        self.assertEqual(team["agents"]["sportsdata_agents"]["status"],"unavailable")
        self.assertEqual(team["coordinator"]["aggregationStatus"],"not_started")
        self.assertTrue(team["paperOnly"])
        self.assertFalse(team["executionEnabled"])
        self.assertFalse(team["realMoneyExecution"])
        self.assertTrue(team["agents"]["smart_odds"]["paperOnly"])
        self.assertFalse(team["agents"]["smart_odds"]["executionEnabled"])
        self.assertFalse(team["agents"]["smart_odds"]["realMoneyExecution"])

    def test_deduplicates_repeated_fixture_predictions_using_latest_pre_kickoff_snapshot(self):
        from datetime import datetime, timezone
        kickoff = datetime(2026, 6, 1, 18, 0, tzinfo=timezone.utc)
        base = {"home": "alpha", "away": "beta", "league": "Premier League",
                "kickoff": kickoff, "actual": "home"}
        rows = [
            {**base, "published_at": "2026-06-01T10:00:00+00:00", "version": "old"},
            {**base, "published_at": "2026-06-01T17:00:00+00:00", "version": "latest"},
        ]
        unique, dropped = mod.dedupe_foot_fixtures(rows)
        self.assertEqual(len(unique), 1)
        self.assertEqual(dropped, 1)
        self.assertEqual(unique[0]["version"], "latest")

    def test_first_hash_appearance_uses_mainline_order_not_commit_timestamps(self):
        # The first-parent order says A precedes B even though B has an earlier
        # committer timestamp. Selection must follow Git ancestry, not clock values.
        order={"commit-A":0,"commit-B":1}
        # B's timestamp is earlier, but B is later in the mainline ancestry.
        first={"first_public_commit_order":1,"first_public_commit_at":"2026-06-01T18:00:00+00:00"}
        self.assertFalse(mod.is_earlier_mainline_appearance(first,"commit-B",order))
        self.assertTrue(mod.is_earlier_mainline_appearance(first,"commit-A",order))
        self.assertTrue(mod.is_earlier_mainline_appearance(None,"commit-A",order))
        self.assertFalse(mod.is_earlier_mainline_appearance(None,"unknown",order))

    def test_first_public_commit_is_checked_against_csv_hash_and_all_timestamps(self):
        from datetime import datetime, timezone
        row={"id":"101","hash":"0123456789abcdef","kickoff_utc":"2026-06-01T18:00:00Z",
             "pin_filled_at_utc":"2026-06-01T17:00:00Z","logged_before_kickoff":True}
        index={"101":{"0123456789abcdef"}}
        good=mod.evaluate_tipsaudit_first_appearance(row,datetime(2026,6,1,17,5,tzinfo=timezone.utc),index)
        self.assertTrue(good["accepted"])
        late=mod.evaluate_tipsaudit_first_appearance(row,datetime(2026,6,1,18,0,tzinfo=timezone.utc),index)
        self.assertIn("public_appearance_not_before_kickoff",late["reasons"])
        bad_hash=mod.evaluate_tipsaudit_first_appearance(row,datetime(2026,6,1,17,5,tzinfo=timezone.utc),{"101":{"ffffffffffffffff"}})
        self.assertIn("csv_hash_mismatch",bad_hash["reasons"])
        no_flag={**row,"logged_before_kickoff":False}
        rejected=mod.evaluate_tipsaudit_first_appearance(no_flag,datetime(2026,6,1,17,5,tzinfo=timezone.utc),index)
        self.assertIn("missing_logged_before_kickoff",rejected["reasons"])

    def test_first_public_appearance_uses_first_snapshot_row_not_later_fill(self):
        from datetime import datetime, timezone
        row={"id":"102","hash":"abcdef0123456789","kickoff_utc":"2026-06-01T18:00:00Z",
             "logged_at_utc":"2026-06-01T17:00:00Z","logged_before_kickoff":True}
        result=mod.evaluate_tipsaudit_first_appearance(
            row,datetime(2026,6,1,17,5,tzinfo=timezone.utc),{"102":{"abcdef0123456789"}})
        self.assertIn("missing_fill_timestamp_field",result["reasons"])
        later_fill={**row,"pin_filled_at_utc":"2026-06-01T17:10:00Z"}
        result=mod.evaluate_tipsaudit_first_appearance(
            later_fill,datetime(2026,6,1,17,5,tzinfo=timezone.utc),{"102":{"abcdef0123456789"}})
        self.assertIn("public_commit_before_quote_time",result["reasons"])

    def test_quote_timestamp_requires_explicit_timezone(self):
        self.assertIsNotNone(mod.parse_time_with_timezone("2026-06-01T17:55:00Z"))
        self.assertIsNone(mod.parse_time_with_timezone("2026-06-01T17:55:00"))

    def test_tipsaudit_legacy_server_time_is_normalized(self):
        row={"pin_filled_at_utc":None,"logged_at_utc":"2026-07-27T18:00:00+00:00"}
        self.assertEqual(mod.tipsaudit_quote_timestamp(row).isoformat(),"2026-07-27T15:00:00+00:00")
        row={"pin_filled_at_utc":"2026-10-01T12:30:00+00:00","logged_at_utc":"2026-10-01T12:00:00+00:00"}
        self.assertEqual(mod.tipsaudit_quote_timestamp(row).isoformat(),"2026-10-01T12:30:00+00:00")

    def test_normalizes_team_names(self):
        self.assertEqual(mod.norm_team("Arsenal FC"),"arsenal")
        self.assertEqual(mod.norm_team("Atlético de Madrid"),"atletico de madrid")

    def test_market_quotes_without_real_pre_kickoff_timestamp_are_rejected(self):
        row={"kickoff_utc":"2026-06-01T18:00:00Z","home":"Alpha","away":"Beta","result":"1",
             "fair_prob_home":"0.5","fair_prob_draw":"0.25","fair_prob_away":"0.25",
             "best_soft_home":"9.0","best_soft_draw":"9.0","best_soft_away":"9.0",
             "pin_open_home":"2.0","pin_open_draw":"3.5","pin_open_away":"4.0"}
        grouped,audit=mod.valid_tips([row], {})
        self.assertEqual(grouped,{})
        self.assertEqual(audit["missing_or_unverified_exact_hash"],1)

    def test_market_quotes_require_exact_verified_id_hash_and_pre_kickoff_timestamp(self):
        from datetime import datetime, timezone
        row={"id":"fixture-1","record_hash":"0123456789abcdef",
             "kickoff_utc":"2026-06-01T18:00:00Z","quote_timestamp":"2026-06-01T17:55:00Z",
             "home":"Alpha","away":"Beta","result":"1","fair_prob_home":"0.5",
             "fair_prob_draw":"0.25","fair_prob_away":"0.25","best_soft_home":"2.0",
             "best_soft_draw":"3.5","best_soft_away":"4.0","pin_open_home":"2.0",
             "pin_open_draw":"3.5","pin_open_away":"4.0"}
        verified={("fixture-1","0123456789abcdef"):{
            "quote_timestamp":datetime(2026,6,1,17,50,tzinfo=timezone.utc)}}
        grouped,audit=mod.valid_tips([row],verified)
        self.assertEqual(audit["eligible_quotes"],1)
        self.assertEqual(grouped[("alpha","beta")][0]["quote_timestamp"].isoformat(),"2026-06-01T17:50:00+00:00")
        self.assertEqual(grouped[("alpha","beta")][0]["record_hash"],"0123456789abcdef")

        # A timestamp in the mutable CSV must not bypass a missing exact id+hash proof.
        grouped,audit=mod.valid_tips([row],{})
        self.assertEqual(grouped,{})
        self.assertEqual(audit["missing_or_unverified_exact_hash"],1)

        # A different hash for the same fixture is not the verified record.
        mismatched={("fixture-1","ffffffffffffffff"):verified[("fixture-1","0123456789abcdef")]}
        grouped,audit=mod.valid_tips([row],mismatched)
        self.assertEqual(grouped,{})
        self.assertEqual(audit["missing_or_unverified_exact_hash"],1)

        # Verified quote time at kickoff is rejected even if the CSV timestamp is earlier.
        late={("fixture-1","0123456789abcdef"):{
            "quote_timestamp":datetime(2026,6,1,18,0,tzinfo=timezone.utc)}}
        grouped,audit=mod.valid_tips([row],late)
        self.assertEqual(grouped,{})
        self.assertEqual(audit["quote_not_pre_kickoff"],1)

    def test_profitability_model_is_train_only_and_uses_untouched_holdout(self):
        adapter=(ROOT/"upstream_adapter.py").read_text(encoding="utf-8")
        self.assertIn('"profitabilityModel":profit_model_result',adapter)
        self.assertIn('profit_model.fit(profit_features(train_rows),y_train)',adapter)
        self.assertIn('profit_features(test_rows)',adapter)
        self.assertIn('"fitScope":"training partition only; no test fitting, no test threshold search"',adapter)
        self.assertIn('"target":"settled 1X2 outcome; not direct future-profit labels"',adapter)
        self.assertIn('def profitability_research_gate(validation_metrics, test_metrics, independent_roi_datasets=1):',adapter)
        self.assertIn('validation_roi > 0',adapter)
        self.assertIn('profit_gate=profitability_research_gate(',adapter)
        self.assertIn('"promotionGate":profit_gate',adapter)
        self.assertIn('def cluster_bootstrap_ci(ledger, samples=2000):',adapter)
        self.assertIn('league + UTC kickoff date cluster bootstrap',adapter)
        self.assertIn('chronological validation ROI is not positive',adapter)

    def test_engine_ledger_reports_cluster_competition_day_and_time_windows(self):
        import importlib.util
        import json
        import sys
        import tempfile
        from pathlib import Path
        adapter_path=ROOT/"upstream_adapter.py"
        with tempfile.TemporaryDirectory() as temp:
            input_path=Path(temp)/"input.json"
            output_path=Path(temp)/"output.json"
            input_path.write_text(json.dumps({"rows":[],"split":0}),encoding="utf-8")
            old_argv=sys.argv
            try:
                sys.argv=[str(adapter_path),"smart_odds",str(input_path),str(output_path)]
                spec=importlib.util.spec_from_file_location("qba_upstream_adapter_test",adapter_path)
                adapter=importlib.util.module_from_spec(spec)
                spec.loader.exec_module(adapter)
            finally:
                sys.argv=old_argv
        # UTC normalization must be shared by all engines, including offsets
        # that cross a calendar-day boundary.
        utc_cluster=adapter.ledger_context({
            "league":"League A","kickoff":"2026-01-02T00:30:00+02:00"
        })
        self.assertEqual(utc_cluster["gameDayUtc"],"2026-01-01")
        self.assertEqual(utc_cluster["cluster"],"league a|2026-01-01")
        ledger=[]
        for i,(league,day,pnl) in enumerate([
            ("League A","2026-01-01",1.0),("League A","2026-01-01",-1.0),
            ("League B","2026-01-02",2.0),("League B","2026-01-02",-1.0),
        ]):
            ledger.append({"stake":1.0,"profit":pnl,"won":pnl>0,
                           "competition":league,"gameDayUtc":day,
                           "cluster":league.lower()+"|"+day,
                           "kickoff":day+"T12:00:00Z"})
        metrics=adapter.metrics_from_ledger(ledger)
        self.assertEqual(metrics["clusterBootstrap95"]["clusters"],2)
        self.assertEqual(metrics["breakdowns"]["byCompetition"]["League A"]["bets"],2)
        self.assertEqual(metrics["breakdowns"]["byGameDayUtc"]["2026-01-02"]["bets"],2)
        self.assertEqual(sum(x["bets"] for x in metrics["breakdowns"]["chronologicalQuartiles"].values()),4)

    def test_chronological_quartiles_sort_kickoffs_by_utc_not_offset_text(self):
        import ast
        import types
        source=(ROOT/"upstream_adapter.py").read_text(encoding="utf-8")
        tree=ast.parse(source)
        nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in {"_ledger_summary","_ledger_breakdowns"}]
        isolated=ast.Module(body=nodes,type_ignores=[])
        namespace={}
        exec(compile(isolated,"upstream_adapter.py","exec"),namespace)
        ledger=[
            {"stake":1,"profit":1,"won":True,"competition":"League","gameDayUtc":"2026-01-01",
             "kickoff":"2026-01-01T00:30:00+02:00"},
            {"stake":1,"profit":-1,"won":False,"competition":"League","gameDayUtc":"2025-12-31",
             "kickoff":"2025-12-31T23:00:00+00:00"},
            {"stake":1,"profit":1,"won":True,"competition":"League","gameDayUtc":"2026-01-01",
             "kickoff":"2026-01-01T01:00:00+00:00"},
            {"stake":1,"profit":-1,"won":False,"competition":"League","gameDayUtc":"2026-01-01",
             "kickoff":"2026-01-01T02:00:00+00:00"},
        ]
        windows=namespace["_ledger_breakdowns"](ledger)["chronologicalQuartiles"]
        self.assertEqual(windows["Q1"]["start"],"2025-12-31T22:30:00+00:00")

    def test_costed_fixed_stake_backtest(self):
        rows=[{"actual":"home","p":{"home":.7,"draw":.2,"away":.1},"market_p":{"home":.6,"draw":.25,"away":.15},
               "odds":{"home":2.0,"draw":3.5,"away":6.0}}]
        m=mod.run_bets(rows,"footinsights_favorite")
        self.assertEqual(m["bets"],1)
        self.assertEqual(m["wins"],1)
        self.assertGreater(m["profit_units"],0)

    def test_no_bet_when_no_positive_value(self):
        rows=[{"actual":"home","p":{"home":.2,"draw":.4,"away":.4},"market_p":{"home":.6,"draw":.25,"away":.15},
               "odds":{"home":1.2,"draw":2.0,"away":2.0}}]
        m=mod.run_bets(rows,"value_edge_10pct",.10)
        self.assertEqual(m["bets"],0)
        self.assertIsNone(m["roi"])

    def test_result_contract_is_paper_only(self):
        self.assertEqual(mod.MANIFEST.get("mode"), "paper_research_only")
        self.assertTrue(mod.MANIFEST.get("paperOnly"))
        self.assertFalse(mod.MANIFEST.get("executionEnabled"))
        self.assertFalse(mod.MANIFEST.get("realMoneyExecution"))
        self.assertEqual(mod.COSTS["stake"],1.0)

    def test_full_neural_engines_are_enabled(self):
        by_id={s["id"]:s for s in mod.MANIFEST["sources"]}
        self.assertEqual(by_id["forecasting_platform"]["probe"],"install_test")
        self.assertEqual(by_id["quantbet"]["probe"],"install_test")
        self.assertEqual(by_id["quantbet"]["installExtra"],"dev")
        self.assertIn("full upstream pytorch package",by_id["quantbet"]["restriction"].lower())
        self.assertIn("--extra-index-url",by_id["quantbet"]["preInstall"])
        self.assertIn("https://download.pytorch.org/whl/cpu",by_id["quantbet"]["preInstall"])

    def test_adapter_and_packager_compile_and_keep_model_assets(self):
        adapter=ROOT/"upstream_adapter.py"
        packager=ROOT/"package_upstreams.py"
        compile(adapter.read_text(encoding="utf-8"),str(adapter),"exec")
        package_source=packager.read_text(encoding="utf-8")
        compile(package_source,str(packager),"exec")
        self.assertIn("quantbet_neural",adapter.read_text(encoding="utf-8"))
        self.assertNotIn('".pth"',package_source)
        self.assertIn("Keep every tracked source/data/model artifact",package_source)

    def test_quantbet_neural_adapter_uses_native_probabilities(self):
        adapter=(ROOT/"upstream_adapter.py").read_text(encoding="utf-8")
        runner=(ROOT/"engine_runner.py").read_text(encoding="utf-8")
        self.assertIn('probability_source="QuantBet native SuperSoccerNet"',adapter)
        self.assertIn('source["integrationStatus"]="blocked_dependencies_not_installed"',runner)
        self.assertIn('engines=["quantbet_safe","quantbet_value","quantbet_neural"]',runner)

    def test_strategy_cluster_bootstrap_resamples_league_utc_days(self):
        from datetime import datetime, timezone
        rows=[]
        outcomes=["home","away","home","away","home","away","home","away"]
        for index, actual in enumerate(outcomes):
            day=index//2
            rows.append({
                "league":"Premier League" if index<4 else "Champions League",
                "kickoff":datetime(2026,1,1+day,18,0,tzinfo=timezone.utc),
                "actual":actual,
                "p":{"home":0.60,"draw":0.20,"away":0.20},
                "market_p":{"home":0.55,"draw":0.25,"away":0.20},
                "odds":{"home":2.0,"draw":3.5,"away":4.0},
            })
        ci=mod.cluster_bootstrap_ci_strategy(rows,"footinsights_favorite",samples=100)
        self.assertIsNotNone(ci)
        self.assertEqual(ci["clusters"],4)
        self.assertEqual(ci["samples"],100)
        self.assertEqual(ci["method"],"league + UTC kickoff date cluster bootstrap")
        self.assertLessEqual(ci["low"],ci["high"])

    def test_strategy_cluster_bootstrap_refuses_single_cluster_and_missing_provenance(self):
        from datetime import datetime, timezone
        row={
            "league":"Premier League",
            "kickoff":datetime(2026,1,1,18,0,tzinfo=timezone.utc),
            "actual":"home",
            "p":{"home":0.60,"draw":0.20,"away":0.20},
            "market_p":{"home":0.55,"draw":0.25,"away":0.20},
            "odds":{"home":2.0,"draw":3.5,"away":4.0},
        }
        self.assertIsNone(mod.cluster_bootstrap_ci_strategy([row,row.copy()],"footinsights_favorite",samples=20))
        missing={**row,"league":""}
        self.assertIsNone(mod.cluster_bootstrap_ci_strategy([row,missing],"footinsights_favorite",samples=20))

    def test_all_strategy_profiles_use_cluster_ci_for_promotion(self):
        runner=(ROOT/"engine_runner.py").read_text(encoding="utf-8")
        self.assertIn('cluster_ci=cluster_bootstrap_ci_strategy(test,name,threshold)',runner)
        self.assertIn('"testClusterBootstrap95":cluster_ci',runner)
        self.assertIn('"promotionGate":promotion_gate(train_metrics,test_metrics,cluster_ci)',runner)


if __name__=="__main__":
    unittest.main()
