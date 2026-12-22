import asyncio
import re

import discord
from discord import app_commands, ui
from discord.ext import commands

from breach_sim import breach
from breach_sim.talents import SUPPORTED, UNVERIFIED
from Commands import definitions
from Commands.breach_battle_image import build_banner, download_pictures
from Commands.v2.utils import normalize_picture_url
from db_methods import cards, guilds

ACCENT, WON, LOST = 0x71368A, 0x2ECC71, 0xE74C3C
BANNER = "breach_battle.jpg"
FRAME_SECONDS = 1.7  # pace of AniGame's own edits
DEFAULT_CLAN_BONUS = "14/13/14/12"
DEFAULT_PHASE = "Chaos"
PHASES = ["Docile", "Chaos", "Gambit", "Enraged", "Collapse"]
HERALDS = {doc["card_name"]: key for key, doc in breach.HERALDS.items()}
MAX_CHOICES = 25
ELEMENTS = ["Fire", "Water", "Grass", "Ground", "Electric", "Light", "Dark", "Neutral", "Null"]


def pick_phase(chosen: str | None, saved: str | None) -> str:
    """The phase asked for, else the one Caeser last read from `.br`, else Chaos."""
    if chosen:
        return chosen
    saved = (saved or "").casefold()
    return next((phase for phase in PHASES if phase.casefold() == saved), DEFAULT_PHASE)


def banner_slot(card, doc: dict | None, label: str) -> dict:
    url = normalize_picture_url((doc or {}).get("card_picture") or "")
    return {"name": card.name, "element": card.element, "talent": card.talent, "label": label,
            "url": url if url.startswith("http") else None}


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


def side_text(name: str, view: dict, element_emojis: dict) -> str:
    lines = [
        f"### {''.join(element_emojis[element] for element in view['elements'])} {name}",
        f"{health_bar(view['hp'] / view['max_hp'])} **{view['hp']:,}** / {view['max_hp']:,}",
        f"-# ⚔️ **{view['atk']:,}**  ·  🛡️ **{view['def']:,}**  ·  💨 **{view['spd']:,}**",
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


class BreachBattleView(ui.LayoutView):
    """The battle message. `show(step)` rebuilds it for one frame."""

    def __init__(self, owner_id: int, title: str, subtitle: str, team_name: str, enemy_name: str, frames: list[dict],
                 result: dict, element_emojis: dict, note: str = ""):
        super().__init__(timeout=None)
        self.owner_id, self.title, self.subtitle = owner_id, title, subtitle
        self.team_name, self.enemy_name = team_name, enemy_name
        self.frames, self.result, self.note, self.element_emojis = frames, result, note, element_emojis
        self.banner = f"attachment://{BANNER}"
        self.skipped = asyncio.Event()
        self.show(0)

    def show(self, step: int) -> None:
        frame, last = self.frames[step], step == len(self.frames) - 1
        title = f"## {self.title}\n-# {self.subtitle}"
        sides = [side_text(self.enemy_name, frame["enemy"], self.element_emojis),
                 side_text(self.team_name, frame["player"], self.element_emojis)]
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
        else:
            skip = ui.Button(label="Skip", emoji="⏩", style=discord.ButtonStyle.secondary)
            skip.callback = self._skip
            container.add_item(ui.ActionRow(skip))
        self.add_item(container)

    def _ending(self) -> str:
        enemy = self.frames[-1]["enemy"]
        winner = self.team_name if self.result["won"] else self.enemy_name
        remaining = "" if self.result["won"] else f"  ·  Boss HP left **{enemy['hp'] / enemy['max_hp']:.0%}**"
        return (f"### 👑 Winner: {winner}\n"
                f"💥 Damage **{self.result['damage']:,}**  ·  🕐 Rounds **{self.result['rounds']}**{remaining}{self.note}")

    def _action_text(self, step: int, last: bool, limit: int) -> str:
        """The current action under the previous one, or the whole last round at the end."""
        frame = self.frames[step]
        if not frame["sentences"]:
            return "### Get ready!"
        actions = [other["sentences"] for other in self.frames[:step + 1] if other["round"] == frame["round"]]
        actions = [sentences for sentences in actions if sentences]
        if last:
            lines = [sentence for sentences in actions for sentence in sentences]
        else:
            lines = [f"-# {sentence}" for sentences in actions[-2:-1] for sentence in sentences]
            lines += [f"➤ {sentence}" for sentence in actions[-1]]
        # A boss is its own team, so "Atom's Atom uses" reads better as "Atom uses".
        twice = f"**__{self.enemy_name}__**'s **{self.enemy_name}** uses"
        lines = [line.replace(twice, f"**__{self.enemy_name}__** uses") for line in lines]
        return f"### Round {frame['round']}\n" + "\n".join(fit(lines, limit - 60 - len(lines)))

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


def picture_view(urls: list[str]) -> ui.LayoutView:
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(ui.TextDisplay("## ⚔️ Clan Breach\n-# Đang chuẩn bị trận đấu..."),
                               ui.MediaGallery(*(discord.MediaGalleryItem(url) for url in urls)), accent_colour=ACCENT))
    return view


def gallery_media(message: discord.Message) -> list[discord.UnfurledMediaItem]:
    items = ui.LayoutView.from_message(message, timeout=None).walk_children()
    return [entry.media for item in items if isinstance(item, ui.MediaGallery) for entry in item.items]


def uploaded_banner(message: discord.Message) -> str | None:
    """Discord's address of the banner, so that edits point at the uploaded picture instead of a new file."""
    media = gallery_media(message)
    return media[0].url if media and media[0].url.startswith("http") else None


class BreachSimulator(commands.Cog):
    @app_commands.command(name="breach_sim", description="Fight a simulated Breach battle, shown like AniGame (4 cards = Tag Battle).")
    @app_commands.describe(
        boss="World-Ender card name, or a Herald",
        team="e.g. A4 Totoro, A2H Chisa Kotegawa, SR A4F2 Rem (H = Holo, F1-F3 = familiarity)",
        difficulty="Default: Medium",
        phase="Default: the phase Caeser last read from .br, else Chaos. Ignored for Heralds",
        element="Current element, if Chaos or the Herald rotation changed it",
        clan_bonus="Clan stat bonus HP/ATK/DEF/SPD in percent, default 14/13/14/12",
    )
    @app_commands.choices(
        difficulty=[app_commands.Choice(name=name.capitalize(), value=name) for name in breach.DIFFICULTY],
        phase=[app_commands.Choice(name=name, value=name) for name in PHASES],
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
        element: str = None,
        clan_bonus: str = DEFAULT_CLAN_BONUS,
    ):
        await interaction.response.defer()
        try:
            view, slots = await self._fight(interaction, boss, team, difficulty, phase, element, clan_bonus)
        except ValueError as error:
            await interaction.followup.send(str(error), allowed_mentions=discord.AllowedMentions.none())
            return
        mentions = discord.AllowedMentions.none()
        pictures, message = await download_pictures([slot["url"] for slot in slots]), None
        failed = [index for index, slot in enumerate(slots) if slot["url"] and not pictures[index]]
        if failed:  # the host refuses this server: show the pictures plainly and take Discord's own copies
            plain = picture_view([slots[index]["url"] for index in failed])
            message = await interaction.followup.send(view=plain, allowed_mentions=mentions, wait=True)
            copies = await download_pictures([media.proxy_url for media in gallery_media(message)])
            for index, copy in zip(failed, copies):
                pictures[index] = copy
        banner = discord.File(await build_banner(slots, pictures), filename=BANNER)
        if message:
            message = await message.edit(view=view, attachments=[banner], allowed_mentions=mentions)
        else:
            message = await interaction.followup.send(view=view, file=banner, allowed_mentions=mentions, wait=True)
        await view.play(message)

    async def _fight(self, interaction, boss, team, difficulty, phase, element, clan_bonus) -> tuple[BreachBattleView, list[dict]]:
        player_cards, slots = await load_team(team, clan_bonus)
        enemy, enemy_slot, is_herald = await load_enemy(boss.strip(), element)
        if is_herald:
            phase = "Herald"
        else:
            guild = interaction.guild
            saved = await guilds.get_breach_boss_info(guild.id) if guild else {}
            phase = pick_phase(phase, saved.get("phase"))
        team_name = f"Team {discord.utils.escape_markdown(interaction.user.display_name)}"
        emojis = await talent_emojis()
        result, frames = breach.fight(player_cards, enemy, phase.casefold(), difficulty, team_name,
                                      lambda talent: emojis.get(talent, ""))
        elements = {*ELEMENTS, enemy.element, *(card.element for card in player_cards)}
        element_emojis = {name: await definitions.element_converter_from_database(name) for name in elements}
        unverified = sorted({card.talent for card in [*player_cards, enemy]} & UNVERIFIED)
        note = f"\n-# Talent chưa có log thật để đối chiếu: {', '.join(unverified)}" if unverified else ""
        mode = "Tag Battle" if len(player_cards) == 4 else "Solo Battle"
        subtitle = f"{len(player_cards)}v1 {mode}  ·  {difficulty.capitalize()}  ·  {phase}"
        view = BreachBattleView(interaction.user.id, "⚔️ Clan Breach", subtitle, team_name, enemy.name, frames, result,
                                element_emojis, note)
        return view, [*slots, enemy_slot]


async def setup(bot: commands.Bot):
    await bot.add_cog(BreachSimulator())
