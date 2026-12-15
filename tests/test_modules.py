"""Pure label rules for the later modules, plus a check that every module returns the card contract."""
import unittest

from classifier.modules import death_cost, lead_conversion, session_tilt, champ_pool, spikes, objectives, fights
from classifier import run_all


class LabelRules(unittest.TestCase):
    def test_death_bucket_order(self):
        self.assertEqual(death_cost.bucket_for(True, True, True, True), "Holding gold")
        self.assertEqual(death_cost.bucket_for(False, True, True, True), "Solo")
        self.assertEqual(death_cost.bucket_for(False, False, True, True), "Gank")
        self.assertEqual(death_cost.bucket_for(False, False, False, True), "Fight")
        self.assertEqual(death_cost.bucket_for(False, False, False, False), "Other")

    def test_death_cost_formula(self):
        # 400 bounty + 30 s * (400 gpm + 0.5 * 500 xpm) per minute + 300 objective
        self.assertAlmostEqual(death_cost.death_cost(400, 30, 400, 500, 300), 400 + 0.5 * 650 + 300)

    def test_lead_labels(self):
        self.assertEqual(lead_conversion.lead_label(-2.5, 0, 0.5, 0.4, 0, 30, 20)[0], "Gives leads away")
        self.assertEqual(lead_conversion.lead_label(0, 2.1, 0.5, 0.4, 0, 30, 20)[0], "Comeback player")
        self.assertEqual(lead_conversion.lead_label(0, 0, 0.2, 0.4, -2.5, 30, 20)[0], "Lane is the bottleneck")
        self.assertEqual(lead_conversion.lead_label(0.3, 0, 0.5, 0.4, 0, 30, 20)[0], "Closer")
        self.assertEqual(lead_conversion.lead_label(0.3, 0, 0.3, 0.4, 0, 30, 20)[0], "Converts as expected")

    def test_sessions(self):
        h = 3600000
        games = [{"start_ms": 0, "end_ms": h // 2, "win": 1},
                 {"start_ms": h // 2 + 10 * 60000, "end_ms": h, "win": 0},        # 10 min gap: same session
                 {"start_ms": h + 61 * 60000, "end_ms": 3 * h, "win": 1}]         # 61 min gap: new session
        sessions = session_tilt.split_sessions(games)
        self.assertEqual([len(s) for s in sessions], [2, 1])

    def test_session_features(self):
        rows = session_tilt.features_for_session([1, 0, 0, 1])
        self.assertEqual(rows, [[1, 0, 0], [2, 0, 0], [3, 1, 1], [4, 1, 2]])

    def test_session_labels(self):
        self.assertEqual(session_tilt.session_label([0, -3, 0], [-1, -2, -1], [1, 1, 1], 12), "Wins less after a loss")
        self.assertEqual(session_tilt.session_label([-1, 0, 0], [-0.5, -2, -1], [1, 1, 1], 12), "Late-session fade")
        self.assertEqual(session_tilt.session_label([0, 0, 0], [-0.5, -2, -1], [1, 1, 1], 12), "Steady")
        self.assertEqual(session_tilt.session_label([0, 0, 0], [-0.5, -2, -1], [1, 1, 1], 9), "Not enough sessions")

    def test_pool_labels(self):
        self.assertEqual(champ_pool.pool_label(0.7, 0.6, 0.5, False, []), "Specialist")
        self.assertEqual(champ_pool.pool_label(0.3, 0.5, 0.5, True, []), "Spread thin")
        self.assertEqual(champ_pool.pool_label(0.5, 0.5, 0.5, False, ["Teemo"]), "Has a champ to bench")
        self.assertEqual(champ_pool.pool_label(0.5, 0.5, 0.5, False, []), "Balanced pool")

    def test_spike_labels(self):
        self.assertEqual(spikes.spike_label(0.6, 0.5, 0.2, 0.1, 3.0), ("Spike abuser", "confirmed"))
        self.assertEqual(spikes.spike_label(0.6, 0.5, 0.1, 0.2, 3.0)[0], "Wastes spikes")
        self.assertEqual(spikes.spike_label(0.4, 0.5, 0.2, 0.1, -3.0)[0], "Slow leveler")
        self.assertEqual(spikes.spike_label(0.52, 0.5, 0.2, 0.1, 0.3)[0], "Even spikes")
        self.assertEqual(spikes.spike_label(0.6, 0.5, 0.2, 0.1, 1.5)[1], "leaning")

    def test_objective_states(self):
        self.assertEqual(objectives.classify_position(False, 100), "dead")
        self.assertEqual(objectives.classify_position(True, 2999), "present")
        self.assertEqual(objectives.classify_position(True, 3001), "elsewhere")

    def test_objective_labels(self):
        self.assertEqual(objectives.objective_label(2.5, True, True, 0, False, 0, False, False)[0], "Objective player")
        self.assertEqual(objectives.objective_label(0, False, False, 2.5, True, 0, False, False)[0], "Dies before objectives")
        self.assertEqual(objectives.objective_label(0, False, False, 0, False, 2.5, True, True)[0], "Split pressure")
        self.assertEqual(objectives.objective_label(0, False, False, 0, False, 2.5, True, False)[0], "Absent at objectives")
        self.assertEqual(objectives.objective_label(0, False, False, 0, False, 0, False, False)[0], "Typical")

    def test_fight_labels(self):
        self.assertEqual(fights.fight_label(39, 5.0), "Not enough fights")
        self.assertEqual(fights.fight_label(40, 2.0), "Fight swinger")
        self.assertEqual(fights.fight_label(40, -2.0), "Struggles in fights")
        self.assertEqual(fights.fight_label(40, 0.5), "Neutral in fights")

    def test_respawn_timer_grows(self):
        from classifier import events
        self.assertLess(events.respawn_seconds(5, 10), events.respawn_seconds(5, 25))
        self.assertLess(events.respawn_seconds(3, 5), events.respawn_seconds(12, 5))


class ContractOnRealData(unittest.TestCase):
    def test_every_module_follows_the_card_contract(self):
        payload = run_all.build_payload()
        modules_seen = set()
        for card in payload["cards"]:
            modules_seen.add(card["module"])
            for k in ["module", "role", "label", "confidence", "headline", "key_stat", "table", "why", "math", "caveats"]:
                self.assertIn(k, card)
            self.assertIn(card["confidence"], ["confirmed", "leaning", "not_enough"])
        self.assertEqual(len(modules_seen), 9)


if __name__ == "__main__":
    unittest.main()
