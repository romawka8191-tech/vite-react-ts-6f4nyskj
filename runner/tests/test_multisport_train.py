import unittest
from runner.multisport_train import transform, loss

class TemperatureCalibrationTests(unittest.TestCase):
    def test_probabilities_sum_to_one(self):
        p=transform({"H":0.5,"D":0.3,"A":0.2},1.25)
        self.assertAlmostEqual(sum(p.values()),1.0,places=10)
    def test_temperature_one_is_identity(self):
        p={"H":0.5,"D":0.3,"A":0.2}
        self.assertEqual(transform(p,1.0),p)
    def test_lower_temperature_sharpens(self):
        p=transform({"H":0.5,"D":0.3,"A":0.2},0.5)
        self.assertGreater(p["H"],0.5)
    def test_loss_finite(self):
        rows=[{"probabilities":{"H":0.5,"D":0.3,"A":0.2},"outcome":"H"}]
        self.assertGreaterEqual(loss(rows,1.0),0)

if __name__=="__main__": unittest.main()
