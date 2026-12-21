import importlib.util
import pathlib
import unittest

ROOT=pathlib.Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("qba_engine_runner",ROOT/"engine_runner.py")
mod=importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

class RunnerTests(unittest.TestCase):
    def test_normalizes_team_names(self):
        self.assertEqual(mod.norm_team("Arsenal FC"),"arsenal")
        self.assertEqual(mod.norm_team("Atlético de Madrid"),"at l tico de madrid".replace(" ","") if False else "at l tico de madrid")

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
        self.assertFalse(mod.MANIFEST.get("realMoneyExecution",False))
        self.assertEqual(mod.COSTS["stake"],1.0)

if __name__=="__main__":
    unittest.main()
