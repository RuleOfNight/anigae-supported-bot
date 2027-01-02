"""The /breach_sim settings of each player: saved boss, difficulty and phase, banner style and scripted luck."""
import io

import discord
from discord import ui

from breach_sim import breach, engine
from Commands.breach_battle_image import download_pictures
from Commands.breach_battle_styles import ANY, DEFAULT, RANDOM, STYLES, build_banner
from db_methods import cards, players

ACCENT = 0x71368A
CARD_ART = "https://www.anigame.gg/cards/{}.png"  # AniGame's own copy, for when imgur refuses this server
PHASES = ["Docile", "Chaos", "Gambit", "Enraged", "Collapse"]
HERALDS = {doc["card_name"]: key for key, doc in breach.HERALDS.items()}
AUTO = "auto"
DEFAULT_DIFFICULTY = "medium"
LUCK = {  # key saved in the database: how it reads, and the event it rules out, both being about the same attack
    "team_crit": ("💥 Team mình crit", "boss_evade"),
    "team_evade": ("💨 Team mình né", "boss_crit"),
    "boss_crit": ("💢 Boss crit", "team_evade"),
    "boss_evade": ("🌀 Boss né", "team_crit"),
}

PREVIEW = "breach_preview.jpg"
PREVIEW_SLOTS = [{"name": name, "element": element, "talent": talent, "label": label,
                  "urls": [CARD_ART.format(name.replace(" ", "_"))]} for name, element, talent, label in (
    ("Accelerator", "Dark", "Reflector", "UR A5 H"), ("Abel Walker", "Fire", "Life Sap", "UR A4"),
    ("9S", "Electric", "Omniscient Hack", "UR A4 F2"), ("Alucard", "Dark", "Undying Will", "SR A4 H"),
    ("2B", "Neutral", "Final Verdict", "WORLD-ENDER"))]
BANNER_OPTIONS = [
    (DEFAULT, "Mặc định", "Ngẫu nhiên giữa " + " và ".join(STYLES[key][0] for key in RANDOM[DEFAULT])),
    (ANY, "Ngẫu nhiên tất cả", f"Mỗi trận một trong {len(STYLES)} kiểu"),
    *((key, label, None) for key, (label, _) in STYLES.items())]
_previews: dict[str, bytes] = {}


def clean_settings(saved: dict) -> dict:
    """Every setting with a usable value, whatever the database holds."""
    luck = saved.get("luck") or {}
    return {
        "boss": saved.get("boss") or None,
        "difficulty": saved.get("difficulty") if saved.get("difficulty") in breach.DIFFICULTY else DEFAULT_DIFFICULTY,
        "phase": saved.get("phase") if saved.get("phase") in PHASES else None,
        "banner": saved.get("banner") if saved.get("banner") in {key for key, *_ in BANNER_OPTIONS} else DEFAULT,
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
    parts = [f"{label} {rounds_text(luck[key])}" for key, (label, _) in LUCK.items() if luck[key]]
    return "  ·  ".join([*parts, "🔒 còn lại không crit, không né" if luck["fixed"] else "🎲 còn lại ngẫu nhiên"])


async def find_boss(text: str) -> str | None:
    """Full name of the boss or Herald meant by what a player typed."""
    text = text.strip().casefold()
    heralds = [name for name in HERALDS if text in name.casefold()]
    if len(heralds) == 1:
        return heralds[0]
    doc = await cards.find_card_for_simulation(text)
    return doc["card_name"] if doc else None


async def banner_preview(setting: str) -> discord.File | None:
    """Sample banner of one style; random settings have none. Each is drawn once, then kept in memory."""
    if setting not in STYLES:
        return None
    if setting not in _previews:
        pictures = await download_pictures([slot["urls"] for slot in PREVIEW_SLOTS])
        picture = (await build_banner(PREVIEW_SLOTS, pictures, setting)).getvalue()
        if not all(pictures):  # try the missing ones again next time
            return discord.File(io.BytesIO(picture), filename=PREVIEW)
        _previews[setting] = picture
    return discord.File(io.BytesIO(_previews[setting]), filename=PREVIEW)


def _select(options: list[tuple], chosen, callback, **limits) -> ui.ActionRow:
    """`options` are (value, label, description); `chosen` holds the values already picked."""
    select = ui.Select(options=[discord.SelectOption(label=label, value=value, description=description, default=value in chosen)
                                for value, label, description in options], **limits)

    async def picked(interaction: discord.Interaction) -> None:
        await callback(interaction, select.values)
    select.callback = picked
    return ui.ActionRow(select)


def _button(callback, **options) -> ui.Button:
    button = ui.Button(**options)
    button.callback = callback
    return button


class SettingsView(ui.LayoutView):
    """Private menu of one player, in two pages. Every choice is saved at once."""

    def __init__(self, settings: dict):
        super().__init__(timeout=600)
        self.settings, self.page, self.status = settings, "battle", ""

    async def draw(self) -> list[discord.File]:
        """Rebuild the page and return the files it shows."""
        self.clear_items()
        status = self.status or "Chỉ áp dụng cho các trận do bạn gọi. Chọn là lưu ngay."
        container = ui.Container(ui.TextDisplay(f"## ⚙️ Cài đặt Breach Sim\n-# {status}"), accent_colour=ACCENT)
        container.add_item(ui.ActionRow(*(
            _button(self._open(page), label=label, emoji=emoji, disabled=page == self.page,
                    style=discord.ButtonStyle.primary if page == self.page else discord.ButtonStyle.secondary)
            for page, label, emoji in (("battle", "Trận đấu", "⚔️"), ("luck", "RNG theo round", "🎲")))))
        container.add_item(ui.Separator())
        files = []
        if self.page == "luck":
            self._draw_luck(container)
        else:
            files = await self._draw_battle(container)
        self.add_item(container)
        return files

    async def _draw_battle(self, container: ui.Container) -> list[discord.File]:
        settings = self.settings
        boss = f"**{discord.utils.escape_markdown(settings['boss'])}**" if settings["boss"] else "Chưa đặt"
        container.add_item(ui.Section(ui.TextDisplay(f"### Boss\n{boss}"), accessory=_button(
            self._ask_boss, label="Đổi boss", emoji="✏️", style=discord.ButtonStyle.secondary)))
        container.add_item(ui.TextDisplay("### Độ khó"))
        container.add_item(_select(
            [(key, key.capitalize(), f"Stat boss x{stats:.2f} · Credit x{credit:.2f}")
             for key, (stats, credit) in breach.DIFFICULTY.items()],
            [settings["difficulty"]], lambda interaction, values: self._save(interaction, difficulty=values[0])))
        container.add_item(ui.TextDisplay("### Phase"))
        container.add_item(_select(
            [(AUTO, "Tự động", "Phase Caeser đọc được từ .br lần cuối, chưa có thì Chaos"), *((name, name, None) for name in PHASES)],
            [settings["phase"] or AUTO],
            lambda interaction, values: self._save(interaction, phase=None if values[0] == AUTO else values[0])))
        container.add_item(ui.TextDisplay("### Kiểu ảnh ghép trận"))
        preview = await banner_preview(settings["banner"])
        if preview:
            container.add_item(ui.MediaGallery(discord.MediaGalleryItem(f"attachment://{PREVIEW}")))
        container.add_item(_select(BANNER_OPTIONS, [settings["banner"]],
                                   lambda interaction, values: self._save(interaction, banner=values[0])))
        return [preview] if preview else []

    def _draw_luck(self, container: ui.Container) -> None:
        luck = self.settings["luck"]
        now = luck_text(luck) if has_luck(luck) else "Mọi round đều ngẫu nhiên như game."
        container.add_item(ui.TextDisplay(f"### Crit và né theo round\n{now}"))
        rounds = [(str(number), f"Round {number}", None) for number in range(1, engine.MAX_ROUNDS + 1)]
        for key, (label, _) in LUCK.items():
            container.add_item(_select(rounds, [str(number) for number in luck[key]], self._set_rounds(key),
                                       placeholder=f"{label} ở round...", min_values=0, max_values=len(rounds)))
        container.add_item(ui.TextDisplay(
            "-# Đòn đã né thì không crit được, nên chọn cái này sẽ bỏ cái kia ở cùng round.\n"
            "-# 🔒 Cố định: round không chọn thì không ai crit hay né, các may rủi khác của talent cũng giữ nguyên mỗi lần chạy."))
        container.add_item(ui.ActionRow(
            _button(self._toggle_fixed, label="Còn lại: Cố định" if luck["fixed"] else "Còn lại: Ngẫu nhiên",
                    emoji="🔒" if luck["fixed"] else "🎲", style=discord.ButtonStyle.secondary),
            _button(self._clear_luck, label="Xóa hết RNG", emoji="🗑️", style=discord.ButtonStyle.danger,
                    disabled=not has_luck(luck))))

    async def _refresh(self, interaction: discord.Interaction) -> None:
        files = await self.draw()
        await interaction.edit_original_response(view=self, attachments=files)

    async def _save(self, interaction: discord.Interaction, **changes) -> None:
        if not interaction.response.is_done():
            await interaction.response.defer()
        await players.set_breach_settings(interaction.user.id, interaction.user.name, changes)
        self.settings.update(changes)
        self.status = "✅ Đã lưu, áp dụng từ trận sau bạn gọi."
        await self._refresh(interaction)

    def _open(self, page: str):
        async def opened(interaction: discord.Interaction) -> None:
            await interaction.response.defer()
            self.page, self.status = page, ""
            await self._refresh(interaction)
        return opened

    def _set_rounds(self, key: str):
        async def chosen(interaction: discord.Interaction, values: list[str]) -> None:
            rounds, other = sorted(map(int, values)), LUCK[key][1]
            left = [number for number in self.settings["luck"][other] if number not in rounds]
            await self._save(interaction, luck={**self.settings["luck"], key: rounds, other: left})
        return chosen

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
            self.status = f"❌ Không tìm thấy boss `{text.strip().replace('`', '')}`."
            await self._refresh(interaction)
            return
        await self._save(interaction, boss=name)


class BossModal(ui.Modal, title="Boss mặc định"):
    def __init__(self, menu: SettingsView):
        super().__init__()
        self.menu = menu
        self.field = ui.TextInput(default=menu.settings["boss"], required=False, max_length=100)
        self.add_item(ui.Label(text="Tên World-Ender hoặc Herald", component=self.field,
                               description="Gõ một phần tên cũng được. Để trống để bỏ boss đã lưu."))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.menu.set_boss(interaction, self.field.value)


async def open_settings(interaction: discord.Interaction) -> None:
    await interaction.response.defer(ephemeral=True, thinking=True)
    view = SettingsView(await load_settings(interaction.user.id))
    files = await view.draw()
    await interaction.followup.send(view=view, files=files, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


class SettingsButton(ui.Button):
    """Opens the presser's own settings. Its fixed id keeps it working after the battle and after a restart."""

    def __init__(self):
        super().__init__(emoji="⚙️", style=discord.ButtonStyle.secondary, custom_id="breach_banner_setting")

    async def callback(self, interaction: discord.Interaction) -> None:
        await open_settings(interaction)
