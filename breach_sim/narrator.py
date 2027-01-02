"""Turns a running engine.Battle into the message AniGame shows, one frame per edit.

Sentences for the VERIFIED talents, normal attacks and Regeneration/Recoil ticks
are copied from recorded battles. Other talents have no recording, so their
sentence is built in the same style from what the engine actually changed.
"""
from __future__ import annotations

from .talents import PASSIVE, STATS

LABEL = {"hp": "HP", "atk": "ATK", "def": "DEF", "spd": "SPD"}
STATUS = {
    "poison": "Poison", "burn": "Blaze", "silence": "Silence", "smoke": "Smokescreen",
    "frozen_since": "Freeze", "stunned": "Stun", "bomb": "Time Bomb",
}
SELF_STATUS = {"shields": "a shield", "endurance": "Endurance", "yang": "Yang", "fighting": "Fighting Spirit"}


def effect_text(multiplier: float) -> str:
    if multiplier >= 1.3:
        return "It was super effective!"
    if multiplier > 1.001:
        return "It was slightly effective!"
    if multiplier <= 0.8:
        return "It was not very effective..."
    if multiplier < 0.999:
        return "It was slightly not effective..."
    return ""


def percent(value: float) -> str:
    return f"{value * 100:.10g}"


def join(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + (", and " if len(parts) > 2 else " and ") + parts[-1]


class Narrator:
    """`emoji(talent)` returns the emoji printed after a talent name, or ""."""

    def __init__(self, emoji=lambda talent: ""):
        self.emoji = emoji
        self.frames: list[dict] = []
        self._turn: list[str] = []
        self._later: list[str] = []

    # -- called by the engine -------------------------------------------------

    def opening(self, battle) -> None:
        self._frame(battle)

    def line(self, battle, *sentences: str) -> None:
        """Show a line, then whatever it triggered (Undying Will)."""
        self._frame(battle, *sentences)
        later, self._later = self._later, []
        for extra in later:
            self._frame(battle, extra)

    def order(self, battle, me, first: bool) -> None:
        self.line(battle, f"{self.side(me)} " + ("has faster speed! It goes first!" if first else "strikes back fiercely!"))

    def undying(self, side) -> None:
        self._later.append(f"{self.side(side)} has activated {self.talent('Undying Will')} and becomes invulnerable to damage!")

    def revived(self, battle, side, card) -> None:
        self.line(battle, f"{self.side(side)}'s {self.talent('Undying Will')} resolves, reviving itself with "
                          f"__{percent(card.pct(10))}__% HP and increasing its damage dealt by __{percent(card.pct(20))}__%!")

    def tick(self, battle, side, talent: str, amount: int, heal: bool = False) -> None:
        if heal:
            self.line(battle, f"{self.side(side)} restores **{amount:,}** HP due to {self.talent(talent)}!")
        elif not amount:
            self.line(battle, f"{self.side(side)} is affected by {self.talent(talent)}, but a shield absorbed the damage!")
        else:
            self.line(battle, f"{self.side(side)} is affected by {self.talent(talent)}, taking __{amount}__ damage!")

    def stunned(self, battle, side) -> None:
        self.line(battle, f"{self.side(side)} is stunned and cannot move this turn!")

    def attack(self, battle, me, foe, damage: int, multiplier: float, crit: bool, evaded: bool) -> None:
        if evaded:
            self.line(battle, f"{self.side(foe)} managed to evade {self.side(me)}'s attack! {self.side(foe)} takes no damage this turn!")
        elif not damage:  # a shield took the hit
            self.line(battle, f"{self.side(me)} attacks {self.side(foe)}!")
        else:
            self.line(battle, f"{self.side(me)} deals **{damage:,}** damage to {self.side(foe)}! "
                              f"{effect_text(multiplier)} {'**CRITICAL HIT!**' if crit else ''}".rstrip())

    def zombie(self, battle, side) -> None:
        self.line(battle, f"{self.side(side)} enters [Zombie Mode] ☠️!", "ATK increased by __50__%! DEF decreased by __25__%!",
                  "The zombie will decay __15__% of its max HP each round. Defeat it quickly!")

    def decay(self, battle, amount: int) -> None:
        self.line(battle, f"☠️ The zombie decays, losing **{amount:,}** HP!")

    def finish(self, battle) -> None:
        winner = battle.player if battle.player.alive and not battle.enemy.alive else battle.enemy
        self.line(battle, f"{self.side(winner)} has won the battle!")

    def before(self, me, foe) -> dict:
        me.heal_calls, foe.heal_calls = [], []
        return {"me": self._state(me), "foe": self._state(foe), "once": set(me.once)}

    def used(self, battle, me, foe, card, before: dict, hits: list) -> None:
        """Collect the sentence of one talent; `end_talents` shows the whole turn at once."""
        own = SENTENCES.get(card.talent)
        said = own(self, battle, me, foe, card, before, hits) if own else self._generic(me, foe, card, before, hits)
        for text in said:
            prefix = "" if text.startswith("**__") else f"{self.side(me)}'s **{card.name}** uses {self.talent(card.talent)}"
            self._turn.append(prefix + text)

    def end_talents(self, battle) -> None:
        if self._turn:
            sentences, self._turn = self._turn, []
            self.line(battle, *sentences)
        elif self._later:
            text = self._later.pop(0)
            self.line(battle, text)

    # -- text helpers -----------------------------------------------------------

    @staticmethod
    def side(side) -> str:
        return f"**__{side.name}__**" + (" [Zombie Mode] ☠️" if side.zombie else "")

    def talent(self, name: str) -> str:
        return f"**{name}** {self.emoji(name)}".rstrip()

    def _frame(self, battle, *sentences: str) -> None:
        self.frames.append({
            "round": battle.round, "sentences": sentences, "text": " ".join(sentences) or None,
            "player": self._view(battle.player), "enemy": self._view(battle.enemy),
        })

    @staticmethod
    def _view(side) -> dict:
        return {
            "hp": max(0, side.hp), "max_hp": side.max_hp, "atk": side.stat["atk"], "def": side.stat["def"],
            "spd": side.stat["spd"], "mana": side.mana, "max_mana": side.max_mana, "elements": list(side.elements),
            "shields": side.shields, "zombie": side.zombie,
        }

    @staticmethod
    def _state(side) -> dict:
        keys = ("hp", "max_hp", "mana", "max_mana", "regen", "crit", "evasion", "lifesteal", "taken_mult", "dealt_mult",
                "heal_mult", *STATUS, *SELF_STATUS)
        state = {key: getattr(side, key) for key in keys}
        state["bomb"] = side.bomb is not None
        return state | {key: side.stat[key] for key in ("atk", "def", "spd")}

    def _generic(self, me, foe, card, before: dict, hits: list) -> list[str]:
        was, now, foe_was, foe_now = before["me"], self._state(me), before["foe"], self._state(foe)
        parts = []
        for _, target, amount, element, _ in hits:
            if not amount:  # blocked by a shield, or nothing to deal
                continue
            kind = f" **{element}**" if element else ""
            parts.append(f"dealing __{amount}__{kind} damage to {self.side(target)}")
        dealt = sum(hit[2] for hit in hits if hit[1] is me)
        healed = now["hp"] - was["hp"] + dealt
        if healed > 0:
            parts.append(f"healing for __{healed}__ HP")
        elif healed < 0:
            parts.append(f"losing __{-healed}__ of its HP")
        parts += self._changes("its", was, now, me.start)
        parts += self._changes(f"{self.side(foe)}'s", foe_was, foe_now, foe.start)
        parts += [f"gaining {name}" for key, name in SELF_STATUS.items() if now[key] > was[key]]
        parts += [f"inflicting {self.talent(name)} on {self.side(foe)}" for key, name in STATUS.items() if foe_now[key] > foe_was[key]]
        for state, old, owner in ((now, was, "its"), (foe_now, foe_was, f"{self.side(foe)}'s")):
            for key, label in (("crit", "critical chance"), ("evasion", "evasion"), ("lifesteal", "LIFESTEAL"),
                               ("regen", "Mana Regen"), ("dealt_mult", "damage dealt"), ("taken_mult", "damage taken"),
                               ("heal_mult", "healing")):
                change = state[key] - old[key]
                if abs(change) > 1e-6:
                    parts.append(f"{'increasing' if change > 0 else 'decreasing'} {owner} {label} by __{abs(change) * 100:.0f}__%")
        if parts:
            return [f", {join(parts)}!"]
        return [] if card.talent in PASSIVE else [", but it failed!"]

    @staticmethod
    def _changes(owner: str, was: dict, now: dict, start: dict) -> list[str]:
        parts = []
        for key, label in (("max_hp", "Max HP"), ("atk", "ATK"), ("def", "DEF"), ("spd", "SPD")):
            if change := now[key] - was[key]:
                parts.append(f"{'increasing' if change > 0 else 'decreasing'} {owner} **{label}** by __{abs(change)}__")
        return parts


# -- sentences copied from the game ---------------------------------------------
# Each gets (narrator, battle, me, foe, card, before, hits) and returns what follows
# "X uses **Talent**"; a sentence that starts with a team name stands on its own.

def _dealt(hits) -> int:
    return sum(hit[2] for hit in hits)


def _healed(side) -> int:
    return sum(side.heal_calls)


def _trick_room(n, b, me, foe, card, before, hits):
    key = card.variant or "atk"
    if me.stat[key] == before["me"][key]:
        return [", but it failed!"]
    return [f", empowering itself with {n.side(foe)}' {LABEL[key]}!"]


def _yin_yang(n, b, me, foe, card, before, hits):
    if me.yang:
        return [f", gaining a **Yang** buff, increasing its DEF by 75% and healing __{_healed(me)}__ HP to all allies!"]
    return [", gaining a **Yin** buff, increasing its ATK by 75% and permanently increasing its ATK and SPD by "
            f"__{round(card.pct(5) * 100)}__%!"]


def _regeneration(n, b, me, foe, card, before, hits):
    return [f", buffing itself with a stack of {n.talent('Regeneration')} and healing itself for __{_healed(me)}__ HP!"]


def _elemental_drain(n, b, me, foe, card, before, hits):
    return [f", draining the target, dealing __{_dealt(hits):,}__ damage and healing itself for __{_healed(me)}__ HP!"]


def _restricted_instinct(n, b, me, foe, card, before, hits):
    # The game prints this even when Recoil blocks the Silence.
    return [f", inflicting a stack of {n.talent('Silence')} on {n.side(foe)} "
            f"and permanently decreasing its Mana Regen by __{percent(card.pct(10))}__%!"]


def _celestial_blessing(n, b, me, foe, card, before, hits):
    return [f", increasing the Mana Regen of allied familiars by __{percent(card.pct(18))}__%, "
            f"increasing their Max Mana to __{me.max_mana}__, and healing for {_healed(me)} HP!"]


def _berserker(n, b, me, foe, card, before, hits):
    key = card.variant or "atk"
    if me.stat[key] == before["me"][key]:
        return []
    text = f", standing its ground and increasing the **{LABEL[key]}** of all allies by __{percent(card.pct(30))}__%"
    if me.taken_mult != before["me"]["taken_mult"]:
        text += f" and decreasing its damage taken by __{percent(card.pct(13))}__%"
    return [text + "!"]


def _life_sap(n, b, me, foe, card, before, hits):
    return [f", inflicting __{_dealt(hits):,}__ damage to {n.side(foe)}, and heals for __{_healed(me)}__ HP!"]


def _rising_resolve(n, b, me, foe, card, before, hits):
    if any(me.stat[key] != before["me"][key] for key in ("atk", "def", "spd")):
        return [f", increasing all its stats by __{percent(card.pct(8))}__%!"]
    return [f", restoring __{_healed(me)}__ HP!"] if me.once != before["once"] else []


def _blood_surge(n, b, me, foe, card, before, hits):
    if me.lifesteal == before["me"]["lifesteal"]:
        return []
    return [f", becoming thirsty for blood and increases the LIFESTEAL of all allies by **{percent(card.pct(45))}%**!"]


def _arcane_affinity(n, b, me, foe, card, before, hits):
    said = []
    if me.once != before["once"]:
        said.append(f", increasing the elemental damage multiplier by __{percent(card.pct(17))}__%!")
    for _, _, amount, element, multiplier in hits:
        said.append(f", dealing __{amount}__ **{element}** damage to all enemies! {effect_text(multiplier)}".rstrip())
    return said


def _recoil(n, b, me, foe, card, before, hits):
    return [f", inflicting a stack of {n.talent('Recoil')} on {n.side(foe)}!"] if me.once != before["once"] else []


def _reversion(n, b, me, foe, card, before, hits):
    if me.once == before["once"]:
        return []
    return [", and reverts the stats of all familiars back to their base stats!",
            f"{n.side(me)} increases its DEF/SPD by __{percent(card.pct(12))}__% after the reset!"]


def _divine_blessing(n, b, me, foe, card, before, hits):
    if me.once == before["once"]:
        return []
    return [f", permanently increasing its ATK/DEF/SPD by __{percent(card.pct(10))}__% "
            f"and buffing itself with a stack of {n.talent('Divine Blessing')}!"]


def _final_verdict(n, b, me, foe, card, before, hits):
    if me.once != before["once"]:
        higher = [key for key in STATS if foe.start[key] > me.start[key]]
        said = [f", placing {n.side(foe)} under Judgement and finding __{len(higher)}__ counter(s)!"]
        if higher:
            said.append(f"{n.side(foe)}'s {', '.join(LABEL[key] for key in higher)} decreased by __{percent(card.pct(6))}__%!")
        if len(higher) > 1:
            said.append(f"{n.side(foe)}'s Mana Regen decreased by __{percent(card.pct(10))}__%!")
        return said
    if hits:
        counters = sum(foe.start[key] > me.start[key] for key in STATS)
        return [f", delivering the verdict and dealing __{_dealt(hits):,}__ **True** damage to {n.side(foe)} "
                f"from __{counters}__ Judgement counter(s)!"]
    return []


def _brutality(n, b, me, foe, card, before, hits):
    if hits:
        return [f", dealing __{_dealt(hits)}__ **True** damage to all enemy familiars, and healing for __{_healed(me)}__ HP!"]
    return [", surrounding all allied familiars with an aura of rage!"] if me.first("brutality shown") else []


def _temporal_rewind(n, b, me, foe, card, before, hits):
    if me.once != before["once"]:
        return [f", buffing itself with {n.talent('Temporal Rewind')} !"]
    return n._generic(me, foe, card, before, hits)


SENTENCES = {
    "Yin Yang": _yin_yang, "Trick Room": _trick_room, "Regeneration": _regeneration, "Elemental Drain": _elemental_drain,
    "Restricted Instinct": _restricted_instinct, "Celestial Blessing": _celestial_blessing,
    "Berserker": _berserker, "Life Sap": _life_sap, "Rising Resolve": _rising_resolve,
    "Blood Surge": _blood_surge, "Arcane Affinity": _arcane_affinity, "Recoil": _recoil,
    "Reversion": _reversion, "Final Verdict": _final_verdict, "Brutality": _brutality,
    "Temporal Rewind": _temporal_rewind, "Divine Blessing": _divine_blessing,
}
