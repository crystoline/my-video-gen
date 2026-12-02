"""The shared library (docs/EDITOR_PRD.md FR-E12, FR-E13 and FR-E36): characters saved from one video's edit and
finished exports saved as rendered clips, each added to another video's edit. The library is a folder
(config.LIBRARY_DIR, `library/` beside `projects/` unless .env says otherwise) holding index.json, one file per
item and thumbs/.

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
LIBRARY_KINDS = {"character": "Character", "render": "Rendered clip", "rig": "Character rig"}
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


def _save_picture(project: Path, asset: dict, name: str) -> dict:
    """A picture of the edit copied into the library with a thumbnail (save_character's plain case)."""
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
    return item


def _rig_thumbnail(project: Path, doc: dict, rig: dict, dest: Path) -> None:
    """The rig at rest, its parts pasted back to front at their places in the box, shrunk to THUMB_SIZE."""
    from PIL import Image
    scale = THUMB_SIZE / max(rig["width"], rig["height"])
    canvas = Image.new("RGBA", (max(1, round(rig["width"] * scale)), max(1, round(rig["height"] * scale))), (0, 0, 0, 0))
    for part in rig["parts"]:
        with Image.open(project / doc["assets"][part["asset"]]["file"]) as img:
            img = img.convert("RGBA")
            pw = max(1, round(part["w"] / 100 * canvas.width))
            ph = max(1, round(pw * img.height / img.width))
            img = img.resize((pw, ph), Image.BILINEAR)
        layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        layer.paste(img, (round(part["x"] / 100 * canvas.width - pw / 2), round(part["y"] / 100 * canvas.height - ph / 2)))
        canvas = Image.alpha_composite(canvas, layer)
    dest.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(dest, "PNG")


def _save_rig(project: Path, doc: dict, rig: dict, name: str) -> dict:
    """A character rig copied into the library: every part's picture (as <item>-<part>.png, a mouth's other shapes
    as <item>-<part>-<shape>.png), the parts with their places, pivots, parents, shapes and provenance, the saved
    poses, and a thumbnail of the rig at rest."""
    for part in rig["parts"]:
        for aid in (part["asset"], *(part.get("shapes") or {}).values()):
            a = doc["assets"].get(aid) or {}
            if not a.get("file") or not (project / a["file"]).is_file():
                raise ValueError(f"The picture of the part {part.get('name') or part['id']} is missing from the video's folder")
    item_id = f"lib-{editor.new_id()}"
    with _library_lock:
        index = library_index()
        lib = library_dir()
        lib.mkdir(parents=True, exist_ok=True)
        copied, parts = [], []
        try:
            def copy_out(aid: str, stem: str) -> dict:   # one picture into the library, described for the index
                a = doc["assets"][aid]
                src = project / a["file"]
                dest = lib / f"{stem}{src.suffix.lower()}"
                shutil.copy2(src, dest)
                copied.append(dest)
                return {"file": dest.name, "width": a.get("width"), "height": a.get("height"),
                        "alpha": bool(a.get("alpha")), "prov": dict(a.get("prov") or {})}

            for part in rig["parts"]:
                shapes = {shape: copy_out(aid, f"{item_id}-{part['id']}-{shape}")
                          for shape, aid in (part.get("shapes") or {}).items()}
                parts.append({k: part.get(k) for k in ("id", "name", "x", "y", "w", "px", "py", "parent")}
                             | copy_out(part["asset"], f"{item_id}-{part['id']}") | ({"shapes": shapes} if shapes else {}))
            thumb = lib / THUMBS_DIR / f"{item_id}.png"
            _rig_thumbnail(project, doc, rig, thumb)
        except Exception as e:   # a picture Pillow could not read: nothing is kept
            for path in copied:
                path.unlink(missing_ok=True)
            raise ValueError(f"Could not read the character's pictures ({type(e).__name__})") from None
        item = {"id": item_id, "kind": "rig", "name": name or rig.get("name") or "Character", "file": None,
                "files": {p["id"]: p["file"] for p in parts}
                | {f"{p['id']}.{s}": d["file"] for p in parts for s, d in (p.get("shapes") or {}).items()},
                "thumb": f"{THUMBS_DIR}/{thumb.name}",
                "width": rig.get("width"), "height": rig.get("height"), "alpha": True, "frames": None,
                "parts": parts, "poses": dict(rig.get("poses") or {}), "note": "", "project": project.name,
                "project_title": _project_title(project), "prov": dict(rig.get("prov") or {}),
                "created": datetime.now().isoformat(timespec="seconds")}
        index.append(item)
        save_library_index(index)
    return item


def _add_rig(project: Path, item: dict) -> tuple[str, dict]:
    """A library rig into a project: each part's picture copied in as the video's own image asset (with the part's
    provenance and the library id), then the rig asset pointing at those copies, with the saved poses."""
    lib = library_dir()
    for part in item.get("parts") or []:
        for pic in (part, *(part.get("shapes") or {}).values()):
            if not pic.get("file") or not (lib / pic["file"]).is_file():
                raise ValueError(f"The library file for a part of {item.get('name') or item['id']} is missing")
    with editor.editor_lock(project):
        doc = editor.load_document(project)
        if doc is None:
            raise ValueError("This video has no edit yet; open the editor first")
        dest_dir = project / editor.EDITOR_DIR / "media"
        dest_dir.mkdir(parents=True, exist_ok=True)
        origin = item.get("project_title") or item.get("project") or "the library"
        def copy_in(pic: dict, name: str) -> str:   # one library picture into the video as its own image asset
            src = lib / pic["file"]
            aid = editor.new_id()
            dest = dest_dir / f"{aid}{src.suffix.lower()}"
            shutil.copy2(src, dest)
            try:
                asset = editor.describe_asset(dest, "image", name)
            except Exception as e:
                dest.unlink(missing_ok=True)
                raise ValueError(f"Could not read a part of {item['name']} ({type(e).__name__}: {str(e)[:120]})") from None
            asset["file"] = dest.relative_to(project).as_posix()
            asset["meta"] = f"Part of {item['name']} · from {origin}"
            asset["prov"] = dict(pic.get("prov") or {}, library=item["id"], from_project=item.get("project"))
            doc["assets"][aid] = asset
            return aid

        parts = []
        for part in item["parts"]:
            label = f"{item['name']} · {part.get('name') or part['id']}"
            shapes = {shape: copy_in(pic, f"{label} · {shape}") for shape, pic in (part.get("shapes") or {}).items()}
            parts.append({k: part.get(k) for k in ("id", "name", "x", "y", "w", "px", "py", "parent")}
                         | {"asset": copy_in(part, label)} | ({"shapes": shapes} if shapes else {}))
        rid = editor.new_id()
        doc["assets"][rid] = {"kind": "rig", "file": "", "name": item["name"], "width": item.get("width"),
                              "height": item.get("height"), "alpha": True, "meta": editor.rig_meta(len(parts), f"from {origin}"),
                              "parts": parts, "poses": dict(item.get("poses") or {}),
                              "prov": dict(item.get("prov") or {}, library=item["id"], from_project=item.get("project"))}
        doc = editor.save_document(project, doc, None)
    return rid, doc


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
        if asset["kind"] == "rig":
            item = _save_rig(project, doc, asset, name)
        elif asset["kind"] != "image":
            raise ValueError("Only a picture or a character rig can be saved as a character")
        else:
            item = _save_picture(project, asset, name)
        item_id = item["id"]
        changed = False
        for c in doc["clips"]:
            if c["track"] == "char" and (c["id"] == clip_id or c.get("asset") == aid):
                c["saved"] = item_id
                changed = True
        saved = editor.save_document(project, doc, None) if changed else None
    common.log(f"Library: saved {item['name']} ({item_id}) from {project.name}")
    return item, saved


def save_render(project: Path, export_id: str, name: str = "") -> tuple[dict, dict]:
    """Save a finished export as a rendered clip: video.mp4 (picture and sound) copied into the library with a
    thumbnail from the export's frame, its layout, length and size, the credits of the clips it contains (from the
    snapshot) and which video it came from. An export that used AI media says so in the item's provenance, so a
    video using the clip discloses it too. The export record notes the library id (`library`), so the dialog reads
    Saved to library; saving the same export again returns its item. Returns the item and the export record."""
    project = Path(project)
    record = editor.load_export(project, export_id)
    if not record:
        raise ValueError("Unknown export")
    if record.get("status") != "done":
        raise ValueError("Only a finished export can be saved to the library")
    folder = editor.export_dir(project, export_id)
    src = folder / "video.mp4"
    if not src.is_file():
        raise ValueError("The export's video file is missing")
    with _library_lock:
        index = library_index()   # read first: a damaged index stops the save before any file is copied
        existing = next((it for it in index if it.get("id") == record.get("library")), None)
        if existing:
            return dict(existing), record
        title = _project_title(project)
        name = " ".join(str(name or "").split())[:80] or f"{title} · {record.get('name') or export_id}"[:80]
        snapshot = folder / "snapshot.json"
        doc = common.load_json(snapshot) if snapshot.exists() else None
        credits = editor.export_credits(doc, record["first"], record["last"]) if doc else []
        item_id = f"lib-{editor.new_id()}"
        lib = library_dir()
        lib.mkdir(parents=True, exist_ok=True)
        dest = lib / f"{item_id}.mp4"
        shutil.copy2(src, dest)
        try:
            info = editor.probe_media(dest)
        except Exception as e:
            dest.unlink(missing_ok=True)
            raise ValueError(f"Could not read the export's video ({type(e).__name__})") from None
        thumb = lib / THUMBS_DIR / f"{item_id}.png"
        try:
            _thumbnail(folder / "thumbnail.jpg", thumb)
        except Exception:   # no frame to show: the item lists without a picture
            thumb = None
        prov = {"text": f"Rendered from {title} · r{record.get('rev', 0)}", "provider": "MyVideoGen", "chosen": "render",
                "credit": "; ".join(c["credit"] or c["provenance"] for c in credits if c["credit"] or c["provenance"]),
                "credits": credits, "export": export_id, "rev": record.get("rev", 0)}
        if record.get("uses_ai"):
            prov["ai"] = {"render": True, "export": export_id}
        item = {"id": item_id, "kind": "render", "name": name, "file": dest.name,
                "thumb": f"{THUMBS_DIR}/{thumb.name}" if thumb else None, "width": info["width"], "height": info["height"],
                "alpha": False, "audio": bool(info["audio"]), "frames": record.get("frames"), "seconds": record.get("seconds"),
                "layout": record.get("layout"), "captions": bool(record.get("captions")), "note": "", "project": project.name,
                "project_title": title, "export": export_id, "rev": record.get("rev", 0), "prov": prov,
                "created": datetime.now().isoformat(timespec="seconds")}
        index.append(item)
        save_library_index(index)
    record["library"] = item_id
    editor.save_export(project, record)
    common.log(f"Library: saved {item['name']} ({item_id}) from {project.name}")
    return item, record


def add_library_item(project: Path, item_id: str) -> tuple[str, dict]:
    """Copy a library item into the project's editor/media/ and add it to the document as an asset (a new
    revision) with the item's provenance, the library id and the video it came from. Returns the asset id and
    the saved document."""
    project = Path(project)
    with _library_lock:
        item = library_item(item_id)
        if not item:
            raise ValueError("That library item no longer exists")
        if item.get("kind") == "rig":
            return _add_rig(project, item)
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
            if item.get("frames") and asset.get("frames"):   # a render is exactly as long as its export
                asset["frames"] = min(asset["frames"], int(item["frames"]))
            length = f" · {editor.clock_text(asset['frames'])}" if asset.get("frames") else ""
            asset["meta"] = (f"{LIBRARY_KINDS.get(item['kind'], 'Item')}{length} · from "
                             f"{item.get('project_title') or item.get('project') or 'the library'}")
            asset["prov"] = dict(item.get("prov") or {}, library=item_id, from_project=item.get("project"))
            doc["assets"][aid] = asset
            doc = editor.save_document(project, doc, None)
    editor.start_derived(project, aid, kind)   # a render's proxy for the preview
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
        for rel in (item.get("files") or {}).values():   # a rig's parts
            if rel:
                (library_dir() / rel).unlink(missing_ok=True)
    common.log(f"Library: removed {item.get('name') or item_id} ({item_id})")
    return library_items()
