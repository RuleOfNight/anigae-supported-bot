"""Clan Breach scenarios on top of the battle engine.

    python -m breach_sim.breach breach_sim/example_breach.json

compares the four difficulties for one team. Card fields use the names of
the Mongo `cards` collection, so its documents can be passed in directly.
"""
from __future__ import annotations

import json
import random
import re
import sys
from dataclasses import replace
from pathlib import Path

from . import engine
from .narrator import Narrator

# (enemy stats, contribution) from the official Breach page
DIFFICULTY = {"easy": (0.70, 0.85), "medium": (1.00, 1.00), "hard": (1.25, 1.10), "impossible": (1.50, 1.25)}
TAG_ENEMY_STATS = 1.30
BAR_CREDIT = 7500  # for emptying one HP bar; the World-Ender has two, the second as a zombie
ANNIHILATION, ANNIHILATION_LOSS = 1.50, 0.05  # bonus on an emptied zombie bar, and what every round takes off it
TAG_CREDIT_EACH = 1.125  # total 2.25, split between the two players

# Boss stats per phase, derived from the /dg levels in Commands/breach.py.
# Gambit adds one of GAMBITS on top.
PHASE = {"docile": 0.90, "chaos": 1.00, "herald": 1.00, "gambit": 1.00, "enraged": 1.20, "collapse": 0.50}
BOSS_LEVEL, HERALD_LEVEL = 1400, 900
GAMBITS = {  # they all change the player's own team; Doppelganger arms the boss with one of its talents
    "Inversion (ATK/DEF)": "ATK và DEF của team đổi chỗ",
    "Inversion (HP/SPD)": "HP và SPD của team đổi chỗ",
    "Inversion (Both)": "ATK/DEF và HP/SPD của team đổi chỗ",
    "Attrition": "Team -30% max HP, +20% DEF",
    "Doppelganger": "Boss dùng thêm talent của card mạnh nhất trong team",
    "Reckoning": "Team +15% ATK, +20% damage gây ra, +25% damage nhận",
    "Atrophy": "Hồi mana và hồi máu của cả hai bên giảm 50%",
    "Lone Champion": "Chỉ card mạnh nhất ra trận, ở cấp của boss",
}
SOLO_ONLY = "Lone Champion"
HERALD_SHIELDS = 3
STACK_BONUS, MAX_STACKS = 0.0025, 20
# Damnation's Curse: every Breach battle while it lives. Salvation's Blessing: 12 hours after it falls.
CURSES = {
    "Mana Drought": "Hồi mana -60%",
    "Silence": "Team bị câm 2 lượt đầu",
    "Mortal Wound": "Hồi máu -75%",
    "Exposure": "Damage nhận +30%",
    "Mirage Veil": "Địch bắt đầu với 35% né đòn",
}
BLESSINGS = {
    "Aniverse's Valor": "ATK và DEF +20%",
    "Aniverse's Flow": "Hồi mana và SPD +20%",
    "Aniverse's Vitality": "Max HP +30%",
    "Divine Shield": "Bắt đầu trận với 1 khiên",
    "Crimson Grace": "15% lifesteal và spellvamp",
}
HERALDS = {
    "salvation": {"card_name": "Herald Of Salvation", "card_element": "Light", "card_talent": "Divine Blessing"},
    "damnation": {"card_name": "Herald Of Damnation", "card_element": "Dark", "card_talent": "Restricted Instinct"},
}
_HERALD_NAMES = {doc["card_name"] for doc in HERALDS.values()}
MAX_LEVEL = {"SR": 50, "UR": 60}
MAX_ASCENSION = {"SR": 4, "UR": 5}
FAMILIARITY = {"": 0, "F1": 2, "F2": 4, "F3": 6, "H": 12}
TEAM_CARD = re.compile(r"(?:(SR|UR)\s+)?A(\d)\s*(H|F[1-3])?\s+(.+)", re.IGNORECASE)
_TALENT_NAMES = {re.sub(r"[^a-z]", "", name.lower()): name for name in engine.SUPPORTED}


def _variant(description: str) -> str:
    """Which stat or element this version of the talent uses, read from its text."""
    text = re.sub(r"[*_]", "", description or "")
    if found := re.search(r"\b(Fire|Water|Grass|Ground|Electric|Light|Dark|Neutral) damage", text):
        return found[1]
    if found := re.search(r"(?:familiars'|familiars to|increase the) (ATK|DEF|SPD|[A-Z][a-z]+)\b", text):
        return found[1].lower() if found[1].isupper() else found[1]
    return ""


def _talent_name(raw: str) -> str:
    """The database spells some talents differently, e.g. "Copy Cat"."""
    name = re.sub(r"\s*\[PSV\]", "", raw or "").strip()
    return _TALENT_NAMES.get(re.sub(r"[^a-z]", "", name.lower()), name)


def parse_team(text: str) -> list[dict]:
    """Read "A4 Totoro, A2H Chisa Kotegawa, SR A4 F2 Rem" (UR unless SR is given)."""
    team = []
    for part in filter(None, (piece.strip() for piece in text.split(","))):
        match = TEAM_CARD.fullmatch(part)
        if not match:
            raise ValueError(f"Không hiểu `{part}`. Ghi dạng `A4 Totoro`, `A2H Chisa Kotegawa` hoặc `SR A4F2 Rem`.")
        rarity, ascension, familiarity, name = match.groups()
        rarity = (rarity or "UR").upper()
        if int(ascension) > MAX_ASCENSION[rarity]:
            raise ValueError(f"`{part}`: {rarity} tối đa A{MAX_ASCENSION[rarity]}.")
        team.append({"name": name.strip(), "rarity": rarity, "ascension": int(ascension),
                     "familiarity": FAMILIARITY[(familiarity or "").upper()]})
    if not 1 <= len(team) <= 4:
        raise ValueError("Team cần 1-4 card, cách nhau bằng dấu phẩy.")
    return team


def parse_clan_bonus(text: str) -> dict:
    """Read "14/13/14/12" as HP/ATK/DEF/SPD percentages."""
    values = [piece.strip() for piece in text.split("/")]
    if len(values) != 4 or not all(value.isdecimal() and int(value) <= 100 for value in values):
        raise ValueError("Bonus clan ghi dạng `HP/ATK/DEF/SPD`, ví dụ `14/13/14/12`.")
    return dict(zip(engine.STATS, map(int, values)))


def card_from_doc(doc: dict, rarity: str = "UR", level: int | None = None, ascension: int | None = None,
                  evo: int = 3, familiarity: int = 0, clan_bonus: dict | None = None) -> engine.Card:
    base = {key: int(doc[f"card_{key}"]) for key in engine.STATS}
    level = MAX_LEVEL[rarity] if level is None else level
    ascension = MAX_ASCENSION[rarity] if ascension is None else ascension
    return engine.Card(
        name=doc["card_name"], element=doc["card_element"],
        stats=engine.card_stats(base, rarity, level, evo, ascension, familiarity, clan_bonus),
        talent=_talent_name(doc["card_talent"]), rarity=rarity,
        variant=doc.get("variant") or _variant(doc.get("card_talent_description", "")),
        base=base, familiarity=familiarity, clan_bonus=clan_bonus,
    )


def herald(name: str, element: str | None = None) -> engine.Card:
    """Herald elements rotate between Breaches; pass the current one if it differs."""
    doc = {**HERALDS[name], **{f"card_{key}": 90 for key in engine.STATS}}
    if element:
        doc["card_element"] = element
    return card_from_doc(doc, level=HERALD_LEVEL)


def boss(doc: dict, element: str | None = None) -> engine.Card:
    """`element` overrides the type, which rotates during Chaos."""
    return card_from_doc({**doc, "card_element": element or doc["card_element"]}, level=BOSS_LEVEL)


def _enemy_multiplier(phase: str, difficulty: str, tag: bool) -> float:
    return DIFFICULTY[difficulty][0] * PHASE[phase] * (TAG_ENEMY_STATS if tag else 1)


def _strengthen(enemy: engine.Card, multiplier: float) -> engine.Card:
    """Difficulty and phase change the base stats, which are rounded (112.5 to 112) before level, evolution
    and ascension."""
    if enemy.base is None:
        stats = {key: engine.floor(value * multiplier) for key, value in enemy.stats.items()}
    else:
        level = HERALD_LEVEL if enemy.name in _HERALD_NAMES else BOSS_LEVEL
        base = {key: round(value * multiplier) for key, value in enemy.base.items()}
        stats = engine.card_stats(base, enemy.rarity, level, 3, MAX_ASCENSION[enemy.rarity])
    return replace(enemy, stats=stats)


def _annihilation(rounds: int) -> float:
    return max(1.0, ANNIHILATION - ANNIHILATION_LOSS * rounds)


def _credit(bars: tuple[float, float], rounds: int, difficulty: str, tag: bool, herald_stacks: int) -> float:
    """Contribution each player gets for the emptied shares of the first and the zombie bar."""
    first, zombie = bars
    base = BAR_CREDIT * (first + zombie * (_annihilation(rounds) if zombie >= 1 else 1))
    return base * DIFFICULTY[difficulty][1] * (TAG_CREDIT_EACH if tag else 1) * (1 + STACK_BONUS * herald_stacks)


def _prepare_enemy(side: engine.Side, phase: str) -> None:
    side.second_bar = phase != "herald"


def random_gambit(tag: bool = False) -> str:
    """The three Inversions count as one Gambit."""
    names = [name for name in GAMBITS if not (tag and name == SOLO_ONLY)]
    kind = random.choice(sorted({name.split(" (")[0] for name in names}))
    return random.choice([name for name in names if name.startswith(kind)])


def _strongest(team: list[engine.Card]) -> engine.Card:
    return max(team, key=lambda card: sum(card.stats.values()))


def _champion(card: engine.Card) -> engine.Card:
    if card.base is None:
        raise ValueError("Lone Champion cần base stat của card.")
    stats = engine.card_stats(card.base, "UR", BOSS_LEVEL, 3, MAX_ASCENSION["UR"], card.familiarity, card.clan_bonus)
    return replace(card, stats=stats, rarity="UR")


def _apply_gambit(gambit: str, player: engine.Side, enemy: engine.Side) -> None:
    """Gambits that change stats or bonuses; the other two change who fights, see fight()."""
    if gambit in ("Inversion (ATK/DEF)", "Inversion (Both)"):
        player.swap("atk", "def")
    if gambit in ("Inversion (HP/SPD)", "Inversion (Both)"):
        player.swap("hp", "spd")
    if gambit == "Attrition":
        player.rescale(hp=0.70, **{"def": 1.20})
    if gambit == "Reckoning":
        player.rescale(atk=1.15)
        player.dealt_mult, player.taken_mult = 1.20, 1.25
    if gambit == "Atrophy":
        for side in (player, enemy):
            side.cut_regen(0.50)
            side.heal_mult = 0.50


def _apply_curse(curse: str, player: engine.Side, enemy: engine.Side) -> None:
    if curse == "Mana Drought":
        player.cut_regen(0.60)
    elif curse == "Silence":
        player.silence = 2
    elif curse == "Mortal Wound":
        player.heal_mult *= 0.25
    elif curse == "Exposure":
        player.taken_mult *= 1.30
    elif curse == "Mirage Veil":
        enemy.evasion = 0.35


def _apply_blessing(blessing: str, player: engine.Side) -> None:
    if blessing == "Aniverse's Valor":
        player.rescale(atk=1.20, **{"def": 1.20})
    elif blessing == "Aniverse's Flow":
        player.rescale(spd=1.20)
        player.regen += 0.20
    elif blessing == "Aniverse's Vitality":
        player.rescale(hp=1.30)
    elif blessing == "Divine Shield":
        player.shields += 1
    elif blessing == "Crimson Grace":
        player.lifesteal += 0.15
        player.spellvamp += 0.15


def fight(team: list[engine.Card], enemy: engine.Card, phase: str = "chaos", difficulty: str = "medium",
          team_name: str = "Team", emoji=lambda talent: "", seed: int | None = None,
          gambit: str | None = None, curse: str | None = None, blessing: str | None = None,
          herald_stacks: int = 0, luck: dict | None = None) -> tuple[dict, list[dict]]:
    """One battle: its result, and the frames of the message AniGame would show. Four cards are a Tag Battle.

    `luck` scripts crits and evades, see engine.Battle; when it is fixed, all other chances repeat too.
    """
    engine.check_cards(team, enemy)
    tag = len(team) == 4
    if gambit == SOLO_ONLY and tag:
        raise ValueError("Lone Champion không đánh Tag được, team tối đa 3 card.")
    copied = None
    if gambit == "Lone Champion":
        team = [_champion(_strongest(team))]
    elif gambit == "Doppelganger":
        copied = replace(enemy, talent=_strongest(team).talent, variant=_strongest(team).variant)
    player_side = engine.Side(team_name, team, True)
    enemy = _strengthen(enemy, _enemy_multiplier(phase, difficulty, tag))
    enemy_side = engine.Side(enemy.name, [enemy], False, extra_talent=copied)
    _prepare_enemy(enemy_side, phase)
    if gambit:
        _apply_gambit(gambit, player_side, enemy_side)
    if blessing:
        _apply_blessing(blessing, player_side)
    if curse:
        _apply_curse(curse, player_side, enemy_side)
    if phase == "herald":
        enemy_side.shields, herald_stacks = HERALD_SHIELDS, 0
    if luck and luck["fixed"] and seed is None:
        seed = 0
    narrator = Narrator(emoji)
    result = engine.Battle(player_side, enemy_side, random.Random(seed), narrator=narrator, luck=luck).run()
    result["credit_each"] = round(_credit(result["bars"], result["rounds"], difficulty, tag, herald_stacks))
    return result, narrator.frames


def simulate_breach(team: list[engine.Card], enemy: engine.Card, phase: str = "chaos", difficulty: str = "medium",
                    tag: bool = True, herald_stacks: int = 0, runs: int = 500, seed: int | None = None) -> dict:
    """`herald_stacks` (0-20) each add 0.25% final damage against the World-Ender."""
    if len(team) > (4 if tag else 3):
        raise ValueError("Tag dùng tối đa 4 card, solo tối đa 3 card.")
    if not 0 <= herald_stacks <= MAX_STACKS:
        raise ValueError("herald_stacks phải từ 0 đến 20.")
    enemy = _strengthen(enemy, _enemy_multiplier(phase, difficulty, tag))
    result = engine.simulate(team, enemy, runs, seed, prepare_enemy=lambda side: _prepare_enemy(side, phase))
    bars = result.pop("bars")
    result["credit_each"] = sum(_credit(pair, rounds, difficulty, tag, herald_stacks) for pair, rounds in bars) / len(bars)
    return result


def compare_difficulties(team, enemy, **options) -> dict[str, dict]:
    return {name: simulate_breach(team, enemy, difficulty=name, **options) for name in DIFFICULTY}


def _load(path: str) -> tuple[list[engine.Card], engine.Card, dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    team = [card_from_doc(doc, doc.get("rarity", "UR"), ascension=doc.get("ascension")) for doc in data["team"]]
    if "herald" in data:
        enemy = herald(data["herald"], data.get("element"))
    else:
        enemy = boss(data["boss"], data.get("element"))
    options = {key: data[key] for key in ("phase", "tag", "herald_stacks", "runs", "seed") if key in data}
    if "herald" in data:
        options["phase"] = "herald"
    return team, enemy, options


def main(path: str) -> None:
    team, enemy, options = _load(path)
    print(f"{' + '.join(card.name for card in team)}  vs  {enemy.name} ({enemy.element}, {enemy.talent})")
    print(f"{'Độ khó':<12}{'Credit/người':>14}{'Damage TB':>12}{'Thắng':>8}{'Round TB':>10}")
    results = compare_difficulties(team, enemy, **options)
    for name, result in results.items():
        print(f"{name:<12}{result['credit_each']:>14,.0f}{result['average_damage']:>12,.0f}"
              f"{result['win_rate']:>8.0%}{result['average_rounds']:>10.1f}")
    print("Tốt nhất:", max(results, key=lambda name: results[name]["credit_each"]))
    if unverified := results["medium"]["unverified"]:
        print("Talent chưa kiểm chứng bằng log:", ", ".join(unverified))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
