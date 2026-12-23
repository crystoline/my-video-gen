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
import math
import re
import shutil
import subprocess
import threading
import time
import unicodedata
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from . import channels, common, config, costs, render, visuals, voice

SCHEMA_VERSION = 1
EDITOR_DIR = "editor"
DOC_FILE = "timeline.json"
REVISIONS_DIR = "revisions"
CANVASES = {"9:16": (1080, 1920), "16:9": (1920, 1080)}
# The sizes an export is made at (docs/HIDEF_PLAN.md, D1). A level multiplies its layout's canvas; an edit holds
# poses as percentages and times as frames, so it is the same edit at each. level: (its label, its scale as a
# fraction). An upright video stays 1080×1920, the size Shorts and Reels are made for.
EXPORT_SIZES = {"1080p": ("1080p", 1, 1), "1440p": ("1440p", 4, 3), "2160p": ("4K", 2, 1)}
LAYOUT_SIZES = {"9:16": ("1080p",), "16:9": ("1080p", "1440p", "2160p")}
EXPORT_SIZE = "1080p"      # the size of an export that names none
THUMBNAIL_SIDE = 1280      # an export's thumbnail is at most this on its longer side (YouTube's own size for one)
EXPORT_FRAME_SECONDS = 0.1   # a 1920×1080 frame of an export where none was timed yet (0.09 s measured for TASK-140: two characters, a title, a caption)
# The seven tracks (id: name). Picture tracks draw in PICTURE_TRACKS order, so Titles are on top.
TRACKS = {"title": "Titles", "char": "Characters", "bg": "Background", "cap": "Captions", "nar": "Narration",
          "sfx": "Sound effects", "mus": "Music"}
PICTURE_TRACKS = ("bg", "char", "title")
AUDIO_TRACKS = ("nar", "sfx", "mus")
EDITOR_PRESETS = ("slide_in", "bounce", "fade", "walk")
EASES = ("linear", "ease_in", "ease_out", "ease_in_out", "overshoot", "hold")   # how a key moves on to the next
EDITOR_TRANSITIONS = ("fade", "fadeblack", "fadewhite", "wipeleft", "wiperight", "slideleft", "slideright")
STYLES = ("cartoon", "anime", "realistic", "custom")
MAX_FADE = 60              # frames an audio clip may fade in or out over
MAX_DUCK = 24              # dB the music may dip while the narration speaks
REVISION_EVERY = 120.0     # seconds between the revision files autosaving keeps
EDITOR_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
EDITOR_VIDEO_EXTS = {".mp4", ".mov", ".webm"}
EDITOR_AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".ogg"}
POSE = {"x": 50.0, "y": 50.0, "scale": 100.0, "rot": 0.0, "op": 100.0}   # a layer's pose when it has none
# Character rigs (TASK-042): a character made of parts, each a picture of the edit, posed by turning and moving
PART_POSE = {"rot": 0.0, "dx": 0.0, "dy": 0.0}   # a part's pose when a saved pose leaves it out
REST_POSE = "rest"         # the pose with every part as placed; always there, never saved over
MAX_PARTS = 32
MAX_POSES = 32
MOUTH_SHAPES = ("small", "open", "round")   # a mouth part's other pictures; its own picture is the closed mouth
MOUTH_LETTERS = {"c": "closed", "s": "small", "o": "open", "r": "round"}   # a mouth track: one letter per frame
MAX_FLIP_PICTURES = 64     # the most pictures a flip-book shows in turn
NARRATION_MAX_CHARS = 2500   # the longest text one narration made in the Editor reads (ElevenLabs bills per character)
FLIP_RATE = 8.0            # pictures a second a new flip-book plays at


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
    ease: Literal[EASES] | None = None   # the curve from this keyframe to the next (none: linear)


class Transition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    effect: Literal[EDITOR_TRANSITIONS]
    frames: int = Field(ge=1, le=300)


# What can speak with a voice of its own: a picture or a rig on Characters, and a 3D character (TASK-117)
CHARACTER_KINDS = ("image", "rig", "model")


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


class Part(BaseModel):
    """One picture of a character rig: where its centre sits and how wide it is (percent of the rig's box), where
    it turns (the pivot, percent of the picture) and which part it follows."""
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=32)
    asset: str                  # an image asset of the document
    name: str = Field("", max_length=40)
    x: float = Field(50.0, ge=-100, le=200)
    y: float = Field(50.0, ge=-100, le=200)
    w: float = Field(100.0, gt=0, le=400)
    px: float = Field(50.0, ge=-100, le=200)
    py: float = Field(50.0, ge=-100, le=200)
    parent: str | None = None
    shapes: dict[str, str] | None = None   # a mouth: its pictures for small, open and round (its own is closed)


class PartPose(BaseModel):
    """How a saved pose turns (degrees) and moves (percent of the rig's box) one part."""
    model_config = ConfigDict(extra="forbid")
    rot: float = Field(0.0, ge=-360, le=360)
    dx: float = Field(0.0, ge=-200, le=200)
    dy: float = Field(0.0, ge=-200, le=200)


class PoseKey(BaseModel):
    """A clip of a rig holds a saved pose at a frame (from the clip's start); between keys the parts blend."""
    model_config = ConfigDict(extra="forbid")
    f: int = Field(ge=0)
    pose: str = Field(min_length=1, max_length=40)
    ease: Literal[EASES] | None = None   # the curve from this pose to the next (none: linear)


class Mouth(BaseModel):
    """A rig's clip speaks: the part whose pictures switch with the narration's word timings, and the narration
    clip it follows (none: whatever narration is playing), or with `own` only its own lines (the narration spoken
    in its voice, whose `speaker` is the clip's rig)."""
    model_config = ConfigDict(extra="forbid")
    part: str = Field(min_length=1, max_length=32)
    nar: str | None = None
    own: bool | None = None


class CharacterVoice(BaseModel):
    """The voice a character (a picture or a rig) speaks in, kept as the voice pickers keep one: an ElevenLabs ID,
    or "minimax:..." / "kokoro:...", with its name."""
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=100)
    name: str = Field("", max_length=80)

    @field_validator("id")
    @classmethod
    def _voice(cls, value: str) -> str:
        return channels.clean_voice(value)


class Asset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["image", "video", "audio", "rig", "model"]   # (model: a 3D character, cast in 3D shots, TASK-117)
    file: str                 # a path inside the project folder (empty for a rig, which is made of parts)
    name: str = ""
    width: int | None = None
    height: int | None = None
    alpha: bool = False       # a picture with transparency (a character)
    audio: bool = False       # a clip with its own sound (a rendered clip): it may go on a sound track as well
    frames: int | None = None   # length at config.FPS; None for an image
    align: str | None = None    # narration: the word timings file
    meta: str = ""              # the media bin's second line ("Transparent PNG · your drawing")
    prov: Provenance = Field(default_factory=Provenance)
    parts: list[Part] = []      # a rig: its parts, drawn in this order (the first at the back)
    poses: dict[str, dict[str, PartPose]] = {}   # a rig: its saved poses, each naming the parts it moves
    added: str | None = None    # when it joined the edit (ISO time); the bin lists the newest first
    pictures: list[str] = []    # a flip-book (TASK-056): pictures of this edit shown in turn at `rate`; `file` copies the first
    rate: float | None = None   # a flip-book: pictures a second
    voice: CharacterVoice | None = None   # a character (a picture, a rig or a 3D character): the voice it speaks in (TASK-081)
    speaker: str | None = Field(None, max_length=40)   # a narration: the character whose line it is (none: the narrator)

    @model_validator(mode="after")
    def _check(self):
        if self.voice is not None and self.kind not in CHARACTER_KINDS:
            raise ValueError(f"{self.kind} {self.name or self.file!r}: only a character (a picture, a rig or a 3D "
                             "character) has a voice")
        if self.speaker is not None and self.kind != "audio":
            raise ValueError(f"{self.kind} {self.name or self.file!r}: only a narration has a speaker")
        if self.pictures or self.rate is not None:
            self._check_flip()
        if self.kind == "rig":
            return self._check_rig()
        if self.parts or self.poses:
            raise ValueError(f"{self.kind} {self.name or self.file!r}: only a character rig has parts and poses")
        path = Path(self.file)
        if path.is_absolute() or ".." in path.parts or not self.file:
            raise ValueError(f"asset file {self.file!r} must be a path inside the project")
        if self.kind not in ("image", "model") and (self.frames is None or self.frames < 1):
            raise ValueError(f"{self.kind} {self.name or self.file!r} needs its length in frames")
        return self

    def _check_flip(self):
        where = f"flip-book {self.name or self.file!r}"
        if self.kind != "image":
            raise ValueError(f"{self.kind} {self.name or self.file!r}: only a picture can be a flip-book")
        if len(self.pictures) < 2:
            raise ValueError(f"{where} needs at least two pictures")
        if len(self.pictures) > MAX_FLIP_PICTURES:
            raise ValueError(f"{where} has more than {MAX_FLIP_PICTURES} pictures")
        if self.rate is None or not (0 < self.rate <= config.FPS):
            raise ValueError(f"{where} needs a rate above 0 and at most {config.FPS} pictures a second")

    def _check_rig(self):
        where = f"rig {self.name!r}"
        if self.file:
            raise ValueError(f"{where} is made of parts, not a file")
        if not self.parts:
            raise ValueError(f"{where} needs at least one part")
        if len(self.parts) > MAX_PARTS:
            raise ValueError(f"{where} has more than {MAX_PARTS} parts")
        if not (self.width and self.height):
            raise ValueError(f"{where} needs the size of its box (width and height)")
        by_id = {p.id: p for p in self.parts}
        if len(by_id) != len(self.parts):
            raise ValueError(f"{where}: two parts have the same id")
        for p in self.parts:
            seen, cur = set(), p.parent
            while cur:
                if cur == p.id or cur in seen:
                    raise ValueError(f"{where}: part {p.id} follows itself in a loop")
                if cur not in by_id:
                    raise ValueError(f"{where}: part {p.id} follows an unknown part {cur}")
                seen.add(cur)
                cur = by_id[cur].parent
        for p in self.parts:
            for shape in p.shapes or {}:
                if shape not in MOUTH_SHAPES:
                    raise ValueError(f"{where}: part {p.id}: {shape!r} is not a mouth shape ({', '.join(MOUTH_SHAPES)})")
        if len(self.poses) > MAX_POSES:
            raise ValueError(f"{where} has more than {MAX_POSES} poses")
        for name, pose in self.poses.items():
            if not name.strip() or len(name) > 40 or name == REST_POSE:
                raise ValueError(f"{where}: {name!r} is not a usable pose name")
            for pid in pose:
                if pid not in by_id:
                    raise ValueError(f"{where}: pose {name!r} moves an unknown part {pid}")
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
    flip: bool = False          # mirrored left to right (a character facing the other way)
    face: bool = False          # faces the way it moves: mirrored (the other way from `flip`) while its keyframes carry it left
    orient: bool = False        # turns along its path: its rotation follows the direction of travel (compose.facing_at)
    transition: Transition | None = None
    link: str | None = None     # a caption's narration clip
    vol: float = Field(80.0, ge=0, le=100)
    fade_in: int = Field(0, ge=0, le=MAX_FADE)
    fade_out: int = Field(0, ge=0, le=MAX_FADE)
    saved: str | None = None    # a character saved to the library: its library id
    poses: list[PoseKey] = []   # a rig's clip: which saved pose at which frame
    mouth: Mouth | None = None  # a rig's clip: the part that speaks with the narration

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
            keys = [k.f for k in self.poses]
            if keys != sorted(set(keys)):
                raise ValueError(f"{where}: pose keys must be in order, with no two at the same frame")
            if keys and keys[-1] > self.len:
                raise ValueError(f"{where}: a pose key is past the clip's end")
        elif self.kfs or self.poses or self.mouth or self.tint or self.shadow or self.preset or self.orient \
                or any(getattr(self, k) is not None for k in POSE):
            raise ValueError(f"{where}: only picture clips (Titles, Characters, Background) have a pose")
        if self.flip and self.track not in ("bg", "char"):
            raise ValueError(f"{where}: only a picture (Characters, Background) can be flipped")
        if self.face and self.track not in ("bg", "char"):
            raise ValueError(f"{where}: only a picture (Characters, Background) can face the way it moves")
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
    duck: float = Field(0.0, ge=0, le=MAX_DUCK)   # dB the music dips while the narration speaks (0: it does not)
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
        def single(pid: str) -> bool:   # a picture of this edit that is not itself a flip-book
            pic = self.assets.get(pid)
            return pic is not None and pic.kind == "image" and not pic.pictures

        for aid, a in self.assets.items():
            for p in a.parts:   # a rig's parts are pictures of this edit
                if not single(p.asset):
                    raise ValueError(f"rig {a.name or aid}: part {p.id} needs a picture of this edit, not {p.asset}")
                for shape, sid in (p.shapes or {}).items():
                    if not single(sid):
                        raise ValueError(f"rig {a.name or aid}: the {shape} mouth of part {p.id} needs a picture of this edit, not {sid}")
            for i, pid in enumerate(a.pictures):   # a flip-book's pictures are single pictures of this edit
                if not single(pid):
                    raise ValueError(f"flip-book {a.name or aid}: picture {i + 1} needs a picture of this edit, not {pid}")
        for c in self.clips:
            if c.asset is not None:
                a = self.assets.get(c.asset)
                if a is None:
                    raise ValueError(f"clip {c.id} uses an unknown asset {c.asset}")
                if a.kind == "model":
                    raise ValueError(f"clip {c.id}: {a.name or c.asset} is a 3D character; it plays in a 3D scene and "
                                     "is not placed on a track")
                sound = a.kind == "audio" or (a.kind == "video" and a.audio)   # a clip with sound plays on a sound track too
                if (a.kind == "audio" and c.track not in AUDIO_TRACKS) or (c.track in AUDIO_TRACKS and not sound):
                    raise ValueError(f"clip {c.id}: a {a.kind} cannot go on {TRACKS[c.track]}")
                if a.kind == "rig":
                    if c.track != "char":
                        raise ValueError(f"clip {c.id}: a character rig goes on Characters only")
                    for k in c.poses:
                        if k.pose != REST_POSE and k.pose not in a.poses:
                            raise ValueError(f"clip {c.id} sets a pose {a.name or c.asset} does not have: {k.pose}")
                    if c.mouth:
                        if c.mouth.part not in {p.id for p in a.parts}:
                            raise ValueError(f"clip {c.id}: the mouth {c.mouth.part} is not a part of {a.name or c.asset}")
                        if c.mouth.nar and (c.mouth.nar not in by_id or by_id[c.mouth.nar].track != "nar"):
                            raise ValueError(f"clip {c.id} speaks with {c.mouth.nar}, which is not a narration clip")
                        if c.mouth.nar and c.mouth.own:
                            raise ValueError(f"clip {c.id}: a mouth follows one narration clip or its own lines, not both")
                elif c.poses or c.mouth:
                    raise ValueError(f"clip {c.id}: only a character rig has poses and a mouth")
                if a.kind in ("image", "rig") and c.in_:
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
    return validate_document({"canvas": canvas, "duck": min(max(float(config.EDITOR_DUCK_DB), 0.0), MAX_DUCK)})


def timeline_length(doc: dict) -> int:
    """The document's length in frames: the end of its last clip."""
    return max((c["start"] + c["len"] for c in doc.get("clips", [])), default=0)


def canvas_size(doc: dict) -> tuple[int, int]:
    return CANVASES[doc.get("canvas", "9:16")]


def export_level(layout: str, level: str | None = None) -> str:
    """The size level an export of a layout is asked at ("4k" is 2160p; none is 1080p), or why it cannot be."""
    name = str(level or EXPORT_SIZE).strip().lower()
    name = "2160p" if name == "4k" else name
    offered = LAYOUT_SIZES.get(layout, (EXPORT_SIZE,))
    labels = [EXPORT_SIZES[k][0] for k in offered]
    if name not in EXPORT_SIZES:
        raise ValueError(f"Unknown size {level!r}: choose {', '.join(labels[:-1])} or {labels[-1]}"
                         if len(labels) > 1 else f"Unknown size {level!r}: a {layout} export is {labels[0]}")
    if name not in offered:
        w, h = CANVASES[layout]
        raise ValueError(f"A {layout} export is {w}×{h}: {EXPORT_SIZES[name][0]} is for the 16:9 layout")
    return name


def export_size(layout: str, level: str | None = None) -> tuple[int, int]:
    """The pixels of an export of a layout at a size level: the layout's canvas times the level's scale, each
    side even (an encoder needs that)."""
    _, num, den = EXPORT_SIZES[export_level(layout, level)]
    w, h = CANVASES[layout]
    return (w, h) if num == den else (int(round(w * num / den / 2)) * 2, int(round(h * num / den / 2)) * 2)


def export_sizes() -> dict:
    """The sizes each layout can be exported at, as the Export dialog offers them: the one table of sizes."""
    return {layout: [dict(zip(("width", "height"), export_size(layout, level)), id=level, label=EXPORT_SIZES[level][0])
                     for level in levels] for layout, levels in LAYOUT_SIZES.items()}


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
    every REVISION_EVERY seconds, anything else ("leave", "import", "export", "restore") always; "assistant" (a
    change the Assistant made) also keeps the document before it, so History's Restore can bring that back."""
    clean = validate_document(doc)
    with editor_lock(project):
        current = load_document(project)
        if current is not None and base_rev is not None and current["rev"] != base_rev:
            raise StaleRevision(current, base_rev)
        if keep == "assistant" and current is not None:
            keep_revision(project, current, "before the Assistant's change")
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
        return {"exists": False, "rev": 0, "canvas": None, "clips": 0, "frames": 0, "seconds": 0, "exports": 0, "step": "edit"}
    frames = timeline_length(doc)
    done = [e for e in list_exports(project) if e.get("status") == "done"]
    step = "published" if any((e.get("publish") or {}).get("status") == "uploaded" for e in done) else \
        "exported" if done else "edit"
    return {"exists": True, "rev": doc["rev"], "canvas": doc["canvas"], "clips": len(doc["clips"]), "frames": frames,
            "seconds": round(frames / config.FPS, 2), "saved": doc.get("saved", ""), "exports": len(done), "step": step}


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


def now_stamp() -> str:
    """When an asset joined the edit (`added`): the bin lists the newest first. An older edit's assets have no
    stamp and come after, in their own order."""
    return datetime.now().isoformat(timespec="seconds")


def flip_picture(asset: dict, offset: int) -> str | None:
    """A flip-book's picture at `offset` frames into its clip, or None for a plain picture: the pictures show in
    turn at `rate` a second, the first at the clip's start. The preview's flipPicture (editor.js) is this
    function, so both pick the same picture for a frame."""
    pictures = asset.get("pictures") or []
    if not pictures:
        return None
    rate = asset.get("rate") or FLIP_RATE
    return pictures[int(max(0, offset) * rate / config.FPS) % len(pictures)]


def clock_text(frames: int) -> str:
    seconds = round(frames / config.FPS)
    return f"{seconds // 60}:{seconds % 60:02d}"


def probe_media(path: Path) -> dict:
    """A clip's or sound's length in seconds, picture size and whether it has picture and sound (ffprobe); and
    whether its picture has transparency the compositor can read ("alpha": a VP9 .webm that says so)."""
    out = common.run(["ffprobe", "-v", "error", "-show_entries",
                      "stream=codec_type,codec_name,width,height:stream_tags=alpha_mode:stream_side_data=rotation:format=duration",
                      "-of", "json", path])
    data = json.loads(out)
    info = {"duration": float((data.get("format") or {}).get("duration") or 0), "width": None, "height": None,
            "video": False, "audio": False, "alpha": False}
    for s in data.get("streams", []):
        if s.get("codec_type") == "video" and not info["video"]:
            width, height = int(s.get("width") or 0) or None, int(s.get("height") or 0) or None
            rotation = next((int(float(d.get("rotation") or 0)) for d in s.get("side_data_list") or []
                             if d.get("rotation") is not None), 0)
            if rotation % 180 == 90:   # a phone clip FFmpeg shows turned: its picture is the other way round
                width, height = height, width
            alpha = s.get("codec_name") == "vp9" and str((s.get("tags") or {}).get("alpha_mode") or "") == "1"
            info.update(video=True, width=width, height=height, alpha=alpha)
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
        frames, audio = None, False
        meta = f"{'Transparent PNG' if alpha else 'Image'} · {width}×{height}"
        text = "Your drawing · original" if alpha else "Your file"
    else:
        info = probe_media(path)
        if kind == "video" and not info["video"]:
            raise ValueError("the clip has no picture")
        if kind == "audio" and not info["audio"]:
            raise ValueError("the file has no sound")
        frames = max(1, round(info["duration"] * config.FPS))
        width, height, alpha = info["width"], info["height"], kind == "video" and bool(info.get("alpha"))
        audio = kind == "video" and info["audio"]   # a clip with its own sound may also go on a sound track
        meta = f"{'Imported clip' if kind == 'video' else 'Imported audio'} · {clock_text(frames)}"
        text = "Your file"
    return {"kind": kind, "added": now_stamp(), "file": "", "name": name, "width": width, "height": height, "alpha": alpha, "audio": audio,
            "frames": frames, "meta": meta, "prov": {"provider": "Your file", "chosen": "upload", "text": text}}


_derived: list[threading.Thread] = []


def add_media(project: Path, src: Path, name: str | None = None, background: bool = True,
              via: str = "") -> tuple[str, dict]:
    """Copy a file into editor/media/, check and measure it, add it to the document as an asset (a new revision)
    and make its proxy (a clip) or waveform (a sound), in a thread unless `background` is off. Returns the asset
    id and the saved document. `via`: how the creator's file came in ("the Assistant"), for its provenance."""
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
        if via:
            asset["prov"] = dict(asset.get("prov") or {}, text=f"Your file via {via}")
        doc["assets"][aid] = asset
        doc = save_document(project, doc, None)
    start_derived(project, aid, kind, background)
    return aid, doc


def rig_meta(parts: int, origin: str = "") -> str:
    return f"Character rig · {parts} part{'' if parts == 1 else 's'}" + (f" · {origin}" if origin else "")


def make_rig(project: Path, name: str, part_aids: list[str]) -> tuple[str, dict]:
    """Assemble a character rig from pictures of the edit (a new revision). Each picture becomes a part at the
    centre of the rig's box, as wide as it is against the first picture (layers exported from one drawing keep
    their size and line up), turning about its own centre and following nothing yet; the Inspector then sets
    pivots, parents and poses. The rig is AI-made when any part is. Returns the asset id and the saved document."""
    name = " ".join(str(name or "").split())[:80] or "Character"
    ids = [str(a) for a in dict.fromkeys(part_aids) if a]
    if not ids:
        raise ValueError("Choose at least one picture for the character")
    if len(ids) > MAX_PARTS:
        raise ValueError(f"A character has at most {MAX_PARTS} parts")
    with editor_lock(project):
        doc = load_document(project)
        if doc is None:
            raise ValueError("This video has no edit yet; open the editor first")
        pictures = []
        for aid in ids:
            a = doc["assets"].get(aid)
            if not a or a["kind"] != "image":
                raise ValueError("Only pictures of this edit can be parts of a character")
            if a.get("pictures"):
                raise ValueError(f"{a.get('name') or aid} is a flip-book; a part is one picture")
            if not (a.get("width") and a.get("height")):
                raise ValueError(f"{a.get('name') or aid} has no size")
            pictures.append((aid, a))
        base_w, base_h = pictures[0][1]["width"], pictures[0][1]["height"]
        parts = []
        for i, (aid, a) in enumerate(pictures):
            label = re.sub(r"\.[a-z0-9]{2,4}$", "", str(a.get("name") or ""), flags=re.I).strip()[:40] or f"Part {i + 1}"
            parts.append({"id": f"p{i + 1}", "asset": aid, "name": label, "x": 50.0, "y": 50.0,
                          "w": round(100.0 * a["width"] / base_w, 3), "px": 50.0, "py": 50.0, "parent": None})
        ai = next(((a.get("prov") or {}).get("ai") for _, a in pictures if (a.get("prov") or {}).get("ai")), None)
        rid = new_id()
        doc["assets"][rid] = {"kind": "rig", "added": now_stamp(), "file": "", "name": name, "width": base_w, "height": base_h, "alpha": True,
                              "meta": rig_meta(len(parts)), "parts": parts, "poses": {},
                              "prov": {"provider": "Your drawing", "chosen": "ai" if ai else "upload", "ai": ai,
                                       "text": "Character rig · AI-generated parts" if ai else "Character rig · your drawing"}}
        doc = save_document(project, doc, None)
    return rid, doc


def flip_meta(count: int, rate: float) -> str:
    return f"Flip-book · {count} pictures · {rate:g}/s"


def make_flip(project: Path, name: str, picture_aids: list[str], rate: float = FLIP_RATE) -> tuple[str, dict]:
    """A flip-book (TASK-056): a picture asset that shows pictures of the edit in turn, `rate` a second, from its
    clip's start (a walk cycle, a blink, a flame cut from a sheet). A picture may come round more than once. Its
    own file is a copy of the first picture, so everything that takes a picture (the bin, the thumbnail, the
    library's file checks) works unchanged; the compositor and the preview pick the picture frame by frame. It is
    AI media when any picture is. One new revision. Returns the asset id and the saved document."""
    name = " ".join(str(name or "").split())[:80] or "Flip-book"
    ids = [str(a) for a in picture_aids if a]
    if len(ids) < 2:
        raise ValueError("Tick at least two pictures, in the order they play")
    if len(ids) > MAX_FLIP_PICTURES:
        raise ValueError(f"A flip-book has at most {MAX_FLIP_PICTURES} pictures")
    try:
        rate = float(rate)
    except (TypeError, ValueError):
        raise ValueError("The rate must be a number of pictures a second") from None
    if not (0 < rate <= config.FPS):
        raise ValueError(f"The rate must be above 0 and at most {config.FPS} pictures a second")
    with editor_lock(project):
        doc = load_document(project)
        if doc is None:
            raise ValueError("This video has no edit yet; open the editor first")
        pictures = []
        for aid in ids:
            a = doc["assets"].get(aid)
            if not a or a["kind"] != "image":
                raise ValueError("Only pictures of this edit can be in a flip-book")
            if a.get("pictures"):
                raise ValueError(f"{a.get('name') or aid} is a flip-book itself; tick its pictures instead")
            pictures.append(a)
        first = pictures[0]
        ai = next(((a.get("prov") or {}).get("ai") for a in pictures if (a.get("prov") or {}).get("ai")), None)
        fid = new_id()
        src = project / first["file"]
        dest_dir = project / EDITOR_DIR / "media"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / f"{fid}{src.suffix.lower()}"
        shutil.copy2(src, dest)
        asset = _picture_record(project, dest, first, name, flip_meta(len(ids), rate),
                                "Flip-book · AI-generated pictures" if ai else "Flip-book · your drawing",
                                {"ai": {k: v for k, v in ai.items() if k != "job"}} if ai else None)
        asset["pictures"] = ids
        asset["rate"] = rate
        doc["assets"][fid] = asset
        doc = save_document(project, doc, None)
    return fid, doc


def narration_name(text: str, name: str = "") -> str:
    """The asset's name: the creator's, or the first words; always "Narration · …", which puts it on Narration."""
    name = " ".join(str(name or "").split())[:80]
    if not name:
        short = text[:40]
        if len(text) > 40:
            short = (short.rsplit(" ", 1)[0] if " " in short else short).rstrip() + "…"
        name = short
    return name if name.startswith("Narration") else f"Narration · {name}"


def edit_characters(doc: dict) -> list[str]:
    """The edit's characters, in the bin's order: its rigs and 3D characters, and the pictures on Characters or
    with a voice."""
    on_stage = {c.get("asset") for c in doc.get("clips") or [] if c.get("track") == "char"}
    return [aid for aid, a in (doc.get("assets") or {}).items()
            if a.get("kind") in ("rig", "model") or a.get("kind") == "image" and (aid in on_stage or a.get("voice"))]


def speaker_voice(project: Path, doc: dict, speaker: str | None) -> tuple[dict, bool]:
    """The voice a narration of the edit is read in, as voice.speak takes it, and whether it was picked just now:
    without a speaker the narrator's (the video's voice); a character's own voice; else one picked for it from
    CHARACTER_VOICES that neither the narrator nor another character speaks in (kept on the character once it
    has spoken); else, with none to give, the narrator's. A character speaks at VOICE_SPEED."""
    narrator = voice.video_voice(project)
    if not speaker:
        return narrator, False
    a = (doc.get("assets") or {}).get(speaker)
    if not a or a.get("kind") not in CHARACTER_KINDS:
        raise ValueError("The speaker must be a character of this edit (a picture, a rig or a 3D character)")
    who = {"character": a.get("name") or speaker, "speed": config.VOICE_SPEED}
    own = a.get("voice") or {}
    if own.get("id"):
        return dict(voice.as_voice(own["id"], own.get("name") or voice.voice_name(own["id"]), "character"), **who), False
    taken = [x["voice"]["id"] for x in doc["assets"].values() if (x.get("voice") or {}).get("id")]
    picked = voice.pick_character_voice(narrator["id"], taken)
    if picked:
        return dict(picked, **who), True
    return dict(narrator, character=who["character"], narrator=True), False


def editor_voices(project: Path, doc: dict | None) -> dict:
    """The voices of an edit, for the Narrate dialog and the Inspector: the narrator's, and each character's own
    (None: it gets one of its own when it first speaks)."""
    keep = ("id", "name", "from", "provider")
    narrator = voice.video_voice(project)
    out = {"narrator": dict({k: narrator[k] for k in keep}, label=voice.voice_label(narrator)), "characters": {}}
    for aid in edit_characters(doc or {}):
        own = doc["assets"][aid].get("voice") or {}
        if own.get("id"):
            v = voice.as_voice(own["id"], own.get("name") or voice.voice_name(own["id"]), "character")
            out["characters"][aid] = dict({k: v[k] for k in keep}, label=voice.voice_label(v))
        else:
            out["characters"][aid] = None
    return out


def editor_narrate(project: Path, text: str, name: str = "", job_id: str | None = None, progress=None,
                   speaker: str | None = None) -> tuple[str, dict]:
    """Narration made in the Editor (TASK-057): the narrator's voice (the video's), or with `speaker` a
    character's (TASK-081: its own, or one picked for it and kept on it), reads `text`; the MP3 and its word
    timings join editor/media/ as a narration asset (its waveform made behind) that names its speaker, and the
    spend is recorded. The timings move a speaking character's mouth and let captions follow, as the pipeline's
    narration does. Returns the asset id and the saved document."""
    text = " ".join(str(text or "").split())
    if not common.without_pauses(text).strip():   # (nothing, or only pause marks: TASK-113)
        raise ValueError("Type what the voice should say")
    if len(text) > NARRATION_MAX_CHARS:
        raise ValueError(f"Keep one narration under {NARRATION_MAX_CHARS:,} characters (this one has {len(text):,})")
    name = narration_name(common.without_pauses(text), name)
    doc = load_document(project)
    if doc is None:
        raise ValueError("This video has no edit yet; open the editor first")
    spoken_in, picked = speaker_voice(project, doc, speaker)
    by = voice.provider_label(spoken_in["provider"])
    aid = new_id()
    dest_dir = project / EDITOR_DIR / "media"
    dest_dir.mkdir(parents=True, exist_ok=True)
    mp3, align = dest_dir / f"{aid}.mp3", dest_dir / f"{aid}.align.json"
    if progress:
        progress(f"Asking {by} for the narration", 1, 2)
    try:   # (the spend is recorded as it is made)
        voice.speak(text, mp3, align, voice=spoken_in, what=f"Narration in the Editor: {name}", project=project,
                    language=channels.video_language(project))
    except Exception:
        mp3.unlink(missing_ok=True)
        align.unlink(missing_ok=True)
        raise
    model = (voice.voice_model(spoken_in["provider"], spoken_in["voice_id"])
             if spoken_in["provider"] in voice.FAL_VOICES else config.ELEVENLABS_MODEL)
    if progress:
        progress("Adding the narration to the edit", 2, 2)
    with editor_lock(project):
        doc = load_document(project)
        if doc is None:
            raise ValueError("This video has no edit yet; open the editor first")
        try:
            asset = describe_asset(mp3, "audio", name)
        except Exception as e:
            raise ValueError(f"The narration could not be read ({type(e).__name__}: {str(e)[:120]})") from None
        asset["file"] = mp3.relative_to(project).as_posix()
        asset["align"] = align.relative_to(project).as_posix() if align.is_file() else None
        asset["meta"] = f"Narration · {clock_text(asset['frames'])} · {by}"
        asset["prov"] = {"provider": by, "chosen": "ai", "text": f"{by} narration · AI voice",
                         "ai": {"job": job_id, "model": model,
                                "voice": spoken_in["id"] or config.ELEVENLABS_VOICE_ID, "text": text}}
        who = doc["assets"].get(speaker) if speaker else None
        if who is not None:   # a character's line: it names its speaker, whose mouth can follow its own lines
            asset["speaker"] = speaker
            asset["meta"] = f"{who.get('name') or 'A character'} · {asset['meta']}"
            if picked and not (who.get("voice") or {}).get("id"):   # the voice picked for it stays its own
                who["voice"] = {"id": spoken_in["id"], "name": spoken_in["name"]}
        doc["assets"][aid] = asset
        doc = save_document(project, doc, None)
    start_derived(project, aid, "audio")
    return aid, doc


def editor_align(project: Path, source: str, captions: bool = True, job_id: str | None = None,
                 progress=None) -> tuple[str, dict]:
    """Word timings for an imported sound (TASK-058): ElevenLabs transcribes the sound, the per-character timings
    join editor/media/ as its `align` file (a speaking character's mouth follows them), and with `captions` the
    words become caption clips under every clip that plays the sound on Narration. The spend is recorded in
    seconds. Returns the asset id and the saved document."""
    doc = load_document(project)
    if doc is None:
        raise ValueError("This video has no edit yet; open the editor first")
    a = doc["assets"].get(source)
    if not a or a["kind"] != "audio":
        raise ValueError("Choose a sound of the edit")
    if a.get("align") and (project / a["align"]).is_file():
        raise ValueError(f"{a.get('name') or source} already has its word timings")
    src = project / a["file"]
    if not src.is_file():
        raise ValueError(f"The file {a['file']} is missing from the video's folder")
    if progress:
        progress("Asking ElevenLabs to transcribe the sound", 1, 2)
    answer = voice.stt(src)
    seconds = (a.get("frames") or 0) / config.FPS
    price = config.ELEVENLABS_STT_COST_PER_HOUR
    costs.record_cost("ElevenLabs", "transcribe", f"Word timings of {a.get('name') or source}", project=project,
                      usd=seconds / 3600 * price if price > 0 else None, seconds=round(seconds, 2),
                      model=config.ELEVENLABS_STT_MODEL)
    alignment = voice.stt_alignment(answer)
    cues = voice.stt_cues(answer) if captions else []
    if progress:
        progress("Adding the word timings to the edit", 2, 2)
    with editor_lock(project):
        doc = load_document(project)
        if doc is None or source not in doc["assets"]:
            raise ValueError("That sound is no longer in the edit")
        a = doc["assets"][source]
        dest_dir = project / EDITOR_DIR / "media"
        dest_dir.mkdir(parents=True, exist_ok=True)
        align = dest_dir / f"{source}.align.json"
        common.save_json(align, alignment)
        a["align"] = align.relative_to(project).as_posix()
        if " · word timings" not in (a.get("meta") or ""):
            a["meta"] = f"{a.get('meta') or 'Imported audio'} · word timings"
        prov = dict(a.get("prov") or {})
        prov["timings"] = {"model": config.ELEVENLABS_STT_MODEL, "job": job_id, "text": str(answer.get("text") or "")[:2000]}
        a["prov"] = prov
        added = 0
        for c in [c for c in doc["clips"] if c.get("asset") == source and c["track"] == "nar"]:
            offset = (c.get("in") or 0) / config.FPS
            for start, end, text in cues:
                if end <= offset or start >= offset + c["len"] / config.FPS:
                    continue   # the clip does not play these words
                first = c["start"] + round(max(0.0, start - offset) * config.FPS)
                last = min(c["start"] + c["len"], c["start"] + round((end - offset) * config.FPS))
                if last <= first:
                    continue
                doc["clips"].append({"id": new_id(), "track": "cap", "text": text, "start": first, "len": last - first, "link": c["id"]})
                added += 1
        doc = save_document(project, doc, None)
    common.log(f"Word timings of {a.get('name') or source}: {len(alignment['characters'])} characters"
               + (f", {added} captions added" if added else ""))
    return source, doc


def start_derived(project: Path, aid: str, kind: str, background: bool = True) -> None:
    """Make a clip's proxy or a sound's waveform, in a thread unless `background` is off (nothing for a picture)."""
    if kind == "image":
        return
    work = make_proxy if kind == "video" else waveform
    if background:
        t = threading.Thread(target=_quietly, args=(work, project, aid), daemon=True, name=f"editor-{kind}-{aid}")
        _derived.append(t)
        t.start()
    else:
        _quietly(work, project, aid)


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
    """A small H.264 copy of a clip (at most config.EDITOR_PROXY_HEIGHT high, no sound) for the browser preview.
    A clip with transparency gets none: the preview plays the clip itself."""
    out = proxy_path(project, aid)
    if out.exists():
        return out
    doc = load_document(project)
    src = asset_file(project, doc, aid)
    if doc["assets"][aid].get("alpha"):
        # shortcut: H.264 holds no transparency, so a layer plays in the preview at its full size; make it a small VP9 copy when one stutters
        return src
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".part.mp4")
    common.run(["ffmpeg", "-y", "-i", src, "-vf", f"scale=-2:'min(ih,{config.EDITOR_PROXY_HEIGHT})'",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-pix_fmt", "yuv420p", "-an",
                "-movflags", "+faststart", tmp])
    tmp.replace(out)
    return out


def forget_proxy(project: Path, aid: str) -> None:
    """A clip's proxy shows its file as it was. After the file changes (a chart drawn again in place) the proxy
    goes, once one still being made is done, so that the next is made from the new file."""
    for t in list(_derived):
        if t.name == f"editor-video-{aid}":
            t.join(timeout=120)
    proxy_path(project, aid).unlink(missing_ok=True)


def waveform_path(project: Path, aid: str) -> Path:
    return project / EDITOR_DIR / "waveforms" / f"{aid}.json"


def waveform(project: Path, aid: str, doc: dict | None = None) -> list[float]:
    """One peak (0 to 1) per frame of a sound, for the timeline and the ducking; cached in editor/waveforms/.
    `doc` names the sound (an export's snapshot); the saved document otherwise."""
    path = waveform_path(project, aid)
    if path.exists():
        return common.load_json(path)
    doc = doc or load_document(project)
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


# ----------------------------------------------------------------------------
# Import of prepared scenes: a snapshot of the scene workflow's visuals, narration, music, callouts and
# captions on the seven tracks, timed as the next render would time them. Run on request only; the scene
# workflow is never written to.
# ----------------------------------------------------------------------------
NARRATION_VOL = 80.0   # the design's default volume; the music is set relative to it


def provenance_text(asset: dict) -> str:
    """The one line the Inspector and the publish screen show for a scene visual."""
    provider, source, chosen = asset.get("provider") or "", asset.get("source"), asset.get("chosen")
    if source == "chart" or chosen == "chart":
        return "Chart made from the narration"
    if source == "drawing" or chosen == "drawing":   # (TASK-100: Claude's drawing for the scene, or the creator's)
        return f"Drawn by {provider} · AI-generated" if provider == "Claude" else "Your drawing"
    if source == "scene3d":   # (TASK-128: a scene's 3D shot; a character Claude built or fal.ai made is said)
        return "3D shot · rendered on this computer with Blender" + (" · its character is AI-generated" if asset.get("ai") else "")
    if source == "ai" or chosen == "ai" or provider == "fal.ai":
        return "AI-generated · fal.ai"
    if chosen == "upload" or provider == "Your file":
        return "Your file"
    licence = asset.get("license") or visuals.PROVIDER_LICENSES.get(provider)
    return " · ".join(x for x in (provider or "Stock footage", licence) if x)


def import_preview(project: Path) -> dict:
    """The Start screen's facts about the prepared scenes: how many shots, narration clips and captions."""
    path = project / "script.json"
    script = common.load_json(path) if path.exists() else None
    if not script:
        return {"scenes": 0, "shots": 0, "narration": 0, "captions": "None"}
    scenes = script["scenes"]
    manifest = common.load_manifest(project)[:len(scenes)]
    shots = sum(len(visuals.scene_visuals(a)) for a in manifest if a and Path(a.get("path", "")).exists())
    narration = sum(1 for i, s in enumerate(scenes)
                    if voice.silent_seconds(s) is None and voice.audio_files(project, i)["mp3"].exists())
    return {"scenes": len(scenes), "shots": shots, "narration": narration,
            "captions": "Linked to narration" if narration else "None"}


def _relative(project: Path, path: Path) -> str:
    return Path(path).resolve().relative_to(Path(project).resolve()).as_posix()


def _fade_out(clip: dict, frames: int) -> list[dict]:
    """The clip's keyframes with its opacity falling to 0 over its last `frames` (the video's ending). An
    imported clip has at most two keyframes, linear in scale, so the pose at any frame is a straight blend."""
    end = clip["len"]
    kfs = clip.get("kfs") or []
    base = {k: float(clip.get(k, v)) for k, v in POSE.items()}

    def pose(f: float) -> dict:
        if len(kfs) < 2:
            return {k: float(kfs[0].get(k, base[k])) for k in POSE} if kfs else dict(base)
        a, b = kfs[0], kfs[-1]
        t = (f - a["f"]) / (b["f"] - a["f"]) if b["f"] > a["f"] else 1
        return {k: float(a.get(k, base[k])) + (float(b.get(k, base[k])) - float(a.get(k, base[k]))) * t for k in POSE}

    start = max(0, end - frames)
    out = [dict(pose(0), f=0)]
    if start > 0:
        out.append(dict(pose(start), f=start))
    out.append(dict(pose(end), f=end, op=0.0))
    return out


def import_scenes(project: Path, canvas: str = "16:9") -> dict:
    """A document made from the prepared scenes and saved as a new revision (an existing edit is kept as a
    revision first): every scene's visuals as Background clips (shots split as the render splits them, a clip's
    used part as its offset, a short clip repeated as the render loops it, a still with the render's slow zoom),
    the scene's transition on its first clip, the narration (the speech, without its padding) on Narration,
    the music as the cues run it on Music at a level matching the mix, callouts as Titles, captions linked to
    their narration clip, and the ending as a fade of the last picture and the music."""
    if canvas not in CANVASES:
        raise ValueError(f"Unknown canvas {canvas!r}; use {' or '.join(CANVASES)}")
    path = project / "script.json"
    script = common.load_json(path) if path.exists() else None
    if not script:
        raise ValueError("This video has no script to import; write or paste one first")
    scenes = script["scenes"]
    n = len(scenes)
    timeline = voice.current_timeline(project, script)
    manifest = common.load_manifest(project)[:n]
    fps = config.FPS
    doc = new_document(canvas)
    assets, clips = doc["assets"], doc["clips"]
    starts, at = [], 0
    for tl in timeline:
        starts.append(at)
        at += tl["frames"]
    by_file: dict[str, str] = {}

    def register(shot: dict, i: int, k: int) -> str | None:
        src = Path(shot.get("path") or "")
        if not src.is_file():
            return None
        rel = _relative(project, src)
        if rel in by_file:
            return by_file[rel]
        aid = f"v{i:02d}" + (f"_{k + 1}" if k else "")
        name = " ".join(str(shot.get("query") or f"Scene {i + 1}").split())[:80] + (f" · shot {k + 1}" if k else "")
        about = shot.get("provider") or (visuals.SOURCE_ALIASES.get(shot.get("source"), shot.get("source")) or "")
        record = {"kind": shot["kind"], "file": rel, "name": name, "alpha": False,
                  "meta": f"Prepared shot · {about}" if about else "Prepared shot",
                  "prov": {"provider": shot.get("provider") or "", "license": shot.get("license") or "",
                           "credit": shot.get("credit") or "", "chosen": shot.get("chosen") or "",
                           "text": provenance_text(shot)}}
        if shot["kind"] == "image":
            from PIL import Image
            with Image.open(src) as img:
                record["width"], record["height"] = img.size
        else:
            info = probe_media(src)
            record.update(width=info["width"], height=info["height"], frames=max(1, int(info["duration"] * fps)))
        assets[aid] = record
        by_file[rel] = aid
        return aid

    xf = render.crossfade_frames()
    notes = []
    for i, (scene, tl) in enumerate(zip(scenes, timeline)):
        asset = manifest[i] if i < len(manifest) and manifest[i] and Path(manifest[i].get("path", "")).exists() else None
        shots = visuals.scene_shots(asset, tl["duration"], visuals.shot_setting(scene)) if asset else []
        counts = visuals.split_frames(tl["frames"], shots) if shots else []
        pos, first_clip = starts[i], None
        for k, (shot, count) in enumerate(zip(shots, counts)):
            aid = register(shot, i, k)
            if aid is None:
                notes.append(f"Scene {i + 1}, shot {k + 1}: its file is missing, so it was left out")
                pos += count
                continue
            name = assets[aid]["name"]
            if shot["kind"] == "video":
                used = visuals.clip_range(shot) or (0.0, assets[aid]["frames"] / fps)
                offset = min(int(used[0] * fps), assets[aid]["frames"] - 1)
                avail = max(1, min(int((used[1] - used[0]) * fps), assets[aid]["frames"] - offset))
                left, repeat = count, 0
                while left > 0:   # a clip shorter than its slot plays again, as the render loops it
                    length = min(avail, left)
                    clip = {"id": f"s{i:02d}_{k + 1}" + (f"_{repeat + 1}" if repeat else ""), "track": "bg", "asset": aid,
                            "name": name, "start": pos, "len": length, "in": offset}
                    clips.append(clip)
                    first_clip = first_clip or clip
                    pos += length
                    left -= length
                    repeat += 1
            else:
                zoom_in = (i + k) % 2 == 0   # the render alternates its slow zoom in and out
                clip = {"id": f"s{i:02d}_{k + 1}", "track": "bg", "asset": aid, "name": name, "start": pos, "len": count,
                        "kfs": [{"f": 0, "scale": 100.0 if zoom_in else 120.0},
                                {"f": count, "scale": 120.0 if zoom_in else 100.0}]}
                clips.append(clip)
                first_clip = first_clip or clip
                pos += count
        effect = render.transition_setting(scene) or config.TRANSITION
        if i > 0 and first_clip is not None and xf > 0 and effect != "cut":
            if effect not in EDITOR_TRANSITIONS:
                notes.append(f"Scene {i + 1}: its {config.TRANSITIONS.get(effect, effect)} transition became a cross-fade "
                             "(the editor has cross-fade, dips, wipes and slides)")
                effect = "fade"
            first_clip["transition"] = {"effect": effect, "frames": min(xf, first_clip["len"])}
        # Narration: the speech itself (the padded .wav is for the scene render)
        files = voice.audio_files(project, i)
        if voice.silent_seconds(scene) is None and files["mp3"].exists():
            frames = max(1, int(common.media_duration(files["mp3"]) * fps))
            aid = f"n{i:02d}"
            made_in = files["voice"].read_text(encoding="utf-8").strip() if files["voice"].exists() else ""
            by = voice.provider_label(channels.parse_voice(made_in)[0])
            assets[aid] = {"kind": "audio", "file": _relative(project, files["mp3"]), "name": f"Narration · scene {i + 1}",
                           "frames": frames, "align": _relative(project, files["json"]) if files["json"].exists() else None,
                           "meta": f"Narration · {clock_text(frames)}",
                           "prov": {"provider": by, "text": f"{by} narration · AI voice"}}
            clips.append({"id": f"nar{i:02d}", "track": "nar", "asset": aid, "name": assets[aid]["name"], "start": starts[i],
                          "len": min(frames, max(1, round(tl["speech"] * fps))), "vol": NARRATION_VOL})
    # Music, as the cues run it, at the mix's level under the narration
    track = render.project_music(project, save=False)
    sections = render.music_sections(script, timeline, track) if n else []
    ending = round(render.ending_fade() * fps)
    voice_lufs = None
    for i in range(n):
        f = voice.audio_files(project, i)["mp3"]
        if f.exists() and (lufs := render.integrated_loudness(f)) is not None:
            voice_lufs = lufs
            break
    music_clips = 0
    for s, section in enumerate(sections):
        if not section["track"]:
            continue
        src = Path(section["track"])
        if not src.is_file():
            continue
        key = f"music_{src.name}"
        aid = by_file.get(key)
        if aid is None:
            dest = project / EDITOR_DIR / "media" / key
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists():
                shutil.copy2(src, dest)
            try:
                frames = max(1, int(probe_media(dest)["duration"] * fps))
            except (RuntimeError, ValueError, OSError) as e:
                notes.append(f"The music {src.name} could not be read ({type(e).__name__}), so it was left out")
                continue
            aid = f"m{sum(1 for a in assets if a.startswith('m')):02d}"
            assets[aid] = {"kind": "audio", "file": _relative(project, dest), "name": src.stem, "frames": frames,
                           "meta": f"Music · {clock_text(frames)}",
                           "prov": {"provider": "Your music library", "text": "Your music library"}}
            by_file[key] = aid
        lufs = render.integrated_loudness(src)
        if voice_lufs is not None and lufs is not None:
            narration_db = voice_lufs + 20 * math.log10(NARRATION_VOL / 100)
            vol = 100 * 10 ** ((narration_db + 20 * math.log10(config.MUSIC_VOLUME) - lufs) / 20)
            vol = float(min(100, max(1, round(vol))))
        else:
            vol = 35.0   # the design's default, when the levels cannot be measured
        last_scene = sections[s + 1]["first"] - 1 if s + 1 < len(sections) else n - 1
        pos = starts[section["first"]]
        left, repeat = sum(timeline[k]["frames"] for k in range(section["first"], last_scene + 1)), 0
        while left > 0:
            piece = min(assets[aid]["frames"], left)
            clip = {"id": f"mus{s + 1}" + (f"_{repeat + 1}" if repeat else ""), "track": "mus", "asset": aid,
                    "name": assets[aid]["name"], "start": pos, "len": piece, "vol": vol}
            if ending and pos + piece == at and left == piece:
                clip["fade_out"] = min(MAX_FADE, ending)
            clips.append(clip)
            music_clips += 1
            pos += piece
            left -= piece
            repeat += 1
    # The music dips under the narration as the scene render's does, by the editor's depth (TASK-048)
    doc["duck"] = min(max(float(config.EDITOR_DUCK_DB), 0.0), MAX_DUCK) if config.MUSIC_DUCKING else 0.0
    # Callouts as titles, captions linked to their narration
    for i, callout in enumerate(render.scene_callouts(project, script, timeline)):
        if callout:
            length = max(1, round((callout["end"] - callout["start"]) * fps))
            clips.append({"id": f"call{i:02d}", "track": "title", "text": callout["text"], "name": "On-screen text",
                          "start": starts[i] + round(callout["start"] * fps), "len": length, "y": 80.0, "scale": 60.0})
    nar_ids = {c["start"]: c["id"] for c in clips if c["track"] == "nar"}
    for k, (s, e, text) in enumerate(render.build_cues(project, script, timeline)):
        start = round(s * fps)
        scene_i = max((i for i in range(n) if starts[i] <= start), default=0)
        clip = {"id": f"cap{k + 1}", "track": "cap", "text": text, "start": start, "len": max(1, round((e - s) * fps))}
        if starts[scene_i] in nar_ids:
            clip["link"] = nar_ids[starts[scene_i]]
        clips.append(clip)
    # The ending: the last picture fades to black with the music
    if ending:
        last_bg = next((c for c in reversed(clips) if c["track"] == "bg"), None)
        if last_bg:
            last_bg["kfs"] = _fade_out(last_bg, min(ending, last_bg["len"]))
    for note in notes:
        common.log(f"Import: {note}")
    current = load_document(project)
    if current:
        keep_revision(project, current, "replace")
    saved = save_document(project, doc, None, keep="import")
    common.log(f"Imported {n} scenes into the editor: {len(clips)} clips on a {canvas} canvas (revision {saved['rev']})")
    return saved


# ----------------------------------------------------------------------------
# Exports: each one a folder under editor/exports/ with the document as it was rendered (snapshot.json), the
# settings and status (export.json), video.mp4, captions.srt and thumbnail.jpg. Later edits never change it.
# ----------------------------------------------------------------------------
EXPORTS_DIR = "exports"


def exports_dir(project: Path) -> Path:
    return project / EDITOR_DIR / EXPORTS_DIR


def export_dir(project: Path, export_id: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,80}", export_id or ""):
        raise ValueError("Unknown export")
    return exports_dir(project) / export_id


def new_export(project: Path, doc: dict, layout: str, first: int, last: int, captions: bool,
               size: str | None = None, codec: str | None = None) -> dict:
    """Start an export record: its folder, the snapshot and export.json with status "rendering". The record says
    what the file is: its size level, its pixels, its frames a second and its codec ("h264", or "hevc" when the
    export is asked as H.265)."""
    if layout not in CANVASES:
        raise ValueError(f"Unknown layout {layout!r}")
    if last <= first:
        raise ValueError("There is nothing to export: the range is empty")
    level = export_level(layout, size)
    width, height = export_size(layout, level)
    codec = config.export_codec(codec)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    export_id = (f"r{doc.get('rev', 0)}-{layout.replace(':', 'x')}-{'' if level == EXPORT_SIZE else level + '-'}"
                 f"{'' if codec == config.EXPORT_CODEC else 'h265-'}{stamp}")
    folder = export_dir(project, export_id)
    folder.mkdir(parents=True, exist_ok=True)
    common.save_json(folder / "snapshot.json", doc)
    record = {"id": export_id, "name": f"Export r{doc.get('rev', 0)}", "rev": doc.get("rev", 0), "layout": layout,
              "size": level, "width": width, "height": height, "fps": config.FPS,
              "codec": config.video_codec(config.export_encode(level, codec)),
              "first": first, "last": last, "frames": last - first, "seconds": round((last - first) / config.FPS, 2),
              "captions": captions, "status": "rendering", "started": datetime.now().isoformat(timespec="seconds"),
              "finished": None, "error": None, "uses_ai": uses_ai_media(doc, first, last)}
    save_export(project, record)
    return record


def save_export(project: Path, record: dict) -> None:
    common.save_json(export_dir(project, record["id"]) / "export.json", record)


def load_export(project: Path, export_id: str) -> dict | None:
    path = export_dir(project, export_id) / "export.json"
    return common.load_json(path) if path.exists() else None


def list_exports(project: Path) -> list[dict]:
    """Every export record, newest first, each with its publish record (publish.json) when there is one."""
    out = []
    d = exports_dir(project)
    for folder in sorted(d.iterdir(), reverse=True) if d.exists() else []:
        try:
            record = common.load_json(folder / "export.json")
        except (OSError, ValueError):
            continue
        publish = folder / "publish.json"
        record["publish"] = common.load_json(publish) if publish.exists() else None
        out.append(record)
    return sorted(out, key=lambda r: r.get("started") or "", reverse=True)


def last_export_sizes(project: Path) -> dict:
    """The size level this edit's newest export of each layout was asked at (the Export dialog opens on it: the
    choice is remembered with the edit, whatever became of that export)."""
    out = {}
    for record in list_exports(project):   # (newest first)
        layout = record.get("layout")
        if layout in LAYOUT_SIZES and layout not in out:
            out[layout] = record.get("size") if record.get("size") in LAYOUT_SIZES[layout] else EXPORT_SIZE
    return out


def last_export_codec(project: Path) -> str:
    """The codec this edit's newest export was asked as (the Export dialog opens on it, as on its size)."""
    for record in list_exports(project):   # (newest first)
        return record.get("codec") if record.get("codec") in config.EXPORT_CODECS else config.EXPORT_CODEC
    return config.EXPORT_CODEC


def export_codecs() -> list[dict]:
    """The codecs an export can be made as, as the Export dialog offers them: H.264, and H.265 where this FFmpeg
    can make it."""
    return [{"id": codec, "label": label} | ({"note": config.CODEC_NOTES[codec]} if codec in config.CODEC_NOTES else {})
            for codec, (label, encoder) in config.EXPORT_CODECS.items()
            if codec == config.EXPORT_CODEC or common.ffmpeg_has_encoder(encoder)]


def export_pixels(record: dict) -> tuple[int, int]:
    """An export's width and height: as its record says, or for one made before records said it, its layout's."""
    if record.get("width") and record.get("height"):
        return int(record["width"]), int(record["height"])
    return CANVASES.get(record.get("layout"), (0, 0))


def timed_exports() -> list[dict]:
    """Every finished export on this computer whose picture was timed (its record's "rendered" frames in
    "render_seconds"), oldest first: what an estimate of the next one is made from."""
    out = []
    root = config.PROJECTS_DIR
    for folder in sorted(root.glob(f"*/{EDITOR_DIR}/{EXPORTS_DIR}/*")) if root.is_dir() else []:
        try:
            record = common.load_json(folder / "export.json")
        except (OSError, ValueError):
            continue
        if isinstance(record, dict) and record.get("status") == "done" and record.get("rendered") and record.get("render_seconds"):
            out.append(record)
    return sorted(out, key=lambda r: r.get("finished") or "")


def export_rate(size: tuple[int, int], timed: list[dict] | None = None, codec: str | None = None) -> tuple[float, bool]:
    """About how long one frame of an export's picture takes here at a size, and whether that was measured at
    that size: the average of this computer's latest exports at it (those of the same codec, where there are
    some: an H.265 encoder is the slower one, and a real export took 1.1 to 1.4 times as long with it); else of
    its latest at any size, by their pixels; else a guess by the pixels."""
    timed = timed_exports() if timed is None else timed
    pixels = size[0] * size[1]
    same = [r for r in timed if export_pixels(r) == tuple(size)]
    same = ([r for r in same if (r.get("codec") or config.EXPORT_CODEC) == (codec or config.EXPORT_CODEC)] or same)[-10:]
    if same:
        return sum(r["render_seconds"] for r in same) / sum(r["rendered"] for r in same), True
    other = [r for r in timed if math.prod(export_pixels(r))][-10:]
    if other:   # (a frame's time follows its pixels closely: it is drawn and encoded pixel by pixel)
        return sum(r["render_seconds"] for r in other) / sum(r["rendered"] * math.prod(export_pixels(r)) for r in other) * pixels, False
    return EXPORT_FRAME_SECONDS * pixels / (1920 * 1080), False


def clips_between(doc: dict, first: int, last: int) -> list[dict]:
    return [c for c in doc["clips"] if c["start"] < last and c["start"] + c["len"] > first]


def viseme(ch: str) -> str:
    """The mouth for one spoken character, as a MOUTH_LETTERS letter: open for a, e, i and y, round for o, u and w,
    closed for m, b, p and anything unspoken (a space, punctuation, nothing), small for the other letters and digits."""
    base = unicodedata.normalize("NFKD", ch or "")[:1].lower()
    if not base.isalnum():   # nothing, a space, punctuation
        return "c"
    if base in "aeiy":
        return "o"
    if base in "ouw":
        return "r"
    return "c" if base in "mbp" else "s"


def visemes(align: dict, frames: int) -> str:
    """A mouth track from a narration's per-character timings (the voice module's align file): one letter per frame,
    the character being spoken at the middle of the frame, closed between words and after the last one."""
    chars, starts, ends = align.get("characters") or [], align.get("start") or [], align.get("end") or []
    n = min(len(chars), len(starts), len(ends))
    out, j = [], 0
    for i in range(max(0, int(frames))):
        t = (i + 0.5) / config.FPS
        while j < n and ends[j] <= t:
            j += 1
        out.append(viseme(chars[j]) if j < n and starts[j] <= t else "c")
    return "".join(out)


def mouth_track(project: Path, asset: dict) -> str | None:
    """A narration asset's mouth track, one letter per frame of the asset, or None when it has no word timings."""
    if asset.get("kind") != "audio" or not asset.get("align"):
        return None
    path = project / asset["align"]
    if not path.is_file():
        return None
    try:
        align = common.load_json(path)
    except Exception:
        return None
    frames = asset.get("frames") or int(math.ceil(max(align.get("end") or [0]) * config.FPS))
    return visemes(align, frames)


def mouth_tracks(project: Path, doc: dict | None) -> dict:
    """Every narration's mouth track by asset id: what the preview needs to move a speaking character's mouth."""
    out = {}
    for aid, a in (doc or {}).get("assets", {}).items():
        track = mouth_track(project, a)
        if track:
            out[aid] = track
    return out


def range_assets(doc: dict, first: int, last: int) -> list[tuple[str, dict]]:
    """Every asset the range shows or plays, each once, a rig's parts right after the rig."""
    seen: set[str] = set()
    out: list[tuple[str, dict]] = []

    def add(aid: str | None) -> None:
        a = doc["assets"].get(aid or "")
        if not a or aid in seen:
            return
        seen.add(aid)
        out.append((aid, a))
        for part in a.get("parts") or []:
            add(part.get("asset"))
            for sid in (part.get("shapes") or {}).values():   # a mouth's other pictures
                add(sid)
        for pid in a.get("pictures") or []:   # a flip-book's pictures
            add(pid)

    for c in clips_between(doc, first, last):
        add(c.get("asset"))
    return out


def uses_ai_media(doc: dict, first: int, last: int) -> bool:
    """Whether any clip of the range comes from an AI-generated asset, a rig's parts included (YouTube's
    disclosure is then locked on)."""
    for _, a in range_assets(doc, first, last):
        prov = a.get("prov") or {}
        if prov.get("ai") or prov.get("chosen") == "ai" or "AI-generated" in (prov.get("text") or ""):
            return True
    return False


def export_credits(doc: dict, first: int, last: int) -> list[dict]:
    """One line per asset the range uses (a rig, then its parts): its name and its provenance, for the publish
    screen and the post."""
    out = []
    for aid, a in range_assets(doc, first, last):
        prov = a.get("prov") or {}
        out.append({"name": a.get("name") or aid, "provenance": prov.get("text") or "", "credit": prov.get("credit") or ""})
    return out


def _script(project: Path) -> dict:
    path = project / "script.json"
    try:
        return common.load_json(path) if path.exists() else {}
    except ValueError:
        return {}


def _post_sections(doc: dict, first: int, last: int, script: dict) -> list[list[str]]:
    """The paragraphs a post and a YouTube description share: the script's first paragraph, the credits of the
    range's media, the AI disclosure and the narration note."""
    sections = []
    first_paragraph = (script.get("description") or "").strip().split("\n\n")[0].strip()
    if first_paragraph:
        sections.append([first_paragraph])
    credits = [c for c in export_credits(doc, first, last) if c["credit"] or c["provenance"]]
    if credits:
        sections.append(["Credits:"] + [f"- {c['credit'] or c['provenance']}" for c in credits])
    if uses_ai_media(doc, first, last):
        sections.append(["Contains AI-generated media."])
    if any(c["track"] == "nar" for c in clips_between(doc, first, last)):
        sections.append(["Narration uses an AI-generated voice."])
    return sections


def _join_sections(sections: list[list[str]]) -> str:
    return "\n\n".join("\n".join(s) for s in sections)


def post_text(project: Path, doc: dict, first: int, last: int) -> str:
    """The text to paste with a Reel or a TikTok: the title, the description's first paragraph (from the script
    when there is one), the credits, the AI disclosure and the tags as hashtags."""
    script = _script(project)
    meta = common.load_meta(project)
    kept = edit_details(project)   # (TASK-149: the edit's own title and tags come first)
    title = (kept["title"] or script.get("title") or meta.get("topic") or project.name).strip()
    sections = [[title], *_post_sections(doc, first, last, script)]
    tags = [re.sub(r"[^A-Za-z0-9]", "", t) for t in (script.get("tags") or [] if kept["tags"] is None else kept["tags"])]
    tags = [t for t in tags if t][:10]
    if tags:
        sections.append([" ".join(f"#{t}" for t in tags)])
    return _join_sections(sections)


# ----------------------------------------------------------------------------
# Generating with AI from the editor (FR-E20 to FR-E23): a style adds guidance to the prompt; every take is kept
# in ai/ (so Project media and the other videos' AI picker see it) and joins the document as an asset.
# ----------------------------------------------------------------------------
STYLE_LABELS = {"cartoon": "Cartoon", "anime": "Anime", "realistic": "Realistic", "custom": "Custom"}
MAX_TAKES = 3


def style_guidance(style: str, custom: str = "") -> str:
    """What a style adds to a prompt: the Settings text for Cartoon, Anime and Realistic; the video's own text for
    Custom."""
    if style == "custom":
        return " ".join((custom or "").split())[:500]
    return " ".join(str(getattr(config, f"AI_STYLE_{style.upper()}", "") or "").split())


def style_texts(doc: dict | None) -> dict:
    """Every style with its label and guidance, for the Generate dialog."""
    custom = ((doc or {}).get("style") or {}).get("custom", "")
    return {s: {"label": STYLE_LABELS[s], "text": style_guidance(s, custom)} for s in STYLES}


def generation_prompt(prompt: str, style: str, custom: str = "") -> str:
    """The prompt sent for a still or a clip: the request, the style's guidance, then the usual "no text"."""
    return " ".join(f"{prompt.strip().rstrip('.')}. {style_guidance(style, custom)} {visuals.AI_CLEAN}".split())[:1500]


def editor_generate(project: Path, kind: str, style: str, prompt: str, takes: int = MAX_TAKES,
                    source: str | None = None, job_id: str | None = None, progress=None, name: str = "") -> list[str]:
    """Generate stills ("still") or 5-second clips ("clip") from a prompt, or animate a picture of the edit
    ("animate", `source` an image asset) through fal.ai (visuals.generate_ai_visual). "character" makes stills of
    one character (`name`) described by the prompt, framed to be cut out (character_prompt; editor_character cuts
    them out). Every take is kept in ai/ with its style, request, model and job, and added to the document as an
    asset (one new revision) whose provenance names the job, so the Generate dialog finds its takes. Returns the new
    asset ids in order."""
    project = Path(project)
    doc = load_document(project)
    if doc is None:
        raise RuntimeError("This video has no edit yet")
    takes = min(max(int(takes), 1), MAX_TAKES)
    prompt = " ".join(str(prompt or "").split())[:1500]
    label = STYLE_LABELS.get(style, style.title())
    custom = (doc.get("style") or {}).get("custom", "")
    picture = None
    if kind == "animate":
        picture = doc["assets"].get(source or "")
        if not picture or picture["kind"] != "image":
            raise RuntimeError("Only a picture on the timeline can be animated")
        still_id = ((picture.get("prov") or {}).get("ai") or {}).get("item")
        still = next((x for x in visuals.ai_items(project) if x["id"] == still_id and x["kind"] == "image"), None) \
            if still_id else None
        if still:   # one of this video's AI stills: read from where fal.ai has it, its prompt saying what it shows
            def call():
                return visuals.generate_ai_visual(project, visuals.animation_prompt(prompt, still.get("prompt") or ""),
                                                  "video", source=still["id"])
        else:       # any other picture: uploaded once, then every take starts from it
            prov = picture.get("prov") or {}
            pic = {"id": f"editor:{source}", "credit": prov.get("credit") or "", "license": prov.get("license") or "",
                   "fal_url": visuals.fal_picture_url(project / picture["file"], None, f"{source}.jpg")}

            def call():
                return visuals.generate_ai_visual(project, visuals.animation_prompt(prompt, ""), "video", picture=pic)
        calls = [call] * takes
    elif kind in ("still", "clip", "character"):
        if not prompt:
            raise RuntimeError("Describe what the AI should make")
        full = character_prompt(prompt, style, custom) if kind == "character" else generation_prompt(prompt, style, custom)
        if kind != "clip":
            calls = [lambda: visuals.generate_ai_visual(project, full, "image", takes)]
        else:
            calls = [lambda: visuals.generate_ai_visual(project, full, "video", 1)] * takes
    else:
        raise RuntimeError(f"Unknown kind of generation {kind!r}; use still, clip, character or animate")
    new: list[dict] = []
    for n, call in enumerate(calls):
        if progress and len(calls) > 1:
            progress(n + 1, len(calls))
        new += call()   # (each take is kept before the next request, so a failure loses nothing paid for)
    # The takes remember how they were asked for
    ids = {x["id"] for x in new}
    items = visuals.ai_items(project)
    for it in items:
        if it["id"] in ids:
            it.update(style=style, style_text=style_guidance(style, custom), request=prompt, editor=True,
                      **({"job": job_id} if job_id else {}))
    common.save_json(project / "ai" / "index.json", items)
    # ... and join the document as assets
    added: list[tuple[str, str]] = []
    with editor_lock(project):
        doc = load_document(project) or doc
        for it in new:
            aid = new_id()
            path = project / "ai" / it["file"]
            shown = (f"{picture['name']} · animated" if kind == "animate"
                     else f"{name} · AI still" if kind == "character"
                     else (f"{name} {len(added) + 1}" if added else name) if name else cut_words(prompt, 60))
            asset = describe_asset(path, it["kind"], shown)
            asset["file"] = _relative(project, path)
            if kind == "animate":
                asset["meta"] = f"AI clip · from {picture['name']}"
                text = f"AI-animated · fal.ai · from {picture['name']}"
            else:
                asset["meta"] = f"AI {'still' if it['kind'] == 'image' else 'clip'} · {label}"
                text = f"AI-generated · fal.ai · {label} style"
            asset["prov"] = {"provider": "fal.ai", "chosen": "ai", "credit": it.get("credit") or "",
                             "license": it.get("license") or "", "text": text,
                             "ai": {"model": it.get("model"), "style": style, "prompt": prompt, "item": it["id"],
                                    **({"job": job_id} if job_id else {}), **({"from": source} if kind == "animate" else {}),
                                    **({"character": name} if kind == "character" else {})}}
            doc["assets"][aid] = asset
            added.append((aid, it["kind"]))
        save_document(project, doc, None)
    for aid, k in added:
        start_derived(project, aid, k)
    common.log(f"{len(added)} AI take{'s' if len(added) != 1 else ''} added to the edit")
    return [aid for aid, _ in added]


def cut_words(text: str, limit: int) -> str:
    """Text cut at a word boundary to at most `limit` characters, with an ellipsis when it was cut (TASK-095)."""
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit - 1].rsplit(" ", 1)[0].rstrip(" ,.;:-") if " " in text[:limit - 1] else text[:limit - 1]
    return cut + "…"


def add_picture_from(project: Path, src: Path, source: str, name: str, meta: str, text: str, clip: str | None = None,
                     prov_extra: dict | None = None) -> tuple[str, dict]:
    """A picture made from another picture of the edit (its background removed, or touched up): copied into
    editor/media/ as a new asset that keeps the source's credit, licence and AI status, with `prov_extra` added to
    its provenance. When `clip` shows the source on Characters or Background, it shows the new picture instead
    (and is no longer the library's copy). One new revision. Returns the asset id and the saved document."""
    project, src = Path(project), Path(src)
    with editor_lock(project):
        doc = load_document(project)
        if doc is None:
            raise ValueError("This video has no edit yet; open the editor first")
        before = doc["assets"].get(source)
        if not before or before["kind"] != "image":
            raise ValueError("Choose a picture of the edit")
        aid = new_id()
        dest_dir = project / EDITOR_DIR / "media"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / f"{aid}.png"
        shutil.copy2(src, dest)
        doc["assets"][aid] = _picture_record(project, dest, before, name, meta, text, prov_extra)
        if clip:
            c = next((c for c in doc["clips"] if c["id"] == clip), None)
            if c and c.get("asset") == source and c["track"] in ("char", "bg"):
                c["asset"] = aid
                c.pop("saved", None)
        doc = save_document(project, doc, None)
    return aid, doc


def _picture_record(project: Path, dest: Path, before: dict, name: str, meta: str, text: str,
                    prov_extra: dict | None = None) -> dict:
    """The asset record of a picture made from another (`before`) and saved at `dest` in editor/media/: it keeps
    the source's credit, licence and AI status, with `prov_extra` added to its provenance. An unreadable file is
    removed and refused."""
    try:
        asset = describe_asset(dest, "image", name)
    except Exception as e:
        dest.unlink(missing_ok=True)
        raise ValueError(f"The picture could not be read ({type(e).__name__}: {str(e)[:120]})") from None
    asset["file"] = dest.relative_to(project).as_posix()
    asset["meta"] = meta
    old = before.get("prov") or {}
    ai = {k: v for k, v in (old.get("ai") or {}).items() if k != "job"}   # an AI still stays AI media; the job was another's
    asset["prov"] = {"provider": old.get("provider") or "Your file", "chosen": old.get("chosen") or "upload",
                     "credit": old.get("credit") or "", "license": old.get("license") or "", "text": text,
                     **({"ai": ai} if ai else {}), **(prov_extra or {})}
    return asset


# ----------------------------------------------------------------------------
# A sheet of characters cut into pictures (TASK-052). Pictures found online often hold a whole cast on one sheet.
# The figures are found on a reduced copy (what is not transparent, or not the plain colour around the edge), the
# creator adjusts the boxes, and each box becomes a picture of its own, its plain background optionally cleared.
# ----------------------------------------------------------------------------
SHEET_MAX = 24          # the most pictures one sheet is cut into at a time
SHEET_SIDE = 400        # the reduced copy the figures are found on
SHEET_TOLERANCE = 40    # how far (per channel, 0 to 255) a colour may be from the background's and still be background
SHEET_PLAIN = 0.6       # the share of the edge that must be the background's colour for it to count as plain
SHEET_CLEAR_PIXELS = 2_000_000   # a box larger than this has its background found on a reduced copy


def _edge_colour(rgb) -> tuple:
    """The colour around the edge of a picture (the median of its border pixels) and the share of the border close
    to it (1 = one plain colour all round)."""
    import numpy as np
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]]).astype(np.int16)
    colour = np.median(border, axis=0)
    return colour, float((np.abs(border - colour).max(axis=1) <= SHEET_TOLERANCE).mean())


def _grow_mask(mask, r: int):
    """The mask grown by r pixels (a square around each pixel)."""
    out = mask.copy()
    h, w = mask.shape
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            if dy or dx:
                out[max(dy, 0):h + min(dy, 0), max(dx, 0):w + min(dx, 0)] |= \
                    mask[max(-dy, 0):h + min(-dy, 0), max(-dx, 0):w + min(-dx, 0)]
    return out


def _flood(todo: bytearray, w: int, n: int, start: list[int], seen: bytearray | None = None) -> tuple:
    """Pixels reachable from `start` through `todo` (4 neighbours; a flat picture w wide, n pixels), marked off in
    `todo` and set in `seen`. Returns (count, x0, y0, x1, y1) of what was reached (x1, y1 exclusive)."""
    stack = [k for k in start if todo[k]]
    for k in stack:
        todo[k] = 0
    count, x0, y0, x1, y1 = 0, w, n, -1, -1
    while stack:
        k = stack.pop()
        count += 1
        if seen is not None:
            seen[k] = 1
        x, y = k % w, k // w
        if x < x0: x0 = x
        if x > x1: x1 = x
        if y < y0: y0 = y
        if y > y1: y1 = y
        if x > 0 and todo[k - 1]:
            todo[k - 1] = 0; stack.append(k - 1)
        if x < w - 1 and todo[k + 1]:
            todo[k + 1] = 0; stack.append(k + 1)
        if k >= w and todo[k - w]:
            todo[k - w] = 0; stack.append(k - w)
        if k + w < n and todo[k + w]:
            todo[k + w] = 0; stack.append(k + w)
    return count, x0, y0, x1 + 1, y1 + 1


def _reading_order(boxes: list[list[int]]) -> list[list[int]]:
    """Boxes in reading order: rows from the top (a box whose top is above the middle of a row's first box is in
    that row), each from the left."""
    rows: list[list[list[int]]] = []
    for b in sorted(boxes, key=lambda b: (b[1], b[0])):
        if rows and b[1] < rows[-1][0][1] + rows[-1][0][3] / 2:
            rows[-1].append(b)
        else:
            rows.append([b])
    return [b for row in rows for b in sorted(row, key=lambda b: b[0])]


def _sheet(project: Path, doc: dict | None, source: str) -> tuple[dict, Path]:
    if doc is None:
        raise ValueError("This video has no edit yet; open the editor first")
    a = doc["assets"].get(source or "")
    if not a or a["kind"] != "image":
        raise ValueError("Choose a picture of the edit")
    return a, project / a["file"]


def sheet_boxes(project: Path, source: str) -> dict:
    """Boxes around the separate figures on a sheet of characters (a picture of the edit), for the creator to adjust:
    the shapes that are not transparent or, on an opaque picture, not the plain colour around its edge, with a
    hat or a raised hand a few pixels off kept with its figure and specks left out. Returns {"width", "height",
    "background": "transparent", "plain" or "busy" (no plain colour around the edge: no boxes), "boxes":
    [[x, y, width, height], ...] in the picture's pixels, in reading order}."""
    import numpy as np
    from PIL import Image
    project = Path(project)
    a, path = _sheet(project, load_document(project), source)
    with Image.open(path) as img:
        width, height = img.size
        small = img.convert("RGBA")
    small.thumbnail((SHEET_SIDE, SHEET_SIDE))
    arr = np.asarray(small)
    if (arr[..., 3] < 128).mean() > 0.01:
        mask, background = arr[..., 3] >= 64, "transparent"
    else:
        colour, plain = _edge_colour(arr[..., :3])
        if plain < SHEET_PLAIN:
            return {"width": width, "height": height, "background": "busy", "boxes": []}
        mask, background = np.abs(arr[..., :3].astype(np.int16) - colour).max(axis=2) > SHEET_TOLERANCE, "plain"
    h, w = mask.shape
    reach = max(1, round(min(h, w) / 100))
    grown = _grow_mask(mask, reach)
    todo, n = bytearray(grown.astype(np.uint8).tobytes()), h * w
    regions = []
    for k in np.flatnonzero(grown).tolist():
        if todo[k]:
            regions.append(_flood(todo, w, n, [k]))
    regions = sorted((r for r in regions if r[0] >= max(16, 0.002 * n)), key=lambda r: -r[0])[:SHEET_MAX]
    sx, sy = width / w, height / h
    boxes = []
    for _, x0, y0, x1, y1 in regions:
        x0, y0, x1, y1 = max(0, x0 - reach), max(0, y0 - reach), min(w, x1 + reach), min(h, y1 + reach)
        bx, by = int(x0 * sx), int(y0 * sy)
        boxes.append([bx, by, min(width, math.ceil(x1 * sx)) - bx, min(height, math.ceil(y1 * sy)) - by])
    # (a box inside another, such as a spot within a ring, belongs to it)
    boxes = [b for b in boxes if not any(o is not b and o[0] <= b[0] and o[1] <= b[1] and o[0] + o[2] >= b[0] + b[2]
                                         and o[1] + o[3] >= b[1] + b[3] for o in boxes)]
    return {"width": width, "height": height, "background": background, "boxes": _reading_order(boxes)}


def _clear_edge_colour(piece, colour):
    """A cut-out figure with the plain background around it made transparent: the colour close to the sheet's edge
    colour that reaches the box's edge, so enclosed spots of that colour (the whites of the eyes) stay. The edges
    are soft: alpha rises with the distance from the background colour."""
    import numpy as np
    from PIL import Image
    rgba = np.asarray(piece).copy()
    h, w = rgba.shape[:2]
    dist = np.abs(rgba[..., :3].astype(np.int16) - colour).max(axis=2)
    near = dist <= SHEET_TOLERANCE
    f = max(1, math.ceil(math.sqrt(h * w / SHEET_CLEAR_PIXELS)))
    if f > 1:   # a block is background only if all of it is, so a thin outline still holds the flood back
        ph, pw = -(-h // f) * f, -(-w // f) * f
        padded = np.ones((ph, pw), bool)
        padded[:h, :w] = near
        near_small = padded.reshape(ph // f, f, pw // f, f).all(axis=(1, 3))
    else:
        near_small = near
    sh, sw = near_small.shape
    edge = list(range(sw)) + list(range((sh - 1) * sw, sh * sw)) + list(range(0, sh * sw, sw)) + list(range(sw - 1, sh * sw, sw))
    seen = bytearray(sh * sw)
    _flood(bytearray(near_small.astype(np.uint8).tobytes()), sw, sh * sw, edge, seen)
    outside = np.frombuffer(bytes(seen), np.uint8).reshape(sh, sw).astype(bool)
    if f > 1:
        outside = _grow_mask(outside, 1)
        outside = np.repeat(np.repeat(outside, f, axis=0), f, axis=1)[:h, :w]
    soft = np.clip((dist - SHEET_TOLERANCE / 2) / SHEET_TOLERANCE, 0, 1)
    rgba[..., 3] = np.where(outside, np.round(rgba[..., 3] * soft), rgba[..., 3]).astype(np.uint8)
    return Image.fromarray(rgba, "RGBA")


def sheet_cuts(width: int, height: int, boxes) -> list[tuple[int, int, int, int]]:
    """The boxes drawn on a sheet of `width` × `height` pixels ([x, y, width, height] each), checked and clipped to
    the sheet: (left, top, right, bottom) each, at least 8 pixels a side, at most SHEET_MAX of them."""
    if not isinstance(boxes, list) or not boxes:
        raise ValueError("Draw at least one box around a character")
    if len(boxes) > SHEET_MAX:
        raise ValueError(f"At most {SHEET_MAX} boxes at a time")
    cuts = []
    for k, b in enumerate(boxes, start=1):
        if not isinstance(b, (list, tuple)) or len(b) != 4 \
                or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in b):
            raise ValueError(f"Box {k} is not [x, y, width, height]")
        x0, y0 = max(0, round(b[0])), max(0, round(b[1]))
        x1, y1 = min(width, round(b[0] + b[2])), min(height, round(b[1] + b[3]))
        if x1 - x0 < 8 or y1 - y0 < 8:
            raise ValueError(f"Box {k} is too small or outside the picture")
        cuts.append((x0, y0, x1, y1))
    return cuts


def _sheet_stem(name: str) -> str:
    """The sheet's name without its picture extension, which its pictures are named after."""
    return re.sub(r"\.(png|jpe?g|webp)$", "", name or "", flags=re.I) or "picture"


def _matted_boxes(doc: dict, source: str, model: str) -> set[tuple]:
    """The boxes of a sheet ([x, y, width, height]) already in the edit as pictures cut out of their background
    by `model`: a retry, or the dialog's Confirm again after a failure, skips them rather than paying twice."""
    found = set()
    for a in doc["assets"].values():
        prov = a.get("prov") or {}
        cut, cutout = prov.get("cut") or {}, prov.get("cutout") or {}
        if cut.get("from") == source and cutout.get("model") == model and isinstance(cut.get("box"), list):
            found.add(tuple(cut["box"]))
    return found


def _cut_from(doc: dict, source: str) -> int:
    """How many pictures of the edit were cut from this sheet (the next ones are numbered on from there)."""
    return sum(1 for x in doc["assets"].values() if ((x.get("prov") or {}).get("cut") or {}).get("from") == source)


def cut_sheet(project: Path, source: str, boxes, clear_bg: bool = False) -> tuple[list[str], dict]:
    """Each box ([x, y, width, height] in the picture's pixels) of a sheet of characters becomes a picture of its
    own, named after the sheet and numbered in the boxes' order (on from those cut from it before), that keeps
    the sheet's credit, licence and AI status. With `clear_bg` (an opaque sheet on one plain colour), the
    background around each figure becomes transparent. One new revision; the sheet stays. Returns the new asset
    ids and the saved document."""
    import numpy as np
    from PIL import Image
    project = Path(project)
    if not isinstance(boxes, list) or not boxes:
        raise ValueError("Draw at least one box around a character")
    if len(boxes) > SHEET_MAX:
        raise ValueError(f"At most {SHEET_MAX} boxes at a time")
    with editor_lock(project):
        doc = load_document(project)
        before, path = _sheet(project, doc, source)
        with Image.open(path) as img:
            sheet = img.convert("RGBA")
        cuts = sheet_cuts(*sheet.size, boxes)
        colour = None
        if clear_bg and not _has_alpha(sheet):
            small = sheet.copy()
            small.thumbnail((SHEET_SIDE, SHEET_SIDE))
            colour, plain = _edge_colour(np.asarray(small)[..., :3])
            if plain < SHEET_PLAIN:
                raise ValueError("The picture's background is not one plain colour, so it cannot be cleared: untick "
                                 "it, then use Remove background… on the pictures that need it")
        stem = _sheet_stem(before.get("name") or "picture")
        old_text = (before.get("prov") or {}).get("text") or "Your file"
        dest_dir = project / EDITOR_DIR / "media"
        dest_dir.mkdir(parents=True, exist_ok=True)
        first = 1 + _cut_from(doc, source)
        added: list[str] = []
        written: list[Path] = []
        try:
            for k, (x0, y0, x1, y1) in enumerate(cuts, start=first):
                piece = sheet.crop((x0, y0, x1, y1))
                if colour is not None:
                    piece = _clear_edge_colour(piece, colour)
                aid = new_id()
                dest = dest_dir / f"{aid}.png"
                written.append(dest)
                piece.save(dest, "PNG")
                asset = _picture_record(project, dest, before, f"{stem} · {k}", "", f"{old_text} · cut from {stem}",
                                        {"cut": {"from": source, "box": [x0, y0, x1 - x0, y1 - y0]}})
                asset["meta"] = f"{'Transparent PNG' if asset['alpha'] else 'Image'} · cut from {stem} · {x1 - x0}×{y1 - y0}"
                doc["assets"][aid] = asset
                added.append(aid)
        except Exception:   # (nothing joins the edit, so nothing written is kept)
            for path in written:
                path.unlink(missing_ok=True)
            raise
        doc = save_document(project, doc, None)
    common.log(f"{len(added)} picture{'s' if len(added) != 1 else ''} cut from {stem}")
    return added, doc


def cut_sheet_ai(project: Path, source: str, boxes, job_id: str | None = None, progress=None) -> list[str]:
    """Each box of a sheet of characters cut out of its background by fal.ai's matting model
    (config.AI_REMOVE_BG_MODEL, one request per box at AI_REMOVE_BG_COST, each recorded): for characters on a busy
    background, which clearing a plain colour cannot handle. Each box is cropped, uploaded and matted, and the
    results join the edit in one revision as pictures named after the sheet and numbered, credited like it (an
    AI sheet's pictures stay AI media). When a box fails, the ones matted before it are still added (they were
    paid for) and the failure is raised after, saying which box and what was kept. A box already cut out of this
    sheet by this model, its picture still in the edit, is skipped, so a retry pays only for the rest. Returns the
    new asset ids."""
    from PIL import Image
    project = Path(project)
    doc = load_document(project)
    before, path = _sheet(project, doc, source)
    with Image.open(path) as img:
        sheet = img.convert("RGB")
    cuts = sheet_cuts(*sheet.size, boxes)
    stem, model = _sheet_stem(before.get("name") or "picture"), config.AI_REMOVE_BG_MODEL
    have = _matted_boxes(doc, source, model)
    todo = [(k, c) for k, c in enumerate(cuts, start=1) if (c[0], c[1], c[2] - c[0], c[3] - c[1]) not in have]
    if not todo:
        what = "That box is" if len(cuts) == 1 else f"All {len(cuts)} boxes are"
        raise RuntimeError(f"{what} already cut out with {model} and in Project media; "
                           "move a box, or delete its picture, to cut it out again")
    work = project / "uploads"
    work.mkdir(exist_ok=True)
    made: list[tuple[Path, tuple]] = []
    failed: tuple[int, Exception] | None = None
    added: list[str] = []
    try:
        for k, box in todo:
            if progress:
                progress(f"Removing the background of picture {k} of {len(cuts)}", k, len(cuts))
            try:
                crop = work / f"sheet_{source}_{k}.png"
                sheet.crop(box).save(crop, "PNG")
                url = visuals.fal_picture_url(crop, None, f"{source}-{k}.jpg")
                result = visuals.fal_run(model, {"image_url": url})
                costs.record_cost("fal.ai", "remove_bg", f"background removed from {stem}, picture {k}",
                                  usd=config.AI_REMOVE_BG_COST, project=project, model=model, count=1)
                out = result.get("image") or (result.get("images") or [{}])[0] or {}
                if not out.get("url"):
                    raise RuntimeError(f"{model} answered without a picture ({str(result)[:200]})")
                done = work / f"sheet_{source}_{k}_cut.png"
                common.download(out["url"], done)
                made.append((done, box))
            except Exception as e:   # (what was matted so far is kept below)
                failed = (k, e)
                break
        if made:
            with editor_lock(project):
                doc = load_document(project)
                before, _ = _sheet(project, doc, source)
                old_text = (before.get("prov") or {}).get("text") or "Your file"
                dest_dir = project / EDITOR_DIR / "media"
                dest_dir.mkdir(parents=True, exist_ok=True)
                for n, (done, (x0, y0, x1, y1)) in enumerate(made, start=1 + _cut_from(doc, source)):
                    aid = new_id()
                    dest = dest_dir / f"{aid}.png"
                    shutil.copy2(done, dest)
                    asset = _picture_record(project, dest, before, f"{stem} · {n}", "",
                                            f"{old_text} · cut from {stem} · background removed (fal.ai)",
                                            {"cut": {"from": source, "box": [x0, y0, x1 - x0, y1 - y0]},
                                             "cutout": {"model": model, "from": source, **({"job": job_id} if job_id else {})}})
                    asset["meta"] = f"{'Transparent PNG' if asset['alpha'] else 'Image'} · cut from {stem} · background removed"
                    doc["assets"][aid] = asset
                    added.append(aid)
                save_document(project, doc, None)
    finally:
        for f in work.glob(f"sheet_{source}_*"):
            f.unlink(missing_ok=True)
    if failed:
        k, e = failed
        kept = (f"the {len(added)} before it {'was' if len(added) == 1 else 'were'} added to Project media" if added
                else "nothing was added")
        raise RuntimeError(f"Picture {k} of {len(cuts)} could not be cut out ({type(e).__name__}: {str(e)[:200]}); {kept}") from e
    skipped = len(cuts) - len(todo)
    common.log(f"{len(added)} picture{'s' if len(added) != 1 else ''} cut out of {stem} with {model}"
               + (f" ({skipped} already in Project media)" if skipped else ""))
    return added


def editor_remove_bg(project: Path, source: str, clip: str | None = None, job_id: str | None = None,
                     progress=None, name: str | None = None, meta: str | None = None, crop: bool = False) -> str:
    """Cut a picture of the edit out of its background with fal.ai's matting model (config.AI_REMOVE_BG_MODEL:
    it takes image_url and answers image.url, a PNG with transparency): the picture is uploaded, the result
    downloaded into editor/media/ and added as a new picture that keeps the original's credit (one revision; the
    original stays), called `name` ("<the original's> · cut out" by default) and, with `crop`, cropped to what is
    left of it (crop_to_figure). The spend is recorded. Returns the new asset id."""
    project = Path(project)
    doc = load_document(project)
    if doc is None:
        raise RuntimeError("This video has no edit yet")
    picture = doc["assets"].get(source or "")
    if not picture or picture["kind"] != "image":
        raise RuntimeError("Only a picture of the edit can have its background removed")
    name_, name = name, picture.get("name") or "picture"
    model = config.AI_REMOVE_BG_MODEL
    if progress:
        progress("Uploading the picture", 1, 3)
    url = visuals.fal_picture_url(project / picture["file"], None, f"{source}.jpg")
    if progress:
        progress("Removing the background", 2, 3)
    result = visuals.fal_run(model, {"image_url": url})
    costs.record_cost("fal.ai", "remove_bg", f"background removed from {name}", usd=config.AI_REMOVE_BG_COST,
                      project=project, model=model, count=1)
    out = result.get("image") or (result.get("images") or [{}])[0] or {}
    if not out.get("url"):
        raise RuntimeError(f"{model} answered without a picture ({str(result)[:200]})")
    if progress:
        progress("Saving the cut-out", 3, 3)
    tmp = project / "uploads" / f"cutout_{source}.png"
    tmp.parent.mkdir(exist_ok=True)
    try:
        common.download(out["url"], tmp)
        if crop:
            crop_to_figure(tmp)
        aid, _ = add_picture_from(project, tmp, source, name_ or f"{name} · cut out",
                                  meta or "Transparent PNG · background removed",
                                  f"Background removed · fal.ai · from {name}", clip,
                                  {"cutout": {"model": model, "from": source, **({"job": job_id} if job_id else {})}})
    finally:
        tmp.unlink(missing_ok=True)
    common.log(f"Background removed from {name}; the cut-out joined the edit")
    return aid


# ----------------------------------------------------------------------------
# A character made with AI from a description (TASK-092): drawn alone and whole on a plain background
# (config.AI_CHARACTER_PROMPT is added to the description, then the style), cut out of it with the matting model and
# cropped to the figure, so it stands on any scene like a character the creator uploads. Each take is named and has
# its voice; the webui job can keep it in the library like a drawn character.
# ----------------------------------------------------------------------------
CHARACTER_NAME_MAX = 40
FIGURE_MARGIN = 0.03   # the room kept around a figure cropped out of its picture, as a share of its longer side


def character_prompt(prompt: str, style: str, custom: str = "") -> str:
    """The prompt sent for a character: its description, how a character is framed (AI_CHARACTER_PROMPT), the
    style's guidance, then the usual "no text"."""
    framing = " ".join(str(config.AI_CHARACTER_PROMPT or "").split())
    return generation_prompt(f"{prompt.strip().rstrip('.')}. {framing}" if framing else prompt, style, custom)


def crop_to_figure(path: Path, margin: float = FIGURE_MARGIN) -> bool:
    """Crop a transparent picture (a PNG, in place) to what is not transparent in it, keeping a small margin. A
    picture without transparency, or with nothing left in it, stays as it is. Returns whether it was cropped."""
    from PIL import Image
    with Image.open(path) as im:
        im.load()
        if "A" not in im.getbands() and "transparency" not in im.info:
            return False
        im = im.convert("RGBA")
    box = im.getchannel("A").point(lambda v: 255 if v > 16 else 0).getbbox()
    if not box or box == (0, 0, im.width, im.height):
        return False
    x0, y0, x1, y1 = box
    pad = round(max(x1 - x0, y1 - y0) * margin)
    box = (max(0, x0 - pad), max(0, y0 - pad), min(im.width, x1 + pad), min(im.height, y1 + pad))
    if box == (0, 0, im.width, im.height):
        return False
    im.crop(box).save(path, "PNG")
    return True


def editor_character(project: Path, name: str, prompt: str, style: str, takes: int = 1, voice_id: str = "",
                     job_id: str | None = None, progress=None) -> list[str]:
    """A character made with AI from a description: `takes` pictures of it alone on a plain background
    (editor_generate, kind "character"), each cut out of it (editor_remove_bg, cropped to the figure) and called
    `name`, then "`name` 2"... The pictures on white stay in Project media, so one that did not cut out well can be
    cut again. `voice_id` (as channels.clean_voice keeps it) becomes each cut-out's own voice. progress(stage, n, of).
    Returns the cut-outs' asset ids in order."""
    project = Path(project)
    name = " ".join(str(name or "").split())[:CHARACTER_NAME_MAX]
    if not name:
        raise RuntimeError("Name the character")
    takes = min(max(int(takes), 1), MAX_TAKES)
    if progress:
        progress(f"Drawing {name}", 1, takes + 1)
    stills = editor_generate(project, "character", style, prompt, takes, job_id=job_id, name=name)
    cuts: list[str] = []
    try:
        for n, still in enumerate(stills, start=1):
            if progress:
                progress(f"Cutting {name} out" + (f" (take {n} of {len(stills)})" if len(stills) > 1 else ""),
                         n + 1, len(stills) + 1)
            try:
                cuts.append(editor_remove_bg(project, still, None, job_id, name=name if n == 1 else f"{name} {n}",
                                             meta="Character · made with AI · background removed", crop=True))
            except Exception as e:
                done = f"; {len(cuts)} take{'s were' if len(cuts) != 1 else ' was'} cut out before it" if cuts else ""
                raise RuntimeError(f"{name} was drawn, but {'take ' + str(n) if len(stills) > 1 else 'the picture'} "
                                   f"could not be cut out of its background ({type(e).__name__}: {str(e)[:200]}). "
                                   f"The picture is in Project media as {name} · AI still: Remove background in its "
                                   f"Inspector tries again{done}") from e
    finally:
        if voice_id and cuts:   # (what was cut out speaks in its voice, even when a later take failed)
            with editor_lock(project):
                doc = load_document(project)
                for aid in cuts:
                    doc["assets"][aid]["voice"] = {"id": voice_id, "name": voice.voice_name(voice_id)}
                save_document(project, doc, None)
    common.log(f"{name} made with AI and cut out: {len(cuts)} take{'s' if len(cuts) != 1 else ''} in Project media")
    return cuts


def add_touchup(project: Path, src: Path, source: str, clip: str | None = None, name: str | None = None) -> tuple[str, dict]:
    """A picture of the edit touched up in the browser's brush tool (a PNG drawn over the original): added as a
    new picture that keeps the original's credit, shown by `clip` in the original's place."""
    project = Path(project)
    doc = load_document(project)
    before = (doc or {}).get("assets", {}).get(source or "")
    if not before or before["kind"] != "image":
        raise ValueError("Choose a picture of the edit to touch up")
    shown = " ".join(str(name or "").split())[:120] or f"{before.get('name') or 'picture'} · touched up"
    old_text = (before.get("prov") or {}).get("text") or "Your file"
    return add_picture_from(project, src, source, shown, "Touched up · with the brush", f"{old_text} · touched up", clip,
                            {"touched": source})


# ----------------------------------------------------------------------------
# Publishing an export to YouTube (FR-E38): publish.json beside the export goes through "uploading", then
# "uploaded" or "failed". The video goes in pieces (TASK-144): an upload that broke off is "interrupted" and is
# gone on with from where it was, with the details it was begun with (publish_begun). Only when YouTube no longer
# knows an upload whose last piece was on its way is it "unknown", and no new attempt starts until the creator
# settles it against YouTube Studio (resolve_publish).
# ----------------------------------------------------------------------------
PUBLISH_FILE = "publish.json"
PUBLISH_BLOCKED = {"uploading": "An upload of this export is still running or was interrupted",
                   "unknown": "The last upload's answer never came",
                   "interrupted": "The last upload broke off while its last piece was on its way, and it can no "
                                  "longer be gone on with"}
RECONCILE = ("Check YouTube Studio: if the export is there, enter its link on the Publish screen (Mark as uploaded); "
             "if it is not, choose Not on YouTube and upload again.")
GO_ON_FIRST = ("An upload of this export broke off and may have reached YouTube whole. Go on with the upload first "
               "(it asks YouTube how far it is): other details can be chosen only when that is settled.")


def publish_path(project: Path, export_id: str) -> Path:
    return export_dir(project, export_id) / PUBLISH_FILE


def load_publish(project: Path, export_id: str) -> dict | None:
    path = publish_path(project, export_id)
    return common.load_json(path) if path.exists() else None


def save_publish(project: Path, export_id: str, record: dict) -> dict:
    common.save_json(publish_path(project, export_id), record)
    return record


def publish_begun(project: Path, export_id: str, publish: dict | None = None) -> dict | None:
    """(TASK-144) The upload of this export that broke off and can be gone on with: the attempt is "interrupted",
    or "uploading" still (the app was closed in the middle; the caller knows whether a job runs it), and the
    upload's record is beside the file, begun with the details the attempt kept. Answers with the bytes YouTube
    has (`sent`) of the file's (`size`), when it was begun, and `restart`: whether other details may be chosen
    instead. They may not when the file's last piece was on its way, or when nothing says it was not: the video
    may be there whole, and only going on asks YouTube. None where there is no such upload."""
    from . import youtube
    publish = load_publish(project, export_id) if publish is None else publish
    if not publish or publish.get("status") not in ("interrupted", "uploading") or not isinstance(publish.get("body"), dict):
        return None
    video = export_dir(project, export_id) / "video.mp4"
    kept = youtube.upload_begun(video, publish["body"]) if video.is_file() else None
    if not kept:
        return None
    size = video.stat().st_size
    return {"sent": min(int(kept.get("sent") or 0), size), "size": size, "started": kept.get("started"),
            "restart": publish["status"] == "interrupted" and not kept.get("finishing")}


def publish_blocked(publish: dict | None, begun: dict | None = None) -> str | None:
    """Why no new upload of this export may start: it is on YouTube already, the last attempt is unsettled, or
    (`begun`: publish_begun's answer) an upload broke off that has to be gone on with first."""
    if not publish:
        return None
    status = publish.get("status")
    if status == "uploaded":
        return f"This export is on YouTube already: {publish.get('url') or publish.get('video_id')}"
    if begun:
        return None if begun["restart"] else GO_ON_FIRST
    if status == "interrupted" and not publish.get("finishing"):
        return None   # (it can no longer be gone on with, and none of it can be a video: a new upload may start)
    if status in PUBLISH_BLOCKED:
        return f"{PUBLISH_BLOCKED[status]}. {RECONCILE}"
    return None


# ----------------------------------------------------------------------------
# An edit's own details (TASK-149): its title, description, tags and thumbnail text, kept with the edit as a script
# keeps a scripted video's, and the moment its thumbnail is taken from. Every export of the edit starts its Publish
# screen with them, and an export's thumbnail carries the words.
# ----------------------------------------------------------------------------
DETAILS_FILE = "details.json"          # in the editor's folder
THUMBNAIL_RECORD = "thumbnail.json"    # beside an export's thumbnail.jpg: the words and the moment it was made from
DETAILS_LOCK = threading.Lock()
DESCRIPTION_MAX = 4900


def _details_read(project: Path) -> tuple[dict, bool]:
    """What the edit's details file holds, and whether it could be read (no file is nothing, read)."""
    path = Path(project) / EDITOR_DIR / DETAILS_FILE
    if not path.exists():
        return {}, True
    try:
        data = common.load_json(path)
    except (OSError, ValueError):
        return {}, False
    return (data, True) if isinstance(data, dict) else ({}, False)


def _details_file(project: Path) -> dict:
    return _details_read(project)[0]


def _seconds(value) -> float | None:
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0
    return round(float(value), 2) if ok else None


def edit_details(project: Path) -> dict:
    """What is kept with the edit: "title" and "description" ('' when none is), "added" (the credits and disclosures
    the description was kept with; None when that is not known), "tags" (None: none of its own), "thumbnail_text"
    and "thumbnail_at" (seconds into an export; None: a third of the way in, where an export takes its frame)."""
    data = _details_file(project)
    tags = data.get("tags")
    return {"title": str(data.get("title") or ""), "description": str(data.get("description") or ""),
            "added": data["added"] if isinstance(data.get("added"), str) else None,
            "tags": [str(t) for t in tags] if isinstance(tags, list) and tags else None,
            "thumbnail_text": str(data.get("thumbnail_text") or ""), "thumbnail_at": _seconds(data.get("thumbnail_at"))}


def added_block(project: Path, record: dict) -> str:
    """The lines the app itself puts in an export's description: the credits of its media and its disclosures."""
    snapshot = export_dir(project, record["id"]) / "snapshot.json"
    doc = common.load_json(snapshot) if snapshot.exists() else None
    return _join_sections(_post_sections(doc, record["first"], record["last"], {})) if doc else ""


def with_credits(text: str, old: str | None, new: str) -> str:
    """A kept description on another export's Publish screen: the credits and disclosures it was kept with (`old`)
    give way to that export's own (`new`), before the hashtags when it had none. When the creator changed those
    lines by hand they are no longer found, and the text stays as it was kept."""
    from . import youtube
    if old is None or old == new:
        return text
    if old and old in text:
        return re.sub(r"\n{3,}", "\n\n", text.replace(old, new, 1)).strip()
    if not old and new:
        body, hashtags = youtube.split_hashtags(text)
        return "\n\n".join(part for part in (body, new, hashtags) if part)
    return text


def save_details(project: Path, changes: dict, export_id: str | None = None) -> dict:
    """Keep what `changes` names of the edit's details; the rest stays. "title" (100 characters; '' goes back to the
    video's name), "description" (4,900; '' goes back to the one every export starts with), "tags" (a list, or a
    line with commas; none goes back to the script's), "thumbnail_text" (60; '' for the frame alone) and
    "thumbnail_at" (seconds from the start of an export; None: a third of the way in). A description is kept with
    the credits and disclosures of the export it was written on (`export_id`), so another export shows its own."""
    from . import youtube
    project = Path(project)
    new: dict = {}
    if "title" in changes:
        new["title"] = " ".join(str(changes["title"] or "").split())
        if len(new["title"]) > 100:
            raise ValueError("A title holds at most 100 characters")
    if "description" in changes:
        new["description"] = str(changes["description"] or "").strip()
        if len(new["description"]) > DESCRIPTION_MAX:
            raise ValueError(f"A description holds at most {DESCRIPTION_MAX:,} characters (this one has {len(new['description']):,})")
        record = load_export(project, export_id) if export_id else None
        new["added"] = added_block(project, record) if record and new["description"] else None
    if "tags" in changes:
        tags = changes["tags"]
        tags = tags.split(",") if isinstance(tags, str) else [] if tags is None else tags
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            raise ValueError("Tags are words or short phrases, with commas between them")
        new["tags"] = youtube.trim_tags(list(dict.fromkeys(" ".join(t.split()) for t in tags)))
    if "thumbnail_text" in changes:
        new["thumbnail_text"] = " ".join(str(changes["thumbnail_text"] or "").split())
        if len(new["thumbnail_text"]) > 60:
            raise ValueError("Thumbnail text holds at most 60 characters")
    if "thumbnail_at" in changes:
        at = changes["thumbnail_at"]
        if at is not None and _seconds(at) is None:
            raise ValueError("The thumbnail's moment is a number of seconds from the start of the export")
        new["thumbnail_at"] = _seconds(at)
    with DETAILS_LOCK:
        was, read = _details_read(project)
        path = project / EDITOR_DIR / DETAILS_FILE
        if not read:   # (kept under another name, never written over: a mistake in it may hide what it holds)
            common.log(f"{DETAILS_FILE} could not be read and is kept as {common.set_aside(path).name}")
        kept = dict(was, **new)
        kept = {k: v for k, v in kept.items() if v not in ("", None, []) or (k == "added" and v == "" and kept.get("description"))}
        path.parent.mkdir(parents=True, exist_ok=True)
        common.save_json(path, kept)
    return edit_details(project)


def publish_tags(tags, short: bool) -> list[str]:
    """The tags an upload carries, from the Publish screen's line of them (a list, or words with commas): cleaned,
    none twice, and a Short's own tag."""
    from . import youtube
    tags = tags.split(",") if isinstance(tags, str) else tags
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        raise ValueError("Tags are words or short phrases, with commas between them")
    return youtube.trim_tags(list(dict.fromkeys([" ".join(t.split()) for t in tags] + (["Shorts"] if short else []))))


def thumbnail_made(project: Path, export_id: str) -> dict:
    """What an export's thumbnail was made from: its words and the moment, in seconds from the export's start. No
    words and None: the frame an export takes by itself, a third of the way in."""
    path = export_dir(project, export_id) / THUMBNAIL_RECORD
    try:
        data = common.load_json(path) if path.exists() else {}
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    return {"text": str(data.get("text") or ""), "at": _seconds(data.get("at"))}


def export_seconds(record: dict) -> float:
    """How long a finished export plays: its file's own length, else its frames at the frame rate."""
    for key in ("duration", "seconds"):
        if _seconds(record.get(key)):
            return float(record[key])
    return max(0.0, (record.get("frames") or 0) / config.FPS)


def thumbnail_second(record: dict, at: float | None) -> float:
    """The second of the export a thumbnail's frame is read at: the moment asked for, kept inside the export; a
    third of the way in without one."""
    length = export_seconds(record)
    return round(length / 3 if at is None else min(at, max(0.0, length - 0.2)), 3)


def thumbnail_state(project: Path, record: dict) -> dict:
    """An export's thumbnail beside what the edit asks of one: the words and the moment it was made from, the second
    that is, the export's length, and whether it is out of date, with what changed (as a scripted video's thumbnail
    is marked)."""
    made, kept = thumbnail_made(project, record["id"]), edit_details(project)
    changes = (["Thumbnail text changed"] if made["text"] != kept["thumbnail_text"] else []) \
        + (["The moment it is taken from changed"] if made["at"] != kept["thumbnail_at"] else [])
    return {"text": made["text"], "at": made["at"], "second": thumbnail_second(record, made["at"]),
            "length": round(export_seconds(record), 2), "outdated": bool(changes), "changes": changes}


def export_thumbnail(project: Path, export_id: str) -> Path:
    """Make a finished export's thumbnail from the edit's details: the frame at the kept moment (a third of the way
    in without one) and, over it, the thumbnail text as a scripted video's thumbnail carries its words
    (render.thumbnail_words), 1280 px on its longer side. Without text the frame stays as the export takes one.
    thumbnail.json records what it was made from; the picture is what the Publish screen shows and the upload sets."""
    from . import compose
    project = Path(project)
    record = load_export(project, export_id)
    if not record or record.get("status") != "done":
        raise ValueError("Only a finished export has a thumbnail")
    folder = export_dir(project, export_id)
    video = folder / "video.mp4"
    if not video.is_file():
        raise ValueError("The export's video file is missing")
    kept = edit_details(project)
    text, at = kept["thumbnail_text"], kept["thumbnail_at"]
    new = folder / "thumbnail.new.jpg"
    new.unlink(missing_ok=True)
    # (the export's own pixels are given, so a 1440p or 4K export's frame comes at most THUMBNAIL_SIDE wide: TASK-140)
    compose.thumbnail_frame(video, new, thumbnail_second(record, at), export_pixels(record))
    if not new.is_file():
        raise RuntimeError("No frame could be read from the export for its thumbnail")
    if text:
        from PIL import Image
        with Image.open(new) as frame:
            img = frame.convert("RGB")
        scale = THUMBNAIL_SIDE / max(img.size)
        img = img.resize((max(2, round(img.width * scale)), max(2, round(img.height * scale))))
        render.thumbnail_words(img, text).save(new, "JPEG", quality=90)
    new.replace(folder / "thumbnail.jpg")
    common.save_json(folder / THUMBNAIL_RECORD, {"text": text, "at": at, "made": datetime.now().isoformat(timespec="seconds")})
    return folder / "thumbnail.jpg"


def dress_thumbnail(project: Path, export_id: str) -> bool:
    """After an export: its thumbnail gets the edit's words and moment when the edit keeps some (True then). A
    failure is logged and leaves the export's own frame: the export is finished all the same."""
    kept = edit_details(project)
    if not kept["thumbnail_text"] and kept["thumbnail_at"] is None:
        return False
    try:
        export_thumbnail(project, export_id)
        return True
    except Exception as e:
        common.log(f"The thumbnail stays the export's own frame ({type(e).__name__}: {str(e)[:200]})")
        return False


def newest_thumbnail(project: Path) -> Path | None:
    """The thumbnail of the edit's newest finished export: the picture a video without a rendered thumbnail of its
    own shows on its card (an animation has no other)."""
    folder = exports_dir(Path(project))
    best: tuple[str, Path] | None = None
    for one in folder.iterdir() if folder.is_dir() else []:
        thumb = one / "thumbnail.jpg"
        if not thumb.is_file():
            continue
        try:
            record = common.load_json(one / "export.json")
        except (OSError, ValueError):
            continue
        started = str(record.get("started") or "") if isinstance(record, dict) else ""
        if isinstance(record, dict) and record.get("status") == "done" and (best is None or started > best[0]):
            best = (started, thumb)
    return best[1] if best else None


EXPORT_DESCRIPTION = "description.txt"   # the description Claude wrote for an export (TASK-110), in its folder


def export_said(project: Path, record: dict) -> tuple[list[str], list[str]]:
    """What an export says and what it shows in words, each in order: its captions or the texts its narrations
    were made from (whichever holds more), else the script's narration; and its titles."""
    snapshot = export_dir(project, record["id"]) / "snapshot.json"
    doc = common.load_json(snapshot) if snapshot.exists() else None
    if not doc:
        return [], []
    clips = sorted(clips_between(doc, record["first"], record["last"]), key=lambda c: (c["start"], c["id"]))
    captions = [c["text"] for c in clips if c["track"] == "cap" and str(c.get("text") or "").strip()]
    made = []
    for c in clips:
        asset = doc["assets"].get(c.get("asset")) or {}
        text = str(((asset.get("prov") or {}).get("ai") or {}).get("text") or "") if c["track"] == "nar" else ""
        text = common.without_pauses(text)   # (what is said: a narration's pause marks are not)
        if text.strip() and text not in made:
            made.append(text)
    said = captions if len(" ".join(captions)) >= len(" ".join(made)) else made
    if not said:
        said = [common.without_pauses(s.get("narration")) for s in _script(project).get("scenes") or []]
    titles = list(dict.fromkeys(c["text"] for c in clips if c["track"] == "title" and str(c.get("text") or "").strip()))
    return [s for s in said if s.strip()], titles


def export_description(project: Path, export_id: str) -> str:
    """The description written for an export ('' when none was)."""
    try:
        return (export_dir(project, export_id) / EXPORT_DESCRIPTION).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def describe_export(project: Path, export_id: str) -> str:
    """Claude writes a finished export's YouTube description from what it says and shows (TASK-110). It is kept
    with the export, and the Publish screen starts with it (publish_defaults)."""
    from . import channels, writer
    project = Path(project)
    record = load_export(project, export_id)
    if not record or record.get("status") != "done":
        raise ValueError("Only a finished export can get a description")
    said, titles = export_said(project, record)
    if not said and not titles:
        raise ValueError("This export has no narration, captions or titles to write a description from")
    script, meta = _script(project), common.load_meta(project)
    title = str(edit_details(project)["title"] or script.get("title") or meta.get("topic") or project.name).strip()
    text = writer.write_description(title, said, channels.project_channel(project), titles)
    (export_dir(project, export_id) / EXPORT_DESCRIPTION).write_text(text, encoding="utf-8")
    # (TASK-149) It is the edit's description from now on, as Claude's takes the place of a script's: the next
    # export starts with it too, with its own credits
    snapshot = export_dir(project, export_id) / "snapshot.json"
    sections = _post_sections(common.load_json(snapshot), record["first"], record["last"], {}) if snapshot.exists() else []
    save_details(project, {"description": _described(text, sections)[:DESCRIPTION_MAX]}, export_id)
    return text


def _described(written: str, sections: list[list[str]]) -> str:
    """A description Claude wrote with the app's own lines after it and its hashtags last, where they stay whole."""
    from . import youtube
    body, hashtags = youtube.split_hashtags(written)
    description = _join_sections(([[body]] if body else []) + sections)
    if hashtags:   # (they stay last, and whole)
        description = description[:DESCRIPTION_MAX - len(hashtags) - 2].rstrip() + "\n\n" + hashtags
    return description


def publish_defaults(project: Path, record: dict) -> dict:
    """What the Publish screen starts with. The edit's own details come first (TASK-149): its kept title,
    description (with this export's credits and disclosures in the place of the ones it was kept with) and tags.
    Without them: the title is the script's, else the topic; the description is the one Claude wrote for this export
    when it was asked to, else the script's first paragraph, then the export's credits and disclosures, and the
    hashtags last; the tags are the script's. Then the format and whether the disclosure is locked on (the export
    uses AI media)."""
    from . import channels, youtube
    script = _script(project)
    meta = common.load_meta(project)
    kept = edit_details(project)
    snapshot = export_dir(project, record["id"]) / "snapshot.json"
    doc = common.load_json(snapshot) if snapshot.exists() else None
    written = export_description(project, record["id"])
    if kept["description"]:
        added = _join_sections(_post_sections(doc, record["first"], record["last"], {})) if doc else ""
        description = with_credits(kept["description"], kept["added"], added)
    else:
        description = _described(written, _post_sections(doc, record["first"], record["last"], {} if written else script) if doc else [])
    short = record.get("layout") == "9:16"
    title = youtube.clean_text(str(kept["title"] or script.get("title") or meta.get("topic") or project.name)).strip()
    tags = youtube.trim_tags(list(script.get("tags") or [] if kept["tags"] is None else kept["tags"]) + (["Shorts"] if short else []))
    return {"title": title[:100], "description": description[:4900], "written": bool(written), "tags": tags,
            "format": "YouTube Short" if short else "YouTube video", "synthetic_locked": bool(record.get("uses_ai")),
            "kids": channels.made_for_kids(project)}   # (YouTube's "made for kids" starts ticked under 13)


def publish_body(project: Path, record: dict, meta: dict) -> dict:
    """What YouTube is given with an export published with `meta`: its snippet and its status."""
    from . import channels, youtube
    language = channels.video_language(project)
    snippet = {"title": youtube.clean_text(str(meta.get("title") or record["name"]))[:100],
               "description": youtube.clean_text(str(meta.get("description") or ""))[:4900],
               "tags": youtube.trim_tags(list(meta.get("tags") or [])),
               "categoryId": str(meta.get("category") or channels.project_channel(project).get("category") or "28"),
               "defaultLanguage": language, "defaultAudioLanguage": language}
    status = {"privacyStatus": str(meta.get("privacy") or "private"), "selfDeclaredMadeForKids": bool(meta.get("kids")),
              "containsSyntheticMedia": bool(meta.get("synthetic")) or bool(record.get("uses_ai"))}   # AI media is always disclosed
    if meta.get("publish_at"):
        status.update(privacyStatus="private", publishAt=meta["publish_at"])   # YouTube schedules only private uploads
    return {"snippet": snippet, "status": status}


def publish(project: Path, export_id: str, meta: dict | None, progress=None) -> dict:
    """Upload a finished export to YouTube through the saved sign-in with `meta` (title, description, tags,
    privacy, publish_at, synthetic, channel), writing publish.json at every step: "uploading", then "uploaded"
    with the id and URL, "failed", "interrupted" when the upload broke off and can be gone on with (TASK-144), or
    "unknown" when the answer never came. `meta` None goes on with the upload that broke off, with the details it
    was begun with, and so do the same details again. `progress` is told how far the upload is (as
    youtube.upload_file tells it). Then the export's thumbnail frame and captions. Raises when the export is not
    finished, is on YouTube already or has an unsettled attempt."""
    from . import channels, youtube
    project = Path(project)
    record = load_export(project, export_id)
    if not record or record.get("status") != "done":
        raise ValueError("Only a finished export can be published")
    before = load_publish(project, export_id)
    begun = publish_begun(project, export_id, before)
    if meta is None and not begun:
        raise ValueError("This export has no upload to go on with. Upload it from its Publish screen.")
    body = before["body"] if meta is None else publish_body(project, record, meta)
    goes_on = bool(begun) and body == before["body"]
    blocked = None if goes_on else publish_blocked(before, begun)
    if blocked:
        raise ValueError(blocked)
    folder = export_dir(project, export_id)
    video = folder / "video.mp4"
    if not video.is_file():
        raise ValueError("The export's video file is missing")
    short = record.get("layout") == "9:16"
    size = video.stat().st_size
    now = lambda: datetime.now().isoformat(timespec="seconds")   # noqa: E731
    if goes_on:
        pub = dict(before, status="uploading", finished=None, error=None, resumed=now())
    else:   # ("body": what YouTube is given, kept until the video is there, so an upload that broke off goes on as it began)
        pub = {"status": "uploading", "export": export_id, "rev": record.get("rev"), "title": body["snippet"]["title"],
               "privacy": str(meta.get("privacy") or "private"), "publish_at": meta.get("publish_at") or None,
               "synthetic": body["status"]["containsSyntheticMedia"],
               "format": "YouTube Short" if short else "YouTube video", "channel": meta.get("channel") or None,
               "bytes": size, "body": body,
               "started": now(), "finished": None, "video_id": None, "url": None, "error": None}
    save_publish(project, export_id, pub)
    try:
        yt = youtube.get_youtube(interactive=False)
        common.log(f"Uploading {record['name']} to YouTube as {pub['privacy']}"
                   + (f", public at {pub['publish_at']}" if pub.get("publish_at") else ""))
        video_id = youtube.upload_file(yt, video, body, progress)
    except youtube.UploadUncertain as e:
        pub.update(status="unknown", finished=now(), error=str(e)[:300])
        save_publish(project, export_id, pub)
        raise RuntimeError(f"{e}. {RECONCILE}") from e
    except Exception as e:
        kept = youtube.upload_begun(video, body)   # (what YouTube was sent stays there: the upload can be gone on with)
        pub.update(status="interrupted" if kept else "failed", finished=now(), error=(str(e) or type(e).__name__)[:300])
        if kept:
            pub.update(sent=min(int(kept.get("sent") or 0), size), finishing=bool(kept.get("finishing")))
        save_publish(project, export_id, pub)
        raise
    url = f"https://youtube.com/shorts/{video_id}" if short else f"https://youtu.be/{video_id}"
    pub.update(status="uploaded", finished=now(), uploaded_at=now(), video_id=video_id, url=url)
    for key in ("body", "sent", "finishing"):
        pub.pop(key, None)
    save_publish(project, export_id, pub)
    common.log(f"Uploaded: {url}")
    _publish_extras(yt, video_id, folder, channels.video_language(project))
    return pub


def _publish_extras(yt, video_id: str, folder: Path, language: str) -> None:
    """The export's thumbnail frame and its captions, after the upload; neither failure undoes the upload."""
    from googleapiclient.http import MediaFileUpload
    from . import channels
    thumb = folder / "thumbnail.jpg"
    if thumb.exists():
        try:
            yt.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(str(thumb), mimetype="image/jpeg")).execute()
            common.log("Thumbnail set")
        except Exception as e:   # custom thumbnails need a verified channel
            common.log(f"Thumbnail not set ({e}). Verify your channel at youtube.com/verify")
    srt = folder / "captions.srt"
    if srt.exists() and srt.read_text(encoding="utf-8").strip():
        try:
            yt.captions().insert(part="snippet", body={"snippet": {"videoId": video_id, "language": language,
                                 "name": channels.LANGUAGES.get(language, language), "isDraft": False}},
                                 media_body=MediaFileUpload(str(srt), mimetype="application/octet-stream")).execute()
            common.log("Captions uploaded")
        except Exception as e:
            common.log(f"Captions not uploaded ({e})")


def resolve_publish(project: Path, export_id: str, url: str | None) -> dict:
    """Settle an attempt whose answer never came, after a look at YouTube Studio: with the video's link it is
    uploaded (the id taken from the link); without one it is marked failed, so a new attempt may start."""
    from . import youtube
    project = Path(project)
    pub = load_publish(project, export_id)
    if not pub or pub.get("status") not in PUBLISH_BLOCKED:
        raise ValueError("This export has no upload waiting to be settled")
    now = datetime.now().isoformat(timespec="seconds")
    if url and url.strip():
        video_id = youtube.video_id_from(url)
        if not video_id:
            raise ValueError("That does not look like a YouTube link (youtu.be/ID, youtube.com/watch?v=ID or youtube.com/shorts/ID)")
        short = pub.get("format") == "YouTube Short"
        pub.update(status="uploaded", video_id=video_id, finished=now, uploaded_at=now, resolved=True, error=None,
                   url=f"https://youtube.com/shorts/{video_id}" if short else f"https://youtu.be/{video_id}")
        for key in ("body", "sent", "finishing"):
            pub.pop(key, None)
        youtube.forget_upload(export_dir(project, export_id) / "video.mp4")   # (nothing of it is gone on with now)
        common.log(f"Upload of {export_id} marked as on YouTube: {pub['url']}")
    else:
        pub.update(status="failed", finished=now, resolved=True,
                   error=f"{pub.get('error') or 'The answer never came'} (marked as not on YouTube)")
        common.log(f"Upload of {export_id} marked as not on YouTube; it can be tried again")
    return save_publish(project, export_id, pub)
