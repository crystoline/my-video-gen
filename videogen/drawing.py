"""Characters Claude draws (TASK-080): a drawing made of simple shapes, part by part, becomes a character rig.

A drawing is what Claude writes (the Assistant's draw_character tool): a box in its own units (like an SVG
viewBox), and its parts from back to front. Each part is a few shapes (ellipses, circles, rounded rectangles,
polygons and lines, filled and outlined, smoothed when asked), with the point it turns about, the part it follows,
and, for the one part that speaks, the mouth's other shapes (small, open, round). Poses turn and move parts.
Pillow draws each part cropped to its own shapes, at four times the size and then shrunk (smooth edges), so the
parts line up in the rig's box as drawn. Nothing is paid here: the drawing came with Claude's answer."""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageColor, ImageDraw

from . import channels, common, config, editor, voice

DRAW_TYPES = ("ellipse", "circle", "rect", "polygon", "line")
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
    width), whether its corners are smoothed (a polygon's or a line's) and how far it is turned (degrees)."""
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
    else:
        pts = s.get("points")
        least = 3 if kind == "polygon" else 2
        if not isinstance(pts, list) or not least <= len(pts) <= DRAW_MAX_POINTS:
            raise ValueError(f"{what}: points is a list of {least} to {DRAW_MAX_POINTS} [x, y] pairs")
        out["points"] = [_point(f"{what}'s point {i + 1}", p, W, H) for i, p in enumerate(pts)]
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
            half = s["width"] / 2 if s["stroke"] else 0
            x0, y0 = min(x0, min(p[0] for p in pts) - half), min(y0, min(p[1] for p in pts) - half)
            x1, y1 = max(x1, max(p[0] for p in pts) + half), max(y1, max(p[1] for p in pts) + half)
    return x0, y0, x1, y1


def render_shapes(shapes: list[dict], box: tuple[int, int, int, int], k: float) -> Image.Image:
    """Shapes drawn into a transparent picture of the pixel box (X0, Y0, X1, Y1) at k pixels per unit: drawn
    DRAW_SUPERSAMPLE times larger and shrunk, so edges are smooth. A see-through colour is blended, not punched."""
    X0, Y0, X1, Y1 = box
    S = DRAW_SUPERSAMPLE
    canvas = Image.new("RGBA", ((X1 - X0) * S, (Y1 - Y0) * S), (0, 0, 0, 0))

    def paint(fn, colour):
        nonlocal canvas
        if colour[3] == 255:
            fn(ImageDraw.Draw(canvas), colour)
        else:
            layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
            fn(ImageDraw.Draw(layer), colour)
            canvas = Image.alpha_composite(canvas, layer)

    for s in shapes:
        pts, closed = shape_outline(s)
        xy = [((px * k - X0) * S, (py * k - Y0) * S) for px, py in pts]
        if s["fill"] and closed:
            paint(lambda d, c: d.polygon(xy, fill=c), s["fill"])
        if s["stroke"] and s["width"]:
            w = max(1, round(s["width"] * k * S))
            line = xy + xy[:1] if closed else xy

            def stroke(d, c, line=line, w=w):
                d.line(line, fill=c, width=w, joint="curve")
                for ex, ey in (line[0], line[-1]):   # round ends (and the seam of a closed outline)
                    d.ellipse((ex - w / 2, ey - w / 2, ex + w / 2, ey + w / 2), fill=c)
            paint(stroke, s["stroke"])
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
