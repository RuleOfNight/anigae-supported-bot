"""Replay of a finished /breach_sim battle, drawn on the battle message itself: one page per round, with both sides' whole log."""
import discord
from discord import ui

from breach_sim import engine
from Commands.breach_battle_text import fit, tidy

TURN_STARTS = ("has faster speed! It goes first!", "strikes back fiercely!")


def split_rounds(frames: list[dict]) -> list[dict]:
    """Per round: every sentence, and the battle before and after it."""
    rounds: dict[int, dict] = {}
    last = frames[0]
    for frame in frames[1:]:
        number = min(frame["round"], engine.MAX_ROUNDS)  # running out of rounds is told as the end of the last one
        entry = rounds.setdefault(number, {"round": number, "sentences": [], "before": last})
        entry["sentences"] += frame["sentences"]
        entry["after"] = last = frame
    return list(rounds.values())


def round_log(rounds: list[dict], index: int, enemy_name: str, limit: int) -> str:
    """Each side's turn starts with its own heading line, its actions are quoted below."""
    heading = f"### 🎬 Round {rounds[index]['round']} / {rounds[-1]['round']}\n"
    lines = [f"{'▶️ ' if line.endswith(TURN_STARTS) else '> '}{line}" for line in tidy(rounds[index]["sentences"], enemy_name)]
    return heading + "\n".join(fit(lines, limit - len(heading) - len(lines)))


def round_menu(rounds: list[dict], index: int, go) -> ui.Select:
    """`go(interaction, index)` shows another round."""
    menu = ui.Select(placeholder="Round...", options=[
        discord.SelectOption(label=f"Round {entry['round']}", value=str(number), default=number == index,
                             description=f"Team {entry['after']['player']['hp']:,} HP  ·  Boss {entry['after']['enemy']['hp']:,} HP")
        for number, entry in enumerate(rounds)])

    async def pick(interaction: discord.Interaction) -> None:
        await go(interaction, int(menu.values[0]))
    menu.callback = pick
    return menu


def page_button(go, index: int | None, disabled: bool = False, **look) -> ui.Button:
    """Shows round `index`, or the result for None."""
    button = ui.Button(disabled=disabled, **look)

    async def press(interaction: discord.Interaction) -> None:
        await go(interaction, index)
    button.callback = press
    return button
