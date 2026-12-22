import itertools
import random
import unittest
from pathlib import Path

from breach_sim import breach, engine

STATS = {"hp": 400, "atk": 400, "def": 400, "spd": 400}


def battle(talent="", foe_talent="", rarity="UR", foe_stats=STATS, variant=""):
    me = engine.Side("player", [engine.Card("a", "Neutral", STATS, talent, rarity, variant)], True)
    foe = engine.Side("enemy", [engine.Card("b", "Neutral", foe_stats, foe_talent)], False)
    fight = engine.Battle(me, foe, random.Random(1), rolls=lambda *_: False)
    fight.round = 1
    return fight, me, foe


class StatusTest(unittest.TestCase):
    def test_silence_stops_skills_for_three_turns(self):
        fight, me, foe = battle("Life Sap")
        me.silence = 3
        damage = []
        for _ in range(4):
            before = foe.hp
            fight._turn(me, foe)
            damage.append(before - foe.hp)
        self.assertEqual(damage[0], damage[2])
        self.assertGreater(damage[3], damage[2])

    def test_recoil_keeps_silence_out(self):
        fight, me, foe = battle("Recoil", "Restricted Instinct")
        fight._turn(me, foe)
        for _ in range(20):
            engine.ACTIVE["Restricted Instinct"](fight, foe, me, foe.cards[0], 0)
        self.assertEqual(me.silence, 0)

    def test_stun_skips_one_turn(self):
        fight, me, foe = battle()
        me.stunned = True
        fight._turn(me, foe)
        self.assertEqual(foe.hp, 4000)
        fight._turn(me, foe)
        self.assertLess(foe.hp, 4000)

    def test_shield_absorbs_one_hit(self):
        fight, me, foe = battle()
        me.shields = 1
        self.assertEqual(fight.skill(foe, me, 500), 0)
        self.assertEqual(fight.skill(foe, me, 500), 500)

    def test_skill_cap_applies_to_the_enemy_only(self):
        fight, me, foe = battle(foe_stats={**STATS, "hp": 9000})
        me.hp = me.max_hp = 90000
        self.assertEqual(fight.skill(me, foe, 8000, true=True), 8000)
        self.assertEqual(fight.skill(foe, me, 8000, true=True), 5000)
        self.assertEqual(fight.skill(foe, me, 8000, true=True, capped=False), 8000)

    def test_divine_blessing_ends_after_five_turns(self):
        fight, me, foe = battle("Divine Blessing", foe_stats={**STATS, "hp": 9000})
        history = []
        for _ in range(6):
            fight._turn(me, foe)
            history.append(me.stat["atk"])
        self.assertEqual(len(set(history[:5])), 1)
        self.assertEqual(history[0] - history[5], engine.floor(1000 * 4000 / 4400))
        self.assertEqual(history[5], 4400)


class EveryPairTest(unittest.TestCase):
    def test_every_talent_against_every_other_keeps_a_sane_state(self):
        small = {"hp": 450, "atk": 380, "def": 390, "spd": 380}
        big = {"hp": 2925, "atk": 2567, "def": 2860, "spd": 2697}
        pairs = itertools.product(sorted(engine.SUPPORTED), repeat=2)
        for seed, (mine, theirs) in enumerate(pairs):
            names = (mine, mine, "Life Sap", "Trick Room")
            me = engine.Side("player", [engine.Card(name, "Fire", small, name) for name in names], True)
            foe = engine.Side("enemy", [engine.Card("boss", "Grass", big, theirs)], False)
            engine.Battle(me, foe, random.Random(seed)).run()
            for side in (me, foe):
                state = (mine, theirs, side.name, side.hp, side.max_hp, side.stat, side.mana)
                self.assertTrue(0 <= side.hp <= side.max_hp, state)
                self.assertTrue(min(side.stat[key] for key in ("atk", "def", "spd")) >= 1, state)
                self.assertTrue(0 <= side.mana <= side.max_mana, state)


class BreachTest(unittest.TestCase):
    def enemy_start(self, phase, difficulty, tag):
        card = breach.herald("salvation")
        seen = []
        original = engine.simulate
        engine.simulate = lambda team, enemy, runs, seed, multiplier: seen.append(multiplier) or {"average_damage": 1000}
        try:
            result = breach.simulate_breach([], card, phase, difficulty, tag)
        finally:
            engine.simulate = original
        return round(seen[0], 4), round(result["credit_each"], 4)

    def test_multipliers(self):
        self.assertEqual(self.enemy_start("chaos", "medium", False), (1.0, 1000))
        self.assertEqual(self.enemy_start("chaos", "impossible", True), (1.95, 1000 * 1.25 * 1.125))
        self.assertEqual(self.enemy_start("collapse", "easy", True), (0.455, 1000 * 0.85 * 1.125))

    def test_phase_stats_agree_with_the_dungeon_levels_used_by_the_bot(self):
        def scale(level):
            return 1 + level * 0.005
        levels = {("docile", "hard"): 1600, ("docile", "impossible"): 1950, ("chaos", "hard"): 1800,
                  ("chaos", "impossible"): 2205, ("enraged", "hard"): 2200, ("enraged", "impossible"): 2700,
                  ("collapse", "impossible"): 990}
        for (phase, difficulty), level in levels.items():
            expected = breach.PHASE[phase] * breach.DIFFICULTY[difficulty][0]
            self.assertAlmostEqual(scale(level) / scale(1400), expected, delta=0.02)

    def test_herald_stats(self):
        self.assertEqual(breach.herald("damnation").stats["hp"], 1608)  # 90 * 2 * 5.5 * 1.3 * 1.25
        self.assertEqual(breach.herald("damnation").talent, "Restricted Instinct")
        self.assertEqual(breach.herald("salvation", "Fire").element, "Fire")

    def test_variant_is_read_from_the_talent_text(self):
        cases = {
            "If the enemy familiars' DEF is higher than yours, your allies gain DEF equal to __60__%": "def",
            "While your health is **low**, increase the ATK of all allied familiars by __30__%.": "atk",
            "Every round, deal __3__% of the enemy's max HP as **Water** damage.": "Water",
            "change the element of all familiars to **Dark** and equip": "Dark",
            "Deal **True** damage equal to __5__%": "",
        }
        for text, expected in cases.items():
            self.assertEqual(breach._variant(text), expected, text)

    def test_example_file_runs(self):
        team, enemy, options = breach._load(str(Path(breach.__file__).parent / "example_breach.json"))
        self.assertEqual(len(team), 4)
        results = breach.compare_difficulties(team, enemy, **{**options, "runs": 20})
        self.assertEqual(set(results), set(breach.DIFFICULTY))
        self.assertTrue(all(result["credit_each"] > 0 for result in results.values()))

    def test_team_text(self):
        team = breach.parse_team("A4 Totoro, a2h Chisa Kotegawa,SR A4 F2 Kasuka Heiwajima (Yuuhei Hanejima), A5 2B")
        self.assertEqual([tuple(card.values()) for card in team], [
            ("Totoro", "UR", 4, 0), ("Chisa Kotegawa", "UR", 2, 12),
            ("Kasuka Heiwajima (Yuuhei Hanejima)", "SR", 4, 4), ("2B", "UR", 5, 0)])
        for bad in ("Totoro", "SR A5 Rem", "A6 Rem", "", "A1 a, A1 b, A1 c, A1 d, A1 e"):
            with self.assertRaises(ValueError):
                breach.parse_team(bad)

    def test_clan_bonus_text(self):
        self.assertEqual(breach.parse_clan_bonus("14/13/14/12"), {"hp": 14, "atk": 13, "def": 14, "spd": 12})
        for bad in ("14", "a/b/c/d", "1/2/3/400"):
            with self.assertRaises(ValueError):
                breach.parse_clan_bonus(bad)

    def test_talent_spelling_from_the_database(self):
        self.assertEqual(breach._talent_name("Copy Cat"), "Copycat")
        self.assertEqual(breach._talent_name("Life Sap [PSV]"), "Life Sap")

    def test_limits(self):
        card = breach.herald("salvation")
        with self.assertRaises(ValueError):
            breach.simulate_breach([card] * 4, card, tag=False)
        with self.assertRaises(ValueError):
            breach.simulate_breach([card], card, herald_stacks=21)


if __name__ == "__main__":
    unittest.main()
