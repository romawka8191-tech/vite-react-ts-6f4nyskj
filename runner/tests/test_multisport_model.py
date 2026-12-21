import unittest
from runner.multisport_model import fit_temperature, score

class ModelCalibrationTests(unittest.TestCase):
    def test_temperature_is_positive_and_finite(self):
        rows=[{"probabilities":{"H":.7,"D":.2,"A":.1},"outcome":"H"} for _ in range(40)]
        t=fit_temperature(rows)
        self.assertGreater(t,0)
        self.assertLessEqual(t,4)
    def test_score_reports_metrics(self):
        rows=[{"probabilities":{"H":.7,"D":.2,"A":.1},"outcome":"H"} for _ in range(5)]
        result=score(rows,1.0)
        self.assertEqual(result["matches"],5)
        self.assertIn("logLoss",result)
        self.assertIn("brierScore",result)
    def test_no_roi_claim(self):
        rows=[{"probabilities":{"H":.7,"D":.2,"A":.1},"outcome":"H"} for _ in range(5)]
        self.assertNotIn("roi",score(rows,1.0))

if __name__=="__main__": unittest.main()
