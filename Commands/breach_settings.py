"""The /breach_sim settings of each player: saved boss, difficulty and phase, picture and scripted luck."""
import asyncio
import io
from urllib.parse import quote

import discord
from discord import ui

from breach_sim import breach, engine
from Commands.breach_battle_image import download_pictures
from Commands.breach_battle_styles import ANY, DEFAULT, RANDOM, STYLES, build_banner
from Commands.breach_settings_image import draw_board
from Commands.v2.utils import normalize_picture_url
from db_methods import cards, players

ACCENT = 0x71368A
CARD_ART = "https://www.anigame.gg/cards/{}.png"  # AniGame's own copy, for when imgur refuses this server
PHASES = ["Docile", "Chaos", "Gambit", "Enraged", "Collapse"]
HERALDS = {doc["card_name"]: key for key, doc in breach.HERALDS.items()}
AUTO = "auto"
DEFAULT_DIFFICULTY = "medium"
DIFFICULTY_EMOJIS = {"easy": "🟢", "medium": "🟡", "hard": "🟠", "impossible": "🔴"}
PHASE_EMOJIS = {"Docile": "💤", "Chaos": "🌀", "Gambit": "🃏", "Enraged": "🔥", "Collapse": "💔"}
LUCK = {  # key saved in the database: name, emoji, and the event it rules out, both being about the same attack
    "team_crit": ("Team crit", "💥", "boss_evade"),
    "team_evade": ("Team dodge", "💨", "boss_crit"),
    "boss_crit": ("Boss crit", "💢", "team_evade"),
    "boss_evade": ("Boss dodge", "👻", "team_crit"),
}

PREVIEW = "breach_settings.jpg"
SAMPLE_TEAM = [{"name": name, "element": "Neutral", "talent": talent, "label": label,
                "urls": [CARD_ART.format(name.replace(" ", "_"))]} for name, talent, label in (
    ("Yuzuru Nishimiya", "Protector", "UR A4"), ("Shizuku Murasaki", "Devour", "UR A4"),
    ("Seras Victoria", "Blood Surge", "UR A4"), ("Yamato", "Foul Play", "UR A4"))]
NO_BOSS = {"name": "No boss yet", "element": "Null", "talent": "", "label": "", "urls": []}
BANNER_NAMES = {DEFAULT: " or ".join(STYLES[key][0] for key in RANDOM[DEFAULT]), ANY: "Any style",
                **{key: label for key, (label, _) in STYLES.items()}}
_pictures: dict[str, bytes] = {}  # card pictures, by name
_banners: dict[tuple, bytes] = {}  # sample banners, by style and boss
MAX_PICTURES, MAX_BANNERS = 12, 60


def clean_settings(saved: dict) -> dict:
    """Every setting with a usable value, whatever the database holds."""
    luck = saved.get("luck") or {}
    return {
        "boss": saved.get("boss") or None,
        "difficulty": saved.get("difficulty") if saved.get("difficulty") in breach.DIFFICULTY else DEFAULT_DIFFICULTY,
        "phase": saved.get("phase") if saved.get("phase") in PHASES else None,
        "banner": saved.get("banner") if saved.get("banner") in BANNER_NAMES else DEFAULT,
        "image": saved.get("image") is not False,
        "luck": {key: sorted({number for number in luck.get(key) or [] if number in range(1, engine.MAX_ROUNDS + 1)})
                 for key in LUCK} | {"fixed": bool(luck.get("fixed"))},
    }


async def load_settings(user_id: int) -> dict:
    return clean_settings(await players.get_breach_settings(user_id))


def has_luck(luck: dict) -> bool:
    return any(luck.values())


def rounds_text(rounds: list[int]) -> str:
    """[1, 2, 3, 7] -> "R1-3, R7"."""
    spans = []
    for number in rounds:
        if spans and spans[-1][1] == number - 1:
            spans[-1][1] = number
        else:
            spans.append([number, number])
    return ", ".join(f"R{first}" if first == last else f"R{first}-{last}" for first, last in spans)


def luck_text(luck: dict) -> str:
    parts = [f"{emoji} {label} {rounds_text(luck[key])}" for key, (label, emoji, _) in LUCK.items() if luck[key]]
    return "  ·  ".join([*parts, "🔒 No other RNG"] if luck["fixed"] else parts)


async def find_boss(text: str) -> str | None:
    """Full name of the boss or Herald meant by what a player typed."""
    text = text.strip().casefold()
    heralds = [name for name in HERALDS if text in name.casefold()]
    if len(heralds) == 1:
        return heralds[0]
    doc = await cards.find_card_for_simulation(text)
    return doc["card_name"] if doc else None


def banner_slot(card, doc: dict | None, label: str) -> dict:
    url = normalize_picture_url((doc or {}).get("card_picture") or "")
    urls = [url] if url.startswith("http") else []
    urls.append(CARD_ART.format(quote(card.name.replace(" ", "_"))))
    return {"name": card.name, "element": card.element, "talent": card.talent, "label": label, "urls": urls}


async def boss_slot(name: str | None) -> dict:
    if name in HERALDS:
        return banner_slot(breach.herald(HERALDS[name]), None, "HERALD")
    doc = await cards.find_card_for_simulation(name) if name else None
    return banner_slot(breach.boss(doc), doc, "WORLD-ENDER") if doc else NO_BOSS


async def sample_team() -> list[dict]:
    """The sample cards with the element they have in the database."""
    docs = await asyncio.gather(*(cards.find_card_for_simulation(slot["name"]) for slot in SAMPLE_TEAM))
    return [{**slot, "element": doc["card_element"]} if doc and doc["card_name"] == slot["name"] else slot
            for slot, doc in zip(SAMPLE_TEAM, docs)]


def _remember(memory: dict, key, value, limit: int) -> None:
    memory[key] = value
    while len(memory) > limit:
        del memory[next(iter(memory))]


async def sample_banner(setting: str, boss: str | None) -> bytes:
    """The sample team against the saved boss. A random setting shows the first of its styles."""
    style = setting if setting in STYLES else RANDOM[setting][0]
    enemy = await boss_slot(boss)
    key = style, enemy["name"]
    if key in _banners:
        return _banners[key]
    slots = [*await sample_team(), enemy]
    new = [slot for slot in slots if slot["urls"] and slot["name"] not in _pictures]
    found = {slot["name"]: picture for slot, picture in zip(new, await download_pictures([slot["urls"] for slot in new]))} if new else {}
    pictures = [found.get(slot["name"]) or _pictures.get(slot["name"]) for slot in slots]
    banner = (await build_banner(slots, pictures, style)).getvalue()
    for name, picture in found.items():
        if picture:
            _remember(_pictures, name, picture, MAX_PICTURES)
    if all(found.values()):  # else try the missing ones again next time
        _remember(_banners, key, banner, MAX_BANNERS)
    return banner


def _select(options: list[tuple], chosen, callback, **limits) -> ui.ActionRow:
    """`options` are (value, label, emoji, description); `chosen` holds the values already picked."""
    select = ui.Select(options=[
        discord.SelectOption(value=value, label=label, emoji=emoji, description=description, default=value in chosen)
        for value, label, emoji, description in options], **limits)

    async def picked(interaction: discord.Interaction) -> None:
        await callback(interaction, select.values)
    select.callback = picked
    return ui.ActionRow(select)


def _button(callback, label: str, emoji: str, style=discord.ButtonStyle.secondary, **options) -> ui.Button:
    button = ui.Button(label=label, emoji=emoji, style=style, **options)
    button.callback = callback
    return button


class SettingsView(ui.LayoutView):
    """Menu of one player, in two pages. Others may look, only the owner can change it. Every choice is saved at once.

    Options carry the name of their setting ("Phase: Chaos"), so the menus need no headings.
    """

    def __init__(self, owner, settings: dict):
        super().__init__(timeout=600)
        self.owner, self.settings, self.page, self.status = owner, settings, "battle", ""
        self.latest: discord.Interaction | None = None  # its token can still edit the message when the menu times out

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.owner.id:
            self.latest = interaction
            return True
        await interaction.response.send_message("Not your menu. Use `/breach_settings` for yours.", ephemeral=True)
        return False

    async def on_timeout(self) -> None:
        for item in self.walk_children():
            if isinstance(item, (ui.Button, ui.Select)):
                item.disabled = True
        try:
            await self.latest.edit_original_response(view=self)
        except discord.HTTPException:  # deleted meanwhile
            pass

    async def draw(self) -> list[discord.File]:
        """Rebuild the page and return the files it shows."""
        self.clear_items()
        container, settings, files = ui.Container(accent_colour=ACCENT), self.settings, []
        title = "RNG" if self.page == "luck" else discord.utils.escape_markdown(settings["boss"] or "No boss yet")
        container.add_item(ui.TextDisplay(self._header(title)))
        if settings["image"]:
            banner = await sample_banner(settings["banner"], settings["boss"]) if self.page == "battle" else None
            files.append(discord.File(await asyncio.to_thread(draw_board, settings, banner), filename=PREVIEW))
            container.add_item(ui.MediaGallery(discord.MediaGalleryItem(f"attachment://{PREVIEW}")))
        if self.page == "luck":
            self._draw_luck(container)
        else:
            self._draw_battle(container)
        self.add_item(container)
        return files

    def _header(self, title: str) -> str:
        owner = discord.utils.escape_markdown(self.owner.display_name)
        return f"-# BREACH SIM  ·  {owner}\n## {title}" + (f"\n-# {self.status}" if self.status else "")

    def _draw_battle(self, container: ui.Container) -> None:
        settings = self.settings
        container.add_item(_select(
            [(key, f"Difficulty: {key.capitalize()}", DIFFICULTY_EMOJIS[key], f"Stats x{stats:.2f} · Credit x{credit:.2f}")
             for key, (stats, credit) in breach.DIFFICULTY.items()],
            [settings["difficulty"]], lambda interaction, values: self._save(interaction, difficulty=values[0])))
        container.add_item(_select(
            [(AUTO, "Phase: Auto", "🔄", "Last seen in .br"), *((name, f"Phase: {name}", PHASE_EMOJIS[name], None) for name in PHASES)],
            [settings["phase"] or AUTO],
            lambda interaction, values: self._save(interaction, phase=None if values[0] == AUTO else values[0])))
        if settings["image"]:
            container.add_item(_select(
                [(key, f"Banner: {label}", "🎲" if key in RANDOM else "🖼️", None) for key, label in BANNER_NAMES.items()],
                [settings["banner"]], lambda interaction, values: self._save(interaction, banner=values[0])))
        luck = has_luck(settings["luck"])
        container.add_item(ui.ActionRow(
            _button(self._ask_boss, "Change boss" if settings["boss"] else "Set boss", "👑", discord.ButtonStyle.primary),
            _button(self._open("luck"), "RNG: On" if luck else "RNG: Off", "🎯",
                    discord.ButtonStyle.success if luck else discord.ButtonStyle.secondary),
            _button(self._toggle_image, "Image: On" if settings["image"] else "Image: Off", "🖼️",
                    discord.ButtonStyle.success if settings["image"] else discord.ButtonStyle.secondary)))

    def _draw_luck(self, container: ui.Container) -> None:
        luck = self.settings["luck"]
        for side in ("team", "boss"):
            container.add_item(ui.Separator())
            for key, (label, emoji, _) in LUCK.items():
                if key.startswith(side):
                    rounds = [(str(number), f"{label} R{number}", emoji, None) for number in range(1, engine.MAX_ROUNDS + 1)]
                    container.add_item(_select(rounds, [str(number) for number in luck[key]], self._set_rounds(key),
                                               placeholder=f"{emoji} {label}: pick rounds", min_values=0, max_values=len(rounds)))
        container.add_item(ui.Separator())
        container.add_item(ui.ActionRow(
            _button(self._open("battle"), "Back", "◀️"),
            _button(self._toggle_fixed, "Other rounds: No RNG" if luck["fixed"] else "Other rounds: Random",
                    "🔒" if luck["fixed"] else "🎲", discord.ButtonStyle.success if luck["fixed"] else discord.ButtonStyle.secondary),
            _button(self._clear_luck, "Reset", "🗑️", discord.ButtonStyle.danger, disabled=not has_luck(luck))))

    async def _refresh(self, interaction: discord.Interaction) -> None:
        files = await self.draw()
        await interaction.edit_original_response(view=self, attachments=files)

    async def _save(self, interaction: discord.Interaction, **changes) -> None:
        if not interaction.response.is_done():
            await interaction.response.defer()
        await players.set_breach_settings(interaction.user.id, interaction.user.name, changes)
        self.settings.update(changes)
        self.status = ""  # only errors are worth a line
        await self._refresh(interaction)

    def _open(self, page: str):
        async def opened(interaction: discord.Interaction) -> None:
            await interaction.response.defer()
            self.page, self.status = page, ""
            await self._refresh(interaction)
        return opened

    def _set_rounds(self, key: str):
        async def chosen(interaction: discord.Interaction, values: list[str]) -> None:
            rounds, other = sorted(map(int, values)), LUCK[key][2]
            left = [number for number in self.settings["luck"][other] if number not in rounds]
            await self._save(interaction, luck={**self.settings["luck"], key: rounds, other: left})
        return chosen

    async def _toggle_image(self, interaction: discord.Interaction) -> None:
        """Without it neither this menu nor the battles of this player have a picture."""
        await self._save(interaction, image=not self.settings["image"])

    async def _toggle_fixed(self, interaction: discord.Interaction) -> None:
        luck = self.settings["luck"]
        await self._save(interaction, luck={**luck, "fixed": not luck["fixed"]})

    async def _clear_luck(self, interaction: discord.Interaction) -> None:
        await self._save(interaction, luck=clean_settings({})["luck"])

    async def _ask_boss(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(BossModal(self))

    async def set_boss(self, interaction: discord.Interaction, text: str) -> None:
        await interaction.response.defer()
        name = await find_boss(text) if text.strip() else None
        if text.strip() and name is None:
            self.status = f"❌ `{text.strip().replace('`', '')}` not found"
            await self._refresh(interaction)
            return
        await self._save(interaction, boss=name)


class BossModal(ui.Modal, title="Boss"):
    def __init__(self, menu: SettingsView):
        super().__init__()
        self.menu = menu
        self.field = ui.TextInput(default=menu.settings["boss"], required=False, max_length=100,
                                  placeholder="Part of the name is enough")
        self.add_item(ui.Label(text="World-Ender or Herald", component=self.field))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.menu.set_boss(interaction, self.field.value)


async def open_settings(interaction: discord.Interaction, private: bool = False) -> None:
    await interaction.response.defer(ephemeral=private, thinking=True)
    view = SettingsView(interaction.user, await load_settings(interaction.user.id))
    view.latest = interaction
    files = await view.draw()
    await interaction.followup.send(view=view, files=files, ephemeral=private, allowed_mentions=discord.AllowedMentions.none())


class SettingsButton(ui.Button):
    """Opens the presser's own settings. Its fixed id keeps it working after the battle and after a restart."""

    def __init__(self):
        super().__init__(emoji="⚙️", style=discord.ButtonStyle.secondary, custom_id="breach_banner_setting")

    async def callback(self, interaction: discord.Interaction) -> None:
        await open_settings(interaction, private=True)  # no extra message under someone's battle
