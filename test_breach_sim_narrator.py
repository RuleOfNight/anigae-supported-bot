"""Compares the simulated battle message with the text AniGame really posted.

recorded_lines.json holds every line of the recorded battles, with team names
replaced by player/enemy, card names by CARD and emojis removed.
"""
import json
import random
import re
import unittest
from pathlib import Path

from breach_sim import breach, engine, narrator
from test_breach_sim_engine import BATTLES, build_side, replay_rolls

LINES = json.loads((Path(engine.__file__).parent / "recorded_lines.json").read_text(encoding="utf-8"))
# Casts without any effect that the mana model places one round early or late.
MISTIMED = {
    "1 card vs Regeneration": 3, "3 cards, 3 actives vs Rising Resolve": 1,
    "Recoil, 2 actives vs Restricted Instinct": 1, "Reversion triggers in round 3": 3,
    "Breach tag battle, 4 cards vs World-Ender Yin Yang": 2,
}


def normalise(text):
    return re.sub(r"'s \*\*[^*]+\*\* uses", "'s **CARD** uses", text)


class NarratorTest(unittest.TestCase):
    def test_every_recorded_line(self):
        for battle in BATTLES:
            with self.subTest(battle["name"]):
                teller = narrator.Narrator()
                engine.Battle(build_side("player", battle["player"]), build_side("enemy", battle["enemy"]),
                              rolls=replay_rolls(battle), narrator=teller).run()
                mine = [[frame["round"], normalise(frame["text"])] for frame in teller.frames if frame["text"]]
                real, position, missing = LINES[battle["name"]], 0, []
                for line in real["lines"]:
                    if line in mine[position:]:
                        position = mine.index(line, position) + 1
                    else:
                        missing.append(line)
                self.assertEqual(len(missing), MISTIMED.get(battle["name"], 0), missing)
                if "last_round" not in real:  # recorded without the closing line
                    continue
                last, text = real["last_round"]
                self.assertEqual(" ".join(line for round_, line in mine if round_ == last), text)

    def test_every_talent_can_be_told(self):
        for talent in engine.SUPPORTED:
            for other in engine.SUPPORTED:
                team = [engine.Card(f"Card{i}", "Fire", dict.fromkeys(engine.STATS, 320), talent) for i in range(4)]
                boss = engine.Card("Boss", "Grass", dict.fromkeys(engine.STATS, 2200), other)
                result, frames = breach.fight(team, boss, seed=1)
                self.assertTrue(frames[-1]["text"].endswith("has won the battle!"))
                self.assertEqual(frames[-1]["enemy"]["hp"], result["enemy_hp"])
                self.assertNotRegex(" ".join(frame["text"] or "" for frame in frames), r"None|\bnan\b|by __0__")

    def test_telling_does_not_change_the_battle(self):
        team = [engine.Card("A", "Fire", dict.fromkeys(engine.STATS, 320), talent) for talent in ("Life Sap", "Brutality", "Undying Will", "Poison")]
        boss = engine.Card("Boss", "Grass", dict.fromkeys(engine.STATS, 2200), "Divine Fortune")
        told, _ = breach.fight(team, boss, seed=5)
        enemy = engine.Side("Boss", [boss], False, 1.3)
        enemy.trick_floor, enemy.second_bar = breach.TRICK_FLOOR, True
        silent = engine.Battle(engine.Side("Team", team, True), enemy, random.Random(5)).run()
        self.assertEqual(told["log"][-1]["enemy"], silent["log"][-1]["enemy"])
        self.assertEqual(told["damage"], silent["damage"])


if __name__ == "__main__":
    unittest.main()
