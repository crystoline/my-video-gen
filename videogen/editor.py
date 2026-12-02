"""The Editor's timeline document (docs/EDITOR_PRD.md, docs/EDITOR_PLAN.md): its schema and validation, saving
with numbered revisions, projects that are animations without a script, media added in the editor (with a
540p proxy for clips and a peak waveform for sound), captions from an SRT file, and the state the Videos
page shows.

Everything the document references is a file inside the project folder. Times are integer frames at
config.FPS; a layer's pose is in the design's units (X and Y in percent of the canvas, scale in percent,
rotation in degrees, opacity in percent).
"""

from __future__ import annotations

import array
import json
import re
import shutil
import subprocess
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from . import common, config

SCHEMA_VERSION = 1
EDITOR_DIR = "editor"
DOC_FILE = "timeline.json"
REVISIONS_DIR = "revisions"
CANVASES = {"9:16": (1080, 1920), "16:9": (1920, 1080)}
# The seven tracks (id: name). Picture tracks draw in PICTURE_TRACKS order, so Titles are on top.
TRACKS = {"title": "Titles", "char": "Characters", "bg": "Background", "cap": "Captions", "nar": "Narration",
          "sfx": "Sound effects", "mus": "Music"}
PICTURE_TRACKS = ("bg", "char", "title")
AUDIO_TRACKS = ("nar", "sfx", "mus")
EDITOR_PRESETS = ("slide_in", "bounce", "fade")
EDITOR_TRANSITIONS = ("fade", "fadeblack", "fadewhite", "wipeleft", "wiperight", "slideleft", "slideright")
STYLES = ("cartoon", "anime", "realistic", "custom")
MAX_FADE = 60              # frames an audio clip may fade in or out over
REVISION_EVERY = 120.0     # seconds between the revision files autosaving keeps
EDITOR_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
EDITOR_VIDEO_EXTS = {".mp4", ".mov", ".webm"}
EDITOR_AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".ogg"}
POSE = {"x": 50.0, "y": 50.0, "scale": 100.0, "rot": 0.0, "op": 100.0}   # a layer's pose when it has none


# ----------------------------------------------------------------------------
# The schema (version 1). Validation fills a picture clip's missing pose values and refuses what the
# compositor could not draw: a clip past its source, a caption linked to anything but narration, ...
# ----------------------------------------------------------------------------
class Keyframe(BaseModel):
    model_config = ConfigDict(extra="forbid")
    f: int = Field(ge=0)   # frames from the clip's start
    x: float = 50.0
    y: float = 50.0
    scale: float = Field(100.0, gt=0, le=1000)
    rot: float = Field(0.0, ge=-360, le=360)
    op: float = Field(100.0, ge=0, le=100)


class Transition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    effect: Literal[EDITOR_TRANSITIONS]
    frames: int = Field(ge=1, le=300)


class Provenance(BaseModel):
    model_config = ConfigDict(extra="allow")
    text: str = ""           # the one line the Inspector and the publish screen show
    provider: str = ""
    license: str = ""
    credit: str = ""
    chosen: str = ""
    library: str | None = None
    from_project: str | None = None
    ai: dict | None = None


class Asset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["image", "video", "audio"]
    file: str                 # a path inside the project folder
    name: str = ""
    width: int | None = None
    height: int | None = None
    alpha: bool = False       # a picture with transparency (a character)
    frames: int | None = None   # length at config.FPS; None for an image
    align: str | None = None    # narration: the word timings file
    meta: str = ""              # the media bin's second line ("Transparent PNG · your drawing")
    prov: Provenance = Field(default_factory=Provenance)

    @model_validator(mode="after")
    def _check(self):
        path = Path(self.file)
        if path.is_absolute() or ".." in path.parts or not self.file:
            raise ValueError(f"asset file {self.file!r} must be a path inside the project")
        if self.kind != "image" and (self.frames is None or self.frames < 1):
            raise ValueError(f"{self.kind} {self.name or self.file!r} needs its length in frames")
        return self


class Clip(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    id: str = Field(min_length=1, max_length=64)
    track: Literal[tuple(TRACKS)]
    asset: str | None = None
    name: str = ""
    text: str | None = None     # a title's or caption's text
    start: int = Field(ge=0)
    len: int = Field(ge=1)
    in_: int = Field(0, alias="in", ge=0)   # frames into the source
    x: float | None = None
    y: float | None = None
    scale: float | None = Field(None, gt=0, le=1000)
    rot: float | None = Field(None, ge=-360, le=360)
    op: float | None = Field(None, ge=0, le=100)
    kfs: list[Keyframe] = []
    preset: Literal[EDITOR_PRESETS] | None = None
    tint: bool = False
    shadow: bool = False
    transition: Transition | None = None
    link: str | None = None     # a caption's narration clip
    vol: float = Field(80.0, ge=0, le=100)
    fade_in: int = Field(0, ge=0, le=MAX_FADE)
    fade_out: int = Field(0, ge=0, le=MAX_FADE)
    saved: str | None = None    # a character saved to the library: its library id

    @model_validator(mode="after")
    def _check(self):
        where = f"clip {self.id}"
        if self.track in PICTURE_TRACKS:
            for key, value in POSE.items():
                if getattr(self, key) is None:
                    setattr(self, key, value)
            frames = [k.f for k in self.kfs]
            if frames != sorted(set(frames)):
                raise ValueError(f"{where}: keyframes must be in order, with no two at the same frame")
            if frames and frames[-1] > self.len:
                raise ValueError(f"{where}: a keyframe is past the clip's end")
        elif self.kfs or self.tint or self.shadow or self.preset or any(getattr(self, k) is not None for k in POSE):
            raise ValueError(f"{where}: only picture clips (Titles, Characters, Background) have a pose")
        if self.transition and self.track != "bg":
            raise ValueError(f"{where}: only Background clips have a transition")
        if self.link and self.track != "cap":
            raise ValueError(f"{where}: only captions link to a narration clip")
        if self.track in ("title", "cap"):
            if self.asset:
                raise ValueError(f"{where}: a {TRACKS[self.track][:-1].lower()} has text, not a file")
            if not (self.text or "").strip():
                raise ValueError(f"{where}: a {TRACKS[self.track][:-1].lower()} needs its text")
        elif not self.asset:
            raise ValueError(f"{where}: a clip on {TRACKS[self.track]} needs a file")
        return self


class Style(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preset: Literal[STYLES] = "cartoon"
    custom: str = Field("", max_length=500)


class Document(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[SCHEMA_VERSION] = SCHEMA_VERSION
    rev: int = Field(0, ge=0)
    saved: str = ""
    canvas: Literal[tuple(CANVASES)] = "9:16"
    style: Style = Field(default_factory=Style)
    muted: dict[str, bool] = {}
    assets: dict[str, Asset] = {}
    clips: list[Clip] = []

    @model_validator(mode="after")
    def _check(self):
        seen: set[str] = set()
        by_id = {}
        for c in self.clips:
            if c.id in seen:
                raise ValueError(f"clip id {c.id} is used twice")
            seen.add(c.id)
            by_id[c.id] = c
        for track in self.muted:
            if track not in AUDIO_TRACKS:
                raise ValueError(f"only sound tracks can be muted, not {track}")
        for c in self.clips:
            if c.asset is not None:
                a = self.assets.get(c.asset)
                if a is None:
                    raise ValueError(f"clip {c.id} uses an unknown asset {c.asset}")
                if (a.kind == "audio") != (c.track in AUDIO_TRACKS):
                    raise ValueError(f"clip {c.id}: a {a.kind} cannot go on {TRACKS[c.track]}")
                if a.kind == "image" and c.in_:
                    raise ValueError(f"clip {c.id}: a picture has no offset into its source")
                if a.frames is not None and c.in_ + c.len > a.frames:
                    raise ValueError(f"clip {c.id} runs past the end of {a.name or c.asset}")
            if c.link:
                target = by_id.get(c.link)
                if target is None or target.track != "nar":
                    raise ValueError(f"caption {c.id} is linked to {c.link}, which is not a narration clip")
        return self


def validate_document(doc: dict) -> dict:
    """The document checked and normalised (defaults filled in); ValueError with a readable reason when it is not
    a timeline the editor and the compositor can use."""
    try:
        return Document.model_validate(doc).model_dump(by_alias=True, exclude_none=True)
    except ValidationError as e:
        first = e.errors()[0]
        where = ".".join(str(x) for x in first["loc"])
        msg = first["msg"]
        msg = msg[len("Value error, "):] if msg.startswith("Value error, ") else msg
        raise ValueError(f"The timeline is not valid ({where + ': ' if where else ''}{msg})") from None


def new_document(canvas: str = "9:16") -> dict:
    if canvas not in CANVASES:
        raise ValueError(f"Unknown canvas {canvas!r}; use {' or '.join(CANVASES)}")
    return validate_document({"canvas": canvas})


def timeline_length(doc: dict) -> int:
    """The document's length in frames: the end of its last clip."""
    return max((c["start"] + c["len"] for c in doc.get("clips", [])), default=0)


def canvas_size(doc: dict) -> tuple[int, int]:
    return CANVASES[doc.get("canvas", "9:16")]


# ----------------------------------------------------------------------------
# Saving: editor/timeline.json, one revision number per save. A save says which revision it started from, so
# a second browser tab (or a job) cannot overwrite a newer document unnoticed; the editor's saves are quick
# reads and writes under a per-project lock, never jobs.
# ----------------------------------------------------------------------------
class StaleRevision(Exception):
    """The document moved past the revision the caller started from; `current` is the live document."""

    def __init__(self, current: dict, base_rev: int):
        super().__init__(f"The timeline was changed elsewhere: it is at revision {current['rev']}, "
                         f"this edit started from revision {base_rev}")
        self.current = current
        self.base_rev = base_rev


_locks: dict[str, threading.RLock] = {}
_locks_guard = threading.Lock()


@contextmanager
def editor_lock(project: Path):
    key = str(Path(project).resolve())
    with _locks_guard:
        lock = _locks.setdefault(key, threading.RLock())
    with lock:
        yield


def document_path(project: Path) -> Path:
    return project / EDITOR_DIR / DOC_FILE


def load_document(project: Path) -> dict | None:
    """The saved document, or None when the project has no edit yet."""
    path = document_path(project)
    return common.load_json(path) if path.exists() else None


def save_document(project: Path, doc: dict, base_rev: int | None, keep: str | None = None) -> dict:
    """Save `doc` as the next revision and return it. `base_rev` is the revision the caller started from: when
    the file has moved past it the save is refused (StaleRevision carries the live document); None skips the
    check (the import, jobs). `keep` says why a revision file is kept as well: "autosave" keeps one at most
    every REVISION_EVERY seconds, anything else ("leave", "import", "export", "restore") always."""
    clean = validate_document(doc)
    with editor_lock(project):
        current = load_document(project)
        if current is not None and base_rev is not None and current["rev"] != base_rev:
            raise StaleRevision(current, base_rev)
        clean["rev"] = (current["rev"] if current else 0) + 1
        clean["saved"] = datetime.now().isoformat(timespec="seconds")
        path = document_path(project)
        path.parent.mkdir(parents=True, exist_ok=True)
        common.save_json(path, clean)
        if keep:
            keep_revision(project, clean, keep)
    return clean


def revisions_dir(project: Path) -> Path:
    return project / EDITOR_DIR / REVISIONS_DIR


def keep_revision(project: Path, doc: dict, reason: str) -> Path | None:
    """Keep a copy of the document as editor/revisions/<rev>.json, the newest config.EDITOR_REVISIONS of them.
    An autosave is kept only when the last kept one is older than REVISION_EVERY seconds."""
    d = revisions_dir(project)
    d.mkdir(parents=True, exist_ok=True)
    files = sorted(d.glob("*.json"))
    if reason == "autosave" and files:
        try:
            last = common.load_json(files[-1]).get("at", 0)
        except (OSError, ValueError):
            last = 0
        if time.time() - last < REVISION_EVERY:
            return None
    path = d / f"{doc['rev']:06d}.json"
    common.save_json(path, {"rev": doc["rev"], "reason": reason, "at": time.time(), "saved": doc.get("saved", ""),
                            "doc": doc})
    files = sorted(d.glob("*.json"))
    for old in files[:-max(config.EDITOR_REVISIONS, 1)] if len(files) > config.EDITOR_REVISIONS else []:
        old.unlink(missing_ok=True)
    return path


def list_revisions(project: Path) -> list[dict]:
    """The kept revisions, newest first: revision, why it was kept, when, and the size of the timeline then."""
    out = []
    d = revisions_dir(project)
    for path in sorted(d.glob("*.json"), reverse=True) if d.exists() else []:
        try:
            r = common.load_json(path)
            doc = r["doc"]
            out.append({"rev": r["rev"], "reason": r.get("reason", ""), "at": r.get("at", 0), "saved": r.get("saved", ""),
                        "clips": len(doc.get("clips", [])), "frames": timeline_length(doc), "canvas": doc.get("canvas")})
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out


def restore_revision(project: Path, rev: int) -> dict:
    """Make a kept revision the current document again (as a new revision, so the history stays in order)."""
    path = revisions_dir(project) / f"{rev:06d}.json"
    if not path.exists():
        raise ValueError(f"There is no kept revision {rev}")
    return save_document(project, common.load_json(path)["doc"], None, keep="restore")


# ----------------------------------------------------------------------------
# What the Videos page and the project page show, and projects that are only an edit (kind "animation":
# no topic, script or narration)
# ----------------------------------------------------------------------------
def is_animation(meta: dict) -> bool:
    return meta.get("kind") == "animation"


def editor_state(project: Path) -> dict:
    """Whether the project has an edit, its revision, canvas and length, and the step a scriptless project is at
    (edit; exported and published come with the export and publish jobs)."""
    try:
        doc = load_document(project)
    except (OSError, ValueError):
        doc = None
    if not doc:
        return {"exists": False, "rev": 0, "canvas": None, "clips": 0, "frames": 0, "seconds": 0, "step": "edit"}
    frames = timeline_length(doc)
    return {"exists": True, "rev": doc["rev"], "canvas": doc["canvas"], "clips": len(doc["clips"]), "frames": frames,
            "seconds": round(frames / config.FPS, 2), "saved": doc.get("saved", ""), "step": "edit"}


def new_animation(project: Path, title: str, canvas: str, channel: str) -> dict:
    """A project that is only an edit: its folder, project.json and an empty document on `canvas`."""
    if canvas not in CANVASES:
        raise ValueError(f"Unknown canvas {canvas!r}; use {' or '.join(CANVASES)}")
    project.mkdir(parents=True, exist_ok=True)
    common.save_meta(project, {"kind": "animation", "topic": title, "canvas": canvas, "channel": channel,
                               "created": datetime.now().isoformat()})
    return save_document(project, new_document(canvas), None)


# ----------------------------------------------------------------------------
# Media added in the editor: copied into editor/media/, checked and measured, then a 540p proxy for a clip
# (the browser preview decodes that; the export uses the original) and a peak waveform for a sound.
# ----------------------------------------------------------------------------
def media_kind(path: Path) -> str | None:
    ext = Path(path).suffix.lower()
    return ("image" if ext in EDITOR_IMAGE_EXTS else "video" if ext in EDITOR_VIDEO_EXTS
            else "audio" if ext in EDITOR_AUDIO_EXTS else None)


def new_id() -> str:
    return uuid.uuid4().hex[:8]


def clock_text(frames: int) -> str:
    seconds = round(frames / config.FPS)
    return f"{seconds // 60}:{seconds % 60:02d}"


def probe_media(path: Path) -> dict:
    """A clip's or sound's length in seconds, picture size and whether it has picture and sound (ffprobe)."""
    out = common.run(["ffprobe", "-v", "error", "-show_entries",
                      "stream=codec_type,width,height:stream_side_data=rotation:format=duration", "-of", "json", path])
    data = json.loads(out)
    info = {"duration": float((data.get("format") or {}).get("duration") or 0), "width": None, "height": None,
            "video": False, "audio": False}
    for s in data.get("streams", []):
        if s.get("codec_type") == "video" and not info["video"]:
            width, height = int(s.get("width") or 0) or None, int(s.get("height") or 0) or None
            rotation = next((int(float(d.get("rotation") or 0)) for d in s.get("side_data_list") or []
                             if d.get("rotation") is not None), 0)
            if rotation % 180 == 90:   # a phone clip FFmpeg shows turned: its picture is the other way round
                width, height = height, width
            info.update(video=True, width=width, height=height)
        elif s.get("codec_type") == "audio":
            info["audio"] = True
    if info["duration"] <= 0:
        raise ValueError("the file has no length")
    return info


def _has_alpha(img) -> bool:
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        return img.convert("RGBA").getchannel("A").getextrema()[0] < 255
    return False


def describe_asset(path: Path, kind: str, name: str) -> dict:
    """The asset record for a file in the project: checked (an image must open, media must have a length) and
    measured. `file` is filled by the caller."""
    from PIL import Image
    if kind == "image":
        with Image.open(path) as img:
            img.verify()
        with Image.open(path) as img:
            width, height = img.size
            alpha = _has_alpha(img)
        frames = None
        meta = f"{'Transparent PNG' if alpha else 'Image'} · {width}×{height}"
        text = "Your drawing · original" if alpha else "Your file"
    else:
        info = probe_media(path)
        if kind == "video" and not info["video"]:
            raise ValueError("the clip has no picture")
        if kind == "audio" and not info["audio"]:
            raise ValueError("the file has no sound")
        frames = max(1, round(info["duration"] * config.FPS))
        width, height, alpha = info["width"], info["height"], False
        meta = f"{'Imported clip' if kind == 'video' else 'Imported audio'} · {clock_text(frames)}"
        text = "Your file"
    return {"kind": kind, "file": "", "name": name, "width": width, "height": height, "alpha": alpha, "frames": frames,
            "meta": meta, "prov": {"provider": "Your file", "chosen": "upload", "text": text}}


_derived: list[threading.Thread] = []


def add_media(project: Path, src: Path, name: str | None = None, background: bool = True) -> tuple[str, dict]:
    """Copy a file into editor/media/, check and measure it, add it to the document as an asset (a new revision)
    and make its proxy (a clip) or waveform (a sound), in a thread unless `background` is off. Returns the asset
    id and the saved document."""
    src = Path(src)
    kind = media_kind(src)
    if not kind:
        raise ValueError("Use a PNG, JPG or WebP image, an MP4, MOV or WebM clip, or an MP3, WAV, M4A or OGG sound")
    shown = " ".join(str(name or src.name).split())[:120] or src.name   # the file's name as the creator knows it
    with editor_lock(project):
        doc = load_document(project)
        if doc is None:
            raise ValueError("This video has no edit yet; open the editor first")
        aid = new_id()
        dest_dir = project / EDITOR_DIR / "media"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / f"{aid}{src.suffix.lower()}"
        shutil.copy2(src, dest)
        try:
            asset = describe_asset(dest, kind, shown)
        except Exception as e:   # (Pillow, ffprobe and JSON errors alike: the file is not usable)
            dest.unlink(missing_ok=True)
            raise ValueError(f"Could not read {shown} as {'an' if kind in ('image', 'audio') else 'a'} {kind} "
                             f"({type(e).__name__}: {str(e)[:120]})") from None
        asset["file"] = dest.relative_to(project).as_posix()
        doc["assets"][aid] = asset
        doc = save_document(project, doc, None)
    if kind != "image":
        work = make_proxy if kind == "video" else waveform
        if background:
            t = threading.Thread(target=_quietly, args=(work, project, aid), daemon=True, name=f"editor-{kind}-{aid}")
            _derived.append(t)
            t.start()
        else:
            _quietly(work, project, aid)
    return aid, doc


def _quietly(work, project: Path, aid: str) -> None:
    try:
        work(project, aid)
    except Exception as e:   # the asset stays usable from its original; the proxy or waveform is retried on request
        common.log(f"Editor: {work.__name__} for {aid} failed ({type(e).__name__}: {str(e)[:160]})")


def wait_derived(timeout: float = 120) -> None:
    """Wait for the proxies and waveforms being made in the background (the tests)."""
    for t in list(_derived):
        t.join(timeout)
        if not t.is_alive():
            _derived.remove(t)


def asset_file(project: Path, doc: dict, aid: str) -> Path:
    asset = doc["assets"].get(aid)
    if not asset:
        raise ValueError(f"Unknown asset {aid}")
    return project / asset["file"]


def proxy_path(project: Path, aid: str) -> Path:
    return project / EDITOR_DIR / "proxies" / f"{aid}.mp4"


def make_proxy(project: Path, aid: str) -> Path:
    """A small H.264 copy of a clip (at most config.EDITOR_PROXY_HEIGHT high, no sound) for the browser preview."""
    out = proxy_path(project, aid)
    if out.exists():
        return out
    src = asset_file(project, load_document(project), aid)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".part.mp4")
    common.run(["ffmpeg", "-y", "-i", src, "-vf", f"scale=-2:'min(ih,{config.EDITOR_PROXY_HEIGHT})'",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-pix_fmt", "yuv420p", "-an",
                "-movflags", "+faststart", tmp])
    tmp.replace(out)
    return out


def waveform_path(project: Path, aid: str) -> Path:
    return project / EDITOR_DIR / "waveforms" / f"{aid}.json"


def waveform(project: Path, aid: str) -> list[float]:
    """One peak (0 to 1) per frame of a sound, for the timeline; cached in editor/waveforms/."""
    path = waveform_path(project, aid)
    if path.exists():
        return common.load_json(path)
    doc = load_document(project)
    src = asset_file(project, doc, aid)
    frames = doc["assets"][aid].get("frames") or 1
    rate = 8000
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(src), "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    samples = array.array("h")
    samples.frombytes(raw[:len(raw) - len(raw) % 2])
    peaks = []
    for k in range(frames):
        a, b = int(k * rate / config.FPS), int((k + 1) * rate / config.FPS)
        chunk = samples[a:b]
        peaks.append(round(max((abs(v) for v in chunk), default=0) / 32768, 3))
    path.parent.mkdir(parents=True, exist_ok=True)
    common.save_json(path, peaks)
    return peaks


# ----------------------------------------------------------------------------
# Captions from an SRT file: unlinked caption clips at the cues' times
# ----------------------------------------------------------------------------
_SRT_TIME = r"(\d+):(\d\d):(\d\d)[,.](\d{1,3})"
_SRT_CUE = re.compile(rf"{_SRT_TIME}\s*-->\s*{_SRT_TIME}[^\n]*\n(.*?)(?:\n\s*\n|\Z)", re.S)


def parse_srt(text: str) -> list[tuple[float, float, str]]:
    """(start seconds, end seconds, text) for each cue, in file order; a malformed file gives an empty list."""
    cues = []
    for m in _SRT_CUE.finditer(text.replace("\r\n", "\n")):
        g = [int(x) for x in m.groups()[:8]]
        start = g[0] * 3600 + g[1] * 60 + g[2] + int(str(g[3]).ljust(3, "0")[:3]) / 1000
        end = g[4] * 3600 + g[5] * 60 + g[6] + int(str(g[7]).ljust(3, "0")[:3]) / 1000
        words = " ".join(m.group(9).split())
        if words and end > start:
            cues.append((start, end, words))
    return cues


def add_captions(project: Path, cues: list[tuple[float, float, str]], at: int = 0) -> dict:
    """Add cues (seconds, text) as caption clips starting `at` frames into the timeline; a new revision."""
    if not cues:
        raise ValueError("No captions found in that file (expected SRT cues like 00:00:01,000 --> 00:00:02,500)")
    with editor_lock(project):
        doc = load_document(project)
        if doc is None:
            raise ValueError("This video has no edit yet; open the editor first")
        for start, end, text in cues:
            doc["clips"].append({"id": new_id(), "track": "cap", "text": text, "start": at + round(start * config.FPS),
                                 "len": max(1, round((end - start) * config.FPS))})
        return save_document(project, doc, None)
