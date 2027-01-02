"""AniGame battle engine for a player team of 1-4 cards against one enemy.

Rules and where each one comes from: COMBAT_NOTES.md. Talents: talents.py.
Clan Breach phases, difficulty and Tag Battle: breach.py.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

from .talents import ACTIVE, PASSIVE, SETUP, STATS, SUPPORTED, UNVERIFIED, floor

RARITY = {"Common": 1.2, "Uncommon": 1.4, "Rare": 1.6, "SR": 1.8, "UR": 2.0}

MAX_ROUNDS = 19  # the enemy wins as soon as round 20 starts
CRIT_CHANCE, CRIT_MULT, EVADE_CHANCE = 0.05, 1.75, 0.01
RESIST_CHANCE = 0.15
ENEMY_SKILL_CAP = 5000
MANA_REGEN = 15.5  # 15.1-15.9 give the same damage as every recorded battle; see COMBAT_NOTES.md

BEATS = {
    ("Water", "Fire"), ("Fire", "Grass"), ("Grass", "Ground"), ("Ground", "Electric"),
    ("Electric", "Water"), ("Light", "Dark"), ("Dark", "Light"),
}


def card_stats(base: dict, rarity: str, level: int, evo: int, ascension: int, familiarity: int = 0,
               clan_bonus: dict | None = None) -> dict:
    """`familiarity` (F1-F3 = 2/4/6, Holo = 12) and `clan_bonus` are percentages."""
    mult = RARITY[rarity] * (1 + level * 0.005) * (1 + 0.15 * (evo - 1)) * (1 + 0.05 * ascension)
    mult *= 1 + familiarity / 100
    clan_bonus = clan_bonus or {}
    return {key: floor(base[key] * mult * (1 + clan_bonus.get(key, 0) / 100)) for key in STATS}


def _relation(attacker: str, defender: str) -> float:
    if (attacker, defender) in BEATS:
        return 0.5
    if attacker == defender and attacker not in ("Neutral", "Null"):
        return -0.25
    if (defender, attacker) in BEATS:
        return -0.5
    return 0.0


def element_multiplier(attackers: list[str], defenders: list[str], boost: float = 0.0) -> float:
    pairs = len(attackers) * len(defenders)
    delta = sum(_relation(a, d) for a in attackers for d in defenders) / pairs
    # Half rounds up. Only 4-card teams reach a half (1.125); that direction is a guess.
    chart = math.floor((1 + delta * (1 + boost)) * 100 + 0.5 + 1e-9) / 100
    null_share = defenders.count("Null") / len(defenders)
    neutral_share = attackers.count("Neutral") / len(attackers)
    return chart * (1 + null_share * (0.15 * neutral_share - 0.15 * (1 - neutral_share)))


@dataclass
class Card:
    name: str
    element: str
    stats: dict  # final card stats as shown by /info, before the x10 battle scale
    talent: str
    rarity: str = "UR"
    variant: str = ""  # stat ("atk"/"def"/"spd") or element, for talents that have versions
    scale: float = 1.0  # below 1 for a passive taken over by Copycat
    base: dict | None = None  # base stats and bonuses, needed only to rescale the card (Lone Champion)
    familiarity: int = 0
    clan_bonus: dict | None = None

    @property
    def rarity_multiplier(self) -> float:
        return RARITY[self.rarity]

    def pct(self, base_percent: float) -> float:
        """Talent percentage at this rarity: base 17 -> SR 30, UR 34."""
        return floor(base_percent * self.rarity_multiplier) * self.scale / 100

    def copy_of(self, other: Card, scale: float) -> Card:
        return Card(self.name, self.element, self.stats, other.talent, other.rarity, other.variant, scale)


class Side:
    def __init__(self, name: str, cards: list[Card], is_player: bool, stat_multiplier: float = 1.0,
                 extra_talent: Card | None = None):
        self.name, self.is_player = name, is_player
        self.cards = list(cards)
        total = {key: sum(card.stats[key] for card in cards) for key in STATS}
        self.start = {key: floor(value * stat_multiplier) * 10 for key, value in total.items()}
        self.stat = dict(self.start)
        self.max_hp = self.hp = self.start["hp"]
        self.elements = [card.element for card in cards]
        self.element_boost = 0.0
        if extra_talent:  # fights with its talent only: no stats, no element, not counted as a card
            self.cards.append(extra_talent)

        self.actives = [card for card in self.cards if card.talent in ACTIVE]
        self.max_mana = 100 * len(self.actives)
        self.mana, self.regen = 0.0, 1.0
        self.next_cast = 0
        self.attacked = False

        self.second_bar = self.zombie = False  # a World-Ender rises once as a zombie with a full second bar
        self.taken_mult = self.dealt_mult = self.heal_mult = 1.0
        self.crit, self.crit_mult, self.crit_heal = CRIT_CHANCE, CRIT_MULT, 0.0
        self.evasion = EVADE_CHANCE
        self.lifesteal = self.spellvamp = self.reflect = self.manipulation = 0.0
        self.shields = self.regen_stacks = self.endurance = self.fighting = 0
        self.weak: dict[str, tuple] = {}  # stat: (share taken by Final Verdict, points it takes now)
        self.timed: list[list] = []  # [turns left, stat, amount]
        self.gold: dict[int, float] = {}
        self.verdict = self.rewind = None
        self.yang = self.reservoir = False
        self.vamped = 0

        self.poison = self.burn = self.silence = self.smoke = self.frozen_since = 0
        self.stunned = False
        self.recoil = 0.0
        self.bomb: list | None = None

        self.undying: Card | None = None  # died, cannot be killed until its own turn
        self.stored = self.taken_now = self.taken_last = self.dealt_total = 0
        self.once: set = set()
        self.used: set = set()  # talents limited to one use per turn
        self.heal_calls: list[int] = []  # reset by the narrator before each talent
        self.on_heal: list = []
        self.on_gain: list = []

    def rescale(self, **factors: float) -> None:
        """Change stats before the battle, as if the side had always had them."""
        for key, factor in factors.items():
            self.start[key] = floor(self.start[key] * factor)
        self.reset_stats()

    def swap(self, first: str, second: str) -> None:
        self.start[first], self.start[second] = self.start[second], self.start[first]
        self.reset_stats()

    def reset_stats(self) -> None:
        self.stat = dict(self.start)
        self.max_hp = self.hp = self.start["hp"]

    @property
    def alive(self) -> bool:
        return self.hp > 0 or self.undying is not None

    @property
    def hp_share(self) -> float:
        return self.hp / self.max_hp

    @property
    def total(self) -> int:
        return self.hp + self.stat["atk"] + self.stat["def"] + self.stat["spd"]

    def first(self, *key) -> bool:
        """True only the first time this key is asked for in the battle."""
        if key in self.once:
            return False
        self.once.add(key)
        return True

    def whole(self, key: str) -> int:
        """A stat before what Final Verdict takes from it."""
        return self.stat[key] + self.weak.get(key, (0, 0))[1]

    def change(self, key: str, amount: int) -> None:
        """Final Verdict keeps taking its share of whatever the stat becomes."""
        whole, share = max(1, self.whole(key) + amount), self.weak.get(key, (0, 0))[0]
        cut = floor(whole * share)
        if share:
            self.weak[key] = share, cut
        self.stat[key] = max(1, whole - cut)

    def weaken(self, key: str, share: float) -> None:
        if key == "hp":
            self.lower(key, share)
        else:
            self.weak[key] = share, 0
            self.change(key, 0)

    def gain(self, key: str, amount: int, silent: bool = False) -> None:
        self.change(key, amount)
        if not silent:
            for react in self.on_gain:
                react(key, amount)

    def buff(self, key: str, percent: float, turns: int = 0, over: int | None = None) -> None:
        """The gain shrinks when the stat is above its start. `over` is the stat to judge by, if not the current one."""
        base = self.start[key]
        amount = floor(floor(percent * base) * min(1, base / (self.stat[key] if over is None else over)))
        self.gain(key, amount)
        if turns:
            self.timed.append([turns, key, amount])

    def lower(self, key: str, percent: float) -> int:
        if key == "hp":
            cut = floor(self.max_hp * percent)
            self.max_hp -= cut
            self.hp = min(self.hp, self.max_hp)
        else:
            cut = min(floor(self.stat[key] * percent), self.stat[key] - 1)
            self.stat[key] -= cut
        return cut

    def expire_buffs(self) -> None:
        for entry in self.timed:
            entry[0] -= 1
            if entry[0] <= 0:
                self.change(entry[1], -entry[2])
        self.timed = [entry for entry in self.timed if entry[0] > 0]

    def passing(self, key: str) -> int:
        """The part of a stat that comes from temporary buffs."""
        return sum(amount for _, stat, amount in self.timed if stat == key)

    def cut_regen(self, percent: float) -> None:
        self.regen = max(0, self.regen - percent)  # reductions add up, they do not multiply

    def heal(self, amount: float, silent: bool = False) -> None:
        healed = min(floor(amount * self.heal_mult * (0.25 if self.burn else 1)), self.max_hp - self.hp)
        if healed <= 0:
            return
        self.hp += healed
        self.heal_calls.append(healed)
        if not silent:
            for react in self.on_heal:
                react(healed)


class Battle:
    """`rolls(kind, attacker)` returns whether "evade" or "crit" happens; tests script it."""

    def __init__(self, player: Side, enemy: Side, rng: random.Random | None = None, rolls=None,
                 narrator=None, luck: dict | None = None):
        self.player, self.enemy = player, enemy
        self.rng = rng or random.Random()
        self.luck = luck
        self.rolls = rolls or (self._scripted if luck else self._roll)
        self.round = 0
        self.statuses_blocked = False  # Recoil keeps every other status out
        self.cursed = False
        self.log: list[dict] = []
        self.narrator = narrator
        self.hits: list[tuple] = []  # (source, target, damage, element, multiplier) of the current talent
        for me, foe in ((player, enemy), (enemy, player)):
            for index, card in enumerate(me.cards):
                if card.talent in SETUP:
                    SETUP[card.talent](self, me, foe, card, index)

    def _roll(self, kind: str, attacker: Side) -> bool:
        if kind == "crit":
            return self.rng.random() < attacker.crit
        target = self.enemy if attacker is self.player else self.player
        return self.rng.random() < target.evasion or self._smoked(attacker)

    def _scripted(self, kind: str, attacker: Side) -> bool:
        """`luck` lists rounds under team_crit, team_evade, boss_crit and boss_evade; "fixed" denies both in the others."""
        own, other = ("team", "boss") if attacker is self.player else ("boss", "team")
        evaded, crit = self.round in self.luck[f"{other}_evade"], self.round in self.luck[f"{own}_crit"]
        if evaded or crit:
            return evaded if kind == "evade" else crit
        return not self.luck["fixed"] and self._roll(kind, attacker)

    def _smoked(self, source: Side) -> bool:
        return source.smoke > 0 and self.rng.random() < 0.5

    def run(self) -> dict:
        tell = self.narrator
        if tell:
            tell.opening(self)
        for self.round in range(1, MAX_ROUNDS + 1):
            order = [self.player, self.enemy]
            order.sort(key=lambda side: (side.frozen_since > 0, -side.stat["spd"]))
            if self._turn(*order, first=True) or self._turn(*reversed(order), first=False) or self._decay():
                break
        else:
            self.round += 1
            if tell:
                tell.order(self, max(self.player, self.enemy, key=lambda side: side.stat["spd"]), first=True)
        if tell:
            tell.finish(self)
        return {
            "won": not self.enemy.alive,
            "rounds": min(self.round, MAX_ROUNDS),
            "damage": self._damage_done(),
            "bars": self._bars(),
            "player_hp": max(0, self.player.hp),
            "enemy_hp": max(0, self.enemy.hp),
            "log": self.log,
        }

    def _damage_done(self) -> int:
        """HP the enemy is missing at the end, so healing is taken off. Both bars count."""
        foe, first = self.enemy, self.enemy.start["hp"]
        if foe.zombie:
            return first + foe.max_hp - max(0, foe.hp)
        return first - min(first, max(0, foe.hp))

    def _bars(self) -> tuple[float, float]:
        """Emptied share of the first bar and of the zombie bar."""
        if self.enemy.zombie:
            return 1.0, 1 - max(0, self.enemy.hp) / self.enemy.max_hp
        return self._damage_done() / self.enemy.start["hp"], 0.0

    def _raise_zombie(self) -> None:
        foe = self.enemy
        if foe.alive or not foe.second_bar or not self.player.alive:
            return
        foe.second_bar, foe.zombie = False, True
        foe.hp = foe.max_hp
        foe.stat["atk"] += floor(foe.start["atk"] * 0.50)
        cut = min(foe.stat["def"] - 1, floor(foe.start["def"] * 0.25))
        foe.stat["def"] -= cut
        foe.timed.append([1, "def", -cut])  # back at its next turn, as recorded
        if self.narrator:
            self.narrator.zombie(self, foe)

    def _decay(self) -> bool:
        """End of a round: a zombie loses 15% of its max HP. Returns whether that ended the battle."""
        foe = self.enemy
        if not foe.zombie:
            return False
        lost = floor(foe.max_hp * 0.15)
        foe.hp = max(0, foe.hp - lost)
        if self.narrator:
            self.narrator.decay(self, lost)
        return not foe.alive

    # -- used by talents ----------------------------------------------------

    def skill(self, source: Side, target: Side, amount: float, element: str | None = None,
              true: bool = False, capped: bool = True, boosted: bool = True) -> int:
        """Deal talent damage and return it. Without `element` the element chart is ignored.

        True damage ignores "damage taken" changes. `boosted=False` also ignores the source's
        "damage dealt" bonus: Brutality, Final Verdict and Devour.
        """
        if self._smoked(source):
            return 0
        multiplier = 1.0
        if element:
            multiplier = element_multiplier([element], target.elements, source.element_boost)
            amount *= multiplier
        if not true:
            amount *= target.taken_mult * (1 - target.manipulation)
        if boosted:
            amount *= source.dealt_mult
        if target.endurance:
            amount *= 0.75
        if capped and not source.is_player:
            amount = min(amount, ENEMY_SKILL_CAP)
        dealt = self._damage(source, target, amount)
        self.hits.append((source, target, dealt, element or ("True" if true else None), multiplier))
        if source.spellvamp:
            before = source.hp
            source.heal(dealt * source.spellvamp)
            if source.reservoir:
                source.vamped += max(0, source.hp - before)
                gained, source.vamped = divmod(source.vamped, max(1, source.max_hp // 4))
                source.shields += gained
        return dealt

    def lose_hp(self, side: Side, amount: float) -> None:
        """Self-inflicted loss: not credited to the other side."""
        side.hp = max(0, side.hp - floor(amount))
        if side.hp <= 0:
            self.start_undying(side)

    def inflicts(self, target: Side, resistible: bool = True) -> bool:
        if self.statuses_blocked:
            return False
        return not resistible or self.rng.random() >= RESIST_CHANCE

    def boost_elements(self, percent: float) -> None:
        """Scales the distance from 1.0 on the element chart, for both teams."""
        self.player.element_boost += percent
        self.enemy.element_boost += percent

    def start_undying(self, side: Side) -> None:
        if side.undying:
            return
        for index, card in enumerate(side.cards):
            if card.talent == "Undying Will" and side.first("undying", index):
                side.undying = card
                if self.narrator:
                    self.narrator.undying(side)
                return

    def revive(self, side: Side) -> None:
        card, side.undying = side.undying, None
        side.hp = floor(side.max_hp * card.pct(10))
        side.dealt_mult *= 1 + card.pct(20)
        if self.narrator:
            self.narrator.revived(self, side, card)

    # -- internals ----------------------------------------------------------

    def _damage(self, source: Side, target: Side, amount: float) -> int:
        amount = max(0, floor(amount))
        if amount and target.shields:
            target.shields -= 1
            return 0
        if target.reflect and amount:
            reflected = floor(amount * target.reflect)
            amount -= reflected
            if not target.is_player:
                reflected = min(reflected, ENEMY_SKILL_CAP)
            self._take(target, source, reflected)
        self._take(source, target, amount)
        return amount

    def _take(self, source: Side, target: Side, amount: int) -> None:
        lost = min(amount, target.hp)
        target.hp -= lost
        source.dealt_total += lost
        target.taken_now += amount
        if any(card.talent == "Brutality" for card in target.cards):
            target.stored += amount  # full hit, including the part beyond 0 HP
        if target.hp <= 0:
            self.start_undying(target)

    def _turn(self, me: Side, foe: Side, first: bool = False) -> bool:
        tell = self.narrator
        if tell and first:
            tell.order(self, me, first=True)
        me.used.clear()
        me.taken_last, me.taken_now = me.taken_now, 0
        me.expire_buffs()
        me.endurance = max(0, me.endurance - 1)
        if me.undying:
            self.revive(me)
        if me.regen_stacks:
            before = me.hp
            me.heal(floor(me.max_hp * 0.075) * me.regen_stacks)
            if tell and me.hp > before:
                tell.tick(self, me, "Regeneration", me.hp - before, heal=True)
        if tell and not first:
            tell.order(self, me, first=False)
        if me.stunned:
            me.stunned = False
            if tell:
                tell.stunned(self, me)
        else:
            self._use_talents(me, foe)
            if tell:
                tell.end_talents(self)
            if me.alive and foe.alive:
                self._attack(me, foe)
        me.smoke = max(0, me.smoke - 1)
        me.silence = max(0, me.silence - 1)
        self._suffer_statuses(me, foe)
        self._raise_zombie()
        return not (me.alive and foe.alive)

    def _use_talents(self, me: Side, foe: Side) -> None:
        for index, card in enumerate(list(me.cards)):
            if me.silence or not (me.alive and foe.alive):
                return
            if card.talent in PASSIVE:
                self._use(PASSIVE, me, foe, card, index)
        while me.actives and me.mana >= 100 and not me.silence and me.alive and foe.alive:
            card = me.actives[me.next_cast % len(me.actives)]
            me.next_cast += 1
            me.mana -= 100
            self._use(ACTIVE, me, foe, card, 0)
            if self.cursed:
                self.lose_hp(me, me.max_hp * 0.15)

    def _use(self, table: dict, me: Side, foe: Side, card: Card, index: int) -> None:
        self.hits.clear()
        before = self.narrator.before(me, foe) if self.narrator else None
        table[card.talent](self, me, foe, card, index)
        if self.narrator:
            self.narrator.used(self, me, foe, card, before, self.hits)

    def _suffer_statuses(self, me: Side, foe: Side) -> None:
        cap = math.inf if foe.is_player else ENEMY_SKILL_CAP
        for name, share in (("Recoil", me.recoil), ("Poison", min(0.35, 0.05 + 0.05 * me.poison) if me.poison else 0),
                            ("Blaze", 0.10 * me.burn)):
            if share and me.alive and foe.alive:
                bonus = 1 if name == "Recoil" else foe.dealt_mult
                self._status_damage(foe, me, name, min(cap, me.max_hp * share * bonus))
        if me.bomb and me.alive and foe.alive:
            me.bomb[0] -= 1
            if me.bomb[0] <= 0:
                damage, me.bomb = me.bomb[1], None
                self._status_damage(foe, me, "Time Bomb", damage * foe.dealt_mult)

    def _status_damage(self, source: Side, target: Side, name: str, amount: float) -> None:
        dealt = self._damage(source, target, amount)
        if self.narrator:
            self.narrator.tick(self, target, name, dealt)

    def _attack(self, me: Side, foe: Side) -> None:
        evaded = self.rolls("evade", me)
        crit = not evaded and self.rolls("crit", me)
        damage, multiplier = 0, element_multiplier(me.elements, foe.elements, me.element_boost)
        if not evaded:
            defence = foe.stat["def"]
            raw = ((me.start["atk"] / defence) * (me.stat["atk"] / 2.9) + 220000 / defence) / 3
            raw *= multiplier
            raw *= (me.crit_mult if crit else 1) * me.dealt_mult * (1 + me.manipulation)
            raw *= foe.taken_mult * (1 - foe.manipulation) * (0.35 if foe.endurance else 1)
            damage = self._damage(me, foe, raw)
            me.heal(damage * (me.lifesteal + (me.crit_heal if crit else 0)))
            self._gain_mana(foe, me, attacking=False)
        self._gain_mana(me, foe, attacking=True)
        self.log.append({
            "round": self.round, "attacker": me.name, "damage": damage, "crit": crit, "evaded": evaded,
            "player": self._snapshot(self.player), "enemy": self._snapshot(self.enemy),
        })
        if self.narrator:
            # The game does not mention what Null changes.
            plain = ["Neutral" if element == "Null" else element for element in foe.elements]
            shown = element_multiplier(me.elements, plain, me.element_boost)
            self.narrator.attack(self, me, foe, damage, shown, crit, evaded)

    @staticmethod
    def _snapshot(side: Side) -> list[int]:
        return [max(0, side.hp), side.stat["atk"], side.stat["def"], side.stat["spd"]]

    def _gain_mana(self, side: Side, other: Side, attacking: bool) -> None:
        if not side.actives:
            return
        speed = min(1.4, max(1.0, side.stat["spd"] / other.stat["spd"]))
        regen = MANA_REGEN * side.regen
        missing = 2 - max(0, side.hp) / side.max_hp
        gain = regen * missing + math.floor(2 * regen / self.round) * speed
        gain *= (len(side.actives) + 1) / 2
        if not attacking:
            gain /= 2
        elif not side.attacked:
            side.attacked = True
            gain = max(100, gain)
        side.mana = min(side.max_mana, side.mana + gain)


def check_cards(player_cards: list[Card], enemy_card: Card) -> None:
    for card in [*player_cards, enemy_card]:
        if card.talent and card.talent not in SUPPORTED:
            raise ValueError(f"Chưa hỗ trợ talent: {card.talent}")
    if not 1 <= len(player_cards) <= 4:
        raise ValueError("Team cần 1-4 card.")


def simulate(player_cards: list[Card], enemy_card: Card, runs: int = 500, seed: int | None = None,
             enemy_multiplier: float = 1.0, prepare_enemy=lambda side: None) -> dict:
    """Fight `runs` battles and summarise them. `prepare_enemy` gets the enemy's side before each one."""
    check_cards(player_cards, enemy_card)
    rng = random.Random(seed)
    results = []
    for _ in range(runs):
        enemy = Side("enemy", [enemy_card], False, enemy_multiplier)
        prepare_enemy(enemy)
        results.append(Battle(Side("player", player_cards, True), enemy, rng).run())
    damages = sorted(result["damage"] for result in results)
    return {
        "average_damage": sum(damages) / runs,
        "bars": [(result["bars"], result["rounds"]) for result in results],
        "low": damages[runs // 10],
        "high": damages[min(runs - 1, runs * 9 // 10)],
        "win_rate": sum(result["won"] for result in results) / runs,
        "average_rounds": sum(result["rounds"] for result in results) / runs,
        "unverified": sorted({card.talent for card in [*player_cards, enemy_card]} & UNVERIFIED),
    }
