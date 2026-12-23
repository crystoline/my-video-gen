"""What each video has cost. Every paid call (Claude, ElevenLabs, fal.ai) is added to the project's costs.json
as it happens, so a video's spend can be totalled, each job can say what it cost, and the estimates can use
measured amounts instead of guesses.

A Claude call does not know its project, so the command line and the web UI wrap each run in
charged_to(project); calls made outside a project (topic ideas, say) go to costs.json in the projects folder.
Narration is kept in characters and priced when shown, with ELEVENLABS_COST_PER_1K, since a plan's price
per character is the creator's own figure.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path

from . import config, common


COSTS_FILE = "costs.json"
# What each kind of paid call is for, as a video's spend lists it
TASK_LABELS = {
    "write": "Writing the script", "plan": "Planning visuals for your script",
    "research": "Fact-check research (with web search)", "factcheck": "Fact-check fixes",
    "pick": "Picking visuals from previews", "chapters": "Chapters", "extras": "On-screen text and charts",
    "translate": "Translations", "topics": "Topic ideas", "narrate": "Narration", "prompts": "AI image prompts",
    "direction": "Transitions and picture motion", "music": "Music pauses", "smoke": "Live check of the services",
    "image": "AI images", "video": "AI video clips", "assistant": "Assistant", "draw": "Drawings for scenes",
    "description": "Video description", "scene3d": "3D scenes rendered",
}
LOCAL_SERVICE = "This computer"   # work done here at no cost (Kokoro's voices read locally, TASK-099): kept for its count
SERVICES = ("Claude", "ElevenLabs", "fal.ai", LOCAL_SERVICE)

_project: ContextVar[Path | None] = ContextVar("cost_project", default=None)
_job: ContextVar[str | None] = ContextVar("cost_job", default=None)
_lock = threading.Lock()


@contextmanager
def charged_to(project: Path | None, job: str | None = None):
    """Record the paid calls made inside this block (in this thread) for this project and job."""
    tokens = _project.set(project), _job.set(job)
    try:
        yield
    finally:
        _project.reset(tokens[0])
        _job.reset(tokens[1])


def ledger_path(project: Path | None) -> Path:
    return Path(project or config.PROJECTS_DIR) / COSTS_FILE


def load_costs(project: Path | None) -> list[dict]:
    """The calls recorded for a project (None: those made outside any project); [] if there are none or the
    file cannot be read."""
    path = ledger_path(project)
    try:
        return list(common.load_json(path)["entries"]) if path.exists() else []
    except (OSError, ValueError, KeyError, TypeError):
        return []


def record_cost(service: str, task: str, what: str, usd: float | None = None, project: Path | None = None,
                **details) -> None:
    """Add one paid call to the ledger of `project`, or of the project set with charged_to. It never raises:
    the money is spent either way, and the work it paid for must go on."""
    project = project or _project.get()
    entry = {"at": datetime.now().isoformat(timespec="seconds"), "service": service, "task": task, "what": what,
             "usd": None if usd is None else round(usd, 6), **details}
    if _job.get():
        entry["job"] = _job.get()
    path = ledger_path(project)
    try:
        with _lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            data = common.load_json(path) if path.exists() else {"entries": []}
            data["entries"].append(entry)
            common.save_json(path, data)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        common.log(f"Note: the cost of this call could not be recorded in {path} ({type(e).__name__}: {e})")


def all_costs(outside: bool = True) -> list[dict]:
    """Every recorded call: each project's, and (unless outside=False) those made outside a project."""
    out = load_costs(None) if outside else []
    if config.PROJECTS_DIR.is_dir():
        for d in sorted(config.PROJECTS_DIR.iterdir()):
            if d.is_dir() and (d / COSTS_FILE).exists():
                out += load_costs(d)
    return out


def entry_usd(entry: dict) -> float | None:
    """A call's cost in USD: as recorded, or for narration from the ElevenLabs price now set (None if unset)."""
    if entry.get("service") == "ElevenLabs" and entry.get("usd") is None and "seconds" not in entry:
        price = config.ELEVENLABS_COST_PER_1K
        return entry.get("characters", 0) / 1000 * price if price > 0 else None
    return entry.get("usd")


def cost_summary(entries: list[dict]) -> dict:
    """Totals of these calls: USD of everything with a price, ElevenLabs characters, web searches, and a row
    per service and per kind of call."""
    services, rows = {}, {}
    total = 0.0
    for e in entries:
        usd = entry_usd(e)
        for key, bucket in ((e.get("service"), services), ((e.get("service"), e.get("task")), rows)):
            row = bucket.setdefault(key, {"calls": 0, "usd": 0.0, "characters": 0, "searches": 0, "unpriced": 0, "frames": 0})
            row["calls"] += 1
            row["frames"] += int(e.get("frames") or 0) if e.get("task") == "scene3d" else 0
            row["characters"] += int(e.get("characters") or 0)
            row["searches"] += int(e.get("searches") or 0)
            if usd is None:
                row["unpriced"] += 1
            else:
                row["usd"] += usd
        total += usd or 0
    service_list = [dict(v, service=k, usd=round(v["usd"], 4)) for k, v in services.items()]
    service_list.sort(key=lambda s: SERVICES.index(s["service"]) if s["service"] in SERVICES else len(SERVICES))
    task_list = [dict(v, service=k[0], task=k[1], label=TASK_LABELS.get(k[1], k[1] or "Other"), usd=round(v["usd"], 4))
                 for k, v in rows.items()]
    task_list.sort(key=lambda t: (-t["usd"], -t["characters"]))
    return {"usd": round(total, 4), "calls": len(entries),
            "characters": sum(s["characters"] for s in service_list if s["service"] == "ElevenLabs"),
            "searches": sum(s["searches"] for s in service_list),
            "unpriced": sum(s["unpriced"] for s in service_list if s["service"] != "ElevenLabs"),
            "elevenlabs_priced": config.ELEVENLABS_COST_PER_1K > 0,
            "services": service_list, "tasks": task_list}


def usd_text(usd: float) -> str:
    # (to the cent, half a cent rounded up as an estimate says it: $0.075 is "$0.08", not "$0.07", TASK-146)
    return "under $0.01" if 0 < usd < 0.005 else f"${usd + 1e-9:,.2f}"


def describe_costs(summary: dict) -> str:
    """One line, e.g. "$0.31: Claude $0.21 (12 calls, 8 web searches), fal.ai $0.10 (2 calls) and 5,432 ElevenLabs
    characters". Empty when nothing was spent."""
    if not summary["calls"]:
        return ""
    parts, characters, here = [], "", ""
    for s in summary["services"]:
        if s["service"] == LOCAL_SERVICE:   # (free: told by its characters and its 3D frames, not as a price)
            here = " and ".join(text for count, text in (
                (s["characters"], f"{s['characters']:,} characters read on this computer (free)"),
                (s["frames"], f"{s['frames']:,} 3D frames rendered on this computer (free)")) if count)
            continue
        if s["service"] == "ElevenLabs" and not summary["elevenlabs_priced"]:
            characters = f"{s['characters']:,} ElevenLabs characters"
            continue
        if s["service"] == "ElevenLabs":
            detail = f"{s['characters']:,} characters"
        else:
            detail = f"{s['calls']} call{'s' if s['calls'] != 1 else ''}"
            if s["searches"]:
                detail += f", {s['searches']} web search{'es' if s['searches'] != 1 else ''}"
        parts.append(f"{s['service']} {usd_text(s['usd'])} ({detail})")
    text = f"{usd_text(summary['usd'])}: {', '.join(parts)}" if parts else ""
    for more in (characters, here):
        if more:
            text = f"{text} and {more}" if text else more
    if summary["unpriced"]:
        text += f" ({summary['unpriced']} Claude call(s) with a model that has no price here)"
    return text


def measured_cost(task: str, model: str, entries: list[dict] | None = None, last: int = 10) -> float | None:
    """The average cost of the latest recorded Claude calls of this kind with this model; None if there are none."""
    found = sorted((e for e in (all_costs() if entries is None else entries)
                    if e.get("service") == "Claude" and e.get("task") == task and e.get("model") == model
                    and e.get("usd") is not None), key=lambda e: e.get("at", ""))[-last:]
    return sum(e["usd"] for e in found) / len(found) if found else None
