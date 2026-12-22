"""Draws the versus banner of a simulated Breach battle: the team on the left, the boss on the right."""
import asyncio
import io
import math
import random
import re

import aiohttp
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

WIDTH, HEIGHT = 1200, 540
TEAM_RIGHT, BOSS_LEFT = 742, 770  # where the two halves meet, measured at mid height
SLANT = 70  # how far the top of a panel leans to the right of its bottom
MARGIN, GAP = 16, 12
MAX_PANEL = 372
SMOOTH = 3  # masks are drawn this much larger, for clean diagonal edges
MAX_PICTURE_BYTES = 15_000_000
HEADERS = {"User-Agent": "CaeserDiscordBot/1.0"}  # imgur answers 429 to aiohttp's default name
EMBER, SPARK, BLADE = (255, 120, 50), (90, 150, 255), (255, 90, 60)
COLOURS = {
    "Fire": (255, 98, 66), "Water": (72, 160, 255), "Grass": (92, 210, 110), "Ground": (214, 150, 84),
    "Electric": (255, 214, 64), "Light": (255, 236, 160), "Dark": (166, 108, 255), "Neutral": (210, 216, 230),
    "Null": (150, 156, 172),
}


async def _download(session: aiohttp.ClientSession, url: str) -> bytes | None:
    try:
        async with session.get(url) as response:
            response.raise_for_status()
            if response.content_type == "text/html":  # imgur sends its home page for a missing picture
                raise ValueError("not a picture")
            data = b""
            while chunk := await response.content.read(1 << 16):
                data += chunk
                if len(data) > MAX_PICTURE_BYTES:
                    raise ValueError("picture is too large")
            return data or None
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as error:
        print(f"[BREACH SIM] Cannot load picture {url}: {error!r}")
        return None


async def _first_picture(session: aiohttp.ClientSession, urls: list[str]) -> bytes | None:
    for url in urls:
        if data := await _download(session, url):
            return data
    return None


async def download_pictures(sources: list[list[str]]) -> list[bytes | None]:
    """One picture per card, from the first of its addresses that answers."""
    async with aiohttp.ClientSession(headers=HEADERS, timeout=aiohttp.ClientTimeout(total=8)) as session:
        return await asyncio.gather(*(_first_picture(session, urls) for urls in sources))


async def build_banner(slots: list[dict], pictures: list[bytes | None]) -> io.BytesIO:
    """Slots are the team, then the boss: name, element, talent, label. A missing picture becomes a plain panel."""
    draw = random.choice((draw_banner, draw_blade_banner))
    return await asyncio.to_thread(draw, slots[:-1], slots[-1], pictures)


def draw_banner(team: list[dict], boss: dict, pictures: list[bytes | None]) -> io.BytesIO:
    arts = [_open(data) for data in pictures]
    canvas = _background(arts[-1], COLOURS.get(boss["element"], COLOURS["Null"]))
    half = SLANT / 2
    span = TEAM_RIGHT - MARGIN - half
    step = min(MAX_PANEL + GAP, (span + GAP) / len(team))
    start = TEAM_RIGHT + GAP - step * len(team)  # a small team stands next to the VS
    for index, (slot, art) in enumerate(zip(team, arts)):
        left = start + index * step
        _panel(canvas, slot, art, left, left + step - GAP, name_size=30 if len(team) > 2 else 36)
    _panel(canvas, boss, arts[-1], BOSS_LEFT + half / 2, WIDTH - MARGIN - half, name_size=42, boss=True)
    _versus(canvas, (TEAM_RIGHT + BOSS_LEFT + half / 2) / 2, HEIGHT / 2)
    empty = int(start - half - MARGIN)
    if empty > 0:
        canvas = canvas.crop((empty, 0, WIDTH, HEIGHT))
    return _jpeg(canvas)


def _jpeg(canvas: Image.Image) -> io.BytesIO:
    output = io.BytesIO()
    canvas.convert("RGB").save(output, "JPEG", quality=90)
    output.seek(0)
    return output


def _open(data: bytes | None) -> Image.Image | None:
    if not data:
        return None
    try:
        image = Image.open(io.BytesIO(data))
        image.draft("RGB", (WIDTH, WIDTH))
        image = image.convert("RGBA")  # first frame of an animated card
        flat = Image.new("RGBA", image.size, (24, 26, 36, 255))
        return Image.alpha_composite(flat, image).convert("RGB")
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def _background(art: Image.Image | None, colour: tuple) -> Image.Image:
    if art is None:
        return Image.new("RGB", (WIDTH, HEIGHT), tuple(part // 7 for part in colour))
    image = ImageOps.fit(art, (WIDTH // 4, HEIGHT // 4)).filter(ImageFilter.GaussianBlur(9)).resize((WIDTH, HEIGHT))
    return ImageEnhance.Brightness(image).enhance(0.32)


def _shape(left: float, right: float, inset: float = 0) -> list[tuple[float, float]]:
    """Slanted panel whose given edges are measured at mid height."""
    top, bottom, half = MARGIN + inset, HEIGHT - MARGIN - inset, SLANT / 2
    lean = lambda y: half * (1 - 2 * (y - MARGIN) / (HEIGHT - 2 * MARGIN))
    return [(left + inset + lean(top), top), (right - inset + lean(top), top),
            (right - inset + lean(bottom), bottom), (left + inset + lean(bottom), bottom)]


def _mask(points: list[tuple[float, float]]) -> Image.Image:
    mask = Image.new("L", (WIDTH * SMOOTH, HEIGHT * SMOOTH))
    ImageDraw.Draw(mask).polygon([(x * SMOOTH, y * SMOOTH) for x, y in points], fill=255)
    return mask.resize((WIDTH, HEIGHT), Image.LANCZOS)


def _panel(canvas, slot: dict, art, left: float, right: float, name_size: int, boss: bool = False) -> None:
    colour = COLOURS.get(slot["element"], COLOURS["Null"])
    outer, inner = _mask(_shape(left, right)), _mask(_shape(left, right, inset=5))
    glow = outer.filter(ImageFilter.GaussianBlur(16 if boss else 9)).point(lambda value: int(value * 0.75))
    canvas.paste(Image.new("RGB", canvas.size, colour), mask=ImageChops.multiply(glow, ImageOps.invert(outer)))
    canvas.paste(Image.new("RGB", canvas.size, colour), mask=outer)

    x0, x1 = int(left - SLANT / 2), int(right + SLANT / 2) + 1
    size = (x1 - x0, HEIGHT)
    face = ImageOps.fit(art, size, Image.LANCZOS, centering=(0.5, 0.25)) if art else _plain(size, colour)
    layer = Image.new("RGB", canvas.size)
    layer.paste(face, (x0, 0))
    shade = Image.new("L", (1, HEIGHT))
    start = HEIGHT * 0.52
    for y in range(HEIGHT):
        shade.putpixel((0, y), int(235 * min(1, max(0, (y - start) / (HEIGHT * 0.34)))))
    layer.paste(Image.new("RGB", canvas.size, (8, 9, 15)), mask=shade.resize(canvas.size))
    canvas.paste(layer, mask=inner)

    draw = ImageDraw.Draw(canvas)
    bottom = HEIGHT - MARGIN
    room = right - left - 30
    top = _lines(draw, slot["talent"], left, right, bottom - 16, room, 27 if boss else 23, colour)
    name = slot["name"] if room > 180 else re.sub(r"\s*\(.*\)$", "", slot["name"])  # no space for an alias
    _lines(draw, name, left, right, top - 6, room, name_size, (255, 255, 255))
    if slot["label"]:
        _badge(draw, slot["label"], _middle(left, right, MARGIN + 34), MARGIN + 34, colour)


def _middle(left: float, right: float, y: float) -> float:
    return (left + right) / 2 + SLANT / 2 * (1 - 2 * (y - MARGIN) / (HEIGHT - 2 * MARGIN))


def _plain(size: tuple[int, int], colour: tuple) -> Image.Image:
    fade = Image.linear_gradient("L").resize(size)
    return Image.composite(Image.new("RGB", size, (18, 20, 30)), Image.new("RGB", size, tuple(c // 2 for c in colour)), fade)


def _font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.load_default(size)


def _shrink(draw, text: str, room: float, size: int, smallest: int) -> tuple[str, ImageFont.FreeTypeFont]:
    while size > smallest and draw.textlength(text, _font(size)) > room:
        size -= 1
    font = _font(size)
    if draw.textlength(text, font) > room:
        while text and draw.textlength(text + "...", font) > room:
            text = text[:-1]
        text = text.rstrip() + "..."
    return text, font


def _lines(draw, text: str, left: float, right: float, bottom: float, room: float, size: int, fill) -> float:
    """Write one line when it fits at a readable size, otherwise two; returns the top edge."""
    words = text.split()
    lines = [text]
    if len(words) > 1 and draw.textlength(text, _font(size - 3)) > room:
        width = lambda split: max(draw.textlength(" ".join(part), _font(size)) for part in (words[:split], words[split:]))
        split = min(range(1, len(words)), key=width)
        lines = [" ".join(words[:split]), " ".join(words[split:])]
    fitted = [_shrink(draw, line, room, size, 17) for line in lines]
    size = min(font.size for _, font in fitted)  # both lines share the smaller size
    for line, _ in reversed(fitted):
        y = bottom - size / 2
        draw.text((_middle(left, right, y), y), line, fill, _font(size), anchor="mm", stroke_width=size >= 28, stroke_fill=fill)
        bottom -= size + 4
    return bottom


def _badge(draw, text: str, x: float, y: float, colour: tuple) -> None:
    font = _font(24)
    half = draw.textlength(text, font) / 2 + 14
    draw.rounded_rectangle((x - half, y - 18, x + half, y + 18), 18, fill=(12, 13, 20), outline=colour, width=3)
    draw.text((x, y), text, (255, 255, 255), font, anchor="mm", stroke_width=1, stroke_fill=(255, 255, 255))


def _versus(canvas, x: float, y: float) -> None:
    font = _font(92)
    glow = Image.new("L", canvas.size)
    ImageDraw.Draw(glow).text((x, y), "VS", 255, font, anchor="mm", stroke_width=14)
    canvas.paste(Image.new("RGB", canvas.size, (255, 60, 60)), mask=glow.filter(ImageFilter.GaussianBlur(12)))
    draw = ImageDraw.Draw(canvas)
    draw.text((x, y), "VS", (255, 255, 255), font, anchor="mm", stroke_width=9, stroke_fill=(14, 14, 22))
    draw.text((x, y), "VS", (255, 255, 255), font, anchor="mm", stroke_width=3, stroke_fill=(255, 255, 255))


def draw_blade_banner(team: list[dict], boss: dict, pictures: list[bytes | None]) -> io.BytesIO:
    """Film still: everyone melts into the dark, and a blade of light splits the team from the boss."""
    arts = [_open(data) for data in pictures]
    canvas = Image.new("RGB", (WIDTH, HEIGHT), (6, 7, 14))
    boss_width, reach = 640, 610  # the team fills the picture up to `reach`
    _melt(canvas, arts[-1], boss, WIDTH - boss_width, boss_width, lambda x: (x - 0.02) * 3.2, (24, 4, 4))
    step = reach / len(team)
    width = int(min(step * 1.55, reach + 40))
    for index in reversed(range(len(team))):
        _melt(canvas, arts[index], team[index], int(step * (index + 0.5) - width / 2) + 14, width,
              lambda x: min(x, 1 - x) * 4.2, (4, 8, 24))
    _sparks(canvas, 150, EMBER, WIDTH * 0.55, WIDTH, seed=4)
    _sparks(canvas, 70, SPARK, 0, WIDTH * 0.55, seed=9)
    _slash(canvas, (752, -30), (662, HEIGHT + 30))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, WIDTH, 24), fill=(0, 0, 0))
    draw.rectangle((0, HEIGHT - 24, WIDTH, HEIGHT), fill=(0, 0, 0))

    for index, slot in enumerate(team):
        x, room, colour = step * (index + 0.5) + 14, step - 14, COLOURS.get(slot["element"], COLOURS["Null"])
        text, font = _shrink(draw, slot["talent"], room, 20, 10)
        _write(draw, (x, HEIGHT - 48), text, colour, font)
        draw.line((x - 22, HEIGHT - 66, x + 22, HEIGHT - 66), fill=colour, width=2)
        _title(draw, slot["name"], x, HEIGHT - 72, room, 24, "mm")
        if slot["label"]:
            _write(draw, (x, 46), slot["label"], (225, 230, 240), _font(18))
    right, room = WIDTH - 40, 440
    text, font = _shrink(draw, boss["talent"].upper(), room, 24, 15)
    _write(draw, (right, HEIGHT - 48), text, (255, 150, 130), font, "rm")
    _title(draw, boss["name"], right, HEIGHT - 70, room, 84, "rm")
    _write(draw, (right, 48), " ".join(boss["label"]), (255, 130, 110), _font(18), "rm")
    return _jpeg(canvas)


def _ramp(size: tuple[int, int], level, vertical: bool = False) -> Image.Image:
    """Mask whose strength at 0..1 along one axis is `level`."""
    length = size[1] if vertical else size[0]
    line = Image.new("L", (1, length) if vertical else (length, 1))
    line.putdata([int(255 * max(0, min(1, level(position / length)))) for position in range(length)])
    return line.resize(size)


def _melt(canvas, art, slot: dict, left: int, width: int, sides, tint: tuple) -> None:
    """Paste a character whose edges fade out."""
    size = (width, HEIGHT)
    if art:
        across, down = art.size  # cards carry a frame, and their name at the bottom
        art = art.crop((int(across * 0.06), int(down * 0.03), int(across * 0.94), max(int(down * 0.86), int(down * 0.03) + 1)))
        face = ImageOps.fit(art, size, Image.LANCZOS, centering=(0.5, 0.13))
        face = ImageEnhance.Contrast(ImageEnhance.Color(face).enhance(0.8)).enhance(1.15)
        face = ImageChops.screen(face, Image.new("RGB", size, tint))
    else:
        face = _plain(size, COLOURS.get(slot["element"], COLOURS["Null"]))
    fade = _ramp(size, lambda y: 1.25 - max(0, y - 0.45) * 2.4, vertical=True)
    canvas.paste(face, (left, 0), ImageChops.multiply(_ramp(size, sides), fade))


def _shine(canvas, layer: Image.Image, *radii: int) -> None:
    lit = layer
    for radius in radii:
        lit = ImageChops.screen(lit, layer.filter(ImageFilter.GaussianBlur(radius)))
    canvas.paste(ImageChops.screen(canvas, lit))


def _sparks(canvas, count: int, colour: tuple, left: float, right: float, seed: int) -> None:
    layer, dice = Image.new("RGB", canvas.size), random.Random(seed)
    draw = ImageDraw.Draw(layer)
    for _ in range(count):
        x, y, size, tail = dice.uniform(left, right), dice.uniform(0, HEIGHT), dice.choice((1, 1, 1.5, 2, 3)), dice.uniform(0, 9)
        light = dice.uniform(0.4, 1)
        shade = tuple(int(part * light) for part in colour)
        draw.line((x, y, x + tail * 0.8, y - tail), fill=shade)
        draw.ellipse((x - size, y - size, x + size, y + size), fill=shade)
    _shine(canvas, layer, 5)


def _slash(canvas, top: tuple, bottom: tuple) -> None:
    across, down = bottom[0] - top[0], bottom[1] - top[1]
    length = math.hypot(across, down)
    middle = ((top[0] + bottom[0]) / 2, (top[1] + bottom[1]) / 2)
    for half, colour, radii in ((8, BLADE, (9, 26)), (3, (255, 255, 255), (2,))):
        side = (down / length * half, -across / length * half)
        layer = Image.new("RGB", canvas.size)
        ImageDraw.Draw(layer).polygon([top, (middle[0] + side[0], middle[1] + side[1]), bottom,
                                       (middle[0] - side[0], middle[1] - side[1])], fill=colour)
        _shine(canvas, layer, *radii)


def _write(draw, position: tuple, text: str, fill, font, anchor: str = "mm") -> None:
    draw.text(position, text, fill, font, anchor=anchor, stroke_width=2, stroke_fill=(8, 9, 15))


def _title(draw, name: str, x: float, bottom: float, room: float, size: int, anchor: str) -> None:
    """A name in capitals on one line, or on two when that keeps the letters bigger."""
    name = re.sub(r"\s*\(.*\)$", "", name).upper() or name
    words = name.split()
    splits = [[name]] + [[" ".join(words[:cut]), " ".join(words[cut:])] for cut in range(1, len(words))]
    limit = lambda lines: size if len(lines) == 1 else size * 0.8
    fits = lambda lines: min(limit(lines), *(size * room / max(1, draw.textlength(line, _font(size))) for line in lines))
    lines = max(splits, key=fits)
    fitted = [_shrink(draw, line, room, int(limit(lines)), 13) for line in lines]
    size = min(font.size for _, font in fitted)
    for text, _ in reversed(fitted):
        bold = max(1, round(size / 32))
        for width, colour in ((bold + 2, (8, 9, 15)), (bold, (255, 255, 255))):
            draw.text((x, bottom - size / 2), text, (255, 255, 255), _font(size), anchor=anchor,
                      stroke_width=width, stroke_fill=colour)
        bottom -= size + 2
