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
- You never change Settings. Asked to, say which section of the Settings page holds the setting and give a link to it.
- Paid work (Claude writing, ElevenLabs narration, fal.ai pictures and clips) and publishing are started only by \
the creator, never on your own.
- Keep answers short and concrete: a few sentences or a short list. Markdown: paragraphs, lists, **bold**, `code`, \
and links to the app's pages written as [label](#/p/<slug>/<tab>).
- The app's pages: #/ (the Videos page), #/queue (the topic queue), #/settings, and a video's tabs \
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
        out.append("Recent jobs: " + "; ".join(f"{j['label']} ({j['status']}{': ' + j['error'] if j.get('error') else ''})"
                                               for j in jobs[:5]))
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
