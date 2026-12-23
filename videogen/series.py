"""Series (TASK-148): a named group of videos in an order, each an episode with its number.

A limited series plans a number of episodes ("Episode 3 of 8", complete when all are there); a full series goes on
with no set end ("Episode 3"). A video of either kind, one made from a script or an animation, can be an episode,
of one series at a time.

Every series is kept in one file beside the videos' folders (series.json in PROJECTS_DIR), so the series travel
with the videos. A series knows its episodes by their folder names, and a video's own files say nothing of it:
joining a series, leaving it or deleting it never changes a video.
"""

from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path

from . import config, common


SERIES_FILE = "series.json"
SERIES_KINDS = {"limited": "Limited series", "ongoing": "Full series"}
SERIES_MAX_EPISODES = 500   # the most episodes a limited series may plan
SERIES_LOCK = threading.RLock()   # (the web UI answers on several threads: one change to the file at a time)


def series_path() -> Path:
    return Path(config.PROJECTS_DIR) / SERIES_FILE


def _series_file(path: Path) -> tuple[list, bool]:
    """The list of series the file holds, and whether the file could be read as one: no file is an empty list that
    was read; a file that is not JSON, or that holds no list of series, is an empty list that was not."""
    if not path.exists():
        return [], True
    try:
        data = common.load_json(path)
    except (ValueError, OSError):
        return [], False
    items = data.get("series") if isinstance(data, dict) else None
    return (items, True) if isinstance(items, list) else ([], False)


def series_problem() -> str | None:
    """What the Series page says when the file of the series is there and cannot be read (None: nothing is wrong)."""
    if _series_file(series_path())[1]:
        return None
    return (f"{SERIES_FILE} in the folder of your videos could not be read, so the series it holds are not shown. "
            "When a series is next made or changed it is kept under another name beside it, not written over. "
            "Your videos are not touched.")


def load_series() -> list[dict]:
    """Every series, in the order they were made: {"id", "name", "kind", "planned", "about", "episodes", "created"}.
    [] when there is none or the file cannot be read (series_problem says so, and save_series keeps such a file). A
    file changed by hand is made safe as it is read: a video is an episode once (of the first series that names
    it), and a limited series plans at least what it has."""
    out, taken, ids = [], set(), set()
    for s in _series_file(series_path())[0]:
        if not isinstance(s, dict) or not s.get("id") or not str(s.get("name") or "").strip() or str(s["id"]) in ids:
            continue
        ids.add(str(s["id"]))
        episodes = []
        for slug in s.get("episodes") if isinstance(s.get("episodes"), list) else []:
            if isinstance(slug, str) and slug and slug not in taken:
                taken.add(slug)
                episodes.append(slug)
        kind = s.get("kind") if s.get("kind") in SERIES_KINDS else "ongoing"
        planned = None
        if kind == "limited":
            asked = s.get("planned")
            planned = max(asked if isinstance(asked, int) and not isinstance(asked, bool) else 0, len(episodes), 1)
        out.append({"id": str(s["id"]), "name": str(s["name"]).strip(), "kind": kind, "planned": planned,
                    "about": str(s.get("about") or ""), "episodes": episodes, "created": s.get("created")})
    return out


def save_series(items: list[dict]) -> None:
    """Write the series. A file that is there and could not be read is kept under another name first: it may hold
    series that a mistake in it hides, and writing over it would lose them."""
    path = series_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if not _series_file(path)[1]:
        common.log(f"{SERIES_FILE} could not be read and is kept as {common.set_aside(path).name}")
    common.save_json(path, {"series": items})


def find_series(series_id, items: list[dict] | None = None) -> dict | None:
    return next((s for s in (load_series() if items is None else items) if s["id"] == series_id), None)


def series_of(slug: str, items: list[dict] | None = None) -> dict | None:
    """The series the video is an episode of (None: none)."""
    return next((s for s in (load_series() if items is None else items) if slug in s["episodes"]), None)


def series_full(s: dict) -> bool:
    """A limited series that has every episode it plans (a full series is never full: it has no end)."""
    return s["kind"] == "limited" and len(s["episodes"]) >= (s.get("planned") or 0)


def episode_label(number: int, s: dict) -> str:
    """ "Episode 3 of 8" in a limited series, "Episode 3" in a full one."""
    return f"Episode {number} of {s['planned']}" if s["kind"] == "limited" and s.get("planned") else f"Episode {number}"


def episode_facts(slug: str, items: list[dict] | None = None) -> dict | None:
    """What a video's page and its card say of its series (None when it is in none): the series' id, name and
    kind, the video's episode number, how many episodes the series plans (None: no set end) and has, and the
    label ("Episode 3 of 8")."""
    s = series_of(slug, items)
    if not s:
        return None
    number = s["episodes"].index(slug) + 1
    return {"id": s["id"], "name": s["name"], "kind": s["kind"], "episode": number, "planned": s["planned"],
            "count": len(s["episodes"]), "label": episode_label(number, s)}


def clean_series(data: dict, old: dict | None = None, others: list[dict] | tuple = ()) -> dict:
    """A series as the creator wrote it, checked: its name, its kind, how many episodes a limited one plans and
    a line about it. `old` is the series being changed (what `data` leaves out stays as it was); `others` are the
    other series, whose names it may not take."""
    old = old or {}

    def given(key):
        return data[key] if data.get(key) is not None else old.get(key)
    name = " ".join(str(given("name") or "").split())
    if not name:
        raise ValueError("Give the series a name")
    if len(name) > 80:
        raise ValueError("The series' name is longer than 80 characters")
    if any(o["name"].casefold() == name.casefold() for o in others):
        raise ValueError(f"There is already a series named “{name}”")
    kind = str(given("kind") or "ongoing")
    if kind not in SERIES_KINDS:
        raise ValueError("A series is limited (a set number of episodes) or ongoing (no set end)")
    about = " ".join(str(given("about") or "").split())
    if len(about) > 300:
        raise ValueError("The line about the series is longer than 300 characters")
    planned = None
    if kind == "limited":
        asked = given("planned")   # (a whole number, as the page sends it or as it was typed)
        if isinstance(asked, str) and asked.strip().isdigit():
            planned = int(asked)
        elif isinstance(asked, float) and asked.is_integer():
            planned = int(asked)
        elif isinstance(asked, int) and not isinstance(asked, bool):
            planned = asked
        if planned is None or not 1 <= planned <= SERIES_MAX_EPISODES:
            raise ValueError(f"Say how many episodes the limited series has: 1 to {SERIES_MAX_EPISODES}")
        have = len(old.get("episodes") or [])
        if planned < have:
            raise ValueError(f"“{name}” already has {have} episodes: plan at least {have}, or take some out first")
    return {"name": name, "kind": kind, "planned": planned, "about": about}


def create_series(data: dict) -> dict:
    """A new series with no episodes yet. Its id is made from its name and never changes (a rename keeps it)."""
    with SERIES_LOCK:
        items = load_series()
        fields = clean_series(data, None, items)
        base = common.slugify(fields["name"], 40)
        sid, n = base, 1
        while any(o["id"] == sid for o in items):
            n += 1
            sid = f"{base}-{n}"
        s = dict(fields, id=sid, episodes=[], created=datetime.now().isoformat(timespec="seconds"))
        save_series(items + [s])
        return s


def update_series(series_id: str, data: dict) -> dict:
    """Change a series: its name, kind, planned number and line, and with "episodes" the order of its episodes,
    which must be the episodes it has, each once."""
    with SERIES_LOCK:
        items = load_series()
        s = find_series(series_id, items)
        if not s:
            raise ValueError("That series no longer exists")
        fields = clean_series(data, s, [o for o in items if o is not s])
        order = data.get("episodes")
        if order is not None:
            if not isinstance(order, list) or not all(isinstance(x, str) for x in order) \
                    or len(order) != len(s["episodes"]) or set(order) != set(s["episodes"]):
                raise ValueError("The new order must be the series' own episodes, each once. "
                                 "The series changed meanwhile: load the page again.")
            s["episodes"] = list(order)
        s.update(fields)
        save_series(items)
        return s


def delete_series(series_id: str) -> dict:
    """Delete a series. Its videos are kept as they are: they are only no longer its episodes."""
    with SERIES_LOCK:
        items = load_series()
        s = find_series(series_id, items)
        if not s:
            raise ValueError("That series no longer exists")
        save_series([o for o in items if o is not s])
        return s


def set_series(slug: str, series_id: str | None, position: int | None = None) -> dict | None:
    """Make the video an episode of the series: its last one, or number `position` (counted from 1). It leaves
    the series it was in. With no series it only leaves. Returns the series it is in now (None: none). Refused
    when a limited series already has every episode it plans."""
    with SERIES_LOCK:
        items = load_series()
        target = find_series(series_id, items) if series_id else None
        if series_id and not target:
            raise ValueError("That series no longer exists")
        was = series_of(slug, items)
        if target is not None and was is target and position is None:
            return target
        if target is not None and was is not target and series_full(target):
            n = target["planned"]
            raise ValueError(f"“{target['name']}” is a limited series of {n} episode{'' if n == 1 else 's'} and has "
                             f"{'it' if n == 1 else 'them all'}. Plan more episodes for it, or take one out first.")
        if position is not None and (isinstance(position, bool) or not isinstance(position, int) or position < 1):
            raise ValueError("An episode's number is 1 or more")
        if was:
            was["episodes"].remove(slug)
        if target is not None:
            at = len(target["episodes"]) if position is None else min(position - 1, len(target["episodes"]))
            target["episodes"].insert(at, slug)
        if was or target is not None:
            save_series(items)
        return target
