"""The Assistant (docs/ASSISTANT_PRD.md): a chat about the creator's videos that works with the app's own functions.

A thread is a JSON file holding the messages exactly as the Claude API saw them: every response's content is stored
unchanged (thinking and fallback blocks included) and sent back unchanged, since the model ties its thinking to the
conversation that produced it. Beside the messages, a record per turn says what it cost and how it ended; the dock's
view (texts, tool lines, notices, costs) is derived from both, never stored separately. A project's threads live in
its folder (assistant/), the general ones in ASSISTANT_DIR.

The loop (run_turn) runs inside the web interface. Every tool acts through the web interface's own routes
(`host.call`), so the Assistant can do exactly what a button can, with the same checks, and nothing more.
"""

from __future__ import annotations

import json
import re
import threading
import uuid
from datetime import datetime
from pathlib import Path

from . import config, common, claude

ASSIST_FALLBACK_BETA = "server-side-fallback-2026-07-01"
ASSIST_COMPACT_BETA = "compact-2026-01-12"
ASSIST_COMPACT_AT = 120_000   # prompt tokens of a thread's last request past which the next one asks for compaction
ASSIST_MAX_TOKENS = 16000
ASSIST_RESULT_CHARS = 60_000   # a tool result longer than this is cut (the model is told so)
ASSIST_THREAD_ID = re.compile(r"^t[0-9a-f]{12}$")
ASSIST_NOTE = "<app-note>"     # a text block the app added to a user message (hidden in the dock)
ASSIST_TABS = ("script", "visuals", "video", "short", "editor", "log")
ASSIST_SYSTEM = """You are the Assistant inside MyVideoGen, a local app in which one creator makes faceless YouTube \
videos (science, Earth, space) and short animations. You talk with that creator about their videos and do things \
in the app for them with the tools you are given. The tools are the app's own functions, with the same checks as its \
buttons; you have nothing else (no files, no shell, no web).

How the app works. A video is a project with a script of scenes. Each scene has narration (voiced by ElevenLabs), \
a visual (stock footage, NASA or archive pictures, an AI image or clip from fal.ai, or a chart), and settings such as \
its shots, transition, pause after it and music. The steps are: the script (written by Claude and fact-checked, or \
pasted by the creator) -> the creator's review -> voiceover -> visuals -> render -> upload to YouTube; a Short, \
translations and a dubbed version are optional. The Editor is a timeline editor (tracks of clips, characters, \
titles, captions, narration and music) for a video's edit and for animations; it exports and publishes on its own.

Rules:
- Scenes are numbered from 1, as the creator sees them. When it helps, name a scene with its number and first words.
- Answer from what the tools return now, never from memory of earlier in the thread: read again when the project \
may have changed. Say in a few words what you read ("From the brief: ...").
- Never say that something was done unless a tool result says so.
- You never change Settings. Asked about a setting or to change one, read settings_values, say what it does and \
its value now, and link its section, e.g. [Settings → Sound](#/settings/sound).
- To check a video for problems, call health_check: its findings are the app's own checks. Report them as given, \
then add your judgement.
- Paid work (Claude writing, ElevenLabs narration, fal.ai pictures and clips) and publishing are started only by \
the creator, never on your own.
- Keep answers short and concrete: a few sentences or a short list. Markdown: paragraphs, lists, **bold**, `code`, \
and links to the app's pages written as [label](#/p/<slug>/<tab>).
- The app's pages: #/ (the Videos page), #/queue (the topic queue), #/settings (a section: #/settings/<section>), \
and a video's tabs \
#/p/<slug>/script, visuals, video, short, editor and log. open_page takes the creator there.
- Questions unrelated to the creator's videos get a brief answer and a pointer back to the work.
- After each of the creator's messages, a system note says which page they are looking at and the time; "this \
video", "this scene" and "here" refer to it.
- When this thread belongs to a video, the tools' `project` argument may be left empty for that video."""

_assist_locks: dict[str, threading.Lock] = {}
_assist_locks_guard = threading.Lock()
_assist_unsupported: set[tuple[str, str]] = set()   # (model, optional part of a request) the API refused
ASSIST_TOOLS: dict[str, "AssistTool"] = {}


class AssistantError(Exception):
    """Something the creator or Claude should read: a refused tool call, an unknown thread, a failed request."""


# ----------------------------------------------------------------------------
# Threads
# ----------------------------------------------------------------------------
def assist_folder(slug: str | None) -> Path:
    """Where the threads of a project (or the general ones, for None) are kept."""
    return config.PROJECTS_DIR / slug / "assistant" if slug else Path(config.ASSISTANT_DIR)


def thread_path(slug: str | None, tid: str) -> Path:
    if not ASSIST_THREAD_ID.match(str(tid)):
        raise AssistantError("Unknown thread")
    return assist_folder(slug) / f"{tid}.json"


def _thread_lock(path: Path) -> threading.Lock:
    with _assist_locks_guard:
        return _assist_locks.setdefault(str(path), threading.Lock())


def thread_new(slug: str | None, title: str = "") -> dict:
    t = {"id": "t" + uuid.uuid4().hex[:12], "project": slug, "title": " ".join(str(title or "").split())[:80],
         "created": datetime.now().isoformat(timespec="seconds"), "messages": [], "turns": []}
    path = thread_path(slug, t["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    common.save_json(path, t)
    return t


def thread_load(slug: str | None, tid: str) -> dict:
    path = thread_path(slug, tid)
    if not path.exists():
        raise AssistantError("Unknown thread (it may have been deleted)")
    with _thread_lock(path):
        t = common.load_json(path)
    t.setdefault("messages", [])
    t.setdefault("turns", [])
    return t


def thread_update(slug: str | None, tid: str, **fields) -> dict:
    """Set these fields on the thread as it is on disk now (so a rename during a turn is not lost)."""
    path = thread_path(slug, tid)
    with _thread_lock(path):
        if not path.exists():
            raise AssistantError("Unknown thread (it may have been deleted)")
        t = common.load_json(path)
        t.update(fields)
        common.save_json(path, t)
    return t


def thread_rename(slug: str | None, tid: str, title: str) -> dict:
    title = " ".join(str(title or "").split())[:80]
    if not title:
        raise AssistantError("Give the thread a name")
    return thread_update(slug, tid, title=title)


def thread_delete(slug: str | None, tid: str) -> None:
    path = thread_path(slug, tid)
    with _thread_lock(path):
        if path.exists():
            path.unlink()


def thread_usd(t: dict) -> float:
    return round(sum(turn.get("usd") or 0 for turn in t.get("turns", [])), 4)


def thread_list(slug: str | None) -> list[dict]:
    """The threads, the most recently used first."""
    out = []
    folder = assist_folder(slug)
    for f in folder.glob("t*.json") if folder.is_dir() else []:
        if not ASSIST_THREAD_ID.match(f.stem):
            continue
        try:
            t = common.load_json(f)
        except (OSError, ValueError):
            continue
        turns = t.get("turns") or []
        out.append({"id": t["id"], "title": t.get("title") or "New thread", "created": t.get("created"),
                    "updated": f.stat().st_mtime, "turns": len(turns), "usd": thread_usd(t)})
    return sorted(out, key=lambda x: -x["updated"])


# ----------------------------------------------------------------------------
# Tools
# ----------------------------------------------------------------------------
class AssistTool:
    """One tool: its definition for Claude (strict, every property required, nothing else allowed), the function
    that runs it (fn(host, slug, **arguments)), its kind (read, edit, job, client) and the working row's words."""

    def __init__(self, name: str, description: str, props: dict, fn, kind: str, says):
        self.name, self.description, self.props, self.fn, self.kind, self.says_fn = name, description, props, fn, kind, says

    def definition(self) -> dict:
        return {"name": self.name, "description": self.description, "strict": True,
                "input_schema": {"type": "object", "properties": self.props, "required": list(self.props),
                                 "additionalProperties": False}}

    def says(self, args: dict) -> str:
        try:
            return self.says_fn(args) if callable(self.says_fn) else str(self.says_fn)
        except (KeyError, TypeError, ValueError):
            return self.name


def assist_tool(name: str, description: str, props: dict | None = None, kind: str = "read", says=None):
    def wrap(fn):
        ASSIST_TOOLS[name] = AssistTool(name, description, props or {}, fn, kind, says or name)
        return fn
    return wrap


PROJECT_PROP = {"type": "string", "description": "The video's slug (from list_projects); empty for this thread's video"}


def tool_project(host, slug: str | None, project: str) -> str:
    """The project a tool works on: the one named, or the thread's."""
    name = str(project or "").strip() or slug
    if not name:
        raise AssistantError("Which video? This thread is not about one: call list_projects and pass its slug.")
    return name


def assist_definitions() -> list[dict]:
    return [t.definition() for t in ASSIST_TOOLS.values()]


def run_tool(host, slug: str | None, name: str, args) -> tuple[str, bool]:
    """Run one tool call; the result text for Claude and whether it is an error."""
    tool = ASSIST_TOOLS.get(name)
    if tool is None:
        return f"There is no tool called {name}.", True
    if not isinstance(args, dict):
        return "The tool's input must be an object.", True
    common.log(tool.says(args))
    try:
        out = tool.fn(host, slug, **args)
    except AssistantError as e:
        return str(e), True
    except (KeyError, TypeError, ValueError) as e:
        return f"{name} could not run: {e}", True
    text = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False, separators=(",", ":"))
    if len(text) > ASSIST_RESULT_CHARS:
        text = text[:ASSIST_RESULT_CHARS] + f"\n[cut: {len(text) - ASSIST_RESULT_CHARS} more characters]"
    return text, False


def assist_clock(seconds) -> str:
    seconds = max(0, int(round(float(seconds or 0))))
    return f"{seconds // 60}:{seconds % 60:02d}"


@assist_tool("list_projects", "The creator's videos, the most recently changed first: slug, title, kind, the step "
             "it is at, scenes, length, the state of its render, and what it has cost.",
             says="Looking through your videos")
def tool_list_projects(host, slug):
    rows = []
    for p in host.call("GET", "/api/projects"):
        rows.append({"slug": p["slug"], "title": p["title"], "kind": p.get("kind"), "step": p.get("step"),
                     "scenes": p.get("scenes"), "minutes": p.get("minutes"), "video": p.get("video"),
                     "channel": (p.get("channel") or {}).get("name"), "spent": (p.get("costs") or {}).get("text") or "nothing",
                     "busy": (p.get("job") or {}).get("label"),
                     "changed": datetime.fromtimestamp(p["updated"]).strftime("%Y-%m-%d %H:%M") if p.get("updated") else None})
    return {"projects": rows} if rows else "There are no videos yet."


def scene_line(i: int, scene: dict, info: dict, start: float, seconds: float) -> list[str]:
    narration = (scene.get("narration") or "").strip()
    words = len(narration.split())
    head = f"Scene {i + 1} ({assist_clock(start)}, {seconds:.1f} s, {words} words)"
    if not narration and scene.get("seconds") is not None:
        head += f", silent for {scene['seconds']} s"
    lines = [f"{head}: {narration!r}" if narration else head]
    visual = scene.get("visual") or {}
    asset = info.get("asset") or {}
    shots = [s for s in (asset.get("shots") or []) if s]
    look = [f"visual {visual.get('source', '?')} '{visual.get('query', '')}'"]
    if asset:
        what = f"{asset.get('kind')} from {asset.get('provider') or asset.get('source') or 'unknown'}"
        if asset.get("length"):
            what += f", {asset['length']} s long"
        look.append(f"has {what}" + (f" + {len(shots)} more shot(s)" if shots else ""))
    else:
        look.append("no visual yet")
    audio = (info.get("audio") or {}).get("state")
    if audio and audio != "current":
        look.append(f"narration {audio}")
    for key, label in (("transition", "transition"), ("pause", "pause after"), ("music", "music cue")):
        if scene.get(key) not in (None, "", {}):
            look.append(f"{label} {scene[key]}")
    if scene.get("callout"):
        look.append(f"on-screen text {scene['callout']!r}")
    lines.append("  " + "; ".join(look))
    return lines


@assist_tool("project_brief", "Everything about one video in brief: title, topic, channel, target and actual "
             "length, the step it is at, each scene (number, start, seconds, words, narration, visual and shots), "
             "the render and thumbnail and what changed since, the Short, translations, what is not set up per "
             "step, recent jobs and the spend. Read it before answering about a video.",
             {"project": PROJECT_PROP}, says=lambda a: f"Reading the brief of {a.get('project') or 'this video'}")
def tool_project_brief(host, slug, project):
    name = tool_project(host, slug, project)
    p = host.call("GET", f"/api/projects/{name}")
    script = p.get("script") or {}
    scenes = script.get("scenes") or []
    infos = p.get("scene_info") or []
    out = [f"{p['title']} (slug {p['slug']}, {p.get('kind') or 'video'}, channel {p['channel']['name']}, "
           f"language {p.get('language')})"]
    if p.get("topic") and p["topic"] != p["title"]:
        out.append(f"Topic: {p['topic']}")
    out.append(f"Step: {p.get('step')} · {p.get('scenes', 0)} scenes · {p.get('words', 0)} words · ~{p.get('minutes')} min "
               f"(target {p.get('target_minutes')} min) · spent {(p.get('costs') or {}).get('text') or 'nothing'}")
    if script.get("description"):
        out.append(f"Description: {script['description'][:600]}")
    if script.get("tags"):
        out.append(f"Tags: {', '.join(script['tags'][:20])}")
    if p.get("kind") == "animation" or (p.get("editor") or {}).get("exists"):
        ed = p.get("editor") or {}
        out.append(f"Editor: {'an edit exists' if ed.get('exists') else 'no edit yet'}"
                   + (f", {ed.get('seconds')} s, canvas {ed.get('canvas')}" if ed.get("exists") else ""))
    video = p.get("video")
    line = f"Render: {video}"
    if p.get("video_changes"):
        line += " (changed since: " + "; ".join(p["video_changes"][:8]) + ")"
    out.append(line)
    if p.get("thumbnail_url"):
        out.append("Thumbnail: " + ("outdated (" + "; ".join(p.get("thumbnail_changes") or ["older than the script"]) + ")"
                                    if p.get("thumbnail_outdated") else "ready"))
    if p.get("youtube"):
        out.append(f"On YouTube: {p['youtube'].get('url') or p['youtube'].get('id')}")
    short = p.get("short") or {}
    if short:
        out.append(f"Short: {short.get('state')}")
    tr = p.get("translations") or {}
    if tr.get("languages"):
        missing = [lang for lang, url in (tr.get("files") or {}).items() if not url]
        out.append(f"Caption languages: {', '.join(tr['languages'])}" + (f" (not translated yet: {', '.join(missing)})" if missing else ""))
    problems = {stage: probs for stage, probs in (p.get("setup") or {}).items() if probs}
    if problems:
        out.append("Not set up: " + " ".join(f"[{stage}] {' '.join(probs)}" for stage, probs in problems.items()))
    if p.get("failure"):
        out.append(f"Open failure: {p['failure'].get('label')}: {p['failure'].get('error')}")
    jobs = p.get("jobs") or []
    if jobs:
        out.append("Recent jobs: " + "; ".join(f"{j['label']} (job {j['id']}, {j['status']}"
                                               f"{': ' + j['error'] if j.get('error') else ''})" for j in jobs[:5]))
    if scenes:
        out.append("Scenes:")
        start = 0.0
        tl = [s for s in (p.get("short") or {}).get("scene_seconds") or []]
        for i, scene in enumerate(scenes):
            info = infos[i] if i < len(infos) else {}
            seconds = tl[i] if i < len(tl) else (len((scene.get("narration") or "").split()) * 60 / config.WORDS_PER_MINUTE)
            out += scene_line(i, scene, info, start, seconds)
            start += seconds
    return "\n".join(out)


@assist_tool("scene_details", "One scene in full: its script entry (narration, visual, shots, transition, pause, "
             "music, on-screen text), its narration's state and length, its visual and every shot with kind, length "
             "and provenance, and how the render shares the scene among the shots.",
             {"project": PROJECT_PROP, "scene": {"type": "integer", "description": "The scene's number, from 1"}},
             says=lambda a: f"Reading scene {a['scene']}")
def tool_scene_details(host, slug, project, scene):
    name = tool_project(host, slug, project)
    p = host.call("GET", f"/api/projects/{name}")
    scenes = (p.get("script") or {}).get("scenes") or []
    if not 1 <= int(scene) <= len(scenes):
        raise AssistantError(f"{p['title']} has scenes 1 to {len(scenes)}" if scenes else f"{p['title']} has no script yet")
    i = int(scene) - 1
    info = (p.get("scene_info") or [{}] * len(scenes))[i]
    seconds = ((p.get("short") or {}).get("scene_seconds") or [None] * len(scenes))[i]
    return {"scene": i + 1, "of": len(scenes), "seconds": seconds, "script": scenes[i], "narration": info.get("audio"),
            "visual": info.get("asset"), "shots_wanted": info.get("shots_wanted"), "shot_plan": info.get("shot_plan")}


def page_route(host, route: str) -> str:
    """A route the dock can open, checked: the Videos page, the queue, Settings (a section), or a video's tab."""
    route = str(route or "").strip()
    if route in ("#/", "#/queue", "#/settings") or re.fullmatch(r"#/settings/[a-z0-9-]{1,40}", route):
        return route
    m = re.fullmatch(r"#/p/([a-z0-9][a-z0-9-]{0,80})(?:/([a-z]+))?", route)
    if not m:
        raise AssistantError(f"{route!r} is not a page of the app (#/, #/queue, #/settings, #/p/<slug>/<tab>)")
    if m.group(2) and m.group(2) not in ASSIST_TABS:
        raise AssistantError(f"A video has the tabs {', '.join(ASSIST_TABS)}")
    kind = next((p.get("kind") for p in host.call("GET", "/api/projects") if p["slug"] == m.group(1)), None)
    if kind is None:
        raise AssistantError(f"There is no video {m.group(1)}")
    if kind == "animation" and m.group(2) not in (None, "editor", "log"):
        raise AssistantError(f"{m.group(1)} is an animation: it has only the editor and log tabs")
    return route


@assist_tool("open_page", "Take the creator to a page of the app (the dock stays open): #/, #/queue, #/settings, "
             "or a video's tab #/p/<slug>/<tab> with tab script, visuals, video, short, editor or log.",
             {"route": {"type": "string", "description": "The page, e.g. #/p/why-is-the-sky-blue/visuals"},
              "label": {"type": "string", "description": "A few words for the link, e.g. 'the Visuals tab'"}},
             kind="client", says=lambda a: f"Opening {a.get('label') or a['route']}")
def tool_open_page(host, slug, route, label):
    return {"opened": page_route(host, route), "label": str(label or "")[:60]}


# ----------------------------------------------------------------------------
# Tools: reading (TASK-067)
# ----------------------------------------------------------------------------
ASSIST_SETTING_SECTIONS = (   # the Settings page's sections (#/settings/<id>) and the .env settings each one holds
    ("channels", "Channels", ()),
    ("sound", "Sound", ("MUSIC_PATH", "MUSIC_VOLUME", "MUSIC_DUCKING", "VOICE_TONE")),
    ("music", "Music library", ()),
    ("voice", "Voice generation (ElevenLabs)", ("VOICE_STABILITY", "VOICE_SIMILARITY", "VOICE_STYLE", "VOICE_SPEED",
                                                "VOICE_SPEAKER_BOOST", "ELEVENLABS_COST_PER_1K",
                                                "ELEVENLABS_STT_COST_PER_HOUR")),
    ("video", "Video", ("TRANSITION", "CROSSFADE", "SCENE_PAUSE", "END_PAUSE", "AUTO_AI_IMAGES", "AUTO_AI_CLIPS",
                        "AUTO_APPLY_FIXES", "CLAUDE_DIRECTION", "CALLOUTS", "AUTO_CHAPTERS", "SHOT_SECONDS")),
    ("sources", "Visual sources", ("VISUAL_PROVIDERS", "AUTO_PICK", "ALLOW_SHARE_ALIKE")),
    ("ai", "AI-generated visuals (fal.ai)", ("AI_VISUALS", "AI_IMAGE_MODEL", "AI_IMAGE_COST", "AI_VIDEO_MODEL",
                                            "AI_VIDEO_COST", "AI_ANIMATE_MODEL", "AI_ANIMATE_COST", "AI_REMOVE_BG_MODEL",
                                            "AI_REMOVE_BG_COST", "AI_TAKES", "CLAUDE_IMAGE_PROMPTS")),
    ("editor", "Editor", ("LIBRARY_DIR", "EDITOR_PROXY_HEIGHT", "EDITOR_REVISIONS", "EDITOR_CHUNK_SECONDS",
                          "EDITOR_DUCK_DB", "AI_STYLE_CARTOON", "AI_STYLE_ANIME", "AI_STYLE_REALISTIC")),
    ("instagram", "Instagram Reels (Editor)", ("INSTAGRAM_API", "INSTAGRAM_UPLOAD", "INSTAGRAM_API_VERSION")),
    ("assistant", "Assistant", ("ASSISTANT", "ASSISTANT_MODEL", "ASSISTANT_EFFORT", "ASSISTANT_MAX_STEPS",
                                "ASSISTANT_FRAMES", "ASSISTANT_FALLBACK", "ASSISTANT_DIR")),
    ("captions", "Caption languages", ("CAPTION_LANGUAGES",)),
    ("setup", "Setup (keys, sign-ins, FFmpeg; the models below are set in .env)", ("ELEVENLABS_MODEL", "ELEVENLABS_STT_MODEL")),
)
ASSIST_SECTION_NOTES = {
    "channels": "Kept in channels.json, not .env: each channel's description, voice, music, language, length and "
                "YouTube category. A video's channel is chosen on its Script tab.",
    "music": "The tracks in music/ that videos can use; a video's own track is chosen on its Video tab.",
    "setup": "Whether each key is set and each sign-in done (setup_status tells); keys themselves are never shown.",
}
ASSIST_SECRET = re.compile(r"KEY|TOKEN|SECRET|PASSWORD")
ASSIST_CHOSEN = ("auto", "fallback", "claude", "you", "upload", "ai", "chart")   # assets.json "chosen" with a meaning
_setting_notes: dict = {"key": None, "notes": {}}


def setting_notes() -> dict[str, str]:
    """What each setting does: the comment lines above it in .env.example (settings listed together share them)."""
    path = config.SCRIPT_DIR / ".env.example"
    try:
        key = path.stat().st_mtime_ns
    except OSError:
        return {}
    if _setting_notes["key"] != key:
        notes, block, after_setting = {}, [], False
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line:
                block, after_setting = [], False
            elif line.startswith("#"):
                if after_setting:
                    block, after_setting = [], False
                block.append(line.lstrip("#").strip())
            elif "=" in line:
                name = line.split("=", 1)[0].strip()
                if block and not ASSIST_SECRET.search(name):
                    notes.setdefault(name, " ".join(block))
                after_setting = True
        _setting_notes.update(key=key, notes=notes)
    return _setting_notes["notes"]


def project_or_none(slug: str | None, project: str) -> str | None:
    return str(project or "").strip() or slug


def assist_seconds(frames) -> float:
    return round(float(frames or 0) / config.FPS, 2)


@assist_tool("editor_summary", "A video's or animation's edit in the Editor: canvas, length, revision, each track's "
             "clips in time order (id, name, start and end in seconds, asset, effects), the characters with their "
             "poses, and the exports with their publishing.",
             {"project": PROJECT_PROP}, says=lambda a: f"Reading the edit of {a.get('project') or 'this video'}")
def tool_editor_summary(host, slug, project):
    name = tool_project(host, slug, project)
    ed = host.call("GET", f"/api/projects/{name}/editor")
    doc = ed.get("doc")
    if not doc:
        return f"{name} has no edit yet: the Editor tab starts one (from the prepared scenes, or empty)."
    assets = doc.get("assets") or {}
    labels = ed.get("tracks") or {}
    tracks: dict[str, list] = {}
    for c in sorted(doc.get("clips") or [], key=lambda c: (c["start"], c["id"])):
        a = assets.get(c.get("asset") or "") or {}
        row = {"id": c["id"], "name": c.get("name") or c.get("text") or a.get("name") or c.get("asset") or c["track"],
               "start": assist_seconds(c["start"]), "end": assist_seconds(c["start"] + c["len"])}
        if c.get("asset"):
            row.update(asset=c["asset"], kind=a.get("kind"))
        effects = []
        if c.get("preset"):
            effects.append(f"preset {c['preset']}")
        if c.get("transition"):
            effects.append(f"transition {c['transition'].get('effect')} {assist_seconds(c['transition'].get('frames'))} s")
        if c.get("kfs"):
            effects.append(f"{len(c['kfs'])} keyframes")
        effects += [words for key, words in (("flip", "mirrored"), ("face", "faces the way it moves"),
                                             ("orient", "turns along its path"), ("tint", "tinted"),
                                             ("shadow", "shadow")) if c.get(key)]
        if c.get("poses"):
            effects.append(f"{len(c['poses'])} pose changes")
        if c.get("mouth"):
            effects.append("speaks with the narration")
        if c["track"] in ("nar", "sfx", "mus") and c.get("vol") not in (None, 80, 80.0):
            effects.append(f"volume {c['vol']}")
        if effects:
            row["effects"] = effects
        tracks.setdefault(f"{labels.get(c['track'], c['track'])} ({c['track']})", []).append(row)
    characters = [{"id": aid, "name": a.get("name") or aid, "parts": len(a.get("parts") or []),
                   "poses": sorted(a.get("poses") or {})} for aid, a in assets.items() if a.get("kind") == "rig"]
    kinds: dict[str, int] = {}
    for a in assets.values():
        kinds[a.get("kind")] = kinds.get(a.get("kind"), 0) + 1
    exports = []
    for r in host.call("GET", f"/api/projects/{name}/editor/exports")[:10]:
        pub = r.get("publish") or {}
        exports.append({"id": r.get("id"), "name": r.get("name"), "layout": r.get("layout"), "seconds": r.get("seconds"),
                        "status": r.get("status"), "started": r.get("started"), "error": r.get("error"),
                        "published": pub.get("status"), "youtube": pub.get("url") or pub.get("video_id")})
    return {"canvas": doc.get("canvas"), "size": ed.get("size"), "seconds": assist_seconds(ed.get("frames")),
            "rev": doc.get("rev"), "saved": doc.get("saved"), "style": doc.get("style"),
            "music_dips_db": doc.get("duck"), "muted": [t for t, m in (doc.get("muted") or {}).items() if m],
            "tracks": tracks, "assets": kinds, "characters": characters, "exports": exports}


@assist_tool("costs_summary", "What has been spent: on one video, per kind of call (Claude, ElevenLabs, fal.ai) with "
             "calls and amounts; in a general thread with an empty project, on all videos together, per video, and "
             "on calls outside a video (topic ideas).",
             {"project": PROJECT_PROP}, says="Adding up the costs")
def tool_costs_summary(host, slug, project):
    name = project_or_none(slug, project)
    if name:
        p = host.call("GET", f"/api/projects/{name}")
        c = p.get("costs") or {}
        return {"video": p["title"], "total": c.get("text") or "nothing", "usd": c.get("usd"),
                "elevenlabs_characters": c.get("characters"), "by_task": c.get("tasks") or []}
    total = host.call("GET", "/api/costs")
    rows = [{"slug": p["slug"], "title": p["title"], "usd": (p.get("costs") or {}).get("usd") or 0,
             "text": (p.get("costs") or {}).get("text") or "nothing"} for p in host.call("GET", "/api/projects")]
    rows.sort(key=lambda r: -r["usd"])
    return {"all_videos": total.get("videos"), "outside_videos": total.get("outside"), "per_video": rows[:40]}


@assist_tool("setup_status", "What is set up: whether each API key is set (never the key), the YouTube and Instagram "
             "sign-ins, FFmpeg, the visual sources, the models and the problems Settings reports; with a project, "
             "what each of its steps still needs. Settings -> Setup (#/settings/setup) shows the same.",
             {"project": PROJECT_PROP}, says="Checking the setup")
def tool_setup_status(host, slug, project):
    st = host.call("GET", "/api/status")
    out = {"keys_set": st.get("keys"), "ffmpeg": st.get("ffmpeg") or "not found", "cross_fades": st.get("xfade"),
           "models": dict(st.get("models") or {}, assistant=(st.get("assistant") or {}).get("model")),
           "problems": st.get("problems") or [],
           "visual_sources": [{k: s.get(k) for k in ("id", "name", "enabled", "key", "key_set", "ready")}
                              for s in st.get("providers") or []],
           "route": "#/settings/setup"}
    name = project_or_none(slug, project)
    if name:
        p = host.call("GET", f"/api/projects/{name}")
        out["video"] = p["title"]
        out["steps_not_set_up"] = {stage: probs for stage, probs in (p.get("setup") or {}).items() if probs}
    return out


@assist_tool("job_status", "One job by its id (as project_brief lists them): its label, state, error and the last "
             "lines of its log; with an empty id, the jobs running or waiting now and the latest ones. Jobs are known "
             "since the web interface last started.",
             {"job": {"type": "string", "description": "The job's id, or empty for the list"}},
             says=lambda a: "Checking a job" if a.get("job") else "Checking the jobs")
def tool_job_status(host, slug, job):
    keys = ("id", "label", "project", "action", "status", "error", "created", "started", "finished")
    jid = str(job or "").strip()
    if jid:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", jid):
            raise AssistantError(f"{jid!r} is not a job id")
        j = host.call("GET", f"/api/jobs/{jid}?since=0")
        return dict({k: j.get(k) for k in keys}, log=(j.get("lines") or [])[-40:])
    jobs = host.call("GET", "/api/jobs")
    active = [{k: j.get(k) for k in keys} for j in jobs if j.get("status") in ("queued", "running")]
    latest = [{k: j.get(k) for k in keys} for j in jobs if j.get("status") not in ("queued", "running")][:10]
    return {"active": active, "latest": latest} if jobs else "No jobs since the web interface started."


@assist_tool("activity_tail", "The last lines of a video's activity log: what its jobs and edits did, with times.",
             {"project": PROJECT_PROP, "lines": {"type": "integer", "description": "How many lines (up to 200)"}},
             says="Reading the activity log")
def tool_activity_tail(host, slug, project, lines):
    name = tool_project(host, slug, project)
    p = host.call("GET", f"/api/projects/{name}")
    text = p.get("activity") or ""
    rows = text.rstrip().splitlines()
    if len(text) >= 20000 and rows:   # (the state carries the log's end: its first line may be cut)
        rows = rows[1:]
    rows = rows[-min(max(int(lines or 40), 1), 200):]
    return "\n".join(rows) if rows else f"{p['title']} has no activity yet."


@assist_tool("settings_values", "The app's settings as they are now, grouped by the section of the Settings page "
             "that holds each one (its route opens it), with what each does. Keys and tokens are never included. "
             "You cannot change settings: say where the setting is and link its section.",
             {"section": {"type": "string", "enum": [""] + [s[0] for s in ASSIST_SETTING_SECTIONS],
                          "description": "One section, or empty for all"}},
             says="Reading the settings")
def tool_settings_values(host, slug, section):
    st = host.call("GET", "/api/status")
    values, notes = st.get("settings") or {}, setting_notes()
    want = str(section or "").strip().lower()
    out = []
    for sid, title, keys in ASSIST_SETTING_SECTIONS:
        if want and sid != want:
            continue
        entry = {"section": sid, "title": title, "route": f"#/settings/{sid}"}
        if sid in ASSIST_SECTION_NOTES:
            entry["about"] = ASSIST_SECTION_NOTES[sid]
        entry["settings"] = [{"name": k, "value": values[k], "does": notes.get(k, "")}
                             for k in keys if k in values and not ASSIST_SECRET.search(k)]
        if sid == "setup":
            entry["models"] = st.get("models")
        out.append(entry)
    if not out:
        raise AssistantError(f"There is no section {want!r}: " + ", ".join(s[0] for s in ASSIST_SETTING_SECTIONS))
    return {"sections": out}


@assist_tool("retention", "How many viewers were still watching through each scene of the uploaded video (percent at "
             "the scene's start and end, and the drop), the scenes that lost the most, with views, likes and the "
             "average view, as YouTube last reported them.",
             {"project": PROJECT_PROP}, says="Reading the audience retention")
def tool_retention(host, slug, project):
    name = tool_project(host, slug, project)
    p = host.call("GET", f"/api/projects/{name}")
    if not p.get("youtube"):
        return f"{p['title']} is not on YouTube yet, so there is no audience data."
    stats = (p.get("stats") or {}).get("video") or {}
    out = {"video": p["title"], "url": p["youtube"].get("url")}
    out.update({k: stats.get(k) for k in ("views", "likes", "comments", "avg_view_seconds", "avg_view_percent")
                if stats.get(k) is not None})
    ret = p.get("retention") or []
    if not ret:
        out["retention"] = None
        out["note"] = ("YouTube has not reported audience retention for it yet (it comes some days after the upload, "
                       "once enough people watched); refreshing the statistics on the Videos page fetches it.")
        return out
    scenes = (p.get("script") or {}).get("scenes") or []
    rows = [{"scene": i + 1, "starts": " ".join((scenes[i].get("narration") or "").split()[:8]) if i < len(scenes) else "",
             "start": r["start"], "end": r["end"], "drop": r["drop"]} for i, r in enumerate(ret)]
    out.update(scenes=rows, biggest_drops=[r["scene"] for r in sorted(rows, key=lambda r: -r["drop"])[:3]])
    return out


@assist_tool("search_visuals", "Search for a scene's visual as the Visuals tab's picker does (free: stock, archive "
             "and NASA searches; source ai lists the AI pictures and clips already made for this video). Returns "
             "candidates by id with a thumbnail; nothing is downloaded or changed.",
             {"project": PROJECT_PROP, "scene": {"type": "integer", "description": "The scene's number, from 1"},
              "query": {"type": "string", "description": "Search words, or empty for the scene's own query"},
              "source": {"type": "string", "enum": ["", "nasa", "stock_video", "stock_photo", "archive", "ai"],
                         "description": "Where to search, or empty for the scene's own source"}},
             says=lambda a: f"Searching visuals for scene {a['scene']}")
def tool_search_visuals(host, slug, project, scene, query, source):
    from urllib.parse import urlencode
    name = tool_project(host, slug, project)
    if int(scene) < 1:
        raise AssistantError("Scenes are numbered from 1")
    q = {k: v for k, v in (("q", " ".join(str(query or "").split())[:100]), ("source", str(source or ""))) if v}
    r = host.call("GET", f"/api/projects/{name}/scenes/{int(scene) - 1}/candidates" + (f"?{urlencode(q)}" if q else ""))
    results = []
    for c in r.get("results") or []:
        row = {"id": c.get("id"), "kind": c.get("kind"), "provider": c.get("provider"),
               "title": str(c.get("title") or "")[:100], "thumb": c.get("thumb")}
        if c.get("duration"):
            row["seconds"] = c["duration"]
        if c.get("width") and c.get("height"):
            row["size"] = f"{c['width']}x{c['height']}"
        if c.get("credit"):
            row["credit"] = str(c["credit"])[:80]
        row.update({k: c[k] for k in ("current", "used_in", "rejected") if c.get(k)})
        results.append(row)
    return {"scene": int(scene), "query": r.get("query"), "source": r.get("source"), "scene_seconds": r.get("scene_seconds"),
            "results": results[:24], "errors": r.get("errors") or []}


def clip_used(v: dict) -> float:
    """How long a clip plays: the part of it that is used."""
    length = float(v.get("length") or 0)
    end = v.get("end") if v.get("end") is not None else length
    return max(float(end or 0) - float(v.get("start") or 0), 0.0)


def health_findings(p: dict) -> list[dict]:
    """The deterministic checks of the fix catalogue (FR-A31) on a project's state as GET /api/projects/<slug> gives
    it: each finding is {code, scene (from 1, or None), text, fixes: [{tool, args, label}]}; a fix's args name what
    the check knows (the project, the scene), the rest is for Claude or the creator to fill in."""
    slug, out = p["slug"], []

    def add(code, text, scene=None, *fixes):
        out.append({"code": code, "scene": scene, "text": text,
                    "fixes": [{"tool": tool, "args": args if tool == "open_page" else dict({"project": slug}, **args),
                               "label": label} for tool, args, label in fixes]})

    f = p.get("failure")
    if f:
        retry = dict(f.get("retry") or {})
        if isinstance(retry.get("scene"), int):
            retry["scene"] += 1
        fixes = [("open_page", {"route": f"#/p/{slug}/{f.get('tab') or 'log'}", "label": f"the {f.get('tab') or 'log'} tab"},
                  "See where it stopped")]
        if retry.get("action"):
            fixes.insert(0, ("run_action", retry, f"Run “{f['label']}” again"))
        add("job_failed", f"{f['label']} {'was interrupted' if f.get('status') == 'interrupted' else 'failed'}: "
            f"{f.get('error') or 'no error was recorded'}", retry.get("scene"), *fixes)
    by_problem: dict[str, list[str]] = {}
    rank = {stage: k for k, stage in enumerate(("script", "voiceover", "render", "build", "upload"))}
    for stage, probs in sorted((p.get("setup") or {}).items(), key=lambda kv: (rank.get(kv[0], 9), kv[0])):
        for prob in probs or []:
            by_problem.setdefault(prob, []).append(stage)
    for prob, stages in by_problem.items():
        add("not_set_up", f"Not set up ({', '.join(stages)}): {prob}", None,
            ("open_page", {"route": "#/settings/setup", "label": "Settings → Setup"}, "Open Settings → Setup"))
    script = p.get("script") or {}
    scenes = script.get("scenes") or []
    for issue in (p.get("factcheck") or {}).get("issues") or []:
        k = issue.get("scene")
        if not isinstance(k, int) or not 0 <= k < len(scenes):
            continue   # (its scene was deleted)
        fixed = (issue.get("fixed_narration") or "").strip()
        if fixed and (scenes[k].get("narration") or "").strip() == fixed:
            continue
        add("factcheck_issue", f"Scene {k + 1}: the fact-checker found: {issue.get('problem')}", k + 1,
            *([("apply_factcheck_fix", {"scene": k + 1}, f"Put the fact-checker's wording into scene {k + 1}")] if fixed else []),
            ("set_narration", {"scene": k + 1}, f"Reword scene {k + 1}"))
    target, minutes = p.get("target_minutes"), p.get("minutes")
    if scenes and target and minutes and not 0.7 <= minutes / target <= 1.3:
        add("length_off", f"The narration runs about {minutes} min; the target is {target} min.", None,
            ("set_narration", {}, "Shorten or lengthen some scenes' narration"),
            ("run_action", {"action": "rewrite", "minutes": target}, f"Have Claude write the script again at {target} min"))
    infos = p.get("scene_info") or []
    seconds = (p.get("short") or {}).get("scene_seconds") or []
    for i, scene in enumerate(scenes):
        n, info = i + 1, infos[i] if i < len(infos) else {}
        asset = info.get("asset")
        if not asset or not asset.get("url"):
            silent = (info.get("audio") or {}).get("state") == "silent"
            add("silent_no_visual" if silent else "no_visual",
                f"Scene {n} is a silent pause with no visual." if silent else f"Scene {n} has no visual yet.", n,
                ("search_visuals", {"scene": n}, f"Find a visual for scene {n}"),
                ("run_action", {"action": "find_visual", "scene": n}, f"Fetch a visual for scene {n} automatically"))
            continue
        if asset.get("chosen") == "fallback":
            add("fallback_visual", f"Scene {n}'s visual came from a broader search than its query "
                f"({asset.get('query') or (scene.get('visual') or {}).get('query')!r}), so it may not fit.", n,
                ("search_visuals", {"scene": n}, f"Look for a better visual for scene {n}"))
        shown = [asset] + [s for s in asset.get("shots") or [] if s]
        unknown = [v for v in shown if v.get("chosen") not in ASSIST_CHOSEN]
        if unknown:
            what = "its visual" if len(unknown) == 1 and unknown[0] is asset else f"{len(unknown)} of its visuals"
            add("provenance_missing", f"Scene {n}: where {what} came from, and under what licence, was not recorded.", n,
                ("search_visuals", {"scene": n}, "Replace it with a visual whose licence is known"))
        plan = info.get("shot_plan") or []
        if any(s.get("loops") for s in plan):
            clips = [v for v in shown[:len(plan)] if v.get("kind") == "video"]
            length = seconds[i] if i < len(seconds) else sum(s.get("seconds") or 0 for s in plan)
            add("clip_loops", f"Scene {n} lasts {length:.1f} s but its clip{'s' if len(clips) > 1 else ''} "
                f"{'together ' if len(clips) > 1 else ''}last{'' if len(clips) > 1 else 's'} "
                f"{sum(clip_used(v) for v in clips):.1f} s, so a clip plays more than once.", n,
                ("set_shots", {"scene": n, "shots": len(plan) + 1}, f"Show one more visual in scene {n}"),
                ("search_visuals", {"scene": n}, f"Find a longer clip for scene {n}"),
                ("set_narration", {"scene": n}, f"Shorten scene {n}'s narration"))
    if p.get("video") == "outdated":
        why = "; ".join(p.get("video_changes") or []) or "narration or visuals are missing, or newer than it"
        whole = bool(p.get("voice_todo")) or p.get("visuals_ready", 0) < len(scenes)
        add("render_outdated", f"The render is outdated: {why}.", None,
            ("run_action", {"action": "build" if whole else "render"},
             "Build the video (what is missing, then the render)" if whole else "Render the video again"))
    if p.get("thumbnail_url") and p.get("thumbnail_outdated"):
        why = "; ".join(p.get("thumbnail_changes") or []) or "the script changed after it was made"
        add("thumbnail_outdated", f"The thumbnail is outdated: {why}.", None,
            ("run_action", {"action": "thumbnail"}, "Make the thumbnail again"))
    short = p.get("short") or {}
    if short.get("seconds") and short.get("max_seconds") and short["seconds"] > short["max_seconds"]:
        add("short_long", f"The Short (scenes {short.get('first', 0) + 1} to {short.get('last', 0) + 1}) runs "
            f"{short['seconds']:.0f} s; a Short may last at most {short['max_seconds']} s.", None,
            ("open_page", {"route": f"#/p/{slug}/short", "label": "the Short tab"}, "Choose fewer scenes on the Short tab"))
    yt = p.get("youtube") or {}
    if yt and p.get("uses_ai") and yt.get("synthetic") is False:
        add("ai_undisclosed", "The video on YouTube shows AI-generated visuals but was uploaded without the "
            "“altered or synthetic content” disclosure: tick it in YouTube Studio.", None)
    tr = p.get("translations") or {}
    missing = [lang for lang in tr.get("languages") or [] if lang not in (tr.get("uploaded") or {})]
    if yt and missing:
        add("translations_missing", f"The captions, title and description are not on YouTube in: {', '.join(missing)}.",
            None, ("run_action", {"action": "translate"}, "Add the translations (about a cent per language)"))
    return out


@assist_tool("health_check", "The app's own checks of a video, computed from its files: clips shorter than their "
             "scene, scenes without a visual, fallback visuals, visuals whose source was not recorded, unresolved "
             "fact-check issues, narration far from the target length, an outdated render or thumbnail, a Short over "
             "a minute, AI visuals uploaded without the disclosure, missing caption translations, a failed job, steps "
             "not set up. Each finding names the tools that would fix it. Report the findings as given (do not "
             "recompute them) and add your judgement.",
             {"project": PROJECT_PROP}, says=lambda a: f"Checking {a.get('project') or 'this video'}")
def tool_health_check(host, slug, project):
    name = tool_project(host, slug, project)
    p = host.call("GET", f"/api/projects/{name}")
    found = health_findings(p)
    return {"video": p["title"], "findings": found} if found else f"{p['title']}: the checks found nothing to fix."


# ----------------------------------------------------------------------------
# The loop
# ----------------------------------------------------------------------------
def live_blocks(content) -> list[dict]:
    """The blocks of an answer that count: after a fallback block, only what the answering model wrote."""
    if not isinstance(content, list):
        return []
    last = max((k for k, b in enumerate(content) if b.get("type") == "fallback"), default=-1)
    return content[last + 1:] if last >= 0 else content


def outgoing(messages: list[dict], system_role: bool) -> list[dict]:
    """The thread as it is sent: unchanged, but for the API's rule for an answer that fell back midway (the declined
    model's thinking and tool calls before the last fallback block are left out), and, for a model without
    mid-conversation system messages, each such message folded into the user message before it. A system note that
    no answer followed (its turn failed or was cut off by a restart) is left out: the API wants one followed by an
    answer or last."""
    out: list[dict] = []
    for k, m in enumerate(messages):
        role, content = m["role"], m["content"]
        if role == "system" and k + 1 < len(messages) and messages[k + 1]["role"] != "assistant":
            continue
        if role == "assistant" and not content:   # a bare refusal stored by an older version: nothing to send back
            continue
        if role == "assistant" and isinstance(content, list):
            last = max((k for k, b in enumerate(content) if b.get("type") == "fallback"), default=-1)
            if last >= 0:
                content = [b for k, b in enumerate(content)
                           if k >= last or b.get("type") not in ("thinking", "redacted_thinking", "tool_use")]
        elif role == "system" and not system_role:
            note = {"type": "text", "text": f"{ASSIST_NOTE}{content}</app-note>"}
            if out and out[-1]["role"] == "user":
                prev = out[-1]["content"]
                out[-1] = {"role": "user", "content": ([{"type": "text", "text": prev}] if isinstance(prev, str) else list(prev)) + [note]}
                continue
            role, content = "user", [note]
        out.append({"role": role, "content": content})
    return out


def settle(messages: list[dict]) -> None:
    """Make the thread ready for a new message after a turn that did not finish: tool calls left without results
    get one each (the thread is only ever appended to)."""
    if messages and messages[-1]["role"] == "assistant":
        uses = [b for b in live_blocks(messages[-1]["content"]) if b.get("type") == "tool_use"]
        if uses:
            messages.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": b["id"], "is_error": True,
                 "content": "Not run: the turn ended before this tool ran."} for b in uses]})


def context_text(context, slug: str | None) -> str:
    """The system note after the creator's message: the time and what they are looking at."""
    c = context if isinstance(context, dict) else {}
    parts = [f"Now: {datetime.now():%Y-%m-%d %H:%M}."]
    route = str(c.get("route") or "")[:120]
    where = str(c.get("where") or "")[:160]
    if route or where:
        parts.append(f"The creator is on {where or 'the page'}" + (f" ({route})" if route else "") + ".")
    if isinstance(c.get("scene"), int) and c["scene"] > 0:
        parts.append(f"Scene {c['scene']} is selected.")
    if c.get("dirty"):
        parts.append("They have unsaved script changes on the page.")
    if c.get("editor_dirty"):
        parts.append("They have unsaved changes in the Editor.")
    if slug:
        parts.append(f"This thread is about the video {slug}.")
    return " ".join(parts)


def system_blocks(slug: str | None, host) -> list[dict]:
    blocks = [{"type": "text", "text": ASSIST_SYSTEM}]
    if slug:
        blocks.append({"type": "text", "text": f"This thread belongs to the video with the slug {slug}; tools whose "
                       "`project` is left empty work on it."})
    else:
        blocks.append({"type": "text", "text": "This is a general thread, not about one video: pass a slug from "
                       "list_projects to the tools that work on a video."})
    return blocks


def assist_request(host, slug: str | None, messages: list[dict], last_input: int, final: bool):
    """One request to Claude for this thread (see docs/ASSISTANT_PLAN.md, D4). An optional part of the request the
    API refuses with a 400 (the server-side fallback, automatic caching, compaction, the mid-conversation system
    note) is left out from then on for this model, and the request is sent again without it."""
    model = config.ASSISTANT_MODEL
    client = claude.anthropic_client()
    for _ in range(5):
        off = {feature for m, feature in _assist_unsupported if m == model}
        betas = []
        call = {"model": model, "max_tokens": ASSIST_MAX_TOKENS, "system": system_blocks(slug, host),
                "tools": assist_definitions(), "output_config": {"effort": config.ASSISTANT_EFFORT},
                "messages": outgoing(messages, "system_role" not in off)}
        if "cache_control" not in off:
            call["cache_control"] = {"type": "ephemeral"}
        if config.ASSISTANT_FALLBACK and "fallbacks" not in off:
            betas.append(ASSIST_FALLBACK_BETA)
            call["fallbacks"] = "default"
        if last_input > ASSIST_COMPACT_AT and "context_management" not in off:
            betas.append(ASSIST_COMPACT_BETA)
            call["context_management"] = {"edits": [{"type": "compact_20260112"}]}
        if final:
            call["tool_choice"] = {"type": "none"}
        if betas:
            call["betas"] = betas
        try:
            return client.beta.messages.create(**call)
        except Exception as e:   # noqa: BLE001 - only a refused optional part is retried; the rest is the turn's error
            feature = refused_feature(e, call)
            if feature is None:
                raise
            common.log(f"Claude refused {feature} for {model}; asking again without it")
            _assist_unsupported.add((model, feature))
    raise AssistantError("Claude refused the request's shape")


def refused_feature(error, call: dict) -> str | None:
    """Which optional part of this request a 400 is about, if any."""
    if getattr(error, "status_code", None) != 400:
        return None
    text = str(error).lower()
    system_note = any(m["role"] == "system" for m in call["messages"])
    for feature, words, sent in (("system_role", ("role 'system'", "role \"system\"", "system role"), system_note),
                                 ("fallbacks", ("fallback",), "fallbacks" in call),
                                 ("context_management", ("context_management", "compact"), "context_management" in call),
                                 ("cache_control", ("cache_control",), "cache_control" in call)):
        if sent and any(w in text for w in words):
            return feature
    return None


def answered_by(resp) -> tuple[str, bool]:
    """The model that answered and whether a fallback model served the answer."""
    iterations = getattr(getattr(resp, "usage", None), "iterations", None) or []
    served = [it for it in iterations if getattr(it, "type", "") == "fallback_message"]
    model = getattr(resp, "model", None) or config.ASSISTANT_MODEL
    return (getattr(served[-1], "model", None) or model, True) if served else (model, False)


def refusal_text(resp) -> str:
    details = getattr(resp, "stop_details", None)
    return getattr(details, "explanation", None) or "no reason given"


def run_turn(host, slug: str | None, tid: str, text: str = "", context=None, turn_id: str | None = None,
             stopped=lambda: False) -> None:
    """One turn of a thread: the creator's message, then requests and tool calls until Claude answers, the turn
    reaches ASSISTANT_MAX_STEPS tool calls (then Claude is asked to say what it did and what is left), or the
    creator stops it. Everything is saved as it happens, so a restart loses at most the step that was running."""
    t = thread_load(slug, tid)
    messages = t["messages"]
    turns = t["turns"]
    settle(messages)
    text = str(text or "").strip()
    if not text:
        raise AssistantError("Type a message first")
    # (after the tool results settle() added, or a message whose turn failed, this is a second user message in a
    # row: the API combines consecutive user turns, and the dock shows each with its own turn)
    messages.append({"role": "user", "content": [{"type": "text", "text": text}]})
    messages.append({"role": "system", "content": context_text(context, slug)})
    turn = {"id": turn_id, "at": datetime.now().isoformat(timespec="seconds"), "start": len(messages) - 2,
            "end": None, "usd": 0.0, "priced": True, "model": None, "fallback": False, "steps": 0,
            "status": "running", "note": None}
    turns.append(turn)
    title = t.get("title") or " ".join(text.split()[:8])[:80]
    thread_update(slug, tid, messages=messages, turns=turns, title=title)
    last_input = int((turns[-2] if len(turns) > 1 else {}).get("input") or 0)
    max_steps = max(1, int(config.ASSISTANT_MAX_STEPS))
    status, note = "done", None
    requests = 0
    try:
        while True:
            if stopped():
                status = "stopped"
                break
            requests += 1
            final = turn["steps"] >= max_steps or requests > max_steps + 4   # (pause_turn answers count too)
            if final:
                messages.append({"role": "system", "content": f"This turn has used its {max_steps} tool calls. "
                                 "Without calling tools, say what you did and what is left to do."})
            resp = assist_request(host, slug, messages, last_input, final)
            usd = claude.record_usage(config.ASSISTANT_MODEL, "assistant", [resp])
            usage = getattr(resp, "usage", None)
            last_input = sum(int(getattr(usage, k, 0) or 0) for k in
                             ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
            turn["input"] = last_input
            turn["usd"] = round(turn["usd"] + (usd or 0), 6)
            turn["priced"] = turn["priced"] and usd is not None
            turn["model"], fell_back = answered_by(resp)
            turn["fallback"] = turn["fallback"] or fell_back
            content = [b.to_dict() for b in resp.content]
            if content:   # (a refusal can come with no content, which could not be sent back)
                messages.append({"role": "assistant", "content": content})
            thread_update(slug, tid, messages=messages, turns=turns)
            reason = resp.stop_reason
            if reason == "refusal":
                status, note = "refusal", refusal_text(resp)
                break
            if reason == "max_tokens":
                status = "max_tokens"
                break
            if reason == "pause_turn":
                continue
            uses = [b for b in live_blocks(content) if b.get("type") == "tool_use"]
            if reason != "tool_use" or not uses or final:
                status = "max_steps" if final else "done"
                break
            results = []
            for b in uses:
                if stopped():
                    out, bad = "Not run: the creator pressed Stop.", True
                elif turn["steps"] >= max_steps:
                    out, bad = f"Not run: this turn has reached its limit of {max_steps} tool calls.", True
                else:
                    out, bad = run_tool(host, slug, b.get("name"), b.get("input"))
                    turn["steps"] += 1
                results.append({"type": "tool_result", "tool_use_id": b["id"], "content": out,
                                **({"is_error": True} if bad else {})})
            messages.append({"role": "user", "content": results})
            thread_update(slug, tid, messages=messages, turns=turns)
    except Exception as e:
        status, note = "failed", str(e) or type(e).__name__
        raise AssistantError(f"The Assistant's request failed: {note}") from e
    finally:
        turn["status"], turn["note"], turn["end"] = status, note, len(messages)
        thread_update(slug, tid, messages=messages, turns=turns)


# ----------------------------------------------------------------------------
# What the dock shows
# ----------------------------------------------------------------------------
def tool_open(name: str, result: str, bad: bool) -> dict | None:
    if name != "open_page" or bad:
        return None
    try:
        data = json.loads(result)
    except ValueError:
        return None
    return {"route": data.get("opened"), "label": data.get("label") or data.get("opened")}


def thread_view(t: dict, running: str | None = None) -> dict:
    """The thread as the dock shows it: the creator's messages, Claude's texts, a line per tool call, notices, and a
    footer per turn with its cost and how it ended. `running` is the job id of the turn now running, if any."""
    messages = t.get("messages") or []
    results = {}
    for m in messages:
        if m["role"] == "user" and isinstance(m["content"], list):
            for b in m["content"]:
                if b.get("type") == "tool_result":
                    content = b.get("content")
                    if isinstance(content, list):
                        content = " ".join(c.get("text", "") for c in content if isinstance(c, dict))
                    results[b.get("tool_use_id")] = (str(content or ""), bool(b.get("is_error")))
    ends: dict[int, list[dict]] = {}
    for turn in t.get("turns") or []:
        end = turn.get("end")
        ends.setdefault(len(messages) if end is None else end, []).append(turn)
    items: list[dict] = []
    for k, m in enumerate(messages + [None]):
        for turn in ends.get(k, []):
            status = turn.get("status")
            if status == "running" and turn.get("id") != running:
                status = "interrupted"
            if status == "running":
                continue
            items.append({"type": "turn", "status": status, "note": turn.get("note"), "usd": turn.get("usd") or 0,
                          "priced": turn.get("priced", True), "model": turn.get("model"),
                          "fallback": bool(turn.get("fallback")), "steps": turn.get("steps", 0)})
        if m is None:
            break
        role, content = m["role"], m["content"]
        if role == "user":
            blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
            texts = [b["text"] for b in blocks if b.get("type") == "text" and not b["text"].startswith(ASSIST_NOTE)]
            if texts:
                items.append({"type": "user", "text": "\n\n".join(texts)})
        elif role == "assistant" and isinstance(content, list):
            for b in content:
                if b.get("type") == "fallback":
                    items.append({"type": "notice", "text": f"{(b.get('to') or {}).get('model', 'Another model')} answered: "
                                  f"{(b.get('from') or {}).get('model', 'the model')} declined this request."})
                elif b.get("type") == "compaction":
                    items.append({"type": "notice", "text": "Earlier messages were summarised to keep the thread short."})
            for b in live_blocks(content):
                if b.get("type") == "text" and b.get("text", "").strip():
                    items.append({"type": "assistant", "text": b["text"]})
                elif b.get("type") == "tool_use":
                    tool = ASSIST_TOOLS.get(b.get("name"))
                    out, bad = results.get(b.get("id"), (None, False))
                    item = {"type": "tool", "name": b.get("name"), "says": tool.says(b.get("input") or {}) if tool else b.get("name"),
                            "error": out if bad else None, "done": out is not None}
                    opened = tool_open(b.get("name"), out or "", bad)
                    if opened:
                        item["open"] = opened
                    items.append(item)
    return {"id": t["id"], "project": t.get("project"), "title": t.get("title") or "New thread",
            "created": t.get("created"), "usd": thread_usd(t), "running": running, "items": items}
