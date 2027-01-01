"""Replays recorded AniGame battles through the engine.

Only crit and evade rolls come from the recording. Damage, healing, stats and
the round in which each talent is cast must all come out of the engine.
"""
import json
import random
import unittest
from pathlib import Path

from breach_sim import engine

BATTLES = json.loads((Path(engine.__file__).parent / "recorded_battles.json").read_text(encoding="utf-8"))


def build_side(name, data):
    cards = [
        engine.Card(f"{name}{i}", c["element"], dict.fromkeys(engine.STATS, 0), c["talent"], c["rarity"], c["variant"])
        for i, c in enumerate(data["cards"])
    ]
    cards[0].stats = {key: value // 10 for key, value in zip(engine.STATS, data["start"])}
    side = engine.Side(name, cards, is_player=name == "player")
    side.trick_floor, side.second_bar = data.get("trick_floor", 0.0), data.get("second_bar", False)
    return side


def replay_rolls(battle):
    recorded = iter(battle["attacks"])
    current = {}

    def rolls(kind, attacker):
        if kind == "evade":
            current["hit"] = next(recorded, None) or {"evaded": False, "crit": False}
            return current["hit"]["evaded"]
        return current["hit"]["crit"]

    return rolls


def replay(battle):
    return engine.Battle(build_side("player", battle["player"]), build_side("enemy", battle["enemy"]),
                         rolls=replay_rolls(battle)).run()


class ReplayTest(unittest.TestCase):
    def test_recorded_battles(self):
        for battle in BATTLES:
            with self.subTest(battle["name"]):
                log = replay(battle)["log"]
                for mine, real in zip(log, battle["attacks"]):
                    self.assertEqual({key: mine[key] for key in real}, real)
                self.assertEqual(len(log), len(battle["attacks"]))


class RuleTest(unittest.TestCase):
    def test_official_element_examples(self):
        cases = [
            (["Water"] * 3, ["Fire"], 1.5), (["Water", "Water", "Grass"], ["Fire"], 1.17),
            (["Fire", "Water", "Electric"], ["Water"], 0.92), (["Grass"] * 3, ["Fire"], 0.5),
            (["Neutral"], ["Null"], 1.15), (["Null"], ["Null"], 0.85),
            (["Fire"], ["Null", "Fire", "Fire"], 0.83 * 0.95),
        ]
        for attackers, defenders, expected in cases:
            self.assertAlmostEqual(engine.element_multiplier(attackers, defenders), expected, places=6)

    def test_card_stats_round_down(self):
        base = {"hp": 80, "atk": 97, "def": 66, "spd": 82}
        self.assertEqual(list(engine.card_stats(base, "Rare", 90, 3, 2).values()), [265, 321, 218, 272])

    def test_team_stats_shown_by_the_game(self):
        """`.team view` totals from the recordings: familiarity, Holo, SR/UR and clan bonus together."""
        clan = {"hp": 14, "atk": 13, "def": 14, "spd": 12}
        teams = [
            ([((85, 80, 82, 80), "UR", 4, 4), ((110, 70, 76, 84), "UR", 4, 12), ((92, 84, 84, 80), "UR", 1, 12)], [1393, 1117, 1167, 1160]),
            ([((84, 70, 83, 80), "UR", 3, 2), ((83, 87, 67, 83), "UR", 2, 4), ((90, 82, 88, 76), "SR", 4, 0)], [1104, 1018, 1022, 1012]),
            ([((90, 82, 88, 76), "SR", 4, 0), ((81, 93, 80, 80), "SR", 4, 0), ((78, 82, 89, 91), "UR", 5, 12)], [1104, 1131, 1152, 1094]),
        ]
        for cards, expected in teams:
            stats = [engine.card_stats(dict(zip(engine.STATS, base)), rarity, 60 if rarity == "UR" else 50, 3, asc, fam, clan)
                     for base, rarity, asc, fam in cards]
            self.assertEqual([sum(card[key] for card in stats) for key in engine.STATS], expected)

    def test_what_the_damage_dealt_bonus_covers(self):
        def battle(talent, bonus):
            team = [engine.Card("A", "Neutral", dict.fromkeys(engine.STATS, 1000), talent)]
            boss = engine.Card("Boss", "Neutral", dict.fromkeys(engine.STATS, 5000), "Protector")
            fight = engine.Battle(engine.Side("Team", team, True), engine.Side("Boss", [boss], False), rolls=lambda *_: False)
            fight.player.dealt_mult, fight.player.mana, fight.round = bonus, 100, 1
            return fight

        def skill(talent, bonus):
            fight = battle(talent, bonus)
            fight._use_talents(fight.player, fight.enemy)
            return fight.player.dealt_total

        def status(name, value, bonus):
            fight = battle("Life Sap", bonus)
            setattr(fight.enemy, name, value)
            fight._suffer_statuses(fight.enemy, fight.player)
            return fight.player.dealt_total

        def reflected(bonus):
            fight = battle("Reflector", bonus)
            fight.player.reflect = 0.23
            fight._damage(fight.enemy, fight.player, 5000)
            return fight.player.dealt_total

        for talent in ("Life Sap", "Elemental Drain", "Vengeance"):
            self.assertAlmostEqual(skill(talent, 1.4), skill(talent, 1) * 1.4, delta=1)
        for talent in ("Devour", "Final Verdict", "Brutality"):
            fights = [battle(talent, bonus) for bonus in (1, 1.4)]
            for fight in fights:
                fight.round, fight.player.stored, fight.player.verdict = 6, 5000, (3, 0.2)
                fight.player.once.add(("verdict",))
                fight._use_talents(fight.player, fight.enemy)
            self.assertGreater(fights[0].player.dealt_total, 0)
            self.assertEqual(fights[0].player.dealt_total, fights[1].player.dealt_total)
        self.assertEqual((reflected(1), reflected(1.4)), (1150, 1150))
        self.assertAlmostEqual(status("burn", 1, 1.4), status("burn", 1, 1) * 1.4, delta=1)
        self.assertEqual(status("recoil", 0.03, 1.4), status("recoil", 0.03, 1))

    def test_omniscient_hack_raises_the_same_sources(self):
        def dealt(*talents):
            team = [engine.Card(name, "Neutral", dict.fromkeys(engine.STATS, 500), name) for name in talents]
            boss = engine.Card("Boss", "Neutral", dict.fromkeys(engine.STATS, 5000), "Protector")
            fight = engine.Battle(engine.Side("Team", team, True), engine.Side("Boss", [boss], False), rolls=lambda *_: False)
            fight.player.mana, fight.round = 100, 1
            fight._use_talents(fight.player, fight.enemy)
            return fight.player.dealt_total
        for talent, bonus in (("Life Sap", 1.3), ("Elemental Drain", 1.3), ("Devour", 1)):
            self.assertAlmostEqual(dealt("Omniscient Hack", talent), dealt("Protector", talent) * bonus, delta=1)

    def test_undying_will_raises_coin_rolls(self):
        def changed(talent, bonus):
            cards = [engine.Card("A", "Fire", dict.fromkeys(engine.STATS, 1000), talent)]
            boss = engine.Card("Boss", "Fire", dict.fromkeys(engine.STATS, 1000), "Protector")
            fight = engine.Battle(engine.Side("Team", cards, True), engine.Side("Boss", [boss], False), random.Random(3))
            fight.player.dealt_mult, fight.player.mana, fight.round = bonus, 100, 1
            fight._use_talents(fight.player, fight.enemy)
            return sum(abs(side.stat[key] - 10000) for side in (fight.player, fight.enemy) for key in ("atk", "def", "spd")) \
                + sum(abs(side.max_hp - 10000) for side in (fight.player, fight.enemy))
        for talent in ("Lucky Coin", "Unlucky Coin"):
            self.assertGreater(changed(talent, 1), 0)
            self.assertAlmostEqual(changed(talent, 1.4), changed(talent, 1) * 1.4, delta=1)

    def test_every_supported_talent_runs_with_four_cards(self):
        stats = {"hp": 450, "atk": 380, "def": 390, "spd": 380}
        boss = engine.Card("boss", "Grass", {"hp": 2925, "atk": 2567, "def": 2860, "spd": 2697}, "Rising Resolve")
        for talent in engine.SUPPORTED:
            with self.subTest(talent):
                team = [engine.Card(str(i), "Fire", stats, talent) for i in range(4)]
                result = engine.simulate(team, boss, runs=20, seed=1, enemy_multiplier=1.3)
                self.assertGreater(result["average_damage"], 0)
                self.assertEqual(result["unverified"], [talent] if talent in engine.UNVERIFIED else [])
                boss_with_it = engine.Card("boss", "Grass", boss.stats, talent)
                self.assertGreater(engine.simulate(team, boss_with_it, runs=20, seed=1)["average_damage"], 0)

    def test_undying_will_survives_until_its_own_turn(self):
        stats = {"hp": 100, "atk": 100, "def": 100, "spd": 100}
        team = engine.Side("player", [engine.Card("a", "Fire", stats, "Undying Will")], True)
        boss = engine.Side("enemy", [engine.Card("b", "Fire", {**stats, "hp": 9000}, "")], False)
        battle = engine.Battle(team, boss, rolls=lambda *_: False)
        battle.round = 1
        battle._damage(boss, team, 5000)  # a skill kills the team
        self.assertEqual((team.hp, team.alive), (0, True))
        battle._attack(boss, team)  # the normal attack after it does not
        self.assertEqual((team.hp, team.alive), (0, True))
        before = boss.hp
        self.assertFalse(battle._turn(team, boss))
        self.assertEqual(team.hp, 200)
        self.assertEqual(before - boss.hp, engine.floor((1000 / 1000 * (1000 / 2.9) + 220) / 3 * 0.75 * 1.4))
        battle._damage(boss, team, 5000)
        self.assertFalse(team.alive)

    def test_arcane_affinity_works_both_ways(self):
        self.assertGreater(engine.element_multiplier(["Fire"], ["Grass"], 0.34), 1.5)
        self.assertLess(engine.element_multiplier(["Grass"], ["Fire"], 0.34), 0.5)

    def test_unknown_talent_is_rejected(self):
        card = engine.Card("x", "Fire", dict.fromkeys(engine.STATS, 100), "Not A Talent")
        with self.assertRaises(ValueError):
            engine.simulate([card], card)


if __name__ == "__main__":
    unittest.main()
