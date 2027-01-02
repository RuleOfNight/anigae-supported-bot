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

from Commands import (
    breach_battle_image, breach_battle_styles, breach_battle_text, breach_settings, breach_simulator,
)
from db_methods import cards, players


UPLOADED_BANNER = breach_simulator.uploaded_banner  # replaced by a stub in the command tests
GET_SETTINGS, SET_SETTINGS = players.get_breach_settings, players.set_breach_settings  # these too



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
        self.downloads, self.settings = [], {}

        async def choose(user_id, _, changes):
            self.settings.setdefault(user_id, {}).update(changes)
        for target in (
            patch.object(cards, "get_cards_collection", FakeCollection),
            patch.object(breach_simulator.guilds, "get_breach_boss_info", AsyncMock(side_effect=lambda _: self.saved)),
            patch.object(breach_simulator, "FRAME_SECONDS", 0),
            patch.object(breach_simulator, "uploaded_banner", lambda _: "https://cdn.example.com/banner.jpg"),
            patch.object(breach_simulator, "download_pictures", self.download),
            patch.object(breach_settings, "download_pictures", self.download),
            patch.object(players, "get_breach_settings", AsyncMock(side_effect=lambda user: dict(self.settings.get(user, {})))),
            patch.object(players, "set_breach_settings", choose),
            patch.dict(breach_settings._pictures, clear=True),
            patch.dict(breach_settings._banners, clear=True),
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
        await cog.breach_sim.callback(cog, interaction, team, boss, **options)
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

    async def test_battle_uses_the_settings_of_its_caller(self):
        self.settings[7] = {"banner": "lake", "boss": "Kanade Tachibana", "difficulty": "hard", "phase": "Collapse"}
        with patch.object(breach_simulator, "build_banner", AsyncMock(return_value=io.BytesIO(PICTURE))) as build:
            text = (await self.run_command("A3 Kanade", boss=None))[0]
            self.assertIn("Kanade Tachibana", text)
            self.assertIn("·  Hard  ·  Collapse", text)
            self.assertEqual(build.call_args.args[2], "lake")
            text = (await self.run_command("A3 Kanade", boss="Vladilena", difficulty="medium", phase="Docile"))[0]
            self.assertIn("Vladilena Milize", text)  # what the command says wins
            self.assertIn("·  Medium  ·  Docile", text)
            self.settings = {8: self.settings[7]}  # someone else's choice
            self.assertIn("·  Medium  ·  Enraged", (await self.run_command("A3 Kanade"))[0])
            self.assertEqual(build.call_args.args[2], "default")
        self.assertIn("Chưa có boss", (await self.run_command("A3 Kanade", boss=None))[0])

    async def test_scripted_luck_repeats_the_battle(self):
        self.settings[7] = {"luck": {"team_crit": [1], "boss_evade": [2], "team_evade": [1], "fixed": True}}
        first = await self.run_command("A3 Kanade, A4 Priscilla")
        self.assertIn("🎯 💥 Team crit R1  ·  💨 Team dodge R1  ·  👻 Boss dodge R2  ·  🔒", first[0])
        self.assertTrue(any("Round 1 /" in text and "CRITICAL HIT" in text for text in first))
        self.assertEqual(await self.run_command("A3 Kanade, A4 Priscilla"), first)
        self.settings[7] = {"luck": {"fixed": False}}
        self.assertNotIn("🎯", (await self.run_command("A3 Kanade"))[0])

    def press(self, user=9):
        return SimpleNamespace(user=SimpleNamespace(id=user, name="other", display_name="Other"), followup=AsyncMock(), edit_original_response=AsyncMock(),
                               response=SimpleNamespace(defer=AsyncMock(), send_modal=AsyncMock(), send_message=AsyncMock(), is_done=lambda: False))

    async def open_menu(self):
        press = self.press()
        await breach_settings.SettingsButton().callback(press)
        sent = press.followup.send.call_args.kwargs
        self.assertTrue(sent["ephemeral"])
        self.check_menu(sent["view"])
        return sent["view"], sent["files"]

    def check_menu(self, view):
        view.to_components()
        self.assertLessEqual(len(list(view.walk_children())), 40)

    def selects(self, view):
        return [item for item in view.walk_children() if isinstance(item, discord.ui.Select)]

    async def pick(self, view, index, *values):
        """Choose in one menu of the page, as Discord would, and return the edit that follows."""
        press, select = self.press(), self.selects(view)[index]
        select._values = list(values)
        await select.callback(press)
        self.check_menu(view)
        return press.edit_original_response.call_args.kwargs

    async def click(self, view, label):
        press = self.press()
        await next(item for item in view.walk_children()
                   if isinstance(item, discord.ui.Button) and item.label == label).callback(press)
        self.check_menu(view)
        return press

    def chosen(self, view):
        return [[option.value for option in select.options if option.default] for select in self.selects(view)]

    async def test_anyone_can_change_their_own_settings(self):
        await self.run_command("A3 Kanade")
        ids = [item.custom_id for item in self.last_view.walk_children() if isinstance(item, discord.ui.Button)]
        self.assertEqual(ids[1:], ["breach_banner_setting"])  # still there when the battle is over
        view, files = await self.open_menu()
        self.assertEqual((len(files), self.chosen(view)), (1, [["medium"], ["auto"], ["default"]]))
        await self.pick(view, 0, "impossible")
        await self.pick(view, 1, "Chaos")
        edited = await self.pick(view, 2, "burn")
        self.assertEqual(self.settings, {9: {"difficulty": "impossible", "phase": "Chaos", "banner": "burn"}})
        self.assertEqual(self.chosen(view), [["impossible"], ["Chaos"], ["burn"]])
        self.assertEqual(Image.open(edited["attachments"][0].fp).size, (breach_battle_image.WIDTH, breach_battle_image.HEIGHT + 240))
        downloads = len(self.downloads)
        await breach_settings.sample_banner("burn", None)
        self.assertEqual(len(self.downloads), downloads)  # drawn once
        await self.pick(view, 1, "auto")
        self.assertIsNone(self.settings[9]["phase"])
        view, files = await self.open_menu()  # opened again later
        self.assertEqual((len(files), self.chosen(view)), (1, [["impossible"], ["auto"], ["burn"]]))

    async def test_image_can_be_turned_off(self):
        view, _ = await self.open_menu()
        press = await self.click(view, "Image: On")
        self.assertEqual(press.edit_original_response.call_args.kwargs["attachments"], [])
        self.assertEqual((self.settings[9], len(self.selects(view))), ({"image": False}, 2))  # no style to choose
        press = await self.click(view, "RNG: Off")
        self.assertEqual(press.edit_original_response.call_args.kwargs["attachments"], [])
        self.settings[7], self.downloads = {"image": False}, []
        await self.run_command("A3 Kanade")
        self.assertEqual((self.downloads, self.message.edit.call_args_list[0].kwargs["attachments"]), ([], []))
        self.assertFalse([item for item in self.last_view.walk_children() if isinstance(item, discord.ui.MediaGallery)])
        await self.click(view, "Back")
        press = await self.click(view, "Image: Off")
        self.assertEqual(len(press.edit_original_response.call_args.kwargs["attachments"]), 1)

    async def test_sample_banner(self):
        sample = doc("Yamato", "Water", (80, 80, 80, 80), "Foul Play")
        with patch.object(breach_settings, "build_banner", AsyncMock(return_value=io.BytesIO(PICTURE))) as build, \
                patch(f"{__name__}.CARDS", [*CARDS, sample]):
            await breach_settings.sample_banner("any", "Vladilena Milize")
            await breach_settings.sample_banner("any", "Herald Of Damnation")
        team, pictures, style = build.call_args_list[0].args
        self.assertEqual([(slot["name"], slot["talent"]) for slot in team], [
            ("Yuzuru Nishimiya", "Protector"), ("Shizuku Murasaki", "Devour"), ("Seras Victoria", "Blood Surge"),
            ("Yamato", "Foul Play"), ("Vladilena Milize", "Rising Resolve")])
        self.assertEqual((team[3]["element"], len(pictures), style), ("Water", 5, "panels"))
        self.assertEqual(build.call_args.args[0][-1]["label"], "HERALD")
        self.assertEqual([len(sources) for sources in self.downloads], [5, 1])  # the team is kept

    async def test_every_style_can_be_drawn_without_a_boss(self):
        for style in breach_settings.BANNER_NAMES:
            with self.subTest(style=style):
                self.assertTrue(await breach_settings.sample_banner(style, None))

    async def test_others_can_see_but_not_change_the_menu(self):
        press, cog = self.press(), breach_simulator.BreachSimulator()
        await cog.breach_settings.callback(cog, press)
        press.response.defer.assert_awaited_once_with(ephemeral=False, thinking=True)
        sent = press.followup.send.call_args.kwargs
        view = sent["view"]
        self.assertFalse(sent["ephemeral"])
        self.assertIn("Other", next(item.content for item in view.walk_children() if isinstance(item, discord.ui.TextDisplay)))
        stranger = self.press(user=10)
        self.assertFalse(await view.interaction_check(stranger))
        self.assertTrue(stranger.response.send_message.call_args.kwargs["ephemeral"])
        owner = self.press()
        self.assertTrue(await view.interaction_check(owner))
        await view.on_timeout()
        owner.edit_original_response.assert_awaited_once_with(view=view)
        self.assertTrue(all(select.disabled for select in self.selects(view)))

    async def test_luck_menu(self):
        view, _ = await self.open_menu()
        await self.click(view, "RNG: Off")
        await self.pick(view, 0, "10", "2", "1")
        await self.pick(view, 1, "2")
        await self.pick(view, 3, "1")  # the boss evades in round 1, so the team cannot crit there
        luck = {"team_crit": [2, 10], "team_evade": [2], "boss_crit": [], "boss_evade": [1], "fixed": False}
        self.assertEqual(self.settings[9]["luck"], luck)
        self.assertEqual(self.chosen(view), [["2", "10"], ["2"], [], ["1"]])
        await self.click(view, "Other rounds: Random")
        self.assertTrue(self.settings[9]["luck"]["fixed"])
        await self.pick(view, 0)  # nothing selected any more
        self.assertEqual(self.settings[9]["luck"]["team_crit"], [])
        await self.pick(view, 0, *map(str, range(1, 20)))
        self.assertIn("R1-19", breach_settings.luck_text(self.settings[9]["luck"]))
        await self.click(view, "Reset")
        self.assertFalse(breach_settings.has_luck(self.settings[9]["luck"]))
        await self.click(view, "Back")
        self.assertEqual(len(self.selects(view)), 3)

    async def test_boss_setting(self):
        view, _ = await self.open_menu()
        modal = (await self.click(view, "Set boss")).response.send_modal.call_args.args[0]
        modal.to_dict()

        async def enter(text):
            modal.field._value = text
            await modal.on_submit(self.press())
            self.check_menu(view)
            return self.settings.get(9, {}).get("boss")
        self.assertIsNone(await enter("Nobody"))
        self.assertIn("not found", view.status)
        self.assertEqual(await enter(" vladilena "), "Vladilena Milize")
        self.assertEqual(await enter("damnation"), "Herald Of Damnation")
        self.assertEqual(await enter("Nobody"), "Herald Of Damnation")  # a typo keeps the old one
        self.assertEqual(breach_settings.BossModal(view).field.default, "Herald Of Damnation")
        self.assertIsNone(await enter(""))

    def test_broken_settings_fall_back(self):
        empty = breach_settings.clean_settings({})
        self.assertEqual(breach_settings.clean_settings({"difficulty": "x", "phase": "y", "banner": "z", "boss": "",
                                                         "luck": {"team_crit": [0, 99, "a"], "other": [1]}}), empty)
        self.assertEqual(breach_settings.rounds_text([1, 2, 3, 7, 9, 10]), "R1-3, R7, R9-10")

    async def test_settings_are_stored_per_player(self):
        collection = SimpleNamespace(update_one=AsyncMock(), find_one=AsyncMock(
            return_value={"breach_banner": "ink", "breach_sim": {"boss": "Kanade"}}))
        with patch.object(players, "get_players_collection", lambda: collection):
            await SET_SETTINGS(5, "me", {"banner": "lake", "difficulty": "hard"})
            self.assertEqual(await GET_SETTINGS(5), {"banner": "ink", "boss": "Kanade"})
            collection.find_one.return_value = None
            self.assertEqual(await GET_SETTINGS(5), {"banner": None})
        collection.update_one.assert_awaited_once_with(
            {"discord_id": 5}, {"$set": {"breach_banner": "lake", "breach_sim.difficulty": "hard"},
                                "$setOnInsert": {"discord_name": "me"}}, upsert=True)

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
        lines = breach_battle_text.fit(["x" * 3000, "short", "y" * 900], 1500)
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

    async def press_replay(self, view, label, user=7):
        """Press a button by its label or emoji; returns the interaction."""
        press = SimpleNamespace(user=SimpleNamespace(id=user), response=AsyncMock(), edit_original_response=AsyncMock())
        await next(item for item in view.walk_children()
                   if isinstance(item, discord.ui.Button) and label in (item.label, str(item.emoji))).callback(press)
        return press

    async def test_replay_shows_the_whole_log_of_a_round(self):
        await self.run_command("A3F1 Kanade, A2F2 Kyoko, SR A4 Priscilla, A1H Heiwajima (Yuuhei")
        view, result = self.last_view, self.views[-1]
        press = await self.press_replay(view, "Replay")
        press.response.edit_message.assert_awaited_once()  # the battle message itself, so everyone sees it
        self.assertIs(press.response.edit_message.await_args.kwargs["view"], view)
        rounds = list(dict.fromkeys(min(frame["round"], 19) for frame in view.frames[1:]))
        self.assertGreater(len(rounds), 1)
        for index, number in enumerate(rounds):
            menu = next(item for item in view.walk_children() if isinstance(item, discord.ui.Select))
            self.assertEqual([option.label for option in menu.options], [f"Round {other}" for other in rounds])
            menu._values = [str(index)]
            await menu.callback(SimpleNamespace(user=SimpleNamespace(id=7), response=AsyncMock()))
            self.record(view)
            text, frames = self.views[-1], [frame for frame in view.frames[1:] if min(frame["round"], 19) == number]
            self.assertIn(f"### 🎬 Round {number} / {rounds[-1]}", text)
            for sentence in breach_battle_text.tidy([line for frame in frames for line in frame["sentences"]], view.enemy_name):
                self.assertIn(sentence, text)
            for side in ("enemy", "player"):
                self.assertIn(f"**{frames[-1][side]['hp']:,}** / ", text)
        self.assertIn("has won the battle!", text)
        self.assertTrue(next(item for item in view.walk_children() if str(getattr(item, "emoji", "")) == "▶️").disabled)
        await self.press_replay(view, "◀️")
        self.record(view)
        self.assertIn(f"### 🎬 Round {rounds[-2]} / ", self.views[-1])
        await self.press_replay(view, "Result")
        self.record(view)
        self.assertEqual(self.views[-1], result)

    async def test_only_the_owner_can_replay(self):
        await self.run_command("A3 Kanade")
        press = await self.press_replay(self.last_view, "Replay", user=8)
        press.response.edit_message.assert_not_awaited()
        self.assertTrue(press.response.send_message.await_args.kwargs["ephemeral"])

    async def test_replay_is_locked_after_ten_quiet_minutes(self):
        def open_buttons(view):
            return [item.custom_id for item in view.walk_children()
                    if isinstance(item, (discord.ui.Button, discord.ui.Select)) and not item.disabled]
        await self.run_command("A3 Kanade")
        view = self.last_view
        self.assertAlmostEqual(view.timeout, 600, delta=1)
        self.assertFalse(view.is_finished())
        self.message.edit.reset_mock()
        await view.on_timeout()
        self.message.edit.assert_awaited_once()
        self.assertEqual(open_buttons(view), ["breach_banner_setting"])
        view.show(len(view.frames) - 1)
        press = await self.press_replay(view, "Replay")
        await view.on_timeout()
        press.edit_original_response.assert_awaited_once()
        self.assertEqual(open_buttons(view), ["breach_banner_setting"])
        view.started -= 500  # a long battle leaves less time before the command's token ends
        await view.play(self.message)
        self.assertAlmostEqual(view.timeout, 340, delta=2)

    async def test_deleted_message_stops_the_battle(self):
        await self.run_command("A3 Kanade")
        self.message.edit.side_effect = discord.NotFound(SimpleNamespace(status=404, reason="gone"), "gone")
        self.message.edit.reset_mock()
        await self.last_view.play(self.message)
        self.message.edit.assert_awaited_once()

    def test_bars(self):
        count = lambda share: breach_battle_text.health_bar(share).count(":hp_empty:")
        self.assertEqual([count(share) for share in (0.998, 0.77, 0.51, 0.47, 0.18, 0.05)], [0, 2, 4, 5, 7, 8])
        self.assertIn("right_head_green", breach_battle_text.health_bar(1))
        self.assertIn("▰" * 5 + "▱" * 5, breach_battle_text.mana_bar(150, 300))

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
        self.assertEqual([option["name"] for option in payload["options"] if option.get("required")], ["team"])
        self.assertTrue(payload["options"][1]["autocomplete"])
        self.assertIsNotNone(bot.tree.get_command("breach_settings"))
        self.assertTrue(all(len(option["description"]) <= 100 for option in payload["options"]))


if __name__ == "__main__":
    unittest.main()
