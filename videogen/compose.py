"""The Editor's compositor and export picture (docs/EDITOR_PLAN.md, "Rendering"): the pose maths shared with
webui/pose.js (tests/vectors/pose.json keeps the two identical), one frame of the timeline drawn as an array
with numpy and Pillow, chunks of frames encoded by FFmpeg and cached by what they show, and the joined
picture. Sound is mixed separately and added last by the export job.

A frame: the canvas starts black; the Background clips under the playhead draw first (cover-fit, posed; a clip
with a transition blends with the clip that ends where it starts), then Characters (36 % of the canvas width at
scale 100), then Titles, then the caption. Every layer is one affine warp (scale, rotation, position) of its
source picture into canvas pixels, with opacity, an optional warm tint and an optional drop shadow.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import config, common, editor, render

COMPOSE_VERSION = 2        # bump when a frame's look changes, so cached chunks are rendered again (2: TASK-093)
CHAR_WIDTH = 0.36          # a character's width at scale 100, as a share of the canvas width
TITLE_SIZE = 0.065         # a title's text size at scale 100, as a share of the canvas's smaller side
CAPTION_SIZE = 0.034       # the caption text size, as a share of the smaller side
CAPTION_BOTTOM = 0.93      # the caption box's bottom edge, as a share of the canvas height
CAPTION_WIDTH = 0.88       # the widest a caption line may be, as a share of the canvas width
SHADOW = 0.015             # drop shadow blur and offset, as a share of the smaller side
SHADOW_OPACITY = 0.7
TITLE_SHADOW = (0.03, 0.17, 0.6)   # a title's text shadow: offset and blur as shares of the text size, opacity
CAPTION_BOX = (15, 16, 18, 217)    # the design's rgba(15,16,18,.85)
FONT_FILE = config.SCRIPT_DIR / "webui" / "fonts" / "Geist-Bold.ttf"   # bundled; preview and export share it
RAW_FORMAT = "rgb24"


# ----------------------------------------------------------------------------
# Pose maths: the same functions as webui/pose.js, checked against tests/vectors/pose.json in both languages
# ----------------------------------------------------------------------------
def pose_of(src: dict) -> dict:
    return {k: float(src.get(k, v)) for k, v in editor.POSE.items()}


OVERSHOOT = 1.70158   # how far "overshoot" swings past the next key before settling (about 10 %)


def ease(t: float, kind: str | None) -> float:
    """How far along (0 to 1) a blend is at time t (0 to 1) on a key's curve: linear (none), ease_in (starts
    slow), ease_out (ends slow), ease_in_out, overshoot (past the next key and back) or hold (the key's own value
    until the next key). Cubic curves, written as products so pose.js gives the same numbers."""
    if kind == "ease_in":
        return t * t * t
    if kind == "ease_out":
        u = 1 - t
        return 1 - u * u * u
    if kind == "ease_in_out":
        if t < 0.5:
            return 4 * t * t * t
        u = 1 - t
        return 1 - 4 * u * u * u
    if kind == "overshoot":
        u = t - 1
        return 1 + (OVERSHOOT + 1) * u * u * u + OVERSHOOT * u * u
    if kind == "hold":
        return 1.0 if t >= 1 else 0.0
    return t


def pose_at(clip: dict, frame: int) -> dict:
    """x, y, scale, rot and op at a timeline frame: the clip's own pose when it has no keyframes; with them,
    the first keyframe's pose before it, the last's after it, and a blend between neighbours along the earlier
    one's curve (ease). An overshoot keeps the opacity within 0 to 100 and the scale above 0."""
    kfs = clip.get("kfs") or []
    if not kfs:
        return pose_of(clip)
    lf = frame - clip["start"]
    if lf <= kfs[0]["f"]:
        return pose_of(kfs[0])
    if lf >= kfs[-1]["f"]:
        return pose_of(kfs[-1])
    for a, b in zip(kfs, kfs[1:]):
        if a["f"] <= lf <= b["f"]:
            t = ease((lf - a["f"]) / (b["f"] - a["f"]), a.get("ease"))
            pa, pb = pose_of(a), pose_of(b)
            out = {k: pa[k] + (pb[k] - pa[k]) * t for k in editor.POSE}
            if a.get("ease") == "overshoot":
                out["op"] = min(100.0, max(0.0, out["op"]))
                out["scale"] = max(out["scale"], 0.01)
            return out
    return pose_of(clip)


def layout(track: str, pose: dict, W: int, H: int, w: int | None = None, h: int | None = None) -> dict:
    """Where a layer goes on a W × H canvas, in pixels: its centre (cx, cy), its drawn width and height (a
    title: its text size `font` instead), rotation in degrees and opacity 0 to 1. `w` and `h` are the source
    picture's size. A Background covers the canvas at scale 100; a Character is CHAR_WIDTH of the canvas width."""
    s = pose["scale"] / 100
    out = {"cx": pose["x"] / 100 * W, "cy": pose["y"] / 100 * H, "rot": pose["rot"], "op": pose["op"] / 100}
    if track == "title":
        out["font"] = TITLE_SIZE * min(W, H) * s
    elif track == "char":
        dw = CHAR_WIDTH * W * s
        out.update(w=dw, h=dw * h / w)
    else:
        base = max(W / w, H / h)
        out.update(w=w * base * s, h=h * base * s)
    return out


def heading_at(clip: dict, frame: int, W: int, H: int) -> list[float]:
    """The direction a clip travels at a timeline frame, as [dx, dy] in canvas pixels: the displacement of the
    keyframe segment the frame is in (the first segment before the first key, the last after the last, the next
    one from a key on); a segment that stands still keeps the heading of the last one that moved, or takes the
    next one's. [0, 0] without two keyframes, or with none that move."""
    kfs = clip.get("kfs") or []
    if len(kfs) < 2:
        return [0.0, 0.0]
    segs = [[(float(b.get("x", 50)) - float(a.get("x", 50))) / 100 * W, (float(b.get("y", 50)) - float(a.get("y", 50))) / 100 * H]
            for a, b in zip(kfs, kfs[1:])]
    lf = frame - clip["start"]
    i = 0
    for j in range(len(segs)):
        if lf >= kfs[j]["f"]:
            i = j
    for j in list(range(i, -1, -1)) + list(range(i + 1, len(segs))):
        if segs[j][0] or segs[j][1]:
            return segs[j]
    return [0.0, 0.0]


def facing_at(clip: dict, frame: int, W: int, H: int) -> dict:
    """How a clip is drawn at a frame given its heading: {"rot": the pose's rotation, plus the turn to the heading
    when the clip has `orient`; "flip": the clip's flip, the other way while it heads left when it has `face`}.
    With `face` the turn is measured from the way it faces, so a character walking left and down leans into the
    slope instead of standing on its head; without it the turn follows the path round (as an auto-orient)."""
    rot = pose_at(clip, frame)["rot"]
    flip = bool(clip.get("flip"))
    if not (clip.get("face") or clip.get("orient")):
        return {"rot": rot, "flip": flip}
    dx, dy = heading_at(clip, frame, W, H)
    left = bool(clip.get("face")) and dx < 0
    if left:
        flip = not flip
    if clip.get("orient") and (dx or dy):
        ang = math.degrees(math.atan2(dy, dx))
        if left:
            ang -= 180
        rot += (ang + 180) % 360 - 180
    return {"rot": rot, "flip": flip}


def _round_half_up(v: float) -> int:
    return math.floor(v + 0.5)   # JavaScript's Math.round, for the same frames on both sides


def preset_keyframes(name: str, clip: dict) -> list[dict]:
    """The keyframes a motion preset writes on a clip (replacing its own): from the clip's current position
    (its last keyframe's, if it has keyframes) at scale 100, upright and opaque."""
    kfs = clip.get("kfs") or []
    last = kfs[-1] if kfs else clip
    base = {"x": float(last.get("x", 50)), "y": float(last.get("y", 50)), "scale": 100.0, "rot": 0.0, "op": 100.0}
    end = int(clip["len"])

    def k(f, **changes):
        return {"f": f, **base, **changes}

    if name == "slide_in":   # slows into place
        frames = [k(0, x=-30.0, ease="ease_out"), k(min(20, end))]
    elif name == "bounce":   # falls faster and faster, rises slower and slower
        s = min(1.0, end / 28)
        frames = [k(_round_half_up(f * s), y=base["y"] + dy, **({"ease": curve} if curve else {})) for f, dy, curve in
                  ((0, -40, "ease_in"), (8, 0, "ease_out"), (14, -14, "ease_in"), (20, 0, "ease_out"), (24, -4, "ease_in"), (28, 0, None))]
    elif name == "fade":
        fade_in = min(15, end // 2)
        fade_out = max(end - 15, fade_in)
        frames = [k(0, op=0.0), k(fade_in), k(fade_out), k(end, op=0.0)]
    elif name == "walk":   # across the canvas over the whole clip, from the side it is nearer to (the Editor sets `face` with it)
        a, b = (125.0, -25.0) if base["x"] > 50 else (-25.0, 125.0)
        frames = [k(0, x=a), k(end, x=b)]
    else:
        raise ValueError(f"Unknown motion preset {name!r}; use {', '.join(editor.EDITOR_PRESETS)}")
    out = []
    for kf in frames:   # a short clip can put two on one frame: the first wins
        if not out or out[-1]["f"] != kf["f"]:
            out.append(kf)
    return out


# ----------------------------------------------------------------------------
# Character rigs: parts turned about their pivots, following their parents, blended between saved poses
# ----------------------------------------------------------------------------
def part_pose_at(rig: dict, clip: dict, frame: int) -> dict:
    """Every part's (rot, dx, dy) at a timeline frame from the clip's pose keys: rest with none, the first key's
    pose before it, the last's after it, a blend between neighbours along the earlier key's curve (ease). A part
    a pose leaves out is at rest."""
    saved = rig.get("poses") or {}
    parts = [p["id"] for p in rig.get("parts") or []]

    def of(name: str) -> dict:
        pose = saved.get(name) or {}
        return {pid: {k: float((pose.get(pid) or {}).get(k, editor.PART_POSE[k])) for k in editor.PART_POSE}
                for pid in parts}

    keys = clip.get("poses") or []
    if not keys:
        return of(editor.REST_POSE)
    lf = frame - clip["start"]
    if lf <= keys[0]["f"]:
        return of(keys[0]["pose"])
    if lf >= keys[-1]["f"]:
        return of(keys[-1]["pose"])
    for a, b in zip(keys, keys[1:]):
        if a["f"] <= lf <= b["f"]:
            t = ease((lf - a["f"]) / (b["f"] - a["f"]), a.get("ease"))
            pa, pb = of(a["pose"]), of(b["pose"])
            return {pid: {k: pa[pid][k] + (pb[pid][k] - pa[pid][k]) * t for k in editor.PART_POSE} for pid in parts}
    return of(editor.REST_POSE)


def rig_sizes(doc: dict, rig: dict) -> dict:
    """Each part's picture size, by asset id, as the document records it."""
    return {p["asset"]: (doc["assets"][p["asset"]]["width"], doc["assets"][p["asset"]]["height"]) for p in rig["parts"]}


def rig_layouts(rig: dict, clip: dict, frame: int, W: int, H: int, sizes: dict) -> list[dict]:
    """Where each part of a character rig goes on the canvas at a frame, in drawing order (the rig's parts list).
    The rig's box is laid out as a character (its own width and height for the aspect); inside it a part's
    picture sits at its centre (x, y in percent of the box) at w percent of the box's width, turns about its pivot
    (px, py in percent of the picture) by its pose, and follows its parent's turn and move; then the whole box is
    turned, scaled and placed by the clip's pose. `sizes` maps a part's asset to its (width, height). Each layout
    carries the part's id with cx, cy, w, h, rot and op, like `layout`. A flipped clip mirrors the parts across the
    box's centre (each part's centre and pivot, and its pose's turn and move the other way); their pictures are
    mirrored when drawn."""
    facing = facing_at(clip, frame, W, H)   # the clip's flip and turn, with its heading (face, orient)
    L = layout("char", dict(pose_at(clip, frame), rot=facing["rot"]), W, H, rig["width"], rig["height"])
    poses = part_pose_at(rig, clip, frame)
    ux, uy = L["w"] / 100, L["h"] / 100   # pixels per percent of the box
    m = -1.0 if facing["flip"] else 1.0
    by_id = {p["id"]: p for p in rig["parts"]}

    def rest(p: dict) -> tuple:   # centre, size and pivot of a part as placed, in box pixels from the box's centre
        sw, sh = sizes[p["asset"]]
        pw = p["w"] / 100 * L["w"]
        ph = pw * sh / sw
        cx, cy = m * (p["x"] - 50) * ux, (p["y"] - 50) * uy
        return cx, cy, pw, ph, cx + m * (p["px"] - 50) / 100 * pw, cy + (p["py"] - 50) / 100 * ph

    world: dict = {}

    def place(pid: str) -> tuple:   # the part's pivot and angle after its pose and its parents'
        if pid in world:
            return world[pid]
        p = by_id[pid]
        _, _, _, _, qx, qy = rest(p)
        d = poses[pid]
        if p.get("parent"):
            px, py, pa, pqx, pqy = place(p["parent"])
            ox, oy = qx + m * d["dx"] * ux - pqx, qy + d["dy"] * uy - pqy
            ca, sa = math.cos(math.radians(pa)), math.sin(math.radians(pa))
            world[pid] = (px + ca * ox - sa * oy, py + sa * ox + ca * oy, pa + m * d["rot"], qx, qy)
        else:
            world[pid] = (qx + m * d["dx"] * ux, qy + d["dy"] * uy, m * d["rot"], qx, qy)
        return world[pid]

    cr, sr = math.cos(math.radians(L["rot"])), math.sin(math.radians(L["rot"]))
    out = []
    for p in rig["parts"]:
        cx, cy, pw, ph, qx, qy = rest(p)
        pivx, pivy, ang, _, _ = place(p["id"])
        ca, sa = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        ox, oy = cx - qx, cy - qy
        lx, ly = pivx + ca * ox - sa * oy, pivy + sa * ox + ca * oy
        out.append({"part": p["id"], "cx": L["cx"] + cr * lx - sr * ly, "cy": L["cy"] + sr * lx + cr * ly,
                    "w": pw, "h": ph, "rot": L["rot"] + ang, "op": L["op"]})
    return out


# ----------------------------------------------------------------------------
# What a frame shows
# ----------------------------------------------------------------------------
def active_clips(doc: dict, n: int, track: str) -> list[dict]:
    return [c for c in doc["clips"] if c["track"] == track and c["start"] <= n < c["start"] + c["len"]]


def transition_from(doc: dict, clip: dict, n: int) -> dict | None:
    """The Background clip this one transitions from at frame n: the one ending where it starts, while the
    transition lasts."""
    tr = clip.get("transition")
    if not tr or n >= clip["start"] + tr["frames"]:
        return None
    return next((c for c in doc["clips"] if c["track"] == "bg" and c is not clip
                 and c["start"] + c["len"] == clip["start"]), None)


def caption_at(doc: dict, n: int) -> dict | None:
    """The caption shown at frame n: the last active one, where a linked caption also stops at the end of its
    narration clip (trimming the narration hides the captions past its end)."""
    by_id = {c["id"]: c for c in doc["clips"]}
    shown = None
    for c in active_clips(doc, n, "cap"):
        link = by_id.get(c.get("link") or "")
        if link and n >= link["start"] + link["len"]:
            continue
        shown = c
    return shown


def scene_at(doc: dict, n: int, captions: bool) -> dict:
    """The layers of frame n, bottom to top: Background clips (each with the clip it transitions from, or
    None), Characters, Titles, and the caption (or None)."""
    return {"bg": [(c, transition_from(doc, c, n)) for c in active_clips(doc, n, "bg")],
            "char": active_clips(doc, n, "char"), "title": active_clips(doc, n, "title"),
            "cap": caption_at(doc, n) if captions else None}


def chunk_clip_ids(doc: dict, first: int, last: int, captions: bool) -> set[str]:
    """Every clip that shapes frames first..last-1 (including a caption's narration clip and a transition's
    outgoing clip), for the chunk's cache key."""
    by_id = {c["id"]: c for c in doc["clips"]}
    ids: set[str] = set()
    for n in range(first, last):
        scene = scene_at(doc, n, captions)
        for clip, prev in scene["bg"]:
            ids.add(clip["id"])
            if prev:
                ids.add(prev["id"])
        ids.update(c["id"] for c in scene["char"] + scene["title"])
        if scene["cap"]:
            ids.add(scene["cap"]["id"])
            if scene["cap"].get("link") in by_id:
                ids.add(scene["cap"]["link"])
    return ids


def mouth_shape_at(clips: list, clip: dict, frame: int, tracks: dict, muted: bool = False,
                   speakers: dict | None = None) -> str:
    """Which mouth a speaking rig shows at a frame: the letter at the frame's offset into the mouth track of the
    narration playing (the clip it follows, or else the first narration clip with word timings under the frame
    that is not another character's line; with `own`, only a narration whose speaker is the clip's rig; speakers:
    narration asset -> the character who says it), as a shape name: "closed", "small", "open" or "round". Closed
    when the clip has no mouth, nothing with timings is playing, or the narration is muted."""
    m = clip.get("mouth")
    if not m or muted:
        return "closed"
    for c in clips:
        if c["track"] != "nar" or (m.get("nar") and c["id"] != m["nar"]) or c.get("asset") not in tracks:
            continue
        said_by = (speakers or {}).get(c.get("asset"))
        if m.get("own") and said_by != clip.get("asset"):
            continue
        if not m.get("nar") and said_by and said_by != clip.get("asset"):
            continue   # another character's line never moves this mouth (TASK-093)
        if c["start"] <= frame < c["start"] + c["len"]:
            i = c.get("in", 0) + frame - c["start"]
            track = tracks[c["asset"]]
            return editor.MOUTH_LETTERS.get(track[i] if 0 <= i < len(track) else "c", "closed")
    return "closed"


# ----------------------------------------------------------------------------
# Ducking (TASK-048): the music dips while the narration speaks. A frame speaks when the narration's waveform peak
# there (editor/waveforms/, one per frame) reaches a share of that sound's loudest peak; the dip starts a little
# before the speech, holds over the gaps between words and ramps down and up in straight lines. pose.js
# duckEnvelope is the twin the preview plays with, and tests/vectors/pose.json holds cases both answer alike.
# ----------------------------------------------------------------------------
DUCK_THRESHOLD = 0.1   # a frame speaks when its peak reaches this share of the sound's loudest (-20 dB)
DUCK_LEAD = 3          # frames the dip starts before the speech
DUCK_HOLD = 10         # frames it holds after the last spoken frame (the gaps between words)
DUCK_ATTACK = 4        # frames to go all the way down
DUCK_RELEASE = 15      # frames to come all the way back up


def duck_envelope(clips: list, peaks: dict, depth: float, first: int, last: int, muted: bool = False) -> list[float]:
    """The music's gain (1 = as set) at each frame first..last-1: down by `depth` dB while a narration clip
    speaks. `peaks` maps a sound to its per-frame peaks; a narration whose peaks are unknown speaks for its whole
    length, and a muted or silent (volume 0) narration never does. Worked out from frame 0, so a range export
    dips exactly as the whole timeline does."""
    if last <= first:
        return []
    if depth <= 0 or muted:
        return [1.0] * (last - first)
    n = last + DUCK_LEAD
    active = [False] * n
    for c in clips:
        if c.get("track") != "nar" or c.get("vol", 80) <= 0:
            continue
        p = peaks.get(c.get("asset")) or None
        top = max(p) if p else 0
        for f in range(max(c["start"], 0), min(c["start"] + c["len"], n)):
            i = c.get("in", 0) + f - c["start"]
            if p is None or (top > 0 and 0 <= i < len(p) and p[i] >= DUCK_THRESHOLD * top):
                active[f] = True
    speak = [False] * last
    on = -10 ** 9
    for f in range(last):
        if active[f]:
            on = f
        speak[f] = f - on <= DUCK_HOLD
    upcoming = 10 ** 9
    for f in range(n - 1, -1, -1):
        if active[f]:
            upcoming = f
        if f < last and upcoming - f <= DUCK_LEAD:
            speak[f] = True
    low = 10 ** (-min(depth, editor.MAX_DUCK) / 20)
    down, up = (1 - low) / DUCK_ATTACK, (1 - low) / DUCK_RELEASE
    g, out = 1.0, []
    for f in range(last):
        target = low if speak[f] else 1.0
        if f == 0:
            g = target
        elif target < g:
            g = max(target, g - down)
        elif target > g:
            g = min(target, g + up)
        if f >= first:
            out.append(g)
    return out


def narration_peaks(project: Path, doc: dict) -> dict:
    """The per-frame peaks of every sound on Narration (made now when not cached); a sound that cannot be read is
    left out, so it ducks the music for its whole length."""
    peaks = {}
    for aid in {c["asset"] for c in doc["clips"] if c["track"] == "nar" and c.get("asset")}:
        try:
            peaks[aid] = editor.waveform(project, aid, doc)
        except (RuntimeError, OSError, ValueError, subprocess.CalledProcessError) as e:
            common.log(f"Editor: no waveform for {aid} ({type(e).__name__}), so it ducks the music throughout")
    return peaks


def write_duck(gains: list[float], seconds: float, path: Path) -> Path:
    """The per-frame gains as raw mono 32-bit float samples at 48 kHz, joined by straight lines (the export's
    music is multiplied by it)."""
    import numpy as np
    rate = 48000
    count = max(1, int(round(seconds * rate)))
    at = np.arange(count, dtype=float) * (config.FPS / rate)   # frames from the export's start
    np.interp(at, np.arange(len(gains), dtype=float), np.asarray(gains, dtype=float)).astype("<f4").tofile(path)
    return path


# ----------------------------------------------------------------------------
# Source pictures: images decoded once, a clip's frames in order from an FFmpeg pipe
# ----------------------------------------------------------------------------
class FrameSource:
    """Frames of a clip at config.FPS from `first` on, decoded by FFmpeg into raw RGB. Frames are asked for in
    order; one past the end is the last one shown (a transition's outgoing clip holds its last frame). With
    `alpha` the clip is a layer with transparency (a .webm: VP9, whose transparency only libvpx's decoder reads),
    and its frames come as RGBA."""

    def __init__(self, path: Path, first: int, w: int, h: int, alpha: bool = False):
        from PIL import Image
        self.w, self.h, self.next, self.last = w, h, first, None
        self.mode = "RGBA" if alpha else "RGB"
        self.blank = Image.new(self.mode, (w, h), (0, 0, 0, 0) if alpha else (0, 0, 0))
        vf = f"fps={config.FPS},scale={w}:{h}:in_color_matrix={render.source_matrix(path)}:flags=bilinear"
        self.proc = subprocess.Popen(["ffmpeg", "-v", "error", *(["-c:v", "libvpx-vp9"] if alpha else []),
                                      "-ss", f"{first / config.FPS:.6f}", "-i", str(path),
                                      "-vf", vf, "-f", "rawvideo", "-pix_fmt", "rgba" if alpha else RAW_FORMAT, "-"],
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def get(self, index: int):
        from PIL import Image
        size = self.w * self.h * len(self.mode)
        while self.next <= index and self.proc.stdout:
            data = self.proc.stdout.read(size)
            if len(data) < size:   # the end of the clip
                self.proc.stdout.close()
                self.proc.stdout = None
                break
            self.last = Image.frombytes(self.mode, (self.w, self.h), data)
            self.next += 1
        return self.last or self.blank

    def close(self) -> None:
        try:
            if self.proc.stdout:
                self.proc.stdout.close()
            self.proc.kill()
            self.proc.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            pass


_images: dict = {}
_images_lock = threading.Lock()


def load_image(path: Path):
    """An image as RGBA, decoded once per file version (shared by every chunk and export)."""
    from PIL import Image
    key = (str(path), *render._file_sig(path))
    with _images_lock:
        img = _images.get(key)
        if img is None:
            with Image.open(path) as src:
                img = src.convert("RGBA")
            if len(_images) > 64:
                _images.clear()
            _images[key] = img
    return img


class Sources:
    """The pictures one chunk needs: images from the cache, clips through one FrameSource each."""

    def __init__(self, project: Path, doc: dict):
        self.project, self.doc, self.videos = project, doc, {}
        self._mouths = None

    def frame(self, clip: dict, n: int):
        asset = self.doc["assets"][clip["asset"]]
        path = self.project / asset["file"]
        if asset["kind"] == "image":
            pid = editor.flip_picture(asset, n - clip["start"])   # a flip-book: this frame's picture
            return load_image(self.project / self.doc["assets"][pid]["file"] if pid else path)
        index = min(clip.get("in", 0) + (n - clip["start"]), (asset.get("frames") or 1) - 1)
        vs = self.videos.get(clip["id"])
        if vs is None:
            vs = self.videos[clip["id"]] = FrameSource(path, index, asset["width"], asset["height"], bool(asset.get("alpha")))
        return vs.get(index)

    def image(self, aid: str):
        """A picture asset (a rig's part) from the cache."""
        return load_image(self.project / self.doc["assets"][aid]["file"])

    def mouths(self) -> dict:
        """The mouth track of every narration with word timings, by asset id (read once per chunk)."""
        if self._mouths is None:
            self._mouths = editor.mouth_tracks(self.project, self.doc)
        return self._mouths

    def close(self) -> None:
        for vs in self.videos.values():
            vs.close()
        self.videos.clear()


# ----------------------------------------------------------------------------
# Drawing: fonts, titles, captions, the tint matrix, one layer's warp and the alpha blend
# ----------------------------------------------------------------------------
_fonts: dict = {}


def title_font(size: float):
    """The bundled bold font at a size (Geist, which the design uses), or the thumbnail font as a fallback."""
    from PIL import ImageFont
    px = max(1, int(round(size)))
    font = _fonts.get(px)
    if font is None:
        font = ImageFont.truetype(str(FONT_FILE), px) if FONT_FILE.exists() else render.load_font(px)
        if len(_fonts) > 64:
            _fonts.clear()
        _fonts[px] = font
    return font


def _css_matrix(kind: str, v: float):
    import numpy as np
    if kind == "sepia":
        return np.array([[0.393, 0.769, 0.189], [0.349, 0.686, 0.168], [0.272, 0.534, 0.131]])
    if kind == "saturate":
        return np.array([[0.213 + 0.787 * v, 0.715 - 0.715 * v, 0.072 - 0.072 * v],
                         [0.213 - 0.213 * v, 0.715 + 0.285 * v, 0.072 - 0.072 * v],
                         [0.213 - 0.213 * v, 0.715 - 0.715 * v, 0.072 + 0.928 * v]])
    c, s = math.cos(math.radians(v)), math.sin(math.radians(v))   # hue-rotate
    return np.array([[0.213 + c * 0.787 - s * 0.213, 0.715 - c * 0.715 - s * 0.715, 0.072 - c * 0.072 + s * 0.928],
                     [0.213 - c * 0.213 + s * 0.143, 0.715 + c * 0.285 + s * 0.140, 0.072 - c * 0.072 - s * 0.283],
                     [0.213 - c * 0.213 - s * 0.787, 0.715 - c * 0.715 + s * 0.715, 0.072 + c * 0.928 + s * 0.072]])


_tint = None


def tint_matrix():
    """The design's Tint as one 3 × 3 colour matrix: CSS sepia(1) saturate(2.2) hue-rotate(-18deg), applied in
    that order (the preview uses the CSS filter itself)."""
    global _tint
    if _tint is None:
        _tint = _css_matrix("hue", -18) @ _css_matrix("saturate", 2.2) @ _css_matrix("sepia", 1)
    return _tint


_text_images: dict = {}
_text_lock = threading.Lock()


def title_image(text: str, size: float):
    """A title's text in the bold font with its soft shadow, as an RGBA image (cached)."""
    from PIL import Image, ImageDraw, ImageFilter
    key = ("title", text, round(size, 1))
    with _text_lock:
        img = _text_images.get(key)
    if img is not None:
        return img
    font = title_font(size)
    offset, blur, opacity = TITLE_SHADOW[0] * size, TITLE_SHADOW[1] * size, TITLE_SHADOW[2]
    pad = int(math.ceil(3 * blur + offset)) + 2
    left, top, right, bottom = font.getbbox(text)
    w, h = right - left + 2 * pad, bottom - top + 2 * pad
    shadow = Image.new("L", (w, h), 0)
    ImageDraw.Draw(shadow).text((pad - left, pad - top + offset), text, font=font, fill=int(255 * opacity))
    if blur >= 0.5:
        shadow = shadow.filter(ImageFilter.GaussianBlur(blur))
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    img.putalpha(shadow)
    ImageDraw.Draw(img).text((pad - left, pad - top), text, font=font, fill=(255, 255, 255, 255))
    with _text_lock:
        if len(_text_images) > 64:
            _text_images.clear()
        _text_images[key] = img
    return img


def wrap_caption(text: str, font, width: float) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if line and font.getlength(trial) > width:
            lines.append(line)
            line = word
        else:
            line = trial
    return lines + [line] if line else []


def caption_image(text: str, W: int, H: int):
    """The caption box for a canvas: bold white text on the dark rounded box, as an RGBA image and where its
    top-left corner goes (centred, its bottom at CAPTION_BOTTOM of the height)."""
    from PIL import Image, ImageDraw
    key = ("cap", text, W, H)
    with _text_lock:
        hit = _text_images.get(key)
    if hit is not None:
        return hit
    size = CAPTION_SIZE * min(W, H)
    font = title_font(size)
    pad_x, pad_y, radius = 0.7 * size, 0.3 * size, 0.4 * size
    lines = wrap_caption(text, font, CAPTION_WIDTH * W - 2 * pad_x) or [""]
    line_h = size * 1.25
    text_w = max(font.getlength(line) for line in lines)
    w, h = int(math.ceil(text_w + 2 * pad_x)), int(math.ceil(len(lines) * line_h + 2 * pad_y))
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=CAPTION_BOX)
    ascent = font.getbbox("Hg")[1]
    for k, line in enumerate(lines):
        lw = font.getlength(line)
        draw.text(((w - lw) / 2, pad_y + k * line_h + (line_h - size) / 2 - ascent * 0.5), line,
                  font=font, fill=(255, 255, 255, 255))
    out = (img, int(round((W - w) / 2)), int(round(CAPTION_BOTTOM * H - h)))
    with _text_lock:
        if len(_text_images) > 64:
            _text_images.clear()
        _text_images[key] = out
    return out


def _reduced(img, sx: float, sy: float):
    """A source shrunk by an integer factor first when it is drawn much smaller than it is, so the warp's
    bilinear sampling does not alias."""
    factor = int(min(1 / sx, 1 / sy)) if sx > 0 and sy > 0 else 1
    if factor >= 2:
        return img.reduce(factor), factor
    return img, 1


def larger_canvas(W: int, H: int) -> bool:
    """Whether a canvas is larger than the Editor's own (an export at 1440p or 4K, docs/HIDEF_PLAN.md)."""
    return max(W, H) > max(max(size) for size in editor.CANVASES.values())


def enlarging(W: int, H: int, sx: float, sy: float) -> bool:
    """Whether a picture shown at sx × sy of its own size on a W × H canvas is scaled with the sharper filter
    (bicubic): one enlarged on a canvas larger than the Editor's own, where a bilinear enlargement shows as soft.
    At the Editor's own sizes everything is scaled as it always was (bilinear), so their frames do not change."""
    return larger_canvas(W, H) and (sx > 1 or sy > 1)


def warp(img, lay: dict, W: int, H: int, pad: int = 0, flip: bool = False):
    """The layer as canvas pixels: the source picture (mirrored left to right when `flip`) scaled to lay['w'] ×
    lay['h'], rotated by lay['rot'] about its centre and centred on (lay['cx'], lay['cy']), produced only for the
    part on the canvas (plus `pad` transparent pixels around it, for a shadow). Returns (RGBA image, left, top)
    or None when it is off the canvas. An unrotated layer is a scaled copy of the part that shows (Pillow's
    quick resize); a rotated one is an affine warp."""
    from PIL import Image
    if lay["w"] <= 0 or lay["h"] <= 0 or lay["op"] <= 0:
        return None
    w0, h0 = img.size
    img, factor = _reduced(img, lay["w"] / w0, lay["h"] / h0)
    if flip:
        img = img.transpose(Image.FLIP_LEFT_RIGHT)
    w0, h0 = img.size
    sx, sy = lay["w"] / w0, lay["h"] / h0
    resample = Image.BICUBIC if enlarging(W, H, sx, sy) else Image.BILINEAR
    rot = lay["rot"] % 360
    if rot < 1e-6 or rot > 360 - 1e-6:
        left, top = lay["cx"] - lay["w"] / 2, lay["cy"] - lay["h"] / 2
        x0, y0 = max(0, int(math.floor(left))), max(0, int(math.floor(top)))
        x1, y1 = min(W, int(math.ceil(left + lay["w"]))), min(H, int(math.ceil(top + lay["h"])))
        if x1 <= x0 or y1 <= y0:
            return None
        box = (max(0.0, (x0 - left) / sx), max(0.0, (y0 - top) / sy),
               min(float(w0), (x1 - left) / sx), min(float(h0), (y1 - top) / sy))
        region = img.resize((x1 - x0, y1 - y0), resample, box=box)   # RGB stays RGB: it pastes faster
        if pad:
            padded = Image.new("RGBA", (region.width + 2 * pad, region.height + 2 * pad), (0, 0, 0, 0))
            padded.paste(region.convert("RGBA"), (pad, pad))
            return padded, x0 - pad, y0 - pad
        return region, x0, y0
    th = math.radians(lay["rot"])
    c, s = math.cos(th), math.sin(th)
    hw, hh = lay["w"] / 2, lay["h"] / 2
    corners = [(lay["cx"] + c * dx - s * dy, lay["cy"] + s * dx + c * dy)
               for dx, dy in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh))]
    x0 = max(0, int(math.floor(min(x for x, _ in corners))) - pad)
    y0 = max(0, int(math.floor(min(y for _, y in corners))) - pad)
    x1 = min(W, int(math.ceil(max(x for x, _ in corners))) + pad)
    y1 = min(H, int(math.ceil(max(y for _, y in corners))) + pad)
    if x1 <= x0 or y1 <= y0:
        return None
    # The inverse mapping, canvas pixel -> source pixel, for Image.transform
    a, b, cc = c / sx, s / sx, (-c * lay["cx"] - s * lay["cy"]) / sx + w0 / 2
    d, e, f = -s / sy, c / sy, (s * lay["cx"] - c * lay["cy"]) / sy + h0 / 2
    data = (a, b, a * x0 + b * y0 + cc, d, e, d * x0 + e * y0 + f)
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    region = img.transform((x1 - x0, y1 - y0), Image.AFFINE, data, resample=resample)
    return region, x0, y0


_alpha_luts: dict = {}


def blend(canvas, rgba, left: int, top: int, opacity: float) -> None:
    """Alpha-composite an RGBA image onto the RGBA canvas (opaque) at (left, top), its alpha scaled by
    `opacity`; the part off the canvas is dropped. Pillow does the compositing, so it is quick and releases
    the GIL for the other chunks."""
    if opacity <= 0:
        return
    W, H = canvas.size
    w, h = rgba.size
    x0, y0, x1, y1 = max(left, 0), max(top, 0), min(left + w, W), min(top + h, H)
    if x1 <= x0 or y1 <= y0:
        return
    if (x0, y0, x1, y1) != (left, top, left + w, top + h):
        rgba = rgba.crop((x0 - left, y0 - top, x1 - left, y1 - top))
    if rgba.mode == "RGB":   # an opaque picture: a plain copy when it is fully visible
        if opacity >= 1:
            canvas.paste(rgba, (x0, y0))
            return
        rgba = rgba.convert("RGBA")
    if opacity < 1:
        key = round(opacity, 3)
        lut = _alpha_luts.get(key)
        if lut is None:
            lut = _alpha_luts[key] = [int(v * key) for v in range(256)]
        rgba = rgba.copy()
        rgba.putalpha(rgba.getchannel("A").point(lut))
    canvas.alpha_composite(rgba, dest=(x0, y0))


def draw_layer(canvas, img, lay: dict, W: int, H: int, tint: bool = False, shadow: bool = False,
               flip: bool = False) -> None:
    """One picture layer onto the canvas: its drop shadow first (the layer's alpha, blurred and offset down),
    then the warped picture (mirrored when `flip`), tinted if asked, at the layer's opacity."""
    import numpy as np
    from PIL import Image, ImageFilter
    blur = SHADOW * min(W, H) if shadow else 0
    pad = int(math.ceil(4 * blur)) if shadow else 0
    placed = warp(img, lay, W, H, pad, flip)
    if placed is None:
        return
    region, x0, y0 = placed
    if shadow:
        alpha = region.getchannel("A") if region.mode == "RGBA" else Image.new("L", region.size, 255)
        sh = Image.new("RGBA", region.size, (0, 0, 0, 0))
        sh.putalpha(alpha.filter(ImageFilter.GaussianBlur(blur)))
        blend(canvas, sh, x0, y0 + int(round(blur)), lay["op"] * SHADOW_OPACITY)
    if tint:
        arr = np.asarray(region, dtype=np.float32)
        rgb = np.clip(arr[..., :3] @ tint_matrix().T.astype(np.float32), 0, 255).astype(np.uint8)
        region = (Image.fromarray(np.concatenate([rgb, arr[..., 3:4].astype(np.uint8)], axis=2), "RGBA")
                  if region.mode == "RGBA" else Image.fromarray(rgb, "RGB"))
    blend(canvas, region, x0, y0, lay["op"])


def draw_clip(canvas, doc: dict, clip: dict, n: int, sources: Sources, W: int, H: int) -> None:
    facing = facing_at(clip, n, W, H)   # its flip and turn, with its heading (face, orient)
    pose = dict(pose_at(clip, n), rot=facing["rot"])
    tint, shadow, flip = bool(clip.get("tint")), bool(clip.get("shadow")), facing["flip"]
    if clip["track"] == "title":
        lay = layout("title", pose, W, H)
        img = title_image(clip["text"], lay["font"])
        lay.update(w=img.width, h=img.height)
    else:
        asset = doc["assets"][clip["asset"]]
        if asset["kind"] == "rig":   # every part, back to front, each with the clip's effects; a mouth by the narration
            parts = {p["id"]: p for p in asset["parts"]}
            mouth = clip.get("mouth") or {}
            speakers = {aid: a["speaker"] for aid, a in doc["assets"].items() if a.get("speaker")} if mouth else None
            shape = (mouth_shape_at(doc["clips"], clip, n, sources.mouths(), bool((doc.get("muted") or {}).get("nar")),
                                    speakers) if mouth else "closed")
            for lay in rig_layouts(asset, clip, n, W, H, rig_sizes(doc, asset)):
                part = parts[lay["part"]]
                pic = (part.get("shapes") or {}).get(shape) if part["id"] == mouth.get("part") else None
                draw_layer(canvas, sources.image(pic or part["asset"]), lay, W, H, tint, shadow, flip)
            return
        img = sources.frame(clip, n)
        lay = layout(clip["track"], pose, W, H, img.width, img.height)
    draw_layer(canvas, img, lay, W, H, tint, shadow, flip)


def mix(a, b, effect: str, t: float, W: int):
    """The transition picture between the outgoing frame `a` and the incoming `b`, `t` from 0 to 1."""
    if effect == "fade":
        return a * (1 - t) + b * t
    if effect in ("fadeblack", "fadewhite"):
        level = 255.0 if effect == "fadewhite" else 0.0
        if t < 0.5:
            return a * (1 - 2 * t) + level * (2 * t)
        return b * (2 * t - 1) + level * (2 - 2 * t)
    out = a.copy()
    if effect == "wipeleft":      # the new picture comes in from the right edge, moving left
        edge = int(round(W * (1 - t)))
        out[:, edge:] = b[:, edge:]
    elif effect == "wiperight":
        edge = int(round(W * t))
        out[:, :edge] = b[:, :edge]
    elif effect == "slideleft":   # both pictures move left; the new one follows the old
        shift = int(round(W * t))
        if shift:
            out[:, :W - shift] = a[:, shift:]
            out[:, W - shift:] = b[:, :shift]
    elif effect == "slideright":
        shift = int(round(W * t))
        if shift:
            out[:, shift:] = a[:, :W - shift]
            out[:, :shift] = b[:, W - shift:]
    else:
        return a * (1 - t) + b * t
    return out


def render_frame(doc: dict, n: int, size: tuple[int, int], captions: bool, sources: Sources):
    """Frame n of the timeline as an H × W × 3 uint8 array."""
    import numpy as np
    from PIL import Image
    W, H = size
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    scene = scene_at(doc, n, captions)
    for clip, prev in scene["bg"]:
        if prev is None:
            draw_clip(canvas, doc, clip, n, sources, W, H)
            continue
        tr = clip["transition"]
        t = (n - clip["start"]) / (tr["frames"] - 1) if tr["frames"] > 1 else 1.0
        outgoing, incoming = canvas.copy(), canvas.copy()
        draw_clip(outgoing, doc, prev, n, sources, W, H)
        draw_clip(incoming, doc, clip, n, sources, W, H)
        mixed = mix(np.asarray(outgoing.convert("RGB"), np.float32), np.asarray(incoming.convert("RGB"), np.float32),
                    tr["effect"], t, W)
        canvas = Image.fromarray(np.clip(mixed, 0, 255).astype(np.uint8), "RGB").convert("RGBA")
    for clip in scene["char"] + scene["title"]:
        draw_clip(canvas, doc, clip, n, sources, W, H)
    if scene["cap"]:
        img, left, top = caption_image(scene["cap"]["text"], W, H)
        blend(canvas, img, left, top, 1.0)
    return np.asarray(canvas.convert("RGB"))


# ----------------------------------------------------------------------------
# Chunks: about EDITOR_CHUNK_SECONDS of frames each, encoded by FFmpeg and cached by what they show
# ----------------------------------------------------------------------------
def chunk_frames() -> int:
    return max(1, int(round(config.EDITOR_CHUNK_SECONDS * config.FPS)))


def chunk_ranges(first: int, last: int) -> list[tuple[int, int]]:
    step = chunk_frames()
    return [(a, min(a + step, last)) for a in range(first, last, step)]


def chunk_key(project: Path, doc: dict, size: tuple[int, int], first: int, last: int, captions: bool,
              encode: list | None = None) -> str:
    """What frames first..last-1 are made of: the clips that shape them in their draw order (the document's
    order: a clip brought forward changes the picture), their files' signatures, the canvas size, the
    compositor version, and the frames a second and encoder settings the chunk's file is written with (`encode`:
    config.export_encode's for the export's size level and codec; none: ENCODE. Changed settings make a chunk
    anew; a chunk of another size or codec is kept beside this one). The same key means the same file."""
    ids = chunk_clip_ids(doc, first, last, captions)
    clips = [c for c in doc["clips"] if c["id"] in ids]
    if any(c.get("mouth") for c in clips):   # a speaking rig: the narration playing shapes the picture too
        clips += sorted((c for c in doc["clips"] if c["track"] == "nar" and c["start"] < last and c["start"] + c["len"] > first),
                        key=lambda c: c["id"])
        clips.append({"muted_nar": bool((doc.get("muted") or {}).get("nar"))})
    files = {}
    for c in clips:
        if c.get("asset") and c["asset"] not in files:
            files[c["asset"]] = asset_signature(project, doc, c["asset"])
    raw = json.dumps([COMPOSE_VERSION, list(size), first, last, captions, clips, files, config.FPS,
                      config.ENCODE if encode is None else encode], sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def asset_signature(project: Path, doc: dict, aid: str):
    """What an asset's picture is made of: its file and that file's signature, or for a rig its parts, poses and
    box with each part's file signature."""
    a = doc["assets"][aid]
    if a["kind"] == "rig":
        pictures = [pid for p in a["parts"] for pid in (p["asset"], *(p.get("shapes") or {}).values())]
        return {"parts": a["parts"], "poses": a.get("poses") or {}, "width": a["width"], "height": a["height"],
                "files": {pid: asset_signature(project, doc, pid) for pid in pictures}}
    if a.get("pictures"):   # a flip-book: each picture's file, and the rate they show at
        return {"pictures": [asset_signature(project, doc, pid) for pid in a["pictures"]], "rate": a.get("rate")}
    sig = [a["file"], *render._file_sig(project / a["file"])]
    if a.get("align") and (project / a["align"]).is_file():   # a narration's word timings move mouths
        sig += [a["align"], *render._file_sig(project / a["align"])]
    if a.get("speaker"):   # (a character's line: its mouth may follow only its own lines)
        sig += ["speaker", a["speaker"]]
    return sig


# The encoders' memory on a canvas larger than the Editor's own (docs/HIDEF_PLAN.md, measured for TASK-140). An
# H.264 encoder holds the frames it looks ahead at, its references and some for each of its threads; left to itself
# on a computer of 20 threads it runs 30 threads, and four such encoders held 16 GB at 3840×2160. With 5 threads
# each they held 8.3 GB there and 4 GB at 2560×1440, which the numbers below give within a twentieth. So an encoder
# of a larger canvas gets its share of the processor's threads and no more, and fewer chunks are made at once where
# the encoders would not fit the computer's memory. The frames are drawn far more slowly than they are encoded, so
# this costs no time (measured). At the Editor's own sizes nothing changes.
#
# An H.265 encoder (TASK-143) always gets its share of the threads, at the Editor's own sizes too: no file of
# its making is older than this, and left to itself it starts a pool of every thread the computer has for each
# chunk. Measured with one encoder fed as fast as it takes frames: it holds about 66 frames whatever its threads and
# one more for each (0.97 GB at 2560×1440 and 2.06 GB at 3840×2160 with 5 threads, which the numbers below give within
# a tenth; an H.264 encoder fed the same way held 1.11 and 2.38 GB, 0.2 to 0.4 GB more than its numbers say).
ENCODER_FRAME_BYTES = 4.0    # an encoder's memory for one frame it holds, in bytes a pixel
ENCODER_FRAMES = 50          # the frames it holds whatever its threads (the 40 it looks ahead at, its references)
ENCODER_THREAD_FRAMES = 3    # and for each thread
ENCODER_MEMORY_SHARE = 0.5   # the share of the computer's memory an export's encoders may fill
HEVC_FRAME_BYTES = 4.0       # the same three for an H.265 encoder
HEVC_FRAMES = 66
HEVC_THREAD_FRAMES = 1


def physical_memory() -> int | None:
    """The computer's memory in bytes, or None where it cannot be asked (Windows without WSL)."""
    try:
        return int(os.sysconf("SC_PHYS_PAGES")) * int(os.sysconf("SC_PAGE_SIZE"))
    except (AttributeError, ValueError, OSError):
        return None


def encoder_threads(size: tuple[int, int], workers: int, codec: str | None = None) -> int | None:
    """The threads one encoder gets when `workers` chunks are made at once: on a canvas larger than the Editor's
    own, and for H.265 on any canvas, its share of the processor's (2 at least). None for H.264 at the Editor's
    own sizes: the encoder's own choice, as always, so their files do not change."""
    if not larger_canvas(*size) and (codec or config.EXPORT_CODEC) == config.EXPORT_CODEC:
        return None
    return max(2, (os.cpu_count() or 2) // max(int(workers), 1))


def encoder_memory(size: tuple[int, int], threads: int, codec: str | None = None) -> float:
    """About how many bytes one encoder of a canvas holds at its fullest, with that many threads."""
    if (codec or config.EXPORT_CODEC) != config.EXPORT_CODEC:
        return size[0] * size[1] * HEVC_FRAME_BYTES * (HEVC_FRAMES + HEVC_THREAD_FRAMES * threads)
    return size[0] * size[1] * ENCODER_FRAME_BYTES * (ENCODER_FRAMES + ENCODER_THREAD_FRAMES * threads)


def export_workers(size: tuple[int, int], chunks: int, codec: str | None = None) -> int:
    """How many chunks of an export are made at once: render_jobs, no more than there are chunks, and where its
    encoders get a share of the threads (encoder_threads) no more than their memory allows (one at least)."""
    workers = max(1, min(render.render_jobs(), chunks))
    memory = physical_memory()
    if memory and encoder_threads(size, workers, codec):
        while workers > 1 and workers * encoder_memory(size, encoder_threads(size, workers, codec), codec) > memory * ENCODER_MEMORY_SHARE:
            workers -= 1
    return workers


def encode_args(threads: int | None = None, encode: list | None = None) -> list:
    """The encoder's settings (`encode`; none: ENCODE), with its number of threads when one is given: for H.264
    FFmpeg's own -threads, for H.265 the size of the encoder's pool of threads (it has no other limit)."""
    encode = list(config.ENCODE if encode is None else encode)
    if not threads:
        return encode
    if "-x265-params" in encode:
        at = encode.index("-x265-params") + 1
        return [*encode[:at], f"{encode[at]}:pools={int(threads)}", *encode[at + 1:]]
    return [*encode, "-threads", str(int(threads))]


def encoder(out: Path, size: tuple[int, int], threads: int | None = None, encode: list | None = None) -> subprocess.Popen:
    """FFmpeg taking raw RGB frames on stdin and writing a chunk with the encoder settings `encode` (none: the
    pipeline's own, H.264) and colour tags (bt709), so chunks join and match the scene renderer's output."""
    W, H = size
    vf = f"scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,{render.TAG_BT709}"
    return subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", RAW_FORMAT, "-s", f"{W}x{H}",
                             "-r", str(config.FPS), "-i", "-", "-vf", vf, "-an", *encode_args(threads, encode), str(out)],
                            stdin=subprocess.PIPE, stderr=subprocess.PIPE)


def plain_background(doc: dict, first: int, last: int, captions: bool) -> dict | None:
    """The one Background clip that is all of frames first..last-1 (no keyframes, the default pose, no tint,
    shadow or transition, nothing drawn over it, no caption), or None. Such a chunk is FFmpeg's alone."""
    clip = None
    for n in range(first, last):
        scene = scene_at(doc, n, captions)
        if len(scene["bg"]) != 1 or scene["bg"][0][1] or scene["char"] or scene["title"] or scene["cap"]:
            return None
        c = scene["bg"][0][0]
        if clip is None:
            clip = c
        elif c is not clip:
            return None
    if clip is None or clip.get("kfs") or clip.get("tint") or clip.get("shadow") or clip.get("transition"):
        return None
    if any(float(clip.get(k, v)) != v for k, v in editor.POSE.items()):
        return None
    return clip


def render_plain(project: Path, doc: dict, clip: dict, first: int, last: int, size: tuple[int, int], out: Path,
                 threads: int | None = None, encode: list | None = None) -> None:
    """A chunk that is one full-frame Background clip, scaled and cropped by FFmpeg (the scene renderer's chain).
    Enlarged onto a canvas larger than the Editor's own it is scaled as the compositor scales it (enlarging)."""
    W, H = size
    asset = doc["assets"][clip["asset"]]
    src = project / asset["file"]
    tail = (f"crop={W}:{H},setsar=1,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,{render.TAG_BT709}")
    cover = max(W / max(int(asset.get("width") or W), 1), H / max(int(asset.get("height") or H), 1))   # how far it is scaled to fill the frame
    flags = "bicubic" if enlarging(W, H, cover, cover) else "bilinear"
    if asset["kind"] == "image":
        inputs = ["-loop", "1", "-framerate", str(config.FPS), "-i", str(src)]
        vf = f"scale={W}:{H}:force_original_aspect_ratio=increase:flags={flags},{tail}"
    else:
        start = clip.get("in", 0) + (first - clip["start"])
        inputs = ["-ss", f"{start / config.FPS:.6f}", "-i", str(src)]
        vf = (f"fps={config.FPS},scale={W}:{H}:force_original_aspect_ratio=increase"
              f":in_color_matrix={render.source_matrix(src)}:flags={flags},{tail}")
    common.run(["ffmpeg", "-y", "-v", "error", *inputs, "-vf", vf, "-an", "-frames:v", last - first, *encode_args(threads, encode), out])


def render_chunk(project: Path, doc: dict, size: tuple[int, int], first: int, last: int, captions: bool,
                 out: Path, threads: int | None = None, encode: list | None = None) -> Path:
    """Frames first..last-1 as one file (video only; H.264 unless `encode` says another codec), through FFmpeg
    alone when the chunk is a plain Background clip, otherwise frame by frame through the compositor. `threads`:
    the encoder's (encoder_threads); `encode`: its settings (config.export_encode; none: ENCODE)."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".part.mp4")
    plain = plain_background(doc, first, last, captions)
    if plain is not None:
        render_plain(project, doc, plain, first, last, size, tmp, threads, encode)
        tmp.replace(out)
        return out
    sources = Sources(project, doc)
    proc = encoder(tmp, size, threads, encode)
    try:
        for n in range(first, last):
            proc.stdin.write(render_frame(doc, n, size, captions, sources).tobytes())
        proc.stdin.close()
        err = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
        if proc.wait() != 0:
            raise RuntimeError(f"FFmpeg could not encode frames {first}-{last}: {err[-800:]}")
    except BaseException:
        proc.kill()
        tmp.unlink(missing_ok=True)
        raise
    finally:
        sources.close()
    tmp.replace(out)
    return out


def chunk_cache(project: Path) -> Path:
    return project / editor.EDITOR_DIR / "cache" / "chunks"


# ----------------------------------------------------------------------------
# Sound: every audio clip at its volume and fades, placed at its frame, mixed and normalised to the pipeline's
# loudness; then onto the picture
# ----------------------------------------------------------------------------
def audio_clips(doc: dict, first: int, last: int) -> list[dict]:
    """The audio clips that sound between frames first and last-1, on tracks that are not muted, in list order."""
    muted = doc.get("muted") or {}
    return [c for c in doc["clips"] if c["track"] in editor.AUDIO_TRACKS and not muted.get(c["track"])
            and c.get("vol", 80) > 0 and c["start"] < last and c["start"] + c["len"] > first]


def mix_audio(project: Path, doc: dict, picture: Path, out: Path, first: int, last: int) -> Path:
    """The export: `picture` (video only) with the timeline's sound from frame `first` to `last`. Each audio
    clip is cut from its source at its offset, set to its volume (0 to 100, linear), faded in and out and
    delayed to its frame; all are summed, then the whole is brought to VOICE_LUFS with one gain (the levels
    the creator set stay as they are) and limited at -1 dBTP. With the document's `duck` above 0, the Music
    track's sum is multiplied by duck_envelope while the narration speaks. A timeline without sound gets silence,
    so every export has an audio stream."""
    fps = config.FPS
    clips = audio_clips(doc, first, last)
    out = Path(out)
    music = [k for k, c in enumerate(clips) if c["track"] == "mus"]
    depth = float(doc.get("duck") or 0)
    envelope = None
    if depth > 0 and music and not (doc.get("muted") or {}).get("nar"):
        gains = duck_envelope(doc["clips"], narration_peaks(project, doc), depth, first, last)
        if min(gains, default=1.0) < 1.0:
            if common.ffmpeg_has_filter("amultiply"):
                envelope = write_duck(gains, (last - first) / fps, out.with_name(out.stem + "_duck.f32"))
            else:
                common.log("Note: this FFmpeg has no amultiply filter, so the editor's music is not ducked")
    inputs, chains, labels = [], [], []
    for k, c in enumerate(clips):
        asset = doc["assets"][c["asset"]]
        skip = max(first - c["start"], 0)                         # frames of the clip before the export starts
        offset = (c.get("in", 0) + skip) / fps
        length = (min(c["start"] + c["len"], last) - max(c["start"], first)) / fps
        delay = round((max(c["start"], first) - first) * 1000 / fps)
        inputs += ["-ss", f"{offset:.6f}", "-t", f"{length:.6f}", "-i", str((project / asset["file"]).resolve())]
        chain = [render.AUDIO_FORMAT, f"volume={c.get('vol', 80) / 100:.4f}"]
        fade_in, fade_out = c.get("fade_in", 0), c.get("fade_out", 0)
        if fade_in and not skip:
            chain.append(f"afade=t=in:st=0:d={fade_in / fps:.3f}")
        if fade_out and c["start"] + c["len"] <= last:
            chain.append(f"afade=t=out:st={max(length - fade_out / fps, 0):.3f}:d={fade_out / fps:.3f}")
        chain.append(f"adelay=delays={delay}:all=1")
        chains.append(f"[{k}:a]{','.join(chain)}[s{k}]")
        labels.append(f"[s{k}]")
    seconds = (last - first) / fps
    if envelope is not None:   # the Music track summed, then multiplied by the ducking
        inputs += ["-f", "f32le", "-ar", "48000", "-ac", "1", "-i", str(envelope.resolve())]
        bus = [labels[k] for k in music]
        chains.append(f"{''.join(bus)}amix=inputs={len(bus)}:normalize=0:duration=longest,{render.AUDIO_FORMAT}[mb]"
                      if len(bus) > 1 else f"{bus[0]}{render.AUDIO_FORMAT}[mb]")
        chains.append(f"[{len(clips)}:a]pan=stereo|c0=c0|c1=c0,{render.AUDIO_FORMAT}[env]")
        chains.append("[mb][env]amultiply[md]")
        labels = [lab for k, lab in enumerate(labels) if k not in music] + ["[md]"]
    # Quiet as long as the export, mixed in with the clips: the mix is then exactly that long. (It used to be padded
    # without end and trimmed; FFmpeg 9.1 did not stop such a padding after amix and wrote until the disk was full.)
    quiet = len(clips) + (envelope is not None)
    inputs += ["-f", "lavfi", "-t", f"{seconds:.6f}", "-i", "anullsrc=r=48000:cl=stereo"]
    chains.append(f"[{quiet}:a]{render.AUDIO_FORMAT}[quiet]")
    labels.append("[quiet]")
    chains.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:duration=longest[m]" if len(labels) > 1
                  else f"{labels[0]}acopy[m]")
    chains.append(f"[m]atrim=duration={seconds:.6f}[a]")
    mixed = out.with_name(out.stem + "_mix.wav")
    common.run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(chains), "-map", "[a]",
                "-c:a", "pcm_s16le", "-t", f"{seconds:.6f}", mixed], cwd=out.parent)   # (-t: it ends there, whatever happens)
    lufs = render.integrated_loudness(mixed)
    gain = config.VOICE_LUFS - lufs if lufs is not None else 0.0
    limiter = "alimiter=limit=0.891" + (":level=false" if common.ffmpeg_filter_has_option("alimiter", "level") else "")
    common.run(["ffmpeg", "-y", "-v", "error", "-i", str(Path(picture).resolve()), "-i", mixed, "-filter_complex",
                f"[1:a]volume={gain:.2f}dB,{limiter},{render.AUDIO_FORMAT}[a]", "-map", "0:v", "-c:v", "copy",
                "-map", "[a]", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", "-shortest", out],
               cwd=out.parent)
    mixed.unlink(missing_ok=True)
    if envelope is not None:
        envelope.unlink(missing_ok=True)
    return out


def caption_cues(doc: dict, first: int, last: int) -> list[tuple[float, float, str]]:
    """The captions shown between frames first and last-1 as (start, end, text) in seconds from the export's
    start: a linked caption ends with its narration clip, as the picture shows it."""
    by_id = {c["id"]: c for c in doc["clips"]}
    out = []
    for c in sorted((c for c in doc["clips"] if c["track"] == "cap"), key=lambda c: c["start"]):
        end = c["start"] + c["len"]
        link = by_id.get(c.get("link") or "")
        if link:
            end = min(end, link["start"] + link["len"])
        s, e = max(c["start"], first), min(end, last)
        if e > s:
            out.append(((s - first) / config.FPS, (e - first) / config.FPS, c["text"]))
    return out


def write_export_srt(doc: dict, first: int, last: int, path: Path) -> Path:
    """captions.srt for an export of frames first..last-1."""
    entries = [f"{n}\n{render.srt_time(s)} --> {render.srt_time(e)}\n{text}\n"
               for n, (s, e, text) in enumerate(caption_cues(doc, first, last), start=1)]
    Path(path).write_text("\n".join(entries), encoding="utf-8")
    return Path(path)


def thumbnail_frame(video: Path, out: Path, seconds: float, size: tuple[int, int] | None = None) -> Path:
    """One frame of a finished export as a JPEG (the publish screen's picture, and the thumbnail YouTube is
    given). With the export's pixels as `size`, it is at most editor.THUMBNAIL_SIDE on its longer side, whatever
    the export's size: a 4K frame is no better a thumbnail, and YouTube takes one of 2 MB at most."""
    scale = []
    if size and max(size) > editor.THUMBNAIL_SIDE:
        w, h = (max(2, int(round(v * editor.THUMBNAIL_SIDE / max(size) / 2)) * 2) for v in size)
        scale = ["-vf", f"scale={w}:{h}:flags=lanczos"]
    common.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{max(seconds, 0):.3f}", "-i", video, "-frames:v", "1", *scale,
                "-q:v", "3", out])
    return out


def export_video(project: Path, doc: dict, layout_name: str, first: int, last: int, captions: bool, folder: Path,
                 progress=None, size: str | None = None, report: dict | None = None, codec: str | None = None) -> Path:
    """A finished export in `folder`: video.mp4 (the picture from render_picture, at the size level `size` and
    as `codec`, with the sound mixed on) and thumbnail.jpg from a third of the way in. Returns video.mp4."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    picture = render_picture(project, doc, layout_name, first, last, captions, folder / "picture.mp4", progress, size, report, codec)
    video = mix_audio(project, doc, picture, folder / "video.mp4", first, last)
    picture.unlink(missing_ok=True)
    thumbnail_frame(video, folder / "thumbnail.jpg", (last - first) / config.FPS / 3, editor.export_size(layout_name, size))
    return video


def chunk_plan(project: Path, doc: dict, size: tuple[int, int], first: int, last: int, captions: bool,
               encode: list | None = None) -> list[tuple]:
    """The chunks frames first..last-1 are made of at a size with the encoder settings `encode` (none: ENCODE),
    in order: ((a, b), its file in the cache)."""
    cache = chunk_cache(project)
    return [((a, b), cache / f"{chunk_key(project, doc, size, a, b, captions, encode)}.mp4") for a, b in chunk_ranges(first, last)]


def export_encodes(level: str) -> dict:
    """The encoder settings an export of a size level may be written with, by codec; and under "", the app's
    working encode where no codec's is that one (what a chunk at this level was written with before TASK-143)."""
    out = {codec: config.export_encode(level, codec) for codec in config.EXPORT_CODECS}
    return out if list(config.ENCODE) in out.values() else out | {"": list(config.ENCODE)}


def made_otherwise(project: Path, doc: dict, size: tuple[int, int], ranges: list, captions: bool, level: str, codec: str) -> int:
    """How many frames of these chunks (their ranges) are in the cache at this size written with other encoder
    settings: as another codec, or with the quality number the size level had before. Making them once more is
    then no fault, and the export says why."""
    encodes = export_encodes(level)
    cache = chunk_cache(project)
    others = [other for name, other in encodes.items() if name != codec and other != encodes[codec]]
    return sum(b - a for a, b in ranges
               if any((cache / f"{chunk_key(project, doc, size, a, b, captions, other)}.mp4").exists() for other in others))


def export_estimate(project: Path, doc: dict, layout_name: str, first: int, last: int, captions: bool,
                    size: str | None = None, scenes3d: bool = False, codec: str | None = None) -> dict:
    """What an export would take, said before it starts (its time is its price, docs/HIDEF_PLAN.md D4): its size
    level and pixels, its codec, its frames, how many of them are still to be made ("todo": the rest are kept
    from an earlier export at this size and codec), about how many seconds that takes here, and whether that was
    measured at this size on this computer ("measured") or worked out from another size or guessed. "again": how
    many of the frames to make were made before at this size with other encoder settings (another codec, or the
    quality number this size had before), so the dialog can say why they are made once more.

    And what it is made of (TASK-141, videogen/sized.py): "drawn", the charts, drawings and drawn characters drawn
    at a larger size (their frames count as still to be made until they are, and "draw_seconds" of the time is
    theirs); "scenes3d", the 3D scenes it shows and which of them are rendered at that size (None at 1080p); and
    "scaled", each picture and clip shown larger than it is. With `scenes3d`, the estimate is of the export that
    follows once the scenes are rendered at the size."""
    from . import sized
    level = editor.export_level(layout_name, size)
    pixels = editor.export_size(layout_name, level)
    codec = config.export_codec(codec)
    encodes = export_encodes(level)
    parts = sized.export_parts(project, doc, layout_name, level, first, last, scenes3d)
    shown, pending = parts["document"], parts["pending"]

    def waits(a: int, b: int) -> bool:   # a chunk that shows something whose larger file is still to be made
        ids = chunk_clip_ids(shown, a, b, captions)
        return any(c.get("asset") in pending for c in shown["clips"] if c["id"] in ids)

    todo, missing = 0, []
    for (a, b), path in chunk_plan(project, shown, pixels, first, last, captions, encodes[codec]):
        if path.exists() and not (pending and waits(a, b)):
            continue
        todo += b - a
        if not path.exists():
            missing.append((a, b))
    again = made_otherwise(project, shown, pixels, missing, captions, level, codec)
    rate, measured = editor.export_rate(pixels, codec=codec)
    return {"size": level, "label": editor.EXPORT_SIZES[level][0], "width": pixels[0], "height": pixels[1],
            "codec": codec, "codec_label": config.EXPORT_CODECS[codec][0], "again": again,
            "fps": config.FPS, "frames": last - first, "todo": todo,
            "seconds": round(todo * rate + parts["draw_seconds"], 1), "measured": measured,
            "drawn": parts["drawn"], "draw_seconds": parts["draw_seconds"], "scenes3d": parts["scenes3d"],
            "scaled": parts["scaled"]}


def render_picture(project: Path, doc: dict, layout_name: str, first: int, last: int, captions: bool, out: Path,
                   progress=None, size: str | None = None, report: dict | None = None, codec: str | None = None) -> Path:
    """The picture of frames first..last-1 at a layout ("9:16" or "16:9"), a size level (editor.EXPORT_SIZES;
    none: 1080p) and a codec (config.EXPORT_CODECS; none: H.264) as one video-only MP4, written with that level's
    and codec's encoder settings (config.export_encode): chunks rendered where missing from the cache (several
    at a time), then joined without re-encoding. `progress` (done, total) is called as chunks finish. `report`, when given, is
    told what was made: {"rendered": frames made now, "render_seconds": the time they took}.

    At a size larger than the Editor's own, what the app makes from data is made at that size first (charts,
    drawings and drawn characters drawn again, a 3D scene's clip the one rendered at the size when there is one:
    videogen/sized.py), and the picture is drawn from those; `report` is told how many ("drawn", "scenes3d")."""
    if last <= first:
        raise ValueError("There is nothing to export: the timeline is empty")
    level = editor.export_level(layout_name, size)
    size = editor.export_size(layout_name, level)
    codec = config.export_codec(codec)
    encode = config.export_encode(level, codec)
    if codec != config.EXPORT_CODEC and not common.ffmpeg_has_encoder(config.EXPORT_CODECS[codec][1]):
        raise RuntimeError(f"This FFmpeg cannot make {config.EXPORT_CODECS[codec][0]} (it has no {config.EXPORT_CODECS[codec][1]} "
                           f"encoder). Export as {config.EXPORT_CODECS[config.EXPORT_CODEC][0]} instead.")
    if larger_canvas(*size):
        from . import sized
        doc, parts = sized.sized_document(project, doc, layout_name, level, first, last)
        drawn, scenes = sum(parts["drawn"].values()), sum(s["state"] == "rendered" for s in parts["scenes"])
        if drawn or parts["scenes"]:
            common.log(f"At {size[0]}x{size[1]}: {drawn} chart(s), drawing(s) and drawn character(s) are drawn at this "
                       f"size ({parts['made']} file(s) made now); {scenes} of {len(parts['scenes'])} 3D scene(s) "
                       "are rendered at it, the others are scaled up")
        if report is not None:
            report.update(drawn=drawn, scenes3d=scenes)
    cache = chunk_cache(project)
    cache.mkdir(parents=True, exist_ok=True)
    plan = chunk_plan(project, doc, size, first, last, captions, encode)
    ranges, paths = [r for r, _ in plan], [p for _, p in plan]
    todo = [(r, p) for r, p in plan if not p.exists()]
    done = len(ranges) - len(todo)
    began = time.monotonic()
    if progress:
        progress(done, len(ranges))
    if todo:
        workers = export_workers(size, len(todo), codec)
        threads = encoder_threads(size, workers, codec)
        common.log(f"Rendering {len(todo)} of {len(ranges)} chunks ({size[0]}x{size[1]}, {last - first} frames"
                   + ("" if codec == config.EXPORT_CODEC else f", {config.EXPORT_CODECS[codec][0]}") + ")"
                   + (f", {workers} at a time" if workers > 1 else ""))
        again = made_otherwise(project, doc, size, [r for r, _ in todo], captions, level, codec)
        if again:   # (an export made before is made again only where its settings changed, and then the reason is said)
            common.log(f"{again} of these frames were made before at this size with other encoder settings (another format or "
                       "quality number): they are made again with these")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(render_chunk, project, doc, size, a, b, captions, p, threads, encode): (a, b)
                       for (a, b), p in todo}
            try:
                for future in as_completed(futures):
                    future.result()
                    done += 1
                    if progress:
                        progress(done, len(ranges))
            except BaseException:
                for future in futures:
                    future.cancel()
                raise
    if report is not None:
        report.update(rendered=sum(b - a for (a, b), _ in todo), render_seconds=round(time.monotonic() - began, 2))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    listing = out.with_name(out.stem + "_chunks.txt")
    listing.write_text("".join(f"file '{p.resolve().as_posix()}'\n" for p in paths), encoding="utf-8")
    common.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", listing, "-c", "copy",
                "-movflags", "+faststart", out])
    listing.unlink(missing_ok=True)
    return out
