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
