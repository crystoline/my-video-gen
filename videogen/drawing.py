"""Characters Claude draws (TASK-080): a drawing made of simple shapes, part by part, becomes a character rig.

A drawing is what Claude writes (the Assistant's draw_character tool): a box in its own units (like an SVG
viewBox), and its parts from back to front. Each part is a few shapes (ellipses, circles, rounded rectangles,
polygons and lines, filled and outlined, smoothed when asked), with the point it turns about, the part it follows,
and, for the one part that speaks, the mouth's other shapes (small, open, round). Poses turn and move parts.
Pillow draws each part cropped to its own shapes, at four times the size and then shrunk (smooth edges), so the
parts line up in the rig's box as drawn. Nothing is paid here: the drawing came with Claude's answer.

A drawing without parts is a picture (TASK-100): a diagram, a labelled explainer or an item, with text and arrows,
kept with a scene and rendered as its visual. Shapes with a `to` move there, and the picture becomes a clip."""
from __future__ import annotations

import functools
import json
import math
import subprocess
import uuid
import zlib
from pathlib import Path

from PIL import Image, ImageColor, ImageDraw

from . import channels, common, config, editor, voice

DRAW_TYPES = ("ellipse", "circle", "rect", "polygon", "line", "text")
DRAW_ANCHORS = ("start", "middle", "end")   # where a text's x is on its line
DRAW_ARROWS = ("", "end", "start", "both")  # which ends of a line have an arrowhead
DRAW_TEXT_MAX = 120          # characters of one text (a single line)
DRAW_MAX_PARTS = 24          # parts in one drawing (a rig takes up to editor.MAX_PARTS)
DRAW_MAX_SHAPES = 400        # shapes in the whole drawing, the mouth's included
DRAW_MAX_POINTS = 200        # points of one polygon or line
DRAW_BOX = (50.0, 4000.0)    # the drawing's own width and height, in its units
DRAW_SUPERSAMPLE = 4         # drawn this many times larger, then shrunk: smooth edges
DRAW_MODEL = "Claude"        # what the provenance names as the artist


def _number(what: str, value, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high \
            or math.isnan(value):
        raise ValueError(f"{what} is a number from {low:g} to {high:g}")
    return float(value)


def _colour(what: str, value) -> tuple | None:
    """An RGBA colour from #rgb, #rrggbb, #rrggbbaa or a CSS name; None for none."""
    if value is None or str(value).strip().lower() in ("", "none", "transparent"):
        return None
    try:
        c = ImageColor.getrgb(str(value).strip())
    except ValueError:
        raise ValueError(f"{what}: {str(value)[:30]!r} is not a colour (#rrggbb, #rrggbbaa or a name such as navy)") from None
    return tuple(c) if len(c) == 4 else (*c, 255)


def _point(what: str, p, W: float, H: float) -> tuple[float, float]:
    if not isinstance(p, (list, tuple)) or len(p) != 2:
        raise ValueError(f"{what} is a point [x, y]")
    return _number(f"{what}'s x", p[0], -W, 2 * W), _number(f"{what}'s y", p[1], -H, 2 * H)


def clean_shape(what: str, s, W: float, H: float) -> dict:
    """One shape of a drawing, checked: its type and size in the drawing's units, its fill and outline (colour and
    width), whether its corners are smoothed (a polygon's or a line's) and how far it is turned (degrees). A line
    may have arrowheads; a text is one line, placed by the middle of its letters."""
    if not isinstance(s, dict):
        raise ValueError(f"{what} is an object with a type ({', '.join(DRAW_TYPES)})")
    kind = s.get("type")
    if kind not in DRAW_TYPES:
        raise ValueError(f"{what}: type is one of {', '.join(DRAW_TYPES)}")
    big = max(W, H)
    out = {"type": kind, "fill": _colour(f"{what}'s fill", s.get("fill")),
           "stroke": _colour(f"{what}'s stroke", s.get("stroke")),
           "width": _number(f"{what}'s width", s.get("width", 0) or 0, 0, big / 4),
           "smooth": bool(s.get("smooth")), "rotate": _number(f"{what}'s rotate", s.get("rotate", 0) or 0, -360, 360)}
    if kind in ("ellipse", "circle"):
        out["cx"], out["cy"] = _point(f"{what}'s centre", [s.get("cx"), s.get("cy")], W, H)
        if kind == "circle":
            out["rx"] = out["ry"] = _number(f"{what}'s r", s.get("r"), 0.1, big)
        else:
            out["rx"] = _number(f"{what}'s rx", s.get("rx"), 0.1, big)
            out["ry"] = _number(f"{what}'s ry", s.get("ry"), 0.1, big)
    elif kind == "rect":
        out["x"], out["y"] = _point(f"{what}'s corner", [s.get("x"), s.get("y")], W, H)
        out["w"] = _number(f"{what}'s w", s.get("w"), 0.1, 2 * big)
        out["h"] = _number(f"{what}'s h", s.get("h"), 0.1, 2 * big)
        out["r"] = _number(f"{what}'s r", s.get("r", 0) or 0, 0, big)
    elif kind == "text":
        out["x"], out["y"] = _point(f"{what}'s place", [s.get("x"), s.get("y")], W, H)
        out["text"] = " ".join(str(s.get("text") or "").split())
        if not 1 <= len(out["text"]) <= DRAW_TEXT_MAX:
            raise ValueError(f"{what}: text is 1 to {DRAW_TEXT_MAX} characters on one line")
        out["size"] = _number(f"{what}'s size", s.get("size") or big / 20, big / 400, big)
        out["anchor"] = s.get("anchor") or "middle"
        if out["anchor"] not in DRAW_ANCHORS:
            raise ValueError(f"{what}: anchor is one of {', '.join(DRAW_ANCHORS)} (where x is on the line)")
        out["smooth"] = False
        if not out["fill"]:
            out["fill"] = (0, 0, 0, 255)   # a text is all fill: black unless told
    else:
        pts = s.get("points")
        least = 3 if kind == "polygon" else 2
        if not isinstance(pts, list) or not least <= len(pts) <= DRAW_MAX_POINTS:
            raise ValueError(f"{what}: points is a list of {least} to {DRAW_MAX_POINTS} [x, y] pairs")
        out["points"] = [_point(f"{what}'s point {i + 1}", p, W, H) for i, p in enumerate(pts)]
    if kind == "line":
        out["arrow"] = "end" if s.get("arrow") is True else (s.get("arrow") or "")
        if out["arrow"] not in DRAW_ARROWS:
            raise ValueError(f"{what}: arrow is end, start or both (the ends with an arrowhead)")
    if kind == "line" and not out["stroke"]:
        out["stroke"] = (0, 0, 0, 255)   # a line is all outline: black unless told
    if kind == "line" and not out["width"]:
        out["width"] = max(W, H) / 100
    if not out["fill"] and not (out["stroke"] and out["width"]):
        raise ValueError(f"{what} has neither a fill nor an outline (a stroke with a width)")
    return out


def _shapes(what: str, value, W: float, H: float) -> list[dict]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{what}: shapes is a list of at least one shape")
    return [clean_shape(f"{what}'s shape {i + 1}", s, W, H) for i, s in enumerate(value)]


def clean_drawing(spec) -> dict:
    """A drawing, checked (a mistake names the part and shape): {name, width, height, parts: [{name, shapes,
    pivot, parent, mouth: {small, open, round} or None}], poses: {name: {part name: {rot, dx, dy}}}, voice (as
    kept, or "" to be given one), voice_name}."""
    if not isinstance(spec, dict):
        raise ValueError("A drawing is an object with name, width, height, parts and poses")
    name = " ".join(str(spec.get("name") or "").split())[:80] or "Character"
    W = _number("width", spec.get("width", 600), *DRAW_BOX)
    H = _number("height", spec.get("height", 800), *DRAW_BOX)
    raw = spec.get("parts")
    if not isinstance(raw, list) or not 1 <= len(raw) <= DRAW_MAX_PARTS:
        raise ValueError(f"parts is a list of 1 to {DRAW_MAX_PARTS} parts, from back to front")
    parts, names, count = [], set(), 0
    for i, p in enumerate(raw, start=1):
        if not isinstance(p, dict):
            raise ValueError(f"Part {i} is an object with name and shapes")
        pname = " ".join(str(p.get("name") or "").split())[:40] or f"Part {i}"
        if pname in names:
            raise ValueError(f"Two parts are called {pname!r}: each part needs its own name")
        names.add(pname)
        what = f"Part {pname!r}"
        shapes = _shapes(what, p.get("shapes"), W, H)
        mouth = None
        if p.get("mouth"):
            m = p["mouth"]
            if not isinstance(m, dict) or set(m) - set(editor.MOUTH_SHAPES) or not all(k in m for k in editor.MOUTH_SHAPES):
                raise ValueError(f"{what}: mouth gives the shapes of each of {', '.join(editor.MOUTH_SHAPES)} "
                                 "(the part's own shapes are the closed mouth)")
            mouth = {k: _shapes(f"{what}'s {k} mouth", m[k], W, H) for k in editor.MOUTH_SHAPES}
        count += len(shapes) + sum(len(v) for v in (mouth or {}).values())
        pivot = _point(f"{what}'s pivot", p["pivot"], W, H) if p.get("pivot") is not None else None
        parts.append({"name": pname, "shapes": shapes, "mouth": mouth, "pivot": pivot,
                      "parent": " ".join(str(p.get("parent") or "").split())[:40] or None})
    if count > DRAW_MAX_SHAPES:
        raise ValueError(f"The drawing has {count} shapes; keep it to {DRAW_MAX_SHAPES} (a simple cartoon needs far fewer)")
    if sum(1 for p in parts if p["mouth"]) > 1:
        raise ValueError("Only one part can be the mouth")
    for p in parts:
        if p["parent"] and (p["parent"] not in names or p["parent"] == p["name"]):
            raise ValueError(f"Part {p['name']!r} follows {p['parent']!r}, which is not another part of the drawing")
    poses = {}
    raw_poses = spec.get("poses") or {}
    if not isinstance(raw_poses, dict) or len(raw_poses) > editor.MAX_POSES:
        raise ValueError(f"poses maps up to {editor.MAX_POSES} pose names to the parts they move")
    for pose, moves in raw_poses.items():
        pose = " ".join(str(pose).split())[:40]
        if not pose or pose == editor.REST_POSE:
            raise ValueError(f"{pose!r} cannot be a pose's name (rest is every part as drawn)")
        if not isinstance(moves, dict):
            raise ValueError(f"Pose {pose!r} maps part names to {{rot, dx, dy}}")
        poses[pose] = {}
        for pname, move in moves.items():
            if pname not in names:
                raise ValueError(f"Pose {pose!r} moves {pname!r}, which is not a part of the drawing")
            if not isinstance(move, dict) or set(move) - {"rot", "dx", "dy"}:
                raise ValueError(f"Pose {pose!r}: {pname!r} takes rot (degrees), dx and dy (the drawing's units)")
            poses[pose][pname] = {"rot": _number(f"Pose {pose!r}: {pname!r}'s rot", move.get("rot", 0), -360, 360),
                                  "dx": _number(f"Pose {pose!r}: {pname!r}'s dx", move.get("dx", 0), -2 * W, 2 * W),
                                  "dy": _number(f"Pose {pose!r}: {pname!r}'s dy", move.get("dy", 0), -2 * H, 2 * H)}
    try:
        speaks_in = channels.clean_voice(spec.get("voice"))
    except ValueError as e:
        raise ValueError(f"voice: {e}") from None
    return {"name": name, "width": W, "height": H, "parts": parts, "poses": poses, "voice": speaks_in,
            "voice_name": " ".join(str(spec.get("voice_name") or "").split())[:80] or voice.voice_name(speaks_in)}


def _spline(points: list, closed: bool, steps: int = 10) -> list:
    """A Catmull-Rom curve through the points (a smoothed polygon or line)."""
    n = len(points)
    if n < 3:
        return list(points)
    out = []
    spans = n if closed else n - 1
    for i in range(spans):
        p0 = points[(i - 1) % n] if closed or i > 0 else points[0]
        p1, p2 = points[i], points[(i + 1) % n]
        p3 = points[(i + 2) % n] if closed or i + 2 < n else points[-1]
        for k in range(steps):
            t = k / steps
            t2, t3 = t * t, t * t * t
            out.append(tuple(0.5 * (2 * b + (-a + c) * t + (2 * a - 5 * b + 4 * c - d) * t2 + (-a + 3 * b - 3 * c + d) * t3)
                             for a, b, c, d in zip(p0, p1, p2, p3)))
    if not closed:
        out.append(points[-1])
    return out


def shape_outline(s: dict) -> tuple[list, bool]:
    """A shape's outline as points in the drawing's units, and whether it is closed."""
    kind = s["type"]
    if kind in ("ellipse", "circle"):
        n = 96
        pts = [(s["cx"] + s["rx"] * math.cos(2 * math.pi * i / n), s["cy"] + s["ry"] * math.sin(2 * math.pi * i / n))
               for i in range(n)]
        centre, closed = (s["cx"], s["cy"]), True
    elif kind == "rect":
        x, y, w, h = s["x"], s["y"], s["w"], s["h"]
        r = min(s["r"], w / 2, h / 2)
        if r <= 0:
            pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
        else:
            pts = []
            for cx, cy, a0 in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
                pts += [(cx + r * math.cos(math.radians(a0 + 90 * k / 12)), cy + r * math.sin(math.radians(a0 + 90 * k / 12)))
                        for k in range(13)]
        centre, closed = (x + w / 2, y + h / 2), True
    elif kind == "text":   # (the box around its line: it turns about its own place)
        wide, high = text_width(s["text"], s["size"]), s["size"] * 1.2
        x = s["x"] - {"start": 0.0, "middle": wide / 2, "end": wide}[s["anchor"]]
        pts = [(x, s["y"] - high / 2), (x + wide, s["y"] - high / 2), (x + wide, s["y"] + high / 2), (x, s["y"] + high / 2)]
        centre, closed = (s["x"], s["y"]), True
    else:
        closed = kind == "polygon"
        pts = _spline(s["points"], closed) if s["smooth"] else list(s["points"])
        xs, ys = [p[0] for p in s["points"]], [p[1] for p in s["points"]]
        centre = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
    if s["rotate"]:
        a = math.radians(s["rotate"])
        ca, sa = math.cos(a), math.sin(a)
        pts = [(centre[0] + ca * (px - centre[0]) - sa * (py - centre[1]),
                centre[1] + sa * (px - centre[0]) + ca * (py - centre[1])) for px, py in pts]
    return pts, closed


def shapes_box(shape_lists: list[list[dict]]) -> tuple[float, float, float, float]:
    """The box (x0, y0, x1, y1, in the drawing's units) around shapes and half their outlines."""
    x0 = y0 = math.inf
    x1 = y1 = -math.inf
    for shapes in shape_lists:
        for s in shapes:
            pts, _ = shape_outline(s)
            half = s["width"] * (2.0 if s.get("arrow") else 0.5) if s["stroke"] else 0   # (an arrowhead is wider)
            x0, y0 = min(x0, min(p[0] for p in pts) - half), min(y0, min(p[1] for p in pts) - half)
            x1, y1 = max(x1, max(p[0] for p in pts) + half), max(y1, max(p[1] for p in pts) + half)
    return x0, y0, x1, y1


def text_font(px: int):
    """The app's own font at a size in pixels (kept: a moving picture asks for the same sizes again and again)."""
    from . import render   # (its font: Geist Bold, as the Editor's)
    return _text_font(max(4, int(px)), render.load_font)


@functools.lru_cache(maxsize=256)
def _text_font(px: int, load):
    return load(px)


def text_width(text: str, size: float) -> float:
    """How wide a line of text is, in the drawing's units, at a letter size."""
    return text_font(200).getlength(text) * size / 200


def arrow_heads(pts: list, width: float, arrow: str) -> tuple[list, list]:
    """A line's points with its arrowed ends pulled back to the heads' bases, and each head as a triangle (in the
    drawing's units). A head is four line widths long and as wide; a curve's last small steps do not aim it."""
    pts, heads = list(pts), []
    long, half = 4.0 * width, 2.0 * width
    for which in ("end", "start"):
        if arrow not in (which, "both") or len(pts) < 2:
            continue
        if which == "start":
            pts.reverse()
        tip = pts[-1]
        while len(pts) > 2 and math.dist(pts[-2], tip) < long:
            pts.pop(-2)
        d = math.dist(pts[-2], tip)
        if d > 0:
            ux, uy = (tip[0] - pts[-2][0]) / d, (tip[1] - pts[-2][1]) / d
            reach = min(long, d)
            base = (tip[0] - ux * reach, tip[1] - uy * reach)
            heads.append([tip, (base[0] - uy * half, base[1] + ux * half), (base[0] + uy * half, base[1] - ux * half)])
            pts[-1] = base
        if which == "start":
            pts.reverse()
    return pts, heads


def _paint_text(canvas: Image.Image, s: dict, at: tuple[float, float], scale: float) -> None:
    """One line of text onto the canvas at `at` (pixels), `scale` pixels per unit: drawn on a small layer of its
    own, turned about its place and blended in."""
    font = text_font(round(s["size"] * scale))
    outline = max(1, round(s["width"] * scale)) if s["stroke"] and s["width"] else 0
    anchor = {"start": "lm", "middle": "mm", "end": "rm"}[s["anchor"]]
    left, top, right, bottom = font.getbbox(s["text"], anchor=anchor, stroke_width=outline)
    R = int(math.ceil(max(abs(left), abs(right), abs(top), abs(bottom)))) + outline + 4
    layer = Image.new("RGBA", (2 * R, 2 * R), (0, 0, 0, 0))
    ImageDraw.Draw(layer).text((R, R), s["text"], font=font, fill=s["fill"], anchor=anchor, stroke_width=outline,
                               stroke_fill=s["stroke"] if outline else None)
    if s["rotate"]:
        layer = layer.rotate(-s["rotate"], resample=Image.BICUBIC)   # (Pillow turns anticlockwise)
    x, y = round(at[0]) - R, round(at[1]) - R
    sx, sy = max(0, -x), max(0, -y)
    if sx >= 2 * R or sy >= 2 * R or x >= canvas.width or y >= canvas.height:
        return
    canvas.alpha_composite(layer, dest=(max(0, x), max(0, y)), source=(sx, sy))


def paint_shapes(canvas: Image.Image, shapes: list[dict], box: tuple[int, int, int, int], k: float, S: int) -> None:
    """Paint shapes onto a canvas of the pixel box (X0, Y0, X1, Y1), S times larger, at k pixels per unit. A
    see-through colour is blended (on a layer the size of its shape), not punched. A line's arrowheads take its
    colour; text is in the app's own font."""
    X0, Y0 = box[0], box[1]

    def at(p):
        return (p[0] * k - X0) * S, (p[1] * k - Y0) * S

    def paint(draw, colour, around, pad):
        """draw(d, colour, dx, dy) paints with its points moved by (-dx, -dy)."""
        if colour[3] == 255:
            draw(ImageDraw.Draw(canvas), colour, 0, 0)
            return
        x0 = max(0, math.floor(min(q[0] for q in around) - pad))
        y0 = max(0, math.floor(min(q[1] for q in around) - pad))
        x1 = min(canvas.width, math.ceil(max(q[0] for q in around) + pad) + 1)
        y1 = min(canvas.height, math.ceil(max(q[1] for q in around) + pad) + 1)
        if x1 <= x0 or y1 <= y0:
            return   # (all of it is off the canvas)
        layer = Image.new("RGBA", (x1 - x0, y1 - y0), (0, 0, 0, 0))
        draw(ImageDraw.Draw(layer), colour, x0, y0)
        canvas.alpha_composite(layer, dest=(x0, y0))

    for s in shapes:
        if s["type"] == "text":
            _paint_text(canvas, s, at((s["x"], s["y"])), k * S)
            continue
        pts, closed = shape_outline(s)
        heads = []
        if s.get("arrow") and s["stroke"] and s["width"]:
            pts, heads = arrow_heads(pts, s["width"], s["arrow"])
        xy = [at(q) for q in pts]
        if s["fill"] and closed:
            paint(lambda d, c, dx, dy, xy=xy: d.polygon([(x - dx, y - dy) for x, y in xy], fill=c), s["fill"], xy, 1)
        if s["stroke"] and s["width"]:
            w = max(1, round(s["width"] * k * S))
            line = xy + xy[:1] if closed else xy
            tips = [[at(q) for q in head] for head in heads]

            def stroke(d, c, dx, dy, line=line, w=w, tips=tips):
                moved = [(x - dx, y - dy) for x, y in line]
                d.line(moved, fill=c, width=w, joint="curve")
                for ex, ey in (moved[0], moved[-1]):   # round ends (and the seam of a closed outline)
                    d.ellipse((ex - w / 2, ey - w / 2, ex + w / 2, ey + w / 2), fill=c)
                for tip in tips:
                    d.polygon([(x - dx, y - dy) for x, y in tip], fill=c)
            paint(stroke, s["stroke"], line + [q for tip in tips for q in tip], w)


def render_shapes(shapes: list[dict], box: tuple[int, int, int, int], k: float,
                  supersample: int | None = None) -> Image.Image:
    """Shapes drawn into a transparent picture of the pixel box (X0, Y0, X1, Y1) at k pixels per unit: drawn
    `supersample` times larger (DRAW_SUPERSAMPLE unless given) and shrunk, so edges are smooth."""
    X0, Y0, X1, Y1 = box
    S = supersample or DRAW_SUPERSAMPLE
    canvas = Image.new("RGBA", ((X1 - X0) * S, (Y1 - Y0) * S), (0, 0, 0, 0))
    paint_shapes(canvas, shapes, box, k, S)
    return canvas.resize((X1 - X0, Y1 - Y0), Image.BOX)   # an average of each pixel's samples: no halo


def draw_character(project: Path, spec, job_id: str | None = None) -> tuple[str, dict]:
    """A drawing (as clean_drawing takes it) into the project's edit as a character rig: each part's picture
    (and a mouth's other shapes) as the edit's own transparent pictures, cropped to the part, the rig placing them
    as drawn, turning each about its pivot and following its parent, with the drawing's poses, and its voice: the
    drawing's, else one of CHARACTER_VOICES that neither the narrator nor another character of the edit speaks in.
    One new revision. Returns the rig's asset id and the saved document."""
    d = clean_drawing(spec)
    W, H = d["width"], d["height"]
    k = config.CHARACTER_SIZE / max(W, H)   # pixels per unit
    Wp, Hp = max(1, round(W * k)), max(1, round(H * k))
    dest_dir = project / editor.EDITOR_DIR / "media"
    dest_dir.mkdir(parents=True, exist_ok=True)
    made: list[Path] = []
    prov = {"provider": DRAW_MODEL, "chosen": "ai", "text": f"Drawn by {DRAW_MODEL} · AI-generated",
            "ai": {"model": DRAW_MODEL, "drawn": True, "job": job_id}}
    try:
        with editor.editor_lock(project):
            doc = editor.load_document(project)
            if doc is None:
                raise ValueError("This video has no edit yet; open the editor first")

            def picture(img: Image.Image, label: str) -> str:
                aid = editor.new_id()
                dest = dest_dir / f"{aid}.png"
                img.save(dest, "PNG")
                made.append(dest)
                asset = editor.describe_asset(dest, "image", label)
                asset["file"] = dest.relative_to(project).as_posix()
                asset["meta"] = f"Part of {d['name']} · drawn by {DRAW_MODEL}"
                asset["prov"] = dict(prov)
                doc["assets"][aid] = asset
                return aid

            ids = {p["name"]: f"p{i + 1}" for i, p in enumerate(d["parts"])}
            parts = []
            for p in d["parts"]:
                drawings = [p["shapes"], *([p["mouth"][m] for m in editor.MOUTH_SHAPES] if p["mouth"] else [])]
                x0, y0, x1, y1 = shapes_box(drawings)
                box = (math.floor(x0 * k) - 1, math.floor(y0 * k) - 1, math.ceil(x1 * k) + 1, math.ceil(y1 * k) + 1)
                bw, bh = box[2] - box[0], box[3] - box[1]
                label = f"{d['name']} · {p['name']}"
                part = {"id": ids[p["name"]], "name": p["name"],
                        "asset": picture(render_shapes(p["shapes"], box, k), label),
                        "x": round((box[0] + bw / 2) / Wp * 100, 3), "y": round((box[1] + bh / 2) / Hp * 100, 3),
                        "w": round(bw / Wp * 100, 3), "parent": ids.get(p["parent"]) if p["parent"] else None}
                px, py = p["pivot"] if p["pivot"] else ((x0 + x1) / 2, (y0 + y1) / 2)
                part["px"] = round(min(200.0, max(-100.0, (px * k - box[0]) / bw * 100)), 3)
                part["py"] = round(min(200.0, max(-100.0, (py * k - box[1]) / bh * 100)), 3)
                if p["mouth"]:
                    part["shapes"] = {m: picture(render_shapes(p["mouth"][m], box, k), f"{label} · {m}")
                                      for m in editor.MOUTH_SHAPES}
                parts.append(part)
            poses = {name: {ids[pname]: {"rot": round(m["rot"], 3), "dx": round(m["dx"] / W * 100, 3),
                                         "dy": round(m["dy"] / H * 100, 3)} for pname, m in moves.items()}
                     for name, moves in d["poses"].items()}
            rid = editor.new_id()
            doc["assets"][rid] = {"kind": "rig", "added": editor.now_stamp(), "file": "", "name": d["name"],
                                  "width": Wp, "height": Hp, "alpha": True,
                                  "meta": editor.rig_meta(len(parts), f"drawn by {DRAW_MODEL}"),
                                  "parts": parts, "poses": poses,
                                  "prov": dict(prov, text=f"Character rig · drawn by {DRAW_MODEL} · AI-generated")}
            speaks_in = {"id": d["voice"], "name": d["voice_name"]} if d["voice"] else None
            if speaks_in is None:   # one of its own (TASK-081), so no two characters sound alike
                taken = [a["voice"]["id"] for a in doc["assets"].values() if (a.get("voice") or {}).get("id")]
                picked = voice.pick_character_voice(voice.video_voice(project)["id"], taken)
                speaks_in = {"id": picked["id"], "name": picked["name"]} if picked else None
            if speaks_in:
                doc["assets"][rid]["voice"] = speaks_in
            doc = editor.save_document(project, doc, None)
    except Exception:
        for path in made:   # nothing half-made is left in the video's folder
            path.unlink(missing_ok=True)
        raise
    common.log(f"Drew {d['name']}: {len(parts)} part(s), {len(poses)} pose(s)")
    return rid, doc


# ---------------------------------------------------------------------------- pictures (TASK-100)
# A picture is a drawing without parts: a diagram, a labelled explainer, an item. Claude writes one for a scene (or
# the creator draws it), the script keeps it with the scene, and the app renders it as the scene's visual: a still,
# or, when shapes have a `to`, a clip of the move.
PICTURE_BOX = (1600.0, 900.0)    # a picture's own width and height unless it says
PICTURE_SECONDS = (1.0, 12.0)    # how long a picture's move may take
PICTURE_PLAYS = ("back", "hold")   # there and back again (it loops without a jump), or once and then still
PICTURE_REST = (0.4, 1.2)        # seconds a moving picture rests before its move, and at its end
PICTURE_HOLD = 60.0              # a "hold" clip stays on its last frame this long, so no scene sees it start again
PICTURE_SUPERSAMPLE = 2          # a clip's frames are drawn twice the size (a still four times)
PICTURE_PAPER = (255, 255, 255, 255)   # behind a picture without a background, when it becomes a scene's visual
PICTURE_TOKENS = 32000           # room for Claude's answer: its thinking and up to 400 shapes
DRAW_MOVES = ("cx", "cy", "rx", "ry", "x", "y", "w", "h", "r", "rotate", "width", "size", "points", "fill", "stroke")
_NUMBERS = ("cx", "cy", "rx", "ry", "x", "y", "w", "h", "r", "rotate", "width", "size")


def clean_move(what: str, s: dict, raw: dict, W: float, H: float) -> dict | None:
    """The shape at the end of the picture's move: its own values with those of `to` in their place (None when it
    does not move)."""
    to = raw.get("to")
    if not to:
        return None
    if not isinstance(to, dict) or set(to) - set(DRAW_MOVES):
        raise ValueError(f"{what}: to gives the values it moves to ({', '.join(DRAW_MOVES)})")
    end = clean_shape(f"{what}'s to", {**{k: v for k, v in raw.items() if k != "to"}, **to}, W, H)
    if "points" in s and len(end["points"]) != len(s["points"]):
        raise ValueError(f"{what}: to's points are as many as its own ({len(s['points'])}), each moved")
    return end


def clean_picture(spec) -> dict:
    """A picture, checked (a mistake names the shape): {name, width, height, background (a colour, or None for
    none), shapes: [each as clean_shape gives it, with "to": the shape at the end of its move, or None], seconds
    (how long the move takes; None when nothing moves), play ("back" or "hold"), by ("claude" or "you")}."""
    if not isinstance(spec, dict):
        raise ValueError("A drawing is an object with width, height and shapes")
    W = _number("width", spec.get("width") or PICTURE_BOX[0], *DRAW_BOX)
    H = _number("height", spec.get("height") or PICTURE_BOX[1], *DRAW_BOX)
    raw = spec.get("shapes")
    if not isinstance(raw, list) or not 1 <= len(raw) <= DRAW_MAX_SHAPES:
        raise ValueError(f"shapes is a list of 1 to {DRAW_MAX_SHAPES} shapes, from back to front")
    shapes = []
    for i, r in enumerate(raw, start=1):
        s = clean_shape(f"Shape {i}", r, W, H)
        s["to"] = clean_move(f"Shape {i}", s, r, W, H)
        shapes.append(s)
    seconds = None
    if any(s["to"] for s in shapes):
        seconds = _number("seconds", spec.get("seconds") or config.DRAWING_SECONDS, *PICTURE_SECONDS)
    play = spec.get("play") or PICTURE_PLAYS[0]
    if play not in PICTURE_PLAYS:
        raise ValueError("play is back (there and back, again and again) or hold (once, then it stays)")
    return {"name": " ".join(str(spec.get("name") or "").split())[:80], "width": W, "height": H,
            "background": _colour("background", spec.get("background")), "shapes": shapes, "seconds": seconds,
            "play": play, "by": "claude" if spec.get("by") == "claude" else "you"}


def _hex(colour) -> str | None:
    if colour is None:
        return None
    return "#%02x%02x%02x" % tuple(colour[:3]) + ("" if colour[3] == 255 else "%02x" % colour[3])


def _tidy(value):
    if isinstance(value, float):
        value = round(value, 2)
        return int(value) if value == int(value) else value
    return value


def tidy_shape(s: dict) -> dict:
    """A checked shape as it is kept and sent (JSON): its type's own values, colours as #rrggbb or #rrggbbaa."""
    kind = s["type"]
    out = {"type": kind}
    if kind == "circle":
        out.update(cx=s["cx"], cy=s["cy"], r=s["rx"])
    elif kind == "ellipse":
        out.update(cx=s["cx"], cy=s["cy"], rx=s["rx"], ry=s["ry"])
    elif kind == "rect":
        out.update(x=s["x"], y=s["y"], w=s["w"], h=s["h"], r=s["r"])
    elif kind == "text":
        out.update(x=s["x"], y=s["y"], text=s["text"], size=s["size"], anchor=s["anchor"])
    else:
        out["points"] = [[_tidy(x), _tidy(y)] for x, y in s["points"]]
        if s["smooth"]:
            out["smooth"] = True
        if s.get("arrow"):
            out["arrow"] = s["arrow"]
    out.update(fill=_hex(s["fill"]), stroke=_hex(s["stroke"]), width=s["width"])
    if s["rotate"]:
        out["rotate"] = s["rotate"]
    return {k: _tidy(v) for k, v in out.items()}


def tidy_picture(spec) -> dict:
    """A picture as the script keeps it and the browser draws it: checked, each shape with its own values only, a
    moving shape with the values that change in `to`. clean_picture reads it back the same."""
    d = clean_picture(spec)
    shapes = []
    for s in d["shapes"]:
        kept = tidy_shape(s)
        if s["to"]:
            end = tidy_shape(s["to"])
            moved = {k: end.get(k, 0 if k == "rotate" else None) for k in DRAW_MOVES if k in kept or k in end}
            moved = {k: v for k, v in moved.items() if v != kept.get(k, 0 if k == "rotate" else None)}
            if moved:
                kept["to"] = moved
        shapes.append(kept)
    out = {"name": d["name"], "width": _tidy(d["width"]), "height": _tidy(d["height"]),
           "background": _hex(d["background"]), "shapes": shapes, "by": d["by"]}
    if d["seconds"] and any("to" in s for s in shapes):
        out.update(seconds=_tidy(d["seconds"]), play=d["play"])
    return out


def _between(a, b, t: float):
    return a + (b - a) * t


def _colour_between(a, b, t: float):
    """A colour on the way from a to b; no colour counts as the other one, fully see-through (it fades in or out)."""
    if a is None and b is None:
        return None
    a = a or (*b[:3], 0)
    b = b or (*a[:3], 0)
    return tuple(round(_between(x, y, t)) for x, y in zip(a, b))


def shape_at(s: dict, t: float) -> dict:
    """A picture's shape at moment t of its move (0 = as drawn, 1 = at its `to`)."""
    end = s.get("to")
    if not end or t <= 0:
        return s
    if t >= 1:
        return end
    out = dict(s)
    for key in _NUMBERS:
        if key in s:
            out[key] = _between(s[key], end[key], t)
    if "points" in s:
        out["points"] = [(_between(a[0], b[0], t), _between(a[1], b[1], t)) for a, b in zip(s["points"], end["points"])]
    out["fill"] = _colour_between(s["fill"], end["fill"], t)
    out["stroke"] = _colour_between(s["stroke"], end["stroke"], t)
    return out


def picture_fit(d: dict, size: tuple[int, int] | None) -> tuple[tuple[int, int], float, tuple[int, int, int, int]]:
    """Where a picture goes in `size` pixels: whole and centred (its own box at CHARACTER_SIZE when no size is
    given). Returns the size, the pixels per unit and the pixel box its shapes are drawn in."""
    W, H = d["width"], d["height"]
    if size is None:
        k = config.CHARACTER_SIZE / max(W, H)
        size = (max(1, round(W * k)), max(1, round(H * k)))
    k = min(size[0] / W, size[1] / H)
    ox, oy = round((size[0] - W * k) / 2), round((size[1] - H * k) / 2)
    return size, k, (-ox, -oy, size[0] - ox, size[1] - oy)


def picture_base(d: dict, size: tuple[int, int] | None = None, supersample: int | None = None, paper=None):
    """What every frame of a moving picture starts from: its background (else `paper`, else nothing) with the
    shapes behind the first one that moves, painted once. Returns how many shapes that is, and the canvas."""
    size, k, box = picture_fit(d, size)
    S = supersample or DRAW_SUPERSAMPLE
    back = d["background"] or paper
    canvas = Image.new("RGBA", (size[0] * S, size[1] * S), tuple(back) if back else (0, 0, 0, 0))
    still = next((n for n, s in enumerate(d["shapes"]) if s["to"]), len(d["shapes"]))
    paint_shapes(canvas, d["shapes"][:still], box, k, S)
    return still, canvas


def picture_canvas(d: dict, size: tuple[int, int] | None = None, t: float = 0.0,
                   supersample: int | None = None, paper=None, base=None) -> Image.Image:
    """A checked picture at moment t of its move, still `supersample` times the size (picture_image shrinks it).
    `base` is picture_base's answer for the same size, supersample and paper (a clip's frames share it)."""
    size, k, box = picture_fit(d, size)
    S = supersample or DRAW_SUPERSAMPLE
    still, canvas = base if base is not None else picture_base(dict(d, shapes=[]), size, S, paper)
    if base is not None:
        canvas = canvas.copy()
    paint_shapes(canvas, [shape_at(s, t) for s in d["shapes"][still:]], box, k, S)
    return canvas


def picture_image(d: dict, size: tuple[int, int] | None = None, t: float = 0.0,
                  supersample: int | None = None, paper=None) -> Image.Image:
    """A checked picture at moment t of its move, whole inside `size` pixels (centred; its own box at
    CHARACTER_SIZE when no size is given), on its background, else on `paper`, else on nothing (transparent)."""
    S = supersample or DRAW_SUPERSAMPLE
    return picture_canvas(d, size, t, S, paper).reduce(S)   # an average of each pixel's samples: no halo


def picture_moments(seconds: float, fps: int) -> list[float]:
    """The moment (0 to 1) of each frame of a move: it starts and ends gently."""
    n = max(2, round(seconds * fps))
    return [(x * x * (3 - 2 * x)) for x in (i / (n - 1) for i in range(n))]


def picture_clip(d: dict, out: Path, size: tuple[int, int] | None = None, fps: int | None = None) -> Path:
    """A moving picture as a clip: it rests, moves over its seconds and rests; then, for "back", moves back (so the
    clip repeats without a jump), or, for "hold", stays on its last frame for PICTURE_HOLD seconds. The frames are
    drawn here and piped to FFmpeg."""
    if not d["seconds"]:
        raise ValueError("Nothing in this drawing moves")
    size, fps = size or (config.W, config.H), fps or config.FPS
    moments = picture_moments(d["seconds"], fps)
    before, after = round(PICTURE_REST[0] * fps), round(PICTURE_REST[1] * fps)
    back = d["play"] == "back"
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostats", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{size[0]}x{size[1]}", "-r", str(fps), "-i", "-", "-an"]
    if not back:
        played = (before + len(moments) + after) / fps
        cmd += ["-vf", f"tpad=stop_mode=clone:stop_duration={max(0.0, PICTURE_HOLD - played):.2f}"]
    cmd += [*config.ENCODE, str(out)]

    base = picture_base(d, size, PICTURE_SUPERSAMPLE, PICTURE_PAPER)

    def frame(t: float) -> bytes:   # (the paper is opaque, so the frame is shrunk as RGB: faster)
        canvas = picture_canvas(d, size, t, PICTURE_SUPERSAMPLE, PICTURE_PAPER, base)
        return canvas.convert("RGB").reduce(PICTURE_SUPERSAMPLE).tobytes()

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        kept = []
        first = frame(0.0)
        for _ in range(before):
            proc.stdin.write(first)
        for n, t in enumerate(moments, start=1):
            raw = first if n == 1 else frame(t)
            proc.stdin.write(raw)
            if back:
                kept.append(zlib.compress(raw, 1))
            if n % (2 * fps) == 0:
                common.log(f"  Drawing the move: {n} of {len(moments)} frames")
        for _ in range(after):
            proc.stdin.write(raw)
        for packed in reversed(kept[1:-1]) if back else ():   # the way back: the same frames, last to first
            proc.stdin.write(zlib.decompress(packed))
        proc.stdin.close()
        problem = proc.stderr.read().decode("utf-8", "replace")
        if proc.wait() != 0:
            raise RuntimeError(f"FFmpeg could not make the drawing's clip: {problem[-600:]}")
    except BrokenPipeError:
        problem = proc.stderr.read().decode("utf-8", "replace")
        proc.wait()
        raise RuntimeError(f"FFmpeg could not make the drawing's clip: {problem[-600:]}") from None
    finally:
        if proc.poll() is None:
            proc.kill()
    return out


def use_drawing(project: Path, i: int, drawing, shot: int = 1) -> dict:
    """Make scene i's drawing its visual: a picture (it gets the usual slow zoom), or a clip when it moves; its main
    visual, or extra shot number `shot`. Free: the app draws it."""
    from . import visuals
    d = clean_picture(drawing)
    folder = project / "drawings"
    folder.mkdir(exist_ok=True)
    stem = f"drawing_{i:02d}_{uuid.uuid4().hex[:6]}"
    if d["seconds"]:
        made = picture_clip(d, folder / f"{stem}.mp4")
    else:
        made = folder / f"{stem}.png"
        picture_image(d, (config.W, config.H), paper=PICTURE_PAPER).convert("RGB").save(made, "PNG")
    claude = d["by"] == "claude"
    asset = {"kind": "video" if d["seconds"] else "image", "url": "", "id": f"drawing:{stem}", "credit": "",
             "query": d["name"] or "Drawing", "source": "drawing",
             "provider": DRAW_MODEL if claude else "Your drawing",
             "license": "Drawn by Claude for this video (AI-generated)" if claude else "Drawn by you",
             "chosen": "drawing"}
    manifest = common.load_manifest(project)
    if shot > 1:
        if i >= len(manifest) or not manifest[i]:
            raise RuntimeError(f"Scene {i + 1} needs its main visual before extra shots")
        visuals.store_shot(project, manifest, i, shot, asset, copy_from=made)
    else:
        visuals.store_asset(project, manifest, i, asset, copy_from=made)
    common.log(f"Scene {i + 1} now shows the drawing “{d['name'] or 'Drawing'}”"
               + (f" ({d['seconds']:g} s of movement)" if d["seconds"] else "") + (f" as shot {shot}" if shot > 1 else ""))
    return asset


# What Claude is told when it draws a scene's picture (the Assistant's set_drawing gives the same shapes)
PICTURE_HELP = (
    'The drawing is {"name": a few words, "width": 1600, "height": 900, "background": a colour, "shapes": [...]}. '
    "Shapes are painted in order, the first at the back; x grows to the right and y down. A shape is one of: "
    '{"type": "rect", "x", "y", "w", "h", "r": the corners\' radius}; {"type": "ellipse", "cx", "cy", "rx", "ry"}; '
    '{"type": "circle", "cx", "cy", "r"}; {"type": "polygon", "points": [[x, y], ...]} (closed); {"type": "line", '
    '"points": [...]} (an open stroke; "arrow": "end", "start" or "both" gives it arrowheads); {"type": "text", "x", '
    '"y", "text": one short line, "size": the letters\' height, "anchor": "start", "middle" or "end" (where x is on '
    "the line; y is the middle of the letters)}. Every shape takes fill and stroke (#rrggbb, or #rrggbbaa for "
    "see-through: a beam of light, a shadow, glass), width (the stroke's), smooth: true (a curve through a "
    "polygon's or line's points) and rotate (degrees clockwise about its centre; text turns about its x, y). "
    'Movement: a shape with "to": {...} glides from its own values to those in to (any of cx, cy, rx, ry, x, y, w, '
    "h, r, rotate, width, size, points (as many as before), fill, stroke; a colour fades, and one ending in 00 "
    'disappears), over the drawing\'s "seconds" (1 to 12); "play": "back" goes there and back again and again (a '
    'demonstration), "hold" plays once and stays at the end. Shapes that move together each need their own to.')
PICTURE_ADVICE = """\
- Draw what the narration says, so that a viewer with the sound off still gets the point. Show things the way they \
are really used: a torch is held by a hand, a ball rests on the ground, a kettle sits on a stove.
- Compose for a 16:9 screen: one main subject, large, with generous margins (keep what matters at least 60 units \
from the edges). Leave the bottom 150 units free of anything important: captions appear there.
- Build each thing from several simple shapes: its body, its shaded side, a highlight. Use 20 to 120 shapes. Round \
what is round (ellipses, smooth polygons). Give outlines one width throughout (6 to 10), or none at all.
- Light: draw beams and glows as see-through polygons and ellipses, brighter at the source.
- Labels: few and short (1 to 3 words), size 40 to 64, beside what they name with a thin line or an arrow to it, \
never over the subject. No sentences, and no title that repeats the narration. Text never runs off the picture: a \
line of n letters is about 0.55 x n x size wide.
- Colours: a calm background, and 3 to 5 colours that stand out from it; the same colour for the same thing.
- Geometry is right: parts that touch share coordinates, an arrow ends at what it points to, a circle of light \
lies where the beam meets the surface, and a tilted beam makes a longer, dimmer oval.
- Movement only when the narration describes something changing, and then the change itself: what moves gets a \
to, with the same move worked out for every shape that takes part (a hand tilting a torch moves the torch's parts, \
the hand's and the beam's). A still picture is right for most scenes."""
PICTURE_SYSTEM = ("You draw the picture for one scene of a narrated explainer video. You do not describe it: you draw "
                  "it, as flat vector shapes that the app renders exactly. Answer with one JSON object and nothing "
                  "else.\n\n" + PICTURE_HELP + "\n\nHow to draw well:\n" + PICTURE_ADVICE)


def json_object(text: str) -> dict:
    """The JSON object in an answer (the text from its first { to its last })."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("The answer holds no JSON object")
    try:
        found = json.loads(text[start:end + 1])
    except ValueError as e:
        raise ValueError(f"The answer is not valid JSON ({e})") from None
    if not isinstance(found, dict):
        raise ValueError("The answer is not a JSON object")
    return found


def scene_drawing(project: Path, script: dict, i: int, hint: str = "") -> dict:
    """Claude's drawing for scene i (a diagram, a labelled explainer or a simple illustration; with a move when the
    scene shows something changing), as tidy_picture keeps it. A drawing that cannot be used is sent back once with
    what is wrong. Paid: one Claude call, or two (task "draw")."""
    from . import claude
    scenes = script["scenes"]
    scene = scenes[i]
    meta = common.load_meta(project)
    channel = channels.get_channel(meta.get("channel"))
    visual = scene.get("visual") or {}

    def said(k: int) -> str:
        return " ".join(str(scenes[k].get("narration") or "").split()) if 0 <= k < len(scenes) else ""
    lines = [f"Video: {script.get('title') or meta.get('title') or ''}",
             f"For: {channels.AGES.get(channels.video_age(meta, channel), 'a general audience')}",
             f"The scene's narration: “{said(i)}”" if said(i) else "The scene has no narration: it is a silent pause."]
    if said(i - 1):
        lines.append(f"Said just before it: “{said(i - 1)[:300]}”")
    if said(i + 1):
        lines.append(f"Said just after it: “{said(i + 1)[:300]}”")
    if (scene.get("callout") or {}).get("text"):
        lines.append(f"Already shown as text over the picture (do not repeat it): “{scene['callout']['text']}”")
    if visual.get("prompt") or visual.get("query"):
        lines.append(f"The picture the script asks for: {visual.get('prompt') or visual.get('query')}")
    if visual.get("motion"):
        lines.append(f"How the script has it move: {visual['motion']}")
    if hint.strip():
        lines.append(f"What the creator asks for: {' '.join(hint.split())[:600]}")
    system = PICTURE_SYSTEM + (f"\n\nThe look of this channel's drawings: {config.DRAWING_STYLE}" if config.DRAWING_STYLE else "")
    system += f"\n\nA move takes {config.DRAWING_SECONDS:g} seconds unless the scene needs another length."
    model = claude.task_model("draw")
    messages = [{"role": "user", "content": "\n".join(lines)}]
    problem = ""
    for attempt in (1, 2):
        resp = claude.claude_answer(model, system, messages, max_tokens=PICTURE_TOKENS, task="draw",
                                    doing=f"draw scene {i + 1}'s picture")
        try:
            found = json_object(claude.response_text(resp))
            return tidy_picture(dict(found, by="claude", name=found.get("name") or f"Scene {i + 1}"))
        except ValueError as e:
            problem = str(e)
            common.log(f"  Claude's drawing could not be used ({problem[:200]})" + ("; asking once more" if attempt == 1 else ""))
            messages += [{"role": "assistant", "content": resp.content},
                         {"role": "user", "content": f"That drawing cannot be used: {problem[:500]}. Answer again with "
                                                     "the whole corrected JSON object and nothing else."}]
    raise RuntimeError(f"Claude's drawing for scene {i + 1} could not be used: {problem[:300]}")
