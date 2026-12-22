import asyncio
import io
import re
import unittest
from functools import partial
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord
from aiohttp import web
from aiohttp.test_utils import TestServer
from PIL import Image
from discord.components import _component_factory
from discord.ext import commands

from Commands import breach_battle_image, breach_battle_styles, breach_simulator
from db_methods import cards


UPLOADED_BANNER = breach_simulator.uploaded_banner  # replaced by a stub in the command tests



def _picture():
    data = io.BytesIO()
    Image.new("RGB", (60, 80), (200, 40, 40)).save(data, "PNG")
    return data.getvalue()


PICTURE = _picture()


def doc(name, element, stats, talent, description=""):
    return {"card_name": name, "card_element": element, "card_talent": talent, "card_talent_description": description,
            "card_picture": f"https://example.com/{len(name)}.png",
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
        self.downloads, self.banners = [], {}

        async def choose(user_id, _, style):
            self.banners[user_id] = style
        for target in (
            patch.object(cards, "get_cards_collection", FakeCollection),
            patch.object(breach_simulator.guilds, "get_breach_boss_info", AsyncMock(side_effect=lambda _: self.saved)),
            patch.object(breach_simulator, "FRAME_SECONDS", 0),
            patch.object(breach_simulator, "uploaded_banner", lambda _: "https://cdn.example.com/banner.jpg"),
            patch.object(breach_simulator, "download_pictures", self.download),
            patch.object(breach_simulator.players, "get_breach_banner", AsyncMock(side_effect=lambda user: self.banners.get(user))),
            patch.object(breach_simulator.players, "set_breach_banner", choose),
            patch.dict(breach_simulator._previews, clear=True),
        ):
            target.start()
            self.addCleanup(target.stop)

    async def download(self, sources):
        self.downloads.append(sources)
        return [PICTURE for _ in sources]

    async def run_command(self, team, boss="Vladilena Milize", **options):
        """Run the slash command and return the text of every version of the message."""
        self.message, self.views = AsyncMock(), []

        async def edit(view, attachments=None, **_):
            if attachments:
                self.file = attachments[0]
            self.record(view)
            return self.message

        self.message.edit.side_effect = edit
        user = SimpleNamespace(id=7, display_name="my_clan")
        interaction = SimpleNamespace(guild=SimpleNamespace(id=1), user=user, response=AsyncMock(), followup=AsyncMock())

        async def send(content=None, view=None, file=None, **_):
            self.file = file
            self.record(view) if view else self.views.append(content)
            return self.message

        interaction.followup.send.side_effect = send
        cog = breach_simulator.BreachSimulator()
        await cog.breach_sim.callback(cog, interaction, boss, team, **options)
        interaction.response.defer.assert_awaited_once()
        return self.views

    def record(self, view):
        view.to_components()
        text = "\n".join(item.content for item in view.walk_children() if isinstance(item, discord.ui.TextDisplay))
        self.assertLessEqual(len(text), 4000)
        if "Đang tạo trận đấu" in text:
            self.loading = text
            return
        self.views.append(text)
        self.last_view = view

    async def test_tag_battle_plays_like_the_game(self):
        fight = partial(breach_simulator.breach.fight, seed=1)  # in unlucky battles the team falls before it acts
        with patch.object(breach_simulator.breach, "fight", fight):
            views = await self.run_command("A3F1 Kanade, A2F2 Kyoko, SR A4 Priscilla, A1H Heiwajima (Yuuhei")
        self.assertIn("**Tag Battle 4v1**  ·  Medium  ·  Enraged", views[0])
        self.assertIn("Team my\\_clan", views[0])
        self.assertIn("### Round 1 / 19\n> ", views[1])
        self.assertIn("goes first!", views[1])
        self.assertIn("### Round 1 / 19\n-# ", views[2])
        self.assertTrue(any("**Kanade** uses **Trick Room** <:Trick_Room:" in text for text in views))
        self.assertIn("**__Vladilena Milize__** uses", " ".join(views))
        self.assertIn("has won the battle!", views[-1])
        self.assertRegex(views[-1], "🏆 Chiến thắng|💀 Thất bại")
        self.assertIn("### Credit mỗi người: ", views[-1])
        self.assertTrue(any("`▼ " in text for text in views))
        self.assertIn("chưa có log thật để đối chiếu: Lucky Coin", views[-1])
        self.assertGreater(len(views), 8)
        self.assertEqual(Image.open(self.file.fp).size, (breach_battle_image.WIDTH, breach_battle_image.HEIGHT))
        gallery = next(item for item in self.last_view.walk_children() if isinstance(item, discord.ui.MediaGallery))
        self.assertEqual(gallery.items[0].media.url, "https://cdn.example.com/banner.jpg")

    async def test_battle_is_announced_with_text_only(self):
        with patch.object(self, "record", wraps=self.record) as record:
            await self.run_command("A3 Kanade, A4 Priscilla")
        loading = record.call_args_list[0].args[0]
        self.assertFalse([item for item in loading.walk_children() if isinstance(item, discord.ui.MediaGallery)])
        self.assertIn("Đang tạo trận đấu", self.loading)
        self.assertEqual(self.downloads, [[
            ["https://example.com/6.png", "https://www.anigame.gg/cards/Kanade.png"],
            ["https://example.com/18.png", "https://www.anigame.gg/cards/Priscilla_Barielle.png"],
            ["https://example.com/16.png", "https://www.anigame.gg/cards/Vladilena_Milize.png"]]])

    async def test_heralds_use_anigame_art(self):
        await self.run_command("A3 Kanade", boss="Herald Of Damnation")
        self.assertEqual(self.downloads[0][-1], ["https://www.anigame.gg/cards/Herald_Of_Damnation.png"])

    async def test_pictures_are_requested_with_a_bot_name(self):
        """imgur refuses aiohttp's default name with 429, which left every panel without a picture."""
        async def handle(request):
            named = request.headers["User-Agent"].startswith("CaeserDiscordBot")
            return web.Response(body=PICTURE) if named else web.Response(status=429)
        app = web.Application()
        app.router.add_get("/card.png", handle)

        async def home_page(_):
            return web.Response(text="<html>", content_type="text/html")
        app.router.add_get("/deleted.png", home_page)
        async with TestServer(app) as server:
            url = lambda path: str(server.make_url(path))
            pictures = await breach_battle_image.download_pictures(
                [[url("/card.png")], [url("/missing.png"), url("/card.png")], [url("/deleted.png")]])
        self.assertEqual(pictures, [PICTURE, PICTURE, None])

    def test_banner_survives_bad_pictures(self):
        picture = io.BytesIO()
        Image.new("RGBA", (40, 900), (255, 0, 0, 90)).save(picture, "PNG")
        slot = {"name": "Kasuka Heiwajima (Yuuhei Hanejima)", "element": "Void", "talent": "Atmospheric Acceleration", "label": "UR A5 H"}
        for size in range(1, 5):
            pictures = [picture.getvalue(), b"broken", None, b""][:size] + [None]
            for key, (_, draw) in breach_battle_styles.STYLES.items():
                if key != "panels":  # small teams make that one narrower
                    drawn = Image.open(draw([slot] * size, slot, pictures))
                    self.assertEqual(drawn.size, (breach_battle_image.WIDTH, breach_battle_image.HEIGHT), key)
            banner = breach_battle_image.draw_banner([slot] * size, slot, pictures)
            width, height = Image.open(banner).size
            self.assertEqual(height, breach_battle_image.HEIGHT)
            self.assertEqual(width == breach_battle_image.WIDTH, size >= 2)

    async def test_banner_setting_decides_the_style(self):
        drawn = {key: (label, lambda *_, key=key: key) for key, (label, _) in breach_battle_styles.STYLES.items()}
        with patch.object(breach_battle_styles, "STYLES", drawn):
            async def styles(setting, times):
                return {await breach_battle_styles.build_banner([{}, {}], [], setting) for _ in range(times)}
            for key in drawn:
                self.assertEqual(await styles(key, 3), {key})
            self.assertEqual(await styles("default", 60), {"panels", "blade"})
            self.assertEqual(await styles("removed style", 60), {"panels", "blade"})
            self.assertEqual(await styles("any", 300), set(drawn))

    async def test_battle_uses_the_setting_of_its_caller(self):
        self.banners[7] = "lake"
        with patch.object(breach_simulator, "build_banner", AsyncMock(return_value=io.BytesIO(PICTURE))) as build:
            await self.run_command("A3 Kanade")
            self.assertEqual(build.call_args.args[2], "lake")
            self.banners = {8: "ink"}  # someone else's choice
            await self.run_command("A3 Kanade")
            self.assertEqual(build.call_args.args[2], "default")

    async def test_anyone_can_change_their_own_banner(self):
        await self.run_command("A3 Kanade")
        ids = [item.custom_id for item in self.last_view.walk_children() if isinstance(item, discord.ui.Button)]
        self.assertEqual(ids, ["breach_banner_setting"])  # still there when the battle is over
        press = SimpleNamespace(user=SimpleNamespace(id=9, name="other"), response=AsyncMock(), followup=AsyncMock(),
                                edit_original_response=AsyncMock())
        await breach_simulator.BannerButton().callback(press)
        sent = press.followup.send.call_args.kwargs
        self.assertTrue(sent["ephemeral"])
        self.assertNotIn("file", sent)
        view = sent["view"]
        self.assertEqual([option.value for option in view.select.options if option.default], ["default"])
        self.assertEqual(len(view.select.options), len(breach_battle_styles.STYLES) + 2)
        view.select._values = ["burn"]
        await view._pick(press)
        self.assertEqual(self.banners, {9: "burn"})
        edited = press.edit_original_response.call_args.kwargs
        edited["view"].to_components()
        self.assertEqual([option.value for option in edited["view"].select.options if option.default], ["burn"])
        self.assertEqual(Image.open(edited["attachments"][0].fp).size, (breach_battle_image.WIDTH, breach_battle_image.HEIGHT))
        downloads = len(self.downloads)
        await breach_simulator.banner_preview("burn")
        self.assertEqual(len(self.downloads), downloads)  # drawn once

    async def test_setting_button_survives_a_restart(self):
        bot = commands.Bot("!", intents=discord.Intents.none())
        await breach_simulator.setup(bot)
        views = bot.persistent_views
        self.assertEqual([item.custom_id for view in views for item in view.walk_children() if isinstance(item, discord.ui.Button)],
                         ["breach_banner_setting"])

    def test_edits_reuse_the_uploaded_banner(self):
        media = {"url": "https://cdn.discordapp.com/a/banner.jpg", "proxy_url": "", "height": 1, "width": 1}
        gallery = {"type": 12, "id": 2, "items": [{"media": media, "description": None, "spoiler": False}]}
        component = _component_factory({"type": 17, "id": 1, "accent_color": 1, "spoiler": False, "components": [gallery]})
        message = SimpleNamespace(components=[component])
        self.assertEqual(UPLOADED_BANNER(message), media["url"])
        self.assertIsNone(UPLOADED_BANNER(SimpleNamespace(components=[])))

    def test_long_turns_stay_within_the_limit(self):
        lines = breach_simulator.fit(["x" * 3000, "short", "y" * 900], 1500)
        self.assertLessEqual(sum(map(len, lines)), 1500)
        self.assertEqual(lines[1], "short")

    async def test_herald_ignores_the_phase(self):
        views = await self.run_command("A3 Kanade, A4 Priscilla", boss="Herald Of Damnation", phase="Collapse", difficulty="hard")
        self.assertIn("**Solo 2v1**  ·  Hard  ·  Herald", views[0])
        self.assertIn("Herald Of Damnation", views[0])

    async def test_gambit_is_named_and_random_by_default(self):
        views = await self.run_command("A3 Kanade", gambit="Lone Champion", phase="Docile")
        self.assertIn("Gambit\n-# 🎲 Lone Champion", views[0])
        four = "A3 Kanade, A2 Kyoko, A4 Priscilla, A1 Heiwajima (Yuuhei"
        self.assertIn("không đánh Tag được", (await self.run_command(four, gambit="Lone Champion"))[0])
        self.assertIn("🎲 ", (await self.run_command(four, phase="Gambit"))[0])
        self.assertNotIn("🎲", (await self.run_command("A3 Kanade", boss="Herald Of Damnation", gambit="Atrophy"))[0])

    async def test_curse_blessing_and_stacks_are_shown(self):
        options = {"curse": "Exposure", "blessing": "Divine Shield"}
        text = (await self.run_command("A3 Kanade", herald_stacks=8, **options))[0]
        for part in ("💀 Exposure", "✨ Divine Shield", "⭐ 8 stack (+2.00%)", "🔰 1 shield"):
            self.assertIn(part, text)
        text = (await self.run_command("A3 Kanade", boss="Herald Of Salvation", herald_stacks=8, **options))[0]
        self.assertIn("🔰 3 shield", text)
        self.assertNotIn("8 stack", text)

    async def test_chaos_asks_for_the_boss_element(self):
        asked = []

        async def answer(view):
            asked.append(view)
            await asyncio.sleep(0)
            view.select._values = ["Water"]
            await view._pick(SimpleNamespace(response=AsyncMock()))
        real = breach_simulator.breach.fight
        with patch.object(breach_simulator.ElementView, "wait", answer), \
                patch.object(breach_simulator.breach, "fight", side_effect=real) as fight:
            views = await self.run_command("A3 Kanade", phase="Chaos")
            self.assertIn("đang là hệ gì?", views[0])
            self.assertEqual(fight.call_args.args[1].element, "Water")
            self.message.delete.assert_awaited_once()
            # Water beats a Fire team: the same fight must hit it harder than the card's own Grass does.
            hurt = {}
            for element in ("Water", "Grass"):
                await self.run_command("A3 Kanade", phase="Chaos", element=element)
                team, enemy = fight.call_args.args[:2]
                self.assertEqual(enemy.element, element)
                hurt[element] = breach_simulator.breach.engine.element_multiplier([enemy.element], [team[0].element])
            self.assertGreater(hurt["Water"], hurt["Grass"])
            await self.run_command("A3 Kanade", phase="Enraged")
            await self.run_command("A3 Kanade", phase="Chaos", boss="Herald Of Salvation")
        self.assertEqual(len(asked), 1)  # not asked when the element is given, nor outside Chaos

    async def test_chaos_question_times_out(self):
        with patch.object(breach_simulator, "ELEMENT_SECONDS", 0.01):
            views = await self.run_command("A3 Kanade", phase="Chaos")
        self.assertIn("Hết giờ", views[-1])

    async def test_only_the_owner_can_skip(self):
        await self.run_command("A3 Kanade")
        view = self.last_view
        view.show(0)
        other = SimpleNamespace(user=SimpleNamespace(id=8), response=AsyncMock())
        await view._skip(other)
        other.response.send_message.assert_awaited_once()
        self.assertFalse(view.skipped.is_set())
        await view._skip(SimpleNamespace(user=SimpleNamespace(id=7), response=AsyncMock()))
        self.views.clear()
        with patch.object(breach_simulator, "FRAME_SECONDS", 5):
            await view.play(self.message)
        self.assertEqual(len(self.views), 1)
        self.assertIn("### Credit: ", self.views[0])

    async def test_deleted_message_stops_the_battle(self):
        await self.run_command("A3 Kanade")
        self.message.edit.side_effect = discord.NotFound(SimpleNamespace(status=404, reason="gone"), "gone")
        self.message.edit.reset_mock()
        await self.last_view.play(self.message)
        self.message.edit.assert_awaited_once()

    def test_bars(self):
        count = lambda share: breach_simulator.health_bar(share).count(":hp_empty:")
        self.assertEqual([count(share) for share in (0.998, 0.77, 0.51, 0.47, 0.18, 0.05)], [0, 2, 4, 5, 7, 8])
        self.assertIn("right_head_green", breach_simulator.health_bar(1))
        self.assertIn("▰" * 5 + "▱" * 5, breach_simulator.mana_bar(150, 300))

    async def test_phase_defaults_to_chaos_without_saved_data(self):
        self.saved = {}
        self.assertIn("·  🌀 Chaos", (await self.run_command("A3 Kanade", element="Fire"))[0])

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
        self.assertIn("Không tìm thấy card: `Nobody`", (await self.run_command("A3 Nobody"))[0])
        self.assertIn("Không hiểu `Kanade`", (await self.run_command("Kanade"))[0])
        self.assertIn("Bonus clan", (await self.run_command("A3 Kanade", clan_bonus="x"))[0])
        self.assertIn("Không tìm thấy boss", (await self.run_command("A3 Kanade", boss="Nobody"))[0])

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
