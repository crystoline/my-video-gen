"""Helpers every step uses: log lines, running FFmpeg and ffprobe, JSON files, the HTTP session and
downloads, and a project's meta.json and assets.json.
"""

from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from . import config


LOG_HOOKS: list = []   # extra receivers for log lines (the web UI uses this to show job progress)


def log(msg: str) -> None:
    line = f"[{datetime.now():%H:%M:%S}] {msg}"
    print(line, flush=True)
    for hook in LOG_HOOKS:
        hook(line)


def run(cmd: list, cwd: Path | None = None) -> str:
    cmd = [str(c) for c in cmd]
    result = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
    if result.returncode != 0:
        raise RuntimeError(f"Command failed: {' '.join(cmd)}\n{result.stderr[-2000:]}")
    return result.stdout


def media_duration(path: Path) -> float:
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
               "-of", "default=nw=1:nk=1", path])
    return float(out.strip())


def video_frames(path: Path) -> int | None:
    """Number of video frames in a file, or None if the container does not say."""
    out = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=nb_frames",
               "-of", "default=nw=1:nk=1", path]).strip()
    return int(out) if out.isdigit() else None


_FILTERS: set | None = None


def ffmpeg_has_filter(name: str) -> bool:
    global _FILTERS
    if _FILTERS is None:
        try:
            out = run(["ffmpeg", "-hide_banner", "-filters"])
        except (RuntimeError, OSError):
            out = ""
        _FILTERS = {parts[1] for parts in (line.split() for line in out.splitlines()) if len(parts) > 2}
    return name in _FILTERS


_ENCODERS: set | None = None


def ffmpeg_has_encoder(name: str) -> bool:
    """Whether this FFmpeg can encode with `name` (libx265 is left out of some builds)."""
    global _ENCODERS
    if _ENCODERS is None:
        try:
            out = run(["ffmpeg", "-hide_banner", "-encoders"])
        except (RuntimeError, OSError):
            out = ""
        _ENCODERS = {parts[1] for parts in (line.split() for line in out.splitlines()) if len(parts) > 2}
    return name in _ENCODERS


_FILTER_OPTIONS: dict = {}


def ffmpeg_filter_has_option(name: str, option: str) -> bool:
    """Whether this FFmpeg's filter supports an option (options get added between versions)."""
    if name not in _FILTER_OPTIONS:
        try:
            out = run(["ffmpeg", "-hide_banner", "-h", f"filter={name}"])
        except (RuntimeError, OSError):
            out = ""
        _FILTER_OPTIONS[name] = {line.split()[0] for line in out.splitlines() if line.startswith("   ") and line.split()}
    return option in _FILTER_OPTIONS[name]


def slugify(text: str, maxlen: int = 60) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:maxlen].rstrip("-") or "untitled"


def load_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save_json(path: Path, data) -> None:
    """Write via a temporary file so a reader (or a crash) never sees half a file."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def set_aside(path: Path) -> Path:
    """Keep a file that could not be read under another name beside it (series.json as
    series.unreadable-<when>.json), so that what is written in its place does not replace it: a mistake in it may
    hide what it holds. Returns where it is kept."""
    path = Path(path)
    stamp, n = f"{datetime.now():%Y%m%d-%H%M%S}", 1
    aside = path.with_name(f"{path.stem}.unreadable-{stamp}{path.suffix}")
    while aside.exists():
        n += 1
        aside = path.with_name(f"{path.stem}.unreadable-{stamp}-{n}{path.suffix}")
    path.replace(aside)
    return aside


def make_session() -> requests.Session:
    """HTTP session that retries transient failures (429 and 5xx) with backoff."""
    retry = Retry(total=4, backoff_factor=1.5, status_forcelist=(429, 500, 502, 503, 504),
                  allowed_methods=frozenset({"GET", "POST"}), respect_retry_after_header=True,
                  raise_on_status=False)
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.mount("http://", HTTPAdapter(max_retries=retry))
    session.headers["User-Agent"] = "MyVideoGen/1.2 (self-hosted video tool)"   # Wikimedia asks for a descriptive one
    return session


HTTP = make_session()


def download(url: str, dest: Path) -> None:
    with HTTP.get(url, stream=True, timeout=config.HTTP_TIMEOUT) as r:
        r.raise_for_status()
        tmp = dest.with_name(dest.name + ".part")
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
        tmp.replace(dest)


def load_manifest(project: Path) -> list:
    """assets.json, with each file path re-anchored to this project folder (so a moved project still works)."""
    path = project / "assets.json"
    manifest = load_json(path) if path.exists() else []
    for asset in manifest:
        for a in ([asset] + (asset.get("shots") or [])) if asset else []:
            if a and a.get("path"):
                a["path"] = str(project / "assets" / Path(a["path"]).name)
    return manifest


def load_meta(project: Path) -> dict:
    """project.json: the topic plus per-video choices made in the web UI (music, Short)."""
    path = Path(project) / "project.json"
    try:
        return load_json(path) if path.exists() else {}
    except ValueError:
        return {}


def save_meta(project: Path, meta: dict) -> None:
    Path(project).mkdir(parents=True, exist_ok=True)
    save_json(Path(project) / "project.json", meta)


# ----------------------------------------------------------------------------
# A pause inside a narration (TASK-113): "[pause]" where the voice should stop for a moment, "[pause 0.8]" for a
# length in seconds. The mark is part of the narration as it is written and kept; it is never read aloud, shown in
# captions or counted as a word. The voice reads the words between the marks and the app puts the quiet between
# them (voice.speak), so a pause is as long as asked in every voice.
# ----------------------------------------------------------------------------
SPEECH_PAUSE = re.compile(r"\[\s*pause(?![a-z])([^\]]*)\]", re.IGNORECASE)   # ("[pause2]" too; not "[paused]")
SPEECH_PAUSE_MIN, SPEECH_PAUSE_MAX = 0.1, 3.0   # the seconds one pause may last (a longer quiet is a silent scene)
_PAUSE_LENGTH = re.compile(r"(\d+(?:[.,]\d+)?)\s*(ms|milliseconds?|s|secs?|seconds?)?\b", re.IGNORECASE)
_PAUSE_CLOSERS = re.compile(r"[.,;:!?…]+")


def pause_seconds(inside: str = "") -> float:
    """How long a pause mark lasts, from what it says after "pause": "0.8", "0,8 s", "800 ms" (SPEECH_PAUSE_MIN to
    SPEECH_PAUSE_MAX seconds); VOICE_PAUSE when it gives no number."""
    m = _PAUSE_LENGTH.search(inside or "")
    if m:
        seconds = float(m.group(1).replace(",", "."))
        if (m.group(2) or "").lower().startswith("m"):
            seconds /= 1000
    else:
        seconds = config.VOICE_PAUSE
    return round(min(max(seconds, SPEECH_PAUSE_MIN), SPEECH_PAUSE_MAX), 2)


def has_pauses(text) -> bool:
    """Whether a narration holds a pause mark."""
    return bool(SPEECH_PAUSE.search(str(text or "")))


def pause_parts(text) -> list[tuple[str, float]]:
    """A narration cut at its pause marks: [(words, seconds of quiet after them)]. One part with 0 for a text
    without marks; a text that starts with a mark has a first part without words; marks with no words between them
    are one pause (at most SPEECH_PAUSE_MAX); punctuation that a mark cut off its sentence stays with the sentence
    ("go [pause]. It falls" is "go." and "It falls")."""
    text = str(text or "")
    cut, at = [], 0
    for m in SPEECH_PAUSE.finditer(text):
        cut.append([text[at:m.start()].strip(), pause_seconds(m.group(1))])
        at = m.end()
    cut.append([text[at:].strip(), 0.0])
    for k in range(1, len(cut)):
        m = _PAUSE_CLOSERS.match(cut[k][0])
        if m and cut[k - 1][0]:
            cut[k - 1][0] += m.group(0)
            cut[k][0] = cut[k][0][m.end():].strip()
    parts: list[list] = []
    for words, after in cut:
        if parts and not words:
            parts[-1][1] = round(min(parts[-1][1] + after, SPEECH_PAUSE_MAX), 2)
        else:
            parts.append([words, after])
    return [(words, after) for words, after in parts]


def without_pauses(text) -> str:
    """A narration as it is said and shown: without its pause marks (a text without marks comes back as it is)."""
    text = str(text or "")
    if not SPEECH_PAUSE.search(text):
        return text
    return " ".join(words for words, _ in pause_parts(text) if words)
