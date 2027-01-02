"""Every AniGame talent, as handlers called by engine.Battle.

A handler gets (battle, me, foe, card, index). Passives run once per own turn in
slot order; actives run when mana is spent. `card.pct(x)` scales a base percent
by rarity; plain numbers are values the game keeps the same at every rarity
(taken from misc/skills.py). VERIFIED talents reproduce recorded battles.
All others follow the official text, and comments mark where that text is unclear.
"""
from __future__ import annotations

import math

TRICK_FLOOR = 0.15  # Trick Room cannot bring the lasting part of a stat below this share of its start
LOW_HP = 0.45  # measured: active at 40.1%, inactive at 46.7%
STATS = ("hp", "atk", "def", "spd")

PASSIVE: dict = {}
ACTIVE: dict = {}
SETUP: dict = {}  # runs before round 1, for talents that only react to events

VERIFIED = {
    "Trick Room", "Regeneration", "Elemental Drain", "Berserker", "Life Sap", "Rising Resolve",
    "Blood Surge", "Arcane Affinity", "Undying Will", "Recoil", "Reversion", "Final Verdict", "Brutality",
    "Yin Yang", "Divine Blessing",
}


def floor(value: float) -> int:
    return math.floor(value + 1e-9)


def _register(table, name):
    def add(handler):
        table[name] = handler
        return handler
    return add


def passive(name):
    return _register(PASSIVE, name)


def active(name):
    return _register(ACTIVE, name)


def setup(name):
    return _register(SETUP, name)


# -- actives ------------------------------------------------------------------

@active("Trick Room")
def trick_room(b, me, foe, card, i):
    key = card.variant or "atk"
    gap = foe.stat[key] - me.stat[key]
    if gap > 0:
        moved = floor(gap * card.pct(60))
        passing = foe.passing(key)  # temporary buffs stay on top of the floor
        lasting, least = foe.whole(key) - passing, floor(foe.start[key] * TRICK_FLOOR)
        foe.change(key, min(0, max(least - lasting, -moved)))
        me.gain(key, moved)  # in full, even when the floor saves part of the foe's stat


@active("Regeneration")
def regeneration(b, me, foe, card, i):
    me.heal(me.max_hp * 0.075)
    me.regen_stacks = min(3, me.regen_stacks + 1)


@active("Elemental Drain")
def elemental_drain(b, me, foe, card, i):
    percent = card.pct(5) + card.pct(3) * len(set(me.elements) | set(foe.elements))
    if len(me.elements) == 1:
        percent *= 1.5
    me.heal(b.skill(me, foe, foe.max_hp * percent, true=True, capped=False) * card.pct(20))


@active("Restricted Instinct")
def restricted_instinct(b, me, foe, card, i):
    if b.inflicts(foe):
        foe.silence = min(3, foe.silence + 1)  # "a stack for up to 3 turns": assumed one turn per stack
    foe.cut_regen(card.pct(10))


@active("Aegis")
def aegis(b, me, foe, card, i):
    me.shields += 1
    me.taken_mult *= 1 - card.pct(4)


@active("Amplifier")
def amplifier(b, me, foe, card, i):
    same = me.elements.count(card.element) * (2 if len(me.elements) == 1 else 1)
    me.buff("atk", card.pct(14) * same)
    b.boost_elements(0.05)


@active("Balancing Strike")
def balancing_strike(b, me, foe, card, i):
    percent = card.pct(15) if me.hp_share < foe.hp_share else card.pct(5)
    b.skill(me, foe, me.start["hp"] * percent, true=True)


@active("Blaze")
def blaze(b, me, foe, card, i):
    if b.inflicts(foe):
        foe.burn += 1


@active("Breaker")
def breaker(b, me, foe, card, i):
    b.skill(me, foe, foe.lower("atk", card.pct(20)) * 0.10, true=True)


@active("Celestial Blessing")
def celestial_blessing(b, me, foe, card, i):
    me.max_mana = min(500, floor(me.max_mana * (1 + card.pct(18))))
    me.regen += card.pct(18)
    me.heal(me.max_mana * 2)


@active("Devour")
def devour(b, me, foe, card, i):
    # The text gives no formula for the bonus; assumed the relative base HP lead.
    lead = max(0, me.start["hp"] / foe.start["hp"] - 1)
    b.skill(me, foe, me.max_hp * card.pct(5) * (1 + lead), true=True, boosted=False)
    me.max_hp += floor(me.start["hp"] * card.pct(8))


@active("Dexterity Drive")
def dexterity_drive(b, me, foe, card, i):
    # Community formula; its base percent (5 at the time) is now 8.
    spd = me.stat["spd"]
    b.skill(me, foe, spd * card.pct(8) + 0.5 * max(0, spd - foe.stat["spd"]), element=card.variant or card.element)


@active("Double-edged Strike")
def double_edged_strike(b, me, foe, card, i):
    dealt = b.skill(me, foe, me.stat["def"] * card.pct(15), element=card.variant or card.element)
    b.lose_hp(me, dealt / 4)


@active("Elemental Strike")
def elemental_strike(b, me, foe, card, i):
    b.skill(me, foe, me.stat["atk"] * card.pct(10), element=card.variant or card.element)


@active("Endurance")
def endurance(b, me, foe, card, i):
    me.endurance = 3


@active("Evasion")
def evasion(b, me, foe, card, i):
    me.evasion = min(0.75, me.evasion + card.pct(17))


@active("Freeze")
def freeze(b, me, foe, card, i):
    if foe.frozen_since:
        b.skill(me, foe, foe.max_hp * 0.04 * (b.round - foe.frozen_since), true=True)
    elif b.inflicts(foe):
        foe.frozen_since = b.round  # a frozen side always acts second
    foe.lower("atk", card.pct(10))


def coin(b, me, card, per_side: int) -> int:
    """Stat amount of one roll. Undying Will's damage bonus raises it too; the x10 battle scale is assumed."""
    return floor(b.rng.randint(1, floor(20 * card.rarity_multiplier)) * per_side * 10 * me.dealt_mult)


@active("Lucky Coin")
def lucky_coin(b, me, foe, card, i):
    amount = coin(b, me, card, 3)
    key = b.rng.choice(STATS)
    if key == "hp":
        me.max_hp += amount
        me.heal(amount)
    else:
        me.gain(key, amount)


@active("Unlucky Coin")
def unlucky_coin(b, me, foe, card, i):
    amount = coin(b, me, card, 2)
    key = b.rng.choice(STATS)
    if key == "hp":
        foe.max_hp = max(1, foe.max_hp - amount)
        foe.hp = min(foe.hp, foe.max_hp)
    else:
        foe.stat[key] = max(1, foe.stat[key] - amount)


@active("Mana Reaver")
def mana_reaver(b, me, foe, card, i):
    absorbed = min(foe.mana, foe.max_mana * card.pct(20))
    foe.mana -= absorbed
    me.mana = min(me.max_mana, me.mana + absorbed)
    b.skill(me, foe, absorbed * 10 * len(foe.elements), true=True)


@active("Offensive Stance")
def offensive_stance(b, me, foe, card, i):
    me.buff("atk", card.pct(40))
    me.dealt_mult *= 1.05
    me.lower("def", card.pct(10))


@active("Pain For Power")
def pain_for_power(b, me, foe, card, i):
    me.hp -= floor(me.hp * card.pct(7))
    me.buff("atk", card.pct(30))
    me.buff("spd", card.pct(30))


@active("Paralysis")
def paralysis(b, me, foe, card, i):
    if "paralysis" not in me.used and b.rng.random() < card.pct(40) and b.inflicts(foe):
        me.used.add("paralysis")
        foe.stunned = True
        foe.lower("def", card.pct(10))


@active("Poison")
def poison(b, me, foe, card, i):
    if b.inflicts(foe):
        foe.poison += 1


@active("Precision")
def precision(b, me, foe, card, i):
    me.crit = min(1, me.crit + card.pct(16))
    me.crit_mult += card.pct(25)


@active("Rejuvenation")
def rejuvenation(b, me, foe, card, i):
    me.heal(me.max_hp * card.pct(12))
    me.heal_mult = max(me.heal_mult, min(1.5, me.heal_mult + card.pct(10)))


@active("Smokescreen")
def smokescreen(b, me, foe, card, i):
    if b.inflicts(foe, resistible=False):
        foe.smoke = 3


@active("Time Attack")
def time_attack(b, me, foe, card, i):
    b.skill(me, foe, me.start["atk"] * card.pct(5) * (1 + 0.5 * b.round), element=card.variant or card.element)


@active("Time Bomb")
def time_bomb(b, me, foe, card, i):
    if foe.bomb is None and b.inflicts(foe, resistible=False):
        foe.bomb = [2, me.stat["atk"] * 0.30]
        foe.taken_mult *= 1 + card.pct(10)


@active("Ultimate Combo")
def ultimate_combo(b, me, foe, card, i):
    me.fighting += 1
    me.mana = min(me.max_mana, me.mana + 20)
    if me.fighting >= 3:
        me.fighting = 0
        b.skill(me, foe, foe.max_hp * card.pct(30), true=True)
    else:
        b.skill(me, foe, me.stat["spd"] * card.pct(3) * me.fighting, true=True)


@active("Vengeance")
def vengeance(b, me, foe, card, i):
    b.skill(me, foe, foe.stat["atk"] * card.pct(11), true=True)


# -- passives -----------------------------------------------------------------

@passive("Undying Will")
def undying_will(b, me, foe, card, i):
    pass  # see Battle.start_undying and Battle.revive


@passive("Berserker")
def berserker(b, me, foe, card, i):
    if me.hp_share < LOW_HP:
        me.buff(card.variant or "atk", card.pct(30))
        if me.first("berserker", i):
            me.taken_mult *= 1 - card.pct(13)


@passive("Life Sap")
def life_sap(b, me, foe, card, i):
    me.heal(b.skill(me, foe, foe.max_hp * card.pct(2)) * 1.6)


@passive("Rising Resolve")
def rising_resolve(b, me, foe, card, i):
    if me.total < foe.total:
        for key in ("atk", "def", "spd"):
            me.buff(key, card.pct(8))
        me.max_hp = floor(me.max_hp * (1 + card.pct(8)))
    elif me.first("resolve", i):
        me.heal(me.max_hp * card.pct(10))


@passive("Blood Surge")
def blood_surge(b, me, foe, card, i):
    if me.hp_share < LOW_HP and me.first("surge", i):
        me.lifesteal = min(1.5, me.lifesteal + card.pct(45))


@passive("Arcane Affinity")
def arcane_affinity(b, me, foe, card, i):
    if me.first("arcane"):
        b.boost_elements(card.pct(17))
    b.skill(me, foe, floor(foe.max_hp * card.pct(3)), element=card.variant or card.element)


@passive("Recoil")
def recoil(b, me, foe, card, i):
    if me.first("recoil", i):
        me.cut_regen(card.pct(15))
        foe.cut_regen(card.pct(15))
        foe.recoil = 0.03
        b.statuses_blocked = True


@passive("Reversion")
def reversion(b, me, foe, card, i):
    if me.hp_share < card.pct(20) and me.first("reversion", i):
        for side in (me, foe):
            side.stat = {key: value + side.passing(key) for key, value in side.start.items()}  # temporary buffs stay
            side.max_hp = side.hp = side.start["hp"]
        me.buff("def", card.pct(12))
        me.buff("spd", card.pct(12))


@passive("Final Verdict")
def final_verdict(b, me, foe, card, i):
    if me.first("verdict"):
        higher = [key for key in STATS if foe.start[key] > me.start[key]]
        me.verdict = (b.round + 3, len(higher) * card.pct(10))
        for key in higher:
            foe.weaken(key, card.pct(6))
        if len(higher) > 1:
            foe.cut_regen(card.pct(10))
    elif me.verdict and b.round >= me.verdict[0]:
        share, me.verdict = me.verdict[1], None
        b.skill(me, foe, foe.max_hp * share, true=True, capped=False, boosted=False)


@passive("Brutality")
def brutality(b, me, foe, card, i):
    if b.round % 3 == 0 and me.stored and "brutality" not in me.used:
        me.used.add("brutality")
        stored, me.stored = me.stored, 0
        me.heal(b.skill(me, foe, stored * card.pct(33), true=True, capped=False, boosted=False) * 0.20)


@passive("Overload")
def overload(b, me, foe, card, i):
    key = card.variant or "atk"
    if me.first("overload", i):
        me.buff(key, card.pct(55))
    else:
        me.stat[key] = max(1, me.stat[key] - floor(me.start[key] * card.pct(8)))


@passive("Atmospheric Acceleration")
def atmospheric_acceleration(b, me, foe, card, i):
    if "atmos" in me.used:
        return
    me.used.add("atmos")
    if me.first("atmos"):
        me.buff("spd", card.pct(15))
    gap = me.stat["spd"] - foe.stat["spd"]
    fast, slow = (me, foe) if gap >= 0 else (foe, me)
    fast.buff("spd", card.pct(3))
    b.skill(fast, slow, abs(gap) * card.pct(15), element="Electric")


@passive("Bloodthirster")
def bloodthirster(b, me, foe, card, i):
    if me.first("bloodthirster", i):
        me.lifesteal = min(1.5, me.lifesteal + card.pct(18))
        me.heal_mult = max(me.heal_mult, min(1.5, me.heal_mult + card.pct(23)))
    else:
        me.lifesteal = min(1.5, me.lifesteal + card.pct(5))


@passive("Celestial Influence")
def celestial_influence(b, me, foe, card, i):
    if me.first("influence", i):
        me.regen += card.pct(40)
        foe.cut_regen(card.pct(14))


@passive("Copycat")
def copycat(b, me, foe, card, i):
    options = [other for other in foe.cards if other.talent in PASSIVE and other.talent != "Copycat"]
    if options:
        me.cards[i] = card.copy_of(b.rng.choice(options), 0.75)
        if me.cards[i].talent in SETUP:
            SETUP[me.cards[i].talent](b, me, foe, me.cards[i], i)


@passive("Cursed")
def cursed(b, me, foe, card, i):
    if not b.cursed:
        b.cursed = True  # the cost of casting is charged in Battle._cast
        me.silence = max(me.silence, 2)
        foe.silence = max(foe.silence, 2)


@passive("Divine Blessing")
def divine_blessing(b, me, foe, card, i):
    if me.first("blessing", i):
        for key in ("atk", "def", "spd"):
            before = me.stat[key]  # both gains count from here: the first does not shrink the second
            me.buff(key, card.pct(10))
            me.buff(key, 0.25, turns=5, over=before)


@passive("Divine Fortune")
def divine_fortune(b, me, foe, card, i):
    gold = me.gold.get(i, 100)
    gold = gold * 2 if b.rng.random() < 0.5 else max(100, gold * 0.67)
    me.gold[i] = gold
    b.skill(me, foe, foe.max_hp * card.pct(2) * min(gold, 1000) / 200, element=card.variant or card.element)
    if gold >= 500 and me.first("gold500"):
        me.heal(me.max_hp * 0.20)
    if gold >= 1000 and me.first("gold1000"):
        me.heal(me.max_hp)
        me.dealt_mult *= 1.4
        me.taken_mult *= 0.6


@passive("Dominance")
def dominance(b, me, foe, card, i):
    if me.hp_share >= foe.hp_share:
        me.buff("atk", card.pct(17))
        b.skill(me, foe, min(foe.hp, foe.max_hp) * 0.05, true=True)


@passive("Elemental Manipulation")
def elemental_manipulation(b, me, foe, card, i):
    if me.first("manipulation"):
        for side in (me, foe):
            side.elements = [card.variant or card.element] * len(side.elements)
        me.manipulation = card.pct(4)
    if foe.hp_share < 0.30:
        me.manipulation = 0
    elif me.manipulation:
        me.heal(min(foe.hp, foe.max_hp) * card.pct(3))


@passive("Executioner")
def executioner(b, me, foe, card, i):
    if foe.hp_share < card.pct(27) and me.first("executioner", i):
        me.buff("atk", card.pct(50))


@passive("Foul Play")
def foul_play(b, me, foe, card, i):
    pass  # reacts to the enemy, see foul_play_setup


@setup("Foul Play")
def foul_play_setup(b, me, foe, card, i):
    if me.first("foul play"):
        foe.on_gain.append(lambda key, amount: me.gain(key, floor(amount * card.pct(30)), silent=True))
        foe.on_heal.append(lambda amount: me.heal(amount * card.pct(30), silent=True))


@passive("Grievous Limiter")
def grievous_limiter(b, me, foe, card, i):
    if me.first("limiter", i):
        foe.lower("atk", card.pct(40))
    else:
        foe.gain("atk", floor(foe.start["atk"] * card.pct(3)))


@passive("Lethal Clarity")
def lethal_clarity(b, me, foe, card, i):
    if me.first("clarity", i):
        me.crit = min(1, me.crit + card.pct(12))
        me.buff("atk", card.pct(12))
        me.crit_heal = 0.45
    else:
        me.crit = min(1, me.crit + 0.02)


@passive("Miracle Injection")
def miracle_injection(b, me, foe, card, i):
    if me.first("miracle", i):
        amount = floor(me.start["hp"] * card.pct(10))
        me.max_hp -= amount
        me.hp = max(1, me.hp - amount)
        for key in ("atk", "def", "spd"):  # assumed: each stat gets the full amount
            me.gain(key, amount * 2)


@passive("Omniscient Hack")
def omniscient_hack(b, me, foe, card, i):
    if me.first("hack", i):
        me.taken_mult *= 1 - card.pct(18)
        me.dealt_mult *= 1 + card.pct(15)


@passive("Protector")
def protector(b, me, foe, card, i):
    if me.hp_share < 0.30 and me.first("protector", i):
        me.heal(me.max_hp * card.pct(20))
        me.buff("def", card.pct(35))
        me.taken_mult *= 1 - card.pct(5)


@passive("Radiance")
def radiance(b, me, foe, card, i):
    if "radiance" in me.used:
        return
    me.used.add("radiance")
    if me.first("radiance turn"):
        me.heal_mult += card.pct(5)
    me.heal(me.max_hp * card.pct(3))


@setup("Radiance")
def radiance_setup(b, me, foe, card, i):
    if me.first("radiance"):
        me.on_heal.append(lambda amount: b.skill(me, foe, amount * card.pct(15), true=True))


@passive("Reflector")
def reflector(b, me, foe, card, i):
    me.reflect = 0.23


@passive("Second Wind")
def second_wind(b, me, foe, card, i):
    if b.round % 2 == 0:
        me.heal(me.taken_last * card.pct(30))


@passive("Soul Reservoir")
def soul_reservoir(b, me, foe, card, i):
    if me.first("reservoir"):
        me.spellvamp += card.pct(15)
        me.reservoir = True


@passive("Soul Stealer")
def soul_stealer(b, me, foe, card, i):
    me.gain("def", foe.lower("def", card.pct(4)))


@passive("Temporal Rewind")
def temporal_rewind(b, me, foe, card, i):
    if me.first("rewind"):
        me.rewind = (b.round + 3, me.start["hp"])
    elif me.rewind and b.round >= me.rewind[0]:
        amount = max(0, me.rewind[1] - me.hp) / 2
        me.rewind = None
        me.heal(amount)
        b.skill(me, foe, amount, true=True)
        me.mana = me.max_mana
        for key in ("atk", "def", "spd"):
            me.buff(key, 0.20)


@passive("Transformation")
def transformation(b, me, foe, card, i):
    if me.first("transformation", i):
        me.lower("spd", card.pct(15))
        hp, atk = (floor(me.start[key] * card.pct(30)) for key in ("hp", "atk"))
        me.start["hp"] += hp  # "base" ATK is raised too, which strengthens normal attacks twice
        me.start["atk"] += atk
        me.max_hp += hp
        me.hp += hp
        me.gain("atk", atk)


@passive("Underdog")
def underdog(b, me, foe, card, i):
    if me.hp_share < foe.hp_share:
        me.buff("atk", card.pct(15))


@passive("Yin Yang")
def yin_yang(b, me, foe, card, i):
    if me.yang:
        me.yang = False
        before = me.stat["atk"]  # both gains count from here: the first does not shrink the second
        me.buff("atk", card.pct(5))
        me.buff("atk", 0.75, turns=1, over=before)
        me.buff("spd", card.pct(5))
    else:
        me.yang = True
        me.buff("def", 0.75, turns=1)
        me.heal(me.max_hp * card.pct(4))


SUPPORTED = set(PASSIVE) | set(ACTIVE)
UNVERIFIED = SUPPORTED - VERIFIED
