import asyncio
import io
import math
import re
from dataclasses import replace
from urllib.parse import quote

import discord
from discord import app_commands, ui
from discord.ext import commands

from breach_sim import breach, engine
from breach_sim.talents import SUPPORTED, UNVERIFIED
from Commands import definitions
from Commands.breach_battle_image import download_pictures
from Commands.breach_battle_styles import ANY, DEFAULT, RANDOM, STYLES, build_banner
from Commands.v2.utils import normalize_picture_url
from db_methods import cards, guilds, players

ACCENT, WON, LOST = 0x71368A, 0x2ECC71, 0xE74C3C
BANNER = "breach_battle.jpg"
CARD_ART = "https://www.anigame.gg/cards/{}.png"  # AniGame's own copy, for when imgur refuses this server
ELEMENT_SECONDS = 120  # time to answer the Chaos question
FRAME_SECONDS = 1.7  # pace of AniGame's own edits
DEFAULT_CLAN_BONUS = "14/13/14/12"
DEFAULT_PHASE = "Chaos"
PHASES = ["Docile", "Chaos", "Gambit", "Enraged", "Collapse"]
HERALDS = {doc["card_name"]: key for key, doc in breach.HERALDS.items()}
MAX_CHOICES = 25
ELEMENTS = ["Fire", "Water", "Grass", "Ground", "Electric", "Light", "Dark", "Neutral", "Null"]
# Discord refuses shortcodes such as ":fire:" in menus, so these are real characters.
MENU_EMOJIS = {"Fire": "🔥", "Water": "💧", "Grass": "🍃", "Ground": "⛰️", "Electric": "⚡", "Light": "☀️", "Dark": "🌙",
               "Neutral": "✨", "Null": "⚫"}


PREVIEW = "breach_preview.jpg"
PREVIEW_SLOTS = [{"name": name, "element": element, "talent": talent, "label": label,
                  "urls": [CARD_ART.format(name.replace(" ", "_"))]} for name, element, talent, label in (
    ("Accelerator", "Dark", "Reflector", "UR A5 H"), ("Abel Walker", "Fire", "Life Sap", "UR A4"),
    ("9S", "Electric", "Omniscient Hack", "UR A4 F2"), ("Alucard", "Dark", "Undying Will", "SR A4 H"),
    ("2B", "Neutral", "Final Verdict", "WORLD-ENDER"))]
BANNER_OPTIONS = [
    (DEFAULT, "Mặc định", "Ngẫu nhiên giữa " + " và ".join(STYLES[key][0] for key in RANDOM[DEFAULT])),
    (ANY, "Ngẫu nhiên tất cả", f"Mỗi trận một trong {len(STYLES)} kiểu"),
    *((key, label, None) for key, (label, _) in STYLES.items())]
_previews: dict[str, bytes] = {}


def pick_phase(chosen: str | None, saved: str | None, gambit: str | None = None) -> str:
    """The phase asked for, else the one Caeser last read from `.br`, else Chaos."""
    if gambit:
        return "Gambit"
    if chosen:
        return chosen
    saved = (saved or "").casefold()
    return next((phase for phase in PHASES if phase.casefold() == saved), DEFAULT_PHASE)


def banner_slot(card, doc: dict | None, label: str) -> dict:
    url = normalize_picture_url((doc or {}).get("card_picture") or "")
    urls = [url] if url.startswith("http") else []
    urls.append(CARD_ART.format(quote(card.name.replace(" ", "_"))))
    return {"name": card.name, "element": card.element, "talent": card.talent, "label": label, "urls": urls}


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


def health_bar(share: float) -> str:
    """Ten pieces filled at the same points as AniGame's bar."""
    filled = 10 if share >= 1 else min(9, int(share * 10 + 0.25))
    if filled == 10:
        return definitions._HP_BAR_FULL
    colour, middle = ((definitions._LG, definitions._MG) if share >= 0.5 else
                      (definitions._LY, definitions._MY) if share >= 0.1 else (definitions._LR, definitions._ME))
    inner = max(0, filled - 1)
    return colour + middle * inner + definitions._ME * (8 - inner) + definitions._RE


def mana_bar(mana: float, max_mana: float) -> str:
    filled = min(10, int(mana / max_mana * 10 + 1e-9))
    return f"🔹 `{'▰' * filled}{'▱' * (10 - filled)}` {int(mana)} / {max_mana} Mana"


def change(now: int, before: int) -> str:
    return f"  `{'▲' if now > before else '▼'} {abs(now - before):,}`" if now != before else ""


def side_text(name: str, view: dict, before: dict, element_emojis: dict) -> str:
    """One side, with what the latest action changed marked next to each number."""
    stats = "  ·  ".join(f"{icon} {view[key]:,}{change(view[key], before[key])}"
                         for icon, key in (("⚔️", "atk"), ("🛡️", "def"), ("💨", "spd")))
    lines = [
        f"### {''.join(element_emojis[element] for element in view['elements'])} {name}" + ("  ☠️ Zombie" if view["zombie"] else ""),
        f"{health_bar(view['hp'] / view['max_hp'])} **{math.ceil(100 * view['hp'] / view['max_hp'])}%**",
        f"**{view['hp']:,}** / {view['max_hp']:,} HP{change(view['hp'], before['hp'])}",
        f"-# {stats}" + (f"  ·  🔰 {view['shields']} shield" if view["shields"] else ""),
    ]
    if view["max_mana"]:  # teams made only of [PSV] talents never use mana
        lines.append(f"-# {mana_bar(view['mana'], view['max_mana'])}")
    return "\n".join(lines)


def fit(lines: list[str], limit: int) -> list[str]:
    """Discord allows 4,000 characters per message: drop talent emojis first, then shorten the longest lines."""
    if sum(map(len, lines)) > limit:
        lines = [re.sub(r" ?<a?:\w+:\d+>", "", line) for line in lines]
    size = max(map(len, lines), default=0)
    while sum(min(len(line), size) for line in lines) > limit:
        size -= 1
    return [line if len(line) <= size else line[:size - 1] + "…" for line in lines]


class BannerButton(ui.Button):
    """Opens the presser's own banner setting. Its fixed id keeps it working after the battle and after a restart."""

    def __init__(self):
        super().__init__(emoji="⚙️", style=discord.ButtonStyle.secondary, custom_id="breach_banner_setting")

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        setting = await players.get_breach_banner(interaction.user.id) or DEFAULT
        preview = await banner_preview(setting)
        view = BannerSettingView(setting, preview is not None)
        await interaction.followup.send(view=view, ephemeral=True, **({"file": preview} if preview else {}))


class BannerSettingView(ui.LayoutView):
    """Private message where a player picks the banner of the battles they start."""

    def __init__(self, setting: str, has_preview: bool, saved: bool = False):
        super().__init__(timeout=600)
        self.select = ui.Select(options=[
            discord.SelectOption(label=label, value=key, description=description, default=key == setting)
            for key, label, description in BANNER_OPTIONS])
        self.select.callback = self._pick
        status = "✅ Đã lưu, áp dụng từ trận sau bạn gọi." if saved else "Chỉ áp dụng cho các trận do bạn gọi."
        container = ui.Container(ui.TextDisplay(f"### ⚙️ Kiểu ảnh ghép trận\n-# {status}"), accent_colour=ACCENT)
        if has_preview:
            container.add_item(ui.MediaGallery(discord.MediaGalleryItem(f"attachment://{PREVIEW}")))
        container.add_item(ui.ActionRow(self.select))
        self.add_item(container)

    async def _pick(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        setting = self.select.values[0]
        await players.set_breach_banner(interaction.user.id, interaction.user.name, setting)
        preview = await banner_preview(setting)
        view = BannerSettingView(setting, preview is not None, saved=True)
        await interaction.edit_original_response(view=view, attachments=[preview] if preview else [])
        self.stop()


async def banner_preview(setting: str) -> discord.File | None:
    """Sample banner of one style; random settings have none. Each is drawn once, then kept in memory."""
    if setting not in STYLES:
        return None
    if setting not in _previews:
        pictures = await download_pictures([slot["urls"] for slot in PREVIEW_SLOTS])
        picture = (await build_banner(PREVIEW_SLOTS, pictures, setting)).getvalue()
        if not all(pictures):  # try the missing ones again next time
            return discord.File(io.BytesIO(picture), filename=PREVIEW)
        _previews[setting] = picture
    return discord.File(io.BytesIO(_previews[setting]), filename=PREVIEW)


class BreachBattleView(ui.LayoutView):
    """The battle message. `show(step)` rebuilds it for one frame."""

    def __init__(self, owner_id: int, title: str, subtitle: str, team_name: str, enemy_name: str, frames: list[dict],
                 result: dict, element_emojis: dict, note: str = "", tag: bool = False):
        super().__init__(timeout=None)
        self.owner_id, self.title, self.subtitle = owner_id, title, subtitle
        self.team_name, self.enemy_name = team_name, enemy_name
        self.frames, self.result, self.note, self.element_emojis = frames, result, note, element_emojis
        self.tag = tag
        self.banner = f"attachment://{BANNER}"
        self.skipped = asyncio.Event()
        self.show(0)

    def show(self, step: int) -> None:
        frame, last = self.frames[step], step == len(self.frames) - 1
        before = self.frames[max(0, step - 1)]
        title = f"## {self.title}\n{self.subtitle}"
        sides = [side_text(self.enemy_name, frame["enemy"], before["enemy"], self.element_emojis),
                 side_text(self.team_name, frame["player"], before["player"], self.element_emojis)]
        ending = self._ending() if last else ""
        used = len(title) + len(ending) + sum(map(len, sides))
        colour = ACCENT if not last else WON if self.result["won"] else LOST

        self.clear_items()
        container = ui.Container(accent_colour=colour)
        container.add_item(ui.TextDisplay(title))
        container.add_item(ui.MediaGallery(discord.MediaGalleryItem(self.banner)))
        for text in sides:
            container.add_item(ui.TextDisplay(text))
        container.add_item(ui.Separator())
        container.add_item(ui.TextDisplay(self._action_text(step, last, 3850 - used)))
        if last:
            container.add_item(ui.Separator())
            container.add_item(ui.TextDisplay(ending))
            container.add_item(ui.ActionRow(BannerButton()))
        else:
            skip = ui.Button(label="Skip", emoji="⏩", style=discord.ButtonStyle.secondary)
            skip.callback = self._skip
            container.add_item(ui.ActionRow(skip, BannerButton()))
        self.add_item(container)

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
        # A boss is its own team, so "Atom's Atom uses" reads better as "Atom uses".
        for suffix in ("", " [Zombie Mode] ☠️"):
            who = f"**__{self.enemy_name}__**{suffix}"
            lines = [line.replace(f"{who}'s **{self.enemy_name}** uses", f"{who} uses") for line in lines]
        return f"### Round {frame['round']} / {engine.MAX_ROUNDS}\n" + "\n".join(fit(lines, limit - 70 - len(lines)))

    async def _skip(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("Chỉ người gọi lệnh mới bỏ qua được trận này.", ephemeral=True)
            return
        await interaction.response.defer()
        self.skipped.set()

    async def play(self, message: discord.Message) -> None:
        self.banner = uploaded_banner(message) or self.banner
        for step in range(1, len(self.frames)):
            try:
                await asyncio.wait_for(self.skipped.wait(), FRAME_SECONDS)
                step = len(self.frames) - 1
            except asyncio.TimeoutError:
                pass
            self.show(step)
            try:
                await message.edit(view=self, allowed_mentions=discord.AllowedMentions.none())
            except discord.NotFound:  # someone deleted the battle
                break
            if step == len(self.frames) - 1:
                break
        self.stop()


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
    @app_commands.command(name="breach_sim", description="Fight a simulated Breach battle, shown like AniGame (4 cards = Tag Battle).")
    @app_commands.describe(
        boss="World-Ender card name, or a Herald",
        team="e.g. A4 Totoro, A2H Chisa Kotegawa, SR A4F2 Rem (H = Holo, F1-F3 = familiarity)",
        difficulty="Default: Medium",
        phase="Default: the phase Caeser last read from .br, else Chaos. Ignored for Heralds",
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
        boss: str,
        team: str,
        difficulty: str = "medium",
        phase: str = None,
        gambit: str = None,
        curse: str = None,
        blessing: str = None,
        herald_stacks: app_commands.Range[int, 0, breach.MAX_STACKS] = 0,
        element: str = None,
        clan_bonus: str = DEFAULT_CLAN_BONUS,
    ):
        await interaction.response.defer()
        try:
            view, slots = await self._fight(interaction, boss, team, difficulty, phase, element, clan_bonus,
                                            gambit=gambit, curse=curse, blessing=blessing, herald_stacks=herald_stacks)
        except ValueError as error:
            await interaction.followup.send(str(error), allowed_mentions=discord.AllowedMentions.none())
            return
        mentions = discord.AllowedMentions.none()
        message = await interaction.followup.send(view=loading_view(), allowed_mentions=mentions, wait=True)
        pictures = await download_pictures([slot["urls"] for slot in slots])
        setting = await players.get_breach_banner(interaction.user.id) or DEFAULT
        banner = discord.File(await build_banner(slots, pictures, setting), filename=BANNER)
        message = await message.edit(view=view, attachments=[banner], allowed_mentions=mentions)
        await view.play(message)

    async def _fight(self, interaction, boss, team, difficulty, phase, element, clan_bonus, *, gambit, curse,
                     blessing, herald_stacks) -> tuple[BreachBattleView, list[dict]]:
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
                                      blessing=blessing, herald_stacks=herald_stacks)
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
        if is_herald and result["won"]:
            note = f"  ·  ⭐ +1 Herald stack{note}"
        view = BreachBattleView(interaction.user.id, "⚔️ Clan Breach", subtitle, team_name, enemy.name, frames, result,
                                element_emojis, note, tag=len(player_cards) == 4)
        return view, [*slots, enemy_slot]


async def setup(bot: commands.Bot):
    await bot.add_cog(BreachSimulator())
    settings = ui.LayoutView(timeout=None)  # answers the button of battles that have ended
    settings.add_item(ui.ActionRow(BannerButton()))
    bot.add_view(settings)
