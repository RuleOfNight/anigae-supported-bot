import asyncio
import re

import discord
from discord import app_commands, ui
from discord.ext import commands

from breach_sim import breach
from breach_sim.talents import SUPPORTED, UNVERIFIED
from Commands import definitions
from db_methods import cards, guilds

ACCENT = 0x71368A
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


def picture_url(doc: dict | None) -> str | None:
    url = (doc or {}).get("card_picture") or ""
    return url if url.startswith("http") else None


async def talent_emojis() -> dict[str, str]:
    emojis = {name: (await definitions.skill_converter_from_database(name)).strip() for name in SUPPORTED}
    emojis["Copycat"] = await definitions.skill_converter_from_database("Copy Cat")
    return emojis | {"Silence": emojis["Restricted Instinct"], "Stun": emojis["Paralysis"]}


async def load_team(text: str, clan_bonus: str) -> tuple[list, list[str | None]]:
    """Return the engine cards and their pictures. Raises ValueError with a user message."""
    specs = breach.parse_team(text)
    bonus = breach.parse_clan_bonus(clan_bonus)
    docs = [await cards.find_card_for_simulation(spec["name"]) for spec in specs]
    missing = [f"`{spec['name']}`" for spec, doc in zip(specs, docs) if doc is None]
    if missing:
        raise ValueError(f"Không tìm thấy card: {', '.join(missing)}.")
    team = [breach.card_from_doc(doc, spec["rarity"], ascension=spec["ascension"],
                                 familiarity=spec["familiarity"], clan_bonus=bonus) for spec, doc in zip(specs, docs)]
    return team, [picture_url(doc) for doc in docs]


async def load_enemy(name: str, element: str | None):
    """Return the enemy card, its picture and whether it is a Herald."""
    doc = None
    if name not in HERALDS:
        doc = await cards.find_card_for_simulation(name)
        if doc is None:
            raise ValueError(f"Không tìm thấy boss `{name}`.")
        name = doc["card_name"]
    if name in HERALDS:
        return breach.herald(HERALDS[name], element), picture_url(doc), True
    return breach.boss(doc, element), picture_url(doc), False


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
    filled = int(mana / max_mana * 10 + 1e-9) if max_mana else 0
    return "🟦" * filled + "⬛" * (10 - filled)


def side_text(name: str, view: dict, element_emojis: dict) -> str:
    return (f"**__{name}__**\n"
            f"Element Type: {''.join(element_emojis[element] for element in view['elements'])}\n"
            f"**{view['hp']:,} / {view['max_hp']:,} ❤️ {view['atk']:,} ⚔️ {view['def']:,} 🛡️ {view['spd']:,} 💨**\n"
            f"{health_bar(view['hp'] / view['max_hp'])}\n{mana_bar(view['mana'], view['max_mana'])}")


def fit(lines: list[str], limit: int) -> list[str]:
    """Discord allows 4,000 characters per message: drop talent emojis first, then the end."""
    if sum(map(len, lines)) > limit:
        lines = [re.sub(r" ?<a?:\w+:\d+>", "", line) for line in lines]
    if sum(map(len, lines)) > limit:
        share = limit // len(lines)
        lines = [line if len(line) <= share else line[:share - 1] + "…" for line in lines]
    return lines


class BreachBattleView(ui.LayoutView):
    """The battle message. `show(step)` rebuilds it for one frame."""

    def __init__(self, owner_id: int, title: str, team_name: str, enemy_name: str, frames: list[dict], result: dict,
                 pictures: list[str], element_emojis: dict, note: str = ""):
        super().__init__(timeout=None)
        self.owner_id, self.title, self.names = owner_id, title, (team_name, enemy_name)
        self.frames, self.result, self.note = frames, result, note
        self.pictures, self.element_emojis = pictures, element_emojis
        self.skipped = asyncio.Event()
        self.show(0)

    def show(self, step: int) -> None:
        frame, last = self.frames[step], step == len(self.frames) - 1
        title = f"## {self.title}"
        if last:
            title += f" | **Winner:** **__{self.names[0 if self.result['won'] else 1]}__** 👑"
        header = "\n\n".join([title, *(side_text(name, frame[key], self.element_emojis)
                                       for name, key in zip(self.names, ("player", "enemy")))])
        self.clear_items()
        container = ui.Container(accent_colour=ACCENT)
        container.add_item(ui.TextDisplay(header))
        if self.pictures:
            container.add_item(ui.MediaGallery(*(discord.MediaGalleryItem(url) for url in self.pictures)))
        container.add_item(ui.Separator())
        footer = f"\n\n⚔️ Total damage: **{self.result['damage']:,}**{self.note}" if last else ""
        container.add_item(ui.TextDisplay(self._action_text(step, last, 3900 - len(header) - len(footer)) + footer))
        if not last:
            skip = ui.Button(label="Skip", emoji="⏩", style=discord.ButtonStyle.secondary)
            skip.callback = self._skip
            container.add_item(ui.ActionRow(skip))
        self.add_item(container)

    def _action_text(self, step: int, last: bool, limit: int) -> str:
        """The current line under the previous one, or the whole last round at the end."""
        frame = self.frames[step]
        if frame["text"] is None:
            return "\u200b"
        rounds = [other["text"] for other in self.frames[:step + 1] if other["round"] == frame["round"] and other["text"]]
        heading = f"**[Round {frame['round']}]**\n"
        if last:
            split = next((i for i, text in enumerate(rounds) if text.endswith("strikes back fiercely!")), len(rounds))
            halves = [" ".join(half) for half in (rounds[:split], rounds[split:]) if half]
            return heading + "\n\n".join(fit(halves, limit - 40))
        *previous, current = fit(rounds[-2:], limit - 40)
        return heading + "\n".join([*previous, f"➤ {current}"])

    async def _skip(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("Chỉ người gọi lệnh mới bỏ qua được trận này.", ephemeral=True)
            return
        await interaction.response.defer()
        self.skipped.set()

    async def play(self, message: discord.Message) -> None:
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
            view = await self._fight(interaction, boss, team, difficulty, phase, element, clan_bonus)
        except ValueError as error:
            await interaction.followup.send(str(error), allowed_mentions=discord.AllowedMentions.none())
            return
        message = await interaction.followup.send(view=view, allowed_mentions=discord.AllowedMentions.none(), wait=True)
        await view.play(message)

    async def _fight(self, interaction, boss, team, difficulty, phase, element, clan_bonus) -> BreachBattleView:
        player_cards, pictures = await load_team(team, clan_bonus)
        enemy, enemy_picture, is_herald = await load_enemy(boss.strip(), element)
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
        title = f"{len(player_cards)}v1 Breach Battle! · {difficulty.capitalize()} · {phase}"
        return BreachBattleView(interaction.user.id, title, team_name, enemy.name, frames, result,
                                [url for url in [*pictures, enemy_picture] if url], element_emojis, note)


async def setup(bot: commands.Bot):
    await bot.add_cog(BreachSimulator())
