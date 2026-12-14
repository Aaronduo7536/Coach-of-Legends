import io
import unittest
from contextlib import redirect_stdout

from classifier import data as data_loader
from classifier import definitions as D
from classifier import general as G
from classifier import takeaways as K
from classifier import validation
from classifier import run_all


def item(feature, role, z, d, p_bad, validated=True, style=False, conf="confirmed", games=60, module="profile",
         kappa=1.0):
    return {"feature": feature, "role": role, "z_oriented": z, "importance_d": d, "p_bad": p_bad,
            "validated": validated, "is_style_trait": style, "confidence": conf, "role_games": games,
            "kappa": kappa, "module": module, "my_value": 1.0, "pool_value": 2.0, "percentile": 50}


class TakeawayScoring(unittest.TestCase):
    def test_delta_wr(self):
        self.assertAlmostEqual(K.delta_wr_points(0.38, 0.6), 25 * 0.38 * 0.6)   # +5.7 pp
        self.assertLess(K.delta_wr_points(0.38, -0.6), 0)

    def test_effective_d_uses_lead_chain(self):
        status = {("TOP", "lane_lead_14"): {"d": 0.38}}
        lead = {("TOP", "early_deaths_14"): -0.62}
        self.assertAlmostEqual(K.effective_d("TOP", "early_deaths_14", 0.1, lead, status), 0.62 * 0.38)
        self.assertAlmostEqual(K.effective_d("TOP", "early_deaths_14", 0.5, lead, status), 0.5)

    def test_filters(self):
        items = [
            item("lane_lead_14", "TOP", 0.6, 0.38, 0.02),                       # keep
            item("cs_10", "TOP", 0.8, 0.1, 0.0, validated=False),              # watch (not validated)
            item("wards_placed_14", "JUNGLE", 2.0, 0.5, 0.0, style=True),      # never shown
            item("jg_cs_10", "JUNGLE", -0.84, 0.3, 0.99, games=36),            # improve
            item("early_deaths_14", "TOP", -0.05, 0.3, 0.9),                   # under 1 pp
            item("plates_14", "TOP", 0.9, 0.3, 0.5),                           # confidence 0.5
            item("early_deaths_14", "MIDDLE", -0.7, 0.3, 0.95, conf="leaning", games=36),   # watch
            item("cs_10", "BOTTOM", 0.5, 0.1, 0.1, conf="not_enough"),         # skipped
        ]
        keep, improve, watch = K.score_items(items, 60, {}, {})
        self.assertEqual([i["feature"] for i in keep], ["lane_lead_14"])
        self.assertEqual([i["feature"] for i in improve], ["jg_cs_10"])
        names = sorted(i["feature"] + i["role"] for i in watch)
        self.assertEqual(names, ["cs_10TOP", "early_deaths_14MIDDLE"])
        everything = keep + improve + watch
        self.assertNotIn("wards_placed_14", [i["feature"] for i in everything])

    def test_role_weight_ranks_off_role_lower(self):
        a = item("jg_cs_10", "JUNGLE", -0.84, 0.3, 0.99, games=36)
        b = item("early_deaths_14", "TOP", -0.84, 0.3, 0.99, games=68)
        _, improve, _ = K.score_items([a, b], 68, {}, {})
        by_role = {}
        for i in improve:
            by_role[i["role"]] = i["score"]
        self.assertGreater(by_role["TOP"], by_role["JUNGLE"])

    def test_outcome_swapped_for_habit(self):
        lead = item("lane_lead_14", "TOP", -0.8, 0.4, 0.95)
        lead["delta_wr"] = -8.0
        lead["score"] = 5.0
        habit = item("early_deaths_14", "TOP", -0.5, 0.3, 0.9)
        out = K.swap_outcomes_for_habits([lead], [lead, habit], {("TOP", "early_deaths_14"): -0.6}, {})
        self.assertEqual([i["feature"] for i in out], ["early_deaths_14"])
        out2 = K.swap_outcomes_for_habits([lead], [lead], {}, {})
        self.assertEqual(out2, [])

    def test_no_contradictions(self):
        k = [item("cs_10", "TOP", 1, 1, 0)]
        i = [item("cs_10", "TOP", -1, 1, 1)]
        k2, i2 = K.remove_contradictions(k, i)
        self.assertEqual(i2, [])


# ---------------------------------------------------------------------------
# General (cross-role) math on synthetic games: pool is +-1 so mean 0, sd 1 and z equals the stored value
# ---------------------------------------------------------------------------
def synthetic_rows(spec):
    """
    spec = {role: (n_games, {column: oriented_z})}.  Pool: 40 players per role, values alternate -1 / +1 (mean 0, sd 1).
    My games all carry the same value, signed by the column's good direction so the oriented z is what the spec says.
    """
    rows = []
    for role in spec:
        n_games, zs = spec[role]
        for i in range(40):
            row = {"team_position": role, "is_me": 0, "win": i % 2}
            for column in zs:
                row[column] = 1.0 if i % 2 == 0 else -1.0
                if column in ("lane_lead_14", "bot_lead_14", "jg_gold_diff_14"):
                    row["lead_primary"] = row[column]
            rows.append(row)
        for i in range(n_games):
            row = {"team_position": role, "is_me": 1, "win": i % 2}
            for column in zs:
                sign = D.GOOD_DIRECTION[column]
                row[column] = sign * zs[column]
                if column in ("lane_lead_14", "bot_lead_14", "jg_gold_diff_14"):
                    row["lead_primary"] = row[column]
            rows.append(row)
    return rows


def synthetic_status(spec):
    status = {}
    for role in spec:
        for column in spec[role][1]:
            status[(role, column)] = {"d": 0.3, "validated": True}
    return status


class GeneralMath(unittest.TestCase):
    def general(self, name, spec):
        rows = synthetic_rows(spec)
        by_role = G.split_rows(rows)
        return G.general_feature(name, G.GENERAL_FEATURES[name], by_role, synthetic_status(spec))

    def test_early_farm_general_pro_with_jungle_exception(self):
        spec = {"TOP": (68, {"cs_10": 0.78}), "JUNGLE": (36, {"jg_cs_10": -0.84}),
                "MIDDLE": (36, {"cs_10": 0.38}), "BOTTOM": (31, {"cs_10": 0.20})}
        result = self.general("early_farm", spec)
        expected = (68 * 0.78 - 36 * 0.84 + 36 * 0.38 + 31 * 0.20) / 171.0
        self.assertAlmostEqual(result["z"], expected, places=6)
        self.assertGreater(result["z"], 0)
        self.assertEqual(result["agree_text"], "3/4")
        self.assertTrue(result["is_general"])
        self.assertEqual(result["exceptions"], ["JUNGLE"])
        self.assertAlmostEqual(result["delta_wr"], 25 * 0.3 * expected, places=6)

    def test_early_deaths_general_con(self):
        spec = {"TOP": (68, {"early_deaths_14": 0.17}), "JUNGLE": (36, {"early_deaths_14": -0.62}),
                "MIDDLE": (36, {"early_deaths_14": -0.78}), "BOTTOM": (31, {"early_deaths_14": -0.24})}
        result = self.general("early_deaths", spec)
        self.assertLess(result["z"], 0)
        self.assertEqual(result["agree_text"], "3/4")
        self.assertTrue(result["is_general"])
        self.assertLess(result["delta_wr"], 0)

    def test_lead_14_not_general(self):
        spec = {"TOP": (68, {"lane_lead_14": 0.60}), "JUNGLE": (36, {"jg_gold_diff_14": -0.10}),
                "MIDDLE": (36, {"lane_lead_14": 0.19}), "BOTTOM": (31, {"bot_lead_14": -0.21})}
        result = self.general("lead_14", spec)
        self.assertEqual(result["agree_text"], "2/4")
        self.assertFalse(result["is_general"])
        self.assertEqual(result["exceptions"], [])

    def test_roles_under_ten_games_do_not_vote(self):
        spec = {"TOP": (30, {"early_deaths_14": -0.5}), "MIDDLE": (30, {"early_deaths_14": -0.5}),
                "UTILITY": (5, {"early_deaths_14": 0.9})}
        result = self.general("early_deaths", spec)
        self.assertEqual(result["agree_text"], "2/2")
        self.assertEqual(result["exceptions"], [])

    def test_vision_is_never_a_general_candidate(self):
        names = [i["feature"] for i in G.all_general(synthetic_rows({"TOP": (30, {"cs_10": 0.5})}), {})]
        self.assertNotIn("vision", names)
        self.assertNotIn("vision", G.GENERAL_FEATURES)

    def test_missing_d_is_computed_from_my_games(self):
        pairs = [(1.0, 1), (2.0, 1), (3.0, 1), (0.0, 0), (1.0, 0), (2.0, 0)]
        d = G.role_d({}, "TOP", "cs_10", pairs)
        self.assertAlmostEqual(d, 1.0, places=6)


def candidate(feature, role, zsign, tier, z_rel, score=1.0, is_general=True):
    return {"feature": feature, "role": role, "zsign": zsign, "tier": tier, "z_rel": z_rel, "score": score,
            "is_general": is_general, "z": 0.1 * zsign}


class SlotFilling(unittest.TestCase):
    def test_general_slots_fill_from_relative_when_nothing_is_confirmed(self):
        cands = [candidate("a", None, 1, "relative", 0.3), candidate("b", None, 1, "relative", 0.1),
                 candidate("c", None, -1, "relative", -0.2), candidate("d", None, -1, "relative", -0.4)]
        used = set()
        pros = K.fill_slots(cands, 1, 2, used, lambda c: False, True)
        cons = K.fill_slots(cands, -1, 2, used, lambda c: False, True)
        self.assertEqual([c["feature"] for c in pros], ["a", "b"])
        self.assertEqual([c["feature"] for c in cons], ["d", "c"])

    def test_relative_ignores_sign_and_never_repeats(self):
        cands = [candidate("a", None, 1, "relative", 0.3), candidate("b", None, 1, "relative", 0.1),
                 candidate("c", None, 1, "relative", -0.4)]
        used = set()
        pros = K.fill_slots(cands, 1, 2, used, lambda c: False, True)
        cons = K.fill_slots(cands, -1, 2, used, lambda c: False, True)
        self.assertEqual(len(pros), 2)
        self.assertEqual([c["feature"] for c in cons], ["c"])
        listed = [c["feature"] for c in pros] + [c["feature"] for c in cons]
        self.assertEqual(len(listed), len(set(listed)))

    def test_confirmed_beats_likely_beats_relative(self):
        cands = [candidate("rel", None, 1, "relative", 0.9, score=9), candidate("lik", None, 1, "likely", 0.0, score=2),
                 candidate("con", None, 1, "confirmed", 0.0, score=1)]
        pros = K.fill_slots(cands, 1, 2, set(), lambda c: False, True)
        self.assertEqual([c["feature"] for c in pros], ["con", "lik"])

    def test_tiers(self):
        base = {"validated": True, "conf": 0.9, "delta_wr": 2.0, "z": 0.5, "n": 30}
        self.assertEqual(K.assign_tier(dict(base)), "confirmed")
        self.assertEqual(K.assign_tier(dict(base, validated=False)), "likely")
        self.assertEqual(K.assign_tier(dict(base, validated=False, conf=0.5)), "relative")
        self.assertIsNone(K.assign_tier(dict(base, validated=False, conf=0.5, n=10)))
        self.assertEqual(K.assign_tier(dict(base, delta_wr=0.5, conf=0.7)), "likely")


class RealData(unittest.TestCase):
    """Acceptance checks on the real database."""

    @classmethod
    def setUpClass(cls):
        cls.payload = run_all.build_payload()
        db = data_loader.open_db()
        cls.game_rows = data_loader.load_game_rows(db)
        db.close()
        cls.status = validation.load_feature_status()

    def all_items(self):
        return self.payload["takeaways"]["items"]

    def test_slot_counts(self):
        t = self.payload["takeaways"]
        self.assertEqual(len(t["general_pro"]), 2)
        self.assertEqual(len(t["general_con"]), 2)
        self.assertLessEqual(len(t["role_pro"]), 3)
        self.assertLessEqual(len(t["role_con"]), 3)

    def test_no_feature_in_both_pros_and_cons(self):
        t = self.payload["takeaways"]
        general_pro = set(x["feature"] for x in t["general_pro"])
        general_con = set(x["feature"] for x in t["general_con"])
        self.assertEqual(general_pro & general_con, set())
        role_pro = set((x["feature"], x["role"]) for x in t["role_pro"])
        role_con = set((x["feature"], x["role"]) for x in t["role_con"])
        self.assertEqual(role_pro & role_con, set())

    def test_style_and_game_window_never_in_takeaways(self):
        for x in self.all_items():
            self.assertNotIn(x["feature"], ("wards_placed_14", "ward_kills_14", "vision"))
            self.assertFalse(x["feature"].endswith("_game"))

    def test_every_item_has_the_output_fields(self):
        keys = ["group", "feature", "role", "title", "description", "tier", "badge", "z", "z_rel", "delta_wr",
                "conf", "agree", "score", "role_breakdown"]
        for x in self.all_items():
            for k in keys:
                self.assertIn(k, x)
            self.assertTrue(len(x["title"]) > 0)
            self.assertTrue(len(x["description"]) > 20)
            self.assertIn(x["tier"], ("confirmed", "likely", "relative"))
            self.assertTrue(len(x["role_breakdown"]) > 0)
            if x["group"].startswith("general"):
                self.assertIsNone(x["role"])
            else:
                self.assertIsNotNone(x["role"])

    def test_badges_follow_tier(self):
        for x in self.all_items():
            if x["tier"] == "confirmed":
                self.assertIsNone(x["badge"])
            elif x["tier"] == "likely":
                self.assertEqual(x["badge"], "Likely")
            elif x["group"].endswith("_pro"):
                self.assertEqual(x["badge"], "Your best area")
            else:
                self.assertEqual(x["badge"], "Your weakest area")

    def test_relative_cons_say_they_are_relative(self):
        for x in self.all_items():
            if x["tier"] == "relative" and x["group"].endswith("_con"):
                self.assertIn("lowest stat", x["description"])

    def test_general_math_on_my_data(self):
        by_role = {}
        for item in G.all_general(self.game_rows, self.status):
            by_role[item["feature"]] = item
        farm = by_role["early_farm"]
        self.assertGreater(farm["z"], 0)
        self.assertTrue(farm["is_general"])
        self.assertEqual(farm["exceptions"], ["JUNGLE"])
        self.assertLess(farm["per_role"]["JUNGLE"]["z"], -0.5)
        self.assertLess(by_role["early_deaths"]["z"], 0)
        self.assertTrue(by_role["early_deaths"]["is_general"])
        self.assertFalse(by_role["lead_14"]["is_general"])
        self.assertGreater(by_role["lead_14"]["per_role"]["TOP"]["z"], 0.4)
        self.assertNotIn("vision", by_role)

    def test_verbose_prints_z_agreement_tier_and_score(self):
        buffer = io.StringIO()
        K.VERBOSE = True
        G.VERBOSE = True
        try:
            with redirect_stdout(buffer):
                run_all.build_payload()
        finally:
            K.VERBOSE = False
            G.VERBOSE = False
        out = buffer.getvalue()
        self.assertIn("z per role", out)
        self.assertIn("agree", out)
        self.assertIn("tier", out)
        self.assertIn("score", out)

    def test_every_card_has_a_table_and_contract_keys(self):
        keys = ["module", "role", "label", "confidence", "headline", "key_stat", "table", "why", "math", "caveats"]
        for card in self.payload["cards"]:
            for k in keys:
                self.assertIn(k, card)
        for card in self.payload["cards"]:
            if card["confidence"] != "not_enough" or card["module"] == "duels":
                self.assertTrue(len(card["table"]["rows"]) > 0 or card["module"] == "profile")


if __name__ == "__main__":
    unittest.main()
