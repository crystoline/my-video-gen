"""3D scenes made with Blender on this computer (docs/SCENES_3D_PLAN.md).

Blender is an optional local program, like FFmpeg: it is looked for, asked for its version, and a job that needs it
says what to install when it is missing. Nothing here is a line of pipeline.settings_problems(): a missing Blender
never refuses a Settings save or stops the command line.
"""

from __future__ import annotations

import os
import platform
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path

from . import config


BLENDER_MIN = (4, 2)        # the first Blender with the renderer the builder uses (EEVEE Next)
BLENDER_FLAGS = ["--background", "--factory-startup", "--offline-mode", "-noaudio", "--python-exit-code", "1"]
BLENDER_SCRIPTS = Path(__file__).resolve().parent / "blender"   # the scripts that run inside Blender
MAC_APP = "Contents/MacOS/Blender"   # where the program is inside Blender.app
_versions: dict = {}        # (path, modified, size) -> what `blender --version` answered


def intel_mac() -> bool:
    return sys.platform == "darwin" and platform.machine() == "x86_64"


def blender_places() -> list[Path]:
    """Where Blender usually is on this kind of computer, the likeliest first."""
    if sys.platform == "darwin":
        return [Path("/Applications/Blender.app") / MAC_APP, Path.home() / "Applications/Blender.app" / MAC_APP]
    if os.name == "nt":
        found = []
        for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramW6432")):
            if base:   # (the newest version's folder first)
                found += sorted(Path(base).glob("Blender Foundation/Blender*/blender.exe"), reverse=True)
        return list(dict.fromkeys(found))
    return [Path(p) for p in ("/usr/bin/blender", "/usr/local/bin/blender", "/snap/bin/blender", "/opt/blender/blender")]


def blender_program(value: str) -> Path | None:
    """The program a typed path means (a Mac's Blender.app stands for the Blender inside it), or None when there is
    no file there."""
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


class Stopped(RuntimeError):
    """A run of Blender that the creator stopped; what it had finished is kept."""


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
    cmd = [status["path"], *BLENDER_FLAGS, "--python", str(BLENDER_SCRIPTS / script), "--", *[str(a) for a in args]]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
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

