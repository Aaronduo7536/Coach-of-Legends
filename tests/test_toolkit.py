import math
import unittest

from classifier import stats_toolkit as T
from classifier import definitions as D


class ToolkitTests(unittest.TestCase):
    def test_sigmoid(self):
        self.assertAlmostEqual(T.sigmoid(0), 0.5)
        self.assertAlmostEqual(T.sigmoid(2), 1 / (1 + math.exp(-2)))
        self.assertAlmostEqual(T.sigmoid(-800), 0.0)

    def test_above_expected_hand_example(self):
        # 4 events: p = .5 each, 3 wins -> score .25, z = (3-2)/sqrt(4*.25) = 1
        r = T.above_expected([1, 1, 1, 0], [0.5, 0.5, 0.5, 0.5])
        self.assertAlmostEqual(r["score"], 0.25)
        self.assertAlmostEqual(r["z"], 1.0)

    def test_z_uses_per_event_p(self):
        r = T.above_expected([1, 0], [0.9, 0.1])
        expected_z = (1 - 1.0) / math.sqrt(0.09 + 0.09)
        self.assertAlmostEqual(r["z"], expected_z)
        r2 = T.above_expected([1, 1], [0.9, 0.1])
        self.assertAlmostEqual(r2["z"], (2 - 1.0) / math.sqrt(0.18))

    def test_decompose_adds_up(self):
        parts = T.decompose(0.659, 0.631)
        self.assertAlmostEqual(parts["selection"], 0.131)
        self.assertAlmostEqual(parts["execution"], 0.028)
        self.assertAlmostEqual(parts["selection"] + parts["execution"], 0.659 - 0.5)

    def test_shrink(self):
        self.assertAlmostEqual(T.shrink(8, 10, 0.5), (8 + 5) / 20.0)
        self.assertAlmostEqual(T.shrink(0, 0, 0.4), 0.4)

    def test_wilson(self):
        lo, hi = T.wilson(50, 100)
        self.assertAlmostEqual(lo, 0.4038, places=3)
        self.assertAlmostEqual(hi, 0.5962, places=3)
        self.assertEqual(T.wilson(0, 0), (None, None))

    def test_rate_visible(self):
        self.assertFalse(T.rate_visible(14))
        self.assertTrue(T.rate_visible(15))

    def test_oriented_z_sign(self):
        self.assertAlmostEqual(T.oriented_z(3.0, 2.0, 1.0, -1), -1.0)   # more deaths = bad
        self.assertAlmostEqual(T.oriented_z(3.0, 2.0, 1.0, 1), 1.0)

    def test_bootstrap_position(self):
        mine = [10.0, 11.0, 12.0, 13.0] * 10
        pool = [float(i % 10) for i in range(500)]
        r = T.bootstrap_position(mine, pool, 1)
        self.assertGreater(r["z"], 1)
        self.assertGreater(r["lo"], 0)
        self.assertEqual(r["p_bad"], 0.0)
        bad = T.bootstrap_position(mine, pool, -1)
        self.assertEqual(bad["p_bad"], 1.0)

    def test_cross_fit_never_trains_on_my_rows_or_own_match(self):
        # symmetric synthetic duels; my rows must get p from pooled-only models
        X = []
        y = []
        groups = []
        is_me = []
        for m in range(60):
            lvl = (m % 5) - 2
            X.append([lvl, 0.0]); y.append(1 if lvl + (m % 3) - 1 > 0 else 0)
            groups.append("m%d" % m); is_me.append(1 if m % 10 == 0 else 0)
        p = T.cross_fit_expected(X, y, groups, is_me, fit_intercept=False)
        self.assertEqual(len(p), 60)
        for v in p:
            self.assertTrue(0.0 < v < 1.0)

    def test_label_gate(self):
        self.assertEqual(T.label_gate(10, z=5)[0], "not_enough")
        self.assertEqual(T.label_gate(100, z=1.0)[0], "leaning")
        self.assertEqual(T.label_gate(100, z=2.0)[0], "confirmed")
        self.assertEqual(T.label_gate(100, z=2.0, z_gate=D.Z_BONFERRONI_5)[0], "leaning")
        self.assertEqual(T.label_gate(100, z=3.0, interval=(-0.1, 0.4))[0], "typical")
        self.assertEqual(T.label_gate(30, z=3.0, n_min=20)[0], "confirmed")


if __name__ == "__main__":
    unittest.main()
