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
import re
import subprocess
import uuid
import zlib
from pathlib import Path

from PIL import Image, ImageChops, ImageColor, ImageDraw

from . import channels, common, config, editor, voice

DRAW_TYPES = ("ellipse", "circle", "rect", "polygon", "line", "text")
DRAW_ANCHORS = ("start", "middle", "end")   # where a text's x is on its line
DRAW_ARROWS = ("", "end", "start", "both")  # which ends of a line have an arrowhead
DRAW_TEXT_MAX = 120          # characters of one text (a single line)
DRAW_MAX_PARTS = 24          # parts in one drawing (a rig takes up to editor.MAX_PARTS)
DRAW_MAX_SHAPES = 400        # shapes in the whole drawing, the mouth's included
DRAW_MAX_POINTS = 200        # points of one polygon or line
DRAW_MAX_CUTS = 64           # ways of the eraser one filled shape keeps (the drawing tool stops at 40, then tidies them)
DRAW_CUT_SHAPES = ("ellipse", "circle", "rect", "polygon")   # the shapes the eraser rubs a part out of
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


def _cuts(what: str, value, kind: str, W: float, H: float) -> list[dict]:
    """What the drawing tool's eraser rubbed out of a filled shape (TASK-111), checked: each cut is the eraser's way
    over the shape (points, and width: how wide the eraser was) and the shape's own box at that time (box: x0, y0,
    x1, y1), in the drawing's units and in the shape's own frame, before it is turned. Painted, the ways are left
    out. A cut lies in its box as the shape lies in its own, so a shape that is moved or resized takes its cuts
    along."""
    if kind not in DRAW_CUT_SHAPES:
        raise ValueError(f"{what}: only a rect, an ellipse, a circle or a polygon has cuts")
    if not isinstance(value, list) or len(value) > DRAW_MAX_CUTS:
        raise ValueError(f"{what}: cuts is a list of up to {DRAW_MAX_CUTS} ways the eraser went")
    big, cuts = max(W, H), []

    def far(label: str, v) -> float:   # (the eraser also goes past a shape, and past the picture's edge)
        return _number(label, v, -2 * big, 3 * big)

    for i, c in enumerate(value, start=1):
        name = f"{what}'s cut {i}"
        if not isinstance(c, dict) or set(c) - {"points", "width", "box"}:
            raise ValueError(f"{name} is an object with points, width and box")
        pts, box = c.get("points"), c.get("box")
        if not isinstance(pts, list) or not 1 <= len(pts) <= DRAW_MAX_POINTS or not all(
                isinstance(q, (list, tuple)) and len(q) == 2 for q in pts):
            raise ValueError(f"{name}: points is a list of 1 to {DRAW_MAX_POINTS} [x, y] pairs")
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            raise ValueError(f"{name}: box is [x0, y0, x1, y1], the shape's own box when it was rubbed")
        x0, y0, x1, y1 = (far(f"{name}'s box", v) for v in box)
        if x1 - x0 < 0.05 or y1 - y0 < 0.05:
            raise ValueError(f"{name}: box is [x0, y0, x1, y1] with x1 past x0 and y1 past y0")
        cuts.append({"points": [(far(f"{name}'s point {n}", q[0]), far(f"{name}'s point {n}", q[1]))
                                for n, q in enumerate(pts, start=1)],
                     "width": _number(f"{name}'s width", c.get("width"), 0.1, big), "box": (x0, y0, x1, y1)})
    return cuts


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
    if s.get("cuts"):
        out["cuts"] = _cuts(what, s["cuts"], kind, W, H)
    return out


def _shapes(what: str, value, W: float, H: float) -> list[dict]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{what}: shapes is a list of at least one shape")
    return [clean_shape(f"{what}'s shape {i + 1}", s, W, H) for i, s in enumerate(value)]


def clean_drawing(spec) -> dict:
    """A drawing, checked (a mistake names the part and shape): {name, width, height, parts: [{name, shapes,
    pivot, parent, mouth: {small, open, round} or None, auto (the mouth was given as "auto": drawn closed, and
    auto_mouth opens it), id (the rig part it was before, when a character is drawn again)}], poses: {name: {part
    name: {rot, dx, dy}}}, voice (as kept, or "" to be given one), voice_name}."""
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
        mouth, auto = None, isinstance(p.get("mouth"), (str, bool)) and p.get("mouth") in ("auto", True)
        if auto:   # (TASK-101: drawn closed in the drawing tool; the app opens it)
            mouth = auto_mouth(shapes)
        elif p.get("mouth"):
            m = p["mouth"]
            if not isinstance(m, dict) or set(m) - set(editor.MOUTH_SHAPES) or not all(k in m for k in editor.MOUTH_SHAPES):
                raise ValueError(f"{what}: mouth gives the shapes of each of {', '.join(editor.MOUTH_SHAPES)} "
                                 "(the part's own shapes are the closed mouth)")
            mouth = {k: _shapes(f"{what}'s {k} mouth", m[k], W, H) for k in editor.MOUTH_SHAPES}
        count += len(shapes) + sum(len(v) for v in (mouth or {}).values())
        pivot = _point(f"{what}'s pivot", p["pivot"], W, H) if p.get("pivot") is not None else None
        parts.append({"name": pname, "shapes": shapes, "mouth": mouth, "pivot": pivot, "auto": auto,
                      "id": " ".join(str(p.get("id") or "").split())[:32] or None,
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


def raw_box(s: dict) -> tuple[float, float, float, float]:
    """A checked shape's own box before it is turned: an ellipse's, a rect's, the box of a polygon's points (the
    drawing tool's rawBox). A cut is laid from its own box onto this one."""
    if s["type"] in ("ellipse", "circle"):
        return s["cx"] - s["rx"], s["cy"] - s["ry"], s["cx"] + s["rx"], s["cy"] + s["ry"]
    if s["type"] == "rect":
        return s["x"], s["y"], s["x"] + s["w"], s["y"] + s["h"]
    xs, ys = [p[0] for p in s["points"]], [p[1] for p in s["points"]]
    return min(xs), min(ys), max(xs), max(ys)


def cut_ways(s: dict) -> list[list[tuple[float, float]]]:
    """What is rubbed out of a checked shape, as outlines in the drawing's units, where the shape is shown: for
    each step of the eraser's way the stretch its round tip covered (a dab is a disc), laid from the cut's box
    onto the shape's own and turned with the shape."""
    b = raw_box(s)
    cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    a = math.radians(s["rotate"])
    ca, sa = math.cos(a), math.sin(a)
    ways = []
    for c in s["cuts"]:
        x0, y0, x1, y1 = c["box"]
        fx, fy, half = (b[2] - b[0]) / (x1 - x0), (b[3] - b[1]) / (y1 - y0), c["width"] / 2

        def place(x: float, y: float, fx=fx, fy=fy, x0=x0, y0=y0) -> tuple[float, float]:
            px, py = b[0] + (x - x0) * fx, b[1] + (y - y0) * fy
            return cx + ca * (px - cx) - sa * (py - cy), cy + sa * (px - cx) + ca * (py - cy)

        pts = c["points"]
        for i, q in enumerate(pts):
            p = pts[i - 1] if i else q
            if (p[0], p[1]) == (q[0], q[1]):
                if len(pts) > 1:
                    continue   # (a way's first place, or one it stayed at: the steps on either side cover it)
                ring = [(q[0] + half * math.cos(math.pi * n / 16), q[1] + half * math.sin(math.pi * n / 16))
                        for n in range(32)]
            else:   # round the far end, back along the other side, round the near end
                way = math.atan2(q[1] - p[1], q[0] - p[0])
                ring = [(q[0] + half * math.cos(way - math.pi / 2 + math.pi * n / 16),
                         q[1] + half * math.sin(way - math.pi / 2 + math.pi * n / 16)) for n in range(17)]
                ring += [(p[0] + half * math.cos(way + math.pi / 2 + math.pi * n / 16),
                          p[1] + half * math.sin(way + math.pi / 2 + math.pi * n / 16)) for n in range(17)]
            ways.append([place(x, y) for x, y in ring])
    return ways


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


def _paint_cut(canvas: Image.Image, s: dict, box: tuple[int, int, int, int], k: float, S: int) -> None:
    """A shape with part of it rubbed out: painted whole on a layer of its own size, the eraser's ways cleared
    from that layer, and what is left blended into the canvas."""
    plain = {key: v for key, v in s.items() if key != "cuts"}
    u = shapes_box([[plain]])
    x0, y0 = max(box[0], math.floor(u[0] * k) - 1), max(box[1], math.floor(u[1] * k) - 1)
    x1, y1 = min(box[2], math.ceil(u[2] * k) + 1), min(box[3], math.ceil(u[3] * k) + 1)
    if x1 <= x0 or y1 <= y0:
        return   # (all of it is off the canvas)
    layer = Image.new("RGBA", ((x1 - x0) * S, (y1 - y0) * S), (0, 0, 0, 0))
    paint_shapes(layer, [plain], (x0, y0, x1, y1), k, S)
    left = Image.new("L", layer.size, 255)
    pen = ImageDraw.Draw(left)
    for way in cut_ways(s):
        pen.polygon([((x * k - x0) * S, (y * k - y0) * S) for x, y in way], fill=0)
    layer.putalpha(ImageChops.multiply(layer.getchannel("A"), left))
    canvas.alpha_composite(layer, dest=((x0 - box[0]) * S, (y0 - box[1]) * S))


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
        if s.get("cuts"):   # (TASK-111: what the eraser rubbed out of it is left unpainted)
            _paint_cut(canvas, s, box, k, S)
            continue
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


def part_place(p: dict, k: float, Wp: int, Hp: int) -> tuple[tuple, tuple, dict]:
    """Where a checked part lands in its rig: the box of its shapes in the drawing's units (a mouth's other shapes
    included), the pixels its picture covers at k pixels a unit, and its place as the rig keeps it ({x, y}: its
    middle, and w: its width, in % of the rig's Wp x Hp box)."""
    drawings = [p["shapes"], *([p["mouth"][m] for m in editor.MOUTH_SHAPES] if p["mouth"] else [])]
    units = shapes_box(drawings)
    box = (math.floor(units[0] * k) - 1, math.floor(units[1] * k) - 1, math.ceil(units[2] * k) + 1, math.ceil(units[3] * k) + 1)
    bw, bh = box[2] - box[0], box[3] - box[1]
    return units, box, {"x": round((box[0] + bw / 2) / Wp * 100, 3), "y": round((box[1] + bh / 2) / Hp * 100, 3),
                        "w": round(bw / Wp * 100, 3)}


# Starter poses (TASK-104): a character drawn by hand has none, so the app finds a few from its parts' names
STARTER_LIMBS = {"arm": ("arm", "hand", "wing", "paw", "flipper"), "leg": ("leg", "foot", "feet"),
                 "head": ("head", "face")}
STARTER_STEP = 20.0     # degrees a leg swings each way in a stride
STARTER_SWING = 12.0    # degrees an arm swings against it
STARTER_NOD = 8.0       # degrees the head tips
STARTER_JUMP = 0.06     # how far the whole character rises, of the drawing's height


def starter_poses(d: dict) -> dict:
    """Poses for a character drawn by hand (a checked drawing), found from its parts' names, pivots and places, in
    the names Claude's characters use, so a storyboard can ask for them: wave (the arm furthest right goes up),
    cheer (two arms or more), step_a and step_b (two legs side by side, as seen from the front: one steps out, then
    the other, the far arm with it; legs that overlap, or more than two: a stride each way, the arms swinging
    against it), nod (the head) and jump (everything that follows nothing rises). An arm is a part with arm, hand, wing,
    paw or flipper in its name, a leg has leg, foot or feet, a head has head or face; a part that follows another
    of its kind (a forearm, a foot) moves with it. As clean_drawing gives poses: {pose: {part name: {rot, dx,
    dy}}}, the drawing's units. jump is always there."""
    H = d["height"]

    def limbs(kind: str) -> list[dict]:
        words = STARTER_LIMBS[kind]
        found = [p for p in d["parts"] if not p["mouth"]
                 and any(w in words or w.rstrip("s") in words for w in re.sub(r"[^a-z]+", " ", p["name"].lower()).split())]
        names = {p["name"] for p in found}
        return [p for p in found if p["parent"] not in names]

    def reach(p: dict) -> tuple[float, float, float]:   # where it turns (x), and the way it points from there
        x0, y0, x1, y1 = shapes_box([p["shapes"]])
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        px, py = p["pivot"] or (cx, cy)
        return px, cx - px, cy - py

    x0, _, x1, _ = shapes_box([p["shapes"] for p in d["parts"]])
    middle = (x0 + x1) / 2

    def lift(p: dict, short: float) -> float:
        """Degrees (clockwise) that raise an arm to `short` degrees of straight up, the way it leans; one that
        hangs straight down goes out from the character's middle."""
        px, vx, vy = reach(p)
        length = math.hypot(vx, vy)
        off = math.degrees(math.acos(max(-1.0, min(1.0, -vy / length)))) if length > 1e-6 else 180.0
        leans = length > 1e-6 and abs(vx) > 0.15 * length
        side = (1 if vx > 0 else -1) if leans else (1 if px >= middle else -1)
        return round(-side * max(15.0, min(165.0, off - short)), 1)

    def turn(rot: float) -> dict:
        return {"rot": rot, "dx": 0.0, "dy": 0.0}

    arms = sorted(limbs("arm"), key=lambda p: reach(p)[0])
    legs = sorted(limbs("leg"), key=lambda p: reach(p)[0])
    heads = limbs("head")
    poses = {}
    if arms:
        poses["wave"] = {arms[-1]["name"]: turn(lift(arms[-1], 30.0))}
    if len(arms) > 1:
        poses["cheer"] = {p["name"]: turn(lift(p, 20.0)) for p in arms}
    if len(legs) > 1:
        def wide(p: dict) -> float:
            box = shapes_box([p["shapes"]])
            return box[2] - box[0]

        def out(p: dict, by: float) -> dict:   # away from the character's middle
            return turn(by if reach(p)[0] < middle else -by)

        if len(legs) == 2 and reach(legs[1])[0] - reach(legs[0])[0] > 0.6 * (wide(legs[0]) + wide(legs[1])) / 2:
            poses["step_a"] = {legs[0]["name"]: out(legs[0], STARTER_STEP)}   # (crossing them would look like a fall)
            poses["step_b"] = {legs[1]["name"]: out(legs[1], STARTER_STEP)}
            if len(arms) > 1:
                poses["step_a"][arms[-1]["name"]] = out(arms[-1], STARTER_SWING)
                poses["step_b"][arms[0]["name"]] = out(arms[0], STARTER_SWING)
        else:
            for name, way in (("step_a", 1.0), ("step_b", -1.0)):
                poses[name] = {p["name"]: turn(way * (STARTER_STEP if i % 2 == 0 else -STARTER_STEP))
                               for i, p in enumerate(legs)}
                if len(arms) > 1:
                    poses[name].update({p["name"]: turn(way * (-STARTER_SWING if i % 2 == 0 else STARTER_SWING))
                                        for i, p in enumerate(arms)})
    if heads:
        poses["nod"] = {heads[0]["name"]: turn(STARTER_NOD)}
    poses["jump"] = {p["name"]: {"rot": 0.0, "dx": 0.0, "dy": -round(STARTER_JUMP * H, 2)}
                     for p in d["parts"] if not p["parent"]}
    return poses


def draw_character(project: Path, spec, job_id: str | None = None, by: str = "claude",
                   replace: str | None = None) -> tuple[str, dict]:
    """A drawing (as clean_drawing takes it) into the project's edit as a character rig: each part's picture
    (and a mouth's other shapes) as the edit's own transparent pictures, cropped to the part, the rig placing them
    as drawn, turning each about its pivot and following its parent, with the drawing's poses, and its voice: the
    drawing's, else one of CHARACTER_VOICES that neither the narrator nor another character of the edit speaks in.
    `by`: "claude" (the Assistant's drawing, AI-generated) or "you" (drawn in the app's drawing tool, TASK-101).
    A character drawn by "you" comes without poses: with DRAW_STARTER_POSES it gets starter_poses' (TASK-104), when
    it is first drawn and when it is drawn again while it has none.
    `replace`: the id of a rig drawn here before, to draw it again in place. Its clips, its voice and its saved
    poses stay; a part that names the rig part it was (`id`) keeps that id, so the poses still move it; the old
    parts' pictures leave the edit unless something else shows them; and it is the earlier drawing's `by` that
    counts. The drawing is kept beside the edit (drawn_path), so the drawing tool can open it again. One new
    revision. Returns the rig's asset id and the saved document."""
    d = clean_drawing(spec)
    W, H = d["width"], d["height"]
    k = config.CHARACTER_SIZE / max(W, H)   # pixels per unit
    Wp, Hp = max(1, round(W * k)), max(1, round(H * k))
    dest_dir = project / editor.EDITOR_DIR / "media"
    dest_dir.mkdir(parents=True, exist_ok=True)
    made: list[Path] = []
    try:
        with editor.editor_lock(project):
            doc = editor.load_document(project)
            if doc is None:
                raise ValueError("This video has no edit yet; open the editor first")
            old = None
            if replace:
                old, kept = doc["assets"].get(replace), read_drawn(project, replace)
                if not old or old["kind"] != "rig" or not kept or not isinstance(kept.get("parts"), list):
                    raise ValueError("That character was not drawn in the app, so it cannot be drawn again")
                by = kept.get("by") or by
            mine = by == "you"
            who = "you" if mine else DRAW_MODEL
            prov = ({"provider": YOUR_DRAWING, "chosen": "upload", "text": "Your drawing · drawn in the app"} if mine
                    else {"provider": DRAW_MODEL, "chosen": "ai", "text": f"Drawn by {DRAW_MODEL} · AI-generated",
                          "ai": {"model": DRAW_MODEL, "drawn": True, "job": job_id}})

            def picture(img: Image.Image, label: str) -> str:
                aid = editor.new_id()
                dest = dest_dir / f"{aid}.png"
                img.save(dest, "PNG")
                made.append(dest)
                asset = editor.describe_asset(dest, "image", label)
                asset["file"] = dest.relative_to(project).as_posix()
                asset["meta"] = f"Part of {d['name']} · drawn by {who}"
                asset["prov"] = dict(prov)
                doc["assets"][aid] = asset
                return aid

            # A part's id in the rig: the one it had (a rig drawn again), else the next free p<n>
            before = {p["id"] for p in (old or {}).get("parts", [])}
            ids, used = {}, set()
            for p in d["parts"]:
                if p["id"] in before and p["id"] not in used:
                    ids[p["name"]] = p["id"]
                    used.add(p["id"])
            n = 0
            for p in d["parts"]:
                if p["name"] not in ids:
                    n += 1
                    while f"p{n}" in used or f"p{n}" in before:
                        n += 1
                    ids[p["name"]] = p["id"] = f"p{n}"
                    used.add(f"p{n}")
            parts = []
            for p in d["parts"]:
                (x0, y0, x1, y1), box, place = part_place(p, k, Wp, Hp)
                bw, bh = box[2] - box[0], box[3] - box[1]
                label = f"{d['name']} · {p['name']}"
                part = {"id": ids[p["name"]], "name": p["name"],
                        "asset": picture(render_shapes(p["shapes"], box, k), label), **place,
                        "parent": ids.get(p["parent"]) if p["parent"] else None}
                px, py = p["pivot"] if p["pivot"] else ((x0 + x1) / 2, (y0 + y1) / 2)
                part["px"] = round(min(200.0, max(-100.0, (px * k - box[0]) / bw * 100)), 3)
                part["py"] = round(min(200.0, max(-100.0, (py * k - box[1]) / bh * 100)), 3)
                if p["mouth"]:
                    part["shapes"] = {m: picture(render_shapes(p["mouth"][m], box, k), f"{label} · {m}")
                                      for m in editor.MOUTH_SHAPES}
                parts.append(part)
            def as_rig(named: dict) -> dict:   # a drawing's poses (part names, its units) as a rig keeps them
                return {name: {ids[pname]: {"rot": round(m["rot"], 3), "dx": round(m["dx"] / W * 100, 3),
                                            "dy": round(m["dy"] / H * 100, 3)} for pname, m in moves.items()}
                        for name, moves in named.items()}

            starters = mine and config.DRAW_STARTER_POSES
            if old:   # its saved poses stay, for the parts that are still there
                poses = {name: {pid: move for pid, move in moves.items() if pid in used}
                         for name, moves in (old.get("poses") or {}).items()}
                if starters and not old.get("poses"):   # (one drawn before there were starter poses, or left without)
                    poses = as_rig(starter_poses(d))
            else:
                poses = as_rig(d["poses"] or (starter_poses(d) if starters else {}))
            rid = replace or editor.new_id()
            rig = {"kind": "rig", "added": (old or {}).get("added") or editor.now_stamp(), "file": "",
                   "name": d["name"], "width": Wp, "height": Hp, "alpha": True,
                   "meta": editor.rig_meta(len(parts), f"drawn by {who}"), "parts": parts, "poses": poses,
                   "prov": dict(prov, text="Character rig · your drawing" if mine
                                else f"Character rig · drawn by {DRAW_MODEL} · AI-generated")}
            doc["assets"][rid] = rig
            if old:
                if old.get("voice"):
                    rig["voice"] = old["voice"]
                mouth_part = next((p["id"] for p in parts if p.get("shapes")), None)
                for c in doc["clips"]:
                    if c.get("asset") != rid:
                        continue
                    c.pop("saved", None)   # (the library holds the earlier drawing: it can be saved again)
                    if c.get("mouth") and c["mouth"]["part"] not in used:
                        if mouth_part:
                            c["mouth"]["part"] = mouth_part
                        else:
                            c.pop("mouth")
                forget_pictures(doc, [p["asset"] for p in old["parts"]]
                                + [sid for p in old["parts"] for sid in (p.get("shapes") or {}).values()])
            else:
                speaks_in = {"id": d["voice"], "name": d["voice_name"]} if d["voice"] else None
                if speaks_in is None:   # one of its own (TASK-081), so no two characters sound alike
                    taken = [a["voice"]["id"] for a in doc["assets"].values() if (a.get("voice") or {}).get("id")]
                    picked = voice.pick_character_voice(voice.video_voice(project)["id"], taken)
                    speaks_in = {"id": picked["id"], "name": picked["name"]} if picked else None
                if speaks_in:
                    rig["voice"] = speaks_in
            doc = editor.save_document(project, doc, None)
            keep_drawn(project, rid, tidy_drawing(d, "you" if mine else "claude"))
    except Exception:
        for path in made:   # nothing half-made is left in the video's folder
            path.unlink(missing_ok=True)
        raise
    common.log(f"Drew {d['name']}{' again' if old else ''}: {len(parts)} part(s), {len(poses)} pose(s)")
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
    if s.get("cuts"):   # what the eraser rubbed out of it
        out["cuts"] = [{"points": [[_tidy(x), _tidy(y)] for x, y in c["points"]], "width": _tidy(c["width"]),
                        "box": [_tidy(v) for v in c["box"]]} for c in s["cuts"]]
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
        return " ".join(common.without_pauses(scenes[k].get("narration")).split()) if 0 <= k < len(scenes) else ""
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


# ---------------------------------------------------------------------------- drawn by hand (TASK-101)
# The app's drawing tool (webui/draw.js) makes the same shapes. A picture or a character drawn there joins the edit
# as pictures this module renders, and its JSON is kept beside the edit so the tool can open it and change it.
DRAWN_DIR = "drawings"       # under editor/: <asset id>.json for each picture or character drawn in the app
MOUTH_INSIDE = "#5b1f2a"     # the inside of a mouth the app opens by itself
MOUTH_SIZES = {"small": (0.40, 0.13), "open": (0.44, 0.30), "round": (0.26, 0.29)}   # (half width, half height) × the closed mouth's width
BACKDROP_SIDE = 1920         # the longer side, in pixels, of a drawn picture that has a background
YOUR_DRAWING = "Your drawing"


def auto_mouth(shapes: list[dict]) -> dict:
    """The open shapes of a mouth drawn closed (checked shapes): a small, an open and a round ellipse about the
    closed mouth's middle, sized by its width, outlined in its own line's colour and width."""
    x0, y0, x1, y1 = shapes_box([shapes])
    wide, cx, cy = max(x1 - x0, 1.0), (x0 + x1) / 2, (y0 + y1) / 2
    first = shapes[0]
    ink = first["stroke"] if first["stroke"] and first["width"] else first["fill"] or (0, 0, 0, 255)
    width = min(max(first["width"] or wide / 12, wide / 40), wide / 6)
    inside = (*ImageColor.getrgb(MOUTH_INSIDE)[:3], 255)
    return {name: [{"type": "ellipse", "cx": cx, "cy": cy, "rx": max(0.1, wide * MOUTH_SIZES[name][0]),
                    "ry": max(0.1, wide * MOUTH_SIZES[name][1]), "fill": inside, "stroke": ink, "width": width,
                    "smooth": False, "rotate": 0.0}] for name in editor.MOUTH_SHAPES}


def tidy_drawing(d: dict, by: str) -> dict:
    """A checked character drawing as it is kept beside the edit and sent to the drawing tool: each part's shapes,
    its rig id, its mouth ("auto" when the app opens it, else its three drawn shapes), its pivot and what it
    follows; and who drew it ("you" or "claude")."""
    parts = []
    for p in d["parts"]:
        kept = {"name": p["name"], "shapes": [tidy_shape(s) for s in p["shapes"]]}
        if p.get("id"):
            kept["id"] = p["id"]
        if p["mouth"]:
            kept["mouth"] = "auto" if p.get("auto") else {m: [tidy_shape(s) for s in p["mouth"][m]]
                                                          for m in editor.MOUTH_SHAPES}
        if p["pivot"]:
            kept["pivot"] = [_tidy(p["pivot"][0]), _tidy(p["pivot"][1])]
        if p["parent"]:
            kept["parent"] = p["parent"]
        parts.append(kept)
    return {"name": d["name"], "width": _tidy(d["width"]), "height": _tidy(d["height"]), "by": by, "parts": parts}


def drawn_path(project: Path, aid: str) -> Path:
    return Path(project) / editor.EDITOR_DIR / DRAWN_DIR / f"{aid}.json"


def keep_drawn(project: Path, aid: str, kept: dict) -> None:
    path = drawn_path(project, aid)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(kept, ensure_ascii=False), encoding="utf-8")


def read_drawn(project: Path, aid: str) -> dict | None:
    try:
        kept = json.loads(drawn_path(project, aid).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return kept if isinstance(kept, dict) else None


def drawn_ids(project: Path, doc: dict | None) -> list[str]:
    """The edit's pictures and characters that were drawn in the app: the ones the drawing tool can open again."""
    folder = Path(project) / editor.EDITOR_DIR / DRAWN_DIR
    if not doc or not folder.is_dir():
        return []
    have = {p.stem for p in folder.glob("*.json")}
    return sorted(aid for aid, a in doc["assets"].items()
                  if aid in have and a["kind"] in ("image", "rig") and not a.get("pictures"))


def forget_pictures(doc: dict, aids: list[str]) -> None:
    """Take pictures out of the edit's assets, unless a clip, a rig or a flip-book still shows them (their files
    stay: an earlier revision may show them)."""
    shown = {c.get("asset") for c in doc["clips"]}
    for a in doc["assets"].values():
        shown.update(p["asset"] for p in a.get("parts") or [])
        shown.update(sid for p in a.get("parts") or [] for sid in (p.get("shapes") or {}).values())
        shown.update(a.get("pictures") or [])
    for aid in set(aids) - shown:
        doc["assets"].pop(aid, None)


def placed_shape(s: dict, f: float, c0: tuple[float, float], c1: tuple[float, float]) -> dict:
    """A kept shape (as tidy_shape writes it) grown f times about c0, which lands on c1."""
    def at(x: float, y: float) -> tuple[float, float]:
        return c1[0] + (x - c0[0]) * f, c1[1] + (y - c0[1]) * f

    out = dict(s)
    if isinstance(s.get("points"), list):
        out["points"] = [list(at(x, y)) for x, y in s["points"]]
    for a, b in (("cx", "cy"), ("x", "y")):
        if a in s:
            out[a], out[b] = at(s[a], s[b])
    for key in ("rx", "ry", "r", "w", "h", "width", "size"):
        if isinstance(s.get(key), (int, float)) and not isinstance(s[key], bool):
            out[key] = s[key] * f
    return out


def as_placed(part: dict, drew: dict, at: dict, k: float, Wp: int, Hp: int, W: float, H: float) -> dict:
    """A kept part's shapes (and a drawn mouth's) moved and resized the way the Inspector has moved and resized
    the part since it was drawn (TASK-104), so the drawing tool shows the character as the edit does and drawing it
    again keeps that: {shapes, mouth}. {} when the part is where it was drawn, within a pixel and a half, or when
    the change would take a shape out of the drawing's reach (it then opens as drawn). `drew` is the part as
    clean_drawing reads it, `at` the rig's part."""
    _, _, was = part_place(drew, k, Wp, Hp)
    near_x, near_y = 150 / Wp, 150 / Hp   # a pixel and a half, in % of the box
    resized = abs(at["w"] - was["w"]) > 2 * near_x
    if not resized and abs(at["x"] - was["x"]) <= near_x and abs(at["y"] - was["y"]) <= near_y:
        return {}
    f = at["w"] / was["w"] if resized else 1.0
    c0 = (was["x"] / 100 * Wp / k, was["y"] / 100 * Hp / k)
    c1 = (at["x"] / 100 * Wp / k, at["y"] / 100 * Hp / k)

    def move(shapes: list) -> list:
        return [tidy_shape(clean_shape("A shape", placed_shape(s, f, c0, c1), W, H)) for s in shapes]

    try:
        out = {"shapes": move(part["shapes"])}
        if isinstance(part.get("mouth"), dict):
            out["mouth"] = {m: move(v) for m, v in part["mouth"].items()}
    except (ValueError, TypeError, KeyError):
        return {}
    return out


def kept_drawing(project: Path, doc: dict | None, aid: str) -> tuple[str, dict]:
    """The drawing behind a picture or a character of the edit that was drawn in the app, for the drawing tool:
    ("picture" or "character", its JSON). A character's parts come in the rig's order, with the names, pivots and
    parents the Inspector has given them since, and where the Inspector has moved or resized a part, its shapes
    moved and resized the same (as_placed): the tool shows the character as the edit does. Raises ValueError when
    there is no drawing to open."""
    asset = ((doc or {}).get("assets") or {}).get(aid)
    kept = read_drawn(project, aid) if asset else None
    if not kept:
        raise ValueError("That was not drawn in the app, so there is no drawing to open")
    if asset["kind"] == "image" and isinstance(kept.get("shapes"), list):
        return "picture", kept
    if asset["kind"] != "rig" or not isinstance(kept.get("parts"), list):
        raise ValueError("That was not drawn in the app, so there is no drawing to open")
    mine = {p.get("id"): p for p in kept["parts"] if isinstance(p, dict)}
    Wp, Hp = asset["width"], asset["height"]
    W, H = float(kept.get("width") or Wp), float(kept.get("height") or Hp)
    k = max(Wp, Hp) / max(W, H)   # (as draw_character took it: the longer side is CHARACTER_SIZE pixels)
    try:   # each part as it was drawn, to see what the Inspector has moved or resized since
        drew = {p["id"]: p for p in clean_drawing(kept)["parts"]}
    except ValueError:
        drew = {}
    names = {p["id"]: p.get("name") or p["id"] for p in asset["parts"]}
    parts = []
    for p in asset["parts"]:
        if p["id"] not in mine:
            raise ValueError(f"The part {names[p['id']]} was not drawn in the app, so this character cannot be "
                             "opened in the drawing tool")
        pic = doc["assets"].get(p["asset"]) or {}
        bw = p["w"] / 100 * Wp
        bh = bw * (pic.get("height") or 1) / (pic.get("width") or 1)
        left, top = p["x"] / 100 * Wp - bw / 2, p["y"] / 100 * Hp - bh / 2
        part = dict(mine[p["id"]], name=names[p["id"]],
                    pivot=[_tidy((left + p["px"] / 100 * bw) / k), _tidy((top + p["py"] / 100 * bh) / k)])
        part.pop("parent", None)
        if p.get("parent") in names:
            part["parent"] = names[p["parent"]]
        if p["id"] in drew:
            part.update(as_placed(part, drew[p["id"]], p, k, Wp, Hp, W, H))
        parts.append(part)
    return "character", dict(kept, name=asset.get("name") or kept.get("name") or "", parts=parts)


def draw_item(project: Path, spec, replace: str | None = None) -> tuple[str, dict]:
    """A picture drawn in the app's drawing tool (as clean_picture takes it) into the project's edit. Without a
    background it is cut out around its shapes and see-through, CHARACTER_SIZE pixels on its longer side: an item,
    or a one-piece character, to place over a scene. With a background it is the whole canvas, BACKDROP_SIDE pixels
    on its longer side: a backdrop. A move is left out: this picture is a still. `replace`: the id of a picture
    drawn here before, to draw it again in place (its clips show the new one). The drawing is kept beside the edit
    (drawn_path). One new revision. Returns the asset id and the saved document."""
    kept = tidy_picture(spec)
    for s in kept["shapes"]:
        s.pop("to", None)
    kept.pop("seconds", None)
    kept.pop("play", None)
    kept["by"] = "you"
    d = clean_picture(kept)
    W, H = d["width"], d["height"]
    if d["background"]:
        k = BACKDROP_SIDE / max(W, H)
        img = picture_image(d, (max(1, round(W * k)), max(1, round(H * k))), supersample=2).convert("RGB")
    else:
        x0, y0, x1, y1 = shapes_box([d["shapes"]])
        k = config.CHARACTER_SIZE / max(x1 - x0, y1 - y0, 1.0)
        box = (math.floor(x0 * k) - 1, math.floor(y0 * k) - 1, math.ceil(x1 * k) + 1, math.ceil(y1 * k) + 1)
        img = render_shapes(d["shapes"], box, k)
    dest_dir = project / editor.EDITOR_DIR / "media"
    dest_dir.mkdir(parents=True, exist_ok=True)
    with editor.editor_lock(project):
        doc = editor.load_document(project)
        if doc is None:
            raise ValueError("This video has no edit yet; open the editor first")
        old = None
        if replace:
            old, before = doc["assets"].get(replace), read_drawn(project, replace)
            if (not old or old["kind"] != "image" or old.get("pictures") or not before
                    or not isinstance(before.get("shapes"), list)):
                raise ValueError("That picture was not drawn in the app, so it cannot be drawn again")
        aid = replace or editor.new_id()
        dest = dest_dir / (f"{aid}_{uuid.uuid4().hex[:6]}.png" if replace else f"{aid}.png")   # (an earlier revision keeps its file)
        img.save(dest, "PNG")
        try:
            asset = editor.describe_asset(dest, "image", d["name"] or (old or {}).get("name") or "Drawing")
            asset["file"] = dest.relative_to(project).as_posix()
            asset["meta"] = (f"{'Backdrop' if d['background'] else 'Drawing'} · drawn in the app · "
                             f"{asset['width']}×{asset['height']}")
            asset["prov"] = {"provider": YOUR_DRAWING, "chosen": "upload", "text": "Your drawing · drawn in the app"}
            if old:
                asset["added"] = old.get("added") or asset["added"]
                if old.get("voice"):
                    asset["voice"] = old["voice"]
                for c in doc["clips"]:
                    if c.get("asset") == aid:
                        c.pop("saved", None)   # (the library holds the earlier drawing: it can be saved again)
            doc["assets"][aid] = asset
            doc = editor.save_document(project, doc, None)
        except Exception:
            dest.unlink(missing_ok=True)
            raise
        keep_drawn(project, aid, kept)
    common.log(f"Drew {asset['name']}{' again' if old else ''}: {len(d['shapes'])} shape(s), "
               f"{asset['width']}×{asset['height']}")
    return aid, doc
