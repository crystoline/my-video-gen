"""3D scenes made with Blender on this computer (docs/SCENES_3D_PLAN.md).

Blender is an optional local program, like FFmpeg: it is looked for, asked for its version, and a job that needs it
says what to install when it is missing. Nothing here is a line of pipeline.settings_problems(): a missing Blender
never refuses a Settings save or stops the command line.
"""

from __future__ import annotations

import functools
import hashlib
import json
import math
import os
import platform
import queue
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from pathlib import Path
from typing import Annotated, Literal

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from . import common, compose, config, costs, editor, render, visuals


BLENDER_MIN = (4, 2)        # the first Blender with the renderer the builder uses (EEVEE Next)
BLENDER_FLAGS = ["--background", "--factory-startup", "--offline-mode", "-noaudio", "--python-exit-code", "1"]
BLENDER_SCRIPTS = Path(__file__).resolve().parent / "blender"   # the scripts that run inside Blender
MAC_APP = "Contents/MacOS/Blender"   # where the program is inside Blender.app
WSL_DRIVES = Path("/mnt")   # where WSL shows Windows' drives (/mnt/c), unless its wsl.conf says otherwise
_versions: dict = {}        # (path, modified, size) -> what `blender --version` answered


def intel_mac() -> bool:
    return sys.platform == "darwin" and platform.machine() == "x86_64"


def in_wsl() -> bool:
    """Whether the app runs in WSL: Linux inside Windows, where Windows' own programs can be started too."""
    return sys.platform == "linux" and ("microsoft" in platform.release().lower() or bool(os.environ.get("WSL_DISTRO_NAME")))


def blender_places() -> list[Path]:
    """Where Blender usually is on this kind of computer, the likeliest first. In WSL: a Linux Blender first, then
    Windows' own in its Program Files (TASK-129), the newest version's folder first."""
    if sys.platform == "darwin":
        return [Path("/Applications/Blender.app") / MAC_APP, Path.home() / "Applications/Blender.app" / MAC_APP]
    if os.name == "nt":
        found = []
        for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramW6432")):
            if base:   # (the newest version's folder first)
                found += sorted(Path(base).glob("Blender Foundation/Blender*/blender.exe"), reverse=True)
        return list(dict.fromkeys(found))
    places = [Path(p) for p in ("/usr/bin/blender", "/usr/local/bin/blender", "/snap/bin/blender", "/opt/blender/blender")]
    if in_wsl():
        places += sorted((WSL_DRIVES / "c/Program Files/Blender Foundation").glob("Blender*/blender.exe"), reverse=True)
    return places


def blender_program(value: str) -> Path | None:
    """The program a typed path means (a Mac's Blender.app stands for the Blender inside it), or None when there is
    no file there."""
    drive = re.match(r"([A-Za-z]):[\\/](.*)", value.strip()) if in_wsl() else None
    if drive:   # (a path as Windows writes it, copied from its Explorer: C:\Program Files\... is /mnt/c/Program Files/...)
        value = str(WSL_DRIVES / drive.group(1).lower() / drive.group(2).replace("\\", "/"))
    path = Path(value).expanduser()
    if path.is_dir() and (path / MAC_APP).is_file():
        path = path / MAC_APP
    return path if path.is_file() else None


def find_blender(setting: str | None = None) -> Path | None:
    """Blender's program: where BLENDER_PATH says and nowhere else when it is set (`setting` stands in for it), else
    `blender` on the PATH, else the usual places."""
    setting = config.BLENDER_PATH if setting is None else setting
    if setting:
        return blender_program(setting)
    on_path = shutil.which("blender")
    return Path(on_path) if on_path else next((p for p in blender_places() if p.is_file()), None)


def blender_version(path: Path, refresh: bool = False) -> tuple[tuple[int, ...] | None, str]:
    """What the program at `path` says it is: ((4, 5, 18), "Blender 4.5.18 LTS"), or (None, why not). Asked once per
    file, until the file changes or `refresh`."""
    try:
        stat = path.stat()
    except OSError as e:
        return None, str(e)
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    if refresh or key not in _versions:
        try:
            out = subprocess.run([str(path), "--version"], capture_output=True, text=True, timeout=30)
            said = (out.stdout or out.stderr).strip().splitlines()
            m = re.match(r"Blender (\d+)\.(\d+)(?:\.(\d+))?", said[0]) if said else None
            _versions[key] = ((tuple(int(g) for g in m.groups() if g is not None), said[0].strip()) if m
                              else (None, (said[0][:120] if said else "it printed nothing")))
        except (OSError, subprocess.SubprocessError) as e:
            _versions[key] = (None, f"{type(e).__name__}: {str(e)[:120]}")
    return _versions[key]


def blender_status(refresh: bool = False) -> dict:
    """Whether 3D scenes can be made here: {"on" (SCENES_3D), "found", "path", "version" ("4.5.18", "" when unread),
    "name" (as Blender says it), "ready", "problem" (one sentence, "" when ready), "steps" (what to do about it)}."""
    newest = "4.5 LTS, the last one for Intel Macs" if intel_mac() else "the newest one"
    install = [f"Install Blender {BLENDER_MIN[0]}.{BLENDER_MIN[1]} or later ({newest}) from "
               f"https://www.blender.org/download/{'lts/4-5/' if intel_mac() else ''}",
               "If it is installed somewhere unusual, say where in Settings → 3D scenes (BLENDER_PATH in .env)."]
    if in_wsl():   # (TASK-129)
        install.insert(1, "The app runs in WSL here: Blender for Windows is enough. Installed in Windows, it is found "
                          "in C:\\Program Files\\Blender Foundation; elsewhere, give the path of its blender.exe, as "
                          "Windows writes it or as WSL does.")
    status = {"on": config.SCENES_3D, "found": False, "path": "", "version": "", "name": "", "ready": False,
              "problem": "", "steps": install}
    path = find_blender()
    if not path:
        status["problem"] = (f"BLENDER_PATH points to {config.BLENDER_PATH}, which is not a program on this computer: "
                             "correct it in Settings → 3D scenes, or empty it to look in the usual places"
                             if config.BLENDER_PATH else
                             f"Blender was not found on this computer: install Blender {BLENDER_MIN[0]}.{BLENDER_MIN[1]} "
                             "or later (4.5 LTS on an Intel Mac), or say where it is in Settings → 3D scenes")
        return status
    version, name = blender_version(path, refresh)
    status.update(found=True, path=str(path))
    if version is None:
        status["problem"] = f"{path} did not answer as Blender ({name}): say where Blender is in Settings → 3D scenes"
    elif version[:2] < BLENDER_MIN:
        status.update(version=".".join(map(str, version)), name=name)
        status["problem"] = (f"{name} at {path} is too old: 3D scenes need Blender {BLENDER_MIN[0]}.{BLENDER_MIN[1]} "
                             "or later (4.5 LTS on an Intel Mac)")
    else:
        status.update(version=".".join(map(str, version)), name=name, ready=True, steps=[])
    return status


@functools.lru_cache(maxsize=512)
def _wslpath(folder: str) -> str:
    """WSL's own answer to where a folder of its is for Windows (wslpath -w)."""
    out = subprocess.run(["wslpath", "-w", folder], capture_output=True, text=True, timeout=30)
    if out.returncode != 0 or not out.stdout.strip():
        raise RuntimeError(f"WSL could not say where {folder} is for Windows (wslpath -w): "
                           f"{(out.stderr or out.stdout).strip()[:200] or 'it printed nothing'}")
    return out.stdout.strip()


def windows_path(path) -> str:
    """A path of WSL as a Windows program reads it: C:\\... on one of Windows' drives, \\\\wsl.localhost\\<distro>\\...
    for WSL's own files. wslpath refuses a file that is not there yet (a frame to render), so the nearest folder
    that is there is asked for, and the rest is added."""
    p, rest = Path(path), []
    while not p.exists() and p != p.parent:
        rest.insert(0, p.name)
        p = p.parent
    return "\\".join([_wslpath(str(p)).rstrip("\\"), *rest])


def for_blender(value):
    """`value` as the Blender in use reads it: a path, or a job with paths in it. It is the same everywhere but in
    WSL with Windows' own Blender (TASK-129), a Windows program that cannot read a Linux path: there every path
    goes in Windows' form, and Blender reads and writes WSL's files through \\\\wsl.localhost."""
    program = find_blender() if in_wsl() else None
    if not (program and program.suffix.lower() == ".exe"):
        return value

    def turn(v):
        if isinstance(v, dict):
            return {k: turn(x) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [turn(x) for x in v]
        # (a text is a path when it is a file in a folder that is there: no name, colour or clip starts like one)
        if isinstance(v, Path) or (isinstance(v, str) and v.startswith("/") and len(Path(v).parts) > 2 and Path(v).parent.is_dir()):
            return windows_path(v)
        return v
    return turn(value)


class Stopped(RuntimeError):
    """A run of Blender that the creator stopped; what it had finished is kept."""


def keep_awake(pid: int) -> None:
    """While the program `pid` runs, a Mac and its display stay awake (macOS's caffeinate, which ends with it).
    Asleep, a render stops; with only the display asleep, the same draft took 177 s instead of 34 s on the
    creator's Mac (TASK-119), so the time a card says would not hold."""
    # (Windows' own Blender keeps Windows awake itself: build_scene.py asks for that when it starts there, TASK-129)
    # shortcut: macOS and Windows only; a Linux desktop may still sleep in a long render (systemd-inhibit) when one is used
    if sys.platform == "darwin" and shutil.which("caffeinate"):
        subprocess.Popen(["caffeinate", "-d", "-i", "-w", str(pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def run_blender(script: str, args: list, timeout: float | None = 120, on_line=None, stop: threading.Event | None = None,
                stall: float | None = None) -> str:
    """Run one of the app's own scripts (videogen/blender/) inside Blender, without its window and without the
    creator's Blender set-up (add-ons, start-up file); the end of what it printed comes back. `on_line` gets each
    line as it is printed (a render's progress). Blender is ended, and this raises, when `stop` is set (Stopped),
    when it prints nothing for `stall` seconds, or when the whole run takes longer than `timeout` seconds; it also
    raises RuntimeError with the reason when Blender is not ready or fails."""
    status = blender_status()
    if not status["ready"]:
        raise RuntimeError(status["problem"])
    cmd = [status["path"], *BLENDER_FLAGS, "--python", str(for_blender(BLENDER_SCRIPTS / script)), "--",
           *[str(for_blender(a)) for a in args]]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    keep_awake(proc.pid)
    lines: queue.Queue = queue.Queue()

    def read() -> None:
        for line in proc.stdout:
            lines.put(line)
        lines.put(None)

    def end() -> None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

    threading.Thread(target=read, daemon=True, name="blender-output").start()
    kept: deque = deque(maxlen=400)
    began = quiet_since = time.monotonic()
    while True:
        if stop is not None and stop.is_set():
            end()
            raise Stopped("Stopped: Blender was ended, and what it had finished is kept")
        try:
            line = lines.get(timeout=0.25)
        except queue.Empty:
            now = time.monotonic()
            if stall and now - quiet_since > stall:
                end()
                raise RuntimeError(f"Blender printed nothing for {stall / 60:g} minutes and was ended (the limit is "
                                   "SCENE3D_STALL in Settings → 3D scenes); what it had finished is kept") from None
            if timeout and now - began > timeout:
                end()
                raise RuntimeError(f"Blender did not finish {script} in {timeout:g} seconds and was ended") from None
            continue
        if line is None:
            break
        quiet_since = time.monotonic()
        kept.append(line.rstrip())
        if on_line:
            on_line(kept[-1])
    if proc.wait() != 0:
        raise RuntimeError(f"Blender failed in {script}: " + "\n".join(kept)[-1500:].strip())
    return "\n".join(kept)


def blender_test_frame(folder: Path) -> dict:
    """One small frame rendered by Blender, the check that it can render here at all (python pipeline.py --smoke):
    {"file", "renderer" (the graphics card or processor it rendered on, as Blender names it)}."""
    out = Path(folder) / "blender-test.png"
    said = run_blender("test_frame.py", [out])
    if not out.is_file() or out.stat().st_size == 0:
        raise RuntimeError(f"Blender ran but wrote no picture ({said[-300:].strip()})")
    m = re.search(r"^MVG renderer: (.*)$", said, re.M)
    return {"file": out, "renderer": m.group(1).strip() if m else ""}


# ----------------------------------------------------------------------------
# The shot's data (TASK-116). A shot is written as data, by the Assistant or a storyboard: a set, a cast standing on
# marks, a camera as a framing, and acts. It is checked here before anything is built or rendered, and refused
# with where the mistake is.
# ----------------------------------------------------------------------------
ACROSS = ("far_left", "left", "centre", "right", "far_right")   # marks across the stage, as the camera sees them
OFF = ("off_left", "off_right")                                  # outside the frame, for entrances and exits
DEPTHS = ("front", "middle", "back")
KITS = ("park", "beach", "snow", "room", "plain", "forest", "desert", "street", "space", "none",   # (new ones at the end: a seed's layout is by a kit's place here)
        "city", "school", "classroom", "playground", "space_station", "farm", "bedroom")
NO_PLACE = "none"   # the kit of a shot that is a layer (TASK-126): its cast and its items on nothing, over the edit's own background
ITEMS = ("tree", "bush", "rock", "cloud", "house", "fence", "bench", "lamp",
         "cactus", "flowers", "table", "chair", "sign", "car", "mountain",
         "building", "traffic_light", "bus_stop", "desk", "blackboard", "bookshelf", "globe", "slide", "swing", "seesaw",
         "sandbox", "barn", "hay", "bed", "sofa", "toybox", "plant", "console", "crate", "rocket")
TIMES = ("day", "sunset", "night")
THINGS = ("ball", "balloon", "flower", "flag", "cup")   # small things a character holds in a hand (TASK-122)
HANDS = ("left", "right")
LOOKS = ("soft", "toon")   # toon: every surface in two flat tones of its colour, with a dark line around each shape
# The soft look's finish (docs/HIDEF_PLAN.md, TASK-142): how its light, its surfaces and its bright parts are made.
# "classic" is the look as it was, and what every shot has until the creator chooses another in Settings
# (SCENE3D_FINISH); the others were settled on the same three shots rendered each way. A finish is what the builder
# is given (build_scene.py: soften, surfaces): the renderer's own settings by their names, and the builder's own for
# surfaces. The toon look has no finish.
#   SOFT_LIGHT   a wider sun (softer shadow edges), its shadows drawn anew for each pass (no speckle in them), a
#                little less sun and more of the sky's light, and light that surfaces pass on to one another
#   SURFACES     cloth, fur, hair, ground and walls with fine bumps and faint patches; skin smooth, with light a
#                little way into it
#   "deep"       and the renderer's gentler way with bright colours: deeper colour, a glowing sun or lamp paler
SOFT_LIGHT = {"eevee": {"fast_gi_method": "GLOBAL_ILLUMINATION"},
              "sun": {"angle": 14, "use_shadow_jitter": True, "shadow_jitter_overblur": 50.0},
              "light": {"sun": 0.92, "fill": 1.2}}
SURFACES = {"bump": 0.5, "fine": 140.0, "coarse": 40.0, "vary": 0.03, "wide": 3.0, "glint": 0.3, "sheen": 0.25, "skin": 0.3}
FINISHES: dict = {
    "classic": {},
    "soft": SOFT_LIGHT,
    "rich": SOFT_LIGHT | {"surface": SURFACES},
    "deep": SOFT_LIGHT | {"surface": SURFACES, "view": {"view_transform": "Khronos PBR Neutral", "exposure": 0.3}},
}
FINISH_NAMES = {"classic": "Classic (as it was)", "soft": "Soft light", "rich": "Soft light and surfaces",
                "deep": "Soft light, surfaces and deeper colour"}
LEVELS = ("standard", "high")   # a final render's level (SCENE3D_LEVEL)
# The passes over each frame of a High final (a standard one has SCENE3D_SAMPLES). Measured for TASK-142 on three
# shots at 1920x1080: 32 passes take 1.7 times the time of 16 and leave a third less grain; 48 take 2.3 times for
# half. And a frame's time is that of its passes and of about PASS_BASE more (1.8, 3.1, 4.2 and 5.4 s at 16, 32, 48
# and 64 passes: what does not grow with the passes is worth about eight of them).
HIGH_SAMPLES = 32
PASS_BASE = 8
FRAMINGS = ("far", "wide", "medium", "close")   # far: the place, with those it frames small in it (TASK-137)
ANGLES = ("front", "left", "right", "high", "low")
MOVES = ("none", "push_in", "pull_back", "pan_left", "pan_right", "follow", "orbit_left", "orbit_right", "crane_up", "crane_down",
         "fly_in", "fly_out")
FOCUSES = ("deep", "shallow")   # shallow: what the camera frames is sharp, what is behind and in front of it is soft
FACINGS = ("camera", "left", "right", "away")
NO_FEELING = ("none", "neutral")
MAX_CAST, MIN_SECONDS, MAX_SECONDS, MAX_ACTS, MAX_ITEMS = 6, 1.0, 20.0, 24, 40
SAMPLE_MODEL = "robot"       # the built-in sample character's id
ASSETS = BLENDER_SCRIPTS / "assets"
COLOUR = r"^#[0-9a-fA-F]{6}$"
ITEM_TALL = (0.1, 8.0)       # how tall a 3D model may stand in a set, in units (a grown character is 2)
MODEL_BEHIND = (0.45, 3.0)   # a model in a set stands this far behind its mark past its own half depth, and no further than this


def check_mark(value, off: bool) -> list[str]:
    """A mark as [across, depth], or ValueError saying what a mark is."""
    across = ACROSS + (OFF if off else ())
    if not (isinstance(value, (list, tuple)) and len(value) == 2 and value[0] in across and value[1] in DEPTHS):
        raise ValueError(f'a place is [across, depth], e.g. ["left", "front"]: across is one of {", ".join(across)}; '
                         f"depth is one of {', '.join(DEPTHS)}")
    return [value[0], value[1]]


class _Part(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Item(_Part):
    kind: Literal[ITEMS] | None = None
    model: str | None = Field(None, min_length=1, max_length=40)           # a 3D model of the edit, in place of a kind (TASK-139)
    at: list
    size: float | None = Field(None, ge=ITEM_TALL[0], le=ITEM_TALL[1])    # how tall a model stands, in units (none: as it is cast)
    turn: float | None = Field(None, ge=-360, le=360)                      # degrees a model is turned (0: its front to the camera)

    @model_validator(mode="after")
    def _one(self):
        if (self.kind is None) == (self.model is None):
            raise ValueError("an item is a kind (one of the list) or a model (a 3D model's id), one of the two")
        if self.kind is not None and (self.size is not None or self.turn is not None):
            raise ValueError("size and turn are for an item that is a model; a kind has its own size")
        return self

    @field_validator("at")
    @classmethod
    def _at(cls, v):
        return check_mark(v, off=False)


class Stage(_Part):
    kit: Literal[KITS] = "park"
    seed: int = Field(0, ge=0, le=9999)
    items: list[Item] = Field(default_factory=list, max_length=MAX_ITEMS)
    ground: str | None = Field(None, pattern=COLOUR)
    sky: str | None = Field(None, pattern=COLOUR)
    time: Literal[TIMES] | None = None                       # (none: day)
    backdrop: str | None = Field(None, max_length=40)        # a picture of the edit that stands behind the stage


class Holds(_Part):
    thing: Literal[THINGS]
    hand: Literal[HANDS] = "right"
    colour: str | None = Field(None, pattern=COLOUR)


class Member(_Part):
    name: str = Field(min_length=1, max_length=40)
    model: str = Field(min_length=1, max_length=40)
    colour: str | None = Field(None, pattern=COLOUR)
    at: list
    faces: str = "camera"
    holds: Holds | None = None

    @field_validator("at")
    @classmethod
    def _at(cls, v):
        return check_mark(v, off=True)


class Camera(_Part):
    frame: Literal[FRAMINGS] = "wide"
    on: list[str] = Field(default_factory=list, max_length=MAX_CAST)
    angle: Literal[ANGLES] = "front"
    move: Literal[MOVES] = "none"
    focus: Literal[FOCUSES] = "deep"


class Act(_Part):
    who: str
    at: float = Field(0, ge=0, le=MAX_SECONDS)
    clip: str | None = None
    to: list | None = None
    faces: str | None = None
    feels: str | None = None
    for_: float | None = Field(None, alias="for", gt=0, le=MAX_SECONDS)

    @field_validator("to")
    @classmethod
    def _to(cls, v):
        return None if v is None else check_mark(v, off=True)


class Shot(_Part):
    name: str = Field("", max_length=80)
    stage: Stage = Field(default_factory=Stage)
    cast: list[Member] = Field(default_factory=list, max_length=MAX_CAST)
    seconds: float = Field(5, ge=MIN_SECONDS, le=MAX_SECONDS)
    camera: Camera = Field(default_factory=Camera)
    acts: list[Act] = Field(default_factory=list, max_length=MAX_ACTS)
    look: Literal[LOOKS] = "soft"


def _unset(data):
    """The data without what a tool call sends for "nothing here" ("" and null anywhere, an empty place, a length
    of 0), so the defaults apply."""
    if isinstance(data, dict):
        return {k: _unset(v) for k, v in data.items()
                if v is not None and v != "" and not (k in ("to", "for") and v in ([], 0))
                and not (k == "holds" and isinstance(v, dict) and not _unset(v))}
    return [_unset(v) for v in data] if isinstance(data, list) else data


# How a clip plays when an act does not say for how long, guessed from its name: over and over (a walk, a dance),
# once and then held (sitting down stays sat), or once and then back to standing about
LOOPING = ("idle", "walk", "run", "jog", "danc", "fly", "swim", "talk", "crawl", "breath", "loop", "skip", "march", "sneak", "tiptoe")
HOLDING = ("sit", "death", "die", "dead", "sleep", "lie", "lying", "fall", "kneel", "crouch", "squat")
ROLES = {"idle": ("idle", "breath", "stand"), "walk": ("walk",), "run": ("run", "jog", "sprint"), "talk": ("talk", "speak"),
         "sit": ("sit",), "stand": ("standing", "standup", "stand_up", "stand up", "getup", "get_up", "get up", "rise")}


def clip_kind(name: str) -> str:
    low = name.lower()
    if "idle" in low or "loop" in low:   # ("SittingIdle" is sat in, over and over: it does not sit down)
        return "loop"
    if any(w in low for w in HOLDING) and not any(w in low for w in ROLES["stand"]):   # ("Sit_Chair_StandUp" gets up: it does not stay sat)
        return "hold"
    return "loop" if any(w in low for w in LOOPING) else "once"


def _flat(name: str) -> str:
    """A clip's name as its letters and digits only ("Sit_Chair_Down" is "sitchairdown")."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


def model_details(inspected: dict, file: Path, name: str = "") -> dict:
    """A model as a shot needs it, from what Blender read in it (videogen/blender/inspect_model.py): its clips by
    name with their seconds and how each plays, its expressions, its box, and the guesses a creator may change (its
    height on the stage; which clips are its idle, walk, run and talk; the material a cast's colour tints)."""
    clips = {c["name"]: {"seconds": float(c["seconds"]), "plays": clip_kind(c["name"])}
             | ({"pace": float(c["pace"])} if c.get("pace") else {})
             | ({"face": {k: float(v) for k, v in c["face"].items()}} if isinstance(c.get("face"), dict) and c["face"] else {})   # (what it does to the face itself: TASK-138)
             for c in inspected.get("clips") or []}
    # A posture (TASK-138): a clip that gets into a pose which a clip of its own then goes on in ("Kneel" and
    # "KneelIdle", "Sit_Chair_Down" and "Sit_Chair_Idle") is held, and says so ("then"); the clip that gets up from a
    # held pose is the one named after it ("KneelGetUp", "Sit_Chair_StandUp": "up")
    flat = {c: _flat(c) for c in clips}
    for c, d in clips.items():
        stems = [flat[c]] + [flat[c][:-len(end)] for end in ("down", "start") if flat[c].endswith(end) and len(flat[c]) > len(end) + 2]
        then = next((o for o in clips if o != c and flat[o] in [s + "idle" for s in stems]), "")
        if then and d["plays"] != "loop":
            d["plays"], d["then"] = "hold", then
        if d["plays"] == "hold":
            ups = sorted((o for o in clips if clip_kind(o) == "once" and any(w in o.lower() for w in ROLES["stand"])
                          and any(flat[o].startswith(s) and flat[o] != s for s in stems)), key=len)
            d.update({"up": ups[0]} if ups else {})
    thens, claimed = {d["then"] for d in clips.values() if d.get("then")}, {d["up"] for d in clips.values() if d.get("up")}
    roles = {}
    for role, words in ROLES.items():   # the shortest name that has the word ("Walking" before "WalkJump")
        named = sorted((c for c in clips if any(w in c.lower() for w in words)
                        and (role != "idle" or (clips[c]["plays"] == "loop" or "idle" in c.lower()) and "sit" not in c.lower() and c not in thens)
                        and (role != "sit" or clips[c]["plays"] == "hold")   # (sitting down, not sitting about or getting up)
                        and (role != "stand" or clips[c]["plays"] == "once")), key=len)   # (getting up, not standing about)
        if role == "stand":   # (its sit clip's own; else the one named most like it, that no other posture gets up with)
            own = clips.get(roles["sit"], {}).get("up")
            named = [own] if own else sorted((c for c in named if c not in claimed),
                                             key=lambda c: -len(os.path.commonprefix([c.lower(), roles["sit"].lower()])))
        roles[role] = named[0] if named else ""
    if roles["sit"] and roles["stand"]:
        clips[roles["sit"]].setdefault("up", roles["stand"])
    plain = [m["name"] for m in inspected.get("materials") or [] if not m.get("textured")]
    return {"name": name or Path(file).stem, "file": str(file), "clips": clips, "roles": roles,
            "expressions": list(inspected.get("expressions") or []), "box": inspected.get("box"),
            "height": float(inspected.get("height") or 2.0),   # (a character built from shapes stands as tall as it was built)
            "tint": plain[:1], "triangles": inspected.get("triangles", 0),
            "head": inspected.get("head", ""), "jaw": inspected.get("jaw", ""),
            "hands": inspected.get("hands"),   # (None: a model added before hands were read, TASK-122)
            "mouth": {shape: next((e for e in inspected.get("expressions") or []
                                   if re.sub(r"[^a-z]", "", e.lower()) in names), "") for shape, names in MOUTH_KEYS.items()}}


# A mouth as the model allows (D8): shape keys that open and round it, by the names packs give them; else a jaw
# bone; else its talk clip; else its head nods; else nothing moves
MOUTH_KEYS = {"open": ("open", "mouthopen", "jawopen", "aa", "ah", "a", "visemeaa", "talk"),
              "round": ("round", "mouthround", "mouthfunnel", "mouthpucker", "oh", "o", "ou", "u", "visemeo", "visemeou")}
def speaks_how(model: dict) -> str:
    """How a model shows that it speaks, in words (MOUTH_WAYS), with its talk clip when it has one beside a mouth."""
    way = mouth_way(model)
    return MOUTH_WAYS[way] + (f", and it plays its {model['roles']['talk']} clip while it speaks and stands about"
                              if way in ("keys", "jaw") and model["roles"].get("talk") else "")


MOUTH_WAYS = {"keys": "its mouth opens with its own lines", "jaw": "its jaw opens with its own lines",
              "clip": "it plays its talk clip while it speaks", "nod": "it has no mouth, so it nods while it speaks",
              "": "it has no mouth and no head to nod, so nothing moves while it speaks"}
MOUTH_OPEN = {"c": 0.0, "s": 0.35, "o": 1.0, "r": 0.3}   # how far each letter of a mouth track opens a mouth
MOUTH_ROUND = {"r": 1.0}
JAW_DEGREES, NOD_DEGREES, NOD_EVERY = 14.0, 7.0, 0.3     # a jaw fully open; a nod's depth, and one nod's seconds
SPEECH_GAP = 0.25                                         # a shorter silence inside a line is still speaking
LINE_TAIL = 0.5                                           # seconds a shot goes on after its last line (D7)


def mouth_way(model: dict) -> str:
    """How a model shows that it speaks: one of MOUTH_WAYS."""
    return ("keys" if (model.get("mouth") or {}).get("open") else "jaw" if model.get("jaw")
            else "clip" if model["roles"].get("talk") else "nod" if model.get("head") else "")


def sample_model() -> dict:
    """The built-in sample character (videogen/blender/assets/README.md), as model_details gives one."""
    return model_details(common.load_json(ASSETS / "RobotExpressive.json"), ASSETS / "RobotExpressive.glb", "Robot")


def clean_shot(data: dict, models: dict, pictures: dict | None = None) -> dict:
    """The shot as kept and built, every default filled in, or ValueError naming what is wrong and where. `models`
    are the 3D characters it may cast, by id (model_details)."""
    if not isinstance(data, dict):
        raise ValueError("A 3D shot is an object with stage, cast, seconds, camera and acts")
    try:
        shot = Shot.model_validate(_unset(data))
    except ValidationError as e:
        problems = [f"{'.'.join(str(p) for p in err['loc']) or 'shot'}: {err['msg'].removeprefix('Value error, ')}"
                    for err in e.errors()[:6]]
        raise ValueError("The 3D shot was not saved: " + "; ".join(problems)) from None
    problems, names, starts = [], {}, {}
    if shot.stage.backdrop and shot.stage.kit == NO_PLACE:
        problems.append("stage.backdrop: a shot with no place (kit none) is a layer over the edit's own Background; "
                        "leave the backdrop out, or give it a kit")
    elif shot.stage.backdrop and shot.stage.backdrop not in (pictures or {}):
        problems.append(f"stage.backdrop: {shot.stage.backdrop!r} is not a picture of this edit (a backdrop is a still "
                        "picture in the edit's media, by its id from editor_summary)")
    for i, item in enumerate(shot.stage.items):
        if item.model is not None and item.model not in models:
            problems.append(f"stage.items.{i}.model: there is no 3D model {item.model!r} here (there "
                            f"{'is' if len(models) == 1 else 'are'}: {', '.join(sorted(models)) or 'none'})")
    for i, m in enumerate(shot.cast):
        key = m.name.strip().lower()
        if key in names:
            problems.append(f"cast.{i}.name: {m.name} is cast twice (give each character its own name)")
        names[key] = m
        m.name = m.name.strip()
        if m.model not in models:
            problems.append(f"cast.{i}.model: there is no 3D character {m.model!r} here (there "
                            f"{'is' if len(models) == 1 else 'are'}: {', '.join(sorted(models)) or 'none'})")
        if tuple(m.at) in starts and m.at[0] not in OFF:
            problems.append(f"cast.{i}.at: {m.name} and {starts[tuple(m.at)]} both start at {m.at[0]} {m.at[1]}")
        hands = models[m.model].get("hands") if m.model in models else {}
        if m.holds and hands is None:
            problems.append(f"cast.{i}.holds: {m.name}'s hands were not read when its 3D character was added: add the "
                            "character to the edit again (3D character in the Editor), then cast that one")
        elif m.holds and m.model in models and not hands.get(m.holds.hand):
            other = next((h for h in HANDS if hands.get(h)), "")
            problems.append(f"cast.{i}.holds: {m.name}'s model has no {m.holds.hand} hand to hold a thing in"
                            + (f" (it has a {other} one)" if other else " (it has no hands)"))
        starts.setdefault(tuple(m.at), m.name)

    def facing(value: str, where: str, who: str) -> str:
        low = value.strip().lower()
        if low in FACINGS:
            return low
        if low in names and names[low].name != who:
            return names[low].name
        problems.append(f"{where}: {value!r} is not a way to face (camera, left, right, away, or another character's name)")
        return "camera"

    for i, m in enumerate(shot.cast):
        m.faces = facing(m.faces, f"cast.{i}.faces", m.name)
    for i, name in enumerate(shot.camera.on):
        if name.strip().lower() not in names:
            problems.append(f"camera.on.{i}: {name!r} is not in the cast ({', '.join(m.name for m in shot.cast) or 'empty'}); "
                            "leave on empty to frame the whole stage")
        else:
            shot.camera.on[i] = names[name.strip().lower()].name
    if shot.camera.move == "follow" and not shot.camera.on:
        problems.append("camera.move: follow needs the character to follow in camera.on")
    for i, act in enumerate(shot.acts):
        member = names.get(act.who.strip().lower())
        if not member:
            problems.append(f"acts.{i}.who: {act.who!r} is not in the cast ({', '.join(m.name for m in shot.cast) or 'empty'})")
            continue
        act.who = member.name
        model = models.get(member.model) or {"clips": {}, "expressions": []}
        if act.at >= shot.seconds:
            problems.append(f"acts.{i}.at: {act.at:g} s is at or after the shot's end ({shot.seconds:g} s)")
        if act.clip is None and act.to is None and act.faces is None and act.feels is None:
            problems.append(f"acts.{i}: an act has a clip, a place to go (to), a way to face (faces) or a feeling (feels)")
        if act.clip is not None and act.clip not in model["clips"] and member.model in models:
            problems.append(f"acts.{i}.clip: {act.clip!r} is not a clip of {member.name}'s model "
                            f"({', '.join(model['clips']) or 'it has none'})")
        if act.feels is not None and act.feels.lower() in NO_FEELING:
            act.feels = "none"
        elif act.feels is not None and act.feels not in model["expressions"] and member.model in models:
            problems.append(f"acts.{i}.feels: {act.feels!r} is not an expression of {member.name}'s model "
                            f"({', '.join(model['expressions']) or 'it has none'}; none ends one)")
        if act.faces is not None:
            act.faces = facing(act.faces, f"acts.{i}.faces", member.name)
    if problems:
        raise ValueError("The 3D shot was not saved: " + "; ".join(problems[:8])
                         + (f"; and {len(problems) - 8} more" if len(problems) > 8 else ""))
    return shot.model_dump(by_alias=True, exclude_none=True)


# ----------------------------------------------------------------------------
# Where everything is, and when. The app works a shot out itself (marks into places, walks into straight lines at a
# pace, facings into turns, the camera's framing into where it stands) and Blender only carries that out. So what
# a shot will show can be checked by arithmetic, at once and without Blender (shot_report).
#
# The stage: x runs across (right is the camera's right), y away from the camera, z up; a character at a turn of
# 0 degrees faces the camera, and a positive turn is to its left as seen from above (towards the camera's right).
# ----------------------------------------------------------------------------
SPACING = {False: 2.2, True: 1.25}            # between marks across, for a wide frame and an upright one
DEPTH_Y = {"front": 0.0, "middle": 2.2, "back": 4.4}
OFF_BEYOND = 1.0                              # an off mark is at least this far past the far mark, then clears the frame
HURRY = 1.6                                   # a walk this many times faster than its pace is said to hurry
WALK_SPEED, RUN_SPEED = 1.5, 3.6              # a character two units tall, in units a second, when its clip's pace is not known
RATES = (0.5, 2.0)                            # how much slower or faster than it is a walking clip may be played; past that its feet slide
TURN, EASE = 0.3, 0.2                         # seconds a quarter turn takes, and an expression to come or go
OWN_FACE = 0.5                                # a clip that takes an expression this far has a face of its own (own_faces)
BLEND = 0.2                                   # seconds a clip takes to ease into the next
HELD = 0.16                                   # a held thing's size, as a share of its holder's height
LENS = {"far": 28.0, "wide": 35.0, "medium": 50.0, "close": 70.0}
VIEW = {"front": (0, 6), "left": (-28, 8), "right": (28, 8), "high": (0, 28), "low": (0, -5)}   # sideways and up, degrees
ORBIT, CRANE = 20, 22   # degrees: an orbit goes this far to each side of its middle, and a crane rises this far
FLY = (1.9, 14)         # a camera that flies in starts this many times as far away as it ends, and this many degrees higher
SHARP, SOFT = 0.003, 0.02   # shallow focus, of the frame's longer side: the most blur on what is framed, and the blur of what is far behind it
MARGIN = {"far": 0.08, "wide": 0.08, "medium": 0.06, "close": 0.05}   # of the frame kept free around what a shot frames
# of a character: from, to, width (far: room for the place around it; it stands in the lower part of the frame, a third of it tall)
CUT = {"far": (-0.35, 2.3, 2.6), "wide": (0.0, 1.05, 1.0), "medium": (0.42, 1.06, 0.85), "close": (0.62, 1.07, 0.6)}
KIT_LOOKS = {
    "park": {"ground": "#4c9a3a", "sky": "#7dbcff", "hills": "#3f8a34", "scatter": {"tree": 9, "bush": 8, "rock": 3, "cloud": 4}},
    "beach": {"ground": "#efd9a3", "sky": "#86d3ff", "sea": "#2f8fd0", "scatter": {"rock": 4, "bush": 2, "cloud": 4}},
    "snow": {"ground": "#f3f7fc", "sky": "#c6defa", "hills": "#e6eef8", "scatter": {"tree": 8, "rock": 4, "cloud": 3}},
    "room": {"ground": "#c9a276", "sky": "#f3ead8", "walls": "#efe3cc", "scatter": {}, "inside": True,
             "floor": {"gap": 0.9, "both": False, "until": 7.5, "wide": 14.8}},
    "plain": {"ground": "#dfe3ea", "sky": "#c9d6f2", "scatter": {}, "inside": True},
    "forest": {"ground": "#3f7f34", "sky": "#9fd0ff", "hills": "#2f6d2c",
               "scatter": {"tree": 24, "bush": 10, "rock": 4, "flowers": 6, "cloud": 2}},
    "desert": {"ground": "#e3bd7c", "sky": "#8fd0ff", "hills": "#d6a862", "scatter": {"cactus": 7, "rock": 7, "mountain": 3, "cloud": 2}},
    # a street: a road behind the acting area, a row of houses on its far side
    "street": {"ground": "#b9bcc2", "sky": "#8cc8ff", "road": "#5b5e66", "row": 7, "from": 12.6,
               "scatter": {"tree": 6, "bush": 4, "cloud": 3}, "floor": {"gap": 1.6, "both": True, "until": 5.4}},
    "space": {"ground": "#a3a6b0", "sky": "#060914", "hills": "#8f929c", "scatter": {"rock": 10, "star": 80}, "ambient": "#5d6480",
              "fixed": [("planet", 27.0, 150.0, 16.0, 0.7)]},
    # no place: nothing is built or seen behind the cast (its sky only lights them), and the frames are transparent
    NO_PLACE: {"ground": "#dfe3ea", "sky": "#c9d6f2", "scatter": {}, "inside": True, "clear": True},
    # Places with a layout of their own (TASK-136). "fixed": pieces where the place has them (kind, x, y, then how
    # high, how large and how turned, when not on the ground, 1 and 0); "rows": pieces side by side (kind, how many,
    # y, the gap, sizes from and to); "floor": lines on the ground, which show how far it goes
    "city": {"ground": "#c4c7cc", "sky": "#8cc8ff", "road": "#4f525a", "scatter": {"cloud": 4}, "floor": {"gap": 1.6, "both": True, "until": 5.4},
             "rows": [("building", 7, 12.3, 5.5, 0.95, 1.2), ("tower", 9, 25.0, 7.6, 0.9, 1.4)],
             "fixed": [("traffic_light", -5.9, 5.35), ("bus_stop", 7.4, 9.7), ("lamp", -11.5, 5.4), ("lamp", 11.9, 5.4),
                       ("car", -9.0, 8.1), ("car", 4.2, 8.1), ("tree", -2.8, 9.9), ("tree", 13.6, 9.9), ("bench", 2.6, 9.8)]},
    "school": {"ground": "#cdbf9f", "sky": "#86c5ff", "hills": "#5aa04a", "scatter": {"tree": 7, "cloud": 4}, "from": 17.6,
               "floor": {"gap": 2.0, "both": True, "until": 11.5},
               "fixed": [("school", 0, 14.5), ("flagpole", -6.3, 9.6), ("bench", -9.2, 8.8), ("bench", 9.2, 8.8), ("bush", -4.4, 10.9),
                         ("bush", 4.4, 10.9), ("bush", -7.6, 11.2), ("bush", 7.6, 11.2), ("fence", -12.6, 9.6), ("fence", -15.9, 9.6),
                         ("fence", 12.6, 9.6), ("fence", 15.9, 9.6)]},
    "classroom": {"ground": "#d6c29a", "sky": "#f3ead8", "walls": "#f6ecd2", "skirting": "#b98d5a", "scatter": {}, "inside": True,
                  "floor": {"gap": 0.9, "both": False, "until": 7.5, "wide": 14.8},
                  "fixed": [("board", 0, 7.44), ("banner", 0, 7.46, 4.25), ("clock", 5.4, 7.44, 3.6), ("poster", -5.5, 7.47, 2.9),
                            ("poster", -7.1, 7.47, 2.9), ("poster", 7.6, 7.47, 2.9), ("window", -11.4, 7.44, 3.3), ("window", 11.9, 7.44, 3.3),
                            ("bookshelf", -9.0, 7.0), ("big_desk", 6.6, 6.1), ("globe", 9.4, 6.7), ("plant", -11.7, 6.8),
                            ("desk", -6.9, -0.95), ("chair", -6.9, -1.75, 0, 1.0, 180), ("desk", 6.9, -0.95), ("chair", 6.9, -1.75, 0, 1.0, 180)]},
    "playground": {"ground": "#58a844", "sky": "#7dc2ff", "hills": "#469638", "scatter": {"tree": 8, "bush": 6, "cloud": 4}, "from": 17.4,
                   "near": {"patch": 9, "grass": 22, "flowers": 4},
                   "rows": [("fence", 11, 16.3, 3.1, 1.0, 1.0)],
                   "fixed": [("slide", -6.4, 8.4), ("swing", 0.6, 9.9), ("seesaw", 7.0, 7.8), ("climber", -1.8, 13.7),
                             ("sandbox", 10.6, 11.8), ("bench", -11.6, 7.4)]},
    "space_station": {"ground": "#7f8798", "sky": "#1a2233", "walls": "#aeb6c6", "skirting": "#5b6474", "ambient": "#9aa6c4",
                      "scatter": {}, "inside": True, "floor": {"gap": 2.2, "both": True, "until": 7.5, "wide": 14.8},
                      "fixed": [("viewport", 0, 7.42, 3.3), ("pipes", 0, 7.36, 6.1), ("panel", -5.6, 7.42), ("panel", 5.6, 7.42),
                                ("panel", -9.8, 7.42), ("panel", 9.8, 7.42), ("hatch", -12.4, 7.42, 2.1), ("console", -6.6, 6.5),
                                ("console", 6.6, 6.5), ("crate", 10.4, 6.3), ("crate", -10.2, 6.0), ("crate", 11.6, 5.3)]},
    "farm": {"ground": "#62a84a", "sky": "#80c4ff", "hills": "#4c983c", "scatter": {"tree": 6, "bush": 5, "cloud": 4}, "from": 17.6,
             "near": {"patch": 9, "grass": 24, "flowers": 5},
             "rows": [("fence", 11, 8.6, 3.1, 1.0, 1.0)],
             "fixed": [("barn", -6.6, 13.4), ("silo", -11.8, 14.8), ("field", 9.6, 15.2), ("hay", 3.2, 10.2), ("hay", 4.8, 10.6, 0, 1.0, 25),
                       ("hay", 4.0, 10.4, 1.1)]},
    "bedroom": {"ground": "#c9a276", "sky": "#dfe9f7", "walls": "#dbe7f6", "skirting": "#f4efe6", "scatter": {}, "inside": True,
                "floor": {"gap": 0.9, "both": False, "until": 7.5, "wide": 14.8},
                "fixed": [("bed", -6.8, 6.4), ("window", 1.2, 7.44, 3.4), ("wardrobe", 10.6, 6.95), ("bookshelf", 6.4, 7.0),
                          ("toybox", -1.9, 6.7), ("plant", 13.0, 6.7), ("poster", -3.4, 7.47, 3.3), ("poster", -9.6, 7.47, 3.6),
                          ("rug", 0, 2.0)]},
}
# Small things on the ground around where the cast stands, by the place (TASK-136): they are near the camera while the
# scenery is far, so a place has depth. A patch is a flat blot of another tone of the ground
NEAR = {"park": {"patch": 9, "grass": 26, "flowers": 4, "pebble": 4}, "beach": {"patch": 7, "shell": 9, "pebble": 7, "grass": 5},
        "snow": {"patch": 8, "pebble": 6, "grass": 7}, "forest": {"patch": 10, "grass": 32, "flowers": 5, "pebble": 4},
        "desert": {"patch": 8, "pebble": 12, "grass": 9}, "space": {"patch": 11, "pebble": 16}}
ROOM = {"school": 9.7, "barn": 3.7, "silo": 1.9, "building": 3.0, "slide": 2.8, "swing": 2.5, "seesaw": 2.3, "climber": 1.9,
        "sandbox": 2.1, "field": 6.6, "tower": 3.5}   # how far around its middle a large piece keeps scattered ones away
BEHIND = {"tree": 1.4, "bush": 0.9, "rock": 0.9, "house": 2.6, "fence": 1.0, "bench": 0.9, "lamp": 0.9,   # an item stands this far behind its mark
          "cactus": 1.0, "flowers": 0.7, "table": 1.0, "chair": 0.8, "sign": 0.9, "car": 1.7,
          "building": 3.0, "traffic_light": 0.9, "bus_stop": 1.2, "desk": 0.9, "blackboard": 1.3, "bookshelf": 1.1, "globe": 0.9,
          "slide": 1.6, "swing": 1.6, "seesaw": 1.2, "sandbox": 2.0, "barn": 3.4, "hay": 1.2, "bed": 1.5, "sofa": 1.1, "toybox": 1.1,
          "plant": 0.9, "console": 1.0, "crate": 1.0, "rocket": 1.6}
BUILT = ("house", "fence", "bench", "lamp", "table", "chair", "sign", "car",   # what a kit does not turn at random
         "building", "traffic_light", "bus_stop", "desk", "blackboard", "bookshelf", "slide", "swing", "seesaw", "sandbox",
         "barn", "bed", "sofa", "toybox", "console", "crate")
SKY_AT = 0.18   # how far up from the horizon (0) to overhead (1) the sky has the colour written for it
# The light at each time of day: the sun's strength (the moon's at night), how far it leans from overhead and which
# way it stands (degrees), its colour, how much the sky lights the set, the sky's colour when the shot gives none,
# the colour that lights the set in the sky's place when the sky is too dark to, and how many stars are out
LIGHTS = {
    "day": {"sun": 3.4, "lean": 50, "turn": 35, "colour": "#ffffff", "fill": 0.4},
    "sunset": {"sun": 2.8, "lean": 76, "turn": 62, "colour": "#ffc494", "fill": 0.5, "sky": "#f7a56c", "low": "#ffdc8f", "top": "#b56a8e"},
    "night": {"sun": 1.0, "lean": 42, "turn": -40, "colour": "#c9d4ff", "fill": 0.6, "sky": "#0f1838", "ambient": "#46558c", "stars": 60,
              "low": "#27356b", "top": "#070b1e"},
}
HAZE = {"from": 16.0, "to": 110.0, "most": 0.5}   # the air outdoors: none of the horizon's colour on what is nearer than `from`, `most` of it from `to` on


def tone_between(a: str, b: str, share: float) -> str:
    """The colour `share` of the way from one #rrggbb colour to another."""
    return "#" + "".join(f"{round(int(a[i:i + 2], 16) + (int(b[i:i + 2], 16) - int(a[i:i + 2], 16)) * share):02x}" for i in (1, 3, 5))


def sky_tones(sky: str, light: dict, own: bool) -> tuple[str, str]:
    """A sky's colour at the horizon and overhead, from the colour written for it (which it has a little above the
    horizon, SKY_AT): paler below and deeper above. The time of day's own tones when the sky is its own (`own`), else
    worked out from the colour the shot gave."""
    if own and light.get("low"):
        return light["low"], light["top"]
    glow = tone_between("#ffffff", light["colour"], 0.5)
    return tone_between(sky, glow, 0.5 * min(1.0, max(0.3, light["sun"] / 3.4))), tone_between(sky, "#000000", 0.22)


BACKDROP_Y = 9.0   # a backdrop picture stands this far back: behind the back marks and what stands at them
# Where a layer's clip goes on Characters so that it covers the canvas as its camera framed it (a character is
# compose.CHAR_WIDTH of the canvas wide at scale 100)
# shortcut: a layer is a Characters clip scaled up to the canvas, so its scale reads 277.78; give layers a layout of their own when that confuses
LAYER_POSE = {"x": 50.0, "y": 50.0, "scale": round(100 / compose.CHAR_WIDTH, 4)}


def frame_at(seconds: float, fps: int) -> int:
    return 1 + round(seconds * fps)


def at_frame(keys: list, frame: float) -> list:
    """A keyed value at a frame: on a straight line between the keys around it, held before the first and after
    the last (as Blender plays the same keys)."""
    if frame <= keys[0][0]:
        return keys[0][1:]
    for a, b in zip(keys, keys[1:]):
        if frame <= b[0]:
            t = (frame - a[0]) / (b[0] - a[0]) if b[0] > a[0] else 1.0
            return [u + (v - u) * t for u, v in zip(a[1:], b[1:])]
    return keys[-1][1:]


def set_pieces(stage: dict, upright: bool, models: dict | None = None) -> dict:
    """The set as built: the kit's colours, its scenery scattered behind the acting area by the seed, the shot's
    own items standing just behind their marks, and the light of its time of day. With a backdrop picture the
    kit's own scenery is left out: the picture is the scenery (plan_shot puts it up). An item that is a 3D model
    (`models`: those the shot may use, by id) stands behind its mark too, its feet on the ground, as tall as it is
    cast or as its `size` says, and its file is what the builder reads."""
    look, light = KIT_LOOKS[stage["kit"]], LIGHTS[stage.get("time") or "day"]
    rng = random.Random(stage["seed"] * 31 + KITS.index(stage["kit"]))
    # (a draw of its own for what TASK-136 added, so that what a seed laid out before it stands where it stood)
    more = random.Random(stage["seed"] * 131 + KITS.index(stage["kit"]) + 7919)
    flip = -1 if stage["seed"] % 2 else 1   # (an odd seed is a place with a layout of its own the other way round)
    painted = bool(stage.get("backdrop"))
    items, placed = [], []   # placed: where a piece stands, and the room it takes
    for kind, x, y, *rest in ([] if painted else look.get("fixed", ())):
        z, size, turn = (rest + [0, 1.0, 0][len(rest):])[:3]
        x = flip * x + 0.0   # (0 stays 0, never -0)
        if not z and y < 30:
            placed.append((x, y, ROOM.get(kind, 0.85)))
        items.append({"kind": kind, "x": x, "y": y, "size": size, "turn": flip * turn} | ({"z": z} if z else {}))
    for kind, count, y, gap, small, large in ([] if painted else look.get("rows", ())):
        for k in range(count):
            x = round((k - (count - 1) / 2) * gap + (more.uniform(-0.25, 0.25) if gap > 4 else 0), 2)
            placed.append((x, y, ROOM.get(kind, 0.85)))
            items.append({"kind": kind, "x": x, "y": y, "size": round(more.uniform(small, large), 2), "turn": 0})
    for k in range(0 if painted else look.get("row", 0)):
        x = (k - (look["row"] - 1) / 2) * 5.6 + rng.uniform(-0.4, 0.4)
        placed.append((x, 10.4, 2.6))
        items.append({"kind": "house", "x": round(x, 2), "y": 10.4, "size": round(rng.uniform(0.95, 1.12), 2), "turn": 0})
        if k % 2:   # (and a lamp at the kerb before every other one)
            items.append({"kind": "lamp", "x": round(x + 2.8, 2), "y": 9.2, "size": 1.0, "turn": 0})
    stars = {} if painted or look.get("inside") or "star" in look["scatter"] else {"star": light.get("stars", 0)}
    for kind, count in ({} if painted else look["scatter"] | stars).items():
        for _ in range(count):
            if kind == "cloud":
                items.append({"kind": kind, "x": round(rng.uniform(-22, 22), 2), "y": round(rng.uniform(20, 34), 2),
                              "z": round(rng.uniform(7, 11), 2), "size": round(rng.uniform(0.9, 1.6), 2)})
                continue
            if kind == "star":
                items.append({"kind": kind, "x": round(rng.uniform(-75, 75), 2), "y": round(rng.uniform(55, 80), 2),
                              "z": round(rng.uniform(6, 60), 2), "size": round(rng.uniform(0.6, 1.5), 2)})
                continue
            if kind == "mountain":
                items.append({"kind": kind, "x": round(rng.uniform(-36, 36), 2), "y": round(rng.uniform(40, 50), 2),
                              "size": round(rng.uniform(0.8, 1.5), 2), "turn": round(rng.uniform(0, 360))})
                continue
            for _try in range(20):   # (not on top of another piece)
                x, y = rng.uniform(-17, 17), rng.uniform(look.get("from", 6.6), 19)
                if all(math.hypot(x - px, y - py) > room + 0.85 for px, py, room in placed):
                    break
            placed.append((x, y, 0.85))
            items.append({"kind": kind, "x": round(x, 2), "y": round(y, 2), "size": round(rng.uniform(0.85, 1.25), 2),
                          "turn": 0 if kind in BUILT else round(rng.uniform(0, 360))})
    for item in stage["items"]:
        x, y = mark_xy(item["at"], upright, {})
        if item.get("model"):   # (TASK-139) a model of the edit: far enough behind its mark for one who stands there
            model = (models or {})[item["model"]]
            lo, hi = model["box"]["min"], model["box"]["max"]
            tall = item.get("size") or model["height"]
            deep = (hi[1] - lo[1]) * tall / max(1e-6, hi[2] - lo[2])
            items.append({"kind": "model", "file": str(model["file"]), "box": model["box"], "height": round(tall, 3), "x": x,
                          "y": round(y + min(MODEL_BEHIND[1], deep / 2 + MODEL_BEHIND[0]), 2), "turn": item.get("turn") or 0})
        elif item["kind"] == "cloud":
            items.append({"kind": "cloud", "x": x, "y": y + 12, "z": 7.5, "size": 1.2})
        elif item["kind"] == "mountain":   # (far behind its mark, as a mountain is)
            items.append({"kind": "mountain", "x": x * 3, "y": y + 36, "size": 1.0, "turn": 0})
        else:
            items.append({"kind": item["kind"], "x": x, "y": y + BEHIND[item["kind"]], "size": 1.0, "turn": 0})
    scenery = {} if painted else look
    ground = stage.get("ground") or look["ground"]
    sky = stage.get("sky") or light.get("sky") or look["sky"]
    # Outdoors there is air: a sky paler at the horizon and deeper overhead, and far things paler than near ones.
    # (Not indoors, where the "sky" is what is beyond the walls; not in space; not around a layer)
    airy = not look.get("inside") and not look.get("ambient")
    low, top = sky_tones(sky, light, not stage.get("sky")) if airy else (sky, sky)
    if airy and not painted:   # what stands in the sky at that time of day, far behind the stage
        when = stage.get("time") or "day"
        if when == "sunset":
            items.append({"kind": "sun", "x": flip * 26.0, "y": 230.0, "z": 17.0, "size": 1.0})
        elif when == "night":
            items.append({"kind": "moon", "x": -flip * 30.0, "y": 200.0, "z": 26.0, "size": 1.0})
    if not painted:   # small things on the ground around the cast, never where a mark is
        marks = [((a - 2) * SPACING[upright], y) for a in range(len(ACROSS)) for y in DEPTH_Y.values()]
        for kind, count in (look.get("near") or NEAR.get(stage["kit"]) or {}).items():
            clear = 0.6 if kind in ("grass", "pebble", "shell") else 1.0 if kind == "flowers" else 0.0
            for _ in range(count):
                for _try in range(12):
                    x, y = more.uniform(-10.5, 10.5), more.uniform(-4.4, 6.2)
                    if all(math.hypot(x - mx, y - my) > clear for mx, my in marks):
                        break
                items.append({"kind": kind, "x": round(x, 2), "y": round(y, 2), "size": round(more.uniform(0.8, 1.3), 2),
                              "turn": round(more.uniform(0, 360))}
                             | ({"colour": tone_between(ground, "#ffffff" if more.random() < 0.5 else "#000000", 0.09)} if kind == "patch" else {}))
        if look.get("floor"):   # lines on the ground, which show how far it goes
            items.append({"kind": "floor", "x": 0.0, "y": 0.0, "size": 1.0, "colour": tone_between(ground, "#000000", 0.13), **look["floor"]})
    for item in items:   # (a window shows the sky of that time of day, whatever the room's own backdrop is)
        if item["kind"] == "window":
            item["colour"] = light.get("sky") or "#8cc8ff"
    return {"kit": stage["kit"], "ground": ground, "sky": sky, "horizon": low, "zenith": top, "sky_at": SKY_AT,
            "haze": dict(HAZE, colour=low) if airy and not painted else None,
            "hills": scenery.get("hills"), "sea": scenery.get("sea"), "walls": scenery.get("walls"), "skirting": scenery.get("skirting"),
            "road": scenery.get("road"), "items": items, "clear": bool(look.get("clear")),
            "light": {k: light[k] for k in ("sun", "lean", "turn", "colour", "fill")}
            | {"ambient": light.get("ambient") or look.get("ambient")}}   # (none: the sky's own colour lights the set)


def backdrop_place(camera: dict, size: tuple[int, int], picture: tuple[int, int]) -> dict:
    """Where a backdrop picture stands so that it fills what the camera sees behind the stage at every moment of
    the shot: upright at BACKDROP_Y, as wide and tall as the view there needs and then grown to the picture's own
    shape (never stretched), its middle at the middle of what is seen above the ground (what is too much of it
    is under the ground and above the frame, so the picture's middle shows): {"x", "y", "z" its middle, "w", "h"}."""
    across, up = view_angles(camera["lens"], size)
    xs, top = [], 0.0
    for _frame, place, aim in camera["keys"]:
        f = [a - c for a, c in zip(aim, place)]
        n = math.sqrt(sum(v * v for v in f)) or 1.0
        f = [v / n for v in f]
        flat = math.hypot(f[0], f[1]) or 1.0
        r = (f[1] / flat, -f[0] / flat, 0.0)                                           # to the camera's right
        u = (r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0])   # and up
        for sx in (-across, across):
            for sy in (-up, up):
                d = [f[k] + sx * r[k] + sy * u[k] for k in range(3)]
                if d[1] <= 1e-6:
                    continue   # (a corner of the view that never reaches the backdrop)
                t = (BACKDROP_Y - place[1]) / d[1]
                xs.append(place[0] + t * d[0])
                top = max(top, place[2] + t * d[2])
    left, right = (min(xs), max(xs)) if xs else (-10.0, 10.0)
    wide, tall = (right - left) * 1.06, max(top, 2.0) * 1.04   # (a little spare all round)
    shape = picture[0] / picture[1]
    w = max(wide, tall * shape)
    return {"x": round((left + right) / 2, 3), "y": BACKDROP_Y, "z": round(tall / 2, 3), "w": round(w, 3), "h": round(w / shape, 3)}


def mark_xy(mark: list, upright: bool, off: dict) -> tuple[float, float]:
    """A mark's place on the ground. `off` is how far out each off mark is at each depth, once the camera is known
    ({(side, depth): x}); until then an off mark is OFF_BEYOND past the far mark."""
    across, depth = mark
    reach = 2 * SPACING[upright]
    if across in OFF:
        x = off.get((across, depth), reach + OFF_BEYOND)
        return (-x if across == "off_left" else x), DEPTH_Y[depth]
    return (ACROSS.index(across) - 2) * SPACING[upright], DEPTH_Y[depth]


def member_size(member: dict, model: dict) -> list[float]:
    """A character's box on the stage: across, deep and tall."""
    lo, hi = model["box"]["min"], model["box"]["max"]
    grow = model["height"] / (hi[2] - lo[2])
    return [round((hi[0] - lo[0]) * grow, 3), round((hi[1] - lo[1]) * grow, 3), model["height"]]


def turn_to(direction: tuple[float, float]) -> float:
    """The turn, in degrees, that faces a direction on the ground."""
    return math.degrees(math.atan2(direction[0], -direction[1]))


def nearest_turn(target: float, now: float) -> float:
    """The same facing as `target`, written as the turn nearest to `now` (so a character turns the short way)."""
    return now + (target - now + 180) % 360 - 180


def pace_of(model: dict, clip: str) -> float:
    """How fast a character goes with a clip, in the stage's units a second: as fast as the clip's feet step (read
    by Blender in the model's own size, TASK-122), so they do not slide; a usual pace when that is not known."""
    box, read = model.get("box") or {}, (model["clips"].get(clip) or {}).get("pace") or 0
    tall = box["max"][2] - box["min"][2] if box else 0
    pace = read * model["height"] / tall if tall > 0 else 0
    return pace if pace >= 0.3 else RUN_SPEED if clip and clip == model["roles"]["run"] else WALK_SPEED


def moves(shot: dict, models: dict, upright: bool, fps: int, off: dict) -> tuple[dict, list[str]]:
    """Each character's places over the shot as keys [frame, x, y], its walks (each with the rate its clip is
    played at, so its steps keep up with it), and what to warn of."""
    frames, out, warnings = frame_at(shot["seconds"], fps) - 1, {}, []
    for m in shot["cast"]:
        model = models[m["model"]]
        pos, walks = [[1, *mark_xy(m["at"], upright, off)]], []
        mine = sorted((a for a in shot["acts"] if a["who"] == m["name"]), key=lambda a: a["at"])
        for act in (a for a in mine if a.get("to")):
            start = frame_at(act["at"], fps)
            here, there = at_frame(pos, start), mark_xy(act["to"], upright, off)
            far = math.hypot(there[0] - here[0], there[1] - here[1])
            if far < 0.05:
                continue
            clip = act.get("clip") or model["roles"]["walk"]
            pace = pace_of(model, clip)
            usual = max(0.3, far / pace)
            # It is there before its next act (a wave, a turn, another walk), hurrying if it must
            until = min((a["at"] - act["at"] for a in mine if a["at"] > act["at"] and (a.get("clip") or a.get("to") or a.get("faces"))),
                        default=usual)
            takes = act.get("for") or max(0.3, min(usual, until))
            end = max(start + 1, frame_at(act["at"] + takes, fps))
            pos = [k for k in pos if k[0] < start] + [[start, *here], [end, *there]]
            rate = far / takes / pace   # (how many times as fast as its clip steps)
            walks.append({"start": start, "end": end, "clip": clip, "turn": turn_to((there[0] - here[0], there[1] - here[1])),
                          "faces": act.get("faces") or "camera", "to": act["to"],
                          "rate": round(min(max(rate, RATES[0]), RATES[1]), 3)})
            if rate > HURRY:
                run = model["roles"]["run"]
                warnings.append(f"{m['name']} hurries to {act['to'][0]} {act['to'][1]}: it has {takes:.1f} s and its usual pace "
                                f"takes {usual:.1f} s, so "
                                + ("its feet slide" if rate > RATES[1] or not clip else f"it steps {rate:.1f} times as fast as its clip")
                                + " (start the walk sooner, put its next act later, "
                                + (f"give the act its {run} clip, " if run and clip != run else "")
                                + "or start it from a nearer mark)")
            elif rate < RATES[0] and clip:
                warnings.append(f"{m['name']} takes {takes:.1f} s to {act['to'][0]} {act['to'][1]} and its usual pace takes "
                                f"{usual:.1f} s, so its feet slide (give the act a shorter \"for\", or start the walk later)")
            if end > frames + 1 and act["to"][0] not in OFF:
                warnings.append(f"{m['name']} is still on the way to {act['to'][0]} {act['to'][1]} when the shot ends: the "
                                f"walk takes {takes:.1f} s from {act['at']:g} s and the shot is {shot['seconds']:g} s long "
                                "(start it sooner, give the act a shorter \"for\", or lengthen the shot)")
            if not clip:
                warnings.append(f"{m['name']}'s model has no walking clip, so it slides to {act['to'][0]} {act['to'][1]}")
        out[m["name"]] = {"pos": pos, "walks": walks}
    return out, warnings


def turns(shot: dict, member: dict, moved: dict, fps: int) -> list:
    """A character's facing over the shot as keys [frame, degrees]: how it starts, the way each walk goes and how
    it faces on arriving, and each act that turns it."""
    def facing(way: str, frame: int) -> float:
        if way in FACINGS:
            return {"camera": 0.0, "left": -90.0, "right": 90.0, "away": 180.0}[way]
        me, them = at_frame(moved[member["name"]]["pos"], frame), at_frame(moved[way]["pos"], frame)
        return turn_to((them[0] - me[0], them[1] - me[1])) if math.hypot(them[0] - me[0], them[1] - me[1]) > 0.05 else 0.0

    quarter = max(1, round(TURN * fps))   # (a turn takes as long as its angle asks: a quarter turn TURN, half a turn twice that)
    events = []   # (frame, order, the way to face or the turn itself)
    for walk in moved[member["name"]]["walks"]:
        events += [(walk["start"], 0, walk["turn"]), (walk["end"], 1, walk["faces"])]
    for act in shot["acts"]:
        if act["who"] == member["name"] and act.get("faces") and not act.get("to"):
            events.append((frame_at(act["at"], fps), 2, act["faces"]))
    yaw = [[1, facing(member["faces"], 1)]]
    for frame, _order, way in sorted(events, key=lambda e: e[:2]):
        now = at_frame(yaw, frame)[0]
        target = way if isinstance(way, float) else facing(way, frame + quarter)
        if frame <= 1:   # (a walk or a turn that starts with the shot: it starts that way)
            yaw = [[1, target]]
            continue
        to = nearest_turn(target, now)
        took = max(quarter, round(quarter * abs(to - now) / 90))
        yaw = [k for k in yaw if k[0] < frame] + [[frame, now], [frame + took, to]]
    return [[f, round(d, 2)] for f, d in yaw]


def strips(shot: dict, member: dict, model: dict, walks: list, fps: int, talks: list | None = None) -> list[dict]:
    """A character's clips over the shot, one after another: {"clip", "start", "end"} in frames (a clip shorter
    than its strip plays again, unless it is played "once": then its last pose stays). It stands about in its idle
    clip; a walk plays its walking clip at the walk's "rate"; an act's clip plays for the act's "for", else as its
    name suggests (clip_kind). With `talks` (the spans it speaks in) and a talk clip, it talks where it would stand
    about. What the builder is given is this, eased."""
    last = frame_at(shot["seconds"], fps)   # (one past the shot's last frame)
    idle, out = model["roles"]["idle"], []

    def put(start: int, end: int, clip: str, then_idle: bool, **how) -> None:
        nonlocal out
        out = [dict(s, end=min(s["end"], start)) for s in out if s["start"] < start]
        if clip and end > start:
            out.append({"clip": clip, "start": start, "end": end, **how})
        if then_idle and idle and end < last:
            out.append({"clip": idle, "start": max(start, end), "end": last})

    put(1, 1, "", True)
    events = [(w["start"], w["end"], w["clip"], True, {"rate": w["rate"]} if w.get("rate", 1) != 1 else {}) for w in walks]
    clip_acts = sorted((a for a in shot["acts"] if a["who"] == member["name"] and a.get("clip") and not a.get("to")),
                       key=lambda a: a["at"])
    for act in clip_acts:
        start = frame_at(act["at"], fps)
        details = model["clips"][act["clip"]]
        plays, once = details["plays"], max(1, round(details["seconds"] * fps))
        until = frame_at(act["at"] + act["for"], fps) if act.get("for") else None
        if details.get("then"):   # a posture: got into once, then gone on in with the clip of its own (sat, it sits about)
            events.append((start, min(start + once, until or last), act["clip"], False, {"once": True}))
            events.append((start + once, until or last, details["then"], bool(until), {"after": start}))
        elif until:
            events.append((start, until, act["clip"], True, {}))
        elif plays == "loop":
            events.append((start, last, act["clip"], False, {}))   # (until the next act cuts it)
        else:   # (once, never again from its start: sitting down stays sat)
            events.append((start, start + once, act["clip"], plays == "once", {"once": True}))
    events.sort(key=lambda e: e[0])
    for start, end, clip, then_idle, how in events:
        # (a posture is not gone on in when another act began before it was reached)
        if "after" in how and any(how["after"] < e[0] <= start and "after" not in e[4] for e in events):
            continue
        put(start, min(end, last), clip, then_idle, **{k: v for k, v in how.items() if k != "after"})
    out = [s for s in out if s["end"] > s["start"]]
    talk = model["roles"].get("talk")
    if not talks or not talk:
        return out
    spoken = []   # (its talk clip while it speaks, where it would stand about: an act's clip is not cut into)
    for s in out:
        at = s["start"]
        for a, b in talks if s["clip"] == idle else []:
            a, b = max(a, s["start"]), min(b, s["end"])
            if b > a:
                spoken += [{"clip": idle, "start": at, "end": a}, {"clip": talk, "start": a, "end": b}]
                at = b
        spoken.append(dict(s, start=at))
    return [s for s in spoken if s["end"] > s["start"]]


def eased(laid: list[dict], last: int, fps: int) -> list[dict]:
    """A character's strips as the builder lays them (TASK-122): a gap after a strip is filled with that strip's
    last pose ({"hold": True}; sat down, it stays sat until its next act), and each strip that follows another
    says over how many frames it eases in ("ease": for that long from its start, the pose before is kept under it)."""
    out, most = [], max(0, round(BLEND * fps))
    for s in laid + [None]:
        until = s["start"] if s else last
        if out and until > out[-1]["end"]:
            out.append({"clip": out[-1]["clip"], "start": out[-1]["end"], "end": until, "hold": True})
        if s:
            ease = min(most, (s["end"] - s["start"]) // 2, (out[-1]["end"] - out[-1]["start"]) // 2) if out else 0
            out.append(dict(s, **({"ease": ease} if ease else {})))
    return out


def sitting(shot: dict, models: dict) -> list[str]:
    """What to warn of when a character that sat down (its model's sit clip), or got into another posture that has
    a clip for getting up (knelt, lying), walks or plays another clip without getting up first."""
    out = []
    for m in shot["cast"]:
        model = models[m["model"]]
        clips, sit, held = model["clips"], model["roles"].get("sit"), ""
        for act in sorted((a for a in shot["acts"] if a["who"] == m["name"] and (a.get("clip") or a.get("to"))), key=lambda a: a["at"]):
            clip = None if act.get("to") else act.get("clip")
            # (the clip that gets it up: its sit clip's is the model's stand clip, which a creator may change)
            up = ((model["roles"].get("stand") or None) if held == sit else clips[held].get("up")) if held else None
            if held and (not clip or clip not in (held, clips[held].get("then"), up)):   # (a walk has no clip)
                does = f"walks to {act['to'][0]} {act['to'][1]}" if act.get("to") else f"plays {clip}"
                pose = "sitting" if "sit" in held.lower() else f"in its {held} pose"
                out.append(f"{m['name']} is {pose} when it {does} at {act['at']:g} s, so it is on its feet at once: "
                           + (f"give it its {up} clip first ({clips[up]['seconds']:.1f} s), then this act"
                              if up else "its model has no clip for getting up"))
            if not (held and clip and clip == clips[held].get("then")):   # (going on in its posture, it stays in it)
                held = clip if clip and clips[clip]["plays"] == "hold" and (clips[clip].get("up") or clip == sit) else ""
    return out


def speaking(letters: str, fps: int) -> list[tuple[int, int]]:
    """When a mouth track speaks, as spans of the shot's frames (from 1, the end not included); a silence shorter
    than SPEECH_GAP inside a line does not end one."""
    spans, gap = [], round(SPEECH_GAP * fps)
    for i, ch in enumerate(letters):
        if ch == "c":
            continue
        if spans and i + 1 - spans[-1][1] <= gap:
            spans[-1][1] = i + 2
        else:
            spans.append([i + 1, i + 2])
    return [(a, b) for a, b in spans]


def mouth_keys(model: dict, letters: str, fps: int) -> tuple[list, dict | None]:
    """A speaking character's mouth for the builder (D8), from its mouth track (one letter per frame of the shot):
    keys for its shape keys as expressions are keyed ([frame, shape key, 0 to 1]), or a bone turned over the clips
    ({"name", "keys": [frame, degrees]}: the jaw by each letter, or the head nodding while it speaks)."""
    way, spans = mouth_way(model), speaking(letters, fps)
    if not spans or way in ("clip", ""):
        return [], None
    if way == "nod":
        keys, half = [], max(2, round(NOD_EVERY * fps / 2))
        for a, b in spans:
            keys += [[a, 0.0]] + [[f, NOD_DEGREES if k % 2 == 0 else 0.0] for k, f in enumerate(range(a + half, b, half))] + [[b + half, 0.0]]
        return [], {"name": model["head"], "keys": keys}
    frames = sorted({f for a, b in spans for f in range(a - 1, b + 1) if 1 <= f <= len(letters) + 1})
    wide = [[f, MOUTH_OPEN.get(letters[f - 1] if f <= len(letters) else "c", 0.0)] for f in frames]
    if way == "jaw":
        return [], {"name": model["jaw"], "keys": [[f, round(v * JAW_DEGREES, 2)] for f, v in wide]}
    keys = [[f, model["mouth"]["open"], v] for f, v in wide]
    if model["mouth"].get("round"):
        keys += [[f, model["mouth"]["round"], MOUTH_ROUND.get(letters[f - 1] if f <= len(letters) else "c", 0.0)] for f in frames]
    return keys, None


def feelings(shot: dict, member: dict, fps: int) -> list:
    """A character's expressions as keys [frame, expression, 0 to 1]: each comes over EASE seconds at its act,
    stays for the act's "for" (else until the next one, or the end) and goes."""
    ease, last = max(1, round(EASE * fps)), frame_at(shot["seconds"], fps)
    acts = sorted((a for a in shot["acts"] if a["who"] == member["name"] and a.get("feels")), key=lambda a: a["at"])
    keys = []
    for i, act in enumerate(acts):
        if act["feels"] == "none":
            continue
        start = frame_at(act["at"], fps)
        ends = [frame_at(act["at"] + act["for"], fps)] if act.get("for") else []
        ends += [frame_at(acts[i + 1]["at"], fps)] if i + 1 < len(acts) else []
        keys += [[start, act["feels"], 0.0], [start + ease, act["feels"], 1.0]]
        if ends and min(ends) < last:
            end = max(min(ends), start + ease)
            keys += [[end, act["feels"], 1.0], [end + ease, act["feels"], 0.0]]
    return keys


def own_face(model: dict, clip: str) -> float:
    """How strong the face is that a clip brings with it, 0 to 1: the furthest it takes an expression (a laugh's
    "Laugh": 1). Where its eyes look and how its mouth opens are no expression."""
    quiet = {str(v).lower() for v in (model.get("mouth") or {}).values()}
    moved = (model["clips"].get(clip) or {}).get("face") or {}
    return min(1.0, max((v for k, v in moved.items() if k.lower() not in quiet and not k.lower().startswith("look")), default=0.0))


def own_faces(keys: list, laid: list[dict], model: dict, fps: int) -> list:
    """A character's expressions (feelings) beside the clips that bring a face of their own (TASK-138): while a
    clip with a strong face plays (a laugh, a sob: OWN_FACE or more), that much of the shot's own feeling goes,
    over EASE seconds, and it comes back as the clip ends (not when the next clip has a face too, nor at the
    shot's end). Two faces at once are not a face: a laugh over a happy face shut the eyes twice. A clip with a
    hint of a face (a smile as it waves) leaves the feeling whole."""
    spans = [(s["start"], s["end"], round(1 - own_face(model, s["clip"]), 3)) for s in laid
             if s["end"] > s["start"] and own_face(model, s["clip"]) >= OWN_FACE]
    if not spans or not keys:
        return keys
    ease, out = max(1, round(EASE * fps)), []
    begins, ends = {a: low for a, _b, low in spans}, {b: low for _a, b, low in spans}
    last = max(s["end"] for s in laid)   # (the shot's end: a face that lasts until then is not given back)
    kept = {b for _a, b, _low in spans if b in begins or b >= last}

    def share(f: int) -> float:   # how much of the feeling shows at a frame
        for a, b, low in spans:
            if a <= f < b:
                if f < a + ease:   # (from what showed before it: the clip before it, when that one had a face too)
                    return ends.get(a, 1.0) + (low - ends.get(a, 1.0)) * (f - a) / ease
                if b not in kept and f > b - ease:
                    return low + (1.0 - low) * (f - (b - ease)) / ease
                return low
        return 1.0

    for name in dict.fromkeys(k[1] for k in keys):
        own = sorted((k[0], k[2]) for k in keys if k[1] == name)

        def at(f: int) -> float:   # the feeling at a frame, as its keys say
            before, after = [k for k in own if k[0] <= f], [k for k in own if k[0] > f]
            if not before or not after:
                return (before or after)[-1 if before else 0][1]
            (f0, v0), (f1, v1) = before[-1], after[0]
            return v0 + (v1 - v0) * (f - f0) / (f1 - f0)

        frames = sorted({f for f, _ in own} | {max(1, x) for a, b, _low in spans
                                               for x in (a, a + ease) + (() if b in kept else (b - ease, b))})
        out += [[f, name, round(at(f) * share(f), 3)] for f in frames]
    return out


# ---------------------------------------------------------------------------- the camera
def view_angles(lens: float, size: tuple[int, int]) -> tuple[float, float]:
    """Half of what the camera sees across and upwards, as tangents (the film's 36 mm is the frame's longer side)."""
    w, h = size
    longer = 18.0 / lens
    return (longer, longer * h / w) if w >= h else (longer * w / h, longer)


def camera_place(aim: tuple, view: tuple[float, float], distance: float) -> tuple:
    """Where a camera stands that looks at `aim` from `distance`, turned sideways and raised by `view` degrees
    (never under the ground)."""
    side, up = math.radians(view[0]), math.radians(view[1])
    return (aim[0] + distance * math.sin(side) * math.cos(up), aim[1] - distance * math.cos(side) * math.cos(up),
            max(0.3, aim[2] + distance * math.sin(up)))


def on_screen(cam: tuple, aim: tuple, lens: float, size: tuple[int, int], point: tuple) -> tuple[float, float, float]:
    """Where a point of the stage is in the frame: across and down as 0 to 1 (outside the frame beyond that), and
    how far in front of the camera it is (behind it when negative)."""
    f = [a - c for a, c in zip(aim, cam)]
    n = math.sqrt(sum(v * v for v in f)) or 1.0
    f = [v / n for v in f]
    r = (f[1], -f[0], 0.0)   # forward x up-axis: the camera's right, level with the ground
    rn = math.hypot(r[0], r[1]) or 1.0
    r = (r[0] / rn, r[1] / rn, 0.0)
    u = (r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0])
    v = [p - c for p, c in zip(point, cam)]
    deep = sum(a * b for a, b in zip(v, f))
    if deep <= 1e-6:
        return 0.5, 0.5, deep
    across, upward = view_angles(lens, size)
    x = sum(a * b for a, b in zip(v, r)) / deep / across
    y = sum(a * b for a, b in zip(v, u)) / deep / upward
    return 0.5 + x / 2, 0.5 - y / 2, deep


def corners(box: tuple) -> list[tuple]:
    (x0, y0, z0), (x1, y1, z1) = box
    return [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]


def screen_box(cam: tuple, aim: tuple, lens: float, size: tuple[int, int], box: tuple) -> list[float] | None:
    """A box of the stage as its box in the frame [left, top, right, bottom], or None when part of it is behind
    the camera."""
    seen = [on_screen(cam, aim, lens, size, c) for c in corners(box)]
    if any(deep <= 1e-6 for _x, _y, deep in seen):
        return None
    return [min(s[0] for s in seen), min(s[1] for s in seen), max(s[0] for s in seen), max(s[1] for s in seen)]


def fit_distance(box: tuple, aim: tuple, view: tuple, lens: float, size: tuple[int, int], margin: float) -> float:
    """How far back the camera stands for the whole box to be in the frame with a margin around it."""
    distance = 1.2
    while distance < 400:
        seen = screen_box(camera_place(aim, view, distance), aim, lens, size, box)
        if seen and seen[0] >= margin and seen[1] >= margin and seen[2] <= 1 - margin and seen[3] <= 1 - margin:
            return distance
        distance *= 1.04
    return distance


def body_box(at: tuple, size: list, cut: tuple = CUT["wide"]) -> tuple:
    """A character's box where it stands, or the part of it a framing shows (CUT: from, to and width, as shares)."""
    w, d, h = size
    return ((at[0] - w * cut[2] / 2, at[1] - d / 2, h * cut[0]), (at[0] + w * cut[2] / 2, at[1] + d / 2, h * cut[1]))


def union(boxes: list[tuple]) -> tuple:
    return (tuple(min(b[0][i] for b in boxes) for i in range(3)), tuple(max(b[1][i] for b in boxes) for i in range(3)))


def soft(lens: float, fstop: float, focus: float, deep: float | None) -> float:
    """How soft a point is that is `deep` in front of a camera (None: far away) whose lens is sharp at `focus` and
    open to `fstop`: its blur as a share of the frame's longer side (the film's 36 mm), by a thin lens's rule."""
    return lens * lens * (1.0 if deep is None else abs(deep - focus) / deep) / (fstop * (focus * 1000 - lens) * 36)


def camera_keys(shot: dict, moved: dict, sizes: dict, upright: bool, size: tuple[int, int], fps: int) -> dict:
    """The camera over the shot: its lens and keys [frame, where it stands, what it looks at], from the framing.
    It frames the characters named in `on` wherever they stand on the stage during the shot (the whole stage when
    none is named), from the angle asked for, and moves as asked. With a shallow focus it has an `fstop` too: the
    widest opening that keeps what it frames sharp at every moment, and blurs what is far behind by SOFT at most."""
    cam, frames = shot["camera"], frame_at(shot["seconds"], fps) - 1
    lens, view, cut = LENS[cam["frame"]], VIEW[cam["angle"]], CUT[cam["frame"]]
    reach = 2 * SPACING[upright]
    margin = MARGIN[cam["frame"]] + (0.07 if cam["move"].startswith("pan") else 0)

    def framed(frame: int | None) -> tuple:
        """What is framed: at one frame (following), or over the whole shot."""
        boxes = []
        for name in cam["on"]:
            spots = [at_frame(moved[name]["pos"], frame)] if frame else [k[1:] for k in moved[name]["pos"]]
            staged = [s for s in spots if abs(s[0]) <= reach + 0.01] or spots   # (not where it waits off the stage)
            boxes += [body_box(s, sizes[name], cut) for s in (spots if frame else staged)]
        return union(boxes) if boxes else ((-reach - 0.9, 0.0, 0.0), (reach + 0.9, DEPTH_Y["back"], 2.3))

    def middle(box: tuple) -> tuple:
        return tuple((a + b) / 2 for a, b in zip(*box))

    def looked(t: float) -> tuple:
        """The angle at a moment of the move: its own, but for a move around what is framed, which never goes
        further round or higher than the angles there are (the sets are built to be seen from those)."""
        side, up = view
        if around and cam["move"].startswith("orbit"):
            side = max(ORBIT - VIEW["right"][0], min(VIEW["right"][0] - ORBIT, side)) + ORBIT * (2 * t - 1) * (1 if cam["move"] == "orbit_right" else -1)
        elif around:
            up = min(up, VIEW["high"][1] - CRANE) + CRANE * (t if cam["move"] == "crane_up" else 1 - t)
        elif cam["move"].startswith("fly"):   # (it comes down to its angle, or rises from it)
            up = min(VIEW["high"][1], up + FLY[1] * (1 - t if cam["move"] == "fly_in" else t))
        return side, up

    ease = lambda t: t * t * (3 - 2 * t)   # noqa: E731 (a move starts and ends gently)
    whole, around = framed(None), cam["move"].startswith(("orbit", "crane"))
    steps = sorted(set(range(1, frames + 1, 2)) | {frames}) if cam["move"] != "none" else [1, frames]
    still = body_box((0.0, 0.0), sizes[cam["on"][0]], cut) if cam["move"] == "follow" else whole
    # (around what is framed, it is far enough for the whole of it to be in the frame all the way round)
    distance = max(fit_distance(still, middle(still), looked(t), lens, size, margin)
                   for t in ((0, 0.25, 0.5, 0.75, 1) if around else (1,) if cam["move"] == "fly_in" else (0,)))   # (a fly-in: as it ends)
    keys, fstop = [], 0.0
    for frame in steps:
        t = ease((frame - 1) / max(1, frames - 1))
        aim, far = middle(whole), distance
        if cam["move"] == "follow":
            aim = middle(body_box(at_frame(moved[cam["on"][0]]["pos"], frame), sizes[cam["on"][0]], cut))
        elif cam["move"] == "push_in":
            far = distance * (1.25 - 0.25 * t)
        elif cam["move"] == "pull_back":
            far = distance * (1 + 0.25 * t)
        elif cam["move"].startswith("fly"):   # from far away and above to the framing asked for, or away from it
            far = distance * (1 + (FLY[0] - 1) * (1 - t if cam["move"] == "fly_in" else t))
        place = camera_place(aim, looked(t), far)
        if cam["move"].startswith("pan"):   # the view slides a little across what it frames, the camera with it
            slide = 0.12 * 2 * distance * view_angles(lens, size)[0] * (t - 0.5) * (1 if cam["move"] == "pan_right" else -1)
            aim, place = (aim[0] + slide, aim[1], aim[2]), (place[0] + slide, place[1], place[2])
        keys.append([frame, [round(v, 4) for v in place], [round(v, 4) for v in aim]])
        if cam["focus"] == "shallow":   # (it is sharp where it looks: on the middle of what it frames)
            sharp = math.dist(place, aim)
            deeps = [on_screen(place, aim, lens, size, c)[2] for c in corners(framed(frame) if cam["move"] == "follow" else whole)]
            # (the opening that gives a blur is the blur at that opening: the two change places in the rule)
            fstop = max(fstop, soft(lens, SOFT, sharp, None), *(soft(lens, SHARP, sharp, d) for d in deeps if d > 0.01))
    return {"lens": lens, "keys": keys} | ({"fstop": round(fstop, 3)} if fstop else {})


def camera_at(camera: dict, frame: int) -> tuple[tuple, tuple]:
    """Where the camera stands and what it looks at, at a frame."""
    flat = at_frame([[k[0], *k[1], *k[2]] for k in camera["keys"]], frame)
    return tuple(flat[:3]), tuple(flat[3:])


def clear_of_frame(shot: dict, camera: dict, sizes: dict, upright: bool, size: tuple[int, int]) -> dict:
    """How far out each off mark the shot uses must be for a character waiting there to be out of the frame at
    every moment: {(side, depth): x}."""
    used = {tuple(m["at"]) for m in shot["cast"]} | {tuple(a["to"]) for a in shot["acts"] if a.get("to")}
    widest = max((s for s in sizes.values()), key=lambda s: s[0], default=[1.5, 1.5, 2.0])
    out = {}
    for side, depth in (u for u in used if u[0] in OFF):
        x = 2 * SPACING[upright] + OFF_BEYOND
        for _ in range(120):
            box = body_box(((-x if side == "off_left" else x), DEPTH_Y[depth]), widest)
            seen = [screen_box(*camera_at(camera, k[0]), camera["lens"], size, box) for k in camera["keys"]]
            if all(s is None or s[2] < 0 or s[0] > 1 or s[3] < 0 or s[1] > 1 for s in seen):
                break
            x += 0.25
        out[(side, depth)] = round(x, 2)
    return out


def soft_finish(look: str) -> dict:
    """The finish a shot of that look is rendered with now: the one the settings choose (FINISHES), its name with
    it. Nothing for the classic finish, which is the soft look as it was, and for the toon look, which has none."""
    values = FINISHES.get(config.SCENE3D_FINISH) or {}
    return {"name": config.SCENE3D_FINISH, **values} if look == "soft" and values else {}


def plan_shot(shot: dict, models: dict, size: tuple[int, int], fps: int | None = None, says: dict | None = None,
              pictures: dict | None = None) -> dict:
    """A checked shot (clean_shot) worked out for a frame of `size`: everything the builder places and keys, and
    what shot_report reads. Nothing of a computer's own is in it but each model's file and its backdrop picture's
    (`pictures`: the edit's pictures by id, project_pictures). `says` is what its cast says (scene_lines): a mouth
    track by name, one letter per frame, which moves that character's mouth (D8)."""
    fps = fps or config.FPS
    upright = size[1] > size[0]
    sizes = {m["name"]: member_size(m, models[m["model"]]) for m in shot["cast"]}
    off: dict = {}
    for _ in range(2):   # the camera frames where the cast stands on the stage; the off marks then clear its frame
        moved, warnings = moves(shot, models, upright, fps, off)
        camera = camera_keys(shot, moved, sizes, upright, size, fps)
        if shot["camera"]["move"] == "follow":
            break   # (a camera that follows a character sees it wherever it waits)
        off = clear_of_frame(shot, camera, sizes, upright, size)
    cast, warnings = [], warnings + sitting(shot, models)
    for m in shot["cast"]:
        model = models[m["model"]]
        letters = (says or {}).get(m["name"]) or ""
        keys, bone = mouth_keys(model, letters, fps)
        talks = speaking(letters, fps) if model["roles"].get("talk") else None   # (its talk clip, beside a mouth that opens: TASK-138)
        holds = m.get("holds") and {"thing": m["holds"]["thing"], "bone": model["hands"][m["holds"]["hand"]],
                                    "colour": m["holds"].get("colour"), "size": round(HELD * model["height"], 3)}
        laid = strips(shot, m, model, moved[m["name"]]["walks"], fps, talks)
        cast.append({"name": m["name"], "file": model["file"], "height": model["height"], "box": model["box"],
                     "size": sizes[m["name"]], "clips": list(model["clips"]), "tint": model["tint"],
                     "colour": m.get("colour"), "pos": [[k[0], round(k[1], 3), round(k[2], 3)] for k in moved[m["name"]]["pos"]],
                     "yaw": turns(shot, m, moved, fps),
                     "strips": eased(laid, frame_at(shot["seconds"], fps), fps),
                     "holds": holds or None,
                     "walks": [{"to": " ".join(w["to"]), "from": round((w["start"] - 1) / fps, 2),
                                "until": round((w["end"] - 1) / fps, 2)} for w in moved[m["name"]]["walks"]],
                     "feels": own_faces(feelings(shot, m, fps), laid, model, fps) + keys, "says": letters, "bone": bone})
    stage = set_pieces(shot["stage"], upright, models)
    if shot["stage"].get("backdrop"):
        file = Path(pictures[shot["stage"]["backdrop"]])
        with Image.open(file) as img:
            stage["backdrop"] = dict(backdrop_place(camera, size, img.size), file=str(file))
    finish = soft_finish(shot["look"])
    return {"name": shot.get("name", ""), "size": list(size), "fps": fps,
            "frames": frame_at(shot["seconds"], fps) - 1, "seconds": shot["seconds"], "look": shot["look"],
            "stage": stage, "cast": cast, "camera": camera,
            "on": shot["camera"]["on"], "reach": 2 * SPACING[upright], "warnings": warnings} | ({"finish": finish} if finish else {})


# ---------------------------------------------------------------------------- the report
def _area(box: list) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def _overlap(a: list, b: list) -> float:
    return _area([max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])])


def shot_report(plan: dict) -> dict:
    """What a planned shot will show, by arithmetic: each character at the start, the middle and the end (its box
    in the frame as [left, top, right, bottom] from 0 to 1, how much of it is inside, who hides it), and what is
    worth fixing before a render, in words: {"seconds", "characters", "warnings"}. The judgement is Claude's and
    the creator's; a warning is only what the numbers show."""
    size, camera, frames = tuple(plan["size"]), plan["camera"], plan["frames"]
    moments = (("start", 1), ("middle", (frames + 1) // 2), ("end", frames))
    warnings, characters = list(plan["warnings"]), []
    watched = plan["on"] or [m["name"] for m in plan["cast"]]
    seen: dict = {}
    for m in plan["cast"]:
        rows = []
        for when, frame in moments:
            spot = at_frame(m["pos"], frame)
            cam, aim = camera_at(camera, frame)
            box = screen_box(cam, aim, camera["lens"], size, body_box(spot, m["size"]))
            inside = 0.0 if box is None or _area(box) <= 0 else _overlap(box, [0, 0, 1, 1]) / _area(box)
            staged = abs(spot[0]) <= plan["reach"] + 0.01
            seen[(m["name"], when)] = (box, on_screen(cam, aim, camera["lens"], size, (spot[0], spot[1], m["size"][2] / 2))[2])
            rows.append({"when": when, "seconds": round((frame - 1) / plan["fps"], 2),
                         "box": [round(v, 2) for v in box] if box else None, "inside": round(inside, 2)})
            if staged and m["name"] in watched and inside < 0.9:
                warnings.append(f"{m['name']} is {'out of' if inside < 0.05 else 'partly outside'} the frame at the {when} "
                                f"({inside:.0%} of it is inside): frame it wider, name it in camera.on, or move it")
            elif staged and m["name"] in watched and box and box[3] - box[1] < 0.12:
                warnings.append(f"{m['name']} is small in the frame at the {when} ({box[3] - box[1]:.0%} of its height): "
                                "name the characters in camera.on to frame them, not the whole stage")
        characters.append({"name": m["name"], "at": rows, "walks": m["walks"]})
    for when, _frame in moments:   # who hides whom: the nearer one's box over the farther one's
        for i, a in enumerate(plan["cast"]):
            for b in plan["cast"][i + 1:]:
                (box_a, deep_a), (box_b, deep_b) = seen[(a["name"], when)], seen[(b["name"], when)]
                if not box_a or not box_b:
                    continue
                back, front = (a, b) if deep_a > deep_b else (b, a)
                back_box = box_a if back is a else box_b
                share = _overlap(box_a, box_b) / _area(back_box) if _area(back_box) > 0 else 0
                if share > 0.5 and _overlap(back_box, [0, 0, 1, 1]) > 0:
                    warnings.append(f"{back['name']} is mostly hidden behind {front['name']} at the {when}: "
                                    "put them on different marks across, or bring one forward")
    for i, a in enumerate(plan["cast"]):   # who walks through whom: the same ground at the same time
        for b in plan["cast"][i + 1:]:
            for frame in range(1, frames + 1, max(1, plan["fps"] // 5)):
                pa, pb = at_frame(a["pos"], frame), at_frame(b["pos"], frame)
                if math.hypot(pa[0] - pb[0], pa[1] - pb[1]) < 0.35 * (a["size"][0] + b["size"][0]):
                    warnings.append(f"{a['name']} and {b['name']} are in the same place at {(frame - 1) / plan['fps']:.1f} s: "
                                    "one walks through the other (send one by another depth, or move one first)")
                    break
    report = {"seconds": plan["seconds"], "characters": characters, "warnings": list(dict.fromkeys(warnings))}
    if plan["stage"].get("clear"):
        report["layer"] = ("no place: the frames are clear where nothing stands, and its clip goes on Characters, over "
                           "what the edit has on Background at that time")
    return report


# ----------------------------------------------------------------------------
# Rendering. Blender renders a planned shot frame by frame as pictures, each written beside its name and renamed
# when whole, so a run that was stopped or failed goes on from its last finished frame. FFmpeg then makes the clip
# once, with the app's own encoder settings. A shot is rendered once: its clip is kept by a key of what shapes it.
# ----------------------------------------------------------------------------
def clip_name(plan: dict) -> str:
    """A rendered shot's file in its work folder: a layer's (no place) keeps its transparency, as VP9."""
    return "clip.webm" if plan["stage"].get("clear") else "clip.mp4"


LAYER_ENCODE = ["-c:v", "libvpx-vp9", "-crf", "24", "-b:v", "0", "-deadline", "good", "-cpu-used", "4", "-row-mt", "1",
                "-auto-alt-ref", "0", "-g", "30"]   # a layer's clip: VP9 keeps transparency (not with alt-ref frames); a key frame a second, for seeking
COST_TASK = "scene3d"       # how a render is recorded in costs.json (free, on this computer: its frames and seconds)
DRAFT_SIDE, DRAFT_SAMPLES = 640, 4   # a draft: this many pixels on the longer side, and passes over each frame
_signatures: dict = {}


def render_quality(kind: str, size: tuple[int, int]) -> dict:
    """How a shot is rendered: "final" in the frame's own size with the settings' passes and step, or "draft",
    small and rough, to see it in seconds. A final has two levels (SCENE3D_LEVEL): standard, with the settings'
    passes, and high, with HIGH_SAMPLES of them (never fewer than standard's); a high one says so ("level")."""
    if kind == "final":
        high = config.SCENE3D_LEVEL == "high"
        return {"kind": "final", "size": [int(size[0]), int(size[1])],
                "samples": max(HIGH_SAMPLES, int(config.SCENE3D_SAMPLES)) if high else int(config.SCENE3D_SAMPLES),
                "step": int(config.SCENE3D_STEP)} | ({"level": "high"} if high else {})
    grow = DRAFT_SIDE / max(size)
    return {"kind": "draft", "size": [max(2, round(size[0] * grow / 2) * 2), max(2, round(size[1] * grow / 2) * 2)],
            "samples": DRAFT_SAMPLES, "step": 1}


def model_signature(path: Path) -> str:
    """What a model file holds, as a short hash (worked out once per file, until the file changes)."""
    stat = Path(path).stat()
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    if key not in _signatures:
        digest = hashlib.sha256()
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                digest.update(block)
        _signatures[key] = digest.hexdigest()[:20]
    return _signatures[key]


def shot_key(plan: dict, quality: dict) -> str:
    """What a render is made of: everything the builder places and keys, each model file's contents, the builder
    itself (a changed builder renders anew), the size, passes and step, and Blender's version to the minor. The
    same key means the same clip."""
    cast = [{k: v for k, v in m.items() if k not in ("file", "walks")} | {"model": model_signature(m["file"])}
            for m in plan["cast"]]
    stage, behind = plan["stage"], plan["stage"].get("backdrop")
    if any(i.get("file") for i in stage["items"]):   # (a model that stands in the set: what its file holds, not where it is)
        stage = dict(stage, items=[{k: v for k, v in i.items() if k != "file"} | {"model": model_signature(i["file"])} if i.get("file") else i
                                   for i in stage["items"]])
    if behind:
        stage = dict(stage, backdrop={k: v for k, v in behind.items() if k != "file"} | {"picture": model_signature(behind["file"])})
    raw = json.dumps([model_signature(BLENDER_SCRIPTS / "build_scene.py"), stage, cast, plan["camera"], plan["frames"], plan["fps"], plan["look"],
                      quality["size"], quality["samples"], quality["step"],
                      ".".join(blender_status()["version"].split(".")[:2])]
                     + ([model_signature(plan["blend"])] if plan.get("blend") else [])   # (from its own Blender file: what the file holds)
                     + ([plan["finish"]] if plan.get("finish") and not plan.get("blend") else []), sort_keys=True)   # (the soft look's finish, when it is not the one it had)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def frame_seconds(size: tuple[int, int] | list, samples: int, entries: list[dict] | None = None) -> float:
    """About how long one frame takes to render here: the average of this computer's latest recorded renders at
    that size and number of passes; else of its latest at that number of passes at any other size, by their
    pixels (a frame's time follows its pixels closely: 1.7, 3.2 and 7.3 s at 1080p, 1440p and 4K, measured for
    docs/HIDEF_PLAN.md); else of its latest at the nearest other number of passes, by their pixels and by their
    passes with PASS_BASE more (the first High final is estimated from the standard ones: TASK-142); else a guess
    (a second for 1920x1080 at 16 passes, by pixels and passes)."""
    w, h = size
    known = [e for e in (costs.all_costs() if entries is None else entries)
             if e.get("task") == COST_TASK and e.get("frames") and e.get("seconds") and e.get("samples")
             and isinstance(e.get("size"), list) and len(e["size"]) == 2 and e["size"][0] * e["size"][1] > 0]
    timed = [e for e in known if e["samples"] == samples]
    found = [e for e in timed if e["size"] == [w, h]][-10:]
    if found:
        return sum(e["seconds"] for e in found) / sum(e["frames"] for e in found)
    if not timed and known:
        near = min({e["samples"] for e in known}, key=lambda n: (abs(math.log(n / samples)), n))
        timed = [e for e in known if e["samples"] == near]
        timed = [e for e in timed if e["size"] == [w, h]] or timed
    if timed:
        timed = timed[-10:]
        return max(0.05, sum(e["seconds"] for e in timed)
                   / sum(e["frames"] * e["size"][0] * e["size"][1] * (e["samples"] + PASS_BASE) for e in timed)
                   * w * h * (samples + PASS_BASE))
    return max(0.05, (w * h) / (1920 * 1080) * samples / 16)


def render_seconds(frames: int, quality: dict, entries: list[dict] | None = None) -> float:
    """About how long rendering a shot of `frames` frames takes: its frames, and Blender's start."""
    return 8 + math.ceil(frames / quality["step"]) * frame_seconds(quality["size"], quality["samples"], entries)


def builder_plan(plan: dict) -> dict:
    """What the builder is given of a planned shot: all that it places and keys; or, for a shot rendered from its
    own Blender file (plan["blend"], TASK-127), the file to open and what its frames must be."""
    if plan.get("blend"):
        return {"open": str(plan["blend"]), "fps": plan["fps"], "frames": plan["frames"],
                "stage": {"clear": bool(plan["stage"].get("clear"))}}
    return {k: plan[k] for k in ("fps", "frames", "stage", "cast", "camera", "look", "finish") if k != "finish" or plan.get(k)}


def render_frames(plan: dict, folder: Path, quality: dict, which: list[int], what: str, on_progress=None,
                  stop: threading.Event | None = None) -> dict:
    """Have Blender render the frames `which` of a planned shot into `folder` as f00001.png, f00002.png… in that
    order, leaving alone the ones already there: {"files", "rendered", "seconds", "renderer"}. `on_progress(done,
    of)` is called as frames finish. What was rendered is recorded even when the run is stopped or fails."""
    folder.mkdir(parents=True, exist_ok=True)
    for part in folder.glob("*.part"):
        part.unlink()
    files = [folder / f"f{k:05d}.png" for k in range(1, len(which) + 1)]
    had = sum(f.exists() for f in files)
    out = {"files": files, "rendered": 0, "seconds": 0.0, "renderer": ""}
    if had == len(files):
        return out
    builder = builder_plan(plan)
    # (only the frames not yet there: a run that was stopped or failed goes on from them)
    builder.update(size=quality["size"], samples=quality["samples"], had=had,
                   render=[[n, str(f)] for n, f in zip(which, files) if not f.exists()])
    job = folder / "job.json"
    common.save_json(job, for_blender({"plans": [builder]}))

    def line(text: str) -> None:
        m = re.match(r"MVG frame (\d+) (\d+)", text)
        if m and on_progress:
            on_progress(int(m.group(1)), int(m.group(2)))

    began = time.monotonic()   # (not the clock: a computer that slept meanwhile did not render then)
    try:
        said = run_blender("build_scene.py", [job], timeout=None, on_line=line, stop=stop,
                           stall=config.SCENE3D_STALL * 60)
        m = re.search(r"^MVG renderer: (.*)$", said, re.M)
        out["renderer"] = m.group(1).strip() if m else ""
    finally:
        job.unlink(missing_ok=True)
        out["rendered"], out["seconds"] = sum(f.exists() for f in files) - had, round(time.monotonic() - began, 1)
        if out["rendered"]:
            costs.record_cost(costs.LOCAL_SERVICE, COST_TASK, what, 0.0, frames=out["rendered"], seconds=out["seconds"],
                              size=list(quality["size"]), samples=quality["samples"])
    missing = [f.name for f in files if not f.exists()]
    if missing:
        raise RuntimeError(f"Blender finished without {len(missing)} of {len(files)} frames ({missing[0]}…)")
    return out


def encode_frames(folder: Path, count: int, fps: int, step: int, frames: int, out: Path) -> None:
    """The clip of a shot's rendered frames (f00001.png… in `folder`): H.264 with the app's encoder settings and
    colour tags, `frames` frames long; with a step of 2 each rendered frame is shown twice. A .webm is a layer's
    clip: VP9 with the frames' transparency, which the compositor and the browsers that draw it keep."""
    part = out.with_name(out.name + ".part")
    frames_in = ["ffmpeg", "-y", "-v", "error", "-framerate", f"{fps}/{step}", "-start_number", "1", "-i", folder / "f%05d.png"]
    if out.suffix == ".webm":
        vf = f"scale=out_color_matrix=bt709:out_range=tv,format=yuva420p,{render.TAG_BT709}"
        common.run([*frames_in, "-vf", vf, "-an", *LAYER_ENCODE, "-r", fps, "-frames:v", frames, "-f", "webm", part])
    else:
        vf = f"scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,{render.TAG_BT709}"
        common.run([*frames_in, "-vf", vf, "-an", *config.ENCODE, "-frames:v", frames, "-f", "mp4", part])
    part.replace(out)


def render_shot(plan: dict, work: Path, quality: dict, on_progress=None, stop: threading.Event | None = None) -> dict:
    """The clip of a planned shot at a quality, rendered unless it is already in `work` (a folder of clips kept by
    their keys): {"file", "key", "cached", "rendered" (frames rendered now), "seconds" (they took), "renderer"}.
    A stopped or failed render keeps its frames in `work`, and the next call goes on from them."""
    key = shot_key(plan, quality)
    clip = Path(work) / key / clip_name(plan)
    if clip.exists():
        return {"file": clip, "key": key, "cached": True, "rendered": 0, "seconds": 0.0, "renderer": ""}
    which = list(range(1, plan["frames"] + 1, quality["step"]))
    folder = clip.parent / "frames"
    name = plan.get("name") or "a 3D shot"
    made = render_frames(plan, folder, quality, which, f"{name}: {len(which)} frames at {quality['size'][0]}x"
                         f"{quality['size'][1]}, {quality['samples']} passes", on_progress, stop)
    encode_frames(folder, len(which), plan["fps"], quality["step"], plan["frames"], clip)
    shutil.rmtree(folder, ignore_errors=True)
    return {"file": clip, "key": key, "cached": False, "rendered": made["rendered"], "seconds": made["seconds"],
            "renderer": made["renderer"]}


def render_stills(plan: dict, work: Path, quality: dict, which: list[int], stop: threading.Event | None = None) -> list[Path]:
    """A few frames of a planned shot as pictures, to look at before a render (kept by the shot's key, so asking
    again renders nothing)."""
    folder = Path(work) / shot_key(plan, quality) / ("stills-" + "-".join(str(n) for n in which))
    name = plan.get("name") or "a 3D shot"
    return render_frames(plan, folder, quality, which, f"{name}: {len(which)} frames to look at", stop=stop)["files"]


# ----------------------------------------------------------------------------
# 3D characters in an edit (TASK-117). A .glb file joins an edit as an asset of the kind "model": its file, what
# Blender read in it and its portrait are kept together in editor/models/. It has a name and a voice like any
# character, is never placed on a track, and is cast in 3D shots by its asset id.
# ----------------------------------------------------------------------------
MODELS_DIR = "models"                    # in a project's editor/ folder: <asset id>.glb, .json (as inspected), .png (portrait)
MODEL_MAX_BYTES = 50 * 1024 * 1024
LICENCES = {"own": "Your own model", "cc0": "Free to use, no credit needed (CC0)", "credit": "Free to use with credit"}
SAMPLE_NAME = "Robot"
SAMPLE_CREDIT = "RobotExpressive by Tomás Laulhé (Quaternius), changes by Don McCurdy (CC0)"


def clean_licence(licence: str, credit: str = "") -> tuple[str, str]:
    """How a model may be used, as asked at its import: (one of LICENCES, the credit's line), or ValueError."""
    licence, credit = str(licence or "").strip().lower(), " ".join(str(credit or "").split())[:200]
    if licence not in LICENCES:
        raise ValueError("Say how the model may be used: it is your own (own), free to use without credit (cc0), or "
                         "free to use with credit (credit, with the credit's line)")
    if licence == "credit" and not credit:
        raise ValueError("Give the credit's line as the model's page asks for it (its name, its maker and its licence)")
    return licence, credit if licence == "credit" else ""


def licence_text(licence: str, credit: str = "") -> str:
    """How a model file of the creator's may be used, as its provenance says it (clean_licence's answer)."""
    return ("Your own 3D model" if licence == "own"
            else "3D model · free to use, no credit needed (CC0)" if licence == "cc0" else f"3D model · {credit}")


def check_glb(src: Path, shown: str) -> None:
    """ValueError unless `src` is a .glb file small enough to be a 3D character (`shown`: its name in the message)."""
    if src.suffix.lower() != ".glb":
        raise ValueError("A 3D character is a .glb file (glTF binary, the format most free character packs offer)")
    size = src.stat().st_size
    if size > MODEL_MAX_BYTES:
        raise ValueError(f"{shown} is {size / 1e6:.0f} MB; a 3D character can be up to {MODEL_MAX_BYTES // (1024 * 1024)} MB")
    with open(src, "rb") as f:
        if f.read(4) != b"glTF":
            raise ValueError(f"{shown} is not a .glb file (it does not start as one)")


def inspect_model(model: Path, details: Path, portrait: Path | None = None) -> dict:
    """What Blender reads in a .glb (videogen/blender/inspect_model.py), kept in `details`; with `portrait`, a
    picture of it on a transparent background."""
    run_blender("inspect_model.py", [model, details] + ([portrait] if portrait else []), timeout=300)
    return common.load_json(details)


def model_meta(inspected: dict) -> str:
    """A 3D character's second line in the bin: "3D character · 14 clips · 3 expressions"."""
    clips, faces = len(inspected.get("clips") or []), len(inspected.get("expressions") or [])
    if not clips:
        return "3D item · it has no movement clips, so it stands still"
    return (f"3D character · {clips} clip{'' if clips == 1 else 's'}"
            + (f" · {faces} expression{'' if faces == 1 else 's'}" if faces else ""))


def model_files(project: Path, asset: dict) -> tuple[Path, Path, Path]:
    """A 3D character's file, what Blender read in it, and its portrait."""
    glb = Path(project) / asset["file"]
    return glb, glb.with_suffix(".json"), glb.with_suffix(".png")


def add_model(project: Path, src: Path | None, name: str = "", licence: str = "own", credit: str = "",
              built: bool = False, prov: dict | None = None, item: bool = False) -> tuple[str, dict]:
    """A .glb file added to the project's edit as a 3D character (a new revision): copied into editor/models/,
    read by Blender (its clips, expressions and size) and given a portrait. Without `src`, the sample robot that
    comes with the app, which needs no reading. `built`: the file is one Claude built from shapes (build_model),
    so it is AI-generated; with `item` it is a thing for a set (build_object), which may be smaller and larger
    than a character. `prov`: what its provenance says in place of "your file" (a character made from a
    picture, picture_model). Returns the asset id and the saved document; ValueError says what is wrong with the
    file."""
    project = Path(project)
    sample = src is None
    licence, credit = ("cc0", "") if sample else clean_licence(licence, credit)
    src = ASSETS / "RobotExpressive.glb" if sample else Path(src)
    shown = " ".join(str(name or "").split())[:80] or (SAMPLE_NAME if sample else src.stem)
    check_glb(src, shown)
    aid = editor.new_id()
    folder = project / editor.EDITOR_DIR / MODELS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    glb, details, portrait = model_files(project, {"file": (folder / f"{aid}.glb").relative_to(project).as_posix()})
    try:
        shutil.copy2(src, glb)
        if sample:
            shutil.copy2(src.with_suffix(".json"), details)
            shutil.copy2(src.with_suffix(".png"), portrait)
            inspected = common.load_json(details)
        else:
            inspected = inspect_model(glb, details, portrait)
        if not inspected.get("triangles") or not inspected.get("box"):
            raise ValueError("there is no shape in it")
        if built:   # it stands as tall as it was built, so a small character is small beside a grown one
            tall = inspected["box"]["max"][2] - inspected["box"]["min"][2]
            low, high = OBJECT_TALL if item else SHAPED_TALL
            inspected["height"] = round(min(high, max(low, tall)), 3)
            common.save_json(details, inspected)
        with editor.editor_lock(project):
            doc = editor.load_document(project)
            if doc is None:
                raise ValueError("this video has no edit yet; open the editor first")
            text = ("Sample character · " + SAMPLE_CREDIT if sample
                    else f"3D {'item' if item else 'character'} · built from shapes by {SHAPED_BY} · AI-generated" if built
                    else licence_text(licence, credit))
            doc["assets"][aid] = {
                "kind": "model", "added": editor.now_stamp(), "file": glb.relative_to(project).as_posix(), "name": shown,
                "meta": model_meta(inspected),
                "prov": {"provider": "MyVideoGen" if sample else SHAPED_BY if built else "Your file",
                         "chosen": "sample" if sample else "ai" if built else "upload",
                         "license": LICENCES[licence], "credit": credit, "text": text}
                | ({"ai": {"model": SHAPED_BY, "built": True}} if built else {}) | (prov or {})}
            doc = editor.save_document(project, doc, None)
    except Exception as e:
        for path in (glb, details, portrait):
            path.unlink(missing_ok=True)
        raise ValueError(f"Could not add {shown} as a 3D character ({str(e)[:300]})") from None
    clips = [c["name"] for c in inspected.get("clips") or []]
    common.log(f"3D character {shown} added: {len(clips)} clips ({', '.join(clips) or 'none, it stands still'})"
               + (f"; expressions {', '.join(inspected['expressions'])}" if inspected.get("expressions") else ""))
    return aid, doc


# ----------------------------------------------------------------------------
# Characters made of basic shapes (TASK-124). Claude writes one as parts: a body, a head, and one arm, hand, leg
# and foot, which the app makes for both sides. Each part is a few shapes and turns about its joint. The app lays
# the bones from joint to joint and makes the clips (plan_shaped), Blender writes the .glb
# (videogen/blender/make_model.py), and from there it is a 3D character like any other (add_model). It is written
# as its picture is seen, standing with its arms down: x to the right (its own left), y up, z to the front.
# ----------------------------------------------------------------------------
SOLIDS = ("ball", "box", "tube", "cone")
LIMBS = ("arm", "hand", "leg", "foot")   # given for one side, made for both
SHAPED_PARTS = ("body", "head") + LIMBS
SHAPED_BY = "Claude"                     # what the provenance names as the maker (as drawing.DRAW_MODEL)
MAX_SOLIDS = 24                          # shapes in one part
SHAPED_TALL = (0.5, 4.0)                 # how tall a built character may stand on the stage, in its units (a grown one is 2)
STEP_ANGLE, STEP_SECONDS, STEP_LIFT = 24.0, 0.8, 0.06   # a walking leg swings this far each way from under its hip; two steps' seconds; how high a foot is lifted, of the leg
_Place = Annotated[float, Field(ge=-20, le=20)]
_Size = Annotated[float, Field(ge=0.005, le=20)]
_Turn = Annotated[float, Field(ge=-360, le=360)]


class Solid(_Part):
    shape: Literal[SOLIDS]
    at: tuple[_Place, _Place, _Place]                # its middle
    size: tuple[_Size, _Size, _Size]                 # across, tall and deep, before it is turned
    colour: str = Field(pattern=COLOUR)
    turn: tuple[_Turn, _Turn, _Turn] = (0, 0, 0)     # degrees about x, then y, then z
    mouth: bool = False


class ShapedPart(_Part):
    shapes: list[Solid] = Field(min_length=1, max_length=MAX_SOLIDS)
    joint: tuple[_Place, _Place, _Place] | None = None


class Shaped(_Part):
    name: str = Field(min_length=1, max_length=80)
    parts: dict[Literal[SHAPED_PARTS], ShapedPart]

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return " ".join(v.split()) if isinstance(v, str) else v


def clean_shaped(data) -> dict:
    """A character made of shapes as it is built, every default filled in, or ValueError naming what is wrong and
    where."""
    if not isinstance(data, dict):
        raise ValueError("A character to build is an object with name and parts")
    try:
        made = Shaped.model_validate(_unset(data))
    except ValidationError as e:
        problems = [f"{'.'.join(str(p) for p in err['loc']) or 'character'}: {err['msg'].removeprefix('Value error, ')}"
                    for err in e.errors()[:6]]
        raise ValueError("The character was not built: " + "; ".join(problems)) from None
    if "body" not in made.parts:
        raise ValueError("The character was not built: parts.body: a character needs a body (its other parts follow it)")
    return made.model_dump()


def solid_box(s: dict) -> tuple[list, list]:
    """The box a shape fills, its turn counted (a turned ball's is taken as its box's: a little large)."""
    (ca, sa), (cb, sb), (cc, sc) = ((math.cos(math.radians(t)), math.sin(math.radians(t))) for t in s["turn"])
    rows = ((cb * cc, sa * sb * cc - ca * sc, ca * sb * cc + sa * sc),
            (cb * sc, sa * sb * sc + ca * cc, ca * sb * sc - sa * cc), (-sb, sa * cb, ca * cb))
    half = [sum(abs(rows[k][i]) * s["size"][i] / 2 for i in range(3)) for k in range(3)]
    return [s["at"][k] - half[k] for k in range(3)], [s["at"][k] + half[k] for k in range(3)]


def plan_shaped(d: dict, fps: int | None = None) -> dict:
    """What make_model.py builds for a character made of shapes (clean_shaped), in Blender's axes (x to the
    character's left, y behind it, z up): every shape with the bone it follows, a limb's on both sides; the bones,
    from joint to joint; and the clips, each a pose for every frame: {bone: [its turn about x, y and z in degrees,
    its move along x, y and z]}, about the bone's joint. A walking foot is on the ground for half of its step and
    goes back evenly under the hip meanwhile, so the walk has a pace and the feet do not slide at it."""
    fps, parts = fps or config.FPS, d["parts"]
    boxes = {}
    for part, p in parts.items():
        reach = [solid_box(s) for s in p["shapes"]]
        boxes[part] = ([min(lo[k] for lo, _ in reach) for k in range(3)], [max(hi[k] for _, hi in reach) for k in range(3)])
    tall = max(hi[1] for _, hi in boxes.values()) - min(lo[1] for lo, _ in boxes.values())

    def end(part: str, top: bool) -> list:   # the middle of a part's top or bottom
        lo, hi = boxes[part]
        return [(lo[0] + hi[0]) / 2, hi[1] if top else lo[1], (lo[2] + hi[2]) / 2]

    def as_built(place: list, flip: int = 1) -> list:   # a place as written, in Blender's axes; `flip` -1 for the other side
        return [round(flip * place[0], 4), round(-place[2], 4), round(place[1], 4)]

    # Where each part turns: as given, else a head about its bottom and any other part about its top
    joint = {part: list(p["joint"] or end(part, part != "head")) for part, p in parts.items()}
    if not parts["body"]["joint"]:   # a body turns about its hips: as high as its legs begin
        joint["body"] = end("body", False)[:1] + [joint["leg"][1] if "leg" in parts else boxes["body"][0][1]] + end("body", False)[2:]
    if "foot" in parts and "leg" in parts and not parts["foot"]["joint"]:   # an ankle is under its leg
        joint["foot"] = [end("leg", False)[0], boxes["foot"][1][1], end("leg", False)[2]]
    given = {part: 1 if joint[part][0] >= 0 else -1 for part in LIMBS if part in parts}   # the side a limb was written on
    bones = {}

    def bone(name: str, head: list, tail: list, parent: str | None, flip: int = 1) -> None:
        if math.dist(head, tail) < 0.02 * tall:   # (a part as flat as its joint: a short bone the way it would point)
            tail = [head[0], head[1] + (0.05 if name in ("Hips", "Body", "Head") else -0.05) * tall, head[2]]
        bones[name] = {"head": as_built(head, flip), "tail": as_built(tail, flip), "parent": parent}

    hips = joint["body"]
    bone("Hips", hips, [hips[0], hips[1] + 0.08 * tall, hips[2]], None)
    bone("Body", hips, joint["head"] if "head" in parts else end("body", True), "Hips")
    if "head" in parts:
        bone("Head", joint["head"], [joint["head"][0], boxes["head"][1][1], joint["head"][2]], "Body")
    for side, m in (("L", 1), ("R", -1)):
        for upper, lower, parent in (("arm", "hand", "Body"), ("leg", "foot", "Hips")):
            limb = f"{upper.capitalize()}.{side}"
            if upper in parts:
                bone(limb, joint[upper], end(upper, False), parent, m * given[upper])
            flip = m * given[lower if lower in parts else upper] if lower in parts or upper in parts else 1
            if lower in parts:   # (a thing is held at a hand's middle; a foot points to its toes)
                lo, hi = boxes[lower]
                tail = [joint[lower][0], lo[1], hi[2]] if lower == "foot" else [(lo[k] + hi[k]) / 2 for k in range(3)]
                bone(f"{lower.capitalize()}.{side}", joint[lower], tail, limb if upper in parts else parent, flip)
            elif upper in parts:   # the limb's end: a hand to hold a thing with, a foot to measure a step by
                tail = end(upper, False)
                bone(f"{lower.capitalize()}.{side}", [tail[k] + 0.2 * (joint[upper][k] - tail[k]) for k in range(3)], tail, limb, flip)
            if lower == "hand" and f"Hand.{side}" in bones:
                # (a .glb keeps where a bone begins, not where it ends: Blender ends a hand at the joint after it,
                # and a thing is held at a hand's end)
                bone(f"Grip.{side}", tail, [tail[0], tail[1] - 0.05 * tall, tail[2]], f"Hand.{side}", flip)

    shapes = []
    for part, p in parts.items():
        for side, m in (("L", 1), ("R", -1)) if part in LIMBS else (("", 1),):
            flip = m * given[part] if part in LIMBS else 1
            for s in p["shapes"]:
                (w, h, deep), (about_x, about_y, about_z) = s["size"], s["turn"]
                made = {"shape": s["shape"], "bone": part.capitalize() + (f".{side}" if side else ""),
                        "colour": s["colour"].lower(), "at": as_built(s["at"], flip), "size": [w / 2, deep / 2, h / 2],
                        "turn": [about_x, -flip * about_z, flip * about_y]}   # (Blender's XZY order: about x, then up, then the front)
                if s["mouth"]:   # how its own shape grows: open is tall, round is narrow and tall
                    made["mouth"] = {"open": [1, 1, round(max(1.0, 0.7 * w / h), 3)],
                                     "round": [0.55, 1, round(max(1.0, 0.55 * w / h), 3)]}
                shapes.append(made)

    clips = []

    def clip(name: str, seconds: float, pose) -> None:
        frames = round(seconds * fps)
        clips.append({"name": name, "frames": frames, "poses": [
            {b: [round(x, 3) for x in (list(v) + [0, 0, 0])[:6]] for b, v in pose(i / frames).items() if b in bones}
            for i in range(frames + 1)]})

    def swing(t: float) -> float:
        return math.sin(2 * math.pi * t)

    nods = "Head" if "head" in parts else "Body"
    clip("Idle", 2.0, lambda t: {"Body": [1.5 * swing(t), 0, 0], "Head": [-1.5 * swing(t), 0, 0],
                                 "Arm.L": [0, -3 - 2 * swing(t), 0], "Arm.R": [0, 3 + 2 * swing(t), 0]})
    clip("Talk", 1.0, lambda t: {nods: [3 * swing(2 * t), 0, 3 * swing(t)],
                                 "Arm.L": [-7 * swing(t), -5, 0], "Arm.R": [7 * swing(t), 5, 0]})
    clip("Yes", 1.2, lambda t: {nods: [(14 if nods == "Head" else 8) * abs(swing(t)), 0, 0]})
    if "arm" in parts:
        def wave(t: float) -> dict:   # its right arm up and out, then to and fro
            up = min(1.0, t / 0.2, (1 - t) / 0.2)
            up = up * up * (3 - 2 * up)
            return {"Arm.R": [0, (150 + 18 * math.sin(6 * math.pi * t)) * up, 0], "Body": [0, -2 * up, 0]}
        clip("Wave", 1.6, wave)

    # A leg from its hip to its ankle: how long, and how far forwards it leans as it stands
    ankle = joint["foot"] if "foot" in parts else end("leg", False) if "leg" in parts else None
    leg = math.hypot(joint["leg"][1] - ankle[1], ankle[2] - joint["leg"][2]) if "leg" in parts else 0.0
    stands = math.atan2(ankle[2] - joint["leg"][2], joint["leg"][1] - ankle[1]) if leg else 0.0
    steps = "leg" if leg >= 0.05 * tall else "foot" if "foot" in parts else ""
    stride = leg * math.sin(math.radians(STEP_ANGLE)) if steps == "leg" else \
        (boxes["foot"][1][2] - boxes["foot"][0][2]) / 2 if steps else 0.0   # half a step: what a foot goes forwards and back of its hip

    def walk(t: float) -> dict:
        pose = {"Arm.L": [20 * math.cos(2 * math.pi * t), 0, 0], "Arm.R": [-20 * math.cos(2 * math.pi * t), 0, 0]}
        if not steps:   # nothing to step with: it rocks from side to side
            return pose | {"Body": [0, 6 * swing(t), 0]}
        pose["Body"] = [0, 0, 4 * math.cos(2 * math.pi * t)]
        for side, p in (("L", t % 1), ("R", (t + 0.5) % 1)):
            down = p < 0.5   # on the ground it goes back evenly; in the air it comes forwards
            across, lift = (1 - 4 * p, 0.0) if down else (-math.cos(math.pi * (2 * p - 1)), math.sin(math.pi * (2 * p - 1)))
            if steps == "leg":
                lean = math.asin(across * stride / leg)   # the leg's angle forwards of straight down
                pose[f"Leg.{side}"] = [-math.degrees(lean - stands), 0, 0, 0, 0, lift * STEP_LIFT * leg]
                pose[f"Foot.{side}"] = [math.degrees(lean - stands), 0, 0]   # (its foot stays flat)
                if down:   # the hips are as high as the leg on the ground holds them
                    pose["Hips"] = [0, 0, 0, 0, 0, leg * (math.cos(lean) - math.cos(stands))]
            else:
                pose[f"Foot.{side}"] = [0, 0, 0, 0, -across * stride, lift * 0.3 * stride]
        return pose

    clip("Walking", STEP_SECONDS, walk)
    return {"name": d["name"], "fps": fps, "shapes": shapes, "bones": bones, "clips": clips}


def build_model(project: Path, spec) -> tuple[str, dict]:
    """A character made of basic shapes (clean_shaped) built by Blender and added to the project's edit as a 3D
    character (add_model: a new revision). Returns the asset id and the saved document; ValueError says what is
    wrong with it."""
    d = clean_shaped(spec)
    with tempfile.TemporaryDirectory() as tmp:
        plan, glb = Path(tmp) / "plan.json", Path(tmp) / "built.glb"
        common.save_json(plan, plan_shaped(d))
        try:
            run_blender("make_model.py", [plan, glb], timeout=300)
        except RuntimeError as e:
            raise ValueError(f"Could not build {d['name']} ({str(e)[-300:]})") from None
        return add_model(project, glb, d["name"], built=True)


# ----------------------------------------------------------------------------
# Things made of basic shapes (TASK-139): what a place lacks (a fountain, a cake, a boat), built as a character is
# (the same shapes, Blender, a .glb) but as one piece with no clips, so it stands still: a 3D item, which a shot
# stands in its set by its id (stage.items: model). Any other 3D model of the edit stands in a set the same way.
# ----------------------------------------------------------------------------
MAX_OBJECT_SOLIDS = 60       # shapes in one thing
OBJECT_TALL = ITEM_TALL      # how tall a built thing may stand on the stage, in its units


class ShapedObject(_Part):
    name: str = Field(min_length=1, max_length=80)
    shapes: list[Solid] = Field(min_length=1, max_length=MAX_OBJECT_SOLIDS)

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return " ".join(v.split()) if isinstance(v, str) else v


def clean_object(data) -> dict:
    """A thing made of shapes as it is built, every default filled in, or ValueError naming what is wrong and
    where. (It has no mouth: a shape marked as one is a shape like the others.)"""
    if not isinstance(data, dict):
        raise ValueError("A thing to build is an object with name and shapes")
    try:
        made = ShapedObject.model_validate(_unset(data)).model_dump()
    except ValidationError as e:
        problems = [f"{'.'.join(str(p) for p in err['loc']) or 'object'}: {err['msg'].removeprefix('Value error, ')}"
                    for err in e.errors()[:6]]
        raise ValueError("The object was not built: " + "; ".join(problems)) from None
    for s in made["shapes"]:
        s["mouth"] = False
    return made


def plan_object(d: dict) -> dict:
    """What make_model.py builds for a thing made of shapes (clean_object): its shapes as one part on one bone,
    as a character's body is laid (plan_shaped), and no clips."""
    return dict(plan_shaped({"name": d["name"], "parts": {"body": {"shapes": d["shapes"], "joint": None}}}), clips=[])


def build_object(project: Path, spec) -> tuple[str, dict]:
    """A thing made of basic shapes (clean_object) built by Blender and added to the project's edit as a 3D item
    (add_model: a new revision). Returns the asset id and the saved document; ValueError says what is wrong with
    it."""
    d = clean_object(spec)
    with tempfile.TemporaryDirectory() as tmp:
        plan, glb = Path(tmp) / "plan.json", Path(tmp) / "built.glb"
        common.save_json(plan, plan_object(d))
        try:
            run_blender("make_model.py", [plan, glb], timeout=300)
        except RuntimeError as e:
            raise ValueError(f"Could not build {d['name']} ({str(e)[-300:]})") from None
        return add_model(project, glb, d["name"], built=True, item=True)


# ----------------------------------------------------------------------------
# A 3D character from a picture (TASK-125): a picture of the edit goes to one of fal.ai's picture-to-3D models
# (config.AI_MODEL3D_MODEL, priced at AI_MODEL3D_COST) and its answer joins the edit as a 3D character. Only some
# models give a skeleton (Meshy), and then its walk and its run come as files of their own, which Blender joins to
# the character (videogen/blender/join_clips.py). A model without a skeleton stands and slides.
# ----------------------------------------------------------------------------
MODEL3D_CLIPS = (("Walking", "walking_glb"), ("Running", "running_glb"))   # a clip's name here, and where Meshy's answer has it
MODEL3D_MINUTES = 30   # how long the service is waited for (a textured character with a skeleton takes a few minutes)


def model3d_request(model: str, url: str) -> dict:
    """What a picture-to-3D model is asked for the picture at `url`: the families name the picture differently,
    and Meshy is asked for a skeleton too (it stands with its arms a little out, as a skeleton is fitted best)."""
    if "meshy" in model:
        return {"image_url": url, "pose_mode": "a-pose", "enable_rigging": True}
    if "hunyuan" in model:
        return {"input_image_url": url} | ({"textured_mesh": True} if model.endswith("hunyuan3d/v2") else {})
    return {"image_url": url}


def model3d_files(answer: dict) -> tuple[str, dict]:
    """Where a picture-to-3D model's answer has the character as a .glb (the one with a skeleton when there is
    one; "" when it has none), and its clips that came as files of their own, by the name each gets here."""
    def link(file) -> str:
        return str(file.get("url") or "") if isinstance(file, dict) else ""

    character = next((u for u in map(link, (answer.get("rigged_character_glb"), answer.get("model_glb"),
                                            (answer.get("model_urls") or {}).get("glb"), answer.get("model_mesh"))) if u), "")
    moves = answer.get("basic_animations") or {}
    return character, {name: link(moves.get(key)) for name, key in MODEL3D_CLIPS if link(moves.get(key))}


def picture_model(project: Path, source: str, name: str = "", job_id: str | None = None, progress=None) -> str:
    """A picture of the edit made into a 3D character by fal.ai (config.AI_MODEL3D_MODEL): the picture is
    uploaded, the answer's files are downloaded, its clips are joined to it, and it joins the edit like any 3D
    character (add_model: one revision), marked AI-generated. The spend is recorded as soon as the service has
    answered. What was paid for is not lost: when a later step fails, the downloaded files stay in the video's
    uploads folder and the error says where. Returns the new asset id."""
    project = Path(project)
    doc = editor.load_document(project)
    if doc is None:
        raise RuntimeError("This video has no edit yet")
    picture = doc["assets"].get(source or "")
    if not picture or picture["kind"] != "image":
        raise RuntimeError("Only a picture of the edit can be made into a 3D character")
    of = picture.get("name") or "a picture"
    shown = " ".join(str(name or "").split())[:80] or f"{Path(of).stem[:70]} in 3D"
    model = config.AI_MODEL3D_MODEL

    def step(what: str, n: int) -> None:
        if progress:
            progress(what, n, 4)

    step("Uploading the picture", 1)
    url = visuals.fal_picture_url(project / picture["file"], None, f"{source}.jpg")
    step("Making the 3D character (a few minutes)", 2)
    answer = visuals.fal_run(model, model3d_request(model, url), timeout=MODEL3D_MINUTES * 60)
    costs.record_cost("fal.ai", "model3d", f"3D character from {of}", usd=config.AI_MODEL3D_COST, project=project,
                      model=model, count=1)
    character, clips = model3d_files(answer)
    if not character:
        raise RuntimeError(f"{model} answered without a model ({str(answer)[:200]})")
    kept = project / "uploads" / f"model3d_{source}_{int(time.time())}"
    kept.mkdir(parents=True)
    step("Downloading the character", 3)
    try:
        files = {what: kept / f"{what.lower()}.glb" for what in ("character", *clips)}
        for what, link in (("character", character), *clips.items()):
            common.download(link, files[what])
        step("Reading it in Blender", 4)
        glb = files["character"]
        if clips:   # (the walking file is the character too, with its skin: the clips are joined to that one)
            try:
                run_blender("join_clips.py", [kept / "joined.glb", *(f"{c}={for_blender(files[c])}" for c in clips)], timeout=300)
                glb = kept / "joined.glb"
            except RuntimeError as e:   # it still stands, without its clips
                common.log(f"  The character's clips could not be joined to it, so it has none ({str(e)[-200:]})")
        aid, _ = add_model(project, glb, shown, prov={
            "provider": "fal.ai", "chosen": "ai", "text": f"3D character · AI-generated · fal.ai · from {of}",
            "ai": {"model": model, "from": source, **({"job": job_id} if job_id else {})}})
    except Exception as e:
        raise RuntimeError(f"{e}. fal.ai has made the character and it is paid for: what was downloaded is kept in "
                           f"{kept.relative_to(project).as_posix()} in the video's folder (a .glb there can be added "
                           "with Add a 3D character), and fal.ai keeps its files for a while under your requests"
                           ) from None
    shutil.rmtree(kept, ignore_errors=True)
    common.log(f"{shown} was made from {of} and joined the edit as a 3D character")
    return aid


def project_pictures(project: Path, doc: dict | None) -> dict:
    """The edit's still pictures by asset id, each with its file: what a 3D set may stand in front of."""
    out = {}
    for aid, a in ((doc or {}).get("assets") or {}).items():
        if a.get("kind") == "image" and not a.get("pictures") and a.get("file") and (Path(project) / a["file"]).is_file():
            out[aid] = Path(project) / a["file"]
    return out


def project_models(project: Path, doc: dict | None) -> dict:
    """The edit's 3D characters as a shot casts them, by asset id (model_details). One whose file or details are
    missing or unreadable is left out, so a shot that casts it is refused by name."""
    out = {}
    for aid, a in ((doc or {}).get("assets") or {}).items():
        if a.get("kind") != "model":
            continue
        glb, details, _portrait = model_files(project, a)
        try:
            if glb.is_file():
                out[aid] = model_details(common.load_json(details), glb, a.get("name") or aid)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out


# ----------------------------------------------------------------------------
# 3D scenes in an edit (TASK-118). A shot's data is kept in editor/scenes3d/<id>.json. Rendered, it is an ordinary
# video asset of that id in editor/media/; rendered again, the asset stays and its file gets a new name, so the
# preview's proxy and an export's chunks are made again (as a chart drawn again, chart.chart_item). The clips are
# kept by their keys in editor/cache/scenes3d/, with the frames of a render that was stopped.
# ----------------------------------------------------------------------------
SCENES_DIR = "scenes3d"
SCENE_CACHE = "cache/scenes3d"
QUALITIES = ("final", "draft")
PARTS = {"stage": "set", "cast": "cast", "seconds": "length", "camera": "camera", "acts": "acts", "look": "look"}   # what a shot's picture is made of


def scene3d_path(project: Path, aid: str) -> Path:
    return Path(project) / editor.EDITOR_DIR / SCENES_DIR / f"{aid}.json"


def scene3d_work(project: Path) -> Path:
    return Path(project) / editor.EDITOR_DIR / SCENE_CACHE


def blend_path(project: Path, aid: str) -> Path:
    """A scene's own Blender file (TASK-127), beside its data: the app writes it, the creator changes it in Blender."""
    return scene3d_path(project, aid).with_suffix(".blend")


def read_scene3d(project: Path, aid: str) -> dict | None:
    """What is kept of a 3D scene: {"shot": its data, "render": how its clip was rendered or None, "took": the
    seconds of its latest render by key}. None when `aid` is not one (it is asked for by name: an id only)."""
    if not re.fullmatch(r"[0-9a-f]{8}", str(aid or "")):
        return None
    try:
        kept = common.load_json(scene3d_path(project, aid))
    except (OSError, ValueError):
        return None
    return kept if isinstance(kept, dict) and isinstance(kept.get("shot"), dict) else None


def save_scene3d(project: Path, shot: dict, aid: str | None = None) -> tuple[str, dict]:
    """A 3D shot's data kept for the project's edit, new or in place of the scene `aid` (whose clip, once rendered,
    is then stale until it is rendered again). The shot is checked first (clean_shot says what is wrong and
    where) and nothing is rendered. Returns the scene's id and the shot as planned in the edit's size
    (shot_report says what it will show)."""
    project = Path(project)
    with editor.editor_lock(project):   # (a render of this scene may be writing what it took)
        doc = editor.load_document(project)
        if doc is None:
            raise ValueError("This video has no edit yet; open the editor first")
        kept = read_scene3d(project, aid) if aid else None
        if aid and not kept:
            raise ValueError("That is not a 3D scene of this edit")
        models, pictures = project_models(project, doc), project_pictures(project, doc)
        shot = clean_shot(shot, models, pictures)
        plan = plan_shot(shot, models, editor.canvas_size(doc), pictures=pictures)
        aid = aid or editor.new_id()
        path = scene3d_path(project, aid)
        path.parent.mkdir(parents=True, exist_ok=True)
        common.save_json(path, dict(kept or {"render": None, "took": {}}, shot=shot))
    return aid, plan


def shot_models(shot: dict) -> list[str]:
    """The ids of the 3D models a shot shows: its cast's, then those that stand in its set (TASK-139)."""
    return [m["model"] for m in shot["cast"]] + [i["model"] for i in shot["stage"].get("items") or [] if i.get("model")]


def set_words(shot: dict, doc: dict | None = None) -> str:
    """A shot's set in a few words, as the Inspector and the Assistant's summary say it: "park at night, in front
    of the picture Castle, toon look"."""
    stage = shot["stage"]
    words = ("no place: a layer over the edit's background" if stage["kit"] == NO_PLACE else stage["kit"]) \
        + (f" at {stage['time']}" if stage.get("time") not in (None, "day") else "")
    if stage.get("backdrop"):
        named = (((doc or {}).get("assets") or {}).get(stage["backdrop"]) or {}).get("name")
        words += f", in front of the picture {named or stage['backdrop']}"
    return words + (", toon look" if shot.get("look") == "toon" else "")


def scene3d_state(project: Path, doc: dict | None, aid: str, models: dict | None = None) -> dict | None:
    """A 3D scene as the Editor and the Assistant show it: its name, length and cast, and its `state`: "data" (not
    rendered yet), "rendered", or "stale" with `why` in words. A rendered one says its quality, its frames and the
    seconds its render took."""
    kept = read_scene3d(project, aid)
    if not kept:
        return None
    shot, done = kept["shot"], kept.get("render")
    asset = ((doc or {}).get("assets") or {}).get(aid)
    out = {"id": aid, "name": shot.get("name") or "", "seconds": shot["seconds"],
           "cast": [m["name"] for m in shot["cast"]], "set": set_words(shot, doc), "state": "data", "why": ""}
    file, wrote = blend_path(project, aid), kept.get("blend") or {}
    if file.is_file():   # its own Blender file: changed there by hand since the app wrote it, or older than the shot's data
        out["blend"] = {"at": wrote.get("at") or "", "changed": model_signature(file) != wrote.get("key"),
                        "older": wrote.get("shot") != shot}
    if not done or not asset or asset.get("kind") != "video":
        return out
    models = project_models(project, doc) if models is None else models
    gone = [m["name"] for m in shot["cast"] if m["model"] not in models]
    lost = [i["model"] for i in shot["stage"].get("items") or [] if i.get("model") and i["model"] not in models]
    changed = [word for part, word in PARTS.items() if shot.get(part) != done["shot"].get(part)]
    if done.get("blend"):   # rendered from its Blender file: the file is what it shows
        out["from"] = "blend"
    if done.get("blend") and not file.is_file():
        out["why"] = "its Blender file is gone"
    elif done.get("blend") and model_signature(file) != done["blend"]:
        out["why"] = "its Blender file was changed after it was rendered"
    elif gone:
        out["why"] = f"its character {gone[0]} is no longer in the edit"
    elif lost:
        out["why"] = "a 3D model that stands in its set is no longer in the edit"
    elif shot["stage"].get("backdrop") and shot["stage"]["backdrop"] not in project_pictures(project, doc):
        out["why"] = "its backdrop picture is no longer in the edit"
    elif changed:
        listed = changed[0] if len(changed) == 1 else f"{', '.join(changed[:-1])} and {changed[-1]}"
        out["why"] = f"its {listed} {'were' if len(changed) > 1 or changed[0] == 'acts' else 'was'} changed after it was rendered"
    elif not done.get("blend") and soft_finish(shot["look"]) != (done.get("finish") or {}):
        out["why"] = "the soft look's finish was changed in Settings after it was rendered"   # (TASK-142: its look changed)
    elif any(c["track"] in ("bg", "char") and c.get("asset") == aid for c in doc["clips"]) and \
            scene_lines(project, doc, aid, shot)["lines"] != (done.get("lines") or ""):
        out["why"] = "its characters' lines were voiced, moved or changed after it was rendered"   # (D7)
    out.update(state="stale" if out["why"] else "rendered", quality=done["quality"], frames=done["frames"],
               size=done["size"], samples=done["samples"], took=done["seconds"], at=done["at"])
    # (a final's level is no part of its look: a scene rendered at another level than a final has now is not out
    # of date; `final` says what Render again would make of it)
    now = render_quality("final", done["size"])
    out["level"], out["final"] = done.get("level") or "standard", {"level": now.get("level") or "standard", "samples": now["samples"]}
    return out


def scene3d_states(project: Path, doc: dict | None) -> dict:
    """Every 3D scene kept for the edit by id (scene3d_state), the ones not rendered yet too."""
    folder = Path(project) / editor.EDITOR_DIR / SCENES_DIR
    if not doc or not folder.is_dir():
        return {}
    models = project_models(project, doc)
    states = {p.stem: scene3d_state(project, doc, p.stem, models) for p in sorted(folder.glob("*.json"))}
    return {aid: state for aid, state in states.items() if state}


def scene_lines(project: Path, doc: dict, aid: str, shot: dict, at: float | None = None) -> dict:
    """The lines said in a 3D scene's time by its cast (D7), read from the edit as it is now: the narration clips
    under the scene's clip on Background (a layer's, on Characters; or, before its first render, from `at` seconds
    on) whose speaker is one
    of its 3D characters. {"says": each speaking character's mouth track, one letter per frame of the shot;
    "seconds": the shot's length, which is LINE_TAIL after its last line when that is longer than asked (a line
    that starts in the shot; up to MAX_SECONDS); "lines": a signature of both, "" when nothing is said}.
    Two characters cast from one 3D character: the line is the one's whom its narration names ("Beat 2 · Pip"),
    else the first's. A line without word timings moves no mouth."""
    fps, quiet = config.FPS, {"says": {}, "seconds": shot["seconds"], "lines": ""}
    shown = min((c for c in doc["clips"] if c["track"] in ("bg", "char") and c.get("asset") == aid), key=lambda c: c["start"], default=None)
    if shown is None and at is None:
        return quiet
    t0 = shown["start"] - int(shown.get("in") or 0) if shown else round(float(at) * fps)
    asked = frame_at(shot["seconds"], fps) - 1
    by_model: dict = {}
    for m in shot["cast"]:
        by_model.setdefault(m["model"], []).append(m["name"])
    found = []
    for c in sorted((c for c in doc["clips"] if c["track"] == "nar"), key=lambda c: c["start"]):
        a = doc["assets"].get(c.get("asset") or "") or {}
        names = by_model.get(a.get("speaker") or "")
        if names and c["start"] < t0 + asked and c["start"] + c["len"] > t0:
            who = next((n for n in names if re.search(rf"(?<!\w){re.escape(n)}(?!\w)", a.get("name") or "", re.I)), names[0])
            found.append((c, a, who))
    if not found:
        return quiet
    ends = [c["start"] + c["len"] - t0 for c, _, _ in found if c["start"] >= t0]
    seconds = min(MAX_SECONDS, max(shot["seconds"], round(max(ends, default=0) / fps + LINE_TAIL, 2)))
    frames, says = frame_at(seconds, fps) - 1, {}
    for c, a, who in found:
        track = editor.mouth_track(project, a) or ""
        letters = list(says.get(who) or "c" * frames)
        for f in range(max(0, c["start"] - t0), min(frames, c["start"] + c["len"] - t0)):
            i = int(c.get("in") or 0) + t0 + f - c["start"]
            if 0 <= i < len(track) and track[i] != "c":
                letters[f] = track[i]
        says[who] = "".join(letters)
    says = {who: letters for who, letters in says.items() if letters.strip("c")}
    if not says and seconds == shot["seconds"]:
        return quiet
    return {"says": says, "seconds": seconds,
            "lines": hashlib.sha256(json.dumps([says, seconds], sort_keys=True).encode("utf-8")).hexdigest()[:16]}


def _scene3d_plan(project: Path, doc: dict | None, aid: str, kind: str, at: float | None = None,
                  source: str = "", size: tuple[int, int] | list | None = None) -> tuple[dict, dict, dict, dict]:
    """A kept scene ready to render: what is kept, its shot, its plan in the edit's size (with the lines its cast
    says now, which may make it longer than the shot asks), and the quality. With the source "blend" the frames
    come from the scene's own Blender file, as the creator left it (the plan says which: `blend`). `size`: another
    size than the edit's own, for an export at 1440p or 4K (render_sized)."""
    if source not in ("", "blend"):
        raise ValueError("A 3D scene is rendered from its data, or from its Blender file (source: blend)")
    if doc is None:
        raise ValueError("This video has no edit yet; open the editor first")
    if kind not in QUALITIES:
        raise ValueError("A 3D scene is rendered as final or as draft")
    kept = read_scene3d(project, aid)
    if not kept:
        raise ValueError("That is not a 3D scene of this edit")
    models, pictures = project_models(project, doc), project_pictures(project, doc)
    try:
        shot = clean_shot(kept["shot"], models, pictures)
    except ValueError as e:   # (a character or a backdrop picture taken out of the edit since the shot was written)
        raise ValueError(str(e).replace("The 3D shot was not saved", "This 3D scene cannot be rendered")) from None
    size = (int(size[0]), int(size[1])) if size else editor.canvas_size(doc)
    if at is not None and (isinstance(at, bool) or not isinstance(at, (int, float)) or at < 0):
        raise ValueError("at is the time in seconds where the scene's clip will go on the timeline")
    said = scene_lines(project, doc, aid, shot, at)
    plan = plan_shot(dict(shot, seconds=said["seconds"]), models, size, says=said["says"], pictures=pictures)
    if source == "blend":
        if not blend_path(project, aid).is_file():
            raise ValueError("This 3D scene has no Blender file yet: Open in Blender, in its Inspector, writes one")
        plan["blend"] = blend_path(project, aid)
    return kept, shot, dict(plan, lines=said["lines"]), render_quality(kind, size)


def scene3d_estimate(project: Path, doc: dict | None, aid: str, kind: str = "final", at: float | None = None,
                     source: str = "") -> dict:
    """What rendering a 3D scene would take now: {"name", "frames" still to render, "of", "seconds", "size",
    "samples"}. Nothing is left when its clip is kept already, and the frames of a stopped render count as done.
    `at`: where its clip will go, for a scene that is not on the timeline yet (its lines are read there).
    `source` "blend": from its own Blender file."""
    _kept, shot, plan, quality = _scene3d_plan(project, doc, aid, kind, at, source)
    return shot_estimate(plan, quality, scene3d_work(project), shot.get("name") or "3D scene")


def shot_estimate(plan: dict, quality: dict, work: Path, name: str) -> dict:
    """What rendering a planned shot into `work` would take now (scene3d_estimate says what each part is)."""
    folder = Path(work) / shot_key(plan, quality)
    of = len(range(1, plan["frames"] + 1, quality["step"]))
    left = 0 if (folder / clip_name(plan)).exists() else max(0, of - len(list((folder / "frames").glob("f*.png"))))
    return {"name": name, "frames": left, "of": of, "size": quality["size"],
            "samples": quality["samples"], "layer": bool(plan["stage"].get("clear")),
            "seconds": round(8 + left * frame_seconds(quality["size"], quality["samples"])) if left else 0}


def minutes_text(seconds: float) -> str:
    """A render's time as a card says it: "under a minute", "about 3 minutes"."""
    minutes = max(round(seconds / 60), 1)
    return "under a minute" if seconds < 50 else f"about {minutes} minute{'' if minutes == 1 else 's'}"


LOOK_FRAMES = 3   # how many frames of a scene one look shows


def scene3d_look(project: Path, doc: dict | None, aid: str, seconds: list | None = None) -> tuple[dict, list]:
    """A kept scene as it is now, to look at before a render: what it will show (shot_report) and a few of its
    frames as small rough pictures (a draft's quality), each as (its time in seconds, its file). Without `seconds`:
    the start, the middle and the end. Frames looked at before are kept, so asking again renders nothing."""
    _kept, _shot, plan, quality = _scene3d_plan(project, doc, aid, "draft")
    frames, fps = plan["frames"], plan["fps"]
    which = sorted({min(max(frame_at(float(s), fps), 1), frames) for s in seconds or []}) or \
        sorted({1, (frames + 1) // 2, frames})
    if len(which) > LOOK_FRAMES:
        raise ValueError(f"One look shows up to {LOOK_FRAMES} moments of a 3D scene")
    files = render_stills(plan, scene3d_work(project), quality, which)
    return shot_report(plan), [(round((n - 1) / fps, 2), f) for n, f in zip(which, files)]


def remove_scene3d(project: Path, aid: str) -> None:
    """Take a 3D scene's data out again (the Undo of a new one). Refused once it was rendered: its clip is then in
    the edit's media, and goes as any clip does."""
    project = Path(project)
    with editor.editor_lock(project):
        if not read_scene3d(project, aid):
            raise ValueError("That is not a 3D scene of this edit")
        if aid in ((editor.load_document(project) or {}).get("assets") or {}):
            raise ValueError("This 3D scene was rendered since: its clip is in the edit's media, and is removed there")
        scene3d_path(project, aid).unlink()
        blend_path(project, aid).unlink(missing_ok=True)


def save_blend(project: Path, doc: dict | None, aid: str) -> Path:
    """Write the scene as a Blender file of its own (TASK-127): the shot as the app builds it now, in the edit's
    size, with its pictures inside the file, so that it opens anywhere. An earlier file is replaced, and with it
    what the creator changed there by hand. What is kept of the scene then says what the file was written from."""
    project = Path(project)
    _kept, shot, plan, quality = _scene3d_plan(project, doc, aid, "final")
    file = blend_path(project, aid)
    part, job = file.with_name(f"{aid}.part.blend"), scene3d_work(project) / f"{aid}.blend.json"
    job.parent.mkdir(parents=True, exist_ok=True)
    common.save_json(job, for_blender({"plans": [dict(builder_plan(plan), size=quality["size"], samples=quality["samples"],
                                                      had=0, render=[], save=str(part))]}))
    try:
        run_blender("build_scene.py", [job], timeout=300)
        if not part.is_file():
            raise RuntimeError("Blender finished without writing the scene's file")
        part.replace(file)
    finally:
        job.unlink(missing_ok=True)
        part.unlink(missing_ok=True)
    with editor.editor_lock(project):
        common.save_json(scene3d_path(project, aid), dict(read_scene3d(project, aid) or _kept, blend={
            "key": model_signature(file), "shot": shot, "at": editor.now_stamp()}))
    common.log(f"The 3D scene “{shot.get('name') or '3D scene'}” was written as a Blender file: {file.name}")
    return file


def start_blender(file: Path) -> None:
    """Open a Blender file in Blender's own window, with the creator's own set-up, on this computer. The app does
    not wait for it: the creator works there, saves, and comes back."""
    status = blender_status()
    if not status["ready"]:
        raise RuntimeError(status["problem"])
    subprocess.Popen([status["path"], str(for_blender(Path(file)))], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def render_scene3d(project: Path, aid: str, kind: str = "final", on_progress=None, stop: threading.Event | None = None,
                 background: bool = True, at: float | None = None, source: str = "") -> tuple[dict, dict]:
    """Render the 3D scene `aid` of the project's edit ("final", or a small rough "draft") and put its clip in the
    edit: a new video asset of that id, or, rendered before, the same asset with its new file, so the clips that
    show it stay where they are (one is cut short when the shot got shorter). Its provenance carries the credits
    its cast's models ask for. A render that was stopped or failed goes on from its frames. One new revision (none
    when the edit shows this very render already). With the source "blend" its frames come from the scene's own
    Blender file, with what the creator changed there by hand. Returns the asset and the saved document."""
    project = Path(project)
    kept, shot, plan, quality = _scene3d_plan(project, editor.load_document(project), aid, kind, at, source)
    work, key, name = scene3d_work(project), shot_key(plan, quality), shot.get("name") or "3D scene"
    if plan["seconds"] > shot["seconds"]:
        common.log(f"The 3D scene “{name}” lasts {plan['seconds']:g} s, not {shot['seconds']:g}: until its last line is said")
    for earlier in kept.get("took") or {}:   # the frames of an earlier, other render of this scene are of no use now
        if earlier != key:
            shutil.rmtree(work / earlier / "frames", ignore_errors=True)
    began = time.monotonic()
    try:
        made = render_shot(dict(plan, name=name), work, quality, on_progress, stop)
    finally:   # (stopped or failed too: the time this render has taken so far, for when it goes on)
        took = round((kept.get("took") or {}).get(key, 0) + time.monotonic() - began, 1)
        with editor.editor_lock(project):
            common.save_json(scene3d_path(project, aid), dict(read_scene3d(project, aid) or kept, took={key: took}))
    layer = bool(plan["stage"].get("clear"))   # (no place: a transparent clip, which goes over the edit's background)
    dest = project / editor.EDITOR_DIR / "media" / f"{aid}_{key[:8]}{'.webm' if layer else '.mp4'}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with editor.editor_lock(project):
        doc = editor.load_document(project)
        if doc is None:
            raise ValueError("The edit was removed while the 3D scene was rendered")
        old = doc["assets"].get(aid)
        if old and old.get("file") == dest.relative_to(project).as_posix() and dest.exists():
            common.log(f"The 3D scene “{name}” is in the edit as rendered: nothing was rendered")
            return old, doc
        shutil.copyfile(made["file"], dest)   # (an earlier revision keeps its own file)
        try:
            asset = editor.describe_asset(dest, "video", name)
        except Exception:
            dest.unlink(missing_ok=True)
            raise
        asset["file"], asset["alpha"] = dest.relative_to(project).as_posix(), layer
        asset["meta"] = f"3D {'layer' if layer else 'scene'} · {'draft · ' if kind == 'draft' else ''}{editor.clock_text(asset['frames'])}"
        cast = [doc["assets"].get(m, {}).get("prov") or {} for m in shot_models(shot)]   # (and what stands in its set)
        credits = list(dict.fromkeys(p["credit"] for p in cast if p.get("credit")))
        ai = next((p["ai"] for p in cast if p.get("ai")), None)   # (a character Claude built: its clip is AI media, as a drawn character's is)
        asset["prov"] = {"provider": "Blender", "chosen": "scene3d", "credit": "; ".join(credits),
                         "text": "3D scene · rendered on this computer with Blender"} | ({"ai": dict(ai)} if ai else {})
        if old:
            asset["added"] = old.get("added") or asset["added"]
            for c in doc["clips"]:
                if c.get("asset") != aid:
                    continue
                c.pop("saved", None)
                if layer and c["track"] == "bg":   # the scene became a layer: on Background it would show on black
                    c.pop("transition", None)
                    c.update(track="char", **LAYER_POSE)
                whole = not c.get("in") and c["len"] == int(old.get("frames") or 0)   # (it showed all of the shot)
                # (what a longer shot may not run into: the next clip on Background; on Characters, only the next layer)
                later = [x["start"] for x in doc["clips"] if x["track"] == c["track"] and x["start"] > c["start"]
                         and (c["track"] == "bg" or (doc["assets"].get(x.get("asset")) or {}).get("kind") == "video")]
                grown = min(asset["frames"], min(later, default=c["start"] + asset["frames"]) - c["start"]) if whole else 0
                c["in"] = min(c.get("in") or 0, asset["frames"] - 1)   # (a clip cannot run past its source)
                c["len"] = min(max(c["len"], grown), asset["frames"] - c["in"])   # (a longer shot: up to the next clip)
                for keys in ("kfs", "poses"):
                    if c.get(keys):
                        c[keys] = [k for k in c[keys] if k["f"] <= c["len"]]
        doc["assets"][aid] = asset
        try:
            doc = editor.save_document(project, doc, None)
        except Exception:
            dest.unlink(missing_ok=True)
            raise
        done = {"key": key, "quality": kind, "size": quality["size"], "samples": quality["samples"],
                "step": quality["step"], "frames": asset["frames"], "seconds": took, "shot": shot,
                "lines": plan["lines"], "at": editor.now_stamp(), "renderer": made["renderer"],
                **({"blend": model_signature(plan["blend"])} if plan.get("blend") else {}),   # (the file as it was rendered)
                **({"finish": plan["finish"]} if plan.get("finish") and not plan.get("blend") else {}),   # (the soft look's, when not the classic one)
                **({"level": quality["level"]} if quality.get("level") else {})}   # (a High final says so)
        common.save_json(scene3d_path(project, aid), dict(read_scene3d(project, aid) or kept, render=done, took={key: took}))
    if old:
        editor.forget_proxy(project, aid)   # (the preview's small copy is of the scene as it was)
    editor.start_derived(project, aid, "video", background)
    common.log(f"Rendered the {'draft' if kind == 'draft' else 'High final' if quality.get('level') == 'high' else 'final'} of the 3D scene “{name}”{' from its Blender file' if plan.get('blend') else ''}: {plan['frames']} frames at "
               f"{quality['size'][0]}×{quality['size'][1]}"
               + (", kept from an earlier render" if made["cached"] else f", {took:.0f} s on this computer"))
    return asset, doc


# ----------------------------------------------------------------------------
# A 3D scene at an export's size (docs/HIDEF_PLAN.md, TASK-141). An export at 1440p or 4K can show a scene rendered
# at that size instead of the edit's clip scaled up. Such a render is a final of the scene as the edit shows it, kept
# by its key beside the scene's other renders; the edit, its clip and its preview do not change. It is made when the
# creator asks for it in the Export dialog (its time is said first), and found again by its key: a scene changed
# since has another key, so an old render is never shown for it.
# ----------------------------------------------------------------------------
def _sized_plan(project: Path, doc: dict | None, aid: str, size) -> tuple[dict, dict, dict, dict]:
    """A scene ready to render as a final at `size`, from what its clip in the edit was rendered from (its data,
    or its own Blender file), with that clip's own passes and frame step when it is a final: an export shows what
    the edit shows, so a final's level or passes changed in Settings change nothing of a render at a size until the
    scene itself is rendered again in the Editor (TASK-142). A scene that is a draft in the edit gets a final as
    the settings say now."""
    done = (read_scene3d(project, aid) or {}).get("render") or {}
    kept, shot, plan, quality = _scene3d_plan(project, doc, aid, "final", source="blend" if done.get("blend") else "", size=size)
    if done.get("quality") == "final" and done.get("samples"):
        quality = ({k: v for k, v in quality.items() if k != "level"}
                   | {"samples": int(done["samples"]), "step": int(done.get("step") or quality["step"])}
                   | ({"level": "high"} if done.get("level") == "high" else {}))
    return kept, shot, plan, quality


def sized_scene(project: Path, doc: dict | None, aid: str, size) -> dict | None:
    """What an export at `size` can show of the 3D scene `aid`, or None when `aid` is no 3D scene with a clip in
    the edit: {"name", "size", "state", "frames", "of", "seconds", "why"}. The state is "rendered" (with "file":
    its clip at that size), "todo" (the frames still to render of all, and about the seconds they take; the frames
    of a stopped render count as done), or "stale" with why: the edit's clip is out of date or was rendered for
    another layout, so a render at this size would not show what the edit shows. Its clip is then scaled up."""
    state = scene3d_state(project, doc, aid)
    if not state or state["state"] == "data":
        return None
    size = [int(size[0]), int(size[1])]
    out = {"name": state["name"] or "3D scene", "size": size, "frames": 0, "of": 0, "seconds": 0, "why": ""}
    if state["state"] == "stale":
        return dict(out, state="stale", why=state["why"])
    own = state["size"]
    if abs(own[0] * size[1] - own[1] * size[0]) > 0.02 * own[0] * size[1]:
        return dict(out, state="stale", why="its clip was rendered for another layout")
    try:
        _kept, _shot, plan, quality = _sized_plan(project, doc, aid, size)
    except ValueError as e:
        return dict(out, state="stale", why=str(e))
    work = scene3d_work(project)
    clip = work / shot_key(plan, quality) / clip_name(plan)
    est = shot_estimate(plan, quality, work, out["name"])
    if clip.is_file():
        return dict(out, state="rendered", file=clip, of=est["of"])
    return dict(out, state="todo", frames=est["frames"], of=est["of"], seconds=est["seconds"])


def render_sized(project: Path, aid: str, size, on_progress=None, stop: threading.Event | None = None) -> dict:
    """Render the 3D scene `aid` as a final at `size`, for an export larger than the edit (sized_scene then finds
    its clip). The edit does not change. A render that was stopped or failed goes on from its frames. What is kept
    of the scene says which render each size has ("sized": its key, the seconds it took, when), so the frames of an
    earlier, other render at that size are removed. Returns render_shot's answer."""
    project = Path(project)
    doc = editor.load_document(project)
    found = sized_scene(project, doc, aid, size)
    if not found:
        raise ValueError("That is not a 3D scene with a clip in this edit")
    if found["state"] == "stale":
        raise ValueError(f"The 3D scene “{found['name']}” is not rendered at another size: {found['why']}. "
                         "Render it in the Editor first.")
    kept, _shot, plan, quality = _sized_plan(project, doc, aid, size)
    work, key, name = scene3d_work(project), shot_key(plan, quality), found["name"]
    label = f"{quality['size'][0]}x{quality['size'][1]}"
    earlier = (kept.get("sized") or {}).get(label) or {}
    if earlier.get("key") and earlier["key"] != key:
        shutil.rmtree(work / earlier["key"] / "frames", ignore_errors=True)
    began = time.monotonic()
    try:
        made = render_shot(dict(plan, name=name), work, quality, on_progress, stop)
    finally:   # (stopped or failed too: the time this render has taken so far)
        took = round((earlier.get("seconds") or 0 if earlier.get("key") == key else 0) + time.monotonic() - began, 1)
        with editor.editor_lock(project):
            now = read_scene3d(project, aid) or kept
            sized = dict(now.get("sized") or {}, **{label: {"key": key, "seconds": took, "at": editor.now_stamp()}})
            common.save_json(scene3d_path(project, aid), dict(now, sized=sized))
    common.log(f"Rendered the 3D scene “{name}” at {quality['size'][0]}×{quality['size'][1]} for a larger export: "
               f"{plan['frames']} frames" + (", kept from an earlier render" if made["cached"] else f", {took:.0f} s on this computer"))
    return made


# ----------------------------------------------------------------------------
# A 3D shot as a scene's visual (TASK-128): the scene workflow. A scene of the script keeps a shot's data
# (scenes[i]["scene3d"]). Such a video has no edit to keep characters in, so the shot is cast from the library's 3D
# characters, by their library ids, and the built-in robot. A free job renders it in the video's own size and makes
# the clip the scene's visual, as a chart or a drawing becomes one.
# ----------------------------------------------------------------------------
SCENE_SHOTS = "scenes3d"   # in a project's folder: its scenes' rendered shots and rough frames, kept by their keys


def library_models() -> tuple[dict, dict]:
    """The 3D characters a scene's 3D shot may cast, by id as clean_shot takes them (the library's by their library
    ids, the built-in robot as SAMPLE_MODEL), and each one's provenance (its credit; whether it is AI-made)."""
    from . import library
    models, provs = {SAMPLE_MODEL: sample_model()}, {SAMPLE_MODEL: {}}
    for item in library.library_items("model"):
        try:
            models[item["id"]] = model_details(common.load_json(library.library_item_path(item, "details")),
                                               library.library_item_path(item), item.get("name") or item["id"])
        except (OSError, ValueError, KeyError, TypeError):   # (its file is gone: a shot that casts it is refused by name)
            continue
        provs[item["id"]] = item.get("prov") or {}
    return models, provs


def clean_scene_shot(data, models: dict | None = None) -> dict:
    """A scene's 3D shot as the script keeps it: clean_shot against the library's 3D characters and the robot. It
    is the scene's whole picture, so a shot with no place (a layer) is refused."""
    stage = data.get("stage") if isinstance(data, dict) and isinstance(data.get("stage"), dict) else {}
    if stage.get("kit") == NO_PLACE:
        raise ValueError("The 3D shot was not saved: stage.kit: a scene's visual is its whole picture, so give the "
                         "shot a place (a layer over a background is made in the Editor)")
    if stage.get("backdrop"):
        raise ValueError("The 3D shot was not saved: stage.backdrop: a scene's 3D shot has no backdrop picture (that "
                         "is a picture of an edit, for a 3D scene in the Editor)")
    return clean_shot(data, library_models()[0] if models is None else models)


def _scene_shot_plan(data, kind: str = "final") -> tuple[dict, dict, dict, dict]:
    """A scene's shot ready to render: the shot, its plan in the video's size, the quality, and its cast's provenance."""
    models, provs = library_models()
    shot = clean_scene_shot(data, models)
    size = (config.W, config.H)
    return shot, plan_shot(shot, models, size), render_quality(kind, size), provs


def scene_shot_estimate(project: Path, data) -> dict:
    """What rendering a scene's 3D shot would take now (as scene3d_estimate)."""
    shot, plan, quality, _provs = _scene_shot_plan(data)
    return shot_estimate(plan, quality, Path(project) / SCENE_SHOTS, shot.get("name") or "3D shot")


def scene_shot_look(project: Path, data, seconds: list | None = None) -> tuple[dict, list]:
    """A scene's 3D shot before its render (as scene3d_look): what it will show, and a few rough frames of it."""
    shot, plan, quality, _provs = _scene_shot_plan(data, "draft")
    frames, fps = plan["frames"], plan["fps"]
    which = sorted({min(max(frame_at(float(s), fps), 1), frames) for s in seconds or []}) or \
        sorted({1, (frames + 1) // 2, frames})
    if len(which) > LOOK_FRAMES:
        raise ValueError(f"One look shows up to {LOOK_FRAMES} moments of a 3D shot")
    files = render_stills(dict(plan, name=shot.get("name") or "3D shot"), Path(project) / SCENE_SHOTS, quality, which)
    return shot_report(plan), [(round((n - 1) / fps, 2), f) for n, f in zip(which, files)]


def use_scene3d(project: Path, i: int, data, shot: int = 1, on_progress=None, stop: threading.Event | None = None) -> dict:
    """Make scene i's 3D shot its visual: rendered with Blender in the video's size (free; it takes time), its main
    visual or extra shot number `shot`. A clip shorter than its scene plays again, as any clip does. A stopped or
    failed render keeps its frames, and the next one goes on from them."""
    from . import visuals
    project = Path(project)
    kept, plan, quality, provs = _scene_shot_plan(data)
    manifest = common.load_manifest(project)
    if shot > 1 and (i >= len(manifest) or not manifest[i]):
        raise RuntimeError(f"Scene {i + 1} needs its main visual before extra shots")
    name = kept.get("name") or f"Scene {i + 1} in 3D"
    made = render_shot(dict(plan, name=name), project / SCENE_SHOTS, quality, on_progress, stop)
    cast = [provs.get(m) or {} for m in shot_models(kept)]
    ai = any(p.get("ai") for p in cast)   # (a character Claude built or fal.ai made: the clip is AI media)
    asset = {"kind": "video", "url": "", "id": f"scene3d:{made['key']}", "query": name, "source": "scene3d",
             "credit": "; ".join(dict.fromkeys(p["credit"] for p in cast if p.get("credit"))),
             "provider": "Blender", "chosen": "scene3d",
             "license": "Rendered on this computer with Blender" + (" · its character is AI-generated" if ai else ""),
             **({"ai": True} if ai else {})}
    manifest = common.load_manifest(project)   # (as it is now: a render takes minutes)
    if shot > 1:
        visuals.store_shot(project, manifest, i, shot, asset, copy_from=made["file"])
    else:
        visuals.store_asset(project, manifest, i, asset, copy_from=made["file"])
    common.log(f"Scene {i + 1} now shows the 3D shot “{name}” ({plan['seconds']:g} s"
               + (", kept from an earlier render" if made["cached"] else f", rendered in {made['seconds']:.0f} s on this computer")
               + ")" + (f" as shot {shot}" if shot > 1 else ""))
    return asset
