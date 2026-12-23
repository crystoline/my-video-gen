#!/usr/bin/env python3
"""
Local web interface for MyVideoGen: prepare topics, review scripts, generate and re-generate videos.

  .venv/bin/python webui.py            # then open http://localhost:8765 in your browser

It runs the same steps as pipeline.py, one job at a time, and only accepts connections from this computer.
Everything it does is saved in the project folders, so the command line and the web UI can be mixed freely.
"""

from __future__ import annotations

import argparse
import io
import os
import queue
import re
import shutil
import tempfile
import threading
import time
import traceback
import uuid
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from flask import Flask, abort, jsonify, request, send_file
from werkzeug.exceptions import HTTPException

import pipeline as pl

STATIC_DIR = pl.SCRIPT_DIR / "webui"
ENV_PATH = pl.SCRIPT_DIR / ".env"
TOPICS_PATH = pl.SCRIPT_DIR / "topics.txt"
ALLOWED_HOSTS = {"localhost", "127.0.0.1", "::1"}
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,80}$")
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv"}
SOURCES = ("nasa", "stock_video", "stock_photo", "cartoon", "archive", "ai")
PICKER_SOURCES = SOURCES + ("mine",)   # mine: the creator's own uploads (My own), never a scene's source
MANUAL_TEXT = "my_script.txt"   # narration pasted in "I have the script", as typed

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 ** 3   # custom video clips can be large


# ----------------------------------------------------------------------------
# Jobs: one worker thread runs pipeline steps in order, capturing their log lines. 3D renders have a queue and a
# worker of their own (TASK-118): one render at a time beside every other job, and the only jobs with a Stop.
# ----------------------------------------------------------------------------
class Job:
    aside = False   # a 3D render: on the renders' queue, never making its video busy, and it can be stopped

    def __init__(self, project: str | None, action: str, label: str, fn, params: dict, retry: dict | None = None):
        self.id = uuid.uuid4().hex[:12]
        self.project, self.action, self.label, self.fn, self.params = project, action, label, fn, params
        self.retry = retry   # the request that started it, so a failure can offer "Try again" (also after a restart)
        self.charge = pl.PROJECTS_DIR / project if project else None   # whose costs.json its paid calls go to
        self.stage: dict | None = None   # a job with several steps reports {"name", "step", "of"}
        self.waiting: dict | None = None   # an Assistant turn: the job it waits for {"id", "label", "project"}
        self.live: dict | None = None   # an Assistant turn whose answer streams: {"text" so far, "request" of the turn}
        self.status = "queued"
        self.lines: list[str] = []
        self.error: str | None = None
        self.created, self.started, self.finished = time.time(), None, None
        self.stop = threading.Event()   # set by Stop: a render ends Blender and keeps what is finished
        self.then: str | None = None   # the job it queued when it finished (an export's 3D scenes, then the export)

    def to_dict(self, since: int | None = None) -> dict:
        d = {"id": self.id, "project": self.project, "action": self.action, "label": self.label,
             "status": self.status, "error": self.error, "created": self.created, "started": self.started,
             "finished": self.finished, "stage": self.stage, "line_count": len(self.lines),
             "last_line": self.lines[-1] if self.lines else ""}
        if self.waiting:
            d["waiting"] = self.waiting
        if self.live is not None:
            d["live"] = self.live
        if self.aside:   # (a 3D render: it can be stopped, and the Editor follows it by its scene)
            d.update(stops=True, asset=self.params.get("asset"))
        if self.then:
            d["then"] = self.then
        if since is not None:
            d["lines"] = self.lines[since:]
        return d


JOBS: dict[str, Job] = {}
JOB_QUEUE: "queue.Queue[Job]" = queue.Queue()
RENDER_QUEUE: "queue.Queue[Job]" = queue.Queue()
_current = threading.local()
_jobs_lock = threading.Lock()


def _capture(line: str) -> None:
    job = getattr(_current, "job", None)
    if job is not None:
        job.lines.append(line)


pl.LOG_HOOKS.append(_capture)


def worker(jobs: "queue.Queue[Job]" = JOB_QUEUE) -> None:
    while True:
        run_job(jobs.get())


def run_job(job: Job) -> None:
    """Run a job in this thread, capturing its log lines and charging its paid calls (the queue's worker, and an
    Assistant turn's own thread)."""
    with _jobs_lock:
        if job.status == "stopped":   # a render stopped while it waited its turn (api_stop_job): it never starts
            return
        job.status, job.started = "running", time.time()
    record_job(job)
    _current.job = job
    status = "failed"
    folder = job.charge
    try:
        with pl.charged_to(folder, job.id):
            job.fn(**job.params)
        log_spend(job, folder)
        pl.log(f"Finished: {job.label}")
        status = "done"
    except pl.Stopped as e:   # the creator's Stop is no failure: nothing to fix, and what was finished is kept
        log_spend(job, folder)
        status, job.error = "stopped", str(e)
        job.lines.append(f"[{datetime.now():%H:%M:%S}] {job.error}")
    except (Exception, SystemExit) as e:
        log_spend(job, folder)
        job.error = str(e) or type(e).__name__
        job.lines.append(f"[{datetime.now():%H:%M:%S}] FAILED: {job.error}")
        if not isinstance(e, (pl.AssistantError, pl.PictureCannotMove)):
            traceback.print_exc()
    finally:
        job.finished = time.time()
        _current.job = None
        _write_activity(job, status)
        record_job(job, status)
        job.status = status   # last, so anyone who sees the job finished also finds it in the project files


def log_spend(job: Job, folder: Path | None) -> None:
    """Add what the job's paid calls cost to its log (nothing when it spent nothing)."""
    try:
        text = pl.describe_costs(pl.cost_summary([e for e in pl.load_costs(folder) if e.get("job") == job.id]))
    except Exception as e:   # the job's own outcome matters more than its cost line
        text = f"not known ({type(e).__name__})"
    if text:
        pl.log(f"Spent on this job: {text}")


def _write_activity(job: Job, status: str) -> None:
    if not job.project:
        return
    folder = pl.PROJECTS_DIR / job.project
    if not folder.is_dir():
        return
    took = (job.finished or time.time()) - (job.started or job.created)
    with open(folder / "activity.log", "a", encoding="utf-8") as f:
        f.write(f"=== {datetime.fromtimestamp(job.created):%Y-%m-%d %H:%M} {job.label}: {status} ({took:.0f} s)\n")
        f.write("".join(line + "\n" for line in job.lines))


def all_jobs() -> list[Job]:
    """Newest first."""
    with _jobs_lock:
        return sorted(JOBS.values(), key=lambda j: -j.created)


def busy(slug: str) -> Job | None:
    return next((j for j in all_jobs() if j.project == slug and not j.aside and j.status in ("queued", "running")), None)


def enqueue(project: str | None, action: str, label: str, fn, retry: dict | None = None, **params) -> Job:
    if project and busy(project):
        abort(409, "This video already has a job queued or running. Wait for it to finish.")
    job = Job(project, action, label, fn, params, retry)
    remember_job(job)
    record_job(job)
    JOB_QUEUE.put(job)
    return job


def enqueue_render(project: str, action: str, label: str, fn, retry: dict | None = None, **params) -> Job:
    """Queue a 3D render: it waits for the render before it only, and its video stays free for every other job."""
    job = Job(project, action, label, fn, params, retry)
    job.aside = True
    remember_job(job)
    record_job(job)
    RENDER_QUEUE.put(job)
    return job


def remember_job(job: Job) -> None:
    with _jobs_lock:
        JOBS[job.id] = job
        finished = [j for j in JOBS.values() if j.status in ("done", "failed", "stopped")]
        for old in finished[:-200]:   # keep memory bounded
            JOBS.pop(old.id, None)


# ----------------------------------------------------------------------------
# Job history: each project keeps its recent jobs in jobs.json, so a failure (or a job cut off when the
# web UI stopped) is still shown after a restart, with what to fix and a way to try again.
# ----------------------------------------------------------------------------
HISTORY_FILE = "jobs.json"
HISTORY_LIMIT = 60
_history_lock = threading.Lock()

# action -> (the stage the creator sees, the tab where it is fixed)
STAGES = {
    "create": ("Script", "script"), "rewrite": ("Script", "script"), "factcheck": ("Fact-check", "script"),
    "extras": ("On-screen text", "script"), "direction": ("Script", "script"), "prepare": ("Script", "script"), "voiceover": ("Voiceover", "script"), "revoice": ("Voiceover", "script"),
    "visuals": ("Visuals", "visuals"), "find_visual": ("Visuals", "visuals"), "pick_visual": ("Visuals", "visuals"),
    "generate_visual": ("Visuals", "visuals"), "use_chart": ("Visuals", "visuals"), "write_prompt": ("Visuals", "visuals"),
    "use_drawing": ("Visuals", "visuals"), "draw_scene": ("Visuals", "visuals"), "use_scene3d": ("Visuals", "visuals"),
    "animate_visual": ("Visuals", "visuals"),
    "render": ("Render", "video"), "thumbnail": ("Thumbnail", "video"), "preview": ("Sound preview", "video"),
    "chapters": ("Chapters", "video"), "description": ("Description", "script"), "editor_describe": ("Description", "editor"), "translate": ("Translations", "video"), "dub": ("Dubbed version", "video"),
    "upload": ("Upload", "video"), "short": ("Short", "short"), "upload_short": ("Short upload", "short"),
    "build": ("Build", "video"), "editor_export": ("Export", "editor"), "editor_generate": ("Generate", "editor"),
    "editor_publish": ("Publish", "editor"), "editor_remove_bg": ("Background removal", "editor"),
    "editor_instagram": ("Instagram", "editor"), "editor_cut_sheet": ("Background removal", "editor"),
    "editor_model": ("3D character", "editor"), "editor_scene3d": ("3D scene", "editor"),
    "editor_model_ai": ("3D character", "editor"),
}
EDITOR_ACTIONS = {"editor_export", "editor_generate", "editor_publish", "editor_remove_bg", "editor_instagram",
                  "editor_cut_sheet", "editor_narrate", "editor_align", "editor_describe", "editor_scene3d",
                  "editor_model_ai"}   # jobs of the Editor: they need its document, not a script
SCENE_VISUAL_ACTIONS = {"find_visual", "pick_visual", "generate_visual", "use_chart", "write_prompt", "animate_visual",
                        "use_drawing", "draw_scene", "use_scene3d"}
# A job that succeeds also settles earlier failures of these actions (a render fetches missing visuals and needs
# the voiceover done, so it also completes a build; a build does all three)
SETTLES = {"voiceover": {"revoice"}, "render": {"visuals", "build"},
           "build": {"voiceover", "revoice", "visuals", "render"}}
# The steps of a build, and the tab where each one is fixed
BUILD_STEPS = {"Voiceover": "script", "Visuals": "visuals", "Render": "video"}


def _history_path(slug: str) -> Path:
    return pl.PROJECTS_DIR / slug / HISTORY_FILE


def job_history(slug: str) -> list[dict]:
    """The project's recent jobs, oldest first."""
    path = _history_path(slug)
    try:
        data = pl.load_json(path) if path.exists() else []
    except (OSError, ValueError):
        return []
    return [e for e in data if isinstance(e, dict) and e.get("id")] if isinstance(data, list) else []


def record_job(job: Job, status: str | None = None) -> None:
    """Save the job's state (or the given final status) in its project's jobs.json (never fails the job itself)."""
    if not job.project or not (pl.PROJECTS_DIR / job.project).is_dir():
        return
    entry = {"id": job.id, "action": job.action, "label": job.label, "status": status or job.status, "error": job.error,
             "created": job.created, "started": job.started, "finished": job.finished, "retry": job.retry,
             "stage": job.stage}
    try:
        with _history_lock:
            history = job_history(job.project)
            k = next((k for k, e in enumerate(history) if e["id"] == job.id), None)
            if k is None:
                history.append(entry)
            else:
                history[k] = dict(entry, **({"dismissed": True} if history[k].get("dismissed") else {}))
            pl.save_json(_history_path(job.project), history[-HISTORY_LIMIT:])
    except OSError as e:
        print(f"Could not save the job history of {job.project}: {e}")


def _failure_key(e: dict) -> tuple:
    scene = (e.get("retry") or {}).get("scene")
    if e["action"] in SCENE_VISUAL_ACTIONS:
        return ("scene_visual", scene)
    return (e["action"], scene if e["action"] == "revoice" else None)


def _settles(done: dict, failed: dict) -> bool:
    return _failure_key(done) == _failure_key(failed) or failed["action"] in SETTLES.get(done["action"], ())


def failure_hint(action: str, error: str, status: str) -> str:
    """What to do about a failed job, from the action and the error text."""
    e = error.lower()
    if status == "interrupted":
        return "The web interface stopped while this job was running. Finished work was kept; try again to continue."
    if action == "editor_publish" and ("did not come back" in e or "never came" in e):   # before the network hint
        return "YouTube's answer never came, so the export may or may not be there. " + pl.RECONCILE
    if action in ("upload", "upload_short", "editor_publish") and "goes on from there" in e:   # (TASK-144)
        return ("The upload broke off, and YouTube keeps what it was sent. Check your internet connection, then try "
                "again: it goes on from where it stopped.")
    if action in ("upload", "upload_short") and "did not come back" in e:
        return ("YouTube's answer never came when the last piece was sent, and it no longer knows the upload, so the "
                "video may or may not be there. Check YouTube Studio before you upload again.")
    if action == "editor_instagram":
        if "did not come back" in e or "never came" in e:
            return "Instagram's answer never came, so the Reel may or may not be posted. " + pl.IG_RECONCILE
        if "code 190" in e or "access token" in e:
            return ("Instagram did not accept the access token (a long-lived token lasts 60 days). Generate a new one "
                    "in the Meta app dashboard, put it in .env as INSTAGRAM_ACCESS_TOKEN and restart the web interface.")
        if "2207042" in e or "maximum number of posts" in e:
            return "Instagram's daily limit of API posts is reached. Try again tomorrow."
        if "resumable" in e or "upload_type" in e:
            return ("Meta refused the resumable upload for this login. In Settings, set the Instagram upload to "
                    "“through a public link” (the video is put on fal.ai's storage for Instagram to fetch) and try again.")
        if "fal.ai" in e:
            return "The video could not be put on fal.ai's storage. Check FAL_KEY and the internet connection, then try again."
    if "authentication_error" in e or "x-api-key" in e or ("anthropic" in e and ("api_key" in e or "api key" in e)):
        return "Claude did not accept the API key. Check ANTHROPIC_API_KEY in .env, then try again."
    if "credit balance" in e:
        return "Your Anthropic credit balance is too low. Add credits in the Anthropic console, then try again."
    if "elevenlabs" in e and any(w in e for w in ("401", "402", "403", "404", "429", "quota", "voice")):
        return ("ElevenLabs refused the request. Check ELEVENLABS_API_KEY, the voice ID (the channel's voice in "
                "Settings, or ELEVENLABS_VOICE_ID) and the characters left on your plan, then try again.")
    if "blender" in e and any(w in e for w in ("not found", "not a program", "too old", "did not answer as blender")):
        return ("Blender is missing, too old or not where the app looks. Settings → 3D scenes says what was found "
                "and what to install; then try again.")
    if "ffmpeg" in e and any(w in e for w in ("not found", "no such file", "not installed")):
        return "FFmpeg is missing or not on the PATH. Install it, restart the web interface and try again."
    if "--login" in e or "invalid_grant" in e or ("expired" in e and "token" in e):
        return "The YouTube sign-in has expired. Run .venv/bin/python pipeline.py --login once, then try again."
    if "quotaexceeded" in e or "quota exceeded" in e:
        return "YouTube's daily API quota is used up. Try again after it resets (midnight Pacific time)."
    if "no visual found" in e:
        return ("No search result matched. Change the scene's search words or source on the Visuals tab, "
                "or upload your own file.")
    if any(w in e for w in ("connectionerror", "connection aborted", "max retries", "timed out", "timeout",
                            "name resolution", "temporarily unavailable")):
        return "A network request failed. Check your internet connection, then try again."
    if action in ("upload", "upload_short", "editor_publish"):
        return "See the Log tab for YouTube's message, fix it and try again."
    if action == "editor_instagram":
        return "See the Log tab for Instagram's message, fix it and try again."
    return "See the Log tab for details. Finished work is kept, so trying again continues from where it stopped."


def open_failure(slug: str, script: dict | None) -> dict | None:
    """The newest failed or interrupted job that nothing has settled since (and that was not dismissed)."""
    later_done: list[dict] = []
    for e in reversed(job_history(slug)):
        status = e.get("status")
        if status in ("queued", "running"):
            if e["id"] in JOBS:
                continue   # still on its way
            status = "interrupted"   # the web UI stopped before it finished
        if status == "done":
            later_done.append(e)
            continue
        if status not in ("failed", "interrupted") or e.get("dismissed"):
            continue
        if any(_settles(d, e) for d in later_done) or (e["action"] == "create" and script):
            continue
        return describe_failure(e, status, slug)
    return None


def upload_may_be_there(slug: str | None, e: dict, status: str) -> bool:
    """Whether a new try of this failed upload could make a second copy on YouTube. An upload goes in pieces
    (TASK-144): one that broke off is gone on with, and YouTube says how far it is, and a request it refused left
    nothing there. So only two cases are left: the answer to the last piece never came and YouTube no longer knows
    the upload, or the web interface stopped and no record of an upload to go on with is beside the file."""
    if e["action"] not in ("upload", "upload_short"):
        return False
    if "did not come back" in (e.get("error") or ""):
        return True
    if status != "interrupted" or not slug:
        return False
    video = pl.PROJECTS_DIR / slug / ("short/short.mp4" if e["action"] == "upload_short" else "final.mp4")
    return not pl.upload_begun(video)


def describe_failure(e: dict, status: str, slug: str | None = None) -> dict:
    stage, tab = STAGES.get(e["action"], ("Job", "log"))
    retry = e.get("retry")
    # Paid work is confirmed with an estimate when the job starts; an upload that may have reached YouTube also
    # needs a look there first
    confirm = ("Check YouTube Studio first: if the earlier upload reached YouTube, uploading again makes a second "
               "copy. Upload again?") if upload_may_be_there(slug, e, status) else None
    label = e.get("label") or e["action"]
    step = e.get("stage") or {}
    if step.get("name") in BUILD_STEPS:   # a build stopped part-way: point at the step that failed
        stage, tab = step["name"], BUILD_STEPS[step["name"]]
        label = f"{label} (step {step['step']} of {step['of']})"
    error = e.get("error") or ("The web interface stopped before this job finished." if status == "interrupted" else "")
    return {"id": e["id"], "action": e["action"], "label": label, "status": status,
            "error": error, "at": e.get("finished") or e.get("started") or e.get("created"),
            "stage": stage, "tab": tab, "hint": failure_hint(e["action"], error, status),
            "retry": retry, "retry_confirm": confirm}


# ----------------------------------------------------------------------------
# Project helpers
# ----------------------------------------------------------------------------
def project_dir(slug: str, must_exist: bool = True) -> Path:
    if not SLUG_RE.match(slug or ""):
        abort(404, "Unknown video")
    p = pl.PROJECTS_DIR / slug
    if must_exist and not p.is_dir():
        abort(404, "Unknown video")
    return p


def require_idle(slug: str) -> None:
    if busy(slug):
        abort(409, "A job is running for this video. Wait for it to finish before changing it.")


def load_script(p: Path) -> dict | None:
    path = p / "script.json"
    return pl.load_json(path) if path.exists() else None


def need_script(p: Path) -> dict:
    script = load_script(p)
    if not script:
        abort(409, "This video has no script yet")
    return script


def mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def file_version(path: Path) -> str:
    """Changes whenever the file is replaced or rewritten (exact modification time and size)."""
    try:
        st = path.stat()
    except OSError:
        return ""
    return f"{st.st_mtime_ns:x}-{st.st_size:x}"


def file_url(slug: str, path: Path) -> str | None:
    if not path.exists():
        return None
    rel = path.relative_to(pl.PROJECTS_DIR / slug).as_posix()
    return f"/files/{slug}/{rel}?v={file_version(path)}"


def timeline_for(p: Path, script: dict) -> list[dict]:
    """Real scene lengths when the voiceover is complete, otherwise estimates (voice.current_timeline)."""
    return pl.current_timeline(p, script)


def spend(entries: list[dict], detail: bool = False) -> dict:
    """What these recorded calls cost, for the browser: totals, one line, and (in detail) a row per kind of call."""
    summary = pl.cost_summary(entries)
    out = {"usd": round(summary["usd"], 2), "characters": summary["characters"], "calls": summary["calls"],
           "elevenlabs_priced": summary["elevenlabs_priced"], "text": pl.describe_costs(summary)}
    if detail:
        out["tasks"] = [{k: t[k] for k in ("service", "label", "calls", "usd", "characters", "searches", "unpriced")}
                        for t in summary["tasks"]]
    return out


def project_state(slug: str, detail: bool = False) -> dict:
    p = pl.PROJECTS_DIR / slug
    script = load_script(p)
    meta = pl.load_meta(p)
    channel = pl.get_channel(meta.get("channel"))
    job = busy(slug)
    kind = meta.get("kind") or "video"   # "animation": an edit with no script or narration
    editor = pl.editor_state(p)
    scenes = script["scenes"] if script else []
    n = len(scenes)
    todo = pl.voiceover_todo(p, script) if script else []
    manifest = pl.load_manifest(p)
    have_asset = [i < len(manifest) and bool(manifest[i]) and Path(manifest[i]["path"]).exists() for i in range(n)]
    final = p / "final.mp4"
    newest_input = max([mtime(f) for f in (p / "audio").glob("scene_*.mp3")]
                       + [mtime(f) for f in (p / "assets").glob("scene_*")]
                       + [float(meta.get("music_changed") or 0)])
    record = pl.load_render_record(p)
    video_changes: list[str] = []
    if not final.exists():
        video = "missing"
    elif script and record.get("video"):   # rendered with a record of its inputs: name what changed since
        video_changes = pl.video_changes(record["video"], pl.video_inputs(p, script))
        video = "outdated" if video_changes or todo or not all(have_asset) else "ready"
    elif mtime(final) < newest_input or todo or not all(have_asset):   # rendered before render.json existed
        video = "outdated"
    else:
        video = "ready"
    youtube = pl.load_json(p / "youtube.json") if (p / "youtube.json").exists() else None
    short_yt = p / "short" / "youtube.json"
    stats_path = p / "stats.json"
    approved = (p / ".approved").exists()
    voiced_any = len(todo) < n
    if not script:
        step = editor["step"] if kind == "animation" else "writing" if job else "empty"
    elif not approved and not voiced_any:
        step = "review"
    elif todo:
        step = "voiceover"
    elif not all(have_asset):
        step = "visuals"
    elif video != "ready":
        step = "render"
    elif not youtube:
        step = "upload"
    else:
        step = "uploaded"
    words, chars = pl.narration_stats(script) if script else (0, 0)
    voice_now = pl.video_voice(p)
    # (the parts of a narration with pauses that are kept from an earlier reading are not read again: TASK-113)
    todo_chars = sum(pl.unread_chars(scenes[i]["narration"], pl.kept_parts(p), voice_now) for i in todo)
    thumb = p / "thumbnail.jpg"
    newest = None if thumb.exists() else pl.newest_thumbnail(p)
    age = pl.video_age(meta, channel)
    state = {
        "slug": slug,
        "title": (script or {}).get("title") or meta.get("topic") or slug,
        "topic": (script or {}).get("topic") or meta.get("topic", ""),
        "brief": meta.get("brief") if isinstance(meta.get("brief"), dict) else None,
        "age": age, "kids_default": age in pl.KID_AGES,
        "source": meta.get("source", "claude"),
        "kind": kind, "editor": editor,
        "series": pl.episode_facts(slug),   # (TASK-148) its series and its episode number there; None: in none
        "channel": {k: channel[k] for k in ("id", "name")},
        "language": meta.get("language") or channel.get("language") or "en",
        "step": step, "scenes": n, "words": words, "chars": chars,
        "minutes": round(words / pl.WORDS_PER_MINUTE, 1),
        "voice_todo": todo, "voice_todo_chars": todo_chars,
        "voice": voice_now, "channel_voice": pl.channel_voice(channel),
        "visuals_ready": sum(have_asset), "video": video, "approved": approved,
        # (TASK-149: a video without a rendered thumbnail of its own, as an animation is, shows its newest export's.
        # "thumbnail_of_export" says so: the Video tab's Thumbnail panel shows only the video's own as its thumbnail)
        "thumbnail_url": file_url(slug, newest or thumb), "thumbnail_of_export": bool(newest),
        "youtube": youtube,
        "short_youtube": pl.load_json(short_yt) if short_yt.exists() else None,
        "stats": pl.load_json(stats_path) if stats_path.exists() else None,
        "updated": max([mtime(f) for f in p.iterdir() if f.name not in ("stats.json", HISTORY_FILE, pl.COSTS_FILE, "assistant")]
                       + [mtime(p)]) if p.exists() else 0,
        "job": job.to_dict() if job else None,
        "failure": open_failure(slug, script),
        "costs": spend(pl.load_costs(p), detail),
    }
    if not detail:
        return state
    tl_path = p / "timeline.json"
    timeline = pl.load_json(tl_path) if tl_path.exists() else []
    scene_tl = timeline_for(p, script) if script else []
    scene_info = []
    pace = pl.narration_pace(p, script, todo) if script else []   # (TASK-114) a scene read much faster than the others
    for i, scene in enumerate(scenes):
        f = pl.audio_files(p, i)
        audio_state = "silent" if pl.silent_seconds(scene) is not None else \
            "missing" if not f["mp3"].exists() else ("changed" if i in todo else "current")
        asset = manifest[i] if i < len(manifest) and manifest[i] else None
        seconds = scene_tl[i]["duration"] if i < len(scene_tl) else 0
        visuals = pl.scene_visuals(asset)
        scene_info.append({
            "audio": {"state": audio_state, "url": file_url(slug, f["mp3"]) if f["mp3"].exists() else None,
                      "seconds": timeline[i]["speech"] if i < len(timeline) and audio_state == "current" else None,
                      "text": f["txt"].read_text(encoding="utf-8") if f["txt"].exists() else None,
                      "pace": pace[i] if i < len(pace) else None},
            "asset": None if not asset else dict(
                provenance(asset), query=asset.get("query"), url=file_url(slug, Path(asset["path"])), **clip_info(asset),
                size=shown_size(asset),   # (its own pixels: one smaller than the video says so, TASK-146)
                shots=[None if not s else dict(provenance(s), url=file_url(slug, Path(s["path"])), size=shown_size(s),
                                               **clip_info(s))
                       for s in asset.get("shots") or []]),
            # The visuals this scene shows (its own setting or Automatic), what Automatic would give, and how long
            # each one is on screen
            "shots_wanted": pl.shots_wanted(seconds, pl.shot_setting(scene), visuals),
            "shots_auto": pl.shots_wanted(seconds, None, visuals) if i < len(scene_tl) else 1,
            "shot_plan": pl.shot_plan(asset, seconds, pl.shot_setting(scene)) if seconds else [],
        })
    check_path = p / "factcheck.json"
    notes_path = p / "factcheck_notes.md"
    attempts = p / "attempts.json"
    preview = p / "preview_mix.mp3"
    track = pl.project_music(p, save=False)
    thumb_changes = pl.thumbnail_changes(record["thumbnail"], pl.thumbnail_inputs(p, script)) \
        if thumb.exists() and record.get("thumbnail") and script else []
    state.update({
        "short": short_state(slug, p, script, timeline_for(p, script) if script else [], meta, newest_input),
        "chapter_lines": pl.chapter_lines(script, scene_tl) if script else [],
        "translations": {"languages": pl.CAPTION_LANGUAGES,
                         "files": {lang: file_url(slug, p / f"captions_{lang}.srt") for lang in pl.CAPTION_LANGUAGES},
                         "uploaded": (youtube or {}).get("translations") or {}},
        "translation_of": meta.get("translation_of"),
        "dubs": dubs_of(slug),
        # The series the video's page offers (a limited one that has all its episodes takes no more)
        "series_list": [{"id": s["id"], "name": s["name"], "full": pl.series_full(s)} for s in pl.load_series()],
        "retention": pl.scene_retention(scene_tl, ((state["stats"] or {}).get("video") or {}).get("retention"))
        if state.get("stats") and script else [],
        "music": {"choice": meta.get("music"), "auto": bool(meta.get("music_auto")),
                  "track": track.name if track else None, "default": pl.describe_default_music(),
                  "cues": [{"scene": i, "music": pl.music_cue(s)} for i, s in enumerate(scenes) if pl.music_cue(s)]},
        "target_minutes": meta.get("minutes") or channel["minutes"],
        "script": script, "factcheck": pl.load_json(check_path) if check_path.exists() else None,
        "factcheck_notes": notes_path.read_text(encoding="utf-8") if notes_path.exists() else "",
        "scene_info": scene_info,
        "final_url": file_url(slug, final),
        "upload": None if youtube else upload_facts(final),   # (TASK-144) its size, and about how long its upload takes
        "captions_url": file_url(slug, p / "captions.srt"),
        "preview_url": file_url(slug, preview),
        "uses_ai": pl.uses_ai(manifest[:n]),   # then YouTube's synthetic-content disclosure is always set
        # What each stage still needs set up (the same checks the server makes before queuing it)
        "setup": {stage: setup_problems(p, action) for stage, action in
                  (("script", "factcheck"), ("voiceover", "voiceover"), ("render", "render"), ("build", "build"),
                   ("upload", "upload"))},
        "video_changes": video_changes,
        "video_size": [pl.W, pl.H],   # (what the video is made at: Settings, Output size)
        "thumbnail_changes": thumb_changes,
        "thumbnail_outdated": bool(thumb_changes) if record.get("thumbnail") and script
        else thumb.exists() and mtime(thumb) < mtime(p / "script.json"),
        "attempts": pl.load_json(attempts) if attempts.exists() else None,
        "jobs": [j.to_dict() for j in all_jobs() if j.project == slug][:15],
        "activity": (p / "activity.log").read_text(encoding="utf-8")[-20000:] if (p / "activity.log").exists() else "",
    })
    return state


def upload_facts(path: Path) -> dict | None:
    """What the browser says before a file is uploaded to YouTube (TASK-144): its size ("12.4 MB") and, at this
    computer's last upload speed, about how long the upload takes, in words; and under "begun" the upload of it
    that broke off and can be gone on with. None where the file is not there."""
    if not path.is_file():
        return None
    est = pl.upload_estimate(path)
    out = {"bytes": est["bytes"], "size": pl.megabytes(est["bytes"]), "seconds": est["seconds"], "words": pl.upload_words(path)}
    if est.get("begun"):
        out["begun"] = dict(est["begun"], words=f"{pl.megabytes(est['begun']['sent'])} of {pl.megabytes(est['bytes'])}")
    return out


def clip_info(visual: dict) -> dict:
    """For a clip: its length and the part of it that is used (start and end, None when not set)."""
    if visual.get("kind") != "video":
        return {}
    length = pl.clip_length(visual)
    return {"length": round(length, 2) if length else None, "start": visual.get("start"), "end": visual.get("end")}


def shown_size(visual: dict) -> tuple[int, int] | None:
    """A stored visual's own pixels, by which the Visuals tab says that the render scales it up (TASK-146). None for
    a chart or a drawing: the render draws those again at the video's size from what the scene keeps (TASK-145)."""
    return None if visual.get("source") in pl.SCENE_MADE else pl.visual_size(visual)


def provenance(asset: dict) -> dict:
    """Where a visual came from, under what licence, and how it was chosen (None when not recorded:
    visuals fetched before MyVideoGen kept this)."""
    return {"kind": asset.get("kind"), "source": asset.get("source"), "id": asset.get("id"),
            "credit": asset.get("credit", ""), "provider": asset.get("provider"),
            "license": asset.get("license") or pl.PROVIDER_LICENSES.get(asset.get("provider")),
            "chosen": asset.get("chosen")}


def short_state(slug: str, p: Path, script: dict | None, timeline: list[dict], meta: dict, newest_input: float):
    if not script:
        return None
    s = pl.short_settings(p, script, timeline)
    video = p / "short" / "short.mp4"
    changed = max(newest_input, float(meta.get("short_changed") or 0))
    yt = p / "short" / "youtube.json"
    return dict(s, url=file_url(slug, video), scene_seconds=[t["duration"] for t in timeline],
                state="missing" if not video.exists() else "outdated" if mtime(video) < changed else "ready",
                youtube=pl.load_json(yt) if yt.exists() else None, upload=None if yt.exists() else upload_facts(video),
                max_seconds=pl.SHORT_MAX_SECONDS,
                target_seconds=pl.SHORT_TARGET_SECONDS)


def dubs_of(slug: str) -> list[dict]:
    """Versions of this video in other languages."""
    out = []
    for d in sorted(pl.PROJECTS_DIR.iterdir()) if pl.PROJECTS_DIR.exists() else []:
        meta = pl.load_meta(d) if d.is_dir() else {}
        if meta.get("translation_of") == slug:
            out.append({"slug": d.name, "language": meta.get("language"), "title": meta.get("topic", d.name)})
    return out


def list_projects() -> list[dict]:
    if not pl.PROJECTS_DIR.exists():
        return []
    out = []
    for d in pl.PROJECTS_DIR.iterdir():
        if d.is_dir() and SLUG_RE.match(d.name):
            try:
                out.append(project_state(d.name))
            except (OSError, ValueError, KeyError, TypeError) as e:   # e.g. a hand-edited script.json that no longer parses
                print(f"Skipping {d.name}: {type(e).__name__}: {e}")
    return sorted(out, key=lambda s: -s["updated"])


# ----------------------------------------------------------------------------
# Script editing (with files following their scenes when scenes are moved, added or deleted)
# ----------------------------------------------------------------------------
def clean_script(new: dict, old: dict, origin: list | None = None) -> dict:
    """The script as saved from the browser, checked. `origin` maps each new scene to its old index (None: same order),
    so a page loaded before Claude wrote a scene's image prompt keeps that prompt when it saves."""
    def text(value, name, limit=None, required=False):
        if not isinstance(value, str):
            raise ValueError(f"{name} must be text")
        value = value.strip()
        if required and not value:
            raise ValueError(f"{name} cannot be empty")
        if limit and len(value) > limit:
            raise ValueError(f"{name} is longer than {limit} characters")
        return value

    scenes = new.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        raise ValueError("The script needs at least one scene")
    # Music cues name a track in the library, or "none"; a cue already saved stays allowed after its track is removed
    tracks = {t.name for t in pl.music_tracks()} | {"none", "music"} | {pl.music_cue(s) for s in old.get("scenes") or []}
    out_scenes = []
    for k, s in enumerate(scenes, start=1):
        visual = s.get("visual") or {}
        source = visual.get("source")
        if source not in SOURCES:
            raise ValueError(f"Scene {k}: visual source must be one of {', '.join(SOURCES)}")
        seconds = s.get("seconds")   # a silent scene (no narration) says how long it lasts
        narration = text(s.get("narration"), f"Scene {k} narration", 2000, seconds is None)
        if narration and not pl.without_pauses(narration).strip():   # (TASK-113: pause marks and nothing to say)
            raise ValueError(f"Scene {k}: the narration holds only pauses. Add the words to say, or make it a silent pause")
        scene = {"narration": narration,
                 "visual": {"source": source,
                            "query": text(visual.get("query", ""), f"Scene {k} visual search", 100, True)}}
        if not narration:
            if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) \
                    or not pl.SILENT_MIN <= seconds <= pl.SILENT_MAX:
                raise ValueError(f"Scene {k}: a silent scene lasts {pl.SILENT_MIN:g} to {pl.SILENT_MAX:g} seconds")
            scene["seconds"] = round(float(seconds), 1)
        o = origin[k - 1] if isinstance(origin, list) and k - 1 < len(origin) else (k - 1 if origin is None else None)
        before = old["scenes"][o] if isinstance(o, int) and not isinstance(o, bool) \
            and 0 <= o < len(old.get("scenes") or []) else {}
        saved = before.get("visual") or {}
        # The AI image prompt and the picture motion (written by Claude): absent = keep the saved ones
        prompt = visual.get("prompt") if visual.get("prompt") is not None else saved.get("prompt")
        if prompt:
            scene["visual"]["prompt"] = text(prompt, f"Scene {k} AI image prompt", 1500)
        motion = visual.get("motion") if visual.get("motion") is not None else saved.get("motion")
        if motion:
            scene["visual"]["motion"] = text(motion, f"Scene {k} picture motion", 300)
        callout, chart = pl.clean_callout(s.get("callout")), pl.clean_chart(s.get("chart"))
        if callout:
            scene["callout"] = callout
        if chart:
            scene["chart"] = chart
        if s.get("drawing"):   # the scene's drawing (TASK-100): Claude's, or the creator's own
            try:
                scene["drawing"] = pl.tidy_picture(s["drawing"])
            except ValueError as e:
                raise ValueError(f"Scene {k}'s drawing: {e}") from None
        if s.get("scene3d"):   # the scene's 3D shot (TASK-128). One kept as it was is not checked again: it stays
            try:               # with the script after a character it casts leaves the library, and its job says so
                scene["scene3d"] = s["scene3d"] if s["scene3d"] == before.get("scene3d") else pl.clean_scene_shot(s["scene3d"])
            except ValueError as e:
                raise ValueError(f"Scene {k}: {e}") from None
        pause = s.get("pause")
        if pause is not None and narration:   # quiet after the narration; absent = SCENE_PAUSE (a silent scene has none)
            if isinstance(pause, bool) or not isinstance(pause, (int, float)) or not 0 <= pause <= pl.MAX_PAUSE:
                raise ValueError(f"Scene {k}: the pause after the narration is 0 to {pl.MAX_PAUSE:g} seconds")
            scene["pause"] = round(float(pause), 2)
        shots = s.get("shots")
        if shots is not None:   # the number of visuals the scene shows; absent = automatic
            if isinstance(shots, bool) or not isinstance(shots, int) or not 1 <= shots <= pl.MAX_SHOTS:
                raise ValueError(f"Scene {k}: the number of visuals must be 1 to {pl.MAX_SHOTS}")
            scene["shots"] = shots
        transition = s.get("transition")
        if transition is not None:   # how the scene appears after the one before it; absent = the default
            if not isinstance(transition, str) or transition not in pl.TRANSITIONS:
                raise ValueError(f"Scene {k}: unknown transition {str(transition)[:40]!r}")
            scene["transition"] = transition
        cue = s.get("music")
        if cue is not None:   # from this scene on, another track or none; absent = the music carries on
            if not isinstance(cue, str) or cue not in tracks:
                raise ValueError(f"Scene {k}: the music {str(cue)[:60]!r} is not in the music library")
            scene["music"] = cue
        out_scenes.append(scene)
    tags = new.get("tags", [])
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        raise ValueError("Tags must be a list of text")
    thumb_scene = new.get("thumbnail_scene")
    if thumb_scene is not None and (not isinstance(thumb_scene, int) or not 0 <= thumb_scene < len(out_scenes)):
        thumb_scene = None
    out = {"title": text(new.get("title", ""), "Title", 100, True),
           "description": text(new.get("description", ""), "Description", 4500),
           "tags": [t.strip() for t in tags if t.strip()],
           "thumbnail_text": text(new.get("thumbnail_text", ""), "Thumbnail text", 60),
           "scenes": out_scenes,
           "topic": old.get("topic", "")}
    if thumb_scene is not None:
        out["thumbnail_scene"] = thumb_scene
    style = new.get("image_style", old.get("image_style"))   # the look all the video's AI images share
    if style:
        out["image_style"] = text(style, "AI image style", 300)
    chapters = pl.clean_chapters(new.get("chapters") if isinstance(new.get("chapters"), list) else [], len(out_scenes))
    if chapters:
        out["chapters"] = chapters
    return out


def remap_scenes(p: Path, origin: list, old_n: int) -> None:
    """Move each scene's narration clip and visual to its new position. origin[j] = old index of new scene j, or None."""
    if origin == list(range(old_n)):
        return
    if (not isinstance(origin, list)
            or any(o is not None and (not isinstance(o, int) or not 0 <= o < old_n) for o in origin)
            or len([o for o in origin if o is not None]) != len({o for o in origin if o is not None})):
        raise ValueError("Scene order is inconsistent; reload the page and try again")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    staging = p / ".remap"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir()
    manifest = pl.load_manifest(p)
    for i in range(old_n):
        d = staging / str(i)
        d.mkdir()
        for ext, f in pl.audio_files(p, i).items():
            if f.exists():
                f.replace(d / f"audio.{ext}")
        for f in (p / "assets").glob(f"scene_{i:02d}.*"):
            f.replace(d / f"asset{f.suffix}")
        for f in (p / "assets").glob(f"scene_{i:02d}_s*.*"):   # extra shots: scene_XX_s2.jpg -> shot2.jpg
            f.replace(d / f"shot{f.stem.rsplit('_s', 1)[1]}{f.suffix}")
    new_manifest = []
    for j, o in enumerate(origin):
        entry = None
        if o is not None:
            d = staging / str(o)
            for f in d.iterdir():
                if f.name.startswith("audio."):
                    f.replace(pl.audio_files(p, j)[f.suffix[1:]])
                elif f.name.startswith("asset."):
                    dest = p / "assets" / f"scene_{j:02d}{f.suffix}"
                    f.replace(dest)
                    if o < len(manifest) and manifest[o]:
                        entry = dict(manifest[o], path=str(dest))
            for f in sorted(d.glob("shot*")):
                f.replace(p / "assets" / f"scene_{j:02d}_s{f.stem[4:]}{f.suffix}")
            if entry and entry.get("shots"):
                entry["shots"] = [dict(s, path=str(p / "assets" / f"scene_{j:02d}_s{k + 2}{Path(s['path']).suffix}"))
                                  if s else None for k, s in enumerate(entry["shots"])]
        new_manifest.append(entry)
    removed = [i for i in range(old_n) if i not in origin and any((staging / str(i)).iterdir())]
    if removed:
        trash = p / ".trash" / stamp
        trash.mkdir(parents=True, exist_ok=True)
        for i in removed:
            (staging / str(i)).replace(trash / f"scene_{i:02d}")
    shutil.rmtree(staging, ignore_errors=True)
    if (p / "assets.json").exists() or any(new_manifest):
        pl.save_json(p / "assets.json", new_manifest)
    # Rendered scenes that moved are rebuilt (their zoom direction and cross-fade depend on position)
    for j, o in enumerate(origin):
        if o != j:
            (p / "segments" / f"seg_{j:02d}.mp4").unlink(missing_ok=True)
    (p / "timeline.json").unlink(missing_ok=True)
    # Keep fact-check issues pointing at the right scenes
    check_path = p / "factcheck.json"
    if check_path.exists():
        check = pl.load_json(check_path)
        for issue in check.get("issues", []):
            s = issue.get("scene")
            issue["scene"] = origin.index(s) if s in origin else None
        pl.save_json(check_path, check)


def move_to_trash(p: Path, names: list[str]) -> None:
    trash = p / ".trash" / datetime.now().strftime("%Y%m%d-%H%M%S")
    for name in names:
        src = p / name
        if src.exists():
            trash.mkdir(parents=True, exist_ok=True)
            src.replace(trash / name)


# ----------------------------------------------------------------------------
# Job bodies (they run in the worker thread)
# ----------------------------------------------------------------------------
def run_factcheck(p: Path, script: dict) -> None:
    pl.log("Fact-checking (web search)")
    check = pl.fact_check(script, p)
    pl.save_json(p / "factcheck.json", check)
    pl.write_review(p, script, check)
    words, chars = pl.narration_stats(script)
    pl.log(f"Fact-check found {len(check.get('issues', []))} issue(s). Narration: {words} words, {chars} characters")


def job_create(slug: str, topic: str, minutes: float) -> None:
    p = pl.PROJECTS_DIR / slug
    channel = pl.project_channel(p)
    pl.log(f"Writing script: {topic} (channel: {channel['name']})")
    script = pl.write_script(topic, minutes, pl.previous_titles(p, channel_id=channel["id"]), channel=channel)
    pl.add_direction(script)   # (transitions and picture motion, when CLAUDE_DIRECTION is on)
    pl.save_json(p / "script.json", script)
    run_factcheck(p, script)


def job_create_manual(slug: str, title: str, suggest: bool, factcheck: bool) -> None:
    p = pl.PROJECTS_DIR / slug
    script = pl.script_from_text(title, (p / MANUAL_TEXT).read_text(encoding="utf-8"), suggest,
                                 channel=pl.project_channel(p))
    words, chars = pl.narration_stats(script)
    pl.log(f"Your script: {len(script['scenes'])} scenes, {words} words, {chars} characters (about "
           f"{words / pl.WORDS_PER_MINUTE:.1f} min)")
    if suggest:   # (Claude helps with this script: it also suggests transitions and picture motion)
        pl.add_direction(script)
    pl.save_json(p / "script.json", script)
    if factcheck:
        run_factcheck(p, script)
    else:
        pl.write_review(p, script, {})
        pl.log("Fact-check skipped. You can run it any time with “Fact-check again” on the Script tab.")


def job_create_manual_auto(slug: str, title: str) -> None:
    p = pl.PROJECTS_DIR / slug
    script = pl.script_from_text(title, (p / MANUAL_TEXT).read_text(encoding="utf-8"), suggest=False,
                                 channel=pl.project_channel(p))
    pl.save_json(p / "script.json", script)   # (the visual plan chooses every visual; a fact-check follows)
    job_prepare(slug)


def job_factcheck(slug: str) -> None:
    p = pl.PROJECTS_DIR / slug
    run_factcheck(p, need_script(p))


def job_rewrite(slug: str, minutes: float) -> None:
    p = pl.PROJECTS_DIR / slug
    old = need_script(p)
    topic = old.get("topic") or old.get("title")
    channel = pl.project_channel(p)
    pl.log(f"Rewriting the script from scratch: {topic}")
    script = pl.write_script(topic, minutes, pl.previous_titles(p, channel_id=channel["id"]), channel=channel)
    # The old narration, visuals and renders no longer match; keep them in .trash rather than deleting
    move_to_trash(p, ["script.json", "factcheck.json", "factcheck_notes.md", "review.md", "audio", "assets",
                      "assets.json", "rejected_assets.json", "segments", "timeline.json", "video_only.mp4",
                      "narration.wav", "final.mp4", "thumbnail.jpg", "thumb_frame.jpg", "captions.srt",
                      ".approved", "preview_mix.mp3", "short", pl.RENDER_RECORD])
    pl.add_direction(script)
    pl.save_json(p / "script.json", script)
    run_factcheck(p, script)


def job_voiceover(slug: str) -> None:
    p = pl.PROJECTS_DIR / slug
    script = need_script(p)
    (p / ".approved").touch()   # the command line will not pause for review on this project again
    try:
        pl.make_voiceover(p, script)
    finally:
        _usage_cache["at"] = 0.0   # characters were spent: read the balance again next time


def job_stats() -> None:
    """Fetch views and watch time for every uploaded video and Short, saved as stats.json in each project."""
    uploads: dict[str, tuple[str, str]] = {}   # video id -> (project, "video" or "short")
    for d in sorted(pl.PROJECTS_DIR.iterdir()) if pl.PROJECTS_DIR.exists() else []:
        for kind, path in (("video", d / "youtube.json"), ("short", d / "short" / "youtube.json")):
            if d.is_dir() and path.exists():
                uploads[pl.load_json(path)["video_id"]] = (d.name, kind)
    if not uploads:
        pl.log("Nothing has been uploaded yet, so there are no statistics to fetch")
        return
    pl.log(f"Fetching statistics for {len(uploads)} upload(s)")
    stats, notes = pl.youtube_stats(list(uploads), [vid for vid, (_, kind) in uploads.items() if kind == "video"])
    for note in notes:
        pl.log(note)
    per_project: dict[str, dict] = {}
    for video_id, (slug, kind) in uploads.items():
        per_project.setdefault(slug, {})[kind] = dict(stats.get(video_id) or {}, video_id=video_id)
    fetched = datetime.now().isoformat(timespec="seconds")
    for slug, data in per_project.items():
        pl.save_json(pl.PROJECTS_DIR / slug / "stats.json", dict(data, fetched=fetched))
    pl.log(f"Statistics saved for {len(per_project)} video(s)")


def job_revoice(slug: str, scene: int) -> None:
    p = pl.PROJECTS_DIR / slug
    for f in pl.audio_files(p, scene).values():
        f.unlink(missing_ok=True)
    scenes = need_script(p)["scenes"]
    if 0 <= scene < len(scenes):   # (TASK-113) a narration with pauses is read again in all its parts
        pl.forget_parts(scenes[scene]["narration"], pl.kept_parts(p), pl.video_voice(p))
    job_voiceover(slug)


def job_visuals(slug: str) -> None:
    p = pl.PROJECTS_DIR / slug
    script = need_script(p)
    pl.gather_visuals(p, script, timeline_for(p, script))


def job_find_visual(slug: str, scene: int) -> None:
    p = pl.PROJECTS_DIR / slug
    script = need_script(p)
    pl.refetch_visual(p, script, timeline_for(p, script), scene)


def can_describe() -> bool:
    """Whether Claude can describe a scene's picture before it is generated (Settings, and a Claude key)."""
    return bool(pl.CLAUDE_IMAGE_PROMPTS and os.getenv("ANTHROPIC_API_KEY"))


def described_prompt(p: Path, scene: int, kind: str, fallback: str) -> str:
    """(TASK-097) The prompt for a scene's picture as Claude describes it from the narration: written now when the
    scene has none yet (and kept in script.json), then the video's style. A clip made from words also says how it
    moves (the scene's motion). When Claude cannot be asked, the words as sent (else the search words)."""
    script = need_script(p)
    visual = script["scenes"][scene].setdefault("visual", {})
    style = pl.video_image_style(p, script)
    if not (visual.get("prompt") or "").strip():
        pl.log(f"Claude is describing the picture for scene {scene + 1} from its narration")
        try:
            pl.write_image_prompts(script, [scene], pl.project_channel(p))
        except Exception as e:   # Claude unavailable: the words given still make a picture
            pl.log(f"  Claude could not describe it ({type(e).__name__}: {str(e)[:150]}); using the words as given")
            return fallback or pl.ai_prompt(script["scenes"][scene], style)
        pl.save_json(p / "script.json", script)
    if not (visual.get("prompt") or "").strip():
        return fallback or pl.ai_prompt(script["scenes"][scene], style)
    pl.log(f"Scene {scene + 1}'s picture: {visual['prompt']}")
    text = pl.ai_prompt(script["scenes"][scene], pl.video_image_style(p, script))   # (the style may be new too)
    motion = " ".join(str(visual.get("motion") or "").split()).rstrip(".")
    return " ".join(f"{text} Movement: {motion}.".split())[:1500] if kind == "video" and motion else text


def job_generate_visual(slug: str, prompt: str, kind: str, count: int, source: str | None = None,
                        scene: int | None = None, shot: int = 0, describe: bool = False,
                        motion: str | None = None, check: bool | None = None) -> None:
    """Generate AI visuals (kept in the video's AI visuals). With a shot, the first one is then used there: the
    scene's main visual (1) or an extra shot, which the scene is set to show. With `describe`, Claude first
    describes the scene's picture from its narration (TASK-097). An AI image to animate (`source`, moving as
    `motion`) is looked at by Claude first (TASK-098): its move, or no clip."""
    p = pl.PROJECTS_DIR / slug
    if source and scene is not None and motion is not None and pl.motion_checked(check):
        still = next((x for x in pl.ai_items(p) if x["id"] == source and x["kind"] == "image"), None)
        if still:
            move = pl.motion_for(p, scene, p / "ai" / still["file"], motion, check)
            prompt = pl.animation_prompt(move, still.get("prompt") or "")
    if describe and scene is not None and not source:
        prompt = described_prompt(p, scene, kind, prompt)
    # (a scene's own picture is asked for as large as the video, at that size's price: TASK-146; or at the model's
    # usual size, where the creator keeps it so: TASK-150)
    new = pl.generate_ai_visual(p, prompt, kind, count, source=source,
                                size=pl.ai_scene_size() if kind == "image" else None)
    pl.log("Kept in the AI visuals: " + ", ".join(item["id"] for item in new))
    if not shot or scene is None:
        return
    what = "clip" if kind == "video" else "image"
    at = shot
    try:
        for item in new[:pl.MAX_SHOTS - shot + 1]:   # (each in the next shot; any beyond the last shot stays kept)
            pl.use_visual(p, scene, item, shot=at, chosen="ai")
            at += 1
        show_shot(p, scene, at - 1)
    except (RuntimeError, OSError, ValueError) as e:
        left = ", ".join(item["id"] for item in new[at - shot:])
        raise RuntimeError(f"The AI {what}s were made and kept in the AI visuals ({left}), but could not be "
                           f"used from {placed_where(scene, at)} on: {e}" if len(new) > 1 else
                           f"The AI {what} was made and kept in the AI visuals ({left}), but could not be "
                           f"used as {placed_where(scene, at)}: {e}") from e


def job_animate_visual(slug: str, scene: int, shot: int, motion: str, check: bool | None = None) -> None:
    pl.animate_visual(pl.PROJECTS_DIR / slug, scene, shot, motion, check)


def asked_check(data: dict) -> bool | None:
    """A request's `check` (whether Claude looks at the picture before it is animated): true, false, or None for
    what Settings say."""
    return data["check"] if isinstance(data.get("check"), bool) else None


def job_pick_visual(slug: str, scene: int, candidate: dict, query: str, shot: int = 1) -> None:
    p = pl.PROJECTS_DIR / slug
    script = need_script(p)
    mine = candidate.get("folder") == pl.MINE
    pl.use_visual(p, scene, dict(candidate, query="" if mine else query), shot=shot, chosen="upload" if mine else "you")
    # Remember the search that found the main visual, so "Next result" continues from there
    visual = script["scenes"][scene].setdefault("visual", {})
    if (shot == 1 and query and candidate["source"] in SOURCES
            and (visual.get("query") != query or visual.get("source") != candidate["source"])):
        visual.update(source=candidate["source"], query=query)
        pl.save_json(p / "script.json", script)


def job_render(slug: str) -> None:
    p = pl.PROJECTS_DIR / slug
    script = need_script(p)
    todo = pl.voiceover_todo(p, script)
    if todo:
        raise RuntimeError(f"{len(todo)} scene(s) have new or changed narration. Generate the voiceover first.")
    (p / ".approved").touch()
    timeline = pl.make_voiceover(p, script)   # nothing to synthesize; this only measures the clips
    assets = pl.gather_visuals(p, script, timeline)
    pl.assemble(p, timeline, assets, script)
    pl.write_srt(p, script, timeline)
    pl.ensure_chapters(p, script, timeline)
    pl.make_thumbnail(p, script, timeline, assets)
    pl.log("Captions and thumbnail updated")


def set_stage(name: str, step: int, of: int) -> None:
    """Report which step of a multi-step job is running (shown in the browser and kept in jobs.json)."""
    job = getattr(_current, "job", None)
    if job is not None:
        job.stage = {"name": name, "step": step, "of": of}
        record_job(job)
    pl.log(f"Step {step} of {of}: {name}")


def upload_progress(name: str, percent: int, of: int = 100, detail: str = "") -> None:
    """How far an upload is (TASK-144): the job's stage at every piece, for the browser ("percent": the step is
    one, no step of a list), and a line in its log and in jobs.json at each new percent only."""
    job = getattr(_current, "job", None)
    before = (job.stage or {}) if job is not None else {}
    if job is not None:
        job.stage = {"name": name, "step": percent, "of": of, "detail": detail, "percent": True}
    if job is None or (before.get("name"), before.get("step")) != (name, percent):
        if job is not None:
            record_job(job)
        pl.log(f"{name}: {percent}%" + (f" ({detail})" if detail else ""))


def job_build(slug: str) -> None:
    """The preview in one go: voiceover, missing visuals, render. Each step skips work that is already done,
    so a build that failed part-way continues from the step that failed."""
    set_stage("Voiceover", 1, 3)
    job_voiceover(slug)
    set_stage("Visuals", 2, 3)
    job_visuals(slug)
    set_stage("Render", 3, 3)
    job_render(slug)


def job_prepare(slug: str, topic: str | None = None, minutes: float = 6.0) -> None:
    """Everything up to the review with Claude deciding (videogen.auto.prepare); the creator then builds."""
    p = pl.PROJECTS_DIR / slug
    script = pl.load_json(p / "script.json") if (p / "script.json").exists() else None
    pl.prepare(p, script, set_stage, lambda origin, old_n: remap_scenes(p, origin, old_n), topic=topic, minutes=minutes)


def job_extras(slug: str) -> None:
    p = pl.PROJECTS_DIR / slug
    script = need_script(p)
    added = pl.suggest_extras(script)
    pl.save_json(p / "script.json", script)
    pl.log(f"Suggested {added['callouts']} on-screen text(s) and {added['charts']} chart(s); "
           "scenes that already had them were left alone")


def job_direction(slug: str) -> None:
    p = pl.PROJECTS_DIR / slug
    script = need_script(p)
    old_n = len(script["scenes"])
    added = pl.suggest_direction(script)
    if added.get("origin"):   # silent scenes were inserted: narration clips and visuals move with their scenes
        remap_scenes(p, added["origin"], old_n)
    pl.save_json(p / "script.json", script)
    check_path = p / "factcheck.json"
    pl.write_review(p, script, pl.load_json(check_path) if check_path.exists() else {})
    pl.log(f"Claude suggested {added['transitions']} transition(s), how {added['motions']} picture(s) could move "
           f"when animated, {added.get('pauses', 0)} silent scene(s), {added.get('beats', 0)} longer pause(s) after "
           f"a line and {added.get('breaths', 0)} short stop(s) inside a line (a [pause] in the narration: a scene "
           "that was narrated is narrated again); what scenes already had was left alone")


def job_write_prompt(slug: str, scene: int) -> None:
    """Claude writes (or rewrites) one scene's AI image prompt, in the video's image style."""
    p = pl.PROJECTS_DIR / slug
    script = need_script(p)
    pl.write_image_prompts(script, [scene], pl.project_channel(p))
    pl.save_json(p / "script.json", script)
    pl.log(f"Scene {scene + 1}'s image prompt: {script['scenes'][scene]['visual'].get('prompt', '')}")


def job_use_chart(slug: str, scene: int, shot: int = 1) -> None:
    p = pl.PROJECTS_DIR / slug
    script = need_script(p)
    chart = script["scenes"][scene].get("chart")
    if not chart:
        raise RuntimeError(f"Scene {scene + 1} has no chart yet")
    pl.use_chart(p, scene, chart, shot=shot)
    show_shot(p, scene, shot)


def job_use_drawing(slug: str, scene: int, shot: int = 1) -> None:
    """The scene's drawing becomes its visual: a picture, or a clip when it moves (free: the app draws it)."""
    p = pl.PROJECTS_DIR / slug
    script = need_script(p)
    drawing = script["scenes"][scene].get("drawing")
    if not drawing:
        raise RuntimeError(f"Scene {scene + 1} has no drawing yet")
    pl.use_drawing(p, scene, drawing, shot=shot)
    show_shot(p, scene, shot)


def job_use_scene3d(slug: str, scene: int, shot: int = 1) -> None:
    """The scene's 3D shot becomes its visual: Blender renders it on this computer (free; it takes minutes)."""
    p = pl.PROJECTS_DIR / slug
    data = need_script(p)["scenes"][scene].get("scene3d")
    if not data:
        raise RuntimeError(f"Scene {scene + 1} has no 3D shot yet")
    job = getattr(_current, "job", None)

    def progress(done: int, of: int) -> None:
        if job is not None:   # (every frame: kept in memory only, as job_editor_scene3d does)
            job.stage = {"name": "Rendering", "step": done, "of": of}

    try:
        pl.use_scene3d(p, scene, data, shot=shot, on_progress=progress, stop=job.stop if job else None)
    except ValueError as e:   # (a character it casts has left the library since the shot was written)
        raise RuntimeError(str(e)) from None
    show_shot(p, scene, shot)


def job_draw_scene(slug: str, scene: int, hint: str = "", shot: int = 1) -> None:
    """Claude draws the scene's picture (paid: one Claude call, or two when the first drawing cannot be used), the
    script keeps it, and it becomes the scene's visual."""
    p = pl.PROJECTS_DIR / slug
    script = need_script(p)
    pl.log(f"Claude is drawing scene {scene + 1}" + (f": {hint}" if hint else " from its narration"))
    drawing = pl.scene_drawing(p, script, scene, hint)
    script["scenes"][scene]["drawing"] = drawing
    pl.save_json(p / "script.json", script)
    moving = sum(1 for s in drawing["shapes"] if s.get("to"))
    pl.log(f"Scene {scene + 1}'s drawing “{drawing['name']}”: {_count(len(drawing['shapes']), 'shape')}"
           + (f", {moving} of them moving for {drawing['seconds']:g} s" if moving else ""))
    pl.use_drawing(p, scene, drawing, shot=shot)
    show_shot(p, scene, shot)


def show_shot(p: Path, scene: int, shot: int) -> None:
    """After a visual is placed as shot `shot` of a scene, make sure the scene shows it: a scene set to fewer visuals
    is set to that many, and so is one left Automatic when Automatic would stop before it."""
    if shot <= 1:
        return
    script = need_script(p)
    s = script["scenes"][scene]
    setting = pl.shot_setting(s)
    if setting and setting >= shot:
        return
    if not setting:
        timeline, manifest = timeline_for(p, script), pl.load_manifest(p)
        asset = manifest[scene] if scene < len(manifest) else None
        if scene < len(timeline) and pl.shots_wanted(timeline[scene]["duration"], None, pl.scene_visuals(asset)) >= shot:
            return
    s["shots"] = shot
    pl.save_json(p / "script.json", script)
    pl.log(f"Scene {scene + 1} now shows {shot} visuals")


def check_shot(p: Path, i: int, shot) -> int:
    """Where a visual a job makes goes: shot 1 (the main visual) to MAX_SHOTS. An extra shot needs the scene's main
    visual first: checked by the estimate too, so nothing is paid for that could not be placed."""
    if isinstance(shot, bool) or not isinstance(shot, int) or not 1 <= shot <= pl.MAX_SHOTS:
        raise ValueError("Unknown shot")
    manifest = pl.load_manifest(p)
    if shot > 1 and (i >= len(manifest) or not manifest[i]):
        raise ValueError(f"Scene {i + 1} needs its main visual before extra shots")
    return shot


def visual_count(data: dict) -> int:
    """How many AI visuals a request makes: 1 to 4 images, 1 to AI_MAX_CLIPS clips, one clip from an image."""
    if data.get("source"):
        return 1
    most = pl.AI_MAX_CLIPS if data.get("kind") == "video" else 4
    try:
        return min(max(int(data.get("count") or 1), 1), most)
    except (TypeError, ValueError):
        return 1


def placement(p: Path, script: dict, i: int, shot: int, kind: str, count: int, clip: float | None = None) -> dict | None:
    """What scene i would show once `count` new visuals of a kind are placed from shot `shot` on (FR-A50), with what
    the scene has now: its length, and for each new one its shot, the seconds it is on screen, and for a clip how
    many times it plays to fill them. None when the scene's length is not known."""
    timeline = timeline_for(p, script)
    if i >= len(timeline) or not timeline[i].get("duration"):
        return None
    seconds = float(timeline[i]["duration"])
    manifest = pl.load_manifest(p)
    asset = manifest[i] if i < len(manifest) else None
    stored = [asset] + list((asset or {}).get("shots") or [])
    n = min(count, pl.MAX_SHOTS - shot + 1)
    stored += [None] * max(0, shot - 1 + n - len(stored))
    for k in range(n):
        stored[shot - 1 + k] = {"kind": kind, "new": shot + k,
                                **({"seconds": float(clip or pl.AI_CLIP_SECONDS)} if kind == "video" else {})}
    visuals = [v for k, v in enumerate(stored)
               if v and (k == 0 or v.get("new") or Path(v.get("path", "")).exists())]
    setting, last = pl.shot_setting(script["scenes"][i]), shot + n - 1
    if not (setting and setting >= last) and (setting or pl.shots_wanted(seconds, None, visuals) < last):
        setting = last   # (as show_shot sets it)
    shown = visuals[:pl.shots_wanted(seconds, setting, visuals)]
    out = []
    for v, frames in zip(shown, pl.split_frames(round(seconds * pl.FPS), shown)):
        if v.get("new"):
            on = frames / pl.FPS
            row = {"shot": v["new"], "seconds": round(on, 1)}
            if kind == "video":
                row["plays"] = round(on / (clip or pl.AI_CLIP_SECONDS), 1)
            out.append(row)
    return {"seconds": round(seconds, 1), "visuals": len(shown), "shots": out}


def placed_where(scene: int, shot: int) -> str:
    return f"scene {scene + 1}'s main visual" if shot == 1 else f"shot {shot} of scene {scene + 1}"


def job_chapters(slug: str) -> None:
    p = pl.PROJECTS_DIR / slug
    script = need_script(p)
    script["chapters"] = pl.suggest_chapters(script, timeline_for(p, script))
    pl.save_json(p / "script.json", script)
    pl.log(f"Chapters: {', '.join(c['title'] for c in script['chapters'])}")


def job_description(slug: str) -> None:
    """Claude writes the video's description as YouTube shows one, from its narration (TASK-110): it takes the
    place of the description the script had."""
    p = pl.PROJECTS_DIR / slug
    script = need_script(p)
    script["description"] = pl.describe_video(script, pl.project_channel(p))
    pl.save_json(p / "script.json", script)
    pl.log(f"Description written ({len(script['description']):,} characters): {script['description'].splitlines()[0][:120]}")


def job_short(slug: str) -> None:
    p = pl.PROJECTS_DIR / slug
    script = need_script(p)
    if pl.voiceover_todo(p, script):
        raise RuntimeError("Some scenes have new or changed narration. Generate the voiceover first.")
    timeline = pl.make_voiceover(p, script)   # nothing to synthesize; this only measures the clips
    assets = pl.gather_visuals(p, script, timeline)
    pl.make_short(p, script, timeline, assets)


def job_upload_short(slug: str, privacy: str, publish_at: str | None, synthetic: bool, kids: bool | None = None) -> None:
    p = pl.PROJECTS_DIR / slug
    script = need_script(p)
    done = p / "short" / "youtube.json"
    if done.exists():
        raise RuntimeError(f"This Short is already uploaded: {pl.load_json(done)['url']}")
    if (project_state(slug, detail=True)["short"] or {}).get("state") != "ready":
        raise RuntimeError("The Short is missing or out of date. Make it first.")
    args = SimpleNamespace(yes=True, privacy=privacy, publish_at=publish_at, synthetic=synthetic, kids=kids)
    video_id = pl.upload_short(p, script, pl.load_manifest(p)[:len(script["scenes"])], args, progress=upload_progress)
    pl.save_json(done, {"video_id": video_id, "url": f"https://youtube.com/shorts/{video_id}",
                        "uploaded_at": datetime.now().isoformat()})


def job_thumbnail(slug: str) -> None:
    p = pl.PROJECTS_DIR / slug
    script = need_script(p)
    n = len(script["scenes"])
    if not all((p / "segments" / f"seg_{i:02d}.mp4").exists() for i in range(n)):
        raise RuntimeError("Render the video first; the thumbnail is taken from a rendered scene")
    timeline = pl.load_json(p / "timeline.json")
    pl.make_thumbnail(p, script, timeline, pl.load_manifest(p)[:n])
    pl.log("Thumbnail updated")


def job_preview(slug: str, seconds: float) -> None:
    p = pl.PROJECTS_DIR / slug
    pl.preview_mix(p, p / "preview_mix.mp3", seconds)
    pl.log(f"Sound preview ready ({seconds:g} s, voice tone {pl.VOICE_TONE}, "
           f"{pl.describe_music(pl.project_music(p, save=False))})")


def job_upload(slug: str, privacy: str, publish_at: str | None, synthetic: bool, kids: bool | None = None) -> None:
    p = pl.PROJECTS_DIR / slug
    script = need_script(p)
    if (p / "youtube.json").exists():
        raise RuntimeError(f"Already uploaded: {pl.load_json(p / 'youtube.json')['url']}")
    if project_state(slug)["video"] != "ready":
        raise RuntimeError("The video is missing or outdated. Render it first.")
    args = SimpleNamespace(yes=True, privacy=privacy, publish_at=publish_at, synthetic=synthetic, kids=kids)
    assets = pl.load_manifest(p)[:len(script["scenes"])]
    video_id = pl.upload(p, script, assets, args, progress=upload_progress)
    pl.save_json(p / "youtube.json", {"video_id": video_id, "url": f"https://youtu.be/{video_id}",
                                      "uploaded_at": datetime.now().isoformat(),
                                      # (as upload_status sets it: AI visuals are always disclosed)
                                      "synthetic": bool(synthetic) or pl.uses_ai(assets)})
    if pl.CAPTION_LANGUAGES:
        try:
            pl.upload_translations(p, script, assets, pl.CAPTION_LANGUAGES)
        except Exception as e:   # the video is uploaded; translations can be added later from the Video tab
            pl.log(f"Translations not added ({type(e).__name__}: {str(e)[:200]})")


def job_translate(slug: str) -> None:
    p = pl.PROJECTS_DIR / slug
    script = need_script(p)
    if not pl.CAPTION_LANGUAGES:
        raise RuntimeError("Choose caption languages in Settings first")
    if not (p / "timeline.json").exists() or pl.voiceover_todo(p, script):
        raise RuntimeError("Generate the voiceover first; the captions are timed to it")
    if (p / "youtube.json").exists():
        pl.upload_translations(p, script, pl.load_manifest(p)[:len(script["scenes"])], pl.CAPTION_LANGUAGES)
    else:
        timeline = pl.load_json(p / "timeline.json")
        for lang in pl.CAPTION_LANGUAGES:
            if lang != pl.video_language(p):
                pl.write_translated_captions(p, script, timeline, lang)
        pl.log("Translated captions are ready; they are added to the video when it is uploaded")


def job_dub(slug: str, language: str) -> None:
    dest = pl.make_dub(pl.PROJECTS_DIR / slug, language)
    pl.log(f"Open it from the Videos page: {dest.name}")


# ----------------------------------------------------------------------------
# Request guard and error format
# ----------------------------------------------------------------------------
@app.before_request
def guard():
    # Only answer requests addressed to this computer (blocks DNS-rebinding tricks), and require a
    # custom header on changes, which other websites' pages cannot send (blocks cross-site requests).
    raw = request.host or ""
    host = raw[1:raw.find("]")] if raw.startswith("[") else raw.split(":")[0]
    if host not in ALLOWED_HOSTS:
        abort(403, "This interface only answers on localhost")
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("X-Requested-By") != "myvideogen":
        abort(403, "Missing X-Requested-By header")


@app.errorhandler(HTTPException)
def http_error(e):
    return jsonify({"error": e.description}), e.code


@app.errorhandler(ValueError)
def value_error(e):
    return jsonify({"error": str(e)}), 400


def body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400, "Expected a JSON object")
    return data


# ----------------------------------------------------------------------------
# Routes: pages and files
# ----------------------------------------------------------------------------
@app.get("/")
def index():
    return send_file(STATIC_DIR / "index.html", max_age=0)


@app.get("/static/<path:name>")
def static_file(name):
    path = (STATIC_DIR / name).resolve()
    if STATIC_DIR.resolve() not in path.parents or not path.is_file():
        abort(404)
    return send_file(path, max_age=0)


@app.get("/files/<slug>/<path:rel>")
def project_file(slug, rel):
    p = project_dir(slug).resolve()
    path = (p / rel).resolve()
    if p not in path.parents or not path.is_file():
        abort(404)
    # A URL from file_url() names one exact version of the file, and a replaced file gets a new URL,
    # so the browser may keep it instead of asking again each time the page is drawn.
    if request.args.get("v") == file_version(path):
        resp = send_file(path, max_age=365 * 24 * 3600, conditional=True)
        resp.cache_control.immutable = True
        return resp
    return send_file(path, max_age=0, conditional=True)


# ----------------------------------------------------------------------------
# Routes: projects
# ----------------------------------------------------------------------------
@app.get("/api/projects")
def api_projects():
    return jsonify(list_projects())


@app.get("/api/costs")
def api_costs():
    """What has been spent on all videos together, and on calls made outside a video (topic ideas)."""
    return jsonify({"videos": spend(pl.all_costs(outside=False)), "outside": spend(pl.load_costs(None))})


@app.post("/api/projects")
def api_create_project():
    data = body()
    if data.get("kind") == "animation":
        return create_animation_project(data)
    if data.get("mode") == "manual":
        return create_manual_project(data)
    topic = str(data.get("topic", "")).strip()
    if not topic:
        raise ValueError("Enter a topic")
    minutes = float(data.get("minutes") or 6)
    if not 1 <= minutes <= 30:
        raise ValueError("Length must be between 1 and 30 minutes")
    slug = pl.slugify(topic)
    p = project_dir(slug, must_exist=False)
    if (p / "script.json").exists() or busy(slug):
        abort(409, f"A video for this topic already exists ({slug})")
    if problems := setup_problems(p, "create"):
        abort(409, " ".join(problems))
    channel = channel_id(data)
    brief = clean_brief(data.get("brief"))
    age = clean_age(data.get("age"), channel)
    series = wanted_series(data)
    p.mkdir(parents=True, exist_ok=True)
    pl.save_json(p / "project.json", {"topic": topic, "minutes": minutes, "channel": channel, "age": age,
                                      "created": datetime.now().isoformat(), **({"brief": brief} if brief else {})})
    pl.set_series(slug, series or None)   # (None: out of the place a removed video of the same name had in a series)
    if data.get("auto"):   # the whole preparation, up to the review
        job = enqueue(slug, "create", "Prepare the whole video", job_prepare, slug=slug, topic=topic, minutes=minutes)
    else:
        job = enqueue(slug, "create", "Write and fact-check the script", job_create, slug=slug, topic=topic, minutes=minutes)
    if data.get("from_queue") and TOPICS_PATH.exists():
        comments, topics = read_queue()
        write_queue(comments, [t for t in topics if t != topic])
    return jsonify({"slug": slug, "job": job.to_dict()})


BRIEF_FIELDS = {"audience": 160, "tone": 160, "style": 300}


def clean_brief(value) -> dict | None:
    """A video's brief (who it is for, its tone, style notes), kept in project.json; None when empty."""
    if not value:
        return None
    if not isinstance(value, dict):
        raise ValueError("The brief must have an audience, a tone and style notes")
    out = {}
    for key, limit in BRIEF_FIELDS.items():
        text = " ".join(str(value.get(key) or "").split())
        if len(text) > limit:
            raise ValueError(f"The brief's {key} is longer than {limit} characters")
        if text:
            out[key] = text
    return out or None


def clean_age(value, channel: str) -> str:
    """Who a new video is for: the age range asked for, else its channel's."""
    age = str(value or "")
    if not age:
        return pl.video_age({}, pl.get_channel(channel))
    if age not in pl.AGES:
        raise ValueError("Unknown age range")
    return age


def channel_id(data: dict) -> str:
    """The channel a new video belongs to: the one asked for, or the default channel."""
    channels = pl.load_channels()
    wanted = data.get("channel") or channels["default"]
    if wanted not in {c["id"] for c in channels["channels"]}:
        raise ValueError("Unknown channel")
    return wanted


def wanted_series(data: dict) -> str | None:
    """The series a new video is to join as its next episode (None: none), checked before the video is made."""
    sid = str(data.get("series") or "")
    if not sid:
        return None
    s = pl.find_series(sid)
    if not s:
        raise ValueError("That series no longer exists")
    if pl.series_full(s):
        raise ValueError(f"“{s['name']}” already has all {s['planned']} of its episodes. Plan more episodes for it, "
                         "or start this video outside the series.")
    return sid


def create_animation_project(data: dict):
    """A project that is only an edit (the Editor's blank canvas): no topic, script or narration."""
    title = " ".join(str(data.get("title") or "").split())
    if not title:
        raise ValueError("Enter a title")
    if len(title) > 100:
        raise ValueError("The title is longer than 100 characters")
    canvas = str(data.get("canvas") or "9:16")
    if canvas not in pl.CANVASES:
        raise ValueError("Choose a 9:16 or a 16:9 canvas")
    slug = pl.slugify(title)
    p = project_dir(slug, must_exist=False)
    if p.exists() or busy(slug):
        abort(409, f"A video with this title already exists ({slug})")
    channel = channel_id(data)
    template = str(data.get("template") or "")
    if template and (pl.library_item(template) or {}).get("kind") != "template":
        raise ValueError("That template no longer exists")
    brief = clean_brief(data.get("brief"))
    age = clean_age(data.get("age"), channel)
    series = wanted_series(data)
    doc = pl.new_animation(p, title, canvas, channel)
    pl.save_meta(p, dict(pl.load_meta(p), age=age, **({"brief": brief} if brief else {})))
    pl.set_series(slug, series or None)   # (None: out of the place a removed video of the same name had in a series)
    if template:   # the Videos page's "Template": the edit starts as the template's, on the template's canvas
        doc = pl.apply_template(p, template)
    return jsonify({"slug": slug, "job": None, "editor": editor_payload(slug, p, doc)})


def create_manual_project(data: dict):
    """A video from narration you wrote: kept word for word, then (optionally) visuals and fact-check."""
    title = " ".join(str(data.get("title") or "").split())
    text = str(data.get("script") or "")
    if not title:
        raise ValueError("Enter a title")
    if len(title) > 100:
        raise ValueError("The title is longer than 100 characters")
    if len(text) > 60_000:
        raise ValueError("The script is longer than 60,000 characters")
    scenes = pl.parse_manual_script(text)
    if not scenes:
        raise ValueError("Paste or type the narration")
    if len(scenes) > 200:
        raise ValueError(f"That is {len(scenes)} scenes; use at most 200")
    slug = pl.slugify(title)
    p = project_dir(slug, must_exist=False)
    if (p / "script.json").exists() or busy(slug):
        abort(409, f"A video with this title already exists ({slug})")
    channel = channel_id(data)
    brief = clean_brief(data.get("brief"))
    age = clean_age(data.get("age"), channel)
    suggest, factcheck = bool(data.get("suggest", True)), bool(data.get("factcheck", True))
    if (suggest or factcheck) and (problems := setup_problems(p, "create")):
        abort(409, " ".join(problems) + " Or turn off both Claude options to create the project without it.")
    series = wanted_series(data)
    p.mkdir(parents=True, exist_ok=True)
    pl.set_series(slug, series or None)   # (None: out of the place a removed video of the same name had in a series)
    (p / MANUAL_TEXT).write_text(text, encoding="utf-8")   # kept, so nothing is lost if preparing it fails
    words = len(" ".join(pl.without_pauses(s["narration"]) for s in scenes).split())
    pl.save_meta(p, {"topic": title, "minutes": round(words / pl.WORDS_PER_MINUTE, 1), "source": "manual",
                     "channel": channel, "age": age,
                     "manual": {"suggest": suggest, "factcheck": factcheck}, "created": datetime.now().isoformat(),
                     **({"brief": brief} if brief else {})})
    job = start_manual_job(slug, title, suggest, factcheck, auto=bool(data.get("auto")))
    return jsonify({"slug": slug, "job": job.to_dict(), "scenes": len(scenes)})


def start_manual_job(slug: str, title: str, suggest: bool, factcheck: bool, auto: bool = False) -> Job:
    if auto:   # your narration as written, then the whole preparation (fact-check, extras, visuals...)
        return enqueue(slug, "create", "Prepare the whole video", job_create_manual_auto, slug=slug, title=title)
    label = "Prepare your script" + (" and fact-check it" if factcheck else "")
    return enqueue(slug, "create", label, job_create_manual, slug=slug, title=title, suggest=suggest,
                   factcheck=factcheck)


@app.post("/api/projects/<slug>/prepare")
def api_prepare_again(slug):
    """Try again to prepare a script you pasted, after a failure (the text is in my_script.txt)."""
    p = project_dir(slug)
    meta = pl.load_meta(p)
    if (p / "script.json").exists() or not (p / MANUAL_TEXT).exists():
        abort(409, "There is no pasted script waiting to be prepared")
    opts = meta.get("manual") or {}
    suggest, factcheck = bool(opts.get("suggest", True)), bool(opts.get("factcheck", True))
    if (suggest or factcheck) and (problems := setup_problems(p, "create")):
        abort(409, " ".join(problems))
    job = start_manual_job(slug, meta.get("topic") or slug, suggest, factcheck)
    return jsonify(job.to_dict())


@app.get("/api/projects/<slug>")
def api_project(slug):
    project_dir(slug)
    return jsonify(project_state(slug, detail=True))


@app.put("/api/projects/<slug>/script")
def api_save_script(slug):
    p = project_dir(slug)
    require_idle(slug)
    data = body()
    old = need_script(p)
    origin = data.get("origin")
    new = clean_script(data.get("script") or {}, old, origin)
    if origin is not None:
        if len(origin) != len(new["scenes"]):
            raise ValueError("Scene order does not match the scenes; reload the page and try again")
        remap_scenes(p, origin, len(old["scenes"]))
    pl.save_json(p / "script.json", new)
    check_path = p / "factcheck.json"
    pl.write_review(p, new, pl.load_json(check_path) if check_path.exists() else {})
    return jsonify(project_state(slug, detail=True))


ACTIONS = {
    "factcheck": ("Fact-check the script again", job_factcheck),
    "voiceover": ("Generate the voiceover", job_voiceover),
    "visuals": ("Fetch visuals", job_visuals),
    "render": ("Render the video", job_render),
    "build": ("Build the preview", job_build),
    "thumbnail": ("Update the thumbnail", job_thumbnail),
    "short": ("Make the Short", job_short),
    "chapters": ("Suggest chapters", job_chapters),
    "description": ("Write the description", job_description),
    "translate": ("Translate the captions", job_translate),
    "extras": ("Suggest on-screen text and charts", job_extras),
    "direction": ("Suggest transitions, picture motion and pauses", job_direction),
    "prepare": ("Prepare the whole video", job_prepare),
}
# What each action needs set up before it is queued (checked by setup_problems)
NEEDS = {
    "voiceover": ("voice", "ffmpeg"), "revoice": ("voice", "ffmpeg"), "build": ("voice", "ffmpeg"),
    "render": ("ffmpeg",), "short": ("ffmpeg",), "preview": ("ffmpeg",), "thumbnail": ("ffmpeg",),
    "create": ("claude",), "factcheck": ("claude",), "rewrite": ("claude",), "extras": ("claude",),
    "direction": ("claude",), "prepare": ("claude",),
    "chapters": ("claude",), "description": ("claude",), "editor_describe": ("claude",), "translate": ("claude",), "dub": ("claude",), "write_prompt": ("claude",),
    "draw_scene": ("claude", "ffmpeg"), "use_drawing": ("ffmpeg",),
    "upload": ("youtube",), "upload_short": ("youtube",), "editor_export": ("ffmpeg",), "editor_generate": ("fal",),
    "editor_publish": ("youtube",), "editor_remove_bg": ("fal",), "editor_instagram": ("instagram",),
    "editor_cut_sheet": ("fal",), "editor_narrate": ("voice",), "editor_align": ("elevenlabs",),
    "editor_scene3d": ("blender", "ffmpeg"), "editor_model": ("blender",),   # (3D scenes, docs/SCENES_3D_PLAN.md)
    "editor_model_ai": ("fal", "blender"), "use_scene3d": ("blender", "ffmpeg"),
}


def setup_problems(p: Path | None, action: str, speaks: dict | None = None) -> list[str]:
    """What has to be set up before `action` can run for project p, each with its fix (empty when ready); `speaks`
    is the voice to check instead of the video's (a character's line in the Editor). p is None for work that belongs
    to no video and needs neither a script nor a voice (a 3D character read for the library)."""
    needs = NEEDS.get(action, ())
    problems = []
    if "claude" in needs and not os.getenv("ANTHROPIC_API_KEY"):
        problems.append("Add your Anthropic API key (ANTHROPIC_API_KEY) to .env.")
    if action == "build":   # a build needs the voice only while some narration is still missing
        script = load_script(p)
        if script and not pl.voiceover_todo(p, script):
            needs = ("ffmpeg",)
    speaks = (speaks or pl.video_voice(p)) if "voice" in needs else {}
    whose = f"{speaks['character']}'s voice" if speaks.get("character") and not speaks.get("narrator") else "this video's voice"
    if speaks and speaks["provider"] in pl.FAL_VOICES:   # (MiniMax and Kokoro speak through fal.ai, or Kokoro here)
        if pl.speaks_here(speaks["provider"]):   # (TASK-099) on this computer: no key, but the package and its files
            local = pl.kokoro_local_status()
            if not local["ready"]:
                problems.append(f"{local['problem']}. {whose[0].upper()}{whose[1:]} is a Kokoro voice; Kokoro can "
                                "also be set back to fal.ai there.")
        elif not pl.FAL_KEY:
            problems.append(f"Add your fal.ai key (FAL_KEY) to .env: {whose} "
                            f"({pl.VOICE_PROVIDERS[speaks['provider']]}) speaks through fal.ai.")
        language = pl.video_language(p)
        if speaks["provider"] == "kokoro" and language != "en":
            problems.append(f"Kokoro reads English only, and this video is in {pl.LANGUAGES.get(language, language)}: "
                            + (f"choose another voice for {speaks['character']} in the Editor's Inspector (Voice)."
                               if whose != "this video's voice" else "choose another voice on the Video tab (Voice)."))
    elif "elevenlabs" in needs or "voice" in needs:
        if not pl.ELEVENLABS_API_KEY:
            problems.append("Add your ElevenLabs API key (ELEVENLABS_API_KEY) to .env.")
        if speaks and not speaks["id"]:
            channel = pl.project_channel(p)
            problems.append(f"Choose an ElevenLabs voice: on the Video tab (Voice), for the channel “{channel['name']}” "
                            f"in Settings, or ELEVENLABS_VOICE_ID in .env.")
    if "ffmpeg" in needs and not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        problems.append("Install FFmpeg (with ffprobe) and restart the web interface.")
    if "blender" in needs:   # (only these jobs: a missing Blender is never one of pl.settings_problems())
        if not pl.SCENES_3D:
            problems.append("Switch 3D scenes on in Settings → 3D scenes.")
        elif not (blender := pl.blender_status())["ready"]:
            problems.append(blender["problem"] + ".")
    if "fal" in needs and not pl.ai_enabled():
        problems.append("Add your fal.ai key (FAL_KEY) to .env and switch AI visuals on in Settings (AI_VISUALS).")
    if "youtube" in needs:
        if not pl.YT_TOKEN.exists():
            problems.append("Uploading is not set up: client_secret.json is missing (see the README)."
                            if not pl.YT_CLIENT_SECRETS.exists()
                            else "Sign in to YouTube once from a terminal with: .venv/bin/python pipeline.py --login")
        else:   # a recent lookup found the sign-in expired (no new network call here)
            cached = _channel_cache["data"]
            if cached and cached.get("status") == "expired" and _channel_cache["token"] == file_version(pl.YT_TOKEN) \
                    and time.time() - _channel_cache["at"] < 300:
                problems.append(cached["message"])
    if "instagram" in needs:
        if not pl.ig_enabled():
            problems.append(pl.IG_NOT_SET_UP)
        else:
            if pl.ig_upload_mode() == "link" and not pl.FAL_KEY:
                problems.append("Instagram fetches the video from a public link, which the Editor gets from fal.ai's storage: "
                                "add FAL_KEY to .env, or set the Instagram upload to “from this computer” in Settings "
                                "(Facebook Login for Business).")
            cached = _account_cache["data"]   # a recent check found the token invalid (no new network call here)
            if cached and cached.get("status") == "invalid" and _account_cache["key"] == _ig_key() \
                    and time.time() - _account_cache["at"] < 300:
                problems.append(cached["message"])
    return problems


# ----------------------------------------------------------------------------
# Estimates: the paid work a job will do, including work it triggers on the way (AI images for scenes set
# to AI-generated, Claude's picks, chapters at render, translations at upload), shown before it starts.
# ----------------------------------------------------------------------------
# Rough Claude costs in USD per call, used until calls of that kind are recorded with the model now set; then
# the average of the latest recorded ones is used (costs.json, see videogen/costs.py)
CLAUDE_COST = {"write": 0.03, "plan": 0.01, "research": 0.03, "search": 0.01, "factcheck": 0.01, "pick": 0.01,
               "chapters": 0.01, "extras": 0.01, "translate": 0.01, "prompts": 0.01, "direction": 0.01, "music": 0.01,
               "motion": 0.01, "draw": 0.15, "description": 0.01}
# A drawing is mostly answer (its shapes, and the thinking that places them), so its guess follows the model's price
DRAW_TOKENS = {"input_tokens": 1500, "output_tokens": 7000}


def claude_cost(task: str, recorded: list[dict], searches: int = 0) -> float:
    """One Claude call of this kind: the average of the latest recorded ones with the model now set, else the guess
    (plus its web searches)."""
    measured = pl.measured_cost(task, pl.task_model(task), recorded)
    if measured is None and task == "draw":
        blank = dict.fromkeys(("cache_write_tokens", "cache_write_1h_tokens", "cache_read_tokens", "searches"), 0)
        measured = pl.claude_usd(pl.task_model(task), dict(blank, **DRAW_TOKENS))   # (None: a model without a price)
    return measured if measured is not None else CLAUDE_COST[task] + searches * CLAUDE_COST["search"]


def narration_usd(chars: int) -> float | None:
    return chars / 1000 * pl.ELEVENLABS_COST_PER_1K if pl.ELEVENLABS_COST_PER_1K > 0 else None


def _cost(service: str, what: str, usd: float | None = None, chars: int = 0) -> dict:
    # (to the cent, half a cent rounded up: a price of $0.075 is said as $0.08 and not as $0.07, TASK-146)
    return {"service": service, "what": what, "usd": round(usd + 1e-9, 2) if usd else None, "chars": chars}


def narration_cost(p: Path, chars: int, what: str, voice: dict | None = None) -> dict:
    """Narrating `chars` characters in the video's voice (or `voice`, a character's): ElevenLabs' characters
    (priced when ELEVENLABS_COST_PER_1K is set), or fal.ai's price for a MiniMax or Kokoro voice, with the word
    timings (at least a cent shown)."""
    v = voice or pl.video_voice(p)
    if pl.speaks_here(v["provider"]):   # (TASK-099) read on this computer: free
        return dict(_cost(pl.LOCAL_SERVICE, f"{what} with Kokoro on this computer ({chars:,} characters)"), free=True)
    if v["provider"] in pl.FAL_VOICES:
        return _cost("fal.ai", f"{what} with {pl.VOICE_PROVIDERS[v['provider']]} ({chars:,} characters)",
                     max(pl.fal_voice_usd(v["provider"], chars), 0.01))
    return _cost("ElevenLabs", what, narration_usd(chars), chars)


def _count(n: int, word: str, plural: str | None = None) -> str:
    return f"{n} {word if n == 1 else plural or word + 's'}"


def prepare_costs(p: Path | None, script: dict | None, recorded: list[dict], minutes: float | None = None) -> list[dict]:
    """What preparing the whole video may spend: Claude's calls, and at most the AI budget (Settings)."""
    items = []
    if script is None:
        items.append(_cost("Claude", "write the script", claude_cost("write", recorded)))
    searches = pl.FACTCHECK_SEARCHES
    items.append(_cost("Claude", f"fact-check the script with up to {_count(searches, 'web search', 'web searches')}"
                       if searches else "fact-check the script",
                       claude_cost("research", recorded, searches) + claude_cost("factcheck", recorded)))
    items.append(_cost("Claude", "suggest on-screen text and charts", claude_cost("extras", recorded)))
    items.append(_cost("Claude", "suggest transitions, picture motion and pauses", claude_cost("direction", recorded)))
    items.append(_cost("Claude", "plan the visuals and place music pauses",
                       claude_cost("plan", recorded) + claude_cost("music", recorded)))
    manifest = pl.load_manifest(p) if script else []
    n = len(script["scenes"]) if script else max(round(float(minutes or pl.load_meta(p).get("minutes") or 6) * 2), 4)
    missing = n - sum(1 for a in manifest if a and Path(a.get("path", "")).exists())
    images, clips = pl.ai_budget()
    images = min(images, missing)
    if images:
        takes = pl.ai_takes()
        items.append(_cost("Claude", "write the AI image prompts", claude_cost("prompts", recorded)))
        items.append(_cost("fal.ai", f"up to {_count(images * takes, 'AI image')} where no real footage exists"
                           + (f" ({takes} takes of each)" if takes > 1 else ""),
                           images * takes * pl.ai_image_price(pl.ai_scene_size())))
        if takes > 1:
            items.append(_cost("Claude", f"keeps the best take for up to {_count(images, 'scene')}",
                               images * claude_cost("pick", recorded)))
    if clips:
        items.append(_cost("fal.ai", f"animate up to {_count(clips, 'key still')} into clips", clips * pl.AI_ANIMATE_COST))
    if missing - images > 0:
        items.append(_cost("Claude", f"picks {_count(missing - images, 'visual')} from search previews",
                           (missing - images) * claude_cost("pick", recorded)))
    return items


def visual_costs(script: dict, scenes: list[int], recorded: list[dict], shots: int = 0) -> list[dict]:
    """Fetching visuals for these scenes (plus `shots` extra shots): AI images and Claude's picks."""
    ai = [i for i in scenes if (script["scenes"][i].get("visual") or {}).get("source") == "ai"] \
        if pl.ai_enabled() else []
    out = []
    unwritten = [i for i in ai if not ((script["scenes"][i].get("visual") or {}).get("prompt") or "").strip()]
    if unwritten and pl.CLAUDE_IMAGE_PROMPTS and os.getenv("ANTHROPIC_API_KEY"):   # one call for all of them
        out.append(_cost("Claude", f"write the image prompts for {_count(len(unwritten), 'scene')}",
                         claude_cost("prompts", recorded)))
    if ai:
        takes = pl.ai_takes()
        out.append(_cost("fal.ai", f"{_count(len(ai) * takes, 'AI image')} for scenes set to AI-generated"
                         + (f" ({takes} takes each)" if takes > 1 else ""),
                         len(ai) * takes * pl.ai_image_price(pl.ai_scene_size())))
        if takes > 1:
            out.append(_cost("Claude", f"keeps the best take for {_count(len(ai), 'scene')}",
                             len(ai) * claude_cost("pick", recorded)))
    searched = len(scenes) - len(ai) + shots
    if searched and pl.AUTO_PICK == "auto" and os.getenv("ANTHROPIC_API_KEY"):
        out.append(_cost("Claude", f"picks {_count(searched, 'visual')} from search previews",
                         searched * claude_cost("pick", recorded)))
    return out


def missing_shots(p: Path, script: dict, manifest: list) -> int:
    """Extra shots a render will fetch (scenes set to several visuals, and scenes Automatic gives more than one;
    the ones still to be found count as pictures, so this is an estimate)."""
    timeline = timeline_for(p, script)
    count = 0
    for i, scene in enumerate(script["scenes"]):
        a = manifest[i] if i < len(manifest) else None
        if not a or (scene.get("visual") or {}).get("source") == "ai" or i >= len(timeline):
            continue
        wanted = pl.shots_wanted(timeline[i]["duration"], pl.shot_setting(scene), pl.scene_visuals(a))
        have = [s for s in (a.get("shots") or [])[:wanted - 1] if s and Path(s.get("path", "")).exists()]
        count += max(0, wanted - 1 - len(have))
    return count


def untranslated(p: Path, script: dict) -> list[str]:
    """Caption languages that still need Claude: no translation saved for the current script."""
    digest = pl.script_hash(script)
    out = []
    for lang in pl.CAPTION_LANGUAGES:
        cache = p / "translations" / f"{lang}.json"
        try:
            current = cache.exists() and pl.load_json(cache).get("hash") == digest
        except ValueError:
            current = False
        if lang != pl.video_language(p) and not current:
            out.append(lang)
    return out


def estimate_costs(p: Path, script: dict, action: str, data: dict) -> list[dict]:
    scenes = script["scenes"]
    n = len(scenes)
    claude = bool(os.getenv("ANTHROPIC_API_KEY"))
    scene = data.get("scene")
    recorded = pl.all_costs()
    items = []
    if action in ("voiceover", "build"):
        todo = pl.voiceover_todo(p, script)
        if todo:   # (the parts of a narration with pauses that are kept from an earlier reading are not read again)
            voice = pl.video_voice(p)
            chars = sum(pl.unread_chars(scenes[i]["narration"], pl.kept_parts(p), voice) for i in todo)
            items.append(narration_cost(p, chars, f"narrate {_count(len(todo), 'scene')}", voice))
    elif action == "revoice":
        chars = pl.unread_chars(scenes[scene]["narration"])
        items.append(narration_cost(p, chars, f"narrate scene {scene + 1} again"))
    if action in ("visuals", "render", "build"):
        manifest = pl.load_manifest(p)
        missing = [i for i in range(n) if not (i < len(manifest) and manifest[i]
                                               and Path(manifest[i]["path"]).exists())]
        items += visual_costs(script, missing, recorded, missing_shots(p, script, manifest) if action != "visuals" else 0)
    if action in ("render", "build") and pl.AUTO_CHAPTERS and claude and not script.get("chapters"):
        items.append(_cost("Claude", "suggest chapters for the description", claude_cost("chapters", recorded)))
    if action == "find_visual":
        items += visual_costs(script, [scene], recorded)
    elif action == "write_prompt":
        items.append(_cost("Claude", f"write the image prompt for scene {scene + 1}", claude_cost("prompts", recorded)))
    elif action == "draw_scene":
        items.append(_cost("Claude", f"draw the picture for scene {scene + 1}", claude_cost("draw", recorded)))
    elif action == "generate_visual":
        video = data.get("kind") == "video"
        count = visual_count(data)
        if data.get("source"):
            if pl.motion_checked(asked_check(data)):
                items.append(_cost("Claude", "look at the picture and write its move", claude_cost("motion", recorded)))
            items.append(_cost("fal.ai", "animate an AI image into a 5-second clip", pl.AI_ANIMATE_COST))
        else:
            if data.get("describe") is True and can_describe() and not (
                    (script["scenes"][scene].get("visual") or {}).get("prompt") or "").strip():
                items.append(_cost("Claude", f"describe the picture for scene {scene + 1} from its narration",
                                   claude_cost("prompts", recorded)))
            items.append(_cost("fal.ai", (_count(count, "5-second AI video clip") if count > 1 else "a 5-second AI video clip")
                               if video else _count(count, "AI image"),
                               count * (pl.AI_VIDEO_COST if video else pl.ai_image_price(pl.ai_scene_size()))))
    elif action == "animate_visual":
        if pl.motion_checked(asked_check(data)):
            items.append(_cost("Claude", f"look at scene {scene + 1}'s picture and write its move",
                               claude_cost("motion", recorded)))
        items.append(_cost("fal.ai", f"animate the picture of scene {scene + 1} into a 5-second clip", pl.AI_ANIMATE_COST))
    elif action in ("factcheck", "rewrite"):
        if action == "rewrite":
            items.append(_cost("Claude", "write a new script", claude_cost("write", recorded)))
            if pl.CLAUDE_DIRECTION:
                items.append(_cost("Claude", "suggest transitions, picture motion and pauses", claude_cost("direction", recorded)))
        searches = pl.FACTCHECK_SEARCHES
        items.append(_cost("Claude", f"fact-check the script with up to {_count(searches, 'web search', 'web searches')}"
                           if searches else "fact-check the script",
                           claude_cost("research", recorded, searches) + claude_cost("factcheck", recorded)))
    elif action == "prepare":
        items += prepare_costs(p, script, recorded)
    elif action == "direction":
        items.append(_cost("Claude", "suggest transitions, picture motion and pauses", claude_cost("direction", recorded)))
    elif action == "description":
        items.append(_cost("Claude", "write the description", claude_cost("description", recorded)))
    elif action in ("extras", "chapters"):
        items.append(_cost("Claude", "suggest on-screen text and charts" if action == "extras" else "suggest chapters",
                           claude_cost(action, recorded)))
    elif action == "dub" and data.get("language") in pl.LANGUAGES:
        items.append(_cost("Claude", f"translate the script into {pl.LANGUAGES[data['language']]} "
                                     "(narration comes later, after you approve it)", claude_cost("translate", recorded)))
    elif action in ("translate", "upload") and claude:
        langs = untranslated(p, script)
        if langs:
            items.append(_cost("Claude", "translate the captions, title and description into "
                               + ", ".join(pl.LANGUAGES.get(l, l) for l in langs),
                               len(langs) * claude_cost("translate", recorded)))
    return items


def estimate_summary(items: list[dict]) -> dict:
    chars = sum(it["chars"] for it in items)
    usd = round(sum(it["usd"] or 0 for it in items), 2)

    def amount(it):
        if it.get("free"):
            return "free"
        money = f"about ${it['usd']:.2f}" if it["usd"] else ""
        if it["chars"]:
            return f"{it['chars']:,} characters" + (f", {money}" if money else "")
        return money or "no price set"
    lines = [f"• {it['service']}: {it['what']} ({amount(it)})" for it in items]
    unpriced_chars = chars and not narration_usd(chars)
    if usd:
        lines.append(f"Estimated spend: about ${usd:.2f}" + (", plus the ElevenLabs characters" if unpriced_chars else ""))
    return {"items": items, "usd": usd, "elevenlabs_chars": chars, "text": "\n".join(lines)}


# Request fields kept with a job, so "Try again" can repeat the request exactly (an upload's "kids", "tags" and
# "resume" too: tried again, an upload that broke off goes on only with the details it was begun with, TASK-144)
RETRY_FIELDS = ("action", "scene", "minutes", "language", "kind", "prompt", "count", "candidate", "query", "shot",
                "seconds", "privacy", "publish_at", "synthetic", "source", "layout", "range", "captions", "style", "takes",
                "export", "title", "description", "confirm", "channel", "clip", "boxes", "text", "name", "speaker",
                "voice", "library", "asset", "quality", "at", "size", "scenes3d", "codec", "kids", "tags", "resume")


def publish_time(value) -> str | None:
    if not value:
        return None
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("Publish time must look like 2026-11-05T15:00:00Z")
    if when.tzinfo is None or when <= datetime.now(timezone.utc):
        raise ValueError("Publish time must be in the future and include a time zone")
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@app.post("/api/projects/<slug>/jobs")
def api_start_job(slug):
    p = project_dir(slug)
    data = body()
    action = data.get("action")
    if action in EDITOR_ACTIONS:
        return jsonify(start_editor_job(p, slug, action, data).to_dict())
    script = need_script(p)
    n = len(script["scenes"])

    def scene_index() -> int:
        i = data.get("scene")
        if not isinstance(i, int) or not 0 <= i < n:
            raise ValueError("Unknown scene")
        return i

    # The request, kept with the job so a failure can offer to start it again
    retry = {k: data[k] for k in RETRY_FIELDS if k in data and data[k] is not None}

    def start(label, fn, **params) -> Job:
        problems = setup_problems(p, action)   # refuse now, with the fix, rather than fail in the queue
        if problems:
            abort(409, " ".join(problems))
        return enqueue(slug, action, label, fn, retry=retry, **params)

    if action in ACTIONS:
        label, fn = ACTIONS[action]
        job = start(label, fn, slug=slug)
    elif action == "rewrite":
        minutes = float(data.get("minutes") or 6)
        job = start("Rewrite the script from scratch", job_rewrite, slug=slug, minutes=minutes)
    elif action == "revoice":
        i = scene_index()
        if pl.silent_seconds(script["scenes"][i]) is not None:
            raise ValueError(f"Scene {i + 1} is silent: it has no narration to voice")
        job = start(f"Re-voice scene {i + 1}", job_revoice, slug=slug, scene=i)
    elif action == "find_visual":
        i = scene_index()
        job = start(f"Find another visual for scene {i + 1}", job_find_visual, slug=slug, scene=i)
    elif action == "write_prompt":
        i = scene_index()
        job = start(f"Write the image prompt for scene {i + 1}", job_write_prompt, slug=slug, scene=i)
    elif action == "use_chart":
        i = scene_index()
        if not script["scenes"][i].get("chart"):
            raise ValueError(f"Scene {i + 1} has no chart yet")
        shot = check_shot(p, i, data.get("shot") or 1)
        job = start(f"Use the chart for scene {i + 1}" + (f", shot {shot}" if shot > 1 else ""),
                    job_use_chart, slug=slug, scene=i, shot=shot)
    elif action == "use_drawing":
        i = scene_index()
        if not script["scenes"][i].get("drawing"):
            raise ValueError(f"Scene {i + 1} has no drawing yet")
        shot = check_shot(p, i, data.get("shot") or 1)
        job = start(f"Use the drawing for scene {i + 1}" + (f", shot {shot}" if shot > 1 else ""),
                    job_use_drawing, slug=slug, scene=i, shot=shot)
    elif action == "use_scene3d":
        i = scene_index()
        if not script["scenes"][i].get("scene3d"):
            raise ValueError(f"Scene {i + 1} has no 3D shot yet")
        shot = check_shot(p, i, data.get("shot") or 1)
        pl.scene_shot_estimate(p, script["scenes"][i]["scene3d"])   # (refuses what cannot be rendered, before it is queued)
        job = start(f"Render the 3D shot for scene {i + 1}" + (f", shot {shot}" if shot > 1 else ""),
                    job_use_scene3d, slug=slug, scene=i, shot=shot)
    elif action == "draw_scene":
        i = scene_index()
        hint = " ".join(str(data.get("prompt") or "").split())[:600]
        shot = check_shot(p, i, data.get("shot") or 1)
        job = start(f"Claude draws scene {i + 1}" + (f", shot {shot}" if shot > 1 else ""),
                    job_draw_scene, slug=slug, scene=i, hint=hint, shot=shot)
    elif action == "dub":
        language = str(data.get("language") or "")
        if language not in pl.LANGUAGES:
            raise ValueError("Unknown language")
        job = start(f"Make a {pl.LANGUAGES[language]} version", job_dub, slug=slug, language=language)
    elif action == "generate_visual":
        i = scene_index()
        source = str(data.get("source") or "")   # an AI image of this video to animate into a clip
        kind = "video" if source else data.get("kind", "image")
        if kind not in ("image", "video") or not pl.ai_enabled(kind):
            raise ValueError("AI videos are switched off in Settings" if kind == "video" and pl.ai_enabled()
                             else "AI visuals are switched off in Settings, or FAL_KEY is not in .env")
        prompt = " ".join(str(data.get("prompt") or "").split())[:1500]
        motion = None
        if source:
            still = pl.import_ai_item(p, source)   # (one made for another video is copied in first)
            if not still or still["kind"] != "image":
                raise ValueError("Only an AI-generated image can be animated here")
            # (prompt: how it should move; none given = the scene's suggested motion, else a slow push-in)
            motion = prompt or (script["scenes"][i].get("visual") or {}).get("motion") or ""
            prompt = pl.animation_prompt(motion, still.get("prompt") or "")
        # (TASK-097) describe: Claude first describes the scene's picture from its narration, when it has none yet
        describe = data.get("describe") is True and not source and can_describe()
        if not prompt and not describe:
            raise ValueError("Describe what the AI should make")
        count = visual_count(dict(data, kind=kind))
        # (a shot: the results are then used from there on; none: they are only kept in the AI visuals, to pick later)
        shot = check_shot(p, i, data["shot"]) if data.get("shot") else 0
        label = (f"Animate an AI image for scene {i + 1}" if source else
                 f"Generate AI {'clip' if kind == 'video' else kind}{'s' if count > 1 else ''} for scene {i + 1}") + \
            (f", shot {shot}" if shot > 1 else "")
        job = start(label, job_generate_visual, slug=slug, prompt=prompt, kind=kind, count=count,
                    source=source or None, scene=i, shot=shot, describe=describe, motion=motion,
                    check=asked_check(data))
    elif action == "animate_visual":   # the picture a scene shows, from any source, becomes a clip in its place
        i = scene_index()
        shot = data.get("shot") or 1
        if isinstance(shot, bool) or not isinstance(shot, int) or not 1 <= shot <= pl.MAX_SHOTS:
            raise ValueError("Unknown shot")
        if not pl.ai_enabled("video"):
            raise ValueError("AI video clips are switched off in Settings" if pl.ai_enabled()
                             else "AI visuals are switched off in Settings, or FAL_KEY is not in .env")
        problem = pl.animate_problem(pl.scene_slot(pl.load_manifest(p), i, shot))
        if problem:
            raise ValueError(problem)
        # How it should move: as asked, else the scene's suggested motion (Claude's), else a slow push-in
        motion = " ".join(str(data.get("prompt") or (script["scenes"][i].get("visual") or {}).get("motion") or "").split())[:500]
        job = start(f"Animate the picture of scene {i + 1}" + (f", shot {shot}" if shot > 1 else ""),
                    job_animate_visual, slug=slug, scene=i, shot=shot, motion=motion, check=asked_check(data))
    elif action == "pick_visual":
        i = scene_index()
        cid = str(data.get("candidate", ""))
        shot = data.get("shot") or 1
        if isinstance(shot, bool) or not isinstance(shot, int) or not 1 <= shot <= pl.MAX_SHOTS:
            raise ValueError("Unknown shot")
        # An AI visual or one of your own files: this video's, or one made or kept for another video (copied
        # into this one first)
        if cid.startswith("ai:"):
            candidate = pl.import_ai_item(p, cid)
        elif cid.startswith("mine:"):
            candidate = pl.import_upload(p, cid)
            candidate = candidate and pl.upload_candidate(candidate)
        else:
            candidate = CANDIDATES.get(cid)
        if not candidate:   # only results this server found are used, never a URL sent by the browser
            raise ValueError("That search result has expired (the web UI may have restarted). Search again.")
        query = " ".join(str(data.get("query") or "").split())[:100]
        job = start(f"Use the picked visual for scene {i + 1}" + (f", shot {shot}" if shot > 1 else ""),
                      job_pick_visual, slug=slug, scene=i, candidate=dict(candidate), query=query, shot=shot)
    elif action == "preview":
        seconds = float(data.get("seconds") or 45)
        job = start("Preview the sound", job_preview, slug=slug, seconds=min(max(seconds, 5), 300))
    elif action in ("upload", "upload_short"):
        privacy = data.get("privacy", "private")
        if privacy not in ("private", "unlisted", "public"):
            raise ValueError("Unknown privacy setting")
        label, fn = ("Upload to YouTube", job_upload) if action == "upload" else ("Upload the Short", job_upload_short)
        job = start(label, fn, slug=slug, privacy=privacy,
                      publish_at=publish_time(data.get("publish_at")), synthetic=bool(data.get("synthetic")),
                      kids=None if data.get("kids") is None else bool(data["kids"]))   # (None: from the age range)
    else:
        raise ValueError(f"Unknown action: {action}")
    return jsonify(job.to_dict())


@app.post("/api/create-estimate")
def api_create_estimate():
    """What creating a video would spend, before it exists (the Assistant's card for a new video)."""
    data = body()
    recorded = pl.all_costs()
    searches = pl.FACTCHECK_SEARCHES
    factcheck = _cost("Claude", f"fact-check the script with up to {_count(searches, 'web search', 'web searches')}"
                      if searches else "fact-check the script",
                      claude_cost("research", recorded, searches) + claude_cost("factcheck", recorded))
    items = []
    if data.get("kind") == "animation":
        pass
    elif data.get("mode") == "manual":
        if data.get("suggest", True):
            items.append(_cost("Claude", "suggest the visuals, description and tags", claude_cost("plan", recorded)))
        if data.get("factcheck", True):
            items.append(factcheck)
    elif data.get("auto"):
        items = prepare_costs(None, None, recorded, minutes=float(data.get("minutes") or 6))
    else:
        items.append(_cost("Claude", "write the script", claude_cost("write", recorded)))
        if pl.CLAUDE_DIRECTION:
            items.append(_cost("Claude", "suggest transitions, picture motion and pauses", claude_cost("direction", recorded)))
        items.append(factcheck)
    return jsonify(estimate_summary(items))


@app.post("/api/projects/<slug>/estimate")
def api_estimate(slug):
    """What starting this action would spend (asked by the browser before it starts the job)."""
    p = project_dir(slug)
    data = body()
    action = str(data.get("action") or "")
    if action in EDITOR_ACTIONS:   # exporting spends nothing; generating spends fal.ai's price per take
        speaks = narrate_voice(p, data) if action == "editor_narrate" else None
        items = (editor_generate_costs(data) if action == "editor_generate"
                 else [_cost("fal.ai", "remove the background of 1 picture", pl.AI_REMOVE_BG_COST)] if action == "editor_remove_bg"
                 else [_cost("fal.ai", "make a 3D character from 1 picture", pl.AI_MODEL3D_COST)] if action == "editor_model_ai"
                 else editor_cut_sheet_costs(data) if action == "editor_cut_sheet"
                 else editor_narrate_costs(p, data, speaks) if action == "editor_narrate"
                 else editor_align_costs(p, data) if action == "editor_align"
                 else [_cost("Claude", "write the description", claude_cost("description", pl.all_costs()))] if action == "editor_describe"
                 else [])
        out = dict(estimate_summary(items), spent=spend(pl.load_costs(p))["usd"])
        if action == "editor_scene3d":
            out.update(scene3d_card(p, data))
        if action == "editor_export":   # (free: its time is its price, and the dialog says it before it starts)
            out.update(export_card(p, data))
        if speaks:   # the voice it is read in: the narrator's, or the character's (its own, or the one it gets)
            out["voice"] = voice_facts(speaks)
        return jsonify(out)
    script = need_script(p)
    if action == "use_scene3d":   # (TASK-128) free, and its time is its price: the card's words as a 3D scene's
        i = data.get("scene")
        if not isinstance(i, int) or isinstance(i, bool) or not 0 <= i < len(script["scenes"]):
            raise ValueError("Unknown scene")
        kept = script["scenes"][i].get("scene3d")
        if not kept:
            raise ValueError(f"Scene {i + 1} has no 3D shot yet")
        shot = check_shot(p, i, data.get("shot") or 1)
        out = dict(estimate_summary([]), **render_card(pl.scene_shot_estimate(p, kept)))
        where = placement(p, script, i, shot, "video", 1, clip=kept.get("seconds"))   # (how the clip fills its scene)
        return jsonify(dict(out, placement=where) if where else out)
    if action in ("revoice", "find_visual", "generate_visual", "animate_visual", "draw_scene") or (
            action in ("use_chart", "use_drawing") and data.get("shot")):
        i = data.get("scene")
        if not isinstance(i, int) or not 0 <= i < len(script["scenes"]):
            raise ValueError("Unknown scene")
        if action in ("generate_visual", "use_chart", "use_drawing", "draw_scene") and data.get("shot"):
            shot = check_shot(p, i, data["shot"])
            where = placement(p, script, i, shot, "video" if (action == "generate_visual" and (
                data.get("kind") == "video" or data.get("source"))) or (
                action == "use_drawing" and (script["scenes"][i].get("drawing") or {}).get("seconds")) else "image",
                visual_count(data) if action == "generate_visual" else 1)
            if where:   # (what the scene would show then: the Assistant's card says it)
                return jsonify(dict(estimate_summary(estimate_costs(p, script, action, data)), placement=where))
    return jsonify(estimate_summary(estimate_costs(p, script, action, data)))


@app.post("/api/projects/<slug>/failure/dismiss")
def api_dismiss_failure(slug):
    """Hide a failure the creator has dealt with another way (it stays in jobs.json and the activity log)."""
    project_dir(slug)
    job_id = str(body().get("id") or "")
    with _history_lock:
        history = job_history(slug)
        entry = next((e for e in history if e["id"] == job_id), None)
        if not entry:
            abort(404, "Unknown job")
        entry["dismissed"] = True
        pl.save_json(_history_path(slug), history)
    return jsonify(project_state(slug, detail=True))


@app.get("/api/channels")
def api_channels():
    data = pl.load_channels()
    return jsonify(dict(data, categories=pl.YT_CATEGORIES, languages=pl.LANGUAGES, ages=list(pl.AGES.items()),
                        tracks=[t.name for t in pl.music_tracks()]))


@app.put("/api/channels")
def api_save_channels():
    data = body()
    raw = data.get("channels")
    if not isinstance(raw, list) or not raw or not all(isinstance(c, dict) for c in raw):
        raise ValueError("Keep at least one channel")
    renamed = {}
    channels = []
    for c in raw:   # a channel added in the browser gets its id from its name
        new_id = str(c.get("id") or "").startswith("new-")
        cleaned = pl.clean_channel(dict(c, id=None) if new_id else c)
        renamed[str(c.get("id"))] = cleaned["id"]
        channels.append(cleaned)
    ids = [c["id"] for c in channels]
    if len(set(ids)) != len(ids):
        raise ValueError("Two channels have the same name")
    default = renamed.get(str(data.get("default")), data.get("default"))
    default = default if default in ids else ids[0]
    pl.save_channels({"default": default, "channels": channels})
    return api_channels()


@app.put("/api/projects/<slug>/channel")
def api_project_channel(slug):
    p = project_dir(slug)
    require_idle(slug)
    meta = pl.load_meta(p)
    meta["channel"] = channel_id(body())
    pl.save_meta(p, meta)
    return jsonify(project_state(slug, detail=True))


# ----------------------------------------------------------------------------
# Routes: series (TASK-148). A series is a named group of videos in an order; a video is an episode of one series
# at a time. Nothing here changes a video's own files: a series is kept beside them (videogen/series.py).
# ----------------------------------------------------------------------------
def series_payload(**more) -> dict:
    problem = pl.series_problem()   # (the file of the series is there and cannot be read: the page says so)
    return dict({"series": [dict(s, kind_label=pl.SERIES_KINDS[s["kind"]], full=pl.series_full(s)) for s in pl.load_series()],
                 "kinds": [[k, label] for k, label in pl.SERIES_KINDS.items()], "max_episodes": pl.SERIES_MAX_EPISODES},
                **({"problem": problem} if problem else {}), **more)


def need_series(series_id: str) -> dict:
    s = pl.find_series(series_id)
    if not s:
        abort(404, "That series no longer exists")
    return s


@app.get("/api/series")
def api_series():
    return jsonify(series_payload())


@app.post("/api/series")
def api_create_series():
    return jsonify(series_payload(id=pl.create_series(body())["id"]))


@app.put("/api/series/<series_id>")
def api_update_series(series_id):
    """Rename a series, change its kind, its planned number or the line about it, or (with "episodes") put its
    episodes in another order."""
    need_series(series_id)
    pl.update_series(series_id, body())
    return jsonify(series_payload())


@app.delete("/api/series/<series_id>")
def api_delete_series(series_id):
    """Delete a series. Its videos are kept: they are only no longer its episodes."""
    need_series(series_id)
    pl.delete_series(series_id)
    return jsonify(series_payload())


def episode_position(data: dict) -> int | None:
    position = data.get("position")
    if position is not None and (isinstance(position, bool) or not isinstance(position, int) or position < 1):
        raise ValueError("An episode's number is 1 or more")
    return position


@app.post("/api/series/<series_id>/episodes")
def api_add_episode(series_id):
    """A video joins the series as its last episode (or as number "position"); it leaves the series it was in."""
    need_series(series_id)
    data = body()
    slug = str(data.get("slug") or "")
    project_dir(slug)
    pl.set_series(slug, series_id, episode_position(data))
    return jsonify(series_payload())


@app.delete("/api/series/<series_id>/episodes/<slug>")
def api_remove_episode(series_id, slug):
    """Take a video out of the series (the video is kept). Works for an episode whose folder is gone, too."""
    if slug not in need_series(series_id)["episodes"]:
        abort(404, "That video is not an episode of this series")
    pl.set_series(slug, None)
    return jsonify(series_payload())


@app.put("/api/projects/<slug>/series")
def api_project_series(slug):
    """The video's series, set from its own page: {"series": id} joins it as the next episode, null leaves."""
    project_dir(slug)
    data = body()
    pl.set_series(slug, str(data.get("series") or "") or None, episode_position(data))
    return jsonify(project_state(slug, detail=True))


@app.get("/api/voices")
def api_voices():
    """The voices to choose from for one provider; an error (no key, the service down) comes as its message."""
    provider = request.args.get("provider") or "elevenlabs"
    if provider not in pl.VOICE_PROVIDERS:
        raise ValueError("Unknown voice provider")
    fal = provider in pl.FAL_VOICES
    here = pl.speaks_here(provider)   # (TASK-099) Kokoro read on this computer: free, and it needs no key
    about = {"provider": provider, "note": voice_note(provider), "local": here,
             "sample_usd": pl.fal_voice_usd(provider, len(pl.SAMPLE_TEXT), timings=False) if fal else None}
    try:
        voices = pl.list_voices(provider)
    except (RuntimeError, OSError, ValueError) as e:   # (requests' errors are OSErrors)
        return jsonify(dict(about, voices=[], error=str(e)[:300]))
    if here:
        return jsonify(dict(about, voices=voices, error=pl.kokoro_local_status()["problem"] or None))
    missing = fal and not pl.FAL_KEY
    return jsonify(dict(about, voices=voices, error="Add your fal.ai key (FAL_KEY) to .env to narrate with these "
                                                    "voices or hear their samples." if missing else None))


def voice_note(provider: str) -> str:
    """What the voice picker says about a provider: MiniMax and Kokoro speak through fal.ai, at Settings' prices."""
    if provider == "minimax":
        return (f"Recommended: natural voices that read many languages, through fal.ai (FAL_KEY), about "
                f"${pl.MINIMAX_COST_PER_1K:.2f} per 1,000 characters. Another MiniMax voice ID can be pasted too, "
                "such as English_expressive_narrator.")
    if pl.speaks_here(provider):
        return ("Light and free, American and British English only: read on this computer (Settings → Voice "
                "generation), with nothing sent anywhere.")
    if provider == "kokoro":
        return (f"Light and cheap, American and British English only: through fal.ai (FAL_KEY), about "
                f"${pl.KOKORO_COST_PER_1K:.2f} per 1,000 characters.")
    return ""


@app.post("/api/voices/sample")
def api_voice_sample():
    """A MiniMax or Kokoro voice's sample: one sentence read through fal.ai (paid, less than a cent; the browser
    asks first) or, for Kokoro while it is read on this computer, here (free), made once and kept."""
    try:
        path = pl.voice_sample(body().get("voice"))
    except RuntimeError as e:   # (fal.ai refused, no FAL_KEY, or Kokoro is not installed here: nothing was made)
        return jsonify({"error": str(e)[:300]}), 502
    return jsonify({"preview": f"/api/voices/sample/{path.name}"})


@app.get("/api/voices/kokoro-local")
def api_kokoro_local():
    """Whether Kokoro can read on this computer (TASK-099): what is installed, and the commands for what is not."""
    return jsonify(pl.kokoro_local_status())


@app.post("/api/voices/kokoro-local/test")
def api_kokoro_local_test():
    """One sentence read by Kokoro on this computer, whatever KOKORO_ENGINE says (free): Settings' test."""
    try:
        made = pl.kokoro_local_test(str(body().get("voice") or "af_heart"))
    except RuntimeError as e:   # (not installed, or it could not start: nothing was made)
        return jsonify({"error": str(e)[:300]}), 502
    return jsonify({"preview": f"/api/voices/sample/{made['file']}?t={int(time.time() * 1000)}",
                    "seconds": made["seconds"], "took": made["took"]})


@app.get("/api/voices/sample/<name>")
def api_voice_sample_file(name):
    path = pl.samples_dir() / name
    if not re.fullmatch(r"[a-z]+-[A-Za-z0-9_.-]+\.mp3", name) or ".." in name or not path.is_file():
        abort(404)
    return send_file(path, mimetype="audio/mpeg")


@app.put("/api/projects/<slug>/voice")
def api_project_voice(slug):
    """The video's own voice, or "" for its channel's. Scenes narrated in another voice are narrated again at the
    next voiceover or build, which shows the cost first."""
    p = project_dir(slug)
    require_idle(slug)
    data = body()
    voice = pl.clean_voice(data.get("voice"))
    meta = pl.load_meta(p)
    if voice:
        meta["voice"] = {"id": voice, "name": " ".join(str(data.get("name") or "").split())[:80]}
    else:
        meta.pop("voice", None)
    pl.save_meta(p, meta)
    return jsonify(project_state(slug, detail=True))


@app.put("/api/projects/<slug>/age")
def api_project_age(slug):
    """Who the video is for: what Claude writes and plans from now on follows it (what is made stays)."""
    p = project_dir(slug)
    require_idle(slug)
    age = str(body().get("age") or "")
    if age not in pl.AGES:
        raise ValueError("Unknown age range")
    pl.save_meta(p, dict(pl.load_meta(p), age=age))
    return jsonify(project_state(slug, detail=True))


@app.put("/api/projects/<slug>/short")
def api_project_short(slug):
    """Which scenes go into the Short (a continuous range) and its title."""
    p = project_dir(slug)
    require_idle(slug)
    script = need_script(p)
    data = body()
    first, last = data.get("first"), data.get("last")
    n = len(script["scenes"])
    if not isinstance(first, int) or not isinstance(last, int) or not 0 <= first <= last < n:
        raise ValueError("Pick a first and last scene, in order")
    title = " ".join(str(data.get("title") or "").split())
    if len(title) > 90:
        raise ValueError("The Short's title is longer than 90 characters")
    meta = pl.load_meta(p)
    meta["short"] = {"first": first, "last": last, "title": title}
    meta["short_changed"] = time.time()
    pl.save_meta(p, meta)
    return jsonify(project_state(slug, detail=True))


@app.put("/api/projects/<slug>/music")
def api_project_music(slug):
    """This video's music: a track name from the library, "none", or null for the default."""
    p = project_dir(slug)
    require_idle(slug)
    choice = body().get("music")
    meta = pl.load_meta(p)
    if choice is None:
        for key in ("music", "music_auto"):
            meta.pop(key, None)
    elif choice == "none" or choice in {t.name for t in pl.music_tracks()}:
        meta.update(music=choice, music_auto=False)
    else:
        raise ValueError("That track is not in the music folder")
    meta["music_changed"] = time.time()   # the video needs a (quick) re-mix
    pl.save_meta(p, meta)
    return jsonify(project_state(slug, detail=True))


CANDIDATES: "OrderedDict[str, dict]" = OrderedDict()   # search results by id, with their download URLs
_candidates_lock = threading.Lock()
PUBLIC_FIELDS = ("id", "kind", "provider", "source", "thumb", "preview", "credit", "duration", "width", "height", "title",
                 "project", "wide")   # (project: the other video an AI visual was made for; wide: the width of the
#                                       file a result brings, where its source says: TASK-146)


@app.get("/api/projects/<slug>/scenes/<int:scene>/candidates")
def api_candidates(slug, scene):
    """Search results for one scene's visual picker. Nothing is downloaded until one is picked."""
    p = project_dir(slug)
    script = need_script(p)
    if not 0 <= scene < len(script["scenes"]):
        abort(404, "Unknown scene")
    visual = script["scenes"][scene].get("visual") or {}
    source = request.args.get("source") or pl.SOURCE_ALIASES.get(visual.get("source"), visual.get("source"))
    if source not in PICKER_SOURCES:
        raise ValueError("Unknown source")
    query = " ".join((request.args.get("q") or visual.get("query") or "").split())[:100]
    try:
        page = min(max(int(request.args.get("page", 1)), 1), 20)
    except ValueError:
        page = 1
    titles: dict = {}

    def own_width(f: Path, kind: str) -> int | None:   # (how wide a file kept on this computer is: TASK-146)
        return (pl.visual_size({"path": str(f), "kind": kind}) or (None,))[0]

    def title_of(d: Path) -> str:   # (another video's title, read once per request)
        if d.name not in titles:
            try:
                titles[d.name] = pl.load_json(d / "script.json").get("title") or d.name
            except (OSError, ValueError, AttributeError):
                titles[d.name] = d.name
        return titles[d.name]

    if source == "mine":   # your own uploads, this video's newest first; with scope=all, then other videos'
        query = " ".join((request.args.get("q") or "").split())[:100]   # (q filters them by name and credit)

        def mine_result(d: Path, item: dict, origin: str | None) -> dict:
            f = d / pl.MINE / item["file"]
            thumb = file_url(d.name, d / pl.MINE / item["thumb"]) if item.get("thumb") else None
            return dict(item, thumb=thumb or (file_url(d.name, f) if item["kind"] == "image" else None),
                        wide=own_width(f, item["kind"]),
                        preview=file_url(d.name, f) if item["kind"] == "video" else None, provider="Your file",
                        source="custom", title=item.get("name") or item.get("credit") or "Your file", project=origin)

        results = [] if page > 1 else [mine_result(p, item, None) for item in reversed(pl.upload_items(p))]
        if page == 1 and request.args.get("scope") == "all":
            results += [mine_result(d, item, title_of(d)) for d, item in pl.other_uploads(p)]
        words = query.lower().split()
        results = [c for c in results if all(w in f"{c['title']} {c.get('credit') or ''}".lower() for w in words)]
        errors = []
    elif source == "ai":   # the images and clips generated for this video, newest first; with scope=all, then other videos'
        def ai_result(d: Path, item: dict, origin: str | None) -> dict:
            return dict(item, thumb=file_url(d.name, d / "ai" / item["thumb"]) if item.get("thumb") else None,
                        wide=own_width(d / "ai" / item["file"], item["kind"]),
                        preview=file_url(d.name, d / "ai" / item["file"]) if item["kind"] == "video" else None,
                        title=item.get("prompt", "")[:120], project=origin)

        results = [] if page > 1 else [ai_result(p, item, None) for item in reversed(pl.ai_items(p))]
        if page == 1 and request.args.get("scope") == "all":
            results += [ai_result(d, item, title_of(d)) for d, item in pl.other_ai_items(p)]
        errors = []
    else:
        if not query:
            raise ValueError("Enter some search words")
        results, errors = pl.search_candidates(source, query, page)
    with _candidates_lock:
        for c in results:
            CANDIDATES[c["id"]] = c
            CANDIDATES.move_to_end(c["id"])
        while len(CANDIDATES) > 5000:
            CANDIDATES.popitem(last=False)
    used = {a["id"]: k for k, a in enumerate(pl.load_manifest(p)) if a}
    rejected = pl.rejected_assets(p)
    out = []
    for c in results:
        item = {k: c.get(k) for k in PUBLIC_FIELDS}
        k = used.get(c["id"])
        item.update(current=k == scene, used_in=None if k is None or k == scene else k + 1,
                    rejected=c["id"] in rejected and source != "mine")   # (your own file is never "skipped")
        out.append(item)
    timeline = timeline_for(p, script)
    return jsonify({"query": query, "source": source, "page": page, "results": out, "errors": errors,
                    "video_size": [pl.W, pl.H],   # (a result narrower than the video says so in the picker)
                    "scene_seconds": timeline[scene]["duration"] if scene < len(timeline) else None,
                    "stock_providers": pl.stock_providers(),
                    "providers": [name for name, _ in pl.providers_for(source)] if source in pl.SEARCHERS else [],
                    "ai_prompt": pl.ai_prompt(dict(script["scenes"][scene], visual=dict(visual, query=query)),
                                              pl.video_image_style(p, script)),
                    "ai_prompt_written": bool((visual.get("prompt") or "").strip())})


@app.post("/api/projects/<slug>/scenes/<int:scene>/rank")
def api_rank_candidates(slug, scene):
    """Claude looks at the previews of these search results and ranks the ones that fit the scene."""
    p = project_dir(slug)
    script = need_script(p)
    if not 0 <= scene < len(script["scenes"]):
        abort(404, "Unknown scene")
    if not os.getenv("ANTHROPIC_API_KEY"):
        abort(409, "ANTHROPIC_API_KEY is not set")
    data = body()
    ids = [str(i) for i in (data.get("ids") or [])][:12]
    with _candidates_lock:
        cands = [CANDIDATES[i] for i in ids if i in CANDIDATES]
    if not cands:
        raise ValueError("Those search results have expired; search again")
    query = " ".join(str(data.get("query") or "").split())[:100]
    with pl.charged_to(p):
        order, reason = pl.rank_visuals(script["scenes"][scene]["narration"], query, cands)
    return jsonify({"order": [cands[k]["id"] for k in order], "reason": reason})


@app.post("/api/projects/<slug>/scenes/<int:scene>/trim")
def api_trim_clip(slug, scene):
    """Use only part of a clip: {"shot", "start", "end"} in seconds of the clip (null = its start or its end)."""
    p = project_dir(slug)
    require_idle(slug)
    script = need_script(p)
    if not 0 <= scene < len(script["scenes"]):
        abort(404, "Unknown scene")
    data = body()
    shot = data.get("shot") or 1
    if isinstance(shot, bool) or not isinstance(shot, int) or not 1 <= shot <= pl.MAX_SHOTS:
        raise ValueError("Unknown shot")
    manifest = pl.load_manifest(p)
    clip = pl.scene_slot(manifest, scene, shot)
    if not clip or clip.get("kind") != "video" or not Path(clip.get("path") or "").is_file():
        raise ValueError("Only a clip can be trimmed, and that place has none")
    length = pl.clip_length(clip)
    if not length:
        raise ValueError("The length of that clip cannot be read")
    values = {}
    for name in ("start", "end"):
        v = data.get(name)
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= length + 0.05):
            raise ValueError(f"The {name} must be a time within the clip (0 to {length:.1f} seconds)")
        values[name] = None if v is None else round(min(float(v), length), 2)
    start, end = values["start"] or 0, values["end"] if values["end"] is not None else length
    if end - start < 0.5:
        raise ValueError("The part used must be at least half a second long: put the end after the start")
    for name in ("start", "end"):   # (the clip's own start or end is the same as none)
        at_edge = values[name] is not None and (values[name] <= 0 if name == "start" else values[name] >= length - 0.01)
        if values[name] is None or at_edge:
            clip.pop(name, None)
        else:
            clip[name] = values[name]
    pl.save_json(p / "assets.json", manifest)
    return jsonify(project_state(slug, detail=True))


@app.post("/api/projects/<slug>/scenes/<int:scene>/visual")
def api_upload_visual(slug, scene):
    p = project_dir(slug)
    require_idle(slug)
    script = need_script(p)
    if not 0 <= scene < len(script["scenes"]):
        abort(404, "Unknown scene")
    f = request.files.get("file")
    if not f or not f.filename:
        raise ValueError("Choose an image or video file")
    try:   # where it goes: the main visual (1) or one of the scene's extra shots
        shot = int(request.form.get("shot") or 1)
    except ValueError:
        shot = 0
    if not 1 <= shot <= pl.MAX_SHOTS:
        raise ValueError("Unknown shot")
    if shot > 1 and not pl.scene_slot(pl.load_manifest(p), scene, 1):
        raise ValueError(f"Scene {scene + 1} needs its main visual before extra shots")
    suffix = Path(f.filename).suffix.lower()
    if suffix not in IMAGE_EXTS | VIDEO_EXTS:
        raise ValueError("Use a JPG, PNG or WebP image, or an MP4, MOV, WebM or MKV video")
    upload_dir = p / "uploads"
    upload_dir.mkdir(exist_ok=True)
    tmp = upload_dir / f"scene_{scene:02d}_{int(time.time())}{suffix}"
    f.save(tmp)
    credit = (request.form.get("credit") or "").strip()[:200]
    try:   # (kept in My own as well, with KEEP_UPLOADS on)
        pl.set_custom_visual(p, scene, tmp, credit, shot=shot, name=Path(f.filename).name,
                             via="the Assistant" if request.form.get("via") == "assistant" else "")
    except (OSError, RuntimeError, ValueError) as e:
        abort(400, f"Could not read that file as an image or video ({type(e).__name__})")
    finally:
        tmp.unlink(missing_ok=True)
    return jsonify(project_state(slug, detail=True))


CHART_PREVIEW = (960, 540)   # a chart's preview in its dialog, in pixels (upright for a 9:16 edit)


@app.post("/api/projects/<slug>/chart/preview")
def api_chart_preview(slug):
    """A chart as the video will show it, small and free: its picture, or (clip: true) its build as a short clip."""
    p = project_dir(slug)
    data = body()
    chart = pl.clean_chart(data.get("chart"))
    if not chart:
        raise ValueError("A chart needs at least two values with a label and a number")
    size = CHART_PREVIEW[::-1] if data.get("canvas") == "9:16" else CHART_PREVIEW
    if data.get("clip"):
        with tempfile.TemporaryDirectory() as tmp:
            clip = pl.chart_clip(chart, Path(tmp) / "chart.mp4", size, fps=24, project=p, hold=pl.chart_seconds(chart) + 2.5)
            return send_file(io.BytesIO(clip.read_bytes()), mimetype="video/mp4", max_age=0)
    png = io.BytesIO()
    pl.chart_painter(chart, size, p)(1.0).save(png, "PNG")
    png.seek(0)
    return send_file(png, mimetype="image/png", max_age=0)


@app.post("/api/projects/<slug>/chart/background")
def api_chart_background(slug):
    """Keep a picture for a chart's background in the video's charts folder: an uploaded file, or the visual a scene
    shows now ({"scene": its number from 0, "shot": 1 for the main visual}; of a clip, its first moment). Returns
    the name the chart's "background" takes, and where the page finds the picture."""
    p = project_dir(slug)
    f = request.files.get("file")
    if f and f.filename:
        suffix = Path(f.filename).suffix.lower()
        if suffix not in IMAGE_EXTS:
            raise ValueError("Use a JPG, PNG or WebP picture")
        with tempfile.TemporaryDirectory() as tmp:
            f.save(Path(tmp) / f"picture{suffix}")
            name = pl.keep_chart_picture(p, Path(tmp) / f"picture{suffix}")
    elif isinstance(body().get("asset"), str):   # a picture or a clip of the video's edit (the Editor's charts)
        aid = body()["asset"]
        asset = ((pl.load_document(p) or {}).get("assets") or {}).get(aid)
        if not asset or asset.get("kind") not in ("image", "video") or not asset.get("file") or not (p / asset["file"]).is_file():
            raise ValueError("Choose a picture or a clip of this edit")
        if aid in pl.chart_ids(p, pl.load_document(p)):
            raise ValueError("That item is a chart itself: choose a picture for its background")
        name = pl.keep_chart_picture(p, p / asset["file"])
    else:
        data = body()
        scene, shot = data.get("scene"), data.get("shot") or 1
        if isinstance(scene, bool) or not isinstance(scene, int) or isinstance(shot, bool) or not isinstance(shot, int):
            raise ValueError("Choose a picture, or the scene whose visual goes behind the chart")
        slot = pl.scene_slot(pl.load_manifest(p), scene, shot) if scene >= 0 else None
        if not slot or not Path(slot.get("path") or "").is_file():
            raise ValueError(f"Scene {scene + 1} has no visual there yet")
        if slot.get("source") == "chart":
            raise ValueError("That visual is a chart itself: choose a picture for its background")
        name = pl.keep_chart_picture(p, Path(slot["path"]))
    return jsonify({"background": name, "url": file_url(slug, p / pl.CHART_DIR / name)})


@app.delete("/api/projects/<slug>/mine/<item_id>")
def api_remove_upload(slug, item_id):
    """Take one of your files out of this video's My own (scenes that show it keep their copy)."""
    p = project_dir(slug)
    require_idle(slug)
    pl.remove_upload(p, item_id)
    return jsonify({"removed": item_id})


# ----------------------------------------------------------------------------
# Routes: the Editor (docs/EDITOR_PRD.md). The document is saved with the revision it started from; a stale
# save gets 409 and the live document. None of this is a job, so it refuses while a job runs on the video.
# ----------------------------------------------------------------------------
def editor_payload(slug: str, p: Path, doc: dict | None) -> dict:
    """The document with what the browser needs beside it: a URL for every asset file (and a clip's proxy once
    it exists), the waveform endpoint for sounds, the canvas size, the length and the editor's state."""
    urls = {}
    for aid, a in (doc or {}).get("assets", {}).items():
        if a["kind"] == "rig":   # made of parts, each an asset with its own file
            urls[aid] = {"file": None, "proxy": None, "waveform": None}
            continue
        if a["kind"] == "model":   # a 3D character: its portrait is what the bin shows
            portrait = pl.model_files(p, a)[2]
            urls[aid] = {"file": None, "proxy": None, "waveform": None,
                         "thumb": file_url(slug, portrait) if portrait.exists() else None}
            continue
        proxy = pl.proxy_path(p, aid)
        urls[aid] = {"file": file_url(slug, p / a["file"]),
                     "proxy": file_url(slug, proxy) if a["kind"] == "video" and proxy.exists() else None,
                     "waveform": (f"/api/projects/{slug}/editor/waveform/{aid}"
                                  if a["kind"] == "audio" or a.get("audio") else None)}
    return {"doc": doc, "urls": urls, "mouths": pl.mouth_tracks(p, doc), "voices": pl.editor_voices(p, doc),
            "drawn": pl.drawn_ids(p, doc),   # what was drawn in the app: the drawing tool can open it again
            "charts": pl.chart_ids(p, doc),   # the charts made for the edit: the chart's dialog can open them again
            # The 3D characters as their dialog shows them: each clip with its seconds and how it plays, the expressions
            "models": {aid: {"clips": [{"name": name, "seconds": c["seconds"], "plays": c["plays"]} | {k: c[k] for k in ("then", "up") if c.get(k)} for name, c in m["clips"].items()], "expressions": m["expressions"], "speaks": pl.speaks_how(m),
                             "hands": [h for h in pl.HANDS if (m.get("hands") or {}).get(h)],   # (the ones it can hold a thing in)
                             "roles": m["roles"], "triangles": m["triangles"]}
                       for aid, m in pl.project_models(p, doc).items()},
            "scenes3d": scenes3d_shown(slug, p, doc),
            "frames": pl.timeline_length(doc) if doc else 0,
            "size": list(pl.canvas_size(doc)) if doc else None, "tracks": pl.TRACKS, "state": pl.editor_state(p),
            # The one table of sizes (docs/HIDEF_PLAN.md D6): each layout's canvas, the sizes an export of it can
            # be made at, and the size this edit's last export of each layout was made at (the dialog opens on it)
            "canvases": {k: list(v) for k, v in pl.CANVASES.items()}, "sizes": pl.export_sizes(),
            "export_size": pl.last_export_sizes(p),
            # (TASK-143) the codecs an export can be made as, and the one this edit's last export was asked as
            "codecs": pl.export_codecs(), "export_codec": pl.last_export_codec(p),
            "preview": pl.import_preview(p), "styles": pl.style_texts(doc),
            # What each of the editor's jobs still needs set up (the checks made before one is queued)
            "setup": {"export": setup_problems(p, "editor_export"), "generate": setup_problems(p, "editor_generate"),
                      "publish": setup_problems(p, "editor_publish"),
                      "instagram": setup_problems(p, "editor_instagram"),
                      "narrate": setup_problems(p, "editor_narrate"), "align": setup_problems(p, "editor_align"),
                      "model": setup_problems(p, "editor_model"), "scene3d": setup_problems(p, "editor_scene3d"),
                      "model_ai": setup_problems(p, "editor_model_ai")}}


def scenes3d_shown(slug: str, p: Path, doc: dict | None) -> dict:
    """The edit's 3D scenes by id as the Inspector shows them (scene_state), each with its render while one is
    queued or running: {"id", "status", "stage"}."""
    scenes = pl.scene3d_states(p, doc)
    for j in all_jobs():
        if j.aside and j.project == slug and j.status in ("queued", "running") and j.params.get("asset") in scenes:
            scenes[j.params["asset"]]["job"] = {"id": j.id, "status": j.status, "stage": j.stage}
    return scenes


@app.post("/api/projects/<slug>/editor/import")
def api_editor_import(slug):
    """The prepared scenes as a new document (the Start screen's "Use prepared scenes"). An existing edit is
    replaced only when asked to ("replace"), and is kept as a revision first."""
    p = project_dir(slug)
    require_idle(slug)
    data = body()
    canvas = str(data.get("canvas") or "16:9")
    if pl.load_document(p) and not data.get("replace"):
        abort(409, "This video already has an edit")
    return jsonify(editor_payload(slug, p, pl.import_scenes(p, canvas)))


@app.get("/api/projects/<slug>/editor")
def api_editor(slug):
    p = project_dir(slug)
    return jsonify(editor_payload(slug, p, pl.load_document(p)))


@app.post("/api/projects/<slug>/editor/new")
def api_editor_new(slug):
    """An empty document (the Start screen's blank canvas). An existing edit is replaced only when asked to
    ("replace"), and is kept as a revision first."""
    p = project_dir(slug)
    require_idle(slug)
    data = body()
    canvas = str(data.get("canvas") or "9:16")
    current = pl.load_document(p)
    if current and not data.get("replace"):
        abort(409, "This video already has an edit")
    if current:
        pl.keep_revision(p, current, "replace")
    return jsonify(editor_payload(slug, p, pl.save_document(p, pl.new_document(canvas), None)))


@app.put("/api/projects/<slug>/editor")
def api_save_editor(slug):
    p = project_dir(slug)
    require_idle(slug)
    data = body()
    doc, rev, keep = data.get("doc"), data.get("rev"), data.get("keep") or "autosave"
    if not isinstance(doc, dict):
        raise ValueError("Expected the timeline document")
    if not isinstance(rev, int) or isinstance(rev, bool):
        raise ValueError("Expected the revision the document was based on")
    if keep not in ("autosave", "leave", "assistant"):
        raise ValueError("keep must be autosave, leave or assistant")
    try:
        saved = pl.save_document(p, doc, rev, keep=keep)
    except pl.StaleRevision as e:
        return jsonify({"error": str(e), "stale": True, "current": editor_payload(slug, p, e.current)}), 409
    return jsonify(editor_payload(slug, p, saved))


@app.get("/api/projects/<slug>/editor/revisions")
def api_editor_revisions(slug):
    return jsonify(pl.list_revisions(project_dir(slug)))


@app.post("/api/projects/<slug>/editor/restore")
def api_editor_restore(slug):
    p = project_dir(slug)
    require_idle(slug)
    rev = body().get("rev")
    if not isinstance(rev, int) or isinstance(rev, bool):
        raise ValueError("Say which revision to restore")
    return jsonify(editor_payload(slug, p, pl.restore_revision(p, rev)))


@app.post("/api/projects/<slug>/editor/media")
def api_editor_media(slug):
    """A file added in the editor: an image, a clip, a sound, or an SRT file whose cues become captions."""
    p = project_dir(slug)
    require_idle(slug)
    f = request.files.get("file")
    if not f or not f.filename:
        raise ValueError("Choose a file")
    suffix = Path(f.filename).suffix.lower()
    if suffix != ".srt" and not pl.media_kind(Path(f.filename)):
        raise ValueError("Use a PNG, JPG or WebP image, an MP4, MOV or WebM clip, an MP3, WAV, M4A or OGG sound, "
                         "or an SRT caption file")
    upload_dir = p / "uploads"
    upload_dir.mkdir(exist_ok=True)
    tmp = upload_dir / f"editor_{int(time.time() * 1000)}{suffix}"
    f.save(tmp)
    try:
        if suffix == ".srt":
            try:
                at = max(int(request.form.get("at") or 0), 0)
            except ValueError:
                at = 0
            doc = pl.add_captions(p, pl.parse_srt(tmp.read_text(encoding="utf-8", errors="replace")), at)
            return jsonify(dict(editor_payload(slug, p, doc), asset=None))
        aid, doc = pl.add_media(p, tmp, request.form.get("name") or Path(f.filename).name,
                                via="the Assistant" if request.form.get("via") == "assistant" else "")
    finally:
        tmp.unlink(missing_ok=True)
    return jsonify(dict(editor_payload(slug, p, doc), asset=aid))


@app.post("/api/projects/<slug>/editor/model")
def api_editor_model(slug):
    """A 3D character added to the edit, as a job (Blender reads the file and renders its portrait): a .glb file
    with how it may be used (licence: own, cc0, or credit with the credit's line), or the sample robot (sample)."""
    p = project_dir(slug)
    if not pl.load_document(p):
        abort(409, "This video has no edit yet. Open the Editor tab first.")
    problems = setup_problems(p, "editor_model")
    if problems:
        abort(409, " ".join(problems))
    form = request.form
    if form.get("sample"):
        return jsonify(enqueue(slug, "editor_model", "Add the sample 3D character", job_editor_model, slug=slug, src=None,
                               name=str(form.get("name") or ""), licence="cc0", credit="").to_dict())
    licence, credit = pl.clean_licence(form.get("licence") or "", form.get("credit") or "")
    f = request.files.get("file")
    if not f or not f.filename:
        raise ValueError("Choose a .glb file")
    if Path(f.filename).suffix.lower() != ".glb":
        raise ValueError("A 3D character is a .glb file (glTF binary, the format most free character packs offer)")
    require_idle(slug)   # (before the file is kept: a busy video keeps nothing)
    name = " ".join(str(form.get("name") or Path(f.filename).stem).split())[:80]
    upload_dir = p / "uploads"
    upload_dir.mkdir(exist_ok=True)
    tmp = upload_dir / f"model_{int(time.time() * 1000)}.glb"
    f.save(tmp)
    if tmp.stat().st_size > pl.MODEL_MAX_BYTES:
        size = tmp.stat().st_size
        tmp.unlink(missing_ok=True)
        raise ValueError(f"{name} is {size / 1e6:.0f} MB; a 3D character can be up to {pl.MODEL_MAX_BYTES // (1024 * 1024)} MB")
    try:
        job = enqueue(slug, "editor_model", f"Add the 3D character {name}", job_editor_model, slug=slug, src=str(tmp),
                      name=name, licence=licence, credit=credit)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return jsonify(job.to_dict())


def job_editor_model(slug: str, src: str | None, name: str, licence: str, credit: str) -> None:
    p = pl.PROJECTS_DIR / slug
    try:
        pl.add_model(p, Path(src) if src else None, name, licence, credit)
    finally:
        if src:
            Path(src).unlink(missing_ok=True)


@app.post("/api/projects/<slug>/editor/touchup")
def api_editor_touchup(slug):
    """A picture touched up with the editor's brush: the PNG drawn in the browser (file), the picture it came from
    (source) and the clip that shows it (clip) become a new picture in the clip's place."""
    p = project_dir(slug)
    require_idle(slug)
    f = request.files.get("file")
    if not f or not f.filename:
        raise ValueError("The drawing did not arrive")
    upload_dir = p / "uploads"
    upload_dir.mkdir(exist_ok=True)
    tmp = upload_dir / f"touchup_{int(time.time() * 1000)}.png"
    f.save(tmp)
    try:
        aid, doc = pl.add_touchup(p, tmp, request.form.get("source") or "", request.form.get("clip") or None,
                                  request.form.get("name"))
    finally:
        tmp.unlink(missing_ok=True)
    return jsonify(dict(editor_payload(slug, p, doc), asset=aid))


@app.get("/api/projects/<slug>/editor/sheet/<aid>")
def api_editor_sheet_boxes(slug, aid):
    """Boxes around the figures on a sheet of characters, for the editor's Cut out characters dialog."""
    return jsonify(pl.sheet_boxes(project_dir(slug), aid))


@app.post("/api/projects/<slug>/editor/sheet")
def api_editor_cut_sheet(slug):
    """The boxes drawn on a sheet of characters ({source, boxes: [[x, y, width, height], ...], clear_bg}) become
    pictures of their own (one revision)."""
    p = project_dir(slug)
    require_idle(slug)
    data = request.get_json(silent=True) or {}
    aids, doc = pl.cut_sheet(p, str(data.get("source") or ""), data.get("boxes"), data.get("clear_bg") is True)
    return jsonify(dict(editor_payload(slug, p, doc), assets=aids))


@app.post("/api/projects/<slug>/editor/rig")
def api_editor_rig(slug):
    """A character rig assembled from pictures of the edit (the bin's Assemble character)."""
    p = project_dir(slug)
    require_idle(slug)
    data = body()
    parts = data.get("parts")
    if not isinstance(parts, list) or not parts:
        raise ValueError("Say which pictures are the character's parts")
    aid, doc = pl.make_rig(p, str(data.get("name") or ""), [str(x) for x in parts])
    return jsonify(dict(editor_payload(slug, p, doc), asset=aid))


@app.post("/api/projects/<slug>/editor/draw")
def api_editor_draw(slug):
    """A character Claude drew (the Assistant's draw_character): its parts drawn into the edit as a character rig,
    and kept in the library for any video unless `library` is false. Free: the drawing came with Claude's answer."""
    p = project_dir(slug)
    require_idle(slug)
    data = body()
    aid, doc = pl.draw_character(p, data.get("drawing"))
    item = None
    if data.get("library", True) is not False:
        item, saved = pl.save_character(p, aid, "")
        doc = saved or doc
    return jsonify(dict(editor_payload(slug, p, doc), asset=aid, library=item["id"] if item else None))


@app.post("/api/projects/<slug>/editor/build")
def api_editor_build(slug):
    """A 3D character Claude built from basic shapes (the Assistant's build_character), or with `object` a thing
    for a set (build_object, TASK-139): Blender writes it as a .glb and reads it back, and it joins the edit as a
    3D character or a 3D item. Free: Blender on this computer, some seconds."""
    p = project_dir(slug)
    problems = setup_problems(p, "editor_model")
    if problems:
        abort(409, " ".join(problems))
    require_idle(slug)
    data = body()
    aid, doc = pl.build_object(p, data["object"]) if data.get("object") is not None else pl.build_model(p, data.get("character"))
    return jsonify(dict(editor_payload(slug, p, doc), asset=aid))


@app.get("/api/projects/<slug>/editor/drawn/<aid>")
def api_editor_drawn_one(slug, aid):
    """The drawing behind a picture or a character that was drawn in the app, for the drawing tool to open."""
    p = project_dir(slug)
    kind, kept = pl.kept_drawing(p, pl.load_document(p), aid)
    return jsonify({"kind": kind, "drawing": kept})


@app.post("/api/projects/<slug>/editor/drawn")
def api_editor_drawn(slug):
    """What the creator drew in the drawing tool, into the edit (TASK-101): a picture (`kind` "picture": cut out
    and see-through, or a backdrop when it has a background) or a character (`kind` "character": a rig of its
    parts, with a voice of its own). `replace` names one drawn here before, to draw it again in place. Free: the
    app renders it."""
    p = project_dir(slug)
    require_idle(slug)
    data = body()
    replace = str(data.get("replace") or "") or None
    if data.get("kind") == "character":
        aid, doc = pl.draw_character(p, data.get("drawing"), by="you", replace=replace)
    else:
        aid, doc = pl.draw_item(p, data.get("drawing"), replace=replace)
    return jsonify(dict(editor_payload(slug, p, doc), asset=aid))


@app.get("/api/projects/<slug>/editor/chart/<aid>")
def api_editor_chart_one(slug, aid):
    """The chart behind a picture or a clip of the edit that was made as a chart, for the chart's dialog to open."""
    p = project_dir(slug)
    kept = pl.read_chart(p, aid) if aid in pl.chart_ids(p, pl.load_document(p)) else None
    if not kept:
        raise ValueError("That item was not made as a chart here, so it cannot be changed as one")
    return jsonify(kept)


@app.post("/api/projects/<slug>/editor/chart")
def api_editor_chart(slug):
    """A chart into the edit (TASK-109): a picture, or a clip of its build when it builds up (`length` seconds
    long), in the edit's own size. `replace` names a chart made here before, to draw it again in place. Free: the
    app draws it."""
    p = project_dir(slug)
    require_idle(slug)
    data = body()
    aid, doc = pl.chart_item(p, data.get("chart"), length=data.get("length"), replace=str(data.get("replace") or "") or None)
    return jsonify(dict(editor_payload(slug, p, doc), asset=aid))


@app.post("/api/projects/<slug>/editor/scene3d")
def api_editor_scene3d(slug):
    """A 3D shot's data kept for the edit (the Assistant's scene3d): `shot`, new or in place of the scene `asset`,
    answered with its state and what it will show (shot_report). Nothing is rendered and the document is not
    touched. With `remove`, a scene that was never rendered is taken out again (the Undo of a new one)."""
    p = project_dir(slug)
    if not pl.SCENES_3D:
        abort(409, "Switch 3D scenes on in Settings → 3D scenes.")
    data = body()
    aid = str(data.get("asset") or "") or None
    if data.get("remove"):
        if scene3d_rendering(slug, aid):
            abort(409, "This 3D scene is being rendered. Stop that render first, or wait for it.")
        pl.remove_scene3d(p, aid)
        return jsonify({"removed": aid})
    aid, plan = pl.save_scene3d(p, data.get("shot"), aid)
    return jsonify({"asset": aid, "scene": pl.scene3d_state(p, pl.load_document(p), aid), "report": pl.shot_report(plan)})


@app.post("/api/projects/<slug>/editor/scene3d/<aid>/blend")
def api_editor_scene3d_blend(slug, aid):
    """A 3D scene opened in Blender (TASK-127). Its own Blender file is written when it has none, or with `again`
    (which replaces the file, and what the creator changed in it by hand); then Blender's window opens on it, on
    this computer, unless `open` is false. Answers with the scene's state."""
    p = project_dir(slug)
    problems = setup_problems(p, "editor_model")   # (3D scenes on, and a Blender that is ready)
    if problems:
        abort(409, " ".join(problems))
    data, doc = body(), pl.load_document(p)
    if not pl.read_scene3d(p, aid):
        abort(404, "That is not a 3D scene of this edit")
    if scene3d_rendering(slug, aid):
        abort(409, "This 3D scene is being rendered. Stop that render first, or wait for it.")
    wrote = bool(data.get("again")) or not pl.blend_path(p, aid).is_file()
    try:
        if wrote:
            # shortcut: the file is written inside the request (some seconds for a shot of a few characters); make it a job when that grows
            pl.save_blend(p, doc, aid)
        if data.get("open", True):
            pl.start_blender(pl.blend_path(p, aid))
    except RuntimeError as e:   # (Blender failed, or could not start: its own words)
        abort(502, str(e))
    return jsonify({"asset": aid, "wrote": wrote, "opened": bool(data.get("open", True)),
                    "scene": pl.scene3d_state(p, doc, aid)})


@app.post("/api/projects/<slug>/editor/flip")
def api_editor_flip(slug):
    """A flip-book made from pictures of the edit, in the order given (the bin's Make a flip-book)."""
    p = project_dir(slug)
    require_idle(slug)
    data = body()
    pictures = data.get("pictures")
    if not isinstance(pictures, list) or not pictures:
        raise ValueError("Tick the pictures of the flip-book, in the order they play")
    aid, doc = pl.make_flip(p, str(data.get("name") or ""), [str(x) for x in pictures], data.get("rate", pl.FLIP_RATE))
    return jsonify(dict(editor_payload(slug, p, doc), asset=aid))


def export_range(doc: dict, data: dict) -> tuple[int, int]:
    """The frames an export covers: the whole timeline ("all") or one clip's range ("clip:<id>")."""
    rng = data.get("range") or "all"
    if rng == "all":
        return 0, pl.timeline_length(doc)
    if isinstance(rng, str) and rng.startswith("clip:"):
        clip = next((c for c in doc["clips"] if c["id"] == rng[5:]), None)
        if not clip:
            raise ValueError("That clip is no longer on the timeline")
        return clip["start"], clip["start"] + clip["len"]
    raise ValueError("Unknown range: use all or clip:<id>")


def editor_generate_costs(data: dict) -> list[dict]:
    """What generating from the editor spends: fal.ai's price per take (Settings) times the takes asked for; a
    character's takes are each cut out of their background too."""
    kind = data.get("kind") or "still"
    takes = min(max(int(data.get("takes") or (1 if kind == "character" else pl.MAX_TAKES)), 1), pl.MAX_TAKES)
    if kind == "character":
        return [_cost("fal.ai", _count(takes, "AI image"), takes * pl.AI_IMAGE_COST),
                _cost("fal.ai", f"remove the background of {_count(takes, 'picture')}", takes * pl.AI_REMOVE_BG_COST)]
    if kind == "animate":
        return [_cost("fal.ai", f"animate the picture into {_count(takes, '5-second clip')}", takes * pl.AI_ANIMATE_COST)]
    if kind == "clip":
        return [_cost("fal.ai", _count(takes, "5-second AI video clip"), takes * pl.AI_VIDEO_COST)]
    return [_cost("fal.ai", _count(takes, "AI image"), takes * pl.AI_IMAGE_COST)]


def editor_cut_sheet_costs(data: dict) -> list[dict]:
    """What cutting characters out of a sheet with AI spends: fal.ai's matting price (Settings) per box, counted
    from the boxes sent or `count`."""
    boxes = data.get("boxes")
    n = len(boxes) if isinstance(boxes, list) else data.get("count")
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= pl.SHEET_MAX:
        raise ValueError(f"Draw 1 to {pl.SHEET_MAX} boxes")
    return [_cost("fal.ai", f"remove the background of {_count(n, 'picture')}", n * pl.AI_REMOVE_BG_COST)]


def narrate_voice(p: Path, data: dict, doc: dict | None = None) -> dict:
    """The voice an Editor narration is read in: the narrator's, or the `speaker` character's (TASK-081)."""
    speaker = str(data.get("speaker") or "") or None
    if not speaker:
        return pl.video_voice(p)
    doc = doc if doc is not None else pl.load_document(p)
    if not doc:
        raise ValueError("This video has no edit yet; open the editor first")
    return pl.speaker_voice(p, doc, speaker)[0]


def voice_facts(v: dict) -> dict:
    """What the Narrate dialog and the Assistant's cards say about the voice a narration is read in."""
    return {"id": v.get("id") or "", "name": v.get("name") or "", "from": v.get("from") or "",
            "provider": v.get("provider") or "", "label": pl.voice_label(v), "character": v.get("character"),
            "narrator": bool(v.get("narrator")) or not v.get("character")}


def editor_narrate_costs(p: Path, data: dict, v: dict | None = None) -> list[dict]:
    """What a narration made in the Editor spends, in the voice it is read in (the narrator's, or a character's):
    ElevenLabs' characters (priced when ELEVENLABS_COST_PER_1K is set), or fal.ai's price for a MiniMax or Kokoro
    voice."""
    chars = pl.unread_chars(" ".join(str(data.get("text") or "").split()))   # (its pause marks are not read)
    if not chars:
        raise ValueError("Type what the voice should say")
    if chars > pl.NARRATION_MAX_CHARS:
        raise ValueError(f"Keep one narration under {pl.NARRATION_MAX_CHARS:,} characters (this one has {chars:,})")
    v = v or narrate_voice(p, data)
    who = f" as {v['character']}" if v.get("character") and not v.get("narrator") else ""
    return [narration_cost(p, chars, f"narrate {chars:,} characters{who}", v)]


def editor_align_costs(p: Path, data: dict) -> list[dict]:
    """What the word timings of a sound spend: ElevenLabs' transcription of its length, priced when
    ELEVENLABS_STT_COST_PER_HOUR is set."""
    doc = pl.load_document(p)
    a = (doc or {}).get("assets", {}).get(str(data.get("source") or ""))
    if not a or a["kind"] != "audio":
        raise ValueError("Choose a sound of the edit")
    seconds = (a.get("frames") or 0) / pl.FPS
    price = pl.ELEVENLABS_STT_COST_PER_HOUR
    return [_cost("ElevenLabs", f"transcribe {pl.clock_text(a.get('frames') or 0)} of sound", seconds / 3600 * price if price > 0 else None)]


def start_editor_job(p: Path, slug: str, action: str, data: dict) -> Job:
    """Queue an Editor job (an export or a generation; publishing comes later) after the same checks as the others."""
    doc = pl.load_document(p)
    if not doc:
        abort(409, "This video has no edit yet. Open the Editor tab first.")
    retry = {k: data[k] for k in RETRY_FIELDS if k in data and data[k] is not None}
    problems = setup_problems(p, action, narrate_voice(p, data, doc) if action == "editor_narrate" else None)
    if problems:
        abort(409, " ".join(problems))
    if action == "editor_generate":
        return start_editor_generate(p, slug, doc, data, retry)
    if action == "editor_publish":
        return start_editor_publish(p, slug, data, retry)
    if action == "editor_remove_bg":
        return start_editor_remove_bg(p, slug, doc, data, retry)
    if action == "editor_cut_sheet":
        return start_editor_cut_sheet(p, slug, doc, data, retry)
    if action == "editor_narrate":
        return start_editor_narrate(p, slug, doc, data, retry)
    if action == "editor_align":
        return start_editor_align(p, slug, doc, data, retry)
    if action == "editor_instagram":
        return start_editor_instagram(p, slug, data, retry)
    if action == "editor_describe":
        return start_editor_describe(p, slug, data, retry)
    if action == "editor_scene3d":
        return start_editor_scene3d(p, slug, doc, data, retry)
    if action == "editor_model_ai":
        return start_editor_model_ai(p, slug, doc, data, retry)
    layout, size, first, last, captions = export_request(doc, data)
    codec = asked_codec(data)
    asked = dict(slug=slug, layout=layout, first=first, last=last, captions=captions, size=size, codec=codec)
    if data.get("scenes3d"):   # (TASK-141) the 3D scenes at the export's size first, on the renders' queue; the export follows
        scenes = pl.export_parts(p, doc, layout, size, first, last)["scenes3d"] or {}
        if scenes.get("todo"):
            problems = setup_problems(p, "editor_scene3d")
            if problems:
                abort(409, " ".join(problems))
            if export_rendering(slug):
                abort(409, "This video's 3D scenes are being rendered for an export already. Stop that render first, or wait for it.")
            n, (w, h) = len(scenes["todo"]), scenes["size"]
            return enqueue_render(slug, action, f"Render {_count(n, '3D scene')} at {w}×{h}, then export revision {doc['rev']}",
                                  job_editor_export_scenes, retry=retry, asked_range=str(data.get("range") or "all"), **asked)
    return enqueue(slug, action, export_label(doc, layout, size, codec), job_editor_export, retry=retry, **asked)


def export_label(doc: dict, layout: str, size: str, codec: str | None = None) -> str:
    return (f"Export revision {doc['rev']} ({layout}" + ("" if size == pl.EXPORT_SIZE else f", {pl.EXPORT_SIZES[size][0]}")
            + ("" if (codec or pl.EXPORT_CODEC) == pl.EXPORT_CODEC else f", {pl.EXPORT_CODECS[codec][0]}") + ")")


def asked_codec(data: dict) -> str:
    """The codec an export is asked as, checked (none: H.264): one the app names, and one this FFmpeg can make."""
    codec = pl.export_codec(data.get("codec"))
    if codec not in [c["id"] for c in pl.export_codecs()]:
        label, encoder = pl.EXPORT_CODECS[codec]
        raise ValueError(f"This FFmpeg cannot make {label} (it has no {encoder} encoder). Export as {pl.EXPORT_CODECS[pl.EXPORT_CODEC][0]} instead.")
    return codec


def export_rendering(slug: str) -> Job | None:
    """The job that renders this video's 3D scenes for an export, while it waits or runs."""
    return next((j for j in all_jobs() if j.aside and j.project == slug and j.action == "editor_export"
                 and j.status in ("queued", "running")), None)


def long_time(seconds: float) -> str:
    """A wait in words: minutes as a card says them, and from an hour and a half on "about 1 h 45 min" (to five
    minutes)."""
    if seconds < 90 * 60:
        return pl.minutes_text(seconds)
    minutes = round(seconds / 300) * 5
    return f"about {minutes // 60} h" + (f" {minutes % 60} min" if minutes % 60 else "")


def export_request(doc: dict, data: dict) -> tuple[str, str, int, int, bool]:
    """What an export is asked for, checked: its layout, its size level (none: 1080p), its frames and whether
    captions are burned in."""
    layout = str(data.get("layout") or doc["canvas"])
    if layout not in pl.CANVASES:
        raise ValueError("Choose the 9:16 or the 16:9 layout")
    size = pl.export_level(layout, data.get("size"))
    first, last = export_range(doc, data)
    if last <= first:
        raise ValueError("There is nothing to export: the timeline is empty")
    return layout, size, first, last, bool(data.get("captions", True))


def export_card(p: Path, data: dict) -> dict:
    """What an export takes, for its dialog (time is its price, docs/HIDEF_PLAN.md D4): compose.export_estimate
    with the time in words. Nothing when there is nothing to export yet (the job itself says why)."""
    try:
        doc = pl.load_document(p)
        if not doc:
            return {}
        layout, size, first, last, captions = export_request(doc, data)
    except (OSError, ValueError):
        return {}
    try:
        codec = asked_codec(data)
    except ValueError:
        return {}
    est = pl.export_estimate(p, doc, layout, first, last, captions, size, scenes3d=bool(data.get("scenes3d")), codec=codec)
    out = dict(est, time=pl.minutes_text(est["seconds"]))
    if est["scenes3d"]:   # (a larger size: the 3D scenes it shows, the time of those not rendered at it, and whether Blender is ready)
        out["scenes3d"] = dict(est["scenes3d"], time=long_time(est["scenes3d"]["seconds"]),
                               problems=setup_problems(p, "editor_scene3d") if est["scenes3d"]["todo"] else [])
    running = export_rendering(p.name)
    if running:
        out["rendering"] = running.id
    return {"export": out}


def scene3d_card(p: Path, data: dict) -> dict:
    """What rendering a 3D scene takes (time is its price, D12): the words a card says, the minutes, and whether
    it waits for Confirm (longer than SCENE3D_CARD_MINUTES; with 0, every render that renders anything)."""
    quality, source = str(data.get("quality") or "final"), str(data.get("source") or "")
    est = pl.scene3d_estimate(p, pl.load_document(p), str(data.get("asset") or ""), quality, data.get("at"), source)
    return render_card(est, quality, source)


def render_card(est: dict, quality: str = "final", source: str = "") -> dict:
    """An estimate of a 3D render (scene3d_estimate, scene_shot_estimate) as a card says it."""
    size = f"{est['size'][0]}×{est['size'][1]}"
    if not est["frames"]:
        text = f"• {pl.LOCAL_SERVICE}: “{est['name']}” is rendered already at {size}; its clip is used (free, no wait)"
    else:
        text = (f"• {pl.LOCAL_SERVICE}: render {_count(est['frames'], 'frame')} of “{est['name']}” with Blender at {size}"
                + (", from its Blender file" if source == "blend" else "")
                + (f" (the other {est['of'] - est['frames']} are kept from before)" if est["frames"] < est["of"] else "")
                + f", {pl.minutes_text(est['seconds'])} (free)")
    return {"text": text, "name": est["name"], "time": pl.minutes_text(est["seconds"]), "seconds": est["seconds"],
            "minutes": round(est["seconds"] / 60, 1), "frames": est["frames"],
            "of": est["of"], "quality": quality, "layer": est["layer"],
            "confirm": est["seconds"] / 60 > pl.SCENE3D_CARD_MINUTES}


def scene3d_rendering(slug: str, aid: str | None) -> bool:
    return any(j.aside and j.project == slug and j.params.get("asset") == aid and j.status in ("queued", "running")
               for j in all_jobs())


def start_editor_scene3d(p: Path, slug: str, doc: dict, data: dict, retry: dict) -> Job:
    """Queue the render of a 3D scene of the edit ("asset": its id; "quality": final, or draft; "at": the second
    its clip will go at, for a scene not on the timeline yet, whose lines are read there). It joins the renders'
    own queue, so the video stays free; a scene is rendered by one job at a time."""
    aid, quality, at = str(data.get("asset") or ""), str(data.get("quality") or "final"), data.get("at")
    source = str(data.get("source") or "")   # ("blend": from the scene's own Blender file, TASK-127)
    est = pl.scene3d_estimate(p, doc, aid, quality, at, source)   # (refuses what cannot be rendered, with why, before it is queued)
    if scene3d_rendering(slug, aid):
        abort(409, "This 3D scene is being rendered already. Stop that render first, or wait for it.")
    return enqueue_render(slug, "editor_scene3d", f"Render the 3D scene “{est['name']}”" + (" as a draft" if quality == "draft" else "")
                          + (" from its Blender file" if source == "blend" else ""),
                          job_editor_scene3d, retry=retry, slug=slug, asset=aid, quality=quality, at=at, source=source)


def job_editor_scene3d(slug: str, asset: str, quality: str, at: float | None = None, source: str = "") -> None:
    job = getattr(_current, "job", None)

    def progress(done: int, of: int) -> None:
        if job is not None:   # (every frame: kept in memory only, jobs.json is not rewritten for each)
            job.stage = {"name": "Rendering", "step": done, "of": of}

    pl.render_scene3d(pl.PROJECTS_DIR / slug, asset, quality, on_progress=progress, stop=job.stop if job else None, at=at,
                      source=source)


def job_editor_export_scenes(slug: str, layout: str, first: int, last: int, captions: bool, size: str | None = None,
                             asked_range: str | None = None, codec: str | None = None) -> None:
    """Render at an export's size the 3D scenes it shows (TASK-141, docs/HIDEF_PLAN.md D4), on the renders' queue
    with its Stop; then queue the export itself, which takes its turn among the video's other jobs. A stopped
    render keeps its frames, and the same request goes on from them. The video is free while its scenes render, so
    the export that follows is of the edit as it is then: its range (`asked_range`: all, or a clip's) is read again."""
    job = getattr(_current, "job", None)
    p = pl.PROJECTS_DIR / slug

    def progress(done: int, of: int) -> None:
        if job is not None:   # (every frame: kept in memory only, jobs.json is not rewritten for each)
            job.stage = {"name": "Rendering the 3D scenes", "step": done, "of": of}

    made = pl.render_scenes3d(p, layout, size, first, last, on_progress=progress, stop=job.stop if job else None)
    doc = pl.load_document(p)
    if not doc:
        raise RuntimeError("This video has no edit any more")
    if asked_range:
        try:
            first, last = export_range(doc, {"range": asked_range})
        except ValueError:   # (its clip was taken off the timeline meanwhile: the frames that were asked for)
            pass
    if last <= first:
        raise RuntimeError("The 3D scenes are rendered, but there is nothing to export: the timeline is empty")
    retry = {k: v for k, v in ((job.retry if job else None) or {}).items() if k != "scenes3d"}
    then = Job(slug, "editor_export", export_label(doc, layout, size, codec), job_editor_export,
               dict(slug=slug, layout=layout, first=first, last=last, captions=captions, size=size, codec=codec), retry or None)
    remember_job(then)   # (not through enqueue: the export waits its turn behind whatever this video is doing now)
    record_job(then)
    JOB_QUEUE.put(then)
    if job is not None:
        job.then = then.id
    pl.log(f"Rendered {_count(len(made), '3D scene')} at the export's size; queued: {then.label}")


def job_editor_export(slug: str, layout: str, first: int, last: int, captions: bool, size: str | None = None,
                      codec: str | None = None) -> None:
    """Render an export of the document as it is now, at a size level (none: 1080p) and as a codec (none: H.264):
    the picture in chunks, the sound, the captions file and a thumbnail, in its own folder. The document is kept as a revision; the export
    never changes afterwards. Its record keeps how long its picture took, for the next export's estimate."""
    p = pl.PROJECTS_DIR / slug
    doc = pl.load_document(p)
    if not doc:
        raise RuntimeError("This video has no edit yet")
    pl.keep_revision(p, doc, "export")
    record = pl.new_export(p, doc, layout, first, last, captions, size, codec)
    folder = pl.export_dir(p, record["id"])
    pl.log(f"Export {record['id']}: frames {first} to {last} at {layout}, {record['width']}×{record['height']}"
           + ("" if record["codec"] == pl.EXPORT_CODEC else f", as {pl.EXPORT_CODECS[record['codec']][0]}")
           + (", captions burned in" if captions else ""))
    made = {}
    try:
        video = pl.export_video(p, doc, layout, first, last, captions, folder,
                                progress=lambda done, total: set_stage("Rendering the picture", done, total),
                                size=record["size"], report=made, codec=record["codec"])
        pl.write_export_srt(doc, first, last, folder / "captions.srt")
        record.update(status="done", finished=datetime.now().isoformat(timespec="seconds"),
                      duration=round(pl.media_duration(video), 2), **made)
        pl.save_export(p, record)
        pl.log(f"Export ready: {video}")
        if pl.dress_thumbnail(p, record["id"]):   # (TASK-149) the edit's thumbnail text and moment, when it keeps some
            pl.log("Thumbnail made with the edit's thumbnail text and moment")
    except BaseException as e:
        record.update(status="failed", finished=datetime.now().isoformat(timespec="seconds"),
                      error=(str(e) or type(e).__name__)[:300])
        pl.save_export(p, record)
        raise


def start_editor_generate(p: Path, slug: str, doc: dict, data: dict, retry: dict) -> Job:
    """Queue a generation from the editor: stills or clips from a prompt in a style, a picture of the edit
    animated, or a character from its description (`name`, its `voice`, kept in the library unless `library` is
    false); 1 to 3 takes (a character's default is 1). The estimate was shown in the dialog; the job records the
    spend."""
    kind = str(data.get("kind") or "still")
    if kind not in ("still", "clip", "animate", "character"):
        raise ValueError("Choose a still image, a short clip, a character, or a picture to animate")
    style = str(data.get("style") or doc["style"]["preset"])
    if style not in pl.STYLES:
        raise ValueError("Unknown style")
    prompt = " ".join(str(data.get("prompt") or "").split())[:1500]
    if kind != "animate" and not prompt:
        raise ValueError("Describe what the AI should make")
    try:
        takes = min(max(int(data.get("takes") or (1 if kind == "character" else pl.MAX_TAKES)), 1), pl.MAX_TAKES)
    except (TypeError, ValueError):
        raise ValueError("Takes must be 1, 2 or 3") from None
    name, voice, library = "", "", False
    if kind == "still":   # (a name of its own in Project media, e.g. the storyboard's place: TASK-095)
        name = " ".join(str(data.get("name") or "").split())[:60]
    if kind == "character":
        name = " ".join(str(data.get("name") or "").split())
        if not name:
            raise ValueError("Name the character")
        if len(name) > pl.CHARACTER_NAME_MAX:
            raise ValueError(f"Keep the character's name to {pl.CHARACTER_NAME_MAX} characters")
        voice = pl.clean_voice(data.get("voice"))
        library = data.get("library", True) is not False
    source = str(data.get("source") or "") or None
    picture = None
    if kind == "animate":
        picture = doc["assets"].get(source or "")
        if not picture or picture["kind"] != "image":
            raise ValueError("Choose a picture on the timeline to animate")
    if kind in ("clip", "animate") and not pl.ai_enabled("video"):
        raise ValueError("AI video clips are switched off in Settings (set AI_VISUALS to images_and_video)")
    label = (f"Animate {picture['name'] or 'a picture'} with AI" if kind == "animate"
             else f"Make the character {name} with AI" + (f" ({takes} takes)" if takes > 1 else "") if kind == "character"
             else f"Generate {_count(takes, 'AI still' if kind == 'still' else 'AI clip')}")
    extra = {"name": name, "voice": voice, "library": library} if kind == "character" else {"name": name} if name else {}
    return enqueue(slug, "editor_generate", label, job_editor_generate, retry=retry, slug=slug, kind=kind,
                   style=style, prompt=prompt, takes=takes, source=source, **extra)


def job_editor_generate(slug: str, kind: str, style: str, prompt: str, takes: int, source: str | None,
                        name: str = "", voice: str = "", library: bool = False) -> None:
    job = getattr(_current, "job", None)
    if kind == "character":   # drawn on a plain background, cut out of it, named and voiced; kept in the library
        p = pl.PROJECTS_DIR / slug
        added = pl.editor_character(p, name, prompt, style, takes, voice, job_id=job.id if job else None,
                                    progress=lambda stage, n, of: set_stage(stage, n, of))
        kept = []
        for aid in added if library else []:
            item, _ = pl.save_character(p, aid, pl.load_document(p)["assets"][aid]["name"])
            kept.append(item["id"])
        pl.log(f"{name} is in Project media ({_count(len(added), 'take')}, transparent)"
               + (f" and in the library ({', '.join(kept)})" if kept else "")
               + "; tick the ones to put on Characters in the Generate dialog")
        return
    added = pl.editor_generate(pl.PROJECTS_DIR / slug, kind, style, prompt, takes, source, name=name,
                               job_id=job.id if job else None,
                               progress=lambda n, of: set_stage(f"Generating take {n}", n, of))
    pl.log(f"Generated {_count(len(added), 'take')}; tick the ones to insert in the Generate dialog")


def start_editor_remove_bg(p: Path, slug: str, doc: dict, data: dict, retry: dict) -> Job:
    """Queue a background removal: a picture of the edit (`source`), and the clip that shows it (`clip`), which
    will show the cut-out instead. The estimate was shown in the dialog; the job records the spend."""
    source = str(data.get("source") or "")
    picture = doc["assets"].get(source)
    if not picture or picture["kind"] != "image":
        raise ValueError("Choose a picture of the edit")
    clip = str(data.get("clip") or "") or None
    if clip and not any(c["id"] == clip and c.get("asset") == source for c in doc["clips"]):
        raise ValueError("That clip does not show the picture")
    return enqueue(slug, "editor_remove_bg", f"Remove the background of {picture.get('name') or 'a picture'}",
                   job_editor_remove_bg, retry=retry, slug=slug, source=source, clip=clip)


def job_editor_remove_bg(slug: str, source: str, clip: str | None) -> None:
    job = getattr(_current, "job", None)
    pl.editor_remove_bg(pl.PROJECTS_DIR / slug, source, clip, job_id=job.id if job else None,
                        progress=lambda name, n, of: set_stage(name, n, of))


def start_editor_model_ai(p: Path, slug: str, doc: dict, data: dict, retry: dict) -> Job:
    """Queue a 3D character made from a picture of the edit (`source`) by fal.ai, called `name`. The estimate was
    shown first; the job records the spend."""
    source = str(data.get("source") or "")
    picture = doc["assets"].get(source)
    if not picture or picture["kind"] != "image":
        raise ValueError("Choose a picture of the edit: the character alone, whole and facing the viewer")
    name = " ".join(str(data.get("name") or "").split())[:80]
    return enqueue(slug, "editor_model_ai", f"Make a 3D character from {picture.get('name') or 'a picture'}",
                   job_editor_model_ai, retry=retry, slug=slug, source=source, name=name)


def job_editor_model_ai(slug: str, source: str, name: str) -> None:
    job = getattr(_current, "job", None)
    pl.picture_model(pl.PROJECTS_DIR / slug, source, name, job_id=job.id if job else None,
                     progress=lambda what, n, of: set_stage(what, n, of))


def start_editor_cut_sheet(p: Path, slug: str, doc: dict, data: dict, retry: dict) -> Job:
    """Queue cutting characters out of a sheet (`source`) with fal.ai's matting model, one request per box
    (`boxes`, checked first against the picture's size). The estimate was shown in the dialog; the job records
    the spend."""
    source = str(data.get("source") or "")
    picture = doc["assets"].get(source)
    if not picture or picture["kind"] != "image":
        raise ValueError("Choose a picture of the edit")
    boxes = data.get("boxes")
    cuts = pl.sheet_cuts(int(picture.get("width") or 0), int(picture.get("height") or 0), boxes)
    return enqueue(slug, "editor_cut_sheet", f"Cut {_count(len(cuts), 'character')} out of {picture.get('name') or 'a picture'}",
                   job_editor_cut_sheet, retry=retry, slug=slug, source=source, boxes=boxes)


def job_editor_cut_sheet(slug: str, source: str, boxes: list) -> None:
    job = getattr(_current, "job", None)
    pl.cut_sheet_ai(pl.PROJECTS_DIR / slug, source, boxes, job_id=job.id if job else None,
                    progress=lambda name, n, of: set_stage(name, n, of))


def start_editor_narrate(p: Path, slug: str, doc: dict, data: dict, retry: dict) -> Job:
    """Queue a narration made in the Editor: the video's voice reads the text typed in the dialog. The estimate
    was shown first; the job records the spend."""
    text = " ".join(str(data.get("text") or "").split())
    if not pl.without_pauses(text).strip():
        raise ValueError("Type what the voice should say")
    if len(text) > pl.NARRATION_MAX_CHARS:
        raise ValueError(f"Keep one narration under {pl.NARRATION_MAX_CHARS:,} characters (this one has {len(text):,})")
    name = " ".join(str(data.get("name") or "").split())[:80]
    speaker = str(data.get("speaker") or "") or None
    v = narrate_voice(p, data, doc)
    by = pl.provider_label(v["provider"])
    who = f" as {v['character']}" if speaker and not v.get("narrator") else ""
    return enqueue(slug, "editor_narrate", f"Narrate {pl.unread_chars(text):,} characters{who} with {by}", job_editor_narrate,
                   retry=retry, slug=slug, text=text, name=name, speaker=speaker)


def start_editor_align(p: Path, slug: str, doc: dict, data: dict, retry: dict) -> Job:
    """Queue the word timings of an imported sound (`source`): ElevenLabs transcribes it; with `captions` the
    words also become caption clips. The estimate was shown first; the job records the spend."""
    source = str(data.get("source") or "")
    a = doc["assets"].get(source)
    if not a or a["kind"] != "audio":
        raise ValueError("Choose a sound of the edit")
    if a.get("align") and (p / a["align"]).is_file():
        raise ValueError(f"{a.get('name') or source} already has its word timings")
    captions = bool(data.get("captions", True))
    return enqueue(slug, "editor_align", f"Find the word timings of {a.get('name') or 'a sound'}", job_editor_align,
                   retry=retry, slug=slug, source=source, captions=captions)


def job_editor_align(slug: str, source: str, captions: bool) -> None:
    job = getattr(_current, "job", None)
    pl.editor_align(pl.PROJECTS_DIR / slug, source, captions, job_id=job.id if job else None,
                    progress=lambda stage, n, of: set_stage(stage, n, of))


def job_editor_narrate(slug: str, text: str, name: str, speaker: str | None = None) -> None:
    job = getattr(_current, "job", None)
    aid, _ = pl.editor_narrate(pl.PROJECTS_DIR / slug, text, name, job_id=job.id if job else None,
                               progress=lambda stage, n, of: set_stage(stage, n, of), speaker=speaker)
    pl.log(f"Narration {aid} added to the edit ({len(text):,} characters)")


def start_editor_publish(p: Path, slug: str, data: dict, retry: dict) -> Job:
    """Queue the upload of a finished export to YouTube: the title and description as edited (the defaults
    otherwise), visibility (private unless the confirmation for Public or Scheduled is ticked), the disclosure
    (locked on when the export uses AI media). Refused while the export is on YouTube already or its last
    attempt is unsettled. "resume" goes on with the upload that broke off (TASK-144), with the details it was
    begun with; the same details sent again go on with it too."""
    export_id = str(data.get("export") or "")
    record = pl.load_export(p, export_id) if export_id else None
    if not record:
        raise ValueError("Unknown export")
    if record.get("status") != "done":
        raise ValueError("Only a finished export can be published")
    before = pl.load_publish(p, export_id)
    begun = pl.publish_begun(p, export_id, before)
    if data.get("resume"):
        if not begun:
            abort(409, pl.publish_blocked(before) or "This export has no upload to go on with. Upload it from its Publish screen.")
        return enqueue(slug, "editor_publish", f"Go on with the upload of {record['name']} to YouTube", job_editor_publish,
                       retry=retry, slug=slug, export=export_id, meta=None)
    if not begun and (blocked := pl.publish_blocked(before)):
        abort(409, blocked)
    privacy = str(data.get("privacy") or "private")
    if privacy not in ("private", "unlisted", "public"):
        raise ValueError("Unknown privacy setting")
    publish_at = publish_time(data.get("publish_at"))
    if (privacy == "public" or publish_at) and not data.get("confirm"):
        raise ValueError("Tick the confirmation to schedule the video" if publish_at
                         else "Tick the confirmation to make the video public")
    defaults = pl.publish_defaults(p, record)
    title = " ".join(str(data.get("title") or "").split()) or defaults["title"]
    description = str(data["description"]) if data.get("description") is not None else defaults["description"]
    # (TASK-149) the tags as the screen's line holds them; without the line, the edit's kept ones or the script's
    tags = defaults["tags"] if data.get("tags") is None else pl.publish_tags(data["tags"], record.get("layout") == "9:16")
    meta = {"title": title[:100], "description": description[:4900], "tags": tags, "privacy": privacy,
            "publish_at": publish_at, "synthetic": bool(data.get("synthetic")) or defaults["synthetic_locked"],
            "kids": defaults["kids"] if data.get("kids") is None else bool(data["kids"]),
            "channel": " ".join(str(data.get("channel") or "").split())[:100] or None}
    # An upload that broke off: these details are the ones it was begun with (it goes on), or others, which may
    # be chosen only where none of it can be a video on YouTube yet
    if begun and pl.publish_body(p, record, meta) != before["body"] and (blocked := pl.publish_blocked(before, begun)):
        abort(409, blocked)
    return enqueue(slug, "editor_publish", f"Publish {record['name']} to YouTube", job_editor_publish, retry=retry,
                   slug=slug, export=export_id, meta=meta)


def job_editor_publish(slug: str, export: str, meta: dict | None) -> None:
    pub = pl.publish(pl.PROJECTS_DIR / slug, export, meta, progress=upload_progress)
    how = "private until the scheduled time" if pub.get("publish_at") else pub["privacy"]
    pl.log(f"{pub.get('format') or 'Video'} on YouTube ({how}): {pub['url']}")


def start_editor_describe(p: Path, slug: str, data: dict, retry: dict) -> Job:
    """Queue Claude's description of a finished export (TASK-110), written from what the export says and shows and
    kept with it for its Publish screen. The estimate was shown first; the job records the spend."""
    export_id = str(data.get("export") or "")
    record = pl.load_export(p, export_id) if export_id else None
    if not record:
        raise ValueError("Unknown export")
    if record.get("status") != "done":
        raise ValueError("Only a finished export can get a description")
    if not any(pl.export_said(p, record)):
        raise ValueError("This export has no narration, captions or titles to write a description from")
    return enqueue(slug, "editor_describe", f"Write the description of {record['name']}", job_editor_describe,
                   retry=retry, slug=slug, export=export_id)


def job_editor_describe(slug: str, export: str) -> None:
    text = pl.describe_export(pl.PROJECTS_DIR / slug, export)
    pl.log(f"Description written for the export ({len(text):,} characters): {text.splitlines()[0][:120]}")


def start_editor_instagram(p: Path, slug: str, data: dict, retry: dict) -> Job:
    """Queue the post of a finished export to Instagram as a Reel: the caption as edited (the post text otherwise),
    whether it also shows in the Feed, the AI label (locked on when the export uses AI media) and the account the
    screen showed. Refused while the export is on Instagram already, its last attempt is unsettled, or Meta would
    refuse it (too short, too long, too big)."""
    export_id = str(data.get("export") or "")
    record = pl.load_export(p, export_id) if export_id else None
    if not record:
        raise ValueError("Unknown export")
    if record.get("status") != "done":
        raise ValueError("Only a finished export can be posted")
    blocked = pl.reel_blocked(pl.load_reel(p, export_id))
    if blocked:
        abort(409, blocked)
    defaults = pl.reel_defaults(p, record)
    if defaults["problems"]:
        raise ValueError(" ".join(defaults["problems"]))
    caption = str(data["caption"]) if data.get("caption") is not None else defaults["caption"]
    caption = caption.strip()[:pl.REEL_CAPTION_MAX]
    if pl.caption_hashtags(caption) > pl.REEL_HASHTAGS_MAX:
        raise ValueError(f"A caption may carry at most {pl.REEL_HASHTAGS_MAX} hashtags")
    meta = {"caption": caption, "share_to_feed": data.get("share_to_feed", True) is not False,
            "ai": bool(data.get("ai")) or defaults["ai_locked"],
            "account": " ".join(str(data.get("account") or "").split())[:100] or None}
    return enqueue(slug, "editor_instagram", f"Post {record['name']} to Instagram", job_editor_instagram, retry=retry,
                   slug=slug, export=export_id, meta=meta)


def job_editor_instagram(slug: str, export: str, meta: dict) -> None:
    rec = pl.post_reel(pl.PROJECTS_DIR / slug, export, meta, progress=set_stage)
    who = f" as @{rec['account']}" if rec.get("account") else ""
    pl.log(f"Reel on Instagram{who}: {rec.get('url') or rec.get('media_id')}")


def export_payload(slug: str, p: Path, record: dict) -> dict:
    """An export record with the browser's URLs, its credits and the post text for Reels and TikTok."""
    folder = pl.export_dir(p, record["id"])
    out = dict(record, video_url=file_url(slug, folder / "video.mp4"), srt_url=file_url(slug, folder / "captions.srt"),
               thumbnail_url=file_url(slug, folder / "thumbnail.jpg"))
    out["width"], out["height"] = pl.export_pixels(record)   # (an export made before records said their size: its layout's)
    out.setdefault("size", pl.EXPORT_SIZE)
    snapshot = folder / "snapshot.json"
    if snapshot.exists() and record.get("status") == "done":
        try:
            doc = pl.load_json(snapshot)
            out["credits"] = pl.export_credits(doc, record["first"], record["last"])
            out["post_text"] = pl.post_text(p, doc, record["first"], record["last"])
        except (OSError, ValueError, KeyError):
            pass
    if "publish" not in out:
        publish = folder / "publish.json"
        out["publish"] = pl.load_json(publish) if publish.exists() else None
    if record.get("status") == "done":   # (TASK-144) its file's size, and about how long its upload takes
        out["upload"] = upload_facts(folder / "video.mp4")
    if out["publish"]:
        # What YouTube was given stays on this computer; the browser gets the upload that is running (the Publish
        # screen follows its job), or the one that broke off and can be gone on with
        kept, out["publish"] = out["publish"], {k: v for k, v in out["publish"].items() if k != "body"}
        job = busy(slug)
        if job and job.action == "editor_publish" and job.params.get("export") == record["id"]:
            out["publish"]["job"] = job.id
        elif begun := pl.publish_begun(p, record["id"], kept):
            out["publish"]["begun"] = dict(begun, words=f"{pl.megabytes(begun['sent'])} of {pl.megabytes(begun['size'])}")
    reel = folder / pl.REEL_FILE   # the Instagram post, when one was tried
    out["instagram"] = pl.load_json(reel) if reel.exists() else None
    try:   # saved to the library (and still there): the dialog reads Saved to library, the Video tab shows a chip
        out["in_library"] = bool(record.get("library") and pl.library_item(record["library"]))
    except ValueError:   # a damaged library index: the export lists all the same
        out["in_library"] = False
    return out


@app.get("/api/projects/<slug>/editor/exports")
def api_editor_exports(slug):
    p = project_dir(slug)
    return jsonify([export_payload(slug, p, r) for r in pl.list_exports(p)])


@app.get("/api/projects/<slug>/editor/exports/<export_id>")
def api_editor_export(slug, export_id):
    """One export with what the Publish screen needs: the form's defaults and the publish record."""
    p = project_dir(slug)
    record = pl.load_export(p, export_id)
    if not record:
        abort(404, "Unknown export")
    return jsonify(export_shown(slug, p, record))


def export_shown(slug: str, p: Path, record: dict) -> dict:
    """An export as its Publish screen shows it: the form's defaults, the Reel's, what the edit keeps as its own
    details (TASK-149) and what the export's thumbnail was made from, with whether that is out of date."""
    done = record.get("status") == "done"
    out = export_payload(slug, p, record)
    out["defaults"] = pl.publish_defaults(p, record) if done else None
    out["reel"] = pl.reel_defaults(p, record) if done else None
    out["details"] = pl.edit_details(p)
    out["thumbnail"] = pl.thumbnail_state(p, record) if done else None
    return out


@app.put("/api/projects/<slug>/editor/details")
def api_editor_details(slug):
    """Keep the edit's own details (TASK-149), as a script keeps a scripted video's: any of "title", "description",
    "tags", "thumbnail_text" and "thumbnail_at"; the rest stays. "export" names the export whose Publish screen the
    change was made on: a description is kept with that export's credits, and the answer is that export as its
    screen shows it. Nothing is spent and no job is needed."""
    p = project_dir(slug)
    if not pl.load_document(p):
        abort(409, "This video has no edit yet. Open the Editor tab first.")
    data = body()
    export_id = str(data.get("export") or "")
    record = pl.load_export(p, export_id) if export_id else None
    if export_id and not record:
        abort(404, "Unknown export")
    details = pl.save_details(p, {k: data[k] for k in ("title", "description", "tags", "thumbnail_text", "thumbnail_at")
                                  if k in data}, export_id or None)
    return jsonify(export_shown(slug, p, record) if record else {"details": details})


@app.post("/api/projects/<slug>/editor/exports/<export_id>/thumbnail")
def api_editor_thumbnail(slug, export_id):
    """Make a finished export's thumbnail again (TASK-149), as Save and update does for a scripted video: "text" and
    "at" are kept with the edit first when given, then the frame at that moment gets the words. Free: FFmpeg reads
    one frame of the export. The answer is the export as its Publish screen shows it."""
    p = project_dir(slug)
    record = pl.load_export(p, export_id)
    if not record:
        abort(404, "Unknown export")
    if record.get("status") != "done":
        raise ValueError("Only a finished export has a thumbnail")
    publish = pl.load_publish(p, export_id) or {}
    if publish.get("status") == "uploaded":   # (made again here, it would no longer be the picture YouTube shows)
        abort(409, "This export is on YouTube with the thumbnail it was uploaded with. Change that one in YouTube Studio, "
                   "or export the edit again for a new thumbnail.")
    begun = pl.publish_begun(p, export_id, publish)   # (TASK-144: an upload that broke off sends the thumbnail when it ends)
    if begun and not begun["restart"]:
        abort(409, "An upload of this export broke off and may have reached YouTube whole: its thumbnail stays as it "
                   "is until the upload is gone on with (Publish).")
    if not begun and pl.publish_blocked(publish):
        abort(409, f"{pl.PUBLISH_BLOCKED[publish['status']]}: its thumbnail stays as it is until that is settled. {pl.RECONCILE}")
    data = body()
    changes = {key: data[given] for key, given in (("thumbnail_text", "text"), ("thumbnail_at", "at")) if given in data}
    problems = setup_problems(p, "editor_export")   # (FFmpeg)
    if problems:
        abort(409, " ".join(problems))
    if changes:
        pl.save_details(p, changes)
    try:
        pl.export_thumbnail(p, export_id)
    except ValueError:
        raise
    except Exception as e:   # FFmpeg could not read the frame
        abort(500, f"The thumbnail could not be made ({type(e).__name__}: {str(e)[:200]})")
    return jsonify(export_shown(slug, p, record))


@app.post("/api/projects/<slug>/editor/exports/<export_id>/resolve")
def api_editor_resolve_publish(slug, export_id):
    """Settle an upload whose answer never came: with the video's link it is on YouTube; without one it is not."""
    p = project_dir(slug)
    record = pl.load_export(p, export_id)
    if not record:
        abort(404, "Unknown export")
    pl.resolve_publish(p, export_id, str(body().get("url") or ""))
    return jsonify(export_payload(slug, p, record))


@app.post("/api/projects/<slug>/editor/exports/<export_id>/instagram/resolve")
def api_editor_resolve_reel(slug, export_id):
    """Settle a post whose answer never came: with the Reel's link it is on Instagram; without one it is not."""
    p = project_dir(slug)
    record = pl.load_export(p, export_id)
    if not record:
        abort(404, "Unknown export")
    pl.resolve_reel(p, export_id, str(body().get("url") or ""))
    return jsonify(export_payload(slug, p, record))


@app.get("/api/projects/<slug>/editor/waveform/<aid>")
def api_editor_waveform(slug, aid):
    p = project_dir(slug)
    doc = pl.load_document(p)
    a = (doc or {}).get("assets", {}).get(aid)
    if not a or not (a["kind"] == "audio" or a.get("audio")):
        abort(404, "Unknown sound")
    try:
        return jsonify(pl.waveform(p, aid))
    except Exception as e:   # FFmpeg could not decode it
        abort(500, f"Could not read that sound ({type(e).__name__})")


# ----------------------------------------------------------------------------
# Routes: the shared library (videogen/library.py). Characters saved from an edit and finished exports saved as
# rendered clips; adding one to a video copies it into that video's folder, so a video never depends on the library.
# ----------------------------------------------------------------------------
def library_item_payload(item: dict) -> dict:
    out = dict(item)
    for key, name in (("file", "file_url"), ("thumb", "thumb_url"), ("portrait", "portrait_url")):
        path = pl.library_item_path(item, key)
        out[name] = f"/library/{item[key]}?v={file_version(path)}" if path and path.exists() else None
    if item.get("kind") == "template":   # its file is the document, not something to show
        out["file_url"] = None
    return out


def library_payload() -> dict:
    # (setup: what a 3D character added on the Library page still needs, as an edit's own setup says it)
    return {"dir": rel_to_app(pl.library_dir()), "items": [library_item_payload(it) for it in pl.library_items()],
            "setup": {"model": setup_problems(None, "editor_model")}}


@app.get("/api/library")
def api_library():
    return jsonify(library_payload())


@app.post("/api/library")
def api_library_save():
    """Save a character: a picture of a video's edit under a name. The clip named (and every Characters clip
    showing that picture) is marked as saved, so the reply carries the video's new document too. Or, with
    `export`, save a finished export as a rendered clip; the reply carries the export record, now marked."""
    data = body()
    slug = str(data.get("project") or "")
    p = project_dir(slug)
    if data.get("export"):   # the document is untouched, so this needs no idle video
        item, record = pl.save_render(p, str(data["export"]), str(data.get("name") or ""))
        return jsonify({"item": library_item_payload(item), "library": library_payload(),
                        "export": export_payload(slug, p, record)})
    if data.get("template"):   # the whole edit as a template; the document is untouched
        item = pl.save_template(p, str(data.get("name") or ""), str(data.get("note") or ""))
        return jsonify({"item": library_item_payload(item), "library": library_payload()})
    require_idle(slug)
    aid = str(data.get("asset") or "")
    if not aid:
        raise ValueError("Say which picture to save")
    clip = str(data["clip"]) if data.get("clip") else None
    item, doc = pl.save_character(p, aid, str(data.get("name") or ""), clip)
    return jsonify({"item": library_item_payload(item), "library": library_payload(),
                    "editor": editor_payload(slug, p, doc) if doc else None})


@app.put("/api/library/<item_id>/voice")
def api_library_voice(item_id):
    """A library character's voice, kept for the next video it joins (the Inspector's "Keep this voice in the
    library"); an empty voice takes it away."""
    data = body()
    item = pl.set_item_voice(item_id, str(data.get("voice") or ""), str(data.get("name") or ""))
    return jsonify({"item": library_item_payload(item), "library": library_payload()})


@app.delete("/api/library/<item_id>")
def api_library_remove(item_id):
    pl.remove_library_item(item_id)
    return jsonify(library_payload())


# The library on a page of its own (TASK-133): an item renamed, files added with no video behind them, an item's
# file replaced where it is, and the videos that use an item. A 3D character is read by Blender in a job that
# belongs to no video.
GLB_ONLY = "A 3D character is a .glb file (glTF binary, the format most free character packs offer)"


@app.put("/api/library/<item_id>")
def api_library_update(item_id):
    """An item's name and its note (either may be left out)."""
    data = body()
    item = pl.update_library_item(item_id, data.get("name"), data.get("note"))
    return jsonify({"item": library_item_payload(item), "library": library_payload()})


@app.get("/api/library/<item_id>/uses")
def api_library_uses(item_id):
    """The videos that use an item: those whose edit holds a copy, and those whose scenes cast it in a 3D shot."""
    if not pl.library_item(item_id):
        raise ValueError("That library item no longer exists")
    return jsonify({"uses": pl.library_uses(item_id)})


def library_upload(kind: str, f) -> Path:
    """An uploaded file kept in the library's uploads/ until it is read (the caller removes it); a 3D character
    over the size limit is refused here."""
    folder = pl.library_dir() / "uploads"
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f"{kind}_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}{Path(f.filename).suffix.lower()}"
    f.save(tmp)
    if kind == "model" and tmp.stat().st_size > pl.MODEL_MAX_BYTES:
        size = tmp.stat().st_size
        tmp.unlink(missing_ok=True)
        raise ValueError(f"{Path(f.filename).stem} is {size / 1e6:.0f} MB; a 3D character can be up to "
                         f"{pl.MODEL_MAX_BYTES // (1024 * 1024)} MB")
    return tmp


def need_blender() -> None:
    """409 with what is missing unless 3D scenes are on and Blender is ready (asked before anything else, as for an
    edit's 3D character)."""
    problems = setup_problems(None, "editor_model")
    if problems:
        abort(409, " ".join(problems))


def uploaded_glb():
    """The request's .glb file."""
    f = request.files.get("file")
    if not f or not f.filename:
        raise ValueError("Choose a .glb file")
    if Path(f.filename).suffix.lower() != ".glb":
        raise ValueError(GLB_ONLY)
    return f


def uploaded_picture():
    """The request's picture file."""
    f = request.files.get("file")
    if not f or not f.filename:
        raise ValueError("Choose a picture")
    if Path(f.filename).suffix.lower() not in pl.EDITOR_IMAGE_EXTS:
        raise ValueError(f"{Path(f.filename).name} is not a picture ({', '.join(sorted(pl.EDITOR_IMAGE_EXTS))})")
    return f


@app.post("/api/library/pictures")
def api_library_picture():
    """A picture kept in the library as a character, with no video behind it (the Library page's Add pictures)."""
    f = uploaded_picture()
    tmp = library_upload("picture", f)
    try:
        item = pl.add_library_picture(tmp, request.form.get("name") or Path(f.filename).stem)
    finally:
        tmp.unlink(missing_ok=True)
    return jsonify({"item": library_item_payload(item), "library": library_payload()})


@app.post("/api/library/models")
def api_library_model():
    """A 3D character kept in the library with no video behind it, as a job (Blender reads the file and draws its
    portrait): a .glb file with how it may be used (licence: own, cc0, or credit with the credit's line)."""
    need_blender()
    form = request.form
    licence, credit = pl.clean_licence(form.get("licence") or "", form.get("credit") or "")
    f = uploaded_glb()
    name = " ".join(str(form.get("name") or Path(f.filename).stem).split())[:80]
    tmp = library_upload("model", f)
    job = enqueue(None, "library_model", f"Add the 3D character {name} to the library", job_library_model,
                  src=str(tmp), name=name, licence=licence, credit=credit, replace="")
    return jsonify(job.to_dict())


@app.post("/api/library/<item_id>/file")
def api_library_replace(item_id):
    """An item's file replaced where it is (the Library page's Replace the file…): a character's picture at once,
    a 3D character's .glb as a job, since Blender reads it again. The item keeps its id, its name and its voice."""
    item = pl.library_item(item_id)
    if not item:
        raise ValueError("That library item no longer exists")
    if item.get("kind") == "model":
        need_blender()
        tmp = library_upload("model", uploaded_glb())
        job = enqueue(None, "library_model", f"Replace the file of the 3D character {item['name']}", job_library_model,
                      src=str(tmp), name=item["name"], licence="", credit="", replace=item_id)
        return jsonify({"job": job.to_dict()})
    if item.get("kind") != "character":   # (said before a file is asked for)
        raise ValueError(pl.NO_FILE_TO_REPLACE)
    tmp = library_upload("picture", uploaded_picture())
    try:
        item = pl.replace_library_file(item_id, tmp)
    finally:
        tmp.unlink(missing_ok=True)
    return jsonify({"item": library_item_payload(item), "library": library_payload()})


def job_library_model(src: str, name: str, licence: str, credit: str, replace: str) -> None:
    try:
        if replace:
            pl.replace_library_file(replace, Path(src))
        else:
            pl.add_library_model(Path(src), name, licence, credit)
    finally:
        Path(src).unlink(missing_ok=True)


@app.get("/library/<path:rel>")
def library_file(rel):
    path = pl.library_path(rel)
    if not path:
        abort(404)
    if request.args.get("v") == file_version(path):
        resp = send_file(path, max_age=365 * 24 * 3600, conditional=True)
        resp.cache_control.immutable = True
        return resp
    return send_file(path, max_age=0, conditional=True)


@app.post("/api/projects/<slug>/editor/library")
def api_editor_add_library(slug):
    """A library item copied into this video's edit as an asset; the browser then adds it at the playhead."""
    p = project_dir(slug)
    require_idle(slug)
    item_id = str(body().get("item") or "")
    if not item_id:
        raise ValueError("Say which library item to add")
    aid, doc = pl.add_library_item(p, item_id)
    return jsonify(dict(editor_payload(slug, p, doc), asset=aid))


@app.post("/api/projects/<slug>/editor/template")
def api_editor_template(slug):
    """A library template as this video's edit (the Start screen's "From a template"). An edit that has clips is
    replaced only when asked to ("replace"), and is kept as a revision first."""
    p = project_dir(slug)
    require_idle(slug)
    data = body()
    item_id = str(data.get("item") or "")
    if not item_id:
        raise ValueError("Say which template to start from")
    current = pl.load_document(p)
    if current and current["clips"] and not data.get("replace"):
        abort(409, "This video already has an edit")
    return jsonify(editor_payload(slug, p, pl.apply_template(p, item_id)))


# ----------------------------------------------------------------------------
# Routes: jobs
# ----------------------------------------------------------------------------
@app.get("/api/jobs")
def api_jobs():
    jobs = [j for j in all_jobs() if j.action != "assistant"]
    if request.args.get("active"):
        jobs = [j for j in jobs if j.status in ("queued", "running")]
    return jsonify([j.to_dict() for j in jobs[:50]])


@app.get("/api/jobs/<job_id>")
def api_job(job_id):
    job = JOBS.get(job_id)
    if not job:
        abort(404, "Unknown job (the web UI may have restarted)")
    return jsonify(job.to_dict(since=int(request.args.get("since", 0))))


@app.post("/api/jobs/<job_id>/stop")
def api_stop_job(job_id):
    """Stop a 3D render (the one kind of job that can be stopped: a 3D scene of the edit, or a scene's 3D shot):
    Blender is ended and the frames it finished are kept, so rendering it again goes on from them. A render still
    waiting its turn never starts."""
    job = JOBS.get(job_id)
    if not job:
        abort(404, "Unknown job (the web UI may have restarted)")
    if not (job.aside or job.action == "use_scene3d"):
        abort(409, "Only a 3D render can be stopped")
    with _jobs_lock:   # (against the worker taking it up at this moment)
        waiting = job.status == "queued"
        if waiting:
            job.status, job.error, job.finished = "stopped", "Stopped before it started", time.time()
        elif job.status == "running":
            job.stop.set()
    if waiting:
        _write_activity(job, "stopped")
        record_job(job, "stopped")
    return jsonify(job.to_dict())


# ----------------------------------------------------------------------------
# Routes: the Assistant (docs/ASSISTANT_PRD.md). A turn runs in a thread of its own (never behind a render, never
# blocking a video's jobs) as a job of the action "assistant", charged to the thread's video; its tools call the
# routes of this file through AssistantHost, so the Assistant can do what a button can and nothing more.
# ----------------------------------------------------------------------------
class AssistantHost:
    """The Assistant's way into the app: a request to one of these routes, made in this process."""

    def call(self, method: str, path: str, data: dict | None = None, files: dict | None = None):
        """`files` ({field: (path, file name)}): a form upload as the page sends one, `data` its other fields."""
        headers = {"X-Requested-By": "myvideogen"}
        if files:
            form = {k: str(v) for k, v in (data or {}).items()}
            form.update({k: (io.BytesIO(Path(p).read_bytes()), n) for k, (p, n) in files.items()})
            r = app.test_client().open(path, method=method, data=form, content_type="multipart/form-data",
                                       headers=headers)
        else:
            r = app.test_client().open(path, method=method, json=data, headers=headers)
        out = r.get_json(silent=True)
        if r.status_code >= 400:
            e = pl.AssistantError((out or {}).get("error") or f"{method} {path} answered {r.status_code}")
            e.status = r.status_code   # (409: a stale Editor revision, or a job running)
            raise e
        return out


ASSISTANT_HOST = AssistantHost()
ASSISTANT_TURNS: dict[str, Job] = {}   # "<slug>/<thread>" -> its latest turn
ASSISTANT_STOPS: set[str] = set()      # turns asked to stop


def assistant_scope() -> str | None:
    """The video whose threads are meant (?project=<slug>), or None for the general threads; 404 when off."""
    if pl.ASSISTANT != "on":
        abort(404, "The Assistant is off (switch it on in Settings → Assistant)")
    slug = (request.args.get("project") or "").strip() or None
    if slug:
        project_dir(slug)
    return slug


def assistant_turn(slug: str | None, tid: str) -> Job | None:
    job = ASSISTANT_TURNS.get(f"{slug or ''}/{tid}")
    return job if job and job.status in ("queued", "running") else None


def assistant_view(slug: str | None, tid: str) -> dict:
    turn = assistant_turn(slug, tid)
    view = pl.thread_view(pl.thread_load(slug, tid), turn.id if turn else None)
    view["job"] = turn.to_dict() if turn else None
    return view


def assistant_call(fn, *args, **kwargs):
    """A thread function, with its refusal as a 404 (unknown thread) or a 400."""
    try:
        return fn(*args, **kwargs)
    except pl.AssistantError as e:
        abort(404 if "Unknown thread" in str(e) else 400, str(e))


@app.get("/api/assistant/threads")
def api_assistant_threads():
    slug = assistant_scope()
    return jsonify({"project": slug, "threads": pl.thread_list(slug), "model": pl.ASSISTANT_MODEL})


@app.post("/api/assistant/threads")
def api_assistant_new_thread():
    slug = assistant_scope()
    t = pl.thread_new(slug, str((request.get_json(silent=True) or {}).get("title") or ""))
    return jsonify(assistant_view(slug, t["id"]))


@app.get("/api/assistant/threads/<tid>")
def api_assistant_thread(tid):
    slug = assistant_scope()
    return jsonify(assistant_call(assistant_view, slug, tid))


@app.patch("/api/assistant/threads/<tid>")
def api_assistant_rename(tid):
    slug = assistant_scope()
    assistant_call(pl.thread_rename, slug, tid, body().get("title"))
    return jsonify(assistant_view(slug, tid))


@app.delete("/api/assistant/threads/<tid>")
def api_assistant_delete(tid):
    slug = assistant_scope()
    assistant_call(pl.thread_path, slug, tid)
    if assistant_turn(slug, tid):
        abort(409, "The Assistant is still answering in this thread; stop it first")
    pl.thread_delete(slug, tid)
    return jsonify({"threads": pl.thread_list(slug)})


@app.post("/api/assistant/threads/<tid>/messages")
def api_assistant_message(tid):
    """The creator's message: starts a turn and answers at once with the thread and the turn's job to follow."""
    slug = assistant_scope()
    data = body()
    text = str(data.get("text") or "").strip()
    images = data.get("images") or []
    if not isinstance(images, list) or len(images) > pl.ASSIST_ATTACH_COUNT:
        raise ValueError(f"Attach at most {pl.ASSIST_ATTACH_COUNT} pictures or files to one message")
    if not text and not images:
        raise ValueError("Type a message first")
    if len(text) > pl.ASSISTANT_FILE_CHARS:   # (FR-A53)
        raise ValueError(f"That message is too long ({len(text):,} characters; {pl.ASSISTANT_FILE_CHARS:,} at most, "
                         "as Settings → Assistant allow): split it, or raise the limit there")
    assistant_call(pl.thread_load, slug, tid)
    if assistant_turn(slug, tid):
        abort(409, "The Assistant is still answering in this thread")
    attachments = [assistant_call(pl.assist_attach, slug, tid, (i if isinstance(i, dict) else {}).get("name"),
                                  (i if isinstance(i, dict) else {}).get("data")) for i in images]
    words = " ".join(text.split()[:6]) or (attachments[0]["name"] if attachments[0].get("kind") == "text" else "a picture")
    job = start_assistant_turn(slug, tid, f"Assistant: {words[:48]}{'…' if len(words) > 48 else ''}",
                               text=text, context=data.get("context"), attachments=attachments)
    return jsonify({"job": job.to_dict()})


@app.get("/api/assistant/threads/<tid>/files/<aid>")
def api_assistant_file(tid, aid):
    """A picture attached in a thread, as the creator sent it (the dock shows it in their message), or a text file
    (shown as plain text, whatever its kind)."""
    slug = assistant_scope()
    try:
        a, path = pl.attachment_file(slug, tid, aid)
    except pl.AssistantError as e:
        abort(404, str(e))
    if a.get("kind") != "text":
        return send_file(path, max_age=3600)
    resp = send_file(path, max_age=3600, mimetype="text/plain")
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@app.get("/api/assistant/notes")
def api_assistant_notes():
    """What the Assistant keeps in mind for a video (?project=) or for all of them (FR-A38)."""
    slug = assistant_scope()
    return jsonify({"project": slug, "text": pl.notes_load(slug), "max": pl.ASSIST_NOTES_MAX})


@app.put("/api/assistant/notes")
def api_assistant_notes_save():
    slug = assistant_scope()
    text = body().get("text")
    if text is not None and not isinstance(text, str):
        raise ValueError("The notes are text")
    return jsonify({"project": slug, "text": assistant_call(pl.notes_save, slug, text), "max": pl.ASSIST_NOTES_MAX})


def start_assistant_turn(slug: str | None, tid: str, label: str, **params) -> Job:
    """A turn of a thread as a job in a thread of its own, charged to the thread's video. With ASSISTANT_STREAM on,
    the job carries the answer's text so far (`live`), which the dock polls for while the turn runs."""
    job = Job(None, "assistant", label, pl.run_turn, {})
    job.charge = pl.PROJECTS_DIR / slug if slug else None
    job.live = {"text": "", "request": 0} if pl.ASSISTANT_STREAM else None
    job.params = dict(params, host=ASSISTANT_HOST, slug=slug, tid=tid, turn_id=job.id,
                      stopped=lambda: job.id in ASSISTANT_STOPS, waiting=lambda w: setattr(job, "waiting", w),
                      live=lambda text, request: setattr(job, "live", {"text": text, "request": request}))
    remember_job(job)
    ASSISTANT_TURNS[f"{slug or ''}/{tid}"] = job
    threading.Thread(target=run_job, args=(job,), daemon=True, name=f"assistant-{job.id}").start()
    return job


@app.post("/api/assistant/threads/<tid>/cards/<cid>")
def api_assistant_card(tid, cid):
    """The creator's decision on a card (FR-A24): Confirm starts the job through the button's own route (its checks,
    its refusals), then a turn waits for it and tells Claude the outcome; Not now tells Claude they declined."""
    slug = assistant_scope()
    t = assistant_call(pl.thread_load, slug, tid)
    data = body()
    decision = data.get("decision")
    if decision not in ("confirm", "decline", "steps"):
        raise ValueError("The decision must be confirm, steps or decline")
    if assistant_turn(slug, tid):
        abort(409, "The Assistant is answering in this thread: wait for it to finish, or press Stop")
    use = (t.get("pending") or {}).get("tool_use_id")
    card = (t.get("cards") or {}).get(use) if use else None
    if not card or card.get("id") != cid:
        abort(409, "That card was already decided")
    plan = card.get("kind") == "plan"
    if decision == "steps" and not plan:
        raise ValueError("Only a plan can be taken step by step")
    outcome = {"status": "declined"}
    if decision == "steps":
        outcome = {"status": "steps"}
    elif decision == "confirm" and plan:   # (the turn runs the steps in order)
        outcome = {"status": "confirmed"}
    elif decision == "confirm":
        try:
            route = card.get("route") or f"/api/projects/{card['project']}/jobs"
            r = ASSISTANT_HOST.call("POST", route, card["data"])
            if "slug" in r:   # a new video: its first job
                outcome = {"status": "confirmed", "job": r["job"], "project": r["slug"]}
            else:
                outcome = {"status": "confirmed", "job": r, "project": card["project"]}
        except pl.AssistantError as e:
            outcome = {"status": "failed", "error": str(e)}
    job = start_assistant_turn(slug, tid, f"Assistant: {card['title'][:48]}", decision=outcome,
                               context=data.get("context"))
    started = outcome.get("job")
    return jsonify({"job": job.to_dict(), "started": dict(started, project=outcome["project"]) if started else None,
                    "error": outcome.get("error"), "thread": assistant_view(slug, tid)})


@app.post("/api/assistant/threads/<tid>/pick")
def api_assistant_pick(tid):
    """A picker card's choice: one of that search's candidates, used as the Visuals tab's picker does."""
    slug = assistant_scope()
    assistant_call(pl.thread_load, slug, tid)
    data = body()
    if assistant_turn(slug, tid):
        abort(409, "The Assistant is answering in this thread: wait for it to finish, or press Stop")
    try:
        job = pl.assist_pick(ASSISTANT_HOST, slug, tid, str(data.get("tool") or ""), str(data.get("candidate") or ""))
    except pl.AssistantError as e:
        abort(409 if getattr(e, "status", 400) == 409 else 400, str(e))
    return jsonify({"started": job, "thread": assistant_view(slug, tid)})


@app.post("/api/assistant/threads/<tid>/undo")
def api_assistant_undo(tid):
    """A change card's Undo: the change reverted through the same save path, and the thread told."""
    slug = assistant_scope()
    t = assistant_call(pl.thread_load, slug, tid)
    data = body()
    project, change = str(data.get("project") or ""), str(data.get("change") or "")
    if assistant_turn(slug, tid):
        abort(409, "The Assistant is answering in this thread: wait for it to finish, or press Stop")
    if change in (t.get("undone") or []):
        abort(409, "That change was already undone")
    try:
        path = pl.change_path(project, change)
        what = pl.load_json(path)["what"] if path.exists() else ""
        out = pl.undo_change(ASSISTANT_HOST, project, change, context=data.get("context") or {})
    except pl.AssistantError as e:
        abort(409 if getattr(e, "status", 409) == 409 else 400, str(e))
    pl.mark_undone(slug, tid, change, what or change)
    return jsonify(dict(out, thread=assistant_view(slug, tid)))


@app.post("/api/assistant/threads/<tid>/suggestions")
def api_assistant_suggestion(tid):
    """The list of suggestions' Skip, Done and Reopen: the creator's mark on one of them, or on the ticked ones at
    once as `marks` (each `{label, state, note}`; all are kept, or none when one is not on the list) (FR-A47)."""
    slug = assistant_scope()
    data = body()
    marks = data["marks"] if "marks" in data else [{k: data.get(k) for k in ("label", "state", "note")}]
    assistant_call(pl.mark_suggestions, slug, tid, marks)
    return jsonify(thread=assistant_view(slug, tid))


@app.post("/api/assistant/threads/<tid>/stop")
def api_assistant_stop(tid):
    """Stop the running turn: an answer that streams where it is (what it wrote is kept), otherwise after the request
    or the tool that is running."""
    slug = assistant_scope()
    turn = assistant_turn(slug, tid)
    if turn:
        ASSISTANT_STOPS.add(turn.id)
    return jsonify({"stopping": bool(turn)})


# ----------------------------------------------------------------------------
# Routes: topic queue
# ----------------------------------------------------------------------------
def read_queue() -> tuple[list[str], list[str]]:
    if not TOPICS_PATH.exists():
        return [], []
    comments, topics = [], []
    for line in TOPICS_PATH.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.startswith("#"):
            comments.append(line)
        elif s:
            topics.append(s)
    return comments, topics


def write_queue(comments: list[str], topics: list[str]) -> None:
    TOPICS_PATH.write_text("\n".join(comments + topics) + "\n", encoding="utf-8")


def read_log(path: Path, limit: int = 50) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            out.append({"date": parts[0], "topic": parts[1], "note": parts[2] if len(parts) > 2 else ""})
    return out[-limit:][::-1]


@app.get("/api/queue")
def api_queue():
    _, topics = read_queue()
    return jsonify({"topics": topics,
                    "done": read_log(TOPICS_PATH.with_name(f"{TOPICS_PATH.stem}_done.txt")),
                    "failed": read_log(TOPICS_PATH.with_name(f"{TOPICS_PATH.stem}_failed.txt")),
                    "existing": {t: pl.slugify(t) for t in topics if (pl.PROJECTS_DIR / pl.slugify(t)).exists()}})


@app.put("/api/queue")
def api_save_queue():
    topics = body().get("topics")
    if not isinstance(topics, list) or not all(isinstance(t, str) for t in topics):
        raise ValueError("Topics must be a list of text")
    comments, _ = read_queue()
    clean = []
    for t in topics:
        t = " ".join(t.split())
        if t and not t.startswith("#") and t not in clean:
            clean.append(t)
    write_queue(comments, clean)
    return api_queue()


@app.post("/api/queue/ideas")
def api_topic_ideas():
    """Claude suggests new topics from the channel's description, its videos' performance and the queue."""
    if not os.getenv("ANTHROPIC_API_KEY"):
        abort(409, "ANTHROPIC_API_KEY is not set")
    data = body()
    channel = pl.get_channel(channel_id(data))
    default = pl.load_channels()["default"]
    videos = []
    for v in list_projects():
        if (v.get("channel") or {}).get("id", default) != channel["id"]:
            continue
        videos.append({"title": v["title"], "stats": (v.get("stats") or {}).get("video")})
    videos.sort(key=lambda v: -((v["stats"] or {}).get("views") or 0))
    _, queued = read_queue()
    ideas = pl.suggest_topics(channel, videos[:40], queued, min(max(int(data.get("count") or 10), 1), 20))
    return jsonify({"ideas": ideas, "channel": channel["name"]})


@app.post("/api/queue/requeue")
def api_requeue():
    topic = str(body().get("topic", "")).strip()
    failed = TOPICS_PATH.with_name(f"{TOPICS_PATH.stem}_failed.txt")
    if failed.exists():
        lines = [l for l in failed.read_text(encoding="utf-8").splitlines()
                 if not (len(l.split("\t")) > 1 and l.split("\t")[1] == topic)]
        failed.write_text("".join(l + "\n" for l in lines), encoding="utf-8")
    comments, topics = read_queue()
    if topic and topic not in topics:
        write_queue(comments, topics + [topic])
    return api_queue()


# ----------------------------------------------------------------------------
# Routes: settings and status
# ----------------------------------------------------------------------------
SETTINGS = {   # .env name -> kind; only sound, voice, video and visual settings are editable here, never keys
    "MUSIC_PATH": "path", "MUSIC_VOLUME": "float", "MUSIC_DUCKING": "bool", "VOICE_TONE": "choice",
    "VOICE_STABILITY": "float", "VOICE_SIMILARITY": "float", "VOICE_STYLE": "float",
    "VOICE_SPEAKER_BOOST": "bool", "VOICE_SPEED": "float", "VOICE_PAUSE": "float", "CLAUDE_VOICE_PAUSES": "bool", "VOICE_PACE_LIMIT": "float",
    "CROSSFADE": "float", "TRANSITION": "choice",
    "SCENE_PAUSE": "float", "END_PAUSE": "float",
    "SHOT_SECONDS": "float", "OUTPUT_SIZE": "choice",
    "AUTO_CHAPTERS": "bool", "CAPTION_LANGUAGES": "languages", "CALLOUTS": "bool",
    "VISUAL_PROVIDERS": "providers", "ALLOW_SHARE_ALIKE": "bool", "KEEP_UPLOADS": "bool", "AUTO_PICK": "choice",
    "AI_VISUALS": "choice", "AI_IMAGE_MODEL": "text", "AI_VIDEO_MODEL": "text", "AI_IMAGE_COST": "float",
    "AI_IMAGE_SIZE": "choice",
    "AI_VIDEO_COST": "float", "AI_ANIMATE_MODEL": "text", "AI_ANIMATE_COST": "float", "CLAUDE_IMAGE_PROMPTS": "bool",
    "CLAUDE_MOTION_CHECK": "bool",
    "AI_REMOVE_BG_MODEL": "text", "AI_REMOVE_BG_COST": "float", "AI_TAKES": "float",
    "AI_MODEL3D_MODEL": "text", "AI_MODEL3D_COST": "float",
    "CLAUDE_DIRECTION": "bool", "AUTO_AI_IMAGES": "float", "AUTO_AI_CLIPS": "float", "AUTO_APPLY_FIXES": "bool",
    "ELEVENLABS_COST_PER_1K": "float", "ELEVENLABS_STT_COST_PER_HOUR": "float", "EDITOR_REVISIONS": "float", "EDITOR_PROXY_HEIGHT": "float",
    "MINIMAX_MODEL": "text", "MINIMAX_COST_PER_1K": "float", "KOKORO_COST_PER_1K": "float", "VOICE_TIMINGS": "choice",
    "KOKORO_ENGINE": "choice", "KOKORO_LOCAL_DIR": "folder",
    "FAL_STT_MODEL": "text", "FAL_STT_COST_PER_MIN": "float",
    "DRAWING_MODEL": "text", "DRAWING_STYLE": "text", "DRAWING_SECONDS": "float",
    "DRAW_COLOURS": "text", "DRAW_STEADY": "bool", "DRAW_STARTER_POSES": "bool",
    "CHART_ANIMATE": "bool", "CHART_SECONDS": "float", "CHART_THEME": "choice",
    "DESCRIPTION_CLOSING": "text", "DESCRIPTION_HASHTAGS": "float",
    "EDITOR_CHUNK_SECONDS": "float", "EDITOR_DUCK_DB": "float", "CHARACTER_SIZE": "float", "KIDS_VOICE": "voice", "KIDS_VOICE_SPEED": "float", "CHARACTER_VOICES": "voices",
    "AI_STYLE_CARTOON": "text", "AI_STYLE_ANIME": "text", "AI_STYLE_REALISTIC": "text", "AI_CHARACTER_PROMPT": "text",
    "LIBRARY_DIR": "folder", "INSTAGRAM_API": "choice", "INSTAGRAM_UPLOAD": "choice", "INSTAGRAM_API_VERSION": "text",
    "ASSISTANT": "choice", "ASSISTANT_MODEL": "text", "ASSISTANT_EFFORT": "choice", "ASSISTANT_MAX_STEPS": "float", "ASSISTANT_MAX_CHIPS": "float", "ASSISTANT_FILE_CHARS": "float",
    "ASSISTANT_FRAMES": "bool", "ASSISTANT_LOOK": "bool", "ASSISTANT_CACHE_HOUR": "bool", "ASSISTANT_CHIPS": "bool", "ASSISTANT_SUGGESTIONS": "bool", "ASSISTANT_SUGGESTIONS_AUTO": "bool", "ASSISTANT_FALLBACK": "bool",
    "ASSISTANT_STREAM": "bool",
    "ASSISTANT_DIR": "folder",
    "SCENES_3D": "bool", "BLENDER_PATH": "program", "SCENE3D_SAMPLES": "float", "SCENE3D_STEP": "float",
    "SCENE3D_STALL": "float", "SCENE3D_CARD_MINUTES": "float", "SCENE3D_LEVEL": "choice", "SCENE3D_FINISH": "choice",
}
FOLDER_DEFAULTS = {"LIBRARY_DIR": "library", "ASSISTANT_DIR": "assistant", "KOKORO_LOCAL_DIR": "models/kokoro"}


def providers_status() -> list[dict]:
    """Every visual provider: on or off (in the configured order, then the ones that are off) and its key."""
    labels = {"stock_video": "stock video", "stock_photo": "stock photos", "archive": "archive & museums",
              "cartoon": "cartoons & animation",
              "nasa": "NASA images"}
    order = [p for p in pl.VISUAL_PROVIDERS if p in pl.PROVIDERS] + [p for p in pl.PROVIDERS if p not in pl.VISUAL_PROVIDERS]
    return [{"id": pid, "name": pl.PROVIDERS[pid]["name"], "about": pl.PROVIDERS[pid]["about"],
             "kinds": [labels[k] for k in pl.PROVIDERS[pid]["kinds"]], "key": pl.PROVIDERS[pid]["key"],
             "key_set": not pl.PROVIDERS[pid]["key"] or bool(getattr(pl, pl.PROVIDERS[pid]["key"], "")),
             "enabled": pid in pl.VISUAL_PROVIDERS, "ready": pl.provider_ready(pid)} for pid in order]


def current_settings() -> dict:
    music = ""
    if pl.MUSIC_PATH:
        try:
            music = pl.MUSIC_PATH.relative_to(pl.SCRIPT_DIR).as_posix()
        except ValueError:
            music = str(pl.MUSIC_PATH)
    return {"MUSIC_PATH": music, "MUSIC_VOLUME": pl.MUSIC_VOLUME, "MUSIC_DUCKING": pl.MUSIC_DUCKING,
            "VOICE_TONE": pl.VOICE_TONE, "VOICE_STABILITY": pl.VOICE_STABILITY,
            "VOICE_SIMILARITY": pl.VOICE_SIMILARITY, "VOICE_STYLE": pl.VOICE_STYLE,
            "VOICE_SPEAKER_BOOST": pl.VOICE_SPEAKER_BOOST, "VOICE_SPEED": pl.VOICE_SPEED,
            "VOICE_PAUSE": pl.VOICE_PAUSE, "CLAUDE_VOICE_PAUSES": pl.CLAUDE_VOICE_PAUSES,
            "VOICE_PACE_LIMIT": pl.VOICE_PACE_LIMIT,
            "CROSSFADE": pl.CROSSFADE, "TRANSITION": pl.TRANSITION, "SCENE_PAUSE": pl.SCENE_PAUSE, "END_PAUSE": pl.END_PAUSE,
            "SHOT_SECONDS": pl.SHOT_SECONDS, "OUTPUT_SIZE": pl.OUTPUT_SIZE, "AUTO_CHAPTERS": pl.AUTO_CHAPTERS,
            "CAPTION_LANGUAGES": pl.CAPTION_LANGUAGES, "CALLOUTS": pl.CALLOUTS,
            "VISUAL_PROVIDERS": pl.VISUAL_PROVIDERS,
            "ALLOW_SHARE_ALIKE": pl.ALLOW_SHARE_ALIKE, "KEEP_UPLOADS": pl.KEEP_UPLOADS, "AUTO_PICK": pl.AUTO_PICK,
            "AI_VISUALS": pl.AI_VISUALS, "AI_IMAGE_SIZE": pl.AI_IMAGE_SIZE,
            "AI_IMAGE_MODEL": pl.AI_IMAGE_MODEL, "AI_VIDEO_MODEL": pl.AI_VIDEO_MODEL,
            "AI_IMAGE_COST": pl.AI_IMAGE_COST, "AI_VIDEO_COST": pl.AI_VIDEO_COST,
            "AI_ANIMATE_MODEL": pl.AI_ANIMATE_MODEL, "AI_ANIMATE_COST": pl.AI_ANIMATE_COST,
            "AI_REMOVE_BG_MODEL": pl.AI_REMOVE_BG_MODEL, "AI_REMOVE_BG_COST": pl.AI_REMOVE_BG_COST, "AI_TAKES": pl.AI_TAKES,
            "AI_MODEL3D_MODEL": pl.AI_MODEL3D_MODEL, "AI_MODEL3D_COST": pl.AI_MODEL3D_COST,
            "CLAUDE_IMAGE_PROMPTS": pl.CLAUDE_IMAGE_PROMPTS, "CLAUDE_MOTION_CHECK": pl.CLAUDE_MOTION_CHECK,
            "CLAUDE_DIRECTION": pl.CLAUDE_DIRECTION,
            "AUTO_AI_IMAGES": pl.AUTO_AI_IMAGES, "AUTO_AI_CLIPS": pl.AUTO_AI_CLIPS, "AUTO_APPLY_FIXES": pl.AUTO_APPLY_FIXES,
            "ELEVENLABS_COST_PER_1K": pl.ELEVENLABS_COST_PER_1K, "ELEVENLABS_STT_COST_PER_HOUR": pl.ELEVENLABS_STT_COST_PER_HOUR,
            "ELEVENLABS_MODEL": pl.ELEVENLABS_MODEL, "ELEVENLABS_STT_MODEL": pl.ELEVENLABS_STT_MODEL,
            "MINIMAX_MODEL": pl.MINIMAX_MODEL, "MINIMAX_COST_PER_1K": pl.MINIMAX_COST_PER_1K,
            "KOKORO_COST_PER_1K": pl.KOKORO_COST_PER_1K, "VOICE_TIMINGS": pl.VOICE_TIMINGS,
            "KOKORO_ENGINE": pl.KOKORO_ENGINE, "KOKORO_LOCAL_DIR": rel_to_app(Path(pl.KOKORO_LOCAL_DIR)),
            "FAL_STT_MODEL": pl.FAL_STT_MODEL, "FAL_STT_COST_PER_MIN": pl.FAL_STT_COST_PER_MIN,
            "EDITOR_REVISIONS": pl.EDITOR_REVISIONS, "EDITOR_PROXY_HEIGHT": pl.EDITOR_PROXY_HEIGHT,
            "EDITOR_CHUNK_SECONDS": pl.EDITOR_CHUNK_SECONDS, "EDITOR_DUCK_DB": pl.EDITOR_DUCK_DB,
            "CHARACTER_SIZE": pl.CHARACTER_SIZE, "KIDS_VOICE": pl.KIDS_VOICE, "KIDS_VOICE_SPEED": pl.KIDS_VOICE_SPEED,
            "DRAWING_MODEL": pl.DRAWING_MODEL, "DRAWING_STYLE": pl.DRAWING_STYLE, "DRAWING_SECONDS": pl.DRAWING_SECONDS,
            "DRAW_COLOURS": pl.DRAW_COLOURS, "DRAW_STEADY": pl.DRAW_STEADY, "DRAW_STARTER_POSES": pl.DRAW_STARTER_POSES,
            "CHART_ANIMATE": pl.CHART_ANIMATE, "CHART_SECONDS": pl.CHART_SECONDS, "CHART_THEME": pl.CHART_THEME,
            "DESCRIPTION_CLOSING": pl.DESCRIPTION_CLOSING, "DESCRIPTION_HASHTAGS": pl.DESCRIPTION_HASHTAGS,
            "CHARACTER_VOICES": pl.CHARACTER_VOICES,
            "AI_STYLE_CARTOON": pl.AI_STYLE_CARTOON,
            "AI_STYLE_ANIME": pl.AI_STYLE_ANIME, "AI_STYLE_REALISTIC": pl.AI_STYLE_REALISTIC,
            "AI_CHARACTER_PROMPT": pl.AI_CHARACTER_PROMPT,
            "LIBRARY_DIR": rel_to_app(Path(pl.LIBRARY_DIR)), "INSTAGRAM_API": pl.INSTAGRAM_API,
            "INSTAGRAM_UPLOAD": pl.INSTAGRAM_UPLOAD, "INSTAGRAM_API_VERSION": pl.INSTAGRAM_API_VERSION,
            "ASSISTANT": pl.ASSISTANT, "ASSISTANT_MODEL": pl.ASSISTANT_MODEL, "ASSISTANT_EFFORT": pl.ASSISTANT_EFFORT,
            "ASSISTANT_MAX_STEPS": pl.ASSISTANT_MAX_STEPS, "ASSISTANT_MAX_CHIPS": pl.ASSISTANT_MAX_CHIPS,
            "ASSISTANT_FILE_CHARS": pl.ASSISTANT_FILE_CHARS,
            "ASSISTANT_FRAMES": pl.ASSISTANT_FRAMES,
            "ASSISTANT_CHIPS": pl.ASSISTANT_CHIPS, "ASSISTANT_SUGGESTIONS": pl.ASSISTANT_SUGGESTIONS,
            "ASSISTANT_SUGGESTIONS_AUTO": pl.ASSISTANT_SUGGESTIONS_AUTO,
            "ASSISTANT_LOOK": pl.ASSISTANT_LOOK, "ASSISTANT_CACHE_HOUR": pl.ASSISTANT_CACHE_HOUR,
            "ASSISTANT_FALLBACK": pl.ASSISTANT_FALLBACK,
            "ASSISTANT_STREAM": pl.ASSISTANT_STREAM, "ASSISTANT_DIR": rel_to_app(Path(pl.ASSISTANT_DIR)),
            "SCENES_3D": pl.SCENES_3D, "BLENDER_PATH": pl.BLENDER_PATH, "SCENE3D_SAMPLES": pl.SCENE3D_SAMPLES,
            "SCENE3D_STEP": pl.SCENE3D_STEP, "SCENE3D_STALL": pl.SCENE3D_STALL,
            "SCENE3D_CARD_MINUTES": pl.SCENE3D_CARD_MINUTES,
            "SCENE3D_LEVEL": pl.SCENE3D_LEVEL, "SCENE3D_FINISH": pl.SCENE3D_FINISH}


def env_value(value: str) -> str:
    """A value as .env keeps it. One that would be read back differently goes in double quotes: text with a " #" in
    it (the rest would be taken for a comment: a closing line with a hashtag, TASK-110), or one that starts with a
    quote or a #."""
    if re.search(r"\s#", value) or value[:1] in ("\"", "'", "#"):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return value


def write_env(updates: dict[str, str]) -> None:
    lines = ENV_PATH.read_text(encoding="utf-8").splitlines() if ENV_PATH.exists() else []
    remaining = {key: env_value(value) for key, value in updates.items()}
    for k, line in enumerate(lines):
        m = re.match(r"^([A-Z0-9_]+)=", line)
        if m and m.group(1) in remaining:
            lines[k] = f"{m.group(1)}={remaining.pop(m.group(1))}"
    if remaining:
        lines += ["", "# Set from the web UI"] + [f"{key}={value}" for key, value in remaining.items()]
    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def rel_to_app(path: Path) -> str:
    try:
        return path.relative_to(pl.SCRIPT_DIR).as_posix()
    except ValueError:
        return str(path)


def music_info() -> dict:
    """The music library: its folder, its tracks and how many videos use each."""
    tracks = pl.music_tracks()
    used: dict[str, int] = {}
    if pl.PROJECTS_DIR.exists():
        for d in pl.PROJECTS_DIR.iterdir():
            choice = pl.load_meta(d).get("music") if d.is_dir() else None
            if choice:
                used[choice] = used.get(choice, 0) + 1
    lib = pl.music_library()
    return {"library": rel_to_app(lib), "default": pl.describe_default_music(),
            "tracks": [{"name": t.name, "path": rel_to_app(t), "url": f"/music/{t.name}", "videos": used.get(t.name, 0)}
                       for t in tracks]}


@app.get("/api/music")
def api_music():
    return jsonify(music_info())


@app.post("/api/music")
def api_add_music():
    f = request.files.get("file")
    if not f or not f.filename:
        raise ValueError("Choose an audio file")
    name = re.sub(r"[^A-Za-z0-9._ -]+", "", Path(f.filename).name).strip(" .") or "track"
    if Path(name).suffix.lower() not in AUDIO_EXTS:
        raise ValueError("Use an MP3, WAV, M4A, AAC, OGG or FLAC file")
    lib = pl.music_library()
    lib.mkdir(parents=True, exist_ok=True)
    dest = lib / name
    if dest.exists():
        abort(409, f"{name} is already in the music folder")
    tmp = lib / f".upload-{uuid.uuid4().hex}{dest.suffix}"
    f.save(tmp)
    try:
        if pl.media_duration(tmp) <= 0:
            raise ValueError
    except (RuntimeError, ValueError):
        tmp.unlink(missing_ok=True)
        abort(400, "Could not read that file as audio")
    tmp.replace(dest)
    return jsonify(music_info())


@app.get("/music/<name>")
def music_file(name):
    track = next((t for t in pl.music_tracks() if t.name == name), None)
    if not track:
        abort(404)
    return send_file(track, max_age=0, conditional=True)


_usage_cache: dict = {"at": 0.0, "data": None}


@app.get("/api/elevenlabs")
def api_elevenlabs():
    """Characters used and left on the ElevenLabs plan (cached for a minute)."""
    if request.args.get("refresh") or time.time() - _usage_cache["at"] > 60 or _usage_cache["data"] is None:
        _usage_cache.update(at=time.time(), data=pl.elevenlabs_usage())
    return jsonify(_usage_cache["data"])


_channel_cache: dict = {"at": 0.0, "token": None, "data": None}


@app.get("/api/youtube/channel")
def api_youtube_channel():
    """Which YouTube channel uploads go to, so the creator can confirm it before uploading.
    Cached for 5 minutes, or until the saved sign-in changes; ?refresh=1 asks YouTube again."""
    if not pl.YT_TOKEN.exists():
        if not pl.YT_CLIENT_SECRETS.exists():
            return jsonify({"status": "missing",
                            "message": "client_secret.json is missing, so uploading is not set up (see the README)."})
        return jsonify({"status": "signed_out",
                        "message": "Sign in to YouTube once from a terminal with: .venv/bin/python pipeline.py --login"})
    fresh = time.time() - _channel_cache["at"] < 300 and _channel_cache["token"] == file_version(pl.YT_TOKEN)
    if request.args.get("refresh") or not fresh or _channel_cache["data"] is None:
        try:
            data = dict(pl.youtube_channel(), status="ok")
        except Exception as e:   # an expired sign-in, no channel on the account, or no connection
            message = str(e) or type(e).__name__
            data = {"status": "expired" if "--login" in message else "error", "message": message[:300]}
        _channel_cache.update(at=time.time(), token=file_version(pl.YT_TOKEN), data=data)
    return jsonify(_channel_cache["data"])


_account_cache: dict = {"at": 0.0, "key": None, "data": None}


def _ig_key() -> tuple:
    return (pl.INSTAGRAM_API, pl.INSTAGRAM_USER_ID, pl.INSTAGRAM_ACCESS_TOKEN)


@app.get("/api/instagram/account")
def api_instagram_account():
    """Which Instagram account the token belongs to and whether it may publish (its posting quota answers only
    with that permission): the eligibility check for direct Reels posting, made on the Settings page and before a
    post. Cached for 5 minutes, or until the token or the account changes; ?refresh=1 asks Meta again."""
    if not pl.ig_enabled():
        return jsonify({"status": "missing", "message": pl.IG_NOT_SET_UP})
    fresh = time.time() - _account_cache["at"] < 300 and _account_cache["key"] == _ig_key()
    if request.args.get("refresh") or not fresh or _account_cache["data"] is None:
        try:
            data = dict(pl.ig_account(), status="ok")
        except Exception as e:   # an invalid or expired token, a missing permission, or no connection
            message = str(e) or type(e).__name__
            low = message.lower()
            invalid = "code 190" in low or "access token" in low or "oauth" in low
            if invalid:
                message += (" Generate a new long-lived token in the Meta app dashboard (they last 60 days), put it in "
                            ".env as INSTAGRAM_ACCESS_TOKEN and restart the web interface.")
            data = {"status": "invalid" if invalid else "error", "message": message[:500]}
        _account_cache.update(at=time.time(), key=_ig_key(), data=data)
    return jsonify(_account_cache["data"])


@app.post("/api/stats/refresh")
def api_refresh_stats():
    running = next((j for j in all_jobs() if j.action == "stats" and j.status in ("queued", "running")), None)
    job = running or enqueue(None, "stats", "Refresh YouTube statistics", job_stats)
    return jsonify(job.to_dict())


@app.get("/api/status")
def api_status():
    try:
        ffmpeg = pl.run(["ffmpeg", "-version"]).splitlines()[0]
    except (RuntimeError, OSError):
        ffmpeg = ""
    music = music_info()
    music_files = [t["path"] for t in music["tracks"]]
    return jsonify({
        "keys": {"anthropic": bool(os.getenv("ANTHROPIC_API_KEY")), "elevenlabs": bool(pl.ELEVENLABS_API_KEY),
                 "voice_id": bool(pl.ELEVENLABS_VOICE_ID), "pexels": bool(pl.PEXELS_API_KEY),
                 "pixabay": bool(pl.PIXABAY_API_KEY), "fal": bool(pl.FAL_KEY),
                 "youtube_client": pl.YT_CLIENT_SECRETS.exists(),
                 "youtube_login": pl.YT_TOKEN.exists(), "instagram": pl.ig_enabled()},
        "models": {"writer": pl.ANTHROPIC_MODEL, "factcheck": pl.FACTCHECK_MODEL, "voice": pl.ELEVENLABS_MODEL},
        "ffmpeg": ffmpeg, "xfade": pl.ffmpeg_has_filter("xfade"),
        "settings": current_settings(), "music_files": music_files, "music_library": music["library"],
        "voice_tones": list(pl.VOICE_TONES), "max_shots": pl.MAX_SHOTS,
        "transitions": [[k, label] for k, label in pl.TRANSITIONS.items()],
        "problems": pl.settings_problems(), "projects_dir": str(pl.PROJECTS_DIR),
        "stock_providers": pl.stock_providers(), "providers": providers_status(),
        "channels": {"default": (ch := pl.load_channels())["default"],
                     "list": [{"id": c["id"], "name": c["name"], "minutes": c["minutes"], "age": pl.video_age({}, c)}
                              for c in ch["channels"]]},
        "languages": pl.LANGUAGES, "ages": list(pl.AGES.items()),   # (in order)
        "voice_providers": [[k, pl.provider_label(k)] for k in pl.VOICE_PROVIDERS],   # (Kokoro says where it is read)
        "assistant": {"on": pl.ASSISTANT == "on", "model": pl.ASSISTANT_MODEL, "chips": pl.ASSISTANT_CHIPS},
        # (what one AI picture for a scene costs at the video's size, and the larger size it is asked for, in words,
        # where the model has one: TASK-146)
        "ai_image": {"price": pl.ai_image_price(pl.ai_scene_size()), "size": pl.ai_image_asked(pl.AI_IMAGE_MODEL, pl.ai_scene_size()),
                     "usual": pl.AI_IMAGE_COST,
                     # (what "as large as the video" asks for and costs, whichever is chosen: TASK-150)
                     "larger": {"price": pl.ai_image_price((pl.W, pl.H)),
                                "size": pl.ai_image_asked(pl.AI_IMAGE_MODEL, (pl.W, pl.H))}},
        # (what Settings → Video offers as a scripted video's size, from the one table of sizes: TASK-145)
        "output_sizes": [{"id": k, "label": pl.SIZE_LEVELS[k][0], "width": pl.level_size(k)[0], "height": pl.level_size(k)[1]}
                         for k in pl.SIZE_LEVELS],
        "scenes3d": pl.blender_status(),   # (Blender is asked for its version once, then when its file changes)
        # (what Settings → 3D scenes offers: the soft look's finishes by name, and a High final's passes)
        "scene3d_choices": {"finishes": [[k, pl.FINISH_NAMES[k]] for k in pl.FINISHES], "high": pl.HIGH_SAMPLES, "base": pl.PASS_BASE},
    })


@app.get("/api/scenes3d/blender")
def api_blender():
    """Whether Blender is found and new enough for 3D scenes, and what to do when not; ?refresh=1 asks it again."""
    return jsonify(pl.blender_status(refresh=bool(request.args.get("refresh"))))


@app.put("/api/settings")
def api_save_settings():
    data = body()
    updates = {}
    shown = current_settings()
    for key, value in data.items():
        kind = SETTINGS.get(key)
        if kind is None:
            if key in shown and value == shown[key]:
                continue   # shown on the page but set in .env (the voice models): the page sends it back as it came
            raise ValueError(f"{key} cannot be changed here: set it in .env")
        if kind == "bool":
            updates[key] = "true" if value else "false"
        elif kind == "float":
            try:
                updates[key] = f"{float(value):g}"
            except (TypeError, ValueError):
                raise ValueError(f"{key} must be a number")
        elif kind == "choice":
            updates[key] = str(value).strip().lower()
            if key == "TRANSITION" and updates[key] not in pl.TRANSITIONS:
                raise ValueError(f"Unknown transition: {updates[key]}")
            if key == "VOICE_TIMINGS" and updates[key] not in ("exact", "even"):
                raise ValueError("VOICE_TIMINGS is exact or even")
            if key == "CHART_THEME" and updates[key] not in pl.CHART_THEMES:
                raise ValueError("CHART_THEME is dark or light")
            if key == "AI_IMAGE_SIZE" and updates[key] not in pl.AI_IMAGE_SIZES:
                raise ValueError("AI_IMAGE_SIZE is video (as large as the video) or usual (the model's usual size)")
            if key == "KOKORO_ENGINE" and updates[key] not in ("fal", "local"):
                raise ValueError("KOKORO_ENGINE is fal (through fal.ai) or local (on this computer)")
            if key == "OUTPUT_SIZE":   # ("4k" is kept as 2160p, the name the table has)
                if not pl.size_level(updates[key]):
                    raise ValueError("OUTPUT_SIZE is 1080p, 1440p or 4k")
                updates[key] = pl.size_level(updates[key])
            if key == "SCENE3D_LEVEL" and updates[key] not in pl.LEVELS:
                raise ValueError("SCENE3D_LEVEL is standard or high")
            if key == "SCENE3D_FINISH" and updates[key] not in pl.FINISHES:
                raise ValueError(f"SCENE3D_FINISH is one of {', '.join(pl.FINISHES)}")
        elif kind == "text":
            updates[key] = " ".join(str(value or "").split())[:200]
        elif kind == "voice":   # a voice as the pickers keep one, or "" for none
            updates[key] = pl.clean_voice(value)
        elif kind == "voices":
            if not isinstance(value, list) or len(value) > 30:
                raise ValueError(f"{key} is a list of up to 30 voices")
            updates[key] = ",".join(dict.fromkeys(v for v in (pl.clean_voice(x) for x in value) if v))
        elif kind == "languages":
            if not isinstance(value, list) or not all(v in pl.LANGUAGES for v in value):
                raise ValueError("Unknown caption language")
            updates[key] = ",".join(dict.fromkeys(value))
        elif kind == "providers":
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise ValueError(f"{key} must be a list of provider names")
            names = list(dict.fromkeys(v.strip().lower() for v in value if v.strip()))
            unknown = [v for v in names if v not in pl.PROVIDERS]
            if unknown:
                raise ValueError(f"Unknown visual provider(s): {', '.join(unknown)}")
            updates[key] = ",".join(names) or "none"
        elif kind == "program":   # a program anywhere on this computer, or empty to look for it in the usual places
            updates[key] = str(value or "").strip()
            # (only a newly typed path is checked: one that .env already holds must not refuse every other save)
            if updates[key] and updates[key] != shown.get(key) and not pl.blender_program(updates[key]):
                raise ValueError(f"{key}: {updates[key]} is not a program on this computer (give Blender's program, "
                                 "or Blender.app on a Mac)")
        elif kind == "folder":   # a folder inside the MyVideoGen folder, made when it is missing (empty = the default)
            value = str(value or "").strip().replace("\\", "/").rstrip("/") or FOLDER_DEFAULTS[key]
            if value != current_settings().get(key):   # what .env holds (perhaps a folder elsewhere) may stay
                path = (pl.SCRIPT_DIR / value).resolve()
                if Path(value).is_absolute() or pl.SCRIPT_DIR.resolve() not in path.parents \
                        or (path.exists() and not path.is_dir()):
                    raise ValueError(f"{value} is not a folder inside the MyVideoGen folder "
                                     f"(for a folder elsewhere, set {key} in .env)")
                path.mkdir(parents=True, exist_ok=True)
            updates[key] = value
        else:   # path: a file or folder inside the MyVideoGen folder, or empty for none
            value = str(value or "").strip().rstrip("/")
            if value:
                path = (pl.SCRIPT_DIR / value).resolve()
                if pl.SCRIPT_DIR.resolve() not in path.parents or not path.exists():
                    raise ValueError(f"{value} is not a file or folder in the MyVideoGen folder")
            updates[key] = value
    saved = {k: os.environ.get(k) for k in updates}
    os.environ.update(updates)
    pl.configure()
    problems = pl.settings_problems()
    if problems:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        pl.configure()
        raise ValueError("; ".join(problems))
    write_env(updates)
    return api_status()


def main() -> None:
    global TOPICS_PATH
    parser = argparse.ArgumentParser(description="MyVideoGen web interface")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--topics-file", type=Path, default=TOPICS_PATH, help="Topic queue file (default topics.txt)")
    args = parser.parse_args()
    TOPICS_PATH = args.topics_file.resolve()
    pl.PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=worker, daemon=True, name="jobs").start()
    threading.Thread(target=worker, args=(RENDER_QUEUE,), daemon=True, name="renders").start()
    for problem in pl.settings_problems():
        print(f"Setting problem: {problem}")
    print(f"MyVideoGen web UI: http://localhost:{args.port}  (Ctrl+C to stop)")
    app.run(host="127.0.0.1", port=args.port, threaded=True, debug=False)


if __name__ == "__main__":
    main()
