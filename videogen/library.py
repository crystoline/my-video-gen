"""The shared library (docs/EDITOR_PRD.md FR-E12, FR-E13 and FR-E36): characters saved from one video's edit and
added to another's, and rendered clips later (TASK-039). The library is a folder (config.LIBRARY_DIR, `library/`
beside `projects/` unless .env says otherwise) holding index.json, one file per item and thumbs/.

A project never references a library file: adding an item copies it into the project's editor/media/ with the
item's provenance, so the edit reopens after the library entry or the source video is gone.
"""

from __future__ import annotations

import shutil
import threading
from datetime import datetime
from pathlib import Path

from . import common, config, editor

INDEX_FILE = "index.json"
THUMBS_DIR = "thumbs"
LIBRARY_KINDS = {"character": "Character", "render": "Rendered clip"}
THUMB_SIZE = 192       # a thumbnail's longer side, in pixels
NO_ALPHA_NOTE = "No transparency: the picture keeps its background (background removal is later work)"

_library_lock = threading.RLock()


def library_dir() -> Path:
    return Path(config.LIBRARY_DIR)


def library_index() -> list[dict]:
    """Every item as index.json records it (ValueError when the file is damaged, so nothing overwrites it)."""
    path = library_dir() / INDEX_FILE
    if not path.exists():
        return []
    try:
        items = common.load_json(path)
    except ValueError:
        raise ValueError(f"The library's index ({path}) is not valid JSON; fix or remove it") from None
    return [it for it in items if isinstance(it, dict) and it.get("id")] if isinstance(items, list) else []


def save_library_index(items: list[dict]) -> None:
    library_dir().mkdir(parents=True, exist_ok=True)
    common.save_json(library_dir() / INDEX_FILE, items)


def library_items(kind: str | None = None) -> list[dict]:
    """The library's items, newest first, optionally of one kind (character or render)."""
    out = [dict(it) for it in library_index() if kind is None or it.get("kind") == kind]
    out.sort(key=lambda it: it.get("created") or "", reverse=True)
    return out


def library_item(item_id: str) -> dict | None:
    return next((dict(it) for it in library_index() if it.get("id") == item_id), None)


def library_item_path(item: dict, key: str = "file") -> Path | None:
    """Where an item's file ("file") or thumbnail ("thumb") is, or None when the item has none."""
    rel = item.get(key)
    return library_dir() / rel if rel else None


def library_path(rel: str) -> Path | None:
    """A file inside the library folder for the browser; None when the path leaves the folder or is not a file."""
    root = library_dir().resolve()
    path = (root / rel).resolve()
    return path if root in path.parents and path.is_file() else None


def _thumbnail(src: Path, dest: Path) -> None:
    from PIL import Image
    with Image.open(src) as img:
        small = img.convert("RGBA")
        small.thumbnail((THUMB_SIZE, THUMB_SIZE))
        dest.parent.mkdir(parents=True, exist_ok=True)
        small.save(dest, "PNG")


def _project_title(project: Path) -> str:
    meta = common.load_meta(project)
    script = project / "script.json"
    title = ""
    if script.exists():
        try:
            title = str(common.load_json(script).get("title") or "")
        except (ValueError, AttributeError):
            title = ""
    return " ".join((title or str(meta.get("topic") or project.name)).split())[:120]


def save_character(project: Path, aid: str, name: str, clip_id: str | None = None) -> tuple[dict, dict | None]:
    """Save a picture of the project's edit as a character: the file copied into the library with a thumbnail,
    its size, transparency and provenance, and which video it came from. A picture without transparency is saved
    as it is, with a note. Every Characters clip that shows the picture (and the clip named) records the library
    id as `saved`, as a new revision. Returns the item and the saved document (None when no clip changed)."""
    project = Path(project)
    name = " ".join(str(name or "").split())[:80]
    with editor.editor_lock(project):
        doc = editor.load_document(project)
        if doc is None:
            raise ValueError("This video has no edit yet")
        asset = doc["assets"].get(aid)
        if not asset:
            raise ValueError("That picture is no longer in the edit")
        if asset["kind"] != "image":
            raise ValueError("Only a picture can be saved as a character")
        src = project / asset["file"]
        if not src.is_file():
            raise ValueError(f"The file {asset['file']} is missing from the video's folder")
        item_id = f"lib-{editor.new_id()}"
        with _library_lock:
            index = library_index()   # read first: a damaged index stops the save before any file is copied
            lib = library_dir()
            lib.mkdir(parents=True, exist_ok=True)
            dest = lib / f"{item_id}{src.suffix.lower()}"
            shutil.copy2(src, dest)
            thumb = lib / THUMBS_DIR / f"{item_id}.png"
            try:
                _thumbnail(dest, thumb)
            except Exception as e:   # Pillow could not read it: nothing is kept
                dest.unlink(missing_ok=True)
                raise ValueError(f"Could not read the picture ({type(e).__name__})") from None
            alpha = bool(asset.get("alpha"))
            item = {"id": item_id, "kind": "character", "name": name or asset.get("name") or "Character",
                    "file": dest.name, "thumb": f"{THUMBS_DIR}/{thumb.name}", "width": asset.get("width"),
                    "height": asset.get("height"), "alpha": alpha, "frames": None,
                    "note": "" if alpha else NO_ALPHA_NOTE, "project": project.name,
                    "project_title": _project_title(project), "prov": dict(asset.get("prov") or {}),
                    "created": datetime.now().isoformat(timespec="seconds")}
            index.append(item)
            save_library_index(index)
        changed = False
        for c in doc["clips"]:
            if c["track"] == "char" and (c["id"] == clip_id or c.get("asset") == aid):
                c["saved"] = item_id
                changed = True
        saved = editor.save_document(project, doc, None) if changed else None
    common.log(f"Library: saved {item['name']} ({item_id}) from {project.name}")
    return item, saved


def add_library_item(project: Path, item_id: str) -> tuple[str, dict]:
    """Copy a library item into the project's editor/media/ and add it to the document as an asset (a new
    revision) with the item's provenance, the library id and the video it came from. Returns the asset id and
    the saved document."""
    project = Path(project)
    with _library_lock:
        item = library_item(item_id)
        if not item:
            raise ValueError("That library item no longer exists")
        src = library_item_path(item)
        if not src or not src.is_file():
            raise ValueError(f"The library file for {item.get('name') or item_id} is missing")
        kind = editor.media_kind(src)
        if not kind:
            raise ValueError(f"The library file {src.name} is not a picture, clip or sound")
        with editor.editor_lock(project):
            doc = editor.load_document(project)
            if doc is None:
                raise ValueError("This video has no edit yet; open the editor first")
            aid = editor.new_id()
            dest_dir = project / editor.EDITOR_DIR / "media"
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / f"{aid}{src.suffix.lower()}"
            shutil.copy2(src, dest)
            try:
                asset = editor.describe_asset(dest, kind, item["name"])
            except Exception as e:
                dest.unlink(missing_ok=True)
                raise ValueError(f"Could not read {item['name']} ({type(e).__name__}: {str(e)[:120]})") from None
            asset["file"] = dest.relative_to(project).as_posix()
            asset["meta"] = f"{LIBRARY_KINDS.get(item['kind'], 'Item')} · from {item.get('project_title') or item.get('project') or 'the library'}"
            asset["prov"] = dict(item.get("prov") or {}, library=item_id, from_project=item.get("project"))
            doc["assets"][aid] = asset
            doc = editor.save_document(project, doc, None)
    return aid, doc


def remove_library_item(item_id: str) -> list[dict]:
    """Delete a library item and its files. Videos that added it keep their own copies."""
    with _library_lock:
        index = library_index()
        item = next((it for it in index if it.get("id") == item_id), None)
        if not item:
            raise ValueError("That library item no longer exists")
        index.remove(item)
        save_library_index(index)
        for key in ("file", "thumb"):
            path = library_item_path(item, key)
            if path:
                path.unlink(missing_ok=True)
    common.log(f"Library: removed {item.get('name') or item_id} ({item_id})")
    return library_items()
