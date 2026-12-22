import asyncio
import re
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord
from discord.ext import commands

from Commands import breach_simulator
from db_methods import cards


def doc(name, element, stats, talent, description=""):
    return {"card_name": name, "card_element": element, "card_talent": talent, "card_talent_description": description,
            **{f"card_{key}": str(value) for key, value in zip(("hp", "atk", "def", "spd"), stats)}}


CARDS = [
    doc("Kanade Tachibana", "Light", (70, 89, 75, 87), "Life Sap"),
    doc("Kanade", "Fire", (84, 70, 83, 80), "Trick Room", "If the enemy familiars' **ATK** is higher than yours, your allies gain ATK"),
    doc("Kyoko Sakura", "Fire", (83, 87, 67, 83), "Trick Room", "If the enemy familiars' DEF is higher than yours, your allies gain DEF"),
    doc("Priscilla Barielle", "Fire", (90, 82, 88, 76), "Regeneration"),
    doc("Kasuka Heiwajima (Yuuhei Hanejima)", "Ground", (85, 85, 85, 85), "Lucky Coin"),
    doc("Vladilena Milize", "Grass", (90, 79, 88, 83), "Rising Resolve"),
]


class FakeCollection:
    def find(self, query, projection=None):
        rule = query["card_name"]
        found = [card for card in CARDS if re.search(rule["$regex"], card["card_name"], re.IGNORECASE)]
        cursor = SimpleNamespace(to_list=AsyncMock(return_value=found))
        cursor.sort = cursor.limit = lambda *_: cursor
        return cursor


class BreachSimulatorCommandTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.saved = {"phase": "Enraged"}
        for target in (
            patch.object(cards, "get_cards_collection", FakeCollection),
            patch.object(breach_simulator.guilds, "get_breach_boss_info", AsyncMock(side_effect=lambda _: self.saved)),
            patch.object(breach_simulator, "RUNS", 20),
        ):
            target.start()
            self.addCleanup(target.stop)

    async def run_command(self, team, boss="Vladilena Milize", **options):
        interaction = SimpleNamespace(guild=SimpleNamespace(id=1), response=AsyncMock(), followup=AsyncMock())
        cog = breach_simulator.BreachSimulator()
        await cog.breach_sim.callback(cog, interaction, boss, team, **options)
        interaction.response.defer.assert_awaited_once()
        call = interaction.followup.send.await_args
        if "view" not in call.kwargs:
            return call.args[0]
        call.kwargs["view"].to_components()
        return "\n".join(item.content for item in call.kwargs["view"].walk_children() if isinstance(item, discord.ui.TextDisplay))

    async def test_tag_team_uses_the_saved_phase(self):
        text = await self.run_command("A3F1 Kanade, A2F2 Kyoko, SR A4 Priscilla, A1H Heiwajima (Yuuhei")
        for part in ("Tag", "Vladilena Milize", "Enraged", "**Kanade** UR A3F1 · Trick Room (ATK)", "Trick Room (DEF)",
                     "SR A4 · Regeneration", "A1H · Lucky Coin", "Impossible", "Nên đánh", "chưa kiểm chứng: Lucky Coin"):
            self.assertIn(part, text)
        self.assertLess(len(text), 4000)

    async def test_solo_against_a_herald_ignores_the_phase(self):
        text = await self.run_command("A3 Kanade, A4 Priscilla", boss="Herald Of Damnation", phase="Collapse")
        self.assertIn("Solo", text)
        self.assertIn("Herald Of Damnation", text)
        self.assertIn("Phase **Herald**", text)

    async def test_phase_defaults_to_chaos_without_saved_data(self):
        self.saved = {}
        self.assertIn("Phase **Chaos**", await self.run_command("A3 Kanade"))

    async def test_boss_suggestions(self):
        async def suggest(text):
            return [choice.value for choice in await breach_simulator.boss_autocomplete(None, text)]
        self.assertEqual(await suggest("vlad"), ["Vladilena Milize"])
        self.assertEqual(await suggest("damn"), ["Herald Of Damnation"])
        self.assertEqual((await suggest(""))[:2], ["Herald Of Salvation", "Herald Of Damnation"])

    async def test_team_stats_match_the_game(self):
        team, _ = await breach_simulator.load_team("A3F1 Kanade, A2F2 Kyoko Sakura, SR A4 Priscilla Barielle", "14/13/14/12")
        self.assertEqual([sum(card.stats[key] for card in team) for key in ("hp", "atk", "def", "spd")], [1104, 1018, 1022, 1012])

    async def test_user_mistakes_get_a_message(self):
        self.assertIn("Không tìm thấy card: `Nobody`", await self.run_command("A3 Nobody"))
        self.assertIn("Không hiểu `Kanade`", await self.run_command("Kanade"))
        self.assertIn("Bonus clan", await self.run_command("A3 Kanade", clan_bonus="x"))
        self.assertIn("Không tìm thấy boss", await self.run_command("A3 Kanade", boss="Nobody"))

    async def test_extension_registers_a_valid_slash_command(self):
        bot = commands.Bot(command_prefix="5", intents=discord.Intents.none())
        await bot.load_extension("Commands.breach_simulator")
        command = bot.tree.get_command("breach_sim")
        payload = command.to_dict(bot.tree)
        self.assertEqual([option["name"] for option in payload["options"] if option.get("required")], ["boss", "team"])
        self.assertTrue(payload["options"][0]["autocomplete"])
        self.assertTrue(all(len(option["description"]) <= 100 for option in payload["options"]))


if __name__ == "__main__":
    unittest.main()
