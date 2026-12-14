"""Worked example from the spec: raw, expected, selection to 0.1 pp; labels match."""
import unittest

from classifier.modules import duels as M
from classifier import stats_toolkit as T

# scope, duels, raw WR, expected, selection pp, execution pp, z, label, confidence
FIXTURE = [
    ("All", 513, 0.659, 0.631, 13.1, 2.8, 1.32, "Selective duelist", "confirmed"),
    ("Top", 270, 0.715, 0.698, 19.8, 1.7, 0.60, "Selective duelist", "confirmed"),
    ("Jungle", 53, 0.642, 0.489, -1.1, 15.3, 2.23, "Mechanical edge", "leaning"),
    ("Mid", 138, 0.616, 0.621, 12.1, -0.5, -0.12, "Selective duelist", "confirmed"),
    ("ADC", 49, 0.531, 0.465, -3.5, 6.5, 0.92, "Even duelist", "confirmed"),
]


class DuelWorkedExample(unittest.TestCase):
    def test_rows(self):
        for scope, n, raw, expected, sel, exe, z, label, conf in FIXTURE:
            parts = T.decompose(raw, expected, 0.5)
            self.assertAlmostEqual(parts["selection"] * 100, sel, delta=0.1, msg=scope)
            self.assertAlmostEqual(parts["execution"] * 100, exe, delta=0.15, msg=scope)   # spec table is rounded to 1 dp
            z_calc = M.mean_p_z(n, raw, expected)
            self.assertAlmostEqual(z_calc, z, delta=0.15, msg=scope)   # spec: mean-p z, small differences allowed
            got_label, uses_z = M.duel_label(n, parts["selection"] * 100, z_calc)
            self.assertEqual(got_label, label, msg=scope)
            row = {"n": n, "uses_z": uses_z, "z": z_calc}
            self.assertEqual(M.confidence_for(row), conf, msg=scope)

    def test_not_enough(self):
        self.assertEqual(M.duel_label(14, 30.0, 5.0)[0], "Not enough duels")

    def test_rule_order(self):
        self.assertEqual(M.duel_label(100, 6.0, 2.0)[0], "Complete duelist")
        self.assertEqual(M.duel_label(100, -6.0, -2.0)[0], "Forces bad duels")
        self.assertEqual(M.duel_label(100, -6.0, 0.0)[0], "Fights from behind")
        self.assertEqual(M.duel_label(100, 0.0, 0.0)[0], "Even duelist")


if __name__ == "__main__":
    unittest.main()
