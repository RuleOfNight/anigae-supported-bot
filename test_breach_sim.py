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

    def test_restricted_instinct_silences_one_turn_per_stack(self):
        fight, me, foe = battle("Life Sap", "Restricted Instinct")
        fight.inflicts = lambda _: True
        stacks = []
        for _ in range(4):
            engine.ACTIVE["Restricted Instinct"](fight, foe, me, foe.cards[0], 0)
            stacks.append(me.silence)
        self.assertEqual(stacks, [1, 2, 3, 3])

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

    def test_divine_blessing_lasts_five_turns(self):
        fight, me, foe = battle("Divine Blessing", foe_stats={**STATS, "hp": 9000})
        history = []
        for _ in range(7):
            fight._turn(me, foe)
            history.append(me.stat["atk"])
        self.assertEqual(history, [5800] * 5 + [4800] * 2)  # 20% for good, 25% for five turns

    def test_reversion_leaves_temporary_buffs(self):
        fight, me, foe = battle("Reversion", "Divine Blessing")
        engine.PASSIVE["Divine Blessing"](fight, foe, me, foe.cards[0], 0)
        me.hp = 100
        engine.PASSIVE["Reversion"](fight, me, foe, me.cards[0], 0)
        self.assertEqual(foe.stat["atk"], 5000)  # the lasting 20% is gone, the 25% is not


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


class LuckTest(unittest.TestCase):
    def outcomes(self, luck, seed=None):
        cards = [engine.Card(name, "Neutral", {**STATS, "hp": 90000, "spd": speed}, "Lucky Coin") for name, speed in (("A", 400), ("B", 500))]
        result, _ = breach.fight(cards[:1], cards[1], seed=seed, luck=luck)
        log = result["log"]
        return {(entry["round"], "team" if entry["attacker"] == "Team" else "boss"): "evaded" if entry["evaded"] else "crit" if entry["crit"] else ""
                for entry in log}, log

    def test_rounds_follow_the_script(self):
        luck = {"team_crit": [1, 4], "team_evade": [2], "boss_crit": [1, 2, 3], "boss_evade": [3, 4], "fixed": True}
        seen, log = self.outcomes(luck)
        happened = {key: value for key, value in seen.items() if value}
        self.assertEqual(happened, {(1, "team"): "crit", (1, "boss"): "crit", (2, "boss"): "evaded", (3, "boss"): "crit",
                                    (3, "team"): "evaded", (4, "team"): "evaded"})  # an evaded attack cannot crit
        self.assertGreater(len(seen), 30)
        self.assertEqual(self.outcomes(luck)[1], log)  # the coins repeat too

    def test_other_rounds_stay_random(self):
        luck = {"team_crit": [1], "team_evade": [], "boss_crit": [], "boss_evade": [], "fixed": False}
        runs = [self.outcomes(luck, seed)[0] for seed in range(20)]
        self.assertEqual({run[1, "team"] for run in runs}, {"crit"})
        self.assertGreater(len({tuple(run.items()) for run in runs}), 1)


class BreachTest(unittest.TestCase):
    def enemy_start(self, phase, difficulty, tag):
        card = breach.herald("salvation")
        original = engine.simulate
        engine.simulate = lambda *_, **__: {"bars": [((1, 0), 3), ((1, 1), 6)]}
        try:
            result = breach.simulate_breach([], card, phase, difficulty, tag)
        finally:
            engine.simulate = original
        return round(breach._enemy_multiplier(phase, difficulty, tag), 4), round(result["credit_each"], 4)

    def test_trick_room_leaves_fifteen_percent(self):
        fight, me, foe = battle("Trick Room", foe_stats={**STATS, "atk": 4000})
        cast = lambda: engine.ACTIVE["Trick Room"](fight, me, foe, me.cards[0], 0)
        cast()
        self.assertEqual((me.stat["atk"], foe.stat["atk"]), (47200, 6000))
        me.stat["atk"], foe.stat["atk"] = 1000, 5000  # already below the floor: nothing to lose, nothing given back
        cast()
        self.assertEqual((me.stat["atk"], foe.stat["atk"]), (5800, 5000))

    def test_trick_room_leaves_temporary_buffs(self):
        fight, me, foe = battle("Trick Room", foe_stats={**STATS, "atk": 4000})
        foe.buff("atk", 0.25, turns=1)
        engine.ACTIVE["Trick Room"](fight, me, foe, me.cards[0], 0)
        self.assertEqual(foe.stat["atk"], 6000 + 10000)
        foe.expire_buffs()
        self.assertEqual(foe.stat["atk"], 6000)

    def test_enemy_stats_match_the_game(self):
        team = [engine.Card(str(number), "Neutral", STATS, "") for number in range(4)]
        _, frames = breach.fight(team[:3], breach.herald("salvation"), "herald", "impossible", seed=1)
        self.assertEqual([frames[0]["enemy"][key] for key in engine.STATS], [24130] * 4)
        _, frames = breach.fight(team[:3], breach.herald("damnation"), "herald", "hard", seed=1)
        self.assertEqual([frames[0]["enemy"][key] for key in engine.STATS], [20020] * 4)
        doc = {"card_name": "Boss", "card_element": "Water", "card_talent": "Yin Yang",
               "card_hp": 79, "card_atk": 99, "card_def": 79, "card_spd": 82}
        _, frames = breach.fight(team, breach.boss(doc), "docile", "impossible", seed=1)
        self.assertEqual([frames[0]["enemy"][key] for key in engine.STATS], [36140, 45240, 36140, 37440])

    def test_trick_room_lowers_damnation(self):
        stats = {"hp": 1700, "atk": 430, "def": 430, "spd": 430}  # a usual UR A4 card at max level
        team = [engine.Card(talent, "Neutral", stats, talent, "UR", variant)
                for talent, variant in (("Trick Room", "atk"), ("Trick Room", "def"), ("Life Sap", ""))]
        for seed in range(20):
            _, frames = breach.fight(team, breach.herald("damnation"), "herald", seed=seed)
            for stat in ("atk", "def"):
                start = frames[0]["enemy"][stat]
                self.assertLess(min(frame["enemy"][stat] for frame in frames), start)

    def test_multipliers(self):
        average = 7500 * (1 + 2.2) / 2  # one run emptied the first bar only, the other both
        self.assertEqual(self.enemy_start("chaos", "medium", False), (1.0, average))
        self.assertEqual(self.enemy_start("chaos", "impossible", True), (1.95, average * 1.25 * 1.125))
        self.assertEqual(self.enemy_start("collapse", "easy", True), (0.455, average * 0.85 * 1.125))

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

    def test_credit_counts_both_bars_and_no_overkill(self):
        strong = [engine.Card(str(i), "Fire", dict.fromkeys(engine.STATS, 3000), "Life Sap") for i in range(4)]
        boss = engine.Card("Boss", "Grass", dict.fromkeys(engine.STATS, 1000), "Regeneration")
        result, frames = breach.fight(strong, boss, difficulty="impossible", seed=1)
        self.assertTrue(result["won"])
        self.assertEqual(frames[0]["enemy"]["max_hp"], 19500)
        self.assertEqual(result["damage"], 2 * 19500)
        bonus = 1.5 - 0.05 * result["rounds"]
        self.assertEqual(result["credit_each"], round(7500 * (1 + bonus) * 1.25 * 1.125))
        solo, _ = breach.fight(strong[:3], boss, difficulty="easy", seed=1)
        self.assertEqual(solo["damage"], 2 * 7000)
        self.assertEqual(solo["credit_each"], round(7500 * (2.5 - 0.05 * solo["rounds"]) * 0.85))

    def test_credit_loses_what_the_boss_healed(self):
        weak = [engine.Card(str(i), "Fire", dict.fromkeys(engine.STATS, 350), "Life Sap") for i in range(3)]
        boss = engine.Card("Boss", "Neutral", dict.fromkeys(engine.STATS, 2500), "Regeneration")
        result, frames = breach.fight(weak, boss, seed=1)
        self.assertFalse(result["won"])
        self.assertEqual(result["damage"], 25000 - frames[-1]["enemy"]["hp"])
        self.assertEqual(result["credit_each"], round(7500 * result["damage"] / 25000))

    def test_zombie_bar(self):
        boss = engine.Card("Boss", "Neutral", dict.fromkeys(engine.STATS, 1000), "Protector")
        fight = engine.Battle(engine.Side("Team", [engine.Card("A", "Neutral", STATS, "Life Sap")], True),
                              engine.Side("Boss", [boss], False), rolls=lambda *_: False)
        foe = fight.enemy
        foe.second_bar, foe.hp = True, 0
        fight._raise_zombie()
        self.assertEqual((foe.hp, foe.stat["atk"], foe.stat["def"]), (10000, 15000, 7500))
        self.assertEqual(fight._bars(), (1.0, 0.0))
        self.assertFalse(fight._decay())
        self.assertEqual((foe.hp, fight._damage_done()), (8500, 11500))
        foe.expire_buffs()
        self.assertEqual(foe.stat["def"], 10000)
        foe.hp = 1000
        self.assertTrue(fight._decay())  # decay can finish it
        fight._raise_zombie()
        self.assertFalse(foe.alive)  # and it rises only once
        self.assertEqual(round(breach._credit((1, 0.5), 2, "medium", False, 0)), 11250)

    def test_annihilation_bonus_shrinks_every_round(self):
        self.assertEqual([round(breach._annihilation(rounds), 2) for rounds in (1, 2, 6, 10, 19)], [1.45, 1.4, 1.2, 1, 1])
        self.assertEqual(round(breach._credit((1, 1), 6, "impossible", True, 0)), 23203)  # the recorded battle

    def test_heralds_have_one_bar(self):
        team = [engine.Card("A", "Fire", dict.fromkeys(engine.STATS, 3000), "Life Sap")]
        result, frames = breach.fight(team, breach.herald("damnation"), "herald", seed=1)
        self.assertEqual((result["won"], result["bars"], result["credit_each"]), (True, (1.0, 0.0), 7500))
        self.assertFalse(any(frame["enemy"]["zombie"] for frame in frames))

    def test_gambits(self):
        docs = [dict(card_name=name, card_element="Fire", card_talent="Life Sap", card_talent_description="",
                     card_hp=hp, card_atk=80, card_def=80, card_spd=80) for name, hp in (("A", 80), ("B", 120), ("C", 90))]
        team = [breach.card_from_doc(doc, familiarity=12) for doc in docs]
        boss = engine.Card("Boss", "Grass", {"hp": 1000, "atk": 2000, "def": 3000, "spd": 4000}, "Regeneration")

        def start(gambit, side="player"):
            _, frames = breach.fight(team, boss, "gambit", seed=1, gambit=gambit)
            return [frames[0][side][key] for key in ("max_hp", "atk", "def", "spd")]
        hp, atk, defense, spd = start(None)
        self.assertEqual(start("Inversion (ATK/DEF)"), [hp, defense, atk, spd])
        self.assertEqual(start("Inversion (HP/SPD)"), [spd, atk, defense, hp])
        self.assertEqual(start("Inversion (Both)"), [spd, defense, atk, hp])
        self.assertEqual(start("Attrition"), [engine.floor(hp * 0.7), atk, engine.floor(defense * 1.2), spd])
        self.assertEqual(start("Reckoning"), [hp, engine.floor(atk * 1.15), defense, spd])
        for gambit in breach.GAMBITS:
            self.assertEqual(start(gambit, "enemy"), [10000, 20000, 30000, 40000])
        champion = engine.card_stats({**dict.fromkeys(engine.STATS, 80), "hp": 120}, "UR", 1400, 3, 5, 12)  # B, not A
        self.assertEqual(start("Lone Champion"), [champion[key] * 10 for key in engine.STATS])

    def test_reckoning_raises_damage_both_ways(self):
        def side():
            return engine.Side("S", [engine.Card("A", "Fire", dict.fromkeys(engine.STATS, 1000), "Regeneration")], True)
        player, enemy = side(), side()
        breach._apply_gambit("Reckoning", player, enemy)
        self.assertEqual((player.dealt_mult, player.taken_mult), (1.2, 1.25))
        self.assertEqual((enemy.dealt_mult, enemy.taken_mult), (1, 1))

    def test_doppelganger_copies_only_the_strongest_talent(self):
        team = [engine.Card("Weak", "Fire", dict.fromkeys(engine.STATS, 200), "Protector"),
                engine.Card("Strong", "Dark", dict.fromkeys(engine.STATS, 900), "Life Sap")]
        boss = engine.Card("Boss", "Grass", dict.fromkeys(engine.STATS, 1500), "Regeneration")
        _, frames = breach.fight(team, boss, "gambit", seed=1, gambit="Doppelganger")
        start, text = frames[0]["enemy"], " ".join(frame["text"] or "" for frame in frames)
        self.assertEqual((start["max_hp"], start["elements"], start["max_mana"]), (15000, ["Grass"], 100))
        self.assertIn("**__Boss__**'s **Boss** uses **Life Sap**", text)
        self.assertNotIn("**Boss** uses **Protector**", text)

    def test_lone_champion_is_solo_only(self):
        team = [engine.Card(str(i), "Fire", dict.fromkeys(engine.STATS, 900), "Life Sap") for i in range(4)]
        with self.assertRaises(ValueError):
            breach.fight(team, team[0], "gambit", gambit="Lone Champion")
        self.assertNotIn("Lone Champion", {breach.random_gambit(tag=True) for _ in range(300)})
        self.assertIn("Lone Champion", {breach.random_gambit() for _ in range(300)})

    def test_shields_last_until_they_are_used(self):
        team = [engine.Card("A", "Fire", dict.fromkeys(engine.STATS, 300), "Protector")]
        _, frames = breach.fight(team, breach.herald("damnation"), "herald", seed=1)
        shields = [frame["enemy"]["shields"] for frame in frames]
        self.assertEqual(shields[0], 3)
        self.assertTrue(all(0 <= before - after <= 1 for before, after in zip(shields, shields[1:])))
        self.assertTrue(all(b["enemy"]["hp"] >= a["enemy"]["hp"] for a, b in zip(frames, frames[1:]) if a["enemy"]["shields"]))

    def test_curses_blessings_and_herald_shields(self):
        def sides(curse=None, blessing=None):
            def side(is_player):
                return engine.Side("S", [engine.Card("A", "Fire", dict.fromkeys(engine.STATS, 1000), "Regeneration")], is_player)
            player, enemy = side(True), side(False)
            if curse:
                breach._apply_curse(curse, player, enemy)
            if blessing:
                breach._apply_blessing(blessing, player)
            return player, enemy
        self.assertAlmostEqual(sides("Mana Drought")[0].regen, 0.4)
        self.assertEqual(sides("Silence")[0].silence, 2)
        self.assertEqual(sides("Mortal Wound")[0].heal_mult, 0.25)
        self.assertEqual(sides("Exposure")[0].taken_mult, 1.3)
        self.assertEqual(sides("Mirage Veil")[1].evasion, 0.35)
        self.assertEqual(sides(blessing="Aniverse's Valor")[0].stat, {"hp": 10000, "atk": 12000, "def": 12000, "spd": 10000})
        flow = sides(blessing="Aniverse's Flow")[0]
        self.assertEqual((flow.stat["spd"], flow.regen), (12000, 1.2))
        self.assertEqual(sides(blessing="Aniverse's Vitality")[0].hp, 13000)
        self.assertEqual(sides(blessing="Divine Shield")[0].shields, 1)
        grace = sides(blessing="Crimson Grace")[0]
        self.assertEqual((grace.lifesteal, grace.spellvamp), (0.15, 0.15))
        team = [engine.Card("A", "Fire", dict.fromkeys(engine.STATS, 300), "Life Sap")]
        _, frames = breach.fight(team, breach.herald("damnation"), "herald", seed=1)
        self.assertEqual(frames[0]["enemy"]["shields"], 3)
        for curse in breach.CURSES:
            for blessing in breach.BLESSINGS:
                breach.fight(team, breach.herald("salvation"), "herald", seed=1, curse=curse, blessing=blessing)

    def test_silence_curse_lasts_two_turns(self):
        team = [engine.Card("A", "Fire", dict.fromkeys(engine.STATS, 900), "Life Sap")]
        boss = engine.Card("Boss", "Neutral", dict.fromkeys(engine.STATS, 1000), "Protector")
        _, frames = breach.fight(team, boss, seed=1, curse="Silence")
        self.assertEqual(min(frame["round"] for frame in frames if "Life Sap" in (frame["text"] or "")), 3)

    def test_herald_stacks_raise_only_world_ender_credit(self):
        team = [engine.Card("A", "Fire", dict.fromkeys(engine.STATS, 3000), "Life Sap")]
        boss = engine.Card("Boss", "Grass", dict.fromkeys(engine.STATS, 1000), "Protector")
        plain, stacked = (breach.fight(team, boss, seed=1, herald_stacks=stacks)[0]["credit_each"] for stacks in (0, 20))
        self.assertAlmostEqual(stacked, plain * 1.05, delta=1)
        self.assertEqual(breach.fight(team, boss, "herald", seed=1, herald_stacks=20)[0]["credit_each"], 7500)

    def test_atrophy_halves_healing_and_mana(self):
        def side():
            return engine.Side("S", [engine.Card("A", "Fire", dict.fromkeys(engine.STATS, 1000), "Regeneration")], True)
        player, enemy = side(), side()
        breach._apply_gambit("Atrophy", player, enemy)
        for one in (player, enemy):
            one.hp = 1000
            one.heal(1000)
            self.assertEqual((one.hp, one.regen), (1500, 0.5))

    def test_limits(self):
        card = breach.herald("salvation")
        with self.assertRaises(ValueError):
            breach.simulate_breach([card] * 4, card, tag=False)
        with self.assertRaises(ValueError):
            breach.simulate_breach([card], card, herald_stacks=21)


if __name__ == "__main__":
    unittest.main()
