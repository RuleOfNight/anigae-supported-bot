"""How a Breach battle is written: bars, one side's numbers, and the action log. Shared by the battle and its replay."""
import math
import re

from Commands import definitions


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


def tidy(lines: list[str], enemy_name: str) -> list[str]:
    """A boss is its own team, so "Atom's Atom uses" reads better as "Atom uses"."""
    for suffix in ("", " [Zombie Mode] ☠️"):
        who = f"**__{enemy_name}__**{suffix}"
        lines = [line.replace(f"{who}'s **{enemy_name}** uses", f"{who} uses") for line in lines]
    return lines
