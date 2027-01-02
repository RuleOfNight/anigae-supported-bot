import asyncio
import math
import time
from dataclasses import replace

import discord
from discord import app_commands, ui
from discord.ext import commands

from breach_sim import breach, engine
from breach_sim.talents import SUPPORTED, UNVERIFIED
from Commands import definitions
from Commands.breach_battle_image import download_pictures
from Commands.breach_battle_styles import build_banner
from Commands.breach_battle_text import fit, side_text, tidy
from Commands.breach_replay import page_button, round_log, round_menu, split_rounds
from Commands.breach_settings import (
    ACCENT, HERALDS, PHASES, SettingsButton, banner_slot, has_luck, load_settings, luck_text, open_settings,
)
from db_methods import cards, guilds

WON, LOST = 0x2ECC71, 0xE74C3C
BANNER = "breach_battle.jpg"
ELEMENT_SECONDS = 120  # time to answer the Chaos question
REPLAY_SECONDS = 600  # without a press the replay is locked
TOKEN_SECONDS = 840  # Discord lets a command edit its message for 15 minutes
FRAME_SECONDS = 1.7  # pace of AniGame's own edits
DEFAULT_CLAN_BONUS = "14/13/14/12"
DEFAULT_PHASE = "Chaos"
MAX_CHOICES = 25
ELEMENTS = ["Fire", "Water", "Grass", "Ground", "Electric", "Light", "Dark", "Neutral", "Null"]
# Discord refuses shortcodes such as ":fire:" in menus, so these are real characters.
MENU_EMOJIS = {"Fire": "🔥", "Water": "💧", "Grass": "🍃", "Ground": "⛰️", "Electric": "⚡", "Light": "☀️", "Dark": "🌙",
               "Neutral": "✨", "Null": "⚫"}


def pick_phase(chosen: str | None, saved: str | None, gambit: str | None = None) -> str:
    """The phase asked for, else the one Caeser last read from `.br`, else Chaos."""
    if gambit:
        return "Gambit"
    if chosen:
        return chosen
    saved = (saved or "").casefold()
    return next((phase for phase in PHASES if phase.casefold() == saved), DEFAULT_PHASE)


def card_label(spec: dict) -> str:
    familiarity = {0: "", 12: " H"}.get(spec["familiarity"], f" F{spec['familiarity'] // 2}")
    return f"{spec['rarity']} A{spec['ascension']}{familiarity}"


async def talent_emojis() -> dict[str, str]:
    emojis = {name: (await definitions.skill_converter_from_database(name)).strip() for name in SUPPORTED}
    emojis["Copycat"] = await definitions.skill_converter_from_database("Copy Cat")
    return emojis | {"Silence": emojis["Restricted Instinct"], "Stun": emojis["Paralysis"]}


async def load_team(text: str, clan_bonus: str) -> tuple[list, list[dict]]:
    """Return the engine cards and their banner slots. Raises ValueError with a user message."""
    specs = breach.parse_team(text)
    bonus = breach.parse_clan_bonus(clan_bonus)
    docs = [await cards.find_card_for_simulation(spec["name"]) for spec in specs]
    missing = [f"`{spec['name']}`" for spec, doc in zip(specs, docs) if doc is None]
    if missing:
        raise ValueError(f"Không tìm thấy card: {', '.join(missing)}.")
    team = [breach.card_from_doc(doc, spec["rarity"], ascension=spec["ascension"],
                                 familiarity=spec["familiarity"], clan_bonus=bonus) for spec, doc in zip(specs, docs)]
    return team, [banner_slot(card, doc, card_label(spec)) for card, doc, spec in zip(team, docs, specs)]


async def load_enemy(name: str, element: str | None):
    """Return the enemy card, its banner slot and whether it is a Herald."""
    doc = None
    if name not in HERALDS:
        doc = await cards.find_card_for_simulation(name)
        if doc is None:
            raise ValueError(f"Không tìm thấy boss `{name}`.")
        name = doc["card_name"]
    if name in HERALDS:
        card = breach.herald(HERALDS[name], element)
        return card, banner_slot(card, doc, "HERALD"), True
    card = breach.boss(doc, element)
    return card, banner_slot(card, doc, "WORLD-ENDER"), False


async def boss_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    names = [name for name in HERALDS if current.strip().casefold() in name.casefold()]
    names += [name for name in await cards.search_card_names(current, MAX_CHOICES) if name not in HERALDS]
    return [app_commands.Choice(name=name, value=name) for name in names[:MAX_CHOICES]]


class BreachBattleView(ui.LayoutView):
    """The battle message. `show(step)` rebuilds it for one frame, `show_round(index)` for one round of the replay."""

    def __init__(self, owner_id: int, title: str, subtitle: str, team_name: str, enemy_name: str, frames: list[dict],
                 result: dict, element_emojis: dict, note: str = "", tag: bool = False):
        super().__init__(timeout=None)
        self.owner_id, self.title, self.subtitle = owner_id, title, subtitle
        self.team_name, self.enemy_name = team_name, enemy_name
        self.frames, self.result, self.note, self.element_emojis = frames, result, note, element_emojis
        self.tag = tag
        self.banner: str | None = f"attachment://{BANNER}"  # None shows no picture
        self.skipped = asyncio.Event()
        self.started = time.monotonic()
        self.rounds = split_rounds(frames)
        self.latest: discord.Interaction | None = None  # its token can still edit the message when the replay is locked
        self.message: discord.Message | None = None
        self.show(0)

    def show(self, step: int) -> None:
        frame, last = self.frames[step], step == len(self.frames) - 1
        before = self.frames[max(0, step - 1)]
        ending = self._ending() if last else ""
        colour = ACCENT if not last else WON if self.result["won"] else LOST
        container = self._draw(frame, before, colour, lambda limit: self._action_text(step, last, limit - len(ending)))
        if last:
            container.add_item(ui.Separator())
            container.add_item(ui.TextDisplay(ending))
            replay = page_button(self._go, 0, label="Replay", emoji="🎬", style=discord.ButtonStyle.primary)
            container.add_item(ui.ActionRow(replay, SettingsButton()))
        else:
            skip = ui.Button(label="Skip", emoji="⏩", style=discord.ButtonStyle.secondary)
            skip.callback = self._skip
            container.add_item(ui.ActionRow(skip, SettingsButton()))

    def show_round(self, index: int) -> None:
        entry, grey = self.rounds[index], discord.ButtonStyle.secondary
        container = self._draw(entry["after"], entry["before"], ACCENT,
                               lambda limit: round_log(self.rounds, index, self.enemy_name, limit))
        container.add_item(ui.ActionRow(round_menu(self.rounds, index, self._go)))
        container.add_item(ui.ActionRow(
            page_button(self._go, index - 1, index == 0, emoji="◀️", style=grey),
            page_button(self._go, index + 1, index == len(self.rounds) - 1, emoji="▶️", style=grey),
            page_button(self._go, None, label="Result", emoji="🏁", style=grey), SettingsButton()))

    def _draw(self, frame: dict, before: dict, colour: int, log) -> ui.Container:
        """Title, picture, both sides and the log; `log(limit)` gets the characters left for it."""
        title = f"## {self.title}\n{self.subtitle}"
        sides = [side_text(self.enemy_name, frame["enemy"], before["enemy"], self.element_emojis),
                 side_text(self.team_name, frame["player"], before["player"], self.element_emojis)]
        self.clear_items()
        container = ui.Container(accent_colour=colour)
        container.add_item(ui.TextDisplay(title))
        if self.banner:
            container.add_item(ui.MediaGallery(discord.MediaGalleryItem(self.banner)))
        for text in sides:
            container.add_item(ui.TextDisplay(text))
        container.add_item(ui.Separator())
        container.add_item(ui.TextDisplay(log(3850 - len(title) - sum(map(len, sides)))))
        self.add_item(container)
        return container

    def _ending(self) -> str:
        enemy, won = self.frames[-1]["enemy"], self.result["won"]
        left = f"còn {math.ceil(100 * enemy['hp'] / enemy['max_hp'])}% máu"
        remaining = "" if won else f"  ·  đã hạ thanh 1, zombie {left}" if enemy["zombie"] else f"  ·  boss {left}"
        return (f"## {'🏆 Chiến thắng' if won else '💀 Thất bại'}\n"
                f"### Credit{' mỗi người' if self.tag else ''}: {self.result['credit_each']:,}\n"
                f"-# 💥 {self.result['damage']:,} damage  ·  🕐 {self.result['rounds']} round{remaining}{self.note}")

    def _action_text(self, step: int, last: bool, limit: int) -> str:
        """The current action under the previous one, or the whole last round at the end."""
        frame = self.frames[step]
        if not frame["sentences"]:
            return "### Get ready!"
        actions = [other["sentences"] for other in self.frames[:step + 1] if other["round"] == frame["round"]]
        actions = [sentences for sentences in actions if sentences]
        if last:
            lines = [f"-# {sentence}" for sentences in actions for sentence in sentences]
        else:
            lines = [f"-# {sentence}" for sentences in actions[-2:-1] for sentence in sentences]
            lines += [f"> {sentence}" for sentence in actions[-1]]
        lines = tidy(lines, self.enemy_name)
        return f"### Round {frame['round']} / {engine.MAX_ROUNDS}\n" + "\n".join(fit(lines, limit - 70 - len(lines)))

    async def _is_owner(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message("Chỉ người gọi lệnh mới điều khiển được trận này.", ephemeral=True)
        return False

    async def _skip(self, interaction: discord.Interaction) -> None:
        if await self._is_owner(interaction):
            await interaction.response.defer()
            self.skipped.set()

    async def _go(self, interaction: discord.Interaction, index: int | None) -> None:
        """Turn the message to one round of the replay, or back to the result for None."""
        if not await self._is_owner(interaction):
            return
        self.latest, self.timeout = interaction, REPLAY_SECONDS
        if index is None:
            self.show(len(self.frames) - 1)
        else:
            self.show_round(index)
        await interaction.response.edit_message(view=self, allowed_mentions=discord.AllowedMentions.none())

    async def on_timeout(self) -> None:
        for item in self.walk_children():
            if isinstance(item, (ui.Button, ui.Select)) and not isinstance(item, SettingsButton):
                item.disabled = True
        edit = self.latest.edit_original_response if self.latest else self.message.edit
        try:
            await edit(view=self, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:  # deleted meanwhile
            pass

    async def play(self, message: discord.Message) -> None:
        """Show every frame, then leave the replay open until nobody has pressed anything for a while."""
        self.message = message
        self.banner = self.banner and (uploaded_banner(message) or self.banner)
        for step in range(1, len(self.frames)):
            try:
                await asyncio.wait_for(self.skipped.wait(), FRAME_SECONDS)
                step = len(self.frames) - 1
            except asyncio.TimeoutError:
                pass
            self.show(step)
            last = step == len(self.frames) - 1
            if last:
                self.timeout = max(30, min(REPLAY_SECONDS, TOKEN_SECONDS - (time.monotonic() - self.started)))
            try:
                await message.edit(view=self, allowed_mentions=discord.AllowedMentions.none())
            except discord.NotFound:  # someone deleted the battle
                self.stop()
                return
            if last:
                return


class ElementView(ui.LayoutView):
    """Asks which element the World-Ender has now: Chaos changes it every twenty minutes."""

    def __init__(self, owner_id: int, boss_name: str, boss_element: str):
        super().__init__(timeout=None)  # ask_element keeps the time
        self.owner_id, self.element = owner_id, None
        self.select = ui.Select(placeholder="Chọn hệ hiện tại của boss...", options=[
            discord.SelectOption(label=name, value=name, emoji=MENU_EMOJIS[name],
                                 description="Hệ gốc của card" if name == boss_element else None)
            for name in ELEMENTS])
        self.select.callback = self._pick
        self.add_item(ui.Container(
            ui.TextDisplay(f"## 🌀 Elemental Chaos\n**{boss_name}** đang là hệ gì?\n"
                           "-# Boss đổi hệ mỗi 20 phút. Điền sẵn ô `element` để bỏ qua bước này."),
            ui.ActionRow(self.select), accent_colour=ACCENT))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message("Chỉ người gọi lệnh mới chọn được.", ephemeral=True)
        return False

    async def _pick(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        self.element = self.select.values[0]
        self.stop()


async def ask_element(interaction: discord.Interaction, enemy) -> str:
    view = ElementView(interaction.user.id, enemy.name, enemy.element)
    question = await interaction.followup.send(view=view, allowed_mentions=discord.AllowedMentions.none(), wait=True)
    try:
        await asyncio.wait_for(view.wait(), ELEMENT_SECONDS)
    except asyncio.TimeoutError:
        view.stop()
    try:
        await question.delete()
    except discord.HTTPException:  # already deleted by someone
        pass
    if view.element is None:
        raise ValueError("Hết giờ chọn hệ cho boss, trận đấu đã hủy. Gọi lại lệnh nhé.")
    return view.element


def loading_view() -> ui.LayoutView:
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(ui.TextDisplay("## ⚔️ Clan Breach\n⏳ Đang tạo trận đấu..."), accent_colour=ACCENT))
    return view


def uploaded_banner(message: discord.Message) -> str | None:
    """Discord's address of the banner, so that edits point at the uploaded picture instead of a new file."""
    items = ui.LayoutView.from_message(message, timeout=None).walk_children()
    urls = [entry.media.url for item in items if isinstance(item, ui.MediaGallery) for entry in item.items]
    return urls[0] if urls and urls[0].startswith("http") else None


class BreachSimulator(commands.Cog):
    @app_commands.command(name="breach_settings", description="Your /breach_sim settings: boss, difficulty, phase, picture and RNG by round.")
    async def breach_settings(self, interaction: discord.Interaction):
        await open_settings(interaction)

    @app_commands.command(name="breach_sim", description="Fight a simulated Breach battle, shown like AniGame (4 cards = Tag Battle).")
    @app_commands.describe(
        boss="World-Ender card name, or a Herald. Default: the one saved in /breach_settings",
        team="e.g. A4 Totoro, A2H Chisa Kotegawa, SR A4F2 Rem (H = Holo, F1-F3 = familiarity)",
        difficulty="Default: the one saved in /breach_settings, else Medium",
        phase="Default: /breach_settings, else what Caeser last read from .br. Ignored for Heralds",
        gambit="Gambit modifier; picks the Gambit phase. Random if the phase is Gambit and this is empty",
        curse="Damnation's Curse, active while Damnation is alive",
        blessing="Salvation's Blessing, active for 12 hours after Salvation falls",
        herald_stacks="Your Herald stacks (0-20), each adds 0.25% World-Ender damage",
        element="Current element of the boss or Herald. In Chaos, Caeser asks for it if this is empty",
        clan_bonus="Clan stat bonus HP/ATK/DEF/SPD in percent, default 14/13/14/12",
    )
    @app_commands.choices(
        difficulty=[app_commands.Choice(name=name.capitalize(), value=name) for name in breach.DIFFICULTY],
        phase=[app_commands.Choice(name=name, value=name) for name in PHASES],
        gambit=[app_commands.Choice(name=name, value=name) for name in breach.GAMBITS],
        curse=[app_commands.Choice(name=name, value=name) for name in breach.CURSES],
        blessing=[app_commands.Choice(name=name, value=name) for name in breach.BLESSINGS],
        element=[app_commands.Choice(name=name, value=name) for name in ELEMENTS],
    )
    @app_commands.autocomplete(boss=boss_autocomplete)
    async def breach_sim(
        self,
        interaction: discord.Interaction,
        team: str,
        boss: str = None,
        difficulty: str = None,
        phase: str = None,
        gambit: str = None,
        curse: str = None,
        blessing: str = None,
        herald_stacks: app_commands.Range[int, 0, breach.MAX_STACKS] = 0,
        element: str = None,
        clan_bonus: str = DEFAULT_CLAN_BONUS,
    ):
        await interaction.response.defer()
        started = time.monotonic()
        settings = await load_settings(interaction.user.id)
        luck = settings["luck"] if has_luck(settings["luck"]) else None
        try:
            boss = boss or settings["boss"]
            if not boss:
                raise ValueError("Chưa có boss. Điền ô `boss`, hoặc lưu sẵn bằng `/breach_settings`.")
            view, slots = await self._fight(
                interaction, boss, team, difficulty or settings["difficulty"], phase or settings["phase"], element, clan_bonus,
                gambit=gambit, curse=curse, blessing=blessing, herald_stacks=herald_stacks, luck=luck)
        except ValueError as error:
            await interaction.followup.send(str(error), allowed_mentions=discord.AllowedMentions.none())
            return
        view.started = started
        mentions = discord.AllowedMentions.none()
        message = await interaction.followup.send(view=loading_view(), allowed_mentions=mentions, wait=True)
        files = []
        if settings["image"]:
            pictures = await download_pictures([slot["urls"] for slot in slots])
            files.append(discord.File(await build_banner(slots, pictures, settings["banner"]), filename=BANNER))
        else:
            view.banner = None
            view.show(0)
        message = await message.edit(view=view, attachments=files, allowed_mentions=mentions)
        await view.play(message)

    async def _fight(self, interaction, boss, team, difficulty, phase, element, clan_bonus, *, gambit, curse,
                     blessing, herald_stacks, luck) -> tuple[BreachBattleView, list[dict]]:
        player_cards, slots = await load_team(team, clan_bonus)
        enemy, enemy_slot, is_herald = await load_enemy(boss.strip(), element)
        if is_herald:
            phase, gambit, herald_stacks = "Herald", None, 0
        else:
            guild = interaction.guild
            saved = await guilds.get_breach_boss_info(guild.id) if guild else {}
            phase = pick_phase(phase, saved.get("phase"), gambit)
            if phase == "Gambit":
                gambit = gambit or breach.random_gambit(len(player_cards) == 4)
            if phase == "Chaos" and element is None:
                enemy = replace(enemy, element=await ask_element(interaction, enemy))
                enemy_slot["element"] = enemy.element
        team_name = f"Team {discord.utils.escape_markdown(interaction.user.display_name)}"
        emojis = await talent_emojis()
        result, frames = breach.fight(player_cards, enemy, phase.casefold(), difficulty, team_name,
                                      lambda talent: emojis.get(talent, ""), gambit=gambit, curse=curse,
                                      blessing=blessing, herald_stacks=herald_stacks, luck=luck)
        elements = {*ELEMENTS, enemy.element, *(card.element for card in player_cards)}
        element_emojis = {name: await definitions.element_converter_from_database(name) for name in elements}
        unverified = sorted({card.talent for card in [*player_cards, enemy]} & UNVERIFIED)
        note = f"\n-# Talent chưa có log thật để đối chiếu: {', '.join(unverified)}" if unverified else ""
        mode = "Tag Battle 4v1" if len(player_cards) == 4 else f"Solo {len(player_cards)}v1"
        subtitle = f"**{mode}**  ·  {difficulty.capitalize()}  ·  {'🌀 ' if phase == 'Chaos' else ''}{phase}"
        effects = [f"{icon} {name}" for icon, name in (("🎲", gambit), ("💀", curse), ("✨", blessing)) if name]
        if herald_stacks:
            effects.append(f"⭐ {herald_stacks} stack (+{herald_stacks * breach.STACK_BONUS:.2%})")
        if effects:
            subtitle += "\n-# " + "  ·  ".join(effects)
        if luck:
            subtitle += f"\n-# 🎯 {luck_text(luck)}"
        if is_herald and result["won"]:
            note = f"  ·  ⭐ +1 Herald stack{note}"
        view = BreachBattleView(interaction.user.id, "⚔️ Clan Breach", subtitle, team_name, enemy.name, frames, result,
                                element_emojis, note, tag=len(player_cards) == 4)
        return view, [*slots, enemy_slot]


async def setup(bot: commands.Bot):
    await bot.add_cog(BreachSimulator())
    settings = ui.LayoutView(timeout=None)  # answers the button of battles that have ended
    settings.add_item(ui.ActionRow(SettingsButton()))
    bot.add_view(settings)
