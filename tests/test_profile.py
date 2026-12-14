import unittest

from classifier.modules import profile as P
from classifier import validation as V
from classifier import definitions as D


class ProfileRules(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(P.profile_label(0.8, 0.5, 1.1), "strength")
        self.assertEqual(P.profile_label(-0.9, -1.2, -0.4), "weakness")
        self.assertEqual(P.profile_label(0.8, -0.1, 1.1), "leaning")    # interval crosses pooled
        self.assertEqual(P.profile_label(0.2, 0.1, 0.4), "typical")

    def test_good_direction_makes_more_deaths_bad(self):
        self.assertEqual(D.GOOD_DIRECTION["early_deaths_14"], -1)
        self.assertEqual(D.GOOD_DIRECTION["cs_10"], 1)

    def test_validation_direction_and_time_check(self):
        good = {"time_check_pass": True, "beats_baseline": True, "perm_pass": True}
        ok, why = V.decide_validated(1, good, 0.4, "lane_lead_14")
        self.assertTrue(ok)
        bad_time = dict(good, time_check_pass=False)
        ok, why = V.decide_validated(1, bad_time, 0.4, "lane_lead_14")
        self.assertFalse(ok)
        bad_base = dict(good, beats_baseline=False)
        self.assertFalse(V.decide_validated(1, bad_base, 0.4, "lane_lead_14")[0])
        # wrong sign: deaths should have negative d
        self.assertFalse(V.decide_validated(1, good, 0.3, "early_deaths_14")[0])
        self.assertFalse(V.decide_validated(0, good, 0.4, "lane_lead_14")[0])

    def test_model_checks(self):
        row = {"model_auc": 0.6, "base_auc": 0.63, "time_base_auc": 0.6, "time_model_auc": 0.55, "perm_pass": 1}
        checks = V.evaluate_model_checks(row)
        self.assertFalse(checks["time_check_pass"])
        self.assertFalse(checks["beats_baseline"])


if __name__ == "__main__":
    unittest.main()
