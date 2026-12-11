"""
Charts the app draws from numbers (free, and exact): bars, columns, a line, a pie or a ring; on the app's dark or
light surface, or as a card over a colour or a picture; as a picture, or as a clip in which the chart builds up and
then holds. A scene keeps its chart in script.json and shows it as its visual or as one of its shots (use_chart).
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageOps

from . import common, config

CHART_KINDS = ("bar", "column", "line", "pie", "donut")
CHART_NAMES = {"bar": "Bars", "column": "Columns", "line": "Line", "pie": "Pie", "donut": "Ring"}
CHART_THEMES = ("dark", "light")
CHART_ITEMS = (2, 8)            # how many values a chart has
CHART_BUILD = (0.5, 6.0)        # seconds a chart may take to build up
CHART_REST = 0.4                # seconds before it starts: the scene's transition is over by then
CHART_HOLD = 60.0               # a scene's clip stays on the whole chart this long, so no scene sees it start again
CHART_SAMPLES = 2               # marks are drawn this many times larger, then shrunk: smooth edges
CHART_DIR = "charts"            # in a video's folder: the pictures kept for charts' backgrounds
CHART_SIDE = 1920               # the longer side, in pixels, of a picture kept for a background
CHART_KEPT = "charts"           # in a video's editor folder: the charts made for its edit, to open them again
CHART_CLIP = (2.0, 60.0)        # seconds a chart's clip made for the Editor may be long
CHART_CLIP_SECONDS = 8.0        # and how long it is unless another length is chosen
YOUR_CHART = "MyVideoGen chart"
CHART_COLOUR = re.compile(r"#[0-9a-fA-F]{6}")
CHART_PICTURE = re.compile(r"bg_[0-9a-f]{12}\.jpg")
# The two looks. Each series order passes the palette checks for colour-blind readers on its surface; text is
# never in a series colour. "dim" is laid over a background picture so that the card on it stays readable.
CHART_LOOKS = {
    "dark": {"surface": "#1a1a19", "ink": "#f0efec", "ink2": "#c3c2b7", "axis": "#383835", "grid": "#2b2b29",
             "dim": (0, 0, 0, 120),
             "series": ("#3987e5", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263")},
    "light": {"surface": "#ffffff", "ink": "#191919", "ink2": "#666666", "axis": "#c2c2c2", "grid": "#e7e7e7",
              "dim": (255, 255, 255, 130),
              "series": ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647")},
}


def clean_chart(c) -> dict | None:
    """A chart as it is kept: a title, a unit and 2 to 8 items (a label and a number of 0 or more), and only what
    was chosen of its kind ("type"; bars when absent), its look ("theme"), whether it builds up ("animate") and in
    how many seconds, and its background (a colour, or a picture kept in the video's charts folder). What was not
    chosen follows Settings. None when fewer than two items can be used."""
    if not isinstance(c, dict):
        return None
    items = []
    for it in c.get("items") or []:
        try:
            value = float(it.get("value"))
        except (TypeError, ValueError, AttributeError):
            continue
        label = " ".join(str(it.get("label") or "").split())[:24]
        if label and math.isfinite(value) and value >= 0:
            items.append({"label": label, "value": value})
    if len(items) < CHART_ITEMS[0]:
        return None
    out = {"title": " ".join(str(c.get("title") or "").split())[:60], "unit": str(c.get("unit") or "").strip()[:12],
           "items": items[:CHART_ITEMS[1]]}
    if isinstance(c.get("type"), str) and c["type"] in CHART_KINDS and c["type"] != "bar":
        out["type"] = c["type"]
    if isinstance(c.get("theme"), str) and c["theme"] in CHART_THEMES:
        out["theme"] = c["theme"]
    if isinstance(c.get("animate"), bool):
        out["animate"] = c["animate"]
    seconds = c.get("seconds")
    if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and math.isfinite(seconds) and seconds > 0:
        out["seconds"] = round(min(CHART_BUILD[1], max(CHART_BUILD[0], float(seconds))), 1)
    background = c.get("background") if isinstance(c.get("background"), str) else ""
    if CHART_COLOUR.fullmatch(background.strip()):
        out["background"] = background.strip().lower()
    elif CHART_PICTURE.fullmatch(background.strip()):
        out["background"] = background.strip()
    return out


def chart_kind(chart: dict) -> str:
    return chart["type"] if chart.get("type") in CHART_KINDS else "bar"


def chart_theme(chart: dict) -> str:
    return chart["theme"] if chart.get("theme") in CHART_THEMES else config.CHART_THEME


def chart_moves(chart: dict) -> bool:
    """Whether a chart builds up: as it says, else as Settings say (CHART_ANIMATE)."""
    return chart["animate"] if isinstance(chart.get("animate"), bool) else config.CHART_ANIMATE


def chart_seconds(chart: dict) -> float:
    seconds = chart.get("seconds") or config.CHART_SECONDS
    return min(CHART_BUILD[1], max(CHART_BUILD[0], float(seconds)))


def chart_words(chart: dict) -> str:
    """A chart in a few words, for a log line or the Assistant: its kind, how many values, what is behind it."""
    kind, n = chart_kind(chart), len(chart.get("items") or [])
    what = {"bar": f"{n} bars", "column": f"{n} columns", "line": f"a line through {n} points",
            "pie": f"a pie of {n} parts", "donut": f"a ring of {n} parts"}[kind]
    background = chart.get("background") or ""
    behind = f", on {background}" if background.startswith("#") else ", over a picture" if background else ""
    return what + behind + (f", building up in {chart_seconds(chart):g} s" if chart_moves(chart) else ", still")


def compact_number(v: float) -> str:
    """1,284 / 12.9K / 4.2M: in full below ten thousand, compact above."""
    for start, unit, suffix in ((1e12, 1e12, "T"), (1e9, 1e9, "B"), (1e6, 1e6, "M"), (1e4, 1e3, "K")):
        if abs(v) >= start:
            return f"{v / unit:.1f}".rstrip("0").rstrip(".") + suffix
    return f"{v:,.2f}".rstrip("0").rstrip(".") if v != int(v) else f"{int(v):,}"


def chart_ticks(low: float, high: float, about: int = 5) -> list[float]:
    """Round numbers that span low to high: about five steps of 1, 2 or 5 times a power of ten."""
    if high <= low:
        high = low + 1
    raw = (high - low) / about
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 5, 10) if m * mag >= raw * 0.999)
    v, ticks = math.floor(low / step + 1e-9) * step, []
    while not ticks or ticks[-1] < high - step * 1e-6:
        ticks.append(round(v, 10))
        v += step
    return ticks


_CHART_FONTS: dict = {}


def chart_font(px: float):
    from . import render
    key = (max(8, int(px)), config.THUMB_FONT)
    if key not in _CHART_FONTS:
        _CHART_FONTS[key] = render.load_font(key[0])
    return _CHART_FONTS[key]


def _chart_fit(d, text: str, px: float, room: float, low: float):
    """A text in the largest size from px down to low that fits in room pixels; cut with an ellipsis when even the
    smallest does not. Returns (font, text)."""
    px, low = int(px), max(8, int(low))
    while px > low and d.textlength(text, font=chart_font(px)) > room:
        px -= 2
    font = chart_font(px)
    if d.textlength(text, font=font) > room:
        while len(text) > 1 and d.textlength(text.rstrip() + "…", font=font) > room:
            text = text[:-1]
        text = text.rstrip() + "…"
    return font, text


def _chart_fit_lines(d, text: str, px: float, room: float, low: float):
    """As _chart_fit, for a label under a column or a point: when it does not fit on one line at a readable size, it
    is broken in two at the space that leaves the shorter longest line."""
    font, fitted = _chart_fit(d, text, px, room, max(low, px * 0.72))
    if fitted == text or " " not in text:
        return _chart_fit(d, text, px, room, low) if fitted != text else (font, text)
    words = text.split(" ")
    best = None
    for k in range(1, len(words)):
        a, b = " ".join(words[:k]), " ".join(words[k:])
        wide = max(d.textlength(a, font=chart_font(px)), d.textlength(b, font=chart_font(px)))
        if best is None or wide < best[0]:
            best = (wide, a, b)
    longest = best[1] if len(best[1]) >= len(best[2]) else best[2]
    font = _chart_fit(d, longest, px, room, low)[0]
    return font, "\n".join(_chart_fit(d, part, font.size, room, font.size)[1] for part in best[1:])


def _chart_fit_row(d, texts: list, px: float, room: float, low: float) -> list:
    """The labels along one axis, each fitted as _chart_fit_lines does, then all in the size the longest needs: one
    row of labels is in one size. Returns a (font, text) for each."""
    fits = [_chart_fit_lines(d, t, px, room, low) for t in texts]
    size = min(getattr(f, "size", int(px)) for f, _ in fits)
    return [fit if getattr(fit[0], "size", size) <= size else _chart_fit_lines(d, t, size, room, low)
            for t, fit in zip(texts, fits)]


def _chart_ink(colour: tuple, a: float) -> tuple:
    """A colour as it fades in (drawn on a frame opened for blending)."""
    return (*colour, round(255 * min(1.0, max(0.0, a))))


def _chart_ease(x: float) -> float:   # fast, then settling
    x = min(1.0, max(0.0, x))
    return 1 - (1 - x) ** 3


def _chart_glide(x: float) -> float:   # gently in and out
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def _chart_turn(t: float, k: int, n: int, span: float = 0.55) -> float:
    """How far mark k of n has grown at moment t: one after another, the last one done at 1."""
    return _chart_ease(t if n <= 1 else (t - (1 - span) * k / (n - 1)) / span)


def _chart_count(value: float, e: float) -> float:
    """The number shown while a mark grows: whole while the value is whole, else with the value's decimals."""
    if e >= 1:
        return value
    if float(value).is_integer():
        return float(round(value * e))
    return round(value * e, min(2, len(f"{value:.2f}".rstrip("0").split(".")[-1])))


def chart_picture_path(project: Path | None, name: str) -> Path | None:
    """The file of a picture kept for a chart's background, or None when it is not there."""
    if not project or not CHART_PICTURE.fullmatch(name or ""):
        return None
    path = Path(project) / CHART_DIR / name
    return path if path.is_file() else None


def keep_chart_picture(project: Path, src: Path) -> str:
    """Keep a picture (or the first moment of a clip) for charts' backgrounds: charts/bg_<its content>.jpg, at most
    CHART_SIDE pixels on its longer side. Returns the name a chart's "background" takes."""
    src = Path(src)
    with tempfile.TemporaryDirectory() as tmp:
        if src.suffix.lower() in (".mp4", ".mov", ".webm", ".mkv", ".ogv"):
            frame = Path(tmp) / "frame.png"
            for seek in (["-ss", "0.5"], []):   # (a clip shorter than half a second has no frame there)
                if not frame.exists():
                    common.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *seek, "-i", str(src),
                                "-frames:v", "1", str(frame)])
            src = frame
        try:
            with Image.open(src) as im:
                im = ImageOps.exif_transpose(im)
                if im.mode in ("RGBA", "LA", "P"):
                    im = im.convert("RGBA")
                    im = Image.alpha_composite(Image.new("RGBA", im.size, (255, 255, 255, 255)), im)
                im = im.convert("RGB")
                im.thumbnail((CHART_SIDE, CHART_SIDE), Image.LANCZOS)
        except (OSError, ValueError, SyntaxError) as e:
            raise ValueError(f"That file cannot be read as a picture ({str(e)[:120]})") from None
    data = io.BytesIO()
    im.save(data, "JPEG", quality=88)
    name = f"bg_{hashlib.sha1(data.getvalue()).hexdigest()[:12]}.jpg"
    folder = Path(project) / CHART_DIR
    folder.mkdir(exist_ok=True)
    if not (folder / name).exists():
        (folder / name).write_bytes(data.getvalue())
    return name


def chart_base(chart: dict, size: tuple[int, int], project: Path | None = None):
    """What every moment of a chart starts from: its surface, or its background (a colour, or a picture filling the
    frame, softened and dimmed) with a card in the surface's colour on it. Returns the picture (RGB), the box the
    chart is laid out in (left, top, right, bottom) and the look's colours. The bottom of the frame is left free:
    captions appear there."""
    w, h = size
    s = math.sqrt(w * h / (1920 * 1080))
    raw = CHART_LOOKS[chart_theme(chart)]
    look = {k: ImageColor.getrgb(v)[:3] for k, v in raw.items() if isinstance(v, str)}
    look["series"] = [ImageColor.getrgb(c)[:3] for c in raw["series"]]
    background = chart.get("background") or ""
    picture = chart_picture_path(project, background)
    if background and not picture and not CHART_COLOUR.fullmatch(background):
        common.log(f"  The chart's background picture {background} is not in the video's {CHART_DIR} folder; drawn without it")
    if picture:
        with Image.open(picture) as im:
            back = ImageOps.fit(im.convert("RGB"), size, Image.LANCZOS)
        back = back.filter(ImageFilter.GaussianBlur(5 * s)).convert("RGBA")
        back = Image.alpha_composite(back, Image.new("RGBA", size, raw["dim"]))
    elif CHART_COLOUR.fullmatch(background):
        back = Image.new("RGBA", size, (*ImageColor.getrgb(background)[:3], 255))
    else:
        img = Image.new("RGB", size, look["surface"])
        return img, (int(120 * s), int(100 * s), w - int(120 * s), h - int(180 * s)), look
    m = int(56 * s)
    card = (m, m, w - m, h - int(170 * s))
    S = CHART_SAMPLES
    mask = Image.new("L", (w * S, h * S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([card[0] * S, card[1] * S, card[2] * S, card[3] * S], radius=int(36 * s) * S,
                                           fill=232 if picture else 255)
    back.paste(Image.new("RGBA", size, (*look["surface"], 255)), (0, 0), mask.reduce(S))
    return back.convert("RGB"), (card[0] + int(64 * s), card[1] + int(52 * s), card[2] - int(64 * s), card[3] - int(44 * s)), look


def _chart_layer(box: tuple) -> tuple:
    S = CHART_SAMPLES
    layer = Image.new("RGBA", (max(1, box[2] - box[0]) * S, max(1, box[3] - box[1]) * S), (0, 0, 0, 0))
    return layer, ImageDraw.Draw(layer)


def _chart_lay(frame: Image.Image, layer: Image.Image, box: tuple) -> None:
    small = layer.reduce(CHART_SAMPLES)
    frame.paste(small, (box[0], box[1]), small)


def chart_painter(chart: dict, size: tuple[int, int] = (1920, 1080), project: Path | None = None):
    """What draws a checked chart: returns paint(t), its picture (RGB, `size` pixels) at moment t of its build (0:
    the title, the labels and the axes, nothing of the values yet; 1: whole). What does not change is drawn once."""
    w, h = size
    s = math.sqrt(w * h / (1920 * 1080))
    S = CHART_SAMPLES
    base, (x0, y0, x1, y1), look = chart_base(chart, size, project)
    d = ImageDraw.Draw(base)
    items = chart["items"]
    n, values, unit = len(items), [it["value"] for it in items], chart.get("unit") or ""
    suffix = f" {unit}" if unit and len(unit) <= 4 else ""
    kind = chart_kind(chart)
    if kind in ("pie", "donut") and sum(values) <= 0:
        kind = "bar"   # (nothing to share out)
    top = y0
    if chart.get("title"):
        font, text = _chart_fit(d, chart["title"], 64 * s, x1 - x0, 36 * s)
        d.text((x0, y0), text, font=font, fill=look["ink"])
        top = y0 + int(84 * s)
    if unit:
        d.text((x0, top), f"in {unit}", font=chart_font(40 * s), fill=look["ink2"])
        top += int(60 * s)
    if top > y0:
        top += int(56 * s)
    hair = max(1, int(2 * s))
    peak = max(values) or 1

    def value_text(v: float, e: float = 1.0) -> str:
        return compact_number(_chart_count(v, e)) + suffix

    def bars():
        stacked = w < h   # an upright frame: each label lies over its bar, and the bars get the frame's width
        font = chart_font(40 * s)
        slot = (y1 - top) / n
        if stacked:
            labels = [_chart_fit(d, it["label"], 40 * s, x1 - x0, 26 * s) for it in items]
            bx, lift = x0, int(32 * s)   # (the bar sits lower by half of what its label takes)
            full = max(40 * s, x1 - bx - max(d.textlength(value_text(v), font=font) for v in values) - int(48 * s))
        else:
            labels = [_chart_fit(d, it["label"], 40 * s, (x1 - x0) * 0.38, 26 * s) for it in items]
            bx, lift = x0 + int(max(d.textlength(t, font=f) for f, t in labels)) + int(40 * s), 0
            full = max(40 * s, x1 - int(260 * s) - bx)
            d.line([(bx, top - int(10 * s)), (bx, y1)], fill=look["axis"], width=hair)
        thick, radius = int(min(72 * s, (slot - 2 * lift) * 0.55)), max(4, int(12 * s))
        for k, (f, t) in enumerate(labels):
            if stacked:
                d.text((bx, top + slot * k + slot / 2 + lift - thick / 2 - int(18 * s)), t, font=f, fill=look["ink2"], anchor="ls")
            else:
                d.text((bx - int(24 * s), top + slot * k + slot / 2), t, font=f, fill=look["ink2"], anchor="rm")
        box = (bx, int(top), int(x1), int(y1))

        def paint(frame, t):
            layer, ld = _chart_layer(box)
            fd = ImageDraw.Draw(frame, "RGBA")
            for k, v in enumerate(values):
                e = _chart_turn(t, k, n)
                if e <= 0:
                    continue
                cy = slot * k + slot / 2 + lift
                length = max(radius * 2, full * v / peak) * e
                ya, yb = int((cy - thick / 2) * S), int((cy + thick / 2) * S)
                r = min(int(min(radius, length / 2) * S), (yb - ya) // 2)
                ld.rounded_rectangle([0, ya, max(1, int(length * S)), yb], radius=r, fill=(*look["series"][0], 255))
                ld.rectangle([0, ya, r, yb], fill=(*look["series"][0], 255))   # square at the baseline, rounded at the data end
                fd.text((bx + length + int(20 * s), top + cy), value_text(v, e), font=font, anchor="lm",
                        fill=_chart_ink(look["ink"], e * 3))
            _chart_lay(frame, layer, box)
        return paint

    def columns():
        slot = (x1 - x0) / n
        base_y, head = y1 - int(96 * s), int(64 * s)
        thick, radius = int(min(72 * s, slot * 0.55)), max(4, int(12 * s))
        full = max(40 * s, base_y - top - head)
        d.line([(x0, base_y), (x1, base_y)], fill=look["axis"], width=hair)
        for k, (f, t) in enumerate(_chart_fit_row(d, [it["label"] for it in items], 36 * s, slot - 16 * s, 20 * s)):
            d.multiline_text((x0 + slot * (k + 0.5), base_y + int(16 * s)), t, font=f, fill=look["ink2"], anchor="ma",
                             align="center", spacing=int(4 * s))
        box = (int(x0), int(top), int(x1), int(base_y))
        fonts = [_chart_fit(d, value_text(v), 40 * s, slot - 12 * s, 22 * s)[0] for v in values]

        def paint(frame, t):
            layer, ld = _chart_layer(box)
            fd = ImageDraw.Draw(frame, "RGBA")
            bottom = (base_y - box[1]) * S
            for k, v in enumerate(values):
                e = _chart_turn(t, k, n)
                if e <= 0:
                    continue
                cx = slot * (k + 0.5)
                height = max(radius * 2, full * v / peak) * e
                xa, xb = int((cx - thick / 2) * S), int((cx + thick / 2) * S)
                r = min(int(min(radius, height / 2) * S), (xb - xa) // 2)
                ld.rounded_rectangle([xa, bottom - max(1, int(height * S)), xb, bottom], radius=r, fill=(*look["series"][0], 255))
                ld.rectangle([xa, bottom - r, xb, bottom], fill=(*look["series"][0], 255))
                fd.text((x0 + cx, base_y - height - int(14 * s)), value_text(v, e), font=fonts[k], anchor="mb",
                        fill=_chart_ink(look["ink"], e * 3))
            _chart_lay(frame, layer, box)
        return paint

    def line():
        low = 0.0 if min(values) <= 0.6 * max(values) else min(values)
        ticks = chart_ticks(low, max(values))
        lo, hi = ticks[0], ticks[-1]
        tick_font = chart_font(32 * s)
        gutter = int(max(d.textlength(compact_number(v), font=tick_font) for v in ticks)) + int(24 * s)
        px0, px1 = x0 + gutter, x1 - int(70 * s)
        py0, py1 = top + int(56 * s), y1 - int(96 * s)
        for v in ticks:
            y = py1 - (py1 - py0) * (v - lo) / (hi - lo)
            d.line([(px0, y), (x1, y)], fill=look["axis"] if v == lo else look["grid"], width=hair)
            d.text((px0 - int(16 * s), y), compact_number(v), font=tick_font, fill=look["ink2"], anchor="rm")
        font = chart_font(38 * s)
        ends = [d.textlength(value_text(values[k]), font=font) / 2 for k in (0, n - 1)]   # (each number is centred on its point)
        pad = max(int(50 * s), int(ends[0]) + int(14 * s))
        last = max(int(50 * s), int(ends[1]) - int(70 * s) + int(14 * s))
        xs = [px0 + pad + (px1 - px0 - pad - last) * k / (n - 1) for k in range(n)]
        ys = [py1 - (py1 - py0) * (v - lo) / (hi - lo) for v in values]
        room = (xs[1] - xs[0]) - 12 * s
        for k, (f, t) in enumerate(_chart_fit_row(d, [it["label"] for it in items], 34 * s, room, 20 * s)):
            d.multiline_text((xs[k], py1 + int(16 * s)), t, font=f, fill=look["ink2"], anchor="ma", align="center",
                             spacing=int(4 * s))
        # Values are written at the ends and the extremes only; the axis carries the rest
        named = sorted({0, n - 1, max(range(n), key=lambda k: values[k]), min(range(n), key=lambda k: values[k])})
        r, ring, wide = max(4, int(12 * s)), max(2, int(6 * s)), max(2, int(6 * s))
        box = (int(px0), int(top), int(x1), int(py1) + r + ring)
        colour = look["series"][0]

        def paint(frame, t):
            p = _chart_glide(t / 0.85)
            if p <= 0:
                return
            layer, ld = _chart_layer(box)
            fd = ImageDraw.Draw(frame, "RGBA")
            reach = xs[0] + (xs[-1] - xs[0]) * p
            pts = [(xs[k], ys[k]) for k in range(n) if xs[k] <= reach + 0.01]
            if len(pts) < n:   # part of the way to the next point
                k = len(pts)
                f = (reach - xs[k - 1]) / (xs[k] - xs[k - 1])
                pts.append((reach, ys[k - 1] + (ys[k] - ys[k - 1]) * f))
            at = [((x - box[0]) * S, (y - box[1]) * S) for x, y in pts]
            floor = (py1 - box[1]) * S
            if len(at) > 1:
                ld.polygon([*at, (at[-1][0], floor), (at[0][0], floor)], fill=(*colour, 26))   # a wash under the line
                ld.line(at, fill=(*colour, 255), width=wide * S, joint="curve")
            for x, y in (at[0], at[-1]):
                ld.ellipse([x - wide * S / 2, y - wide * S / 2, x + wide * S / 2, y + wide * S / 2], fill=(*colour, 255))
            for k in range(n):
                if xs[k] > reach + 0.01:
                    break
                x, y = (xs[k] - box[0]) * S, (ys[k] - box[1]) * S
                ld.ellipse([x - (r + ring) * S, y - (r + ring) * S, x + (r + ring) * S, y + (r + ring) * S], fill=(*look["surface"], 255))
                ld.ellipse([x - r * S, y - r * S, x + r * S, y + r * S], fill=(*colour, 255))
            _chart_lay(frame, layer, box)
            for k in named:
                a = (t - 0.85) / 0.15 if k == n - 1 else (p - k / (n - 1)) / 0.12
                if a <= 0:
                    continue
                under = k not in (0, n - 1) and values[k] == min(values) and values[k] != max(values)
                fd.text((xs[k], ys[k] + (r + ring + int(10 * s)) * (1 if under else -1)), value_text(values[k]), font=font,
                        anchor="mt" if under else "mb", fill=_chart_ink(look["ink"], a))
        return paint

    def pie():
        total = sum(values)
        wide_room, tall_room = x1 - x0, y1 - top
        stacked = wide_room < 1.2 * tall_room   # an upright frame: the circle above its legend
        if stacked:
            legend, space = min(int(92 * s) * n, int(tall_room * 0.45)), int(60 * s)
            R = int(min(wide_room * 0.42, (tall_room - legend - space) / 2))
            cx, cy = (x0 + x1) // 2, top + (tall_room - (2 * R + space + legend)) // 2 + R   # what is left over, above and below
            lx, ltop = x0, cy + R + space
            lbottom = ltop + legend
        else:
            R = int(min(tall_room / 2, wide_room * 0.26))
            cx, cy = x0 + R + int(10 * s), top + tall_room // 2
            lx, ltop, lbottom = cx + R + int(90 * s), top, y1
        row = min(int(92 * s), (lbottom - ltop) / n)
        ltop += ((lbottom - ltop) - row * n) / 2 if not stacked else 0
        sw = int(30 * s)
        pct_font = chart_font(40 * s)
        pct_w = int(d.textlength("100%", font=pct_font))
        value_font = chart_font(34 * s)
        shares = unit.strip() in ("%", "percent")   # the values are shares already: the share is written once
        value_w = 0 if shares else int(max(d.textlength(value_text(v), font=value_font) for v in values)) + int(28 * s)
        label_room = x1 - pct_w - int(28 * s) - value_w - (lx + sw + int(20 * s))
        labels = [_chart_fit(d, it["label"], 40 * s, max(60 * s, label_room), 24 * s) for it in items]
        starts, a = [], 0.0
        for v in values:
            starts.append(a)
            a += 360 * v / total
        box = (cx - R, cy - R, cx + R, cy + R)
        gap = max(2, int(6 * s))
        hole = 0.58 if kind == "donut" else 0
        live = [k for k, v in enumerate(values) if v > 0]
        big, small = chart_font(84 * s), chart_font(36 * s)

        def paint(frame, t):
            sweep = 360 * _chart_glide(t / 0.9)
            fd = ImageDraw.Draw(frame, "RGBA")
            if sweep > 0:
                layer, ld = _chart_layer(box)
                D = 2 * R * S
                for k in live:
                    end = min(starts[k] + 360 * values[k] / total, sweep)
                    if end > starts[k]:
                        ld.pieslice([0, 0, D, D], starts[k] - 90, end - 90, fill=(*look["series"][k], 255))
                if len(live) > 1:   # a gap in the surface's colour keeps touching parts apart
                    for k in live:
                        if starts[k] <= sweep:
                            rad = math.radians(starts[k] - 90)
                            ld.line([(D / 2, D / 2), (D / 2 + D * math.cos(rad), D / 2 + D * math.sin(rad))], fill=(0, 0, 0, 0), width=gap * S)
                if hole:
                    q = D * (1 - hole) / 2
                    ld.ellipse([q, q, D - q, D - q], fill=(0, 0, 0, 0))
                _chart_lay(frame, layer, box)
            e = _chart_glide(t)
            if hole and e > 0 and not shares:   # the whole, in the ring's middle
                f, text = _chart_fit(fd, compact_number(_chart_count(total, e)), 84 * s, 2 * R * hole * 0.82, 36 * s)
                fd.text((cx, cy - (int(18 * s) if unit else 0)), text, font=f, fill=_chart_ink(look["ink"], e * 3), anchor="mm")
                if unit:
                    fd.text((cx, cy + int(44 * s)), unit, font=small, fill=_chart_ink(look["ink2"], e * 3), anchor="mm")
            for k in range(n):
                a = max((sweep - starts[k]) / 40 if values[k] > 0 else 0.0, (t - 0.9) / 0.1)
                if a <= 0:
                    continue
                y = ltop + row * k + row / 2
                fd.rounded_rectangle([lx, y - sw / 2, lx + sw, y + sw / 2], radius=max(2, int(6 * s)),
                                     fill=_chart_ink(look["series"][k], a))
                f, text = labels[k]
                fd.text((lx + sw + int(20 * s), y), text, font=f, fill=_chart_ink(look["ink"], a), anchor="lm")
                fd.text((x1, y), f"{round(100 * values[k] / total)}%", font=pct_font, fill=_chart_ink(look["ink"], a), anchor="rm")
                if not shares:
                    fd.text((x1 - pct_w - int(28 * s), y), value_text(values[k]), font=value_font,
                            fill=_chart_ink(look["ink2"], a), anchor="rm")
        return paint

    mark = {"bar": bars, "column": columns, "line": line, "pie": pie, "donut": pie}[kind]()

    def paint(t: float = 1.0) -> Image.Image:
        frame = base.copy()
        mark(frame, min(1.0, max(0.0, t)))
        return frame
    return paint


def render_chart(chart: dict, out: Path, size: tuple[int, int] = (1920, 1080), project: Path | None = None) -> Path:
    """A chart as a picture: whole, as its last frame."""
    chart_painter(chart, size, project)(1.0).save(out)
    return out


def chart_clip(chart: dict, out: Path, size: tuple[int, int] | None = None, fps: int | None = None,
               project: Path | None = None, hold: float | None = None) -> Path:
    """A chart as a clip: it rests for a moment, builds up over its seconds, and stays whole until the clip is
    `hold` seconds long (CHART_HOLD unless given). The frames are drawn here and piped to FFmpeg."""
    size, fps = size or (config.W, config.H), fps or config.FPS
    seconds = chart_seconds(chart)
    rest, steps = round(CHART_REST * fps), max(2, round(seconds * fps))
    played = (rest + steps) / fps
    total = max(played + 0.5, CHART_HOLD if hold is None else float(hold))
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostats", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{size[0]}x{size[1]}", "-r", str(fps), "-i", "-", "-an",
           "-vf", f"tpad=stop_mode=clone:stop_duration={total - played:.2f}", *config.ENCODE, str(out)]
    paint = chart_painter(chart, size, project)
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        first = paint(0.0).tobytes()
        for _ in range(rest):
            proc.stdin.write(first)
        for k in range(1, steps + 1):
            proc.stdin.write(paint(k / steps).tobytes())
        proc.stdin.close()
        problem = proc.stderr.read().decode("utf-8", "replace")
        if proc.wait() != 0:
            raise RuntimeError(f"FFmpeg could not make the chart's clip: {problem[-600:]}")
    except BrokenPipeError:
        problem = proc.stderr.read().decode("utf-8", "replace")
        proc.wait()
        raise RuntimeError(f"FFmpeg could not make the chart's clip: {problem[-600:]}") from None
    finally:
        if proc.poll() is None:
            proc.kill()
    return out


def use_chart(project: Path, i: int, chart: dict, shot: int = 1) -> dict:
    """Make scene i's chart its visual: a clip in which it builds up, or a picture when it is still (the picture
    gets the usual slow zoom); its main visual, or extra shot number `shot`. Free: the app draws it."""
    from . import visuals
    chart = clean_chart(chart)
    if not chart:
        raise ValueError("A chart needs at least two values with a label and a number")
    manifest = common.load_manifest(project)
    if shot > 1 and (i >= len(manifest) or not manifest[i]):
        raise RuntimeError(f"Scene {i + 1} needs its main visual before extra shots")
    stem = f"chart_{i:02d}_{uuid.uuid4().hex[:6]}"
    moves = chart_moves(chart)
    asset = {"kind": "video" if moves else "image", "url": "", "id": f"chart:{stem}", "credit": "", "query": chart["title"],
             "source": "chart", "provider": YOUR_CHART, "license": "Made from your numbers", "chosen": "chart"}
    with tempfile.TemporaryDirectory() as tmp:   # (the scene keeps its own copy, in assets/)
        if moves:
            made = chart_clip(chart, Path(tmp) / f"{stem}.mp4", project=project)
        else:
            made = render_chart(chart, Path(tmp) / f"{stem}.png", (config.W, config.H), project)
        manifest = common.load_manifest(project)   # (as it is now: a clip takes a moment to make)
        if shot > 1:
            visuals.store_shot(project, manifest, i, shot, asset, copy_from=made)
        else:
            visuals.store_asset(project, manifest, i, asset, copy_from=made)
    common.log(f"Scene {i + 1} now shows the chart “{chart['title']}” ({chart_words(chart)})"
               + (f" as shot {shot}" if shot > 1 else ""))
    return asset


# ----------------------------------------------------------------------------
# A chart in the Editor (TASK-109): a picture, or a clip of its build, in the edit's own size. It is kept beside
# the edit, so the chart's dialog opens it again and draws it again in place.
# ----------------------------------------------------------------------------
def chart_kept_path(project: Path, aid: str) -> Path:
    from . import editor
    return Path(project) / editor.EDITOR_DIR / CHART_KEPT / f"{aid}.json"


def read_chart(project: Path, aid: str) -> dict | None:
    """What was kept of a chart made for the edit: {"chart": the chart, "length": its clip's seconds or None}."""
    try:
        kept = json.loads(chart_kept_path(project, aid).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    chart = clean_chart(kept.get("chart")) if isinstance(kept, dict) else None
    return {"chart": chart, "length": kept.get("length")} if chart else None


def chart_ids(project: Path, doc: dict | None) -> list[str]:
    """The edit's pictures and clips that are charts made here: the ones the chart's dialog can open again."""
    from . import editor
    folder = Path(project) / editor.EDITOR_DIR / CHART_KEPT
    if not doc or not folder.is_dir():
        return []
    have = {p.stem for p in folder.glob("*.json")}
    return sorted(aid for aid, a in doc["assets"].items() if aid in have and a["kind"] in ("image", "video"))


def chart_length(seconds, chart: dict) -> float:
    """How long a chart's clip in the Editor is: as asked within CHART_CLIP, and never shorter than its build."""
    try:
        seconds = float(seconds)
    except (TypeError, ValueError):
        seconds = 0.0
    if not math.isfinite(seconds) or seconds <= 0:
        seconds = CHART_CLIP_SECONDS
    return round(min(CHART_CLIP[1], max(CHART_CLIP[0], seconds, CHART_REST + chart_seconds(chart) + 0.5)), 1)


def chart_item(project: Path, spec, length=None, replace: str | None = None, background: bool = True) -> tuple[str, dict]:
    """A chart into the project's edit, in the edit's own size: a picture when it is still, a clip when it builds up
    (its build, then the whole chart until the clip is `length` seconds long). `replace`: the id of a chart made
    here before, to draw it again in place (its clips show the new one; a picture stays a picture and a clip a
    clip, since the clips on the timeline are of that kind). The chart is kept beside the edit (chart_kept_path).
    One new revision. Returns the asset id and the saved document."""
    from . import editor
    project = Path(project)
    chart = clean_chart(spec)
    if not chart:
        raise ValueError("A chart needs at least two values with a label and a number")
    doc = editor.load_document(project)
    if doc is None:
        raise ValueError("This video has no edit yet; open the editor first")
    old = before = None
    if replace:
        old, before = doc["assets"].get(replace), read_chart(project, replace)
        if not old or old["kind"] not in ("image", "video") or not before:
            raise ValueError("That item was not made as a chart here, so it cannot be changed as one")
    moves = old["kind"] == "video" if old else chart_moves(chart)
    chart["animate"] = moves   # (kept as it was made, whatever Settings say later)
    seconds = chart_length(length if length else (before or {}).get("length"), chart) if moves else None
    size = editor.canvas_size(doc)
    dest_dir = project / editor.EDITOR_DIR / "media"
    dest_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        if moves:
            made = chart_clip(chart, Path(tmp) / "chart.mp4", size, project=project, hold=seconds)
        else:
            made = render_chart(chart, Path(tmp) / "chart.png", size, project)
        with editor.editor_lock(project):
            doc = editor.load_document(project)
            if doc is None or (replace and replace not in doc["assets"]):
                raise ValueError("The edit changed while the chart was drawn; try again")
            aid = replace or editor.new_id()
            dest = dest_dir / (f"{aid}_{uuid.uuid4().hex[:6]}{made.suffix}" if replace else f"{aid}{made.suffix}")
            shutil.copyfile(made, dest)   # (an earlier revision keeps its own file)
            try:
                asset = editor.describe_asset(dest, "video" if moves else "image", chart["title"] or "Chart")
                asset["file"] = dest.relative_to(project).as_posix()
                asset["meta"] = (f"Chart · {CHART_NAMES[chart_kind(chart)]} · "
                                 + (f"builds up · {editor.clock_text(asset['frames'])}" if moves else f"{asset['width']}×{asset['height']}"))
                asset["prov"] = {"provider": YOUR_CHART, "chosen": "upload", "text": "Your chart · made from your numbers"}
                if old:
                    asset["added"] = old.get("added") or asset["added"]
                    for c in doc["clips"]:
                        if c.get("asset") == aid:
                            c.pop("saved", None)   # (the library holds the earlier chart: it can be saved again)
                doc["assets"][aid] = asset
                doc = editor.save_document(project, doc, None)
            except Exception:
                dest.unlink(missing_ok=True)
                raise
            path = chart_kept_path(project, aid)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"chart": chart, "length": seconds}, ensure_ascii=False), encoding="utf-8")
    if old and moves:
        editor.forget_proxy(project, aid)   # (the preview's small copy is of the chart as it was)
    editor.start_derived(project, aid, asset["kind"], background)
    common.log(f"{'Drew the chart again' if old else 'Made the chart'} “{asset['name']}” for the edit ({chart_words(chart)}"
               + (f", {seconds:g} s long" if moves else "") + ")")
    return aid, doc
