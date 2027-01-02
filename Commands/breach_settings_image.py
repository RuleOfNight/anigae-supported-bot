"""The picture on top of the Breach settings menu: difficulty, phase and who crits or dodges in each round."""
import io
import math

from PIL import Image, ImageDraw

from breach_sim import engine
from Commands.breach_battle_image import WIDTH, _font, _jpeg, _shine

STRIP = 240  # height of the part below the banner
NIGHT, WHITE, GREY, FAINT = (13, 14, 22), (255, 255, 255), (190, 196, 212), (128, 136, 156)
CRIT, DODGE = (255, 150, 60), (90, 210, 255)
DIFFICULTIES = {"easy": (74, 200, 120), "medium": (245, 196, 66), "hard": (255, 138, 52), "impossible": (255, 62, 70)}
PHASES = {"Docile": (120, 170, 255), "Chaos": (190, 110, 255), "Gambit": (255, 200, 90), "Enraged": (255, 90, 60),
          "Collapse": (170, 180, 200)}
SHARP = 4  # symbols are drawn this much larger, for clean edges


def draw_board(settings: dict, banner: bytes | None = None) -> io.BytesIO:
    """The settings of a player, below the banner if there is one."""
    strip = _strip(settings)
    if banner is None:
        return _jpeg(strip)
    top = Image.open(io.BytesIO(banner)).convert("RGB")
    board = Image.new("RGB", (WIDTH, top.height + STRIP), NIGHT)
    board.paste(top, (0, 0))
    board.paste(strip, (0, top.height))
    return _jpeg(board)


def _strip(settings: dict) -> Image.Image:
    canvas = Image.new("RGB", (WIDTH, STRIP), NIGHT)
    draw, luck = ImageDraw.Draw(canvas), settings["luck"]
    colour, phase = DIFFICULTIES[settings["difficulty"]], settings["phase"] or "Auto phase"
    draw.rectangle((0, 0, WIDTH, 4), fill=colour)
    right = _pill(draw, 40, 24, settings["difficulty"].upper(), colour, filled=True)
    _pill(draw, right + 12, 24, phase.upper(), PHASES.get(phase, GREY))

    glow = Image.new("RGB", canvas.size)
    _burst(glow, 694, 47, 11, CRIT)
    _chevrons(glow, 806, 47, 17, DODGE)
    for x, text, fill in ((716, "CRIT", CRIT), (828, "DODGE", DODGE),
                          (940, "REST: NONE" if luck["fixed"] else "REST: RANDOM", GREY)):
        draw.text((x, 47), text, fill, _font(23), anchor="lm")

    start, step = 132, (WIDTH - 30 - 132) / engine.MAX_ROUNDS
    marks = {number: start + step * (number - 0.5) for number in range(1, engine.MAX_ROUNDS + 1)}
    chosen = {number for rounds in luck.values() if isinstance(rounds, list) for number in rounds}
    for number, x in marks.items():
        draw.text((x, 108), str(number), WHITE if number in chosen else FAINT, _font(25), anchor="mm")
    for y, side in ((153, "team"), (203, "boss")):
        draw.text((40, y), side.upper(), WHITE, _font(25), anchor="lm")
        draw.line((marks[1], y, marks[engine.MAX_ROUNDS], y), fill=(52, 56, 72), width=2)
        for number, x in marks.items():
            crit, dodge = number in luck[f"{side}_crit"], number in luck[f"{side}_evade"]
            shift = 11 if crit and dodge else 0  # both can happen in one round: one on attack, one on defence
            if crit:
                _burst(glow, x - shift, y, 14 if shift else 20, CRIT)
            if dodge:
                _chevrons(glow, x + shift, y, 18 if shift else 25, DODGE)
            if not crit and not dodge:
                size = 3 if luck["fixed"] else 5
                draw.ellipse((x - size, y - size, x + size, y + size), fill=(80, 86, 106) if luck["fixed"] else NIGHT,
                             outline=(104, 110, 132), width=2)
    _shine(canvas, glow, 7)
    canvas.paste(glow, mask=glow.convert("L").point(lambda level: min(255, level * 2)))
    return canvas


def _pill(draw, x: float, y: float, text: str, colour: tuple, filled: bool = False) -> float:
    """Return the right edge."""
    right = x + draw.textlength(text, _font(27)) + 36
    draw.rounded_rectangle((x, y, right, y + 46), 23, fill=colour if filled else (18, 20, 30), outline=colour, width=2)
    draw.text(((x + right) / 2, y + 23), text, NIGHT if filled else colour, _font(27), anchor="mm")
    return right


def _stamp(canvas, x: float, y: float, size: float, colour: tuple, paint) -> None:
    """`paint(draw, middle, reach)` draws a symbol in white on a large square."""
    side = int(size * 2)
    mask = Image.new("L", (side * SHARP, side * SHARP))
    paint(ImageDraw.Draw(mask), side * SHARP / 2, side * SHARP / 2)
    mask = mask.resize((side, side), Image.LANCZOS)
    canvas.paste(Image.new("RGB", mask.size, colour), (round(x - side / 2), round(y - side / 2)), mask)


def _burst(canvas, x: float, y: float, size: float, colour: tuple) -> None:
    def paint(draw, middle, reach):
        points = [(reach * (0.9 if point % 2 == 0 else 0.45), math.pi * (point / 8 - 0.5)) for point in range(16)]
        draw.polygon([(middle + far * math.cos(turn), middle + far * math.sin(turn)) for far, turn in points], fill=255)
    _stamp(canvas, x, y, size, colour, paint)


def _chevrons(canvas, x: float, y: float, size: float, colour: tuple) -> None:
    def paint(draw, middle, reach):
        for left in (-0.6, 0.05):
            points = [(left, -0.6), (left + 0.5, 0), (left, 0.6)]
            draw.line([(middle + reach * across, middle + reach * down) for across, down in points], fill=255,
                      width=int(reach * 0.26), joint="curve")
    _stamp(canvas, x, y, size, colour, paint)
