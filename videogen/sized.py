"""What the app makes from data, made at an export's size (docs/HIDEF_PLAN.md D3, TASK-141).

An export larger than the Editor's own canvas (1440p, 4K) draws titles and captions at its size already. Here the
rest of what the app can make again is made at that size too: a chart is drawn again from the numbers kept beside
the edit, a drawing and each part of a drawn character from their kept shapes, and a 3D scene's clip is the one
rendered at that size when there is one. What came as pixels (a photo, an AI picture, a clip) is scaled up, and
`scaled_up` names it before the export starts.

The edit itself never changes: `sized_document` gives the export a copy of the document in which such an asset
points at its larger file, so the compositor, its cache keys and its chunks work as they always did. The larger
files are kept by what they are made of in editor/cache/sized/, so each size keeps what it made (D5).

A kept chart or drawing is the latest one, while the edit may show an earlier file (a revision restored). So data
is used only where it draws the very picture the edit shows: it is drawn once at the asset's own size and compared
with the file (`same_picture`); the answer is kept, so it is asked once.

A scripted video has a size too (Settings, Output size: TASK-145). A scene's chart or drawing made when the video
was smaller is drawn again at the video's size for the render in the same way (`scene_visual`), from what the
scene keeps; the scene's own visual does not change.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from fractions import Fraction
from pathlib import Path

from PIL import Image, ImageChops

from . import chart, common, compose, config, drawing, editor, render, scene3d

SIZED_DIR = "cache/sized"     # in a video's editor folder: what was drawn at an export's size, and what was compared
SIZED_VERSION = 1             # bump when a larger picture's look changes, so it is drawn again
SAME_BLOCK = 16               # two pictures are compared by the mean difference of each block of this many pixels a side
SAME_LEVELS = 20              # and are the same picture when no block differs by more (of 255). A chart's clip against
#                               the chart drawn again: 8 at most (the encoding); one letter or one number changed: 50 or
#                               more (measured for TASK-141 on ten charts)
SCALED_FROM = 1.05            # a picture shown more than this many times its own size is "scaled up"
TRANSITION_REACH = 90         # frames before an export's first in which a clip still counts as shown (it may fade out there)
PAINT_SECONDS = 0.045         # a frame of a chart's build painted at 1920×1080 (measured; it grows with the pixels)


def sized_dir(project: Path) -> Path:
    return Path(project) / editor.EDITOR_DIR / SIZED_DIR


def _key(*parts) -> str:
    raw = json.dumps([SIZED_VERSION, *parts], sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def _even(v) -> int:
    return max(2, int(round(float(v) / 2)) * 2)


def export_scale(layout: str, level: str | None) -> Fraction:
    """How many times its layout's canvas an export at a size level is: 1, 4/3 or 2."""
    _, num, den = editor.EXPORT_SIZES[editor.export_level(layout, level)]
    return Fraction(num, den)


def apart(a, b) -> float:
    """How far apart two pictures of one size are: the largest mean difference (of 255) of any block of SAME_BLOCK
    pixels a side, in colour or in transparency. A see-through picture's colour counts as much as it shows (a faint
    edge is a faint difference, whatever its colour). Pictures of two sizes are as far apart as can be."""
    if a.size != b.size:
        return 255.0
    if "A" in a.getbands() or "A" in b.getbands():
        black = Image.new("RGBA", a.size, (0, 0, 0, 255))
        a, b = a.convert("RGBA"), b.convert("RGBA")
        bands = [(*Image.alpha_composite(black, x).convert("RGB").split(), x.getchannel("A")) for x in (a, b)]
    else:
        bands = [a.convert("RGB").split(), b.convert("RGB").split()]
    far = None
    for one, other in zip(*bands):
        band = ImageChops.difference(one, other)
        far = band if far is None else ImageChops.lighter(far, band)
    return float(far.reduce(max(1, min(SAME_BLOCK, *a.size))).getextrema()[1])


def same_picture(a, b) -> bool:
    """Whether two pictures show the same thing: the same size, and no block differs by more than SAME_LEVELS on
    average (`apart`). An encoded clip's frame passes against the picture it was made from; a changed word, number
    or shape does not."""
    return apart(a, b) <= SAME_LEVELS


def _checked(project: Path, name: str, key: str, check, folder: Path | None = None) -> dict:
    """What `check()` found about kept data and the file the edit shows ({"same": whether the data draws that
    picture, and what is needed to draw it larger}), kept under its key in the sized folder (or `folder`) so it is
    worked out once. A check that cannot be made (a file is gone, the data cannot be read) says no and is asked again."""
    path = (folder or sized_dir(project)) / f"{name}_{key}.json"
    try:
        found = common.load_json(path)
        if isinstance(found, dict) and isinstance(found.get("same"), bool):
            return found
    except (OSError, ValueError):
        pass
    try:
        found = check()
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        return {"same": False}
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(found), encoding="utf-8")
    part.replace(path)
    return found


def _made(project: Path, dest: Path, make, draw) -> tuple[str, bool]:
    """A larger file's place in the project, and whether it is still to be made: `draw(a file to write)` makes it
    now when `make`, written beside its place and moved there whole."""
    waits = not dest.exists()
    if waits and make:
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(f"{dest.stem}.part{dest.suffix}")
        try:
            draw(part)
            part.replace(dest)
        finally:
            part.unlink(missing_ok=True)
        waits = False
    return dest.relative_to(project).as_posix(), waits


# ----------------------------------------------------------------------------
# A chart: drawn again from its kept numbers, a picture or a clip of its build
# ----------------------------------------------------------------------------
def sized_chart(project: Path, doc: dict, aid: str, scale: Fraction, make: bool) -> tuple[dict, bool, float] | None:
    """The edit's chart `aid` at `scale` times its own size: (its asset as the export takes it, whether its file
    is still to be made, about how many seconds making it takes). None when it is not a chart made here, or its
    kept numbers do not draw the picture the edit shows."""
    asset = doc["assets"][aid]
    if asset["kind"] not in ("image", "video") or asset.get("pictures"):
        return None
    kept = chart.read_chart(project, aid)
    if not kept:
        return None
    src, own, moves = project / asset["file"], (int(asset["width"]), int(asset["height"])), asset["kind"] == "video"
    frames = int(asset.get("frames") or 1)

    def check() -> dict:
        drawn = chart.chart_painter(kept["chart"], own, project)(1.0)
        if moves:   # (its last moments show the whole chart, still)
            source = compose.FrameSource(src, max(0, frames - 3), *own)
            try:
                shown = source.get(max(0, frames - 3)).copy()
            finally:
                source.close()
        else:
            shown = compose.load_image(src).convert("RGB")
        return {"same": same_picture(shown, drawn)}

    ckey = _key("chart", asset["file"], render._file_sig(src), kept["chart"], own, frames if moves else 0)
    if not _checked(project, aid, ckey, check)["same"]:
        return None
    size = (_even(own[0] * scale), _even(own[1] * scale))
    skey = _key(ckey, size, [config.FPS, config.ENCODE] if moves else None)

    def draw(out: Path) -> None:
        if moves:
            chart.chart_clip(kept["chart"], out, size, project=project, hold=frames / config.FPS)
        else:
            chart.render_chart(kept["chart"], out, size, project)

    file, waits = _made(project, sized_dir(project) / f"{aid}_{skey}{'.mp4' if moves else '.png'}", make, draw)
    seconds = 0.0
    if waits and moves:
        steps = max(2, round(chart.chart_seconds(kept["chart"]) * config.FPS))
        seconds = steps * PAINT_SECONDS * size[0] * size[1] / (1920 * 1080)
    return dict(asset, file=file if not waits else asset["file"], width=size[0], height=size[1]), waits, seconds


# ----------------------------------------------------------------------------
# A drawing: a picture drawn in the app (a backdrop, or an item cut out around its shapes)
# ----------------------------------------------------------------------------
def _grown(box, scale: Fraction) -> tuple[int, int, int, int]:
    """A pixel box `scale` times larger: its corner on the nearest pixel, its sides to the nearest pixel. At twice
    the size that is exact; at 4/3 the larger picture covers what the smaller one does to within a pixel of its
    own, so a part of a character sits within a pixel or two of where the edit has it."""
    left, top = round(box[0] * scale), round(box[1] * scale)
    return (left, top, left + max(1, round((box[2] - box[0]) * scale)), top + max(1, round((box[3] - box[1]) * scale)))


def _cut_box(units: tuple, k: float) -> tuple[int, int, int, int]:
    """The pixels a cut-out picture of shapes covers at k pixels a unit (as drawing.draw_item and part_place)."""
    x0, y0, x1, y1 = units
    return (math.floor(x0 * k) - 1, math.floor(y0 * k) - 1, math.ceil(x1 * k) + 1, math.ceil(y1 * k) + 1)


def sized_drawing(project: Path, doc: dict, aid: str, scale: Fraction, make: bool) -> tuple[dict, bool, float] | None:
    """The edit's drawn picture `aid` at `scale` times its own size (as sized_chart). None when it was not drawn in
    the app, or its kept shapes do not draw the picture the edit shows."""
    asset = doc["assets"][aid]
    if asset["kind"] != "image" or asset.get("pictures"):
        return None
    kept = drawing.read_drawn(project, aid)
    if not kept or not isinstance(kept.get("shapes"), list):
        return None
    src, own = project / asset["file"], (int(asset["width"]), int(asset["height"]))

    def check() -> dict:
        d = drawing.clean_picture(kept)
        W, H = d["width"], d["height"]
        shown = compose.load_image(src)
        if d["background"]:   # a backdrop: the whole canvas
            k = drawing.BACKDROP_SIDE / max(W, H)
            if (max(1, round(W * k)), max(1, round(H * k))) != own:
                return {"same": False}
            return {"same": same_picture(shown.convert("RGB"), drawing.picture_image(d, own, supersample=2).convert("RGB"))}
        units = drawing.shapes_box([d["shapes"]])
        longer = max(units[2] - units[0], units[3] - units[1], 1.0)
        # Cut out at CHARACTER_SIZE on its longer side as that setting was then: now, or what the picture's own size
        # says (its box is a pixel or two wider than that). Of the sides that give its size, the one that draws it best.
        best = None
        for side in dict.fromkeys((config.CHARACTER_SIZE, max(own) - 2, max(own) - 3, max(own) - 4)):
            if side <= 0:
                continue
            k = side / longer
            box = _cut_box(units, k)
            if (box[2] - box[0], box[3] - box[1]) != own:
                continue
            far = apart(shown, drawing.render_shapes(d["shapes"], box, k))
            if best is None or far < best[0]:
                best = (far, k, box)
            if far < 1:
                break
        if best is None or best[0] > SAME_LEVELS:
            return {"same": False}
        return {"same": True, "k": best[1], "box": list(best[2])}

    ckey = _key("drawing", asset["file"], render._file_sig(src), kept, own)
    found = _checked(project, aid, ckey, check)
    if not found["same"]:
        return None
    backdrop = "box" not in found
    size = (max(1, round(own[0] * scale)), max(1, round(own[1] * scale)))
    box = None if backdrop else _grown(found["box"], scale)
    if box:
        size = (box[2] - box[0], box[3] - box[1])

    def draw(out: Path) -> None:
        d = drawing.clean_picture(kept)
        if backdrop:
            drawing.picture_image(d, size, supersample=2).convert("RGB").save(out, "PNG")
        else:
            drawing.render_shapes(d["shapes"], box, found["k"] * scale).save(out, "PNG")

    file, waits = _made(project, sized_dir(project) / f"{aid}_{_key(ckey, size)}.png", make, draw)
    return dict(asset, file=file if not waits else asset["file"], width=size[0], height=size[1]), waits, 0.0


# ----------------------------------------------------------------------------
# A drawn character: each part's picture (and a mouth's other shapes) drawn larger in the same proportion
# ----------------------------------------------------------------------------
def sized_rig(project: Path, doc: dict, rid: str, scale: Fraction, make: bool) -> tuple[dict, bool]:
    """The pictures of the drawn character `rid` at `scale` times their size: ({a part's picture id: its asset as
    the export takes it}, whether any is still to be made). A part is drawn again when the kept drawing has it (by
    its rig id) and its kept shapes draw the picture the edit shows; another part stays as it is, and is scaled up.
    The rig itself does not change: its parts are placed by percentages, and a larger picture has the proportions
    of the smaller one to within half a pixel."""
    rig = doc["assets"][rid]
    kept = drawing.read_drawn(project, rid)
    if rig["kind"] != "rig" or not kept or not isinstance(kept.get("parts"), list):
        return {}, False
    try:
        d = drawing.clean_drawing(kept)
    except (ValueError, TypeError, KeyError):
        return {}, False
    Wp, Hp = int(rig["width"]), int(rig["height"])
    k = max(Wp, Hp) / max(d["width"], d["height"])   # (as draw_character took it: the longer side is CHARACTER_SIZE pixels)
    drew = {p["id"]: p for p in d["parts"] if p.get("id")}
    out, waiting = {}, False
    for part in rig["parts"]:
        p = drew.get(part["id"])
        if not p:
            continue
        _, guess, _ = drawing.part_place(p, k, Wp, Hp)
        pictures = [(part["asset"], p["shapes"])]
        if p["mouth"]:
            pictures += [((part.get("shapes") or {}).get(m), p["mouth"][m]) for m in editor.MOUTH_SHAPES]
        for pid, shapes in pictures:
            asset = doc["assets"].get(pid or "")
            if not asset or asset["kind"] != "image" or pid in out:
                continue
            src, own = project / asset["file"], (int(asset["width"]), int(asset["height"]))

            def check(src=src, own=own, shapes=shapes, guess=guess) -> dict:
                # The part's box is what its shapes cover, to the pixel; kept shapes are rounded to a hundredth of a
                # unit, which can move an edge to the next pixel. So the boxes one pixel around the guess are tried,
                # and the one that draws the picture best is taken (a picture one pixel off is nearly the same).
                shown, best = compose.load_image(src), None
                for dx, dy in sorted(((dx, dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)), key=lambda v: abs(v[0]) + abs(v[1])):
                    box = (guess[0] + dx, guess[1] + dy, guess[0] + dx + own[0], guess[1] + dy + own[1])
                    far = apart(shown, drawing.render_shapes(shapes, box, k))
                    if best is None or far < best[0]:
                        best = (far, box)
                    if far < 1:
                        break
                return {"same": True, "box": list(best[1])} if best[0] <= SAME_LEVELS else {"same": False}

            ckey = _key("part", asset["file"], render._file_sig(src), shapes, k, guess, own)
            found = _checked(project, pid, ckey, check)
            if not found["same"]:
                continue
            box = _grown(found["box"], scale)

            def draw(path: Path, shapes=shapes, box=box) -> None:
                drawing.render_shapes(shapes, box, k * scale).save(path, "PNG")

            file, waits = _made(project, sized_dir(project) / f"{pid}_{_key(ckey, box)}.png", make, draw)
            out[pid] = dict(asset, file=file if not waits else asset["file"], width=box[2] - box[0], height=box[3] - box[1])
            waiting = waiting or waits
    return out, waiting


# ----------------------------------------------------------------------------
# A scripted video's scene (TASK-145): its chart or its drawing, drawn at the video's size
# ----------------------------------------------------------------------------
SCENE_SIZED = "assets/sized"   # in a video's folder: scenes' charts and drawings drawn at a size, and what was compared
SCENE_MADE = ("chart", "drawing")   # the visuals (assets.json "source") a scene keeps the data of


_VISUAL_SIZES: dict = {}   # a visual's pixels by its file (its path, when it changed, its bytes): measured once


def visual_size(visual: dict) -> tuple[int, int] | None:
    """The pixels of a scene's visual (a picture, or a clip), or None when its file cannot be read. Measured once
    for a file as it is: the Visuals tab asks for every visual each time it is drawn (TASK-146)."""
    path = Path(visual.get("path") or "")
    try:
        st = path.stat()
    except OSError:
        return None
    key = (str(path), st.st_mtime_ns, st.st_size, visual.get("kind") == "video")
    if key not in _VISUAL_SIZES:
        if len(_VISUAL_SIZES) > 5000:
            _VISUAL_SIZES.clear()
        try:
            if visual.get("kind") == "video":
                info = editor.probe_media(path)
                found = (int(info["width"]), int(info["height"])) if info["width"] and info["height"] else None
            else:
                with Image.open(path) as img:
                    found = img.size
        except (OSError, ValueError, RuntimeError, KeyError, TypeError):
            found = None
        _VISUAL_SIZES[key] = found
    return _VISUAL_SIZES[key]


def scene_visual(project: Path, scene: dict | None, visual: dict, size: tuple[int, int], make: bool = True,
                 what: str = "") -> dict:
    """A scene's visual as a render at `size` takes it. A chart or a drawing the app made smaller than the video (it
    was made when the video's size was another) and in the video's proportion is drawn again at the video's size,
    from what the scene keeps of it, where that draws the very picture the visual shows; the larger file is kept by
    what it is made of in assets/sized (each size keeps its own, D5; those of a visual since swapped out are
    removed), and the scene's own visual stays as it is. With `make` off, only a file that is there already is
    used; `what` names the visual in the log line of one drawn now ("Scene 3's chart"). Anything else is the visual
    itself, which the render scales: a photo, a clip, a 3D shot (it is rendered at the video's size when it is used
    again), a chart or drawing changed since it was used, and every visual of a Short (it is upright)."""
    source = visual.get("source")
    if source not in SCENE_MADE or not isinstance((scene or {}).get(source), dict):
        return visual
    project, src = Path(project), Path(visual.get("path") or "")
    own = visual_size(visual)
    if not own or own[0] >= size[0] or own[0] * size[1] != own[1] * size[0]:
        return visual
    moves, folder = visual.get("kind") == "video", project / SCENE_SIZED
    try:
        if source == "chart":
            kept = chart.clean_chart(scene["chart"])
            if not kept:
                return visual
            still_at = round((chart.CHART_REST + chart.chart_seconds(kept)) * config.FPS) + 3   # (the whole chart, still)
            drawn = lambda at, larger=False: chart.chart_painter(kept, at, project)(1.0)   # noqa: E731
        else:
            kept = drawing.clean_picture(scene["drawing"])
            if moves != bool(kept["seconds"]):
                return visual
            still_at = 0   # (a moving drawing rests on its first frame before it moves)
            # (drawn as use_drawing drew it; a still larger than the Editor's canvas with a clip's supersampling,
            # as an export's larger drawing is: four times 3840×2160 would be half a gigabyte of canvas)
            drawn = lambda at, larger=False: drawing.picture_image(   # noqa: E731
                kept, at, 0.0, drawing.PICTURE_SUPERSAMPLE if moves or larger else None, drawing.PICTURE_PAPER).convert("RGB")
    except (ValueError, TypeError, KeyError):
        return visual

    def check() -> dict:
        if moves:
            frames = compose.FrameSource(src, still_at, *own)
            try:
                shown = frames.get(still_at).copy()
            finally:
                frames.close()
        else:
            shown = compose.load_image(src).convert("RGB")
        return {"same": same_picture(shown, drawn(own).convert("RGB"))}

    ckey = _key("scene", source, src.name, render._file_sig(src), kept, own)
    same = _checked(project, src.stem, ckey, check, folder)["same"]
    for old in folder.glob(f"{src.stem}_*") if folder.is_dir() else ():   # (what an earlier visual of this place left)
        m = re.fullmatch(rf"{re.escape(src.stem)}_([0-9a-f]{{20}})(_[0-9a-f]{{20}})?\.(png|mp4|json)", old.name)
        if m and m.group(1) != ckey:
            old.unlink(missing_ok=True)
    if not same:
        return visual
    skey = _key(ckey, list(size), [config.FPS, config.ENCODE] if moves else None)

    def draw(out: Path) -> None:
        if what:
            common.log(f"{what} is drawn again at {size[0]}×{size[1]} (it was made at {own[0]}×{own[1]})")
        if not moves:
            drawn(tuple(size), max(size) > max(max(c) for c in editor.CANVASES.values())).save(out, "PNG")
        elif source == "chart":
            chart.chart_clip(kept, out, tuple(size), project=project)
        else:
            drawing.picture_clip(kept, out, tuple(size))

    file, waits = _made(project, folder / f"{src.stem}_{ckey}_{skey}{'.mp4' if moves else '.png'}", make, draw)
    # (a clip is as long at any size: its build and its rests are counted in frames a second, not in pixels)
    return visual if waits else dict(visual, path=str(project / file))


# ----------------------------------------------------------------------------
# The document an export is drawn from
# ----------------------------------------------------------------------------
def shown_assets(doc: dict, first: int, last: int) -> list[str]:
    """The assets the picture of frames first..last-1 is made of: each picture clip's that shows there (or just
    before: a clip may fade out into the first frames), in the document's order, each once."""
    seen: dict = {}
    for c in doc["clips"]:
        if c["track"] in ("bg", "char") and c.get("asset") in doc["assets"] \
                and c["start"] < last and c["start"] + c["len"] + TRANSITION_REACH > first:
            seen.setdefault(c["asset"])
    return list(seen)


def sized_document(project: Path, doc: dict, layout: str, level: str | None, first: int, last: int,
                   make: bool = True, scenes3d: bool = False) -> tuple[dict, dict]:
    """The document an export of frames first..last-1 at a size level is drawn from, and what that export is made
    of. At 1080p it is the document itself. At a larger size, each chart, drawing and drawn character shown there
    points at its file drawn at that size (made now when `make`; otherwise only what is there already is used) and
    each 3D scene at its clip rendered at that size, when there is one.

    The report: {"drawn": how many charts, drawings and characters are drawn at the size, "made": how many of
    their files were made now, "pending": the ids of the clips' assets whose larger files are still to be made
    (with `make` off), "draw_seconds": about how long making them takes, "scenes": each 3D scene shown, as
    scene3d.sized_scene says it}. With `scenes3d`, the scenes not rendered at the size yet count as pending too:
    what the export will be once they are rendered (an estimate's question)."""
    project = Path(project)
    report = {"drawn": {"chart": 0, "drawing": 0, "character": 0}, "made": 0, "pending": set(), "draw_seconds": 0.0, "scenes": []}
    scale = export_scale(layout, level)
    if scale == 1:
        return doc, report
    canvas = editor.canvas_size(doc)
    frame = (_even(canvas[0] * scale), _even(canvas[1] * scale))   # a 3D scene's frame at this size
    assets = dict(doc["assets"])
    before = {p.name for p in sized_dir(project).glob("*")} if make and sized_dir(project).is_dir() else set()
    for aid in shown_assets(doc, first, last):
        asset = doc["assets"][aid]
        if asset["kind"] == "rig":
            parts, waits = sized_rig(project, doc, aid, scale, make)
            if parts:
                assets.update(parts)
                report["drawn"]["character"] += 1
                if waits:
                    report["pending"].add(aid)
            continue
        if asset["kind"] not in ("image", "video"):
            continue
        scene = scene3d.sized_scene(project, doc, aid, frame) if asset["kind"] == "video" else None
        if scene:
            report["scenes"].append(dict(scene, id=aid, file=None))
            if scene["state"] == "rendered":
                assets[aid] = dict(asset, file=Path(scene["file"]).relative_to(project).as_posix(), width=frame[0], height=frame[1])
            elif scene["state"] == "todo" and scenes3d:
                assets[aid] = dict(asset, width=frame[0], height=frame[1])
                report["pending"].add(aid)
            continue
        pictures = asset.get("pictures") or [aid]   # (a flip-book: each of its pictures)
        for pid in pictures:
            if pid not in doc["assets"]:
                continue
            found, kind = sized_chart(project, doc, pid, scale, make), "chart"
            if not found:
                found, kind = sized_drawing(project, doc, pid, scale, make), "drawing"
            if found:
                assets[pid] = found[0]
                report["drawn"][kind] += 1
                report["draw_seconds"] += found[2]
                if found[1]:
                    report["pending"].add(aid)
        if asset.get("pictures") and all(assets.get(pid) is not doc["assets"].get(pid) for pid in pictures):
            # (a flip-book whose every picture is drawn at the size is as large as its first one: it shows in the
            # same place, which its proportion decides, and is not among what is scaled up)
            first = assets[pictures[0]]
            assets[aid] = dict(asset, width=first["width"], height=first["height"])
    if make and sized_dir(project).is_dir():
        report["made"] = sum(1 for p in sized_dir(project).glob("*") if p.name not in before and p.suffix != ".json")
    report["draw_seconds"] = round(report["draw_seconds"], 1)
    return dict(doc, assets=assets), report


# ----------------------------------------------------------------------------
# What is scaled up: said before the export starts (D4)
# ----------------------------------------------------------------------------
def scaled_up(project: Path, doc: dict, size: tuple[int, int], first: int, last: int) -> list[dict]:
    """The pictures and clips an export of frames first..last-1 at `size` pixels shows larger than they are (more
    than SCALED_FROM times their own size, at their largest moment), the most enlarged first: {"id", "name",
    "kind" (picture, clip, chart, drawing, character or 3D scene), "width", "height", "by": how many times its
    size}. `doc` is the document the export is drawn from (sized_document's)."""
    project = Path(project)
    W, H = size
    found: dict = {}
    for c in doc["clips"]:
        asset = doc["assets"].get(c.get("asset") or "")
        if c["track"] not in ("bg", "char") or not asset or c["start"] >= last or c["start"] + c["len"] <= first:
            continue
        a, b = max(c["start"], first), min(c["start"] + c["len"], last) - 1
        moments = sorted({a, b, *(c["start"] + k["f"] for k in c.get("kfs") or [] if a <= c["start"] + k["f"] <= b)})
        by = 0.0
        if asset["kind"] == "rig":
            try:
                sizes = compose.rig_sizes(doc, asset)
                for n in moments:
                    for lay in compose.rig_layouts(asset, c, n, W, H, sizes):
                        part = next(p for p in asset["parts"] if p["id"] == lay["part"])
                        by = max(by, lay["w"] / max(sizes[part["asset"]][0], 1))
            except (KeyError, StopIteration, ZeroDivisionError):
                continue
        elif asset["kind"] in ("image", "video"):
            w, h = int(asset.get("width") or 0), int(asset.get("height") or 0)
            if w <= 0 or h <= 0:
                continue
            for n in moments:
                lay = compose.layout(c["track"], compose.pose_at(c, n), W, H, w, h)
                by = max(by, lay["w"] / w, lay["h"] / h)
        else:
            continue
        if by > SCALED_FROM and by > (found.get(c["asset"]) or {}).get("by", 0):
            aid = c["asset"]
            kind = ("character" if asset["kind"] == "rig"
                    else "3D scene" if asset["kind"] == "video" and scene3d.read_scene3d(project, aid)
                    else "chart" if chart.read_chart(project, aid)
                    else "drawing" if asset["kind"] == "image" and not asset.get("pictures") and drawing.read_drawn(project, aid)
                    else "picture" if asset["kind"] == "image" else "clip")
            found[aid] = {"id": aid, "name": asset.get("name") or "", "kind": kind, "width": int(asset.get("width") or 0),
                          "height": int(asset.get("height") or 0), "by": round(by, 2)}
    return sorted(found.values(), key=lambda e: (-e["by"], e["name"]))


def export_parts(project: Path, doc: dict, layout: str, level: str | None, first: int, last: int,
                 scenes3d: bool = False) -> dict:
    """What an export is made of, for its dialog and its estimate, without making anything: {"document": what it
    would be drawn from, "pending": the clips' assets whose larger files are still to be made, "drawn": the
    charts, drawings and characters drawn at the size, "draw_seconds", "scenes3d": the 3D scenes shown ({"size",
    "shown", "rendered" at this size already, "todo": [{"id", "name", "frames", "of", "seconds"}], "frames" and
    "seconds" of them all, "stale": [{"name", "why"}]}; None at 1080p), "scaled": scaled_up's list}."""
    project = Path(project)
    shown, report = sized_document(project, doc, layout, level, first, last, make=False, scenes3d=scenes3d)
    pixels = editor.export_size(layout, level)
    scenes = None
    if export_scale(layout, level) != 1:
        todo = [{k: s[k] for k in ("id", "name", "frames", "of", "seconds")} for s in report["scenes"] if s["state"] == "todo"]
        scenes = {"size": list(next((s["size"] for s in report["scenes"] if s.get("size")), pixels)),
                  "shown": len(report["scenes"]), "rendered": sum(s["state"] == "rendered" for s in report["scenes"]),
                  "todo": todo, "frames": sum(s["frames"] for s in todo), "seconds": sum(s["seconds"] for s in todo),
                  "stale": [{"name": s["name"], "why": s["why"]} for s in report["scenes"] if s["state"] == "stale"]}
    return {"document": shown, "pending": report["pending"], "drawn": report["drawn"], "draw_seconds": report["draw_seconds"],
            "scenes3d": scenes, "scaled": scaled_up(project, shown, pixels, first, last)}


def render_scenes3d(project: Path, layout: str, level: str | None, first: int, last: int, on_progress=None,
                    stop=None) -> list[dict]:
    """Render at an export's size the 3D scenes that frames first..last-1 show and that have no clip at that size
    yet, one after the other (each as scene3d.render_sized: kept by its key, the edit unchanged). `on_progress(done,
    of)` counts their frames together. Returns what was rendered: [{"id", "name", "frames", "seconds"}]. A scene
    that is out of date in the edit is left out: the export scales its clip up, and says so."""
    project = Path(project)
    doc = editor.load_document(project)
    if doc is None:
        raise ValueError("This video has no edit yet; open the editor first")
    parts = export_parts(project, doc, layout, level, first, last)
    todo = (parts["scenes3d"] or {}).get("todo") or []
    total, before, out = sum(s["of"] for s in todo), 0, []
    for s in todo:
        def progress(done: int, of: int, before=before) -> None:   # (a scene's own count has the frames kept from a stopped render)
            if on_progress:
                on_progress(min(total, before + done), total)

        made = scene3d.render_sized(project, s["id"], parts["scenes3d"]["size"], progress, stop)
        out.append({"id": s["id"], "name": s["name"], "frames": made["rendered"], "seconds": made["seconds"]})
        before += s["of"]
        if on_progress:
            on_progress(before, total)
    return out
