import asyncio

import discord
from discord import app_commands, ui
from discord.ext import commands

from breach_sim import breach
from Commands import definitions
from db_methods import cards, guilds

RUNS = 300
DEFAULT_CLAN_BONUS = "14/13/14/12"
DEFAULT_PHASE = "Chaos"
PHASES = ["Docile", "Chaos", "Herald - Damnation", "Herald - Salvation", "Gambit", "Enraged", "Collapse"]
ELEMENTS = ["Fire", "Water", "Grass", "Ground", "Electric", "Light", "Dark", "Neutral", "Null"]


def pick_phase(chosen: str | None, saved: str | None) -> str:
    """The phase asked for, else the one Caeser last read from `.br`, else Chaos."""
    if chosen:
        return chosen
    saved = (saved or "").casefold()
    return next((phase for phase in PHASES if phase.casefold() == saved), DEFAULT_PHASE)


async def load_team(text: str, clan_bonus: str) -> tuple[list, list[str]]:
    """Return the engine cards and one display line per card. Raises ValueError with a user message."""
    specs = breach.parse_team(text)
    bonus = breach.parse_clan_bonus(clan_bonus)
    docs = [await cards.find_card_for_simulation(spec["name"]) for spec in specs]
    missing = [f"`{spec['name']}`" for spec, doc in zip(specs, docs) if doc is None]
    if missing:
        raise ValueError(f"Không tìm thấy card: {', '.join(missing)}.")
    team, lines = [], []
    for spec, doc in zip(specs, docs):
        card = breach.card_from_doc(doc, spec["rarity"], ascension=spec["ascension"],
                                    familiarity=spec["familiarity"], clan_bonus=bonus)
        team.append(card)
        holo = "H" if spec["familiarity"] == 12 else f"F{spec['familiarity'] // 2}" if spec["familiarity"] else ""
        variant = f" ({card.variant.upper()})" if card.variant in ("atk", "def", "spd") else ""
        element = await definitions.element_converter_from_database(card.element)
        lines.append(f"{element} **{card.name}** {spec['rarity']} A{spec['ascension']}{holo} · {card.talent}{variant}")
    return team, lines


def result_text(results: dict) -> str:
    rows = [f"{'Độ khó':<11}{'Credit/người':>13}{'Thắng':>7}{'Round':>7}"]
    for name, result in results.items():
        rows.append(f"{name.capitalize():<11}{result['credit_each']:>13,.0f}"
                    f"{result['win_rate']:>7.0%}{result['average_rounds']:>7.1f}")
    best = max(results, key=lambda name: results[name]["credit_each"])
    spread = results[best]
    return (f"```\n{chr(10).join(rows)}\n```\n"
            f"👑 Nên đánh **{best.capitalize()}** · damage thường gặp {spread['low']:,.0f} - {spread['high']:,.0f}")


def notes_text(results: dict, tag: bool, phase: str) -> str:
    notes = ["Ước tính cho 1 lượt đánh, chưa đối chiếu với credit thật trong game."]
    if tag:
        notes.append("Tag 4 card chưa có log thật để kiểm chứng.")
    if phase == "Gambit":
        notes.append("Chưa tính modifier ngẫu nhiên của Gambit.")
    if unverified := next(iter(results.values()))["unverified"]:
        notes.append(f"Talent chưa kiểm chứng: {', '.join(unverified)}.")
    return "\n".join(f"-# {note}" for note in notes)


class BreachSimView(ui.LayoutView):
    def __init__(self, enemy, phase: str, team_lines: list[str], results: dict):
        super().__init__(timeout=None)
        tag = len(team_lines) == 4
        container = ui.Container(accent_colour=0x71368A)
        container.add_item(ui.TextDisplay(
            f"## Breach Simulator · {'Tag' if tag else 'Solo'}\n"
            f"**{enemy.name}** · {enemy.element} · {enemy.talent} · Phase **{phase}**"
        ))
        container.add_item(ui.Separator())
        container.add_item(ui.TextDisplay("\n".join(team_lines)))
        container.add_item(ui.Separator())
        container.add_item(ui.TextDisplay(result_text(results)))
        container.add_item(ui.TextDisplay(notes_text(results, tag, phase)))
        self.add_item(container)


class BreachSimulator(commands.Cog):
    @app_commands.command(name="breach_sim", description="Simulate a Breach team and compare difficulties (4 cards = Tag Battle).")
    @app_commands.describe(
        team="e.g. A4 Totoro, A2H Chisa Kotegawa, SR A4F2 Rem (H = Holo, F1-F3 = familiarity)",
        phase="Default: the phase Caeser last read from .br",
        boss="Boss card name. Default: this week's boss",
        element="Current element, if Chaos or the Herald rotation changed it",
        clan_bonus="Clan stat bonus HP/ATK/DEF/SPD in percent, default 14/13/14/12",
        herald_stacks="Herald stacks (0-20), each adds 0.25% World-Ender damage",
    )
    @app_commands.choices(
        phase=[app_commands.Choice(name=name, value=name) for name in PHASES],
        element=[app_commands.Choice(name=name, value=name) for name in ELEMENTS],
    )
    async def breach_sim(
        self,
        interaction: discord.Interaction,
        team: str,
        phase: str = None,
        boss: str = None,
        element: str = None,
        clan_bonus: str = DEFAULT_CLAN_BONUS,
        herald_stacks: app_commands.Range[int, 0, 20] = 0,
    ):
        await interaction.response.defer()
        try:
            view = await self._simulate(interaction.guild, team, phase, boss, element, clan_bonus, herald_stacks)
        except ValueError as error:
            await interaction.followup.send(str(error), allowed_mentions=discord.AllowedMentions.none())
            return
        await interaction.followup.send(view=view, allowed_mentions=discord.AllowedMentions.none())

    async def _simulate(self, guild, team, phase, boss, element, clan_bonus, herald_stacks) -> BreachSimView:
        player_cards, lines = await load_team(team, clan_bonus)
        saved = await guilds.get_breach_boss_info(guild.id) if guild else {}
        phase = pick_phase(phase, saved.get("phase"))
        if phase.startswith("Herald"):
            enemy = breach.herald(phase.split(" - ")[1].casefold(), element)
            phase_key, herald_stacks = "herald", 0
        else:
            boss = boss or saved.get("boss_name")
            if not boss:
                raise ValueError("Chưa biết boss tuần này. Điền `boss`, hoặc dùng `.br` để Caeser đọc boss.")
            doc = await cards.find_card_for_simulation(boss)
            if doc is None:
                raise ValueError(f"Không tìm thấy boss `{boss}`.")
            enemy = breach.boss(doc, element)
            phase_key = phase.casefold()
        results = await asyncio.to_thread(
            breach.compare_difficulties, player_cards, enemy, phase=phase_key,
            tag=len(player_cards) == 4, herald_stacks=herald_stacks, runs=RUNS,
        )
        return BreachSimView(enemy, phase, lines, results)


async def setup(bot: commands.Bot):
    await bot.add_cog(BreachSimulator())
