"""The banner styles a player can choose for simulated Breach battles.

Every style is `draw(team, boss, pictures) -> JPEG`, for a team of one to four cards. Slots hold name, element, talent
and label; a missing or broken picture becomes a plain panel in the colour of the card's element.
"""
import asyncio
import io
import math
import random

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageOps

from Commands.breach_battle_image import (
    COLOURS, EMBER, HEIGHT, WIDTH, _font, _jpeg, _open, _plain, _ramp, _shine, _shrink, _sparks, _title,
    draw_banner, draw_blade_banner,
)

SIZE = (WIDTH, HEIGHT)
WHITE, INK = (255, 255, 255), (6, 7, 12)


# --- drawing tools

def _solid(colour: tuple) -> Image.Image:
    return Image.new("RGB", SIZE, colour)


def _arts(slots: list[dict], pictures: list[bytes | None]) -> list[Image.Image]:
    """Card pictures without their frame and the name printed at the bottom."""
    arts = []
    for slot, data in zip(slots, pictures):
        art = _open(data)
        if art is None or min(art.size) < 20:
            arts.append(_plain((850, 1060), _colour(slot)))
            continue
        width, height = art.size
        arts.append(art.crop((int(width * 0.06), int(height * 0.03), int(width * 0.94), int(height * 0.825))))
    return arts


def _colour(slot: dict) -> tuple:
    return COLOURS.get(slot["element"], COLOURS["Null"])


def _fit(art: Image.Image, width: float, height: float, top: float = 0.13) -> Image.Image:
    return ImageOps.fit(art, (max(1, int(width)), max(1, int(height))), Image.LANCZOS, centering=(0.5, top))


def _grade(image: Image.Image, colour: float = 1, contrast: float = 1.1, light: float = 1) -> Image.Image:
    image = ImageEnhance.Contrast(ImageEnhance.Color(image).enhance(colour)).enhance(contrast)
    return ImageEnhance.Brightness(image).enhance(light)


def _tone(image: Image.Image, dark: tuple, middle: tuple, light: tuple) -> Image.Image:
    return ImageOps.colorize(ImageOps.autocontrast(ImageOps.grayscale(image), cutoff=2), dark, light, middle)


def _layer(image: Image.Image, x: float, y: float, background: tuple = (0, 0, 0)) -> Image.Image:
    layer = _solid(background)
    layer.paste(image, (int(x), int(y)))
    return layer


def _polygon(points: list[tuple]) -> Image.Image:
    mask = Image.new("L", (WIDTH * 3, HEIGHT * 3))
    ImageDraw.Draw(mask).polygon([(x * 3, y * 3) for x, y in points], fill=255)
    return mask.resize(SIZE, Image.LANCZOS)


def _scaled(mask: Image.Image, factor: float) -> Image.Image:
    return mask.point(lambda value: int(value * factor))


def _noise(seed: int, cells: int, octaves: int) -> Image.Image:
    """Soft clouds, always the same for one seed."""
    dice, clouds = random.Random(seed), Image.new("L", SIZE, 128)
    for octave in range(octaves):
        across = cells * 2 ** octave
        down = max(2, across * HEIGHT // WIDTH)
        grain = Image.new("L", (across + 3, down + 3))
        grain.putdata([dice.randrange(256) for _ in range(grain.width * grain.height)])
        weight = 0.5 ** octave
        clouds = ImageChops.add(clouds, _scaled(grain.resize(SIZE, Image.BICUBIC), weight), 1, -int(127 * weight))
    return clouds


def _fade_in(canvas, image: Image.Image, x: float, y: float, sides: float, vertical) -> None:
    """Paste with soft sides; `vertical` gives the strength from top (0) to bottom (1)."""
    mask = ImageChops.multiply(_ramp(image.size, lambda at: min(at, 1 - at) * sides), _ramp(image.size, vertical, True))
    canvas.paste(image, (int(x), int(y)), mask)


def _text(draw, position: tuple, text: str, size: int, fill: tuple, room: float, anchor: str = "mm",
          edge: tuple | None = INK, smallest: int = 10) -> None:
    text, font = _shrink(draw, text, room, size, smallest)
    draw.text(position, text, fill, font, anchor=anchor, stroke_width=2 if edge else 0, stroke_fill=edge)


def _spaced(draw, position: tuple, text: str, size: int, fill: tuple, room: float, anchor: str = "m",
            gap: float = 5, edge: tuple = INK) -> None:
    """Capitals set wide apart, like a film title."""
    text = text.upper()
    length = lambda: sum(draw.textlength(letter, _font(size)) + gap for letter in text) - gap
    while length() > room and size > 11:
        size, gap = size - 1, gap * 0.9
    x = position[0] - {"l": 0, "m": length() / 2, "r": length()}[anchor]
    for letter in text:
        draw.text((x, position[1]), letter, fill, _font(size), anchor="lm", stroke_width=2, stroke_fill=edge)
        x += draw.textlength(letter, _font(size)) + gap


def _caption(draw, slot: dict, x: float, bottom: float, room: float, size: int = 24, fill: tuple = WHITE,
             edge: tuple = INK, talent: tuple | None = None) -> None:
    """Name, talent and rarity of a card, centred; `bottom` is the lower edge of the name."""
    _title(draw, slot["name"], x, bottom, room, size, "mm", fill, edge)
    _text(draw, (x, bottom + 15), slot["talent"], 18, talent or _colour(slot), room, edge=edge)
    _text(draw, (x, bottom + 37), slot["label"], 14, tuple(int(part * 0.82) for part in fill), room, edge=edge)


def _boss_corner(draw, boss: dict, size: int, talent: tuple, badge: tuple, edge: tuple, fill: tuple = WHITE) -> None:
    _title(draw, boss["name"], WIDTH - 44, HEIGHT - 52, 450, size, "rm", fill, edge)
    _spaced(draw, (WIDTH - 46, HEIGHT - 30), boss["talent"], 21, talent, 440, "r", 4, edge)
    if badge:
        _spaced(draw, (WIDTH - 44, 34), boss["label"], 18, badge, 440, "r", 6, edge)


# --- styles

def draw_ink(team: list[dict], boss: dict, pictures: list[bytes | None]) -> io.BytesIO:
    """Ink wash on old paper: everyone painted with a dry brush, the boss under a red sun."""
    *arts, boss_art = _arts([*team, boss], pictures)
    dark, red = (26, 20, 22), (176, 30, 26)
    canvas = ImageOps.colorize(_noise(18, 300, 1), (226, 212, 182), (250, 242, 222))
    ImageDraw.Draw(canvas).ellipse((760, 26, 1186, 452), fill=(198, 52, 42))
    wash = lambda art: Image.blend(_tone(art, (16, 14, 18), (112, 102, 98), (248, 240, 222)), art, 0.27)
    canvas.paste(_layer(wash(_fit(boss_art, 560, HEIGHT)), 660, 0, (24, 20, 22)), mask=_brush(690, 34, 470, 430, 3, 18))
    step = 632 / len(team)
    for index, art in enumerate(arts):
        width, top = min(step - 20, 250), 56 + index % 2 * 16
        left = 22 + step * (index + 0.5) - width / 2
        picture = _layer(wash(_fit(art, width + 52, 410)), left - 26, top - 20, (24, 20, 22))
        canvas.paste(picture, mask=_brush(left, top, width, 330, 20 + index, 10))
    draw = ImageDraw.Draw(canvas)
    paper = (240, 230, 206)
    for index, slot in enumerate(team):
        x = 22 + step * (index + 0.5)
        _title(draw, slot["name"], x, 466, step - 12, 23, "mm", dark, paper)
        draw.line((x - 34, 472, x + 34, 474), fill=red, width=3)
        _text(draw, (x, 492), slot["talent"], 18, red, step - 12, edge=paper)
        _text(draw, (x, 516), slot["label"], 15, (90, 78, 70), step - 12, edge=paper)
    _title(draw, boss["name"], WIDTH - 50, HEIGHT - 42, 400, 104, "rm", dark, (246, 236, 214), rim=6)
    _spaced(draw, (WIDTH - 52, HEIGHT - 22), boss["talent"], 21, red, 400, "r", 3, (246, 236, 214))
    draw.rounded_rectangle((690, HEIGHT - 86, 758, HEIGHT - 26), 6, fill=red)
    seal = boss["label"].split("-")
    for index, word in enumerate(seal):
        _text(draw, (724, HEIGHT - 56 + (index - (len(seal) - 1) / 2) * 22), word, 15, (250, 240, 220), 60, edge=None)
    return _jpeg(canvas)


def _brush(x: float, y: float, width: float, height: float, seed: int, lean: float) -> Image.Image:
    """Mask of vertical strokes with ragged ends and a few drops around them."""
    dice, mask, strokes = random.Random(seed), Image.new("L", SIZE), 46
    draw = ImageDraw.Draw(mask)
    for index in range(strokes):
        at = x + width * index / strokes + dice.uniform(-5, 5)
        draw.line((at + lean, y + dice.uniform(-26, 18), at - lean, y + height + dice.uniform(-22, 30)),
                  fill=dice.choice((255, 255, 255, 225, 170)), width=int(dice.uniform(5, width / strokes * 3 + 5)))
    draw.polygon([(x + lean + 14, y + 26), (x + width + lean - 16, y + 26),
                  (x + width - lean - 16, y + height - 30), (x - lean + 14, y + height - 30)], fill=255)
    for _ in range(60):
        at = x + width / 2 + dice.choice((-1, 1)) * (width / 2 + abs(dice.gauss(0, 16)))
        down, size = dice.uniform(y - 14, y + height + 10), abs(dice.gauss(0, 2.4))
        draw.ellipse((at - size, down - size, at + size, down + size), fill=235)
    return mask.filter(ImageFilter.GaussianBlur(1.4))


def draw_glass(team: list[dict], boss: dict, pictures: list[bytes | None]) -> io.BytesIO:
    """Broken glass: cracks run from the point where both sides collide."""
    *arts, boss_art = _arts([*team, boss], pictures)
    canvas = _solid((10, 14, 26))
    hub, dice, count = (690, 262), random.Random(12), len(team)
    picture = _grade(_fit(boss_art, 560, HEIGHT), 1, 1.15)
    rim = [(720, -10), (930, -10), (1210, -10), (1210, 150), (1210, 330), (1210, 550), (980, 550), (770, 550), (640, 550)]
    for index, light in enumerate((1, 1, 1.12, 0.96, 1.1, 0.9, 1, 0.86)):
        shift = (0, 3, -4, 2, -3, 4, 0, -3)[index]
        _shard(canvas, [hub, rim[index], rim[index + 1]], _layer(picture, WIDTH - 560 + shift, 0), light, (255, 190, 170))
    lean = (0, 14, -10, 8)
    tops = [-10, *(730 * index / count - 10 + lean[index] for index in range(1, count)), 720]
    ends = [-10, *(650 * index / count - 10 - lean[index] for index in range(1, count)), 640]
    crack = [300, *((262, 318, 270)[index] for index in range(count - 1)), 262]
    for index, art in enumerate(arts):
        left, right = (tops[index] + ends[index]) / 2, (tops[index + 1] + ends[index + 1]) / 2
        right = min(right, hub[0])
        width = max(tops[index + 1], ends[index + 1]) - min(tops[index], ends[index]) + 16
        layer = _layer(_grade(_fit(art, width, HEIGHT), 1, 1.12), min(tops[index], ends[index]) - 6, 0)
        middle = [(left, crack[index]), (right, crack[index + 1])]
        _shard(canvas, [(tops[index], -10), (tops[index + 1], -10), *middle[::-1]], layer)
        _shard(canvas, [*middle, (ends[index + 1], 550), (ends[index], 550)], ImageChops.offset(layer, 6, 0), 0.86)
    splinters = _solid((0, 0, 0))
    draw = ImageDraw.Draw(splinters)
    for _ in range(70):
        turn, reach, size = dice.uniform(0, 2 * math.pi), dice.uniform(10, 130), dice.uniform(2, 9)
        x, y = hub[0] + reach * math.cos(turn), hub[1] + reach * math.sin(turn)
        corners = (dice.uniform(0, 2), dice.uniform(2, 4), dice.uniform(4, 6))
        draw.polygon([(x + size * math.cos(at), y + size * math.sin(at)) for at in corners], fill=(200, 226, 255))
    draw.ellipse((hub[0] - 9, hub[1] - 9, hub[0] + 9, hub[1] + 9), fill=WHITE)
    _shine(canvas, splinters, 10, 34)
    canvas.paste(_solid((4, 6, 14)), mask=_ramp(SIZE, lambda at: (at - 0.66) * 2.5, True))
    draw = ImageDraw.Draw(canvas)
    for index, slot in enumerate(team):
        room = (ends[index + 1] - ends[index]) - 12
        _caption(draw, slot, (ends[index] + ends[index + 1]) / 2 + 8, HEIGHT - 56, room)
    _boss_corner(draw, boss, 112, (255, 170, 150), (255, 190, 175), INK)
    return _jpeg(canvas)


def _shard(canvas, points: list[tuple], layer: Image.Image, light: float = 1, colour: tuple = (214, 234, 255)) -> None:
    x, y = (sum(axis) / len(points) for axis in zip(*points))
    points = [(x + (a - x) * 0.978, y + (b - y) * 0.978) for a, b in points]
    mask = _polygon(points)
    shadow = ImageChops.offset(mask, 7, 9).filter(ImageFilter.GaussianBlur(7))
    canvas.paste(_solid((0, 0, 0)), mask=_scaled(shadow, 0.7))
    canvas.paste(ImageEnhance.Brightness(layer).enhance(light), mask=mask)
    edges = _solid((0, 0, 0))
    draw = ImageDraw.Draw(edges)
    for index, start in enumerate(points):
        strength = 0.95 if index % 2 else 0.5
        draw.line((*start, *points[(index + 1) % len(points)]), fill=tuple(int(part * strength) for part in colour), width=2)
    _shine(canvas, edges, 4)


def draw_burn(team: list[dict], boss: dict, pictures: list[bytes | None]) -> io.BytesIO:
    """The team printed on old paper that burns away and reveals the boss."""
    *arts, boss_art = _arts([*team, boss], pictures)
    canvas = ImageOps.colorize(_noise(9, 40, 3), (196, 170, 122), (240, 222, 182))
    step = 624 / len(team)
    for index, art in enumerate(arts):
        width = min(step * 1.5, 640)
        face = _fit(art, width, HEIGHT)
        face = Image.blend(_tone(face, (46, 26, 14), (150, 112, 72), (250, 236, 204)), face, 0.22)
        printed = _solid(WHITE)
        _fade_in(printed, face, 14 + step * (index + 0.5) - width / 2, 0, 4.4, lambda at: 1.3 - max(0, at - 0.42) * 2.6)
        canvas = ImageChops.multiply(canvas, printed)
    draw = ImageDraw.Draw(canvas)
    paper = (232, 212, 170)
    for index, slot in enumerate(team):
        x = 14 + step * (index + 0.5)
        _title(draw, slot["name"], x, HEIGHT - 72, step - 12, 23, "mm", (48, 24, 12), paper)
        draw.line((x - 26, HEIGHT - 66, x + 26, HEIGHT - 66), fill=(150, 40, 20), width=2)
        _text(draw, (x, HEIGHT - 46), slot["talent"], 18, (140, 36, 18), step - 12, edge=paper)
        _text(draw, (x, HEIGHT - 20), slot["label"], 14, (100, 70, 44), step - 12, edge=paper)
    behind = _solid((10, 6, 6))
    fade = _ramp((600, HEIGHT), lambda at: 1.3 - max(0, at - 0.45) * 1.9, True)
    behind.paste(_grade(_fit(boss_art, 600, HEIGHT), 1, 1.15), (WIDTH - 600, 0), fade)
    # How far each point has burnt: paper below 119, a glowing edge, then nothing above 128.
    burnt = ImageChops.add(_ramp(SIZE, lambda at: (at - 0.50) / 0.17),
                           _noise(5, 5, 6).point(lambda value: int(128 + (value - 128) * 0.62)), 1, -128)
    burnt = burnt.filter(ImageFilter.GaussianBlur(0.8))
    canvas.paste(_solid((34, 16, 8)), mask=burnt.point(lambda value: max(0, min(235, (value - 70) * 5))))
    canvas.paste(behind, mask=burnt.point(lambda value: max(0, min(255, (value - 128) * 40))))
    fire = _solid((0, 0, 0))
    fire.paste(_solid((255, 96, 20)), mask=burnt.point(lambda value: 255 if 119 < value < 131 else 0))
    fire.paste(_solid((255, 214, 120)), mask=burnt.point(lambda value: 255 if 124 < value < 130 else 0))
    _shine(canvas, fire, 5, 24)
    _sparks(canvas, 170, EMBER, 600, WIDTH, seed=8)
    _boss_corner(ImageDraw.Draw(canvas), boss, 116, (255, 176, 120), (255, 190, 150), (24, 8, 4), (255, 246, 232))
    return _jpeg(canvas)


def draw_rift(team: list[dict], boss: dict, pictures: list[bytes | None]) -> io.BytesIO:
    """The sky tears open and the boss looks through; the team stands below."""
    *arts, boss_art = _arts([*team, boss], pictures)
    canvas = ImageOps.colorize(_noise(31, 4, 5), (4, 4, 14), (46, 24, 86))
    dice, stars = random.Random(6), _solid((0, 0, 0))
    draw = ImageDraw.Draw(stars)
    for _ in range(260):
        x, y, size, light = dice.uniform(0, WIDTH), dice.uniform(0, HEIGHT), dice.choice((0.7, 0.7, 1, 1.6)), dice.randint(90, 240)
        draw.ellipse((x - size, y - size, x + size, y + size), fill=(light, light, 255))
    canvas = ImageChops.screen(canvas, stars)
    upper, lower, parts = [(20, 150)], [], 26
    for index in range(1, parts):
        x, opening = 20 + index * (WIDTH - 40) / parts, math.sin(math.pi * index / parts) ** 0.62
        upper.append((x, 152 - opening * 142 + dice.uniform(-14, 16)))
        lower.append((x, 156 + opening * 162 + dice.uniform(-18, 18)))
    tear = [*upper, (WIDTH - 20, 150), *lower[::-1]]
    mask, halo = _polygon(tear), _solid((0, 0, 0))
    halo.paste(_solid((150, 70, 255)), mask=mask)
    _shine(canvas, halo.filter(ImageFilter.GaussianBlur(10)), 34)
    inside = _solid((10, 4, 22))
    glow = _fit(boss_art, WIDTH // 10, 34, 0.25).resize((WIDTH, 340), Image.BICUBIC).filter(ImageFilter.GaussianBlur(14))
    inside.paste(ImageEnhance.Brightness(glow).enhance(0.6))
    face = _grade(_fit(boss_art, 560, 700, 0), 1, 1.12).crop((0, 50, 560, 390))
    inside.paste(face, (320, -8), _ramp(face.size, lambda at: min(at, 1 - at) * 4))
    canvas.paste(ImageChops.screen(inside, _solid((26, 8, 44))), mask=mask)
    edge = _solid((0, 0, 0))
    draw = ImageDraw.Draw(edge)
    draw.line([*tear, tear[0]], fill=(206, 150, 255), width=4, joint="curve")
    for _ in range(26):
        x, y = dice.choice(tear)
        turn = dice.choice((-1, 1)) * dice.uniform(0.2, 1.2) + (math.pi / 2 if y > 150 else -math.pi / 2)
        for _ in range(dice.randint(2, 5)):
            to = (x + math.cos(turn) * dice.uniform(8, 26), y + math.sin(turn) * dice.uniform(8, 26))
            draw.line((x, y, *to), fill=(170, 100, 255), width=2)
            (x, y), turn = to, turn + dice.uniform(-0.8, 0.8)
    _shine(canvas, edge, 4, 16)
    step = WIDTH / max(2, len(team))  # a lone card stands left of the boss's face
    for index, art in enumerate(arts):
        width = min(step * 1.1, 420)
        _fade_in(canvas, _grade(_fit(art, width, 300, 0.06), 0.95, 1.12), step * (index + 0.5) - width / 2, 240, 3.6,
                 lambda at: min(at * 3.4, 1.2 - max(0, at - 0.5) * 2.5))
    draw = ImageDraw.Draw(canvas)
    for index, slot in enumerate(team):
        _caption(draw, slot, step * (index + 0.5), HEIGHT - 58, min(step - 30, 320), 27)
    violet, deep = (226, 190, 255), (34, 10, 68)
    _title(draw, boss["name"], 990, 172, 290, 96, "mm", WHITE, deep)
    _spaced(draw, (990, 192), boss["talent"], 19, violet, 280, gap=3, edge=deep)
    _spaced(draw, (208, 150), boss["label"], 19, violet, 250, edge=deep)
    return _jpeg(canvas)


def draw_lake(team: list[dict], boss: dict, pictures: list[bytes | None]) -> io.BytesIO:
    """Everyone stands over still water at dusk, the boss in the middle."""
    *arts, boss_art = _arts([*team, boss], pictures)
    shore, deep = 372, (8, 18, 36)
    canvas = ImageOps.colorize(_ramp(SIZE, lambda at: at / 0.68, True), (12, 20, 38), (150, 150, 160), (56, 76, 106))
    half = (len(team) + 1) // 2
    centres = [step * (index + 0.5) + left + 10 for left, count in ((0, half), (830, len(team) - half)) if count
               for step in [350 / count] for index in range(count)]
    rooms = [350 / count for count in (half, len(team) - half) for _ in range(count)]
    for art, x, room in sorted(zip(arts, centres, rooms), key=lambda item: -abs(item[1] - WIDTH / 2)):
        width = min(room * 1.35, 380)
        _fade_in(canvas, _grade(_fit(art, width, shore + 30, 0.08), 0.8, 1.08, 0.95), x - width / 2, 0, 4,
                 lambda at: 1.3 - max(0, at - 0.55) * 2.3)
    _fade_in(canvas, _grade(_fit(boss_art, 520, shore + 60, 0.02), 0.9, 1.12), WIDTH / 2 - 260, -10, 3.8,
             lambda at: 1.5 - max(0, at - 0.6) * 2.6)
    mist = _noise(3, 3, 4).point(lambda value: max(0, min(255, int((value - 90) * 1.1))))
    band = _ramp(SIZE, lambda at: 0.5 - abs(at - shore / HEIGHT) * 3.6, True)
    canvas.paste(_solid((176, 190, 206)), mask=ImageChops.multiply(mist, band))

    depth = HEIGHT - shore
    mirror = canvas.crop((0, 0, WIDTH, shore)).transpose(Image.FLIP_TOP_BOTTOM).resize((WIDTH, int(shore * 0.8)))
    mirror = ImageEnhance.Brightness(mirror.crop((0, 0, WIDTH, depth)).filter(ImageFilter.GaussianBlur(1.4))).enhance(0.62)
    dice, wave = random.Random(4), 0.0
    for y in range(depth):
        wave += 0.55 / (1 + y * 0.012)
        shift = (1 + y * 0.085) * math.sin(wave * 1.7) + dice.uniform(-0.8, 0.8) * (1 + y * 0.02)
        canvas.paste(ImageChops.offset(mirror.crop((0, y, WIDTH, y + 1)), int(shift), 0), (0, shore + y))
    canvas.paste(_solid(deep), mask=_ramp(SIZE, lambda at: (at - shore / HEIGHT) * 2.3, True))
    glints = _solid((0, 0, 0))
    draw = ImageDraw.Draw(glints)
    for _ in range(90):
        y, x = shore + abs(dice.gauss(0, 60)), dice.gauss(WIDTH / 2, 230)
        reach = dice.uniform(6, 46) * (1 + (y - shore) / 90)
        draw.line((x - reach, y, x + reach, y), fill=(90, 104, 120))
    draw.line((0, shore, WIDTH, shore), fill=(120, 136, 150))
    _shine(canvas, glints, 3)
    draw = ImageDraw.Draw(canvas)
    for slot, x, room in zip(team, centres, rooms):
        _caption(draw, slot, x, HEIGHT - 60, room - 10, edge=deep)
    pale = (222, 232, 244)
    _title(draw, boss["name"], WIDTH / 2, HEIGHT - 54, 440, 86, "mm", WHITE, deep)
    _spaced(draw, (WIDTH / 2, HEIGHT - 36), boss["talent"], 21, pale, 420, edge=deep)
    _spaced(draw, (WIDTH / 2, HEIGHT - 13), boss["label"], 13, pale, 420, edge=deep)
    return _jpeg(canvas)


def draw_stare(team: list[dict], boss: dict, pictures: list[bytes | None]) -> io.BytesIO:
    """Anime cut-in: close-ups in slanted bands, the boss across the middle."""
    *arts, boss_art = _arts([*team, boss], pictures)
    canvas, dice = _solid((8, 8, 12)), random.Random(9)
    rows = [row for row in (range((len(team) + 1) // 2), range((len(team) + 1) // 2, len(team))) if row]
    extra = 0 if len(rows) == 2 else 70  # one row leaves its space to the others
    slope = lambda x: 58 * (1 - x / WIDTH)  # every band climbs to the right
    bands = [(-80, 118 + extra), (132 + extra, 352 if len(rows) == 2 else HEIGHT + 20), (366, HEIGHT + 80)]
    layout = []
    for band, row in zip((bands[0], bands[2]), rows):
        for place, index in enumerate(row):
            left, right = WIDTH * place / len(row), WIDTH * (place + 1) / len(row)
            layout.append((band, team[index], arts[index], left, right))
    middle = (bands[1], boss, boss_art, 0, WIDTH)
    for (top, bottom), slot, art, left, right in [*layout, middle]:
        is_boss = slot is boss
        colour = (255, 40, 40) if is_boss else _colour(slot)
        lean = lambda x: -8 if 0 < x < WIDTH else 0
        area = [(left - lean(left) + 5 * (left > 0), top + slope(left)), (right - lean(right) - 5 * (right < WIDTH), top + slope(right)),
                (right + lean(right) - 5 * (right < WIDTH), bottom + slope(right)), (left + lean(left) + 5 * (left > 0), bottom + slope(left))]
        layer = _solid(tuple(part // 5 for part in colour))
        draw = ImageDraw.Draw(layer)
        for _ in range(70):
            x, y, reach, light = dice.uniform(left, right), dice.uniform(top, bottom + 60), dice.uniform(60, 340), dice.uniform(0.3, 1)
            draw.line((x, y, x + reach, y - reach * 0.05), fill=tuple(int(part * light) for part in colour), width=dice.choice((1, 1, 2, 4)))
        x = (left + right) / 2 + (0 if is_boss else 30 if left == 0 else -40)
        first, last = max(0, top + slope(x) - 18), min(HEIGHT, bottom + slope(x) + 18)
        face = _grade(_fit(art, 560 if is_boss else 330, last - first, 0.12 if is_boss else 0.08), 1.05, 1.15)
        layer.paste(face, (int(x - face.width / 2), int(first)), _ramp(face.size, lambda at: min(at, 1 - at) * 4.5))
        canvas.paste(layer, mask=_polygon(area))
    draw = ImageDraw.Draw(canvas)
    for (top, bottom), slot, _, left, right in layout:
        on_right = left > 0
        x, anchor = (WIDTH - 24, "rm") if on_right else (24, "lm")
        base = min(HEIGHT - 58, bottom + slope(x) - 62)
        _title(draw, slot["name"], x, base, 220, 27, anchor)
        _text(draw, (x, base + 16), slot["talent"], 19, _colour(slot), 220, anchor)
        _text(draw, (x, base + 38), slot["label"], 14, (214, 218, 228), 220, anchor)
    centre = (bands[1][0] + min(bands[1][1], HEIGHT - 60)) / 2 + 29
    _title(draw, boss["name"], 30, centre + 70, 300, 116, "lm", WHITE, (60, 0, 0))
    _spaced(draw, (WIDTH - 30, centre - 30), boss["label"], 20, (255, 150, 140), 280, "r", 4, (40, 0, 0))
    _spaced(draw, (WIDTH - 30, centre + 4), boss["talent"], 22, WHITE, 280, "r", 3, (40, 0, 0))
    return _jpeg(canvas)


def draw_board(team: list[dict], boss: dict, pictures: list[bytes | None]) -> io.BytesIO:
    """A detective's board: photos of the team, tied to the boss with red string."""
    *arts, boss_art = _arts([*team, boss], pictures)
    canvas = ImageOps.colorize(_noise(4, 120, 2), (128, 90, 58), (160, 116, 76))
    canvas = ImageChops.multiply(canvas, ImageOps.colorize(_noise(8, 5, 3), (150, 150, 150), WHITE))
    width, height = (204, 250) if len(team) > 2 else (270, 330)
    places = {1: [(330, 280, 4)], 2: [(170, 220, 5), (500, 330, -4)], 3: [(120, 146, 5), (372, 136, -4), (250, 400, -5)],
              4: [(120, 146, 5), (362, 136, -4), (240, 400, -5), (500, 392, 4)]}[len(team)]
    pins = [(x + turn, y - height / 2 + 11) for x, y, turn in places]
    target = (738, 42)
    _strings(canvas, [(pin, target) for pin in pins] + list(zip(pins[::2], pins[1::2])))
    _pin(canvas, _note(["CLAN", "BREACH"], 110, 78), 626, 72, 6)
    for slot, art, (x, y, turn) in zip(team, arts, places):
        _pin(canvas, _photo(art, slot, width, height), x, y, turn)
    _pin(canvas, _photo(boss_art, boss, 392, 494), 910, 272, 2.5)
    for index, (slot, (x, y, _)) in enumerate(zip(team, places)):
        side = -1 if index % 2 == 0 else 1
        _pin(canvas, _note([slot["label"]], 90, 30), max(46, x + side * (width / 2 - 16)), max(32, y - height / 2 + 23), side * 11)

    stamp, red = Image.new("RGBA", (560, 130)), (196, 20, 24, 225)
    draw = ImageDraw.Draw(stamp)
    draw.rounded_rectangle((6, 6, 554, 124), 14, outline=red, width=9)
    draw.text((280, 65), boss["label"], red, _font(68), anchor="mm", stroke_width=2, stroke_fill=red)
    stamp = stamp.rotate(14, Image.BICUBIC, expand=True)
    stamp = stamp.resize((330, 330 * stamp.height // stamp.width), Image.LANCZOS)
    canvas.paste(stamp, (720, 320), stamp)

    draw = ImageDraw.Draw(canvas)
    for x, y in [*pins, target]:
        draw.ellipse((x - 9, y - 9, x + 9, y + 9), fill=(150, 14, 18))
        draw.ellipse((x - 8, y - 9, x + 6, y + 5), fill=(226, 44, 46))
        draw.ellipse((x - 5, y - 7, x - 1, y - 3), fill=(255, 190, 186))
    lamp = Image.radial_gradient("L").resize((1700, 1100)).crop((250, 200, 250 + WIDTH, 200 + HEIGHT))
    return _jpeg(ImageChops.multiply(canvas, ImageOps.colorize(lamp, (255, 246, 226), (70, 52, 50))))


def _strings(canvas, ends: list[tuple]) -> None:
    """Red thread between pins. It runs behind the photos, so it never crosses a name."""
    shadow, thread = Image.new("L", SIZE), Image.new("L", (WIDTH * 2, HEIGHT * 2))
    for (x0, y0), (x1, y1) in ends:
        ImageDraw.Draw(shadow).line((x0 + 3, y0 + 6, x1 + 3, y1 + 6), fill=130, width=4)
        ImageDraw.Draw(thread).line((x0 * 2, y0 * 2, x1 * 2, y1 * 2), fill=255, width=5)
    canvas.paste(_solid((20, 6, 0)), mask=shadow.filter(ImageFilter.GaussianBlur(2)))
    canvas.paste(_solid((206, 24, 28)), mask=thread.resize(SIZE, Image.LANCZOS))


def _photo(art: Image.Image, slot: dict, width: int, height: int) -> Image.Image:
    """Instant photo at twice its final size, for smooth turning."""
    big, border = width > 300, 18
    foot, width, height = 168 if big else 124, width * 2, height * 2
    photo = Image.new("RGBA", (width, height), (244, 240, 230, 255))
    face = _grade(_fit(art, width - 2 * border, height - border - foot, 0.08), 0.8, 1.05)
    photo.paste(ImageChops.screen(face, Image.new("RGB", face.size, (16, 12, 4))), (border, border))
    draw, ink = ImageDraw.Draw(photo), (30, 28, 34)
    text, font = _shrink(draw, slot["name"].split(" (")[0], width - 44, 80 if big else 44, 22)
    draw.text((width / 2, height - foot + (64 if big else 48)), text, ink, font, anchor="mm", stroke_width=2, stroke_fill=ink)
    _text(draw, (width / 2, height - foot + (132 if big else 92)), slot["talent"], 36 if big else 30, (176, 30, 26),
          width - 24, edge=None, smallest=20)
    return photo


def _note(lines: list[str], width: int, height: int) -> Image.Image:
    note = Image.new("RGBA", (width * 2, height * 2), (252, 230, 140, 255))
    draw = ImageDraw.Draw(note)
    for index, line in enumerate(lines):
        _text(draw, (width, height + (index - (len(lines) - 1) / 2) * 36), line, 28, (40, 34, 40), width * 2 - 16, edge=None)
    return note


def _pin(canvas, sheet: Image.Image, x: float, y: float, turn: float) -> None:
    """Put a double-size sheet on the board, turned around its centre, with a shadow."""
    sheet = sheet.rotate(turn, Image.BICUBIC, expand=True)
    sheet = sheet.resize((sheet.width // 2, sheet.height // 2), Image.LANCZOS)
    corner = (int(x - sheet.width / 2), int(y - sheet.height / 2))
    mask = Image.new("L", SIZE)
    mask.paste(sheet.getchannel("A"), corner)
    canvas.paste(_solid((20, 8, 2)), mask=_scaled(ImageChops.offset(mask, 6, 9).filter(ImageFilter.GaussianBlur(7)), 0.6))
    canvas.paste(sheet.convert("RGB"), corner, sheet.getchannel("A"))


# --- choosing

STYLES = {  # key saved in the database: name shown, how it is drawn
    "panels": ("Khung nghiêng", draw_banner),
    "blade": ("Vết chém", draw_blade_banner),
    "ink": ("Tranh mực", draw_ink),
    "glass": ("Kính vỡ", draw_glass),
    "burn": ("Giấy cháy", draw_burn),
    "rift": ("Vết nứt không gian", draw_rift),
    "lake": ("Mặt hồ", draw_lake),
    "stare": ("Đối mắt", draw_stare),
    "board": ("Bảng điều tra", draw_board),
}
DEFAULT, ANY = "default", "any"
RANDOM = {DEFAULT: ("panels", "blade"), ANY: tuple(STYLES)}  # settings that draw one of several styles


async def build_banner(slots: list[dict], pictures: list[bytes | None], setting: str = DEFAULT) -> io.BytesIO:
    """Slots are the team, then the boss. `setting` is a style, or a key of RANDOM."""
    style = setting if setting in STYLES else random.choice(RANDOM.get(setting, RANDOM[DEFAULT]))
    return await asyncio.to_thread(STYLES[style][1], slots[:-1], slots[-1], pictures)
