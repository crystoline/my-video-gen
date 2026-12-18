"""The shared library (docs/EDITOR_PRD.md FR-E12, FR-E13, FR-E36 and FR-E47): characters saved from one video's edit
and finished exports saved as rendered clips, each added to another video's edit, and whole edits saved as templates
that a new video starts from. The library is a folder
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

from . import common, config, drawing, editor, scene3d

INDEX_FILE = "index.json"
THUMBS_DIR = "thumbs"
LIBRARY_KINDS = {"character": "Character", "render": "Rendered clip", "rig": "Character rig", "template": "Template",
                 "model": "3D character"}
THUMB_SIZE = 192       # a thumbnail's longer side, in pixels
NO_ALPHA_NOTE = "No transparency: the picture keeps its background (background removal is later work)"
DRAWING_SUFFIX = ".drawing.json"   # beside an item that was drawn in the app: the drawing, for the drawing tool
MODEL_SUFFIX = ".model.json"       # beside a 3D character: what Blender read in it (its clips, expressions and size)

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


def _voice_of(thing: dict) -> dict:
    """A character's voice to keep beside it (TASK-081): {"voice": {id, name}} when it has one, else {}."""
    v = thing.get("voice") if isinstance(thing.get("voice"), dict) else {}
    return {"voice": {"id": str(v["id"]), "name": str(v.get("name") or "")}} if v.get("id") else {}


def set_item_voice(item_id: str, voice_id: str, name: str = "") -> dict:
    """A library character's voice (a picture, a rig or a 3D character), as the edit keeps it for the next video; "" takes
    it away. Returns the item."""
    from . import channels
    value = channels.clean_voice(voice_id)
    with _library_lock:
        index = library_index()
        item = next((it for it in index if it.get("id") == item_id), None)
        if not item:
            raise ValueError("That library item no longer exists")
        if item.get("kind") not in ("character", "rig", "model"):
            raise ValueError("Only a character has a voice")
        if value:
            item["voice"] = {"id": value, "name": " ".join(str(name or "").split())[:80]}
        else:
            item.pop("voice", None)
        save_library_index(index)
    return dict(item)


def _drawing_of(project: Path, doc: dict, aid: str) -> dict | None:
    """The drawing behind a picture or a character that was drawn in the app, as the drawing tool opens it (a
    character with what the Inspector has changed since); None when it was not drawn there."""
    try:
        return drawing.kept_drawing(project, doc, aid)[1]
    except (ValueError, KeyError, TypeError):   # (not drawn here, or a kept drawing that cannot be read)
        return None


def _keep_drawing(stem: str, drawn: dict | None) -> dict:
    """A drawing written into the library as <stem>.drawing.json (TASK-104): {"drawing": its file name} for the
    item, or {} without a drawing. The caller holds the library's lock."""
    if not drawn:
        return {}
    path = library_dir() / f"{stem}{DRAWING_SUFFIX}"
    common.save_json(path, drawn)
    return {"drawing": path.name}


def _restore_drawing(project: Path, path: Path | None, aid: str) -> None:
    """A library drawing kept beside the video's edit under the asset's id there, so Edit drawing… opens it in
    this video too. Nothing happens without a readable drawing."""
    if not path or not path.is_file():
        return
    try:
        kept = common.load_json(path)
    except ValueError:
        return
    if isinstance(kept, dict):
        drawing.keep_drawn(project, aid, kept)


def _save_picture(project: Path, asset: dict, name: str, drawn: dict | None = None) -> dict:
    """A picture of the edit copied into the library with a thumbnail (save_character's plain case), and its
    drawing when it was drawn in the app."""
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
                "created": datetime.now().isoformat(timespec="seconds")} | _voice_of(asset) | _keep_drawing(item_id, drawn)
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


def _save_rig(project: Path, doc: dict, rig: dict, name: str, drawn: dict | None = None) -> dict:
    """A character rig copied into the library: every part's picture (as <item>-<part>.png, a mouth's other shapes
    as <item>-<part>-<shape>.png), the parts with their places, pivots, parents, shapes and provenance, the saved
    poses, a thumbnail of the rig at rest, and its drawing when it was drawn in the app."""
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
                "created": datetime.now().isoformat(timespec="seconds")} | _voice_of(rig) | _keep_drawing(item_id, drawn)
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
        doc["assets"][rid] = {"kind": "rig", "added": editor.now_stamp(), "file": "", "name": item["name"], "width": item.get("width"),
                              "height": item.get("height"), "alpha": True, "meta": editor.rig_meta(len(parts), f"from {origin}"),
                              "parts": parts, "poses": dict(item.get("poses") or {}),
                              "prov": dict(item.get("prov") or {}, library=item["id"], from_project=item.get("project"))
                              } | _voice_of(item)
        doc = editor.save_document(project, doc, None)
        _restore_drawing(project, library_item_path(item, "drawing"), rid)   # (the parts keep their ids)
    return rid, doc


def _save_model(project: Path, asset: dict, name: str) -> dict:
    """A 3D character of the edit copied into the library (save_character's 3D case): its .glb, what Blender read
    in it, and its portrait as the thumbnail."""
    glb, details, portrait = scene3d.model_files(project, asset)
    if not glb.is_file() or not details.is_file():
        raise ValueError(f"The file {asset['file']} or what was read in it is missing from the video's folder")
    inspected = common.load_json(details)
    item_id = f"lib-{editor.new_id()}"
    with _library_lock:
        index = library_index()   # read first: a damaged index stops the save before any file is copied
        lib = library_dir()
        lib.mkdir(parents=True, exist_ok=True)
        shutil.copy2(glb, lib / f"{item_id}.glb")
        shutil.copy2(details, lib / f"{item_id}{MODEL_SUFFIX}")
        thumb = None
        if portrait.is_file():
            thumb = lib / THUMBS_DIR / f"{item_id}.png"
            try:
                _thumbnail(portrait, thumb)
            except Exception:   # (a portrait Pillow cannot read: the character is kept without a thumbnail)
                thumb = None
        item = {"id": item_id, "kind": "model", "name": name or asset.get("name") or "3D character",
                "file": f"{item_id}.glb", "details": f"{item_id}{MODEL_SUFFIX}",
                "thumb": f"{THUMBS_DIR}/{thumb.name}" if thumb else None,
                "clips": [c["name"] for c in inspected.get("clips") or []],
                "expressions": list(inspected.get("expressions") or []), "alpha": True, "frames": None, "note": "",
                "project": project.name, "project_title": _project_title(project), "prov": dict(asset.get("prov") or {}),
                "created": datetime.now().isoformat(timespec="seconds")} | _voice_of(asset)
        index.append(item)
        save_library_index(index)
    return item


def _add_model(project: Path, item: dict) -> tuple[str, dict]:
    """A library 3D character copied into the project's editor/models/ as its own (add_library_item's 3D case),
    with its voice, its provenance and the library id."""
    src, details = library_item_path(item), library_item_path(item, "details")
    if not src or not src.is_file() or not details or not details.is_file():
        raise ValueError(f"The library file for {item.get('name') or item['id']} is missing")
    picture = next((path for path in (library_item_path(item, "portrait"), library_item_path(item, "thumb"))
                    if path and path.is_file()), None)   # (its portrait as Blender drew it, when the library kept it)
    with editor.editor_lock(project):
        doc = editor.load_document(project)
        if doc is None:
            raise ValueError("This video has no edit yet; open the editor first")
        aid = editor.new_id()
        folder = project / editor.EDITOR_DIR / scene3d.MODELS_DIR
        folder.mkdir(parents=True, exist_ok=True)
        asset = {"kind": "model", "added": editor.now_stamp(), "file": (folder / f"{aid}.glb").relative_to(project).as_posix(),
                 "name": item["name"], "meta": scene3d.model_meta(common.load_json(details)),
                 "prov": dict(item.get("prov") or {}, library=item["id"], from_project=item.get("project"))} | _voice_of(item)
        glb, kept, portrait = scene3d.model_files(project, asset)
        shutil.copy2(src, glb)
        shutil.copy2(details, kept)
        if picture:
            shutil.copy2(picture, portrait)
        doc["assets"][aid] = asset
        doc = editor.save_document(project, doc, None)
    return aid, doc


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
        drawn = _drawing_of(project, doc, aid)
        if asset["kind"] == "rig":
            item = _save_rig(project, doc, asset, name, drawn)
        elif asset["kind"] == "model":
            item = _save_model(project, asset, name)
        elif asset.get("pictures"):
            raise ValueError("A flip-book is not saved to the library yet; save one of its pictures instead")
        elif asset["kind"] != "image":
            raise ValueError("Only a picture, a character rig or a 3D character can be saved as a character")
        else:
            item = _save_picture(project, asset, name, drawn)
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
        if item.get("kind") == "model":
            return _add_model(project, item)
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
            if kind == "image":   # a character keeps its voice
                asset.update(_voice_of(item))
            doc["assets"][aid] = asset
            doc = editor.save_document(project, doc, None)
            if kind == "image":
                _restore_drawing(project, library_item_path(item, "drawing"), aid)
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
        for key in ("file", "thumb", "drawing", "details", "portrait"):
            path = library_item_path(item, key)
            if path:
                path.unlink(missing_ok=True)
        for rel in (item.get("files") or {}).values():   # a rig's parts
            if rel:
                (library_dir() / rel).unlink(missing_ok=True)
    common.log(f"Library: removed {item.get('name') or item_id} ({item_id})")
    return library_items()


# ----------------------------------------------------------------------------
# The library on a page of its own (TASK-133): an item renamed, a file kept with no video behind it, an item's file
# replaced where it is, and the videos that use an item.
# ----------------------------------------------------------------------------
NO_FILE_TO_REPLACE = ("Only a picture or a 3D character has a file to replace here; a character in parts, a rendered "
                      "clip or a template is saved again from its video")
PLAIN_FILE_TEXTS = ("Your file", "Your drawing · original")   # what editor.describe_asset says of an uploaded picture


def _own_item(index: list[dict], item_id: str) -> dict:
    item = next((it for it in index if it.get("id") == item_id), None)
    if not item:
        raise ValueError("That library item no longer exists")
    return item


def update_library_item(item_id: str, name: str | None = None, note: str | None = None) -> dict:
    """An item's name and note changed (None leaves one as it is). A video that added the item keeps the name its
    own copy has. Returns the item."""
    with _library_lock:
        index = library_index()
        item = _own_item(index, item_id)
        if name is not None:
            name = " ".join(str(name).split())[:80]
            if not name:
                raise ValueError("Give it a name")
            item["name"] = name
        if note is not None:
            item["note"] = " ".join(str(note).split())[:300]
        save_library_index(index)
    return dict(item)


def _picture_facts(path: Path, name: str) -> dict:
    """A picture file checked and measured, as the edit measures one (ValueError in plain words otherwise)."""
    try:
        return editor.describe_asset(path, "image", name)
    except Exception as e:   # Pillow could not read it
        raise ValueError(f"Could not read {name} as a picture ({type(e).__name__})") from None


def _picture_ext(src: Path) -> str:
    if editor.media_kind(src) != "image":
        raise ValueError(f"{src.name} is not a picture ({', '.join(sorted(editor.EDITOR_IMAGE_EXTS))})")
    return src.suffix.lower()


def add_library_picture(src: Path, name: str = "") -> dict:
    """A picture file kept as a character with no video behind it (the Library page's Add pictures): checked, copied
    in under a new id with a thumbnail, its size and whether it has transparency. Returns the item."""
    src = Path(src)
    ext = _picture_ext(src)
    name = " ".join(str(name or "").split())[:80] or src.stem[:80] or "Character"
    item_id = f"lib-{editor.new_id()}"
    with _library_lock:
        index = library_index()   # read first: a damaged index stops the save before any file is copied
        lib = library_dir()
        lib.mkdir(parents=True, exist_ok=True)
        dest, thumb = lib / f"{item_id}{ext}", lib / THUMBS_DIR / f"{item_id}.png"
        shutil.copy2(src, dest)
        try:
            facts = _picture_facts(dest, name)
            _thumbnail(dest, thumb)
        except Exception as e:
            for path in (dest, thumb):
                path.unlink(missing_ok=True)
            raise e if isinstance(e, ValueError) else ValueError(f"Could not read {name} as a picture ({type(e).__name__})") from None
        item = {"id": item_id, "kind": "character", "name": name, "file": dest.name, "thumb": f"{THUMBS_DIR}/{thumb.name}",
                "width": facts["width"], "height": facts["height"], "alpha": bool(facts["alpha"]), "frames": None,
                "note": "" if facts["alpha"] else NO_ALPHA_NOTE, "project": None, "project_title": "",
                "prov": dict(facts["prov"]), "created": datetime.now().isoformat(timespec="seconds")}
        index.append(item)
        save_library_index(index)
    common.log(f"Library: added the picture {name} ({item_id})")
    return item


def _read_model(glb: Path, details: Path, portrait: Path, thumb: Path) -> tuple[dict, bool]:
    """Blender's reading of a model file (its clips, expressions and size into `details`, its portrait drawn), and
    the portrait shrunk to a thumbnail: what was read, and whether there is a thumbnail. ValueError when the file
    holds no shape."""
    inspected = scene3d.inspect_model(glb, details, portrait)
    if not inspected.get("triangles") or not inspected.get("box"):
        raise ValueError("there is no shape in it")
    try:
        _thumbnail(portrait, thumb)
    except Exception:   # no portrait Pillow can read: the character lists without a picture
        return inspected, False
    return inspected, True


def _model_facts(inspected: dict) -> dict:
    return {"clips": [c["name"] for c in inspected.get("clips") or []], "expressions": list(inspected.get("expressions") or [])}


def add_library_model(src: Path, name: str = "", licence: str = "own", credit: str = "") -> dict:
    """A .glb file kept as a 3D character with no video behind it (the Library page's Add 3D characters): asked how
    it may be used, checked, read by Blender (its clips, expressions and size) and given a portrait, as one added
    to an edit is (scene3d.add_model). A scene's 3D shot may cast it at once, by its library id. Returns the item;
    nothing is kept of a file that could not be read."""
    src = Path(src)
    licence, credit = scene3d.clean_licence(licence, credit)
    shown = " ".join(str(name or "").split())[:80] or src.stem[:80]
    scene3d.check_glb(src, shown)
    item_id = f"lib-{editor.new_id()}"
    lib = library_dir()
    library_index()   # (a damaged index stops the work before Blender starts)
    lib.mkdir(parents=True, exist_ok=True)
    glb, details, portrait = lib / f"{item_id}.glb", lib / f"{item_id}{MODEL_SUFFIX}", lib / f"{item_id}.png"
    thumb = lib / THUMBS_DIR / f"{item_id}.png"
    try:
        shutil.copy2(src, glb)
        inspected, has_thumb = _read_model(glb, details, portrait, thumb)   # (some seconds: the library is not held)
    except Exception as e:
        for path in (glb, details, portrait, thumb):
            path.unlink(missing_ok=True)
        raise ValueError(f"Could not add {shown} as a 3D character ({str(e)[:300]})") from None
    item = {"id": item_id, "kind": "model", "name": shown, "file": glb.name, "details": details.name,
            "portrait": portrait.name if portrait.is_file() else None,
            "thumb": f"{THUMBS_DIR}/{thumb.name}" if has_thumb else None, "alpha": True, "frames": None, "note": "",
            "project": None, "project_title": "",
            "prov": {"provider": "Your file", "chosen": "upload", "license": scene3d.LICENCES[licence], "credit": credit,
                     "text": scene3d.licence_text(licence, credit)},
            "created": datetime.now().isoformat(timespec="seconds")} | _model_facts(inspected)
    with _library_lock:
        index = library_index()
        index.append(item)
        save_library_index(index)
    common.log(f"Library: added the 3D character {shown} ({item_id}): {len(item['clips'])} clips "
               f"({', '.join(item['clips']) or 'none, it stands still'})"
               + (f"; expressions {', '.join(item['expressions'])}" if item["expressions"] else ""))
    return item


def replace_library_file(item_id: str, src: Path) -> dict:
    """An item's file replaced where it is: a character's picture, or a 3D character's .glb (read again by Blender).
    The item keeps its id, its name, its voice, its note and how it may be used, so a scene that casts a 3D
    character from the library shows the new file the next time it is rendered. A video that added the item keeps
    the copy it has. A drawing kept beside a picture goes: it no longer draws what the picture shows. Returns the
    item; the old file stays when the new one cannot be read."""
    src = Path(src)
    item = library_item(item_id)
    if not item:
        raise ValueError("That library item no longer exists")
    kind, name, lib = item.get("kind"), item.get("name") or item_id, library_dir()
    thumb = lib / THUMBS_DIR / f"{item_id}.png"
    new_thumb = lib / THUMBS_DIR / f"{item_id}.new.png"
    if kind == "character":
        ext = _picture_ext(src)
        fresh = lib / f"{item_id}.new{ext}"
        shutil.copy2(src, fresh)
        try:
            facts = _picture_facts(fresh, name)
            _thumbnail(fresh, new_thumb)
        except Exception as e:
            for path in (fresh, new_thumb):
                path.unlink(missing_ok=True)
            raise e if isinstance(e, ValueError) else ValueError(f"Could not read {name} as a picture ({type(e).__name__})") from None
        changes = {"file": f"{item_id}{ext}", "thumb": f"{THUMBS_DIR}/{thumb.name}", "width": facts["width"],
                   "height": facts["height"], "alpha": bool(facts["alpha"])}
        moves = [(fresh, lib / changes["file"]), (new_thumb, thumb)]
    elif kind == "model":
        scene3d.check_glb(src, name)
        fresh, details = lib / f"{item_id}.new.glb", lib / f"{item_id}.new{MODEL_SUFFIX}"
        portrait = lib / f"{item_id}.new.png"
        try:
            shutil.copy2(src, fresh)
            inspected, has_thumb = _read_model(fresh, details, portrait, new_thumb)
        except Exception as e:
            for path in (fresh, details, portrait, new_thumb):
                path.unlink(missing_ok=True)
            raise ValueError(f"Could not read the new file of {name} ({str(e)[:300]})") from None
        changes = {"file": f"{item_id}.glb", "details": f"{item_id}{MODEL_SUFFIX}",
                   "portrait": f"{item_id}.png" if portrait.is_file() else None,
                   "thumb": f"{THUMBS_DIR}/{thumb.name}" if has_thumb else None} | _model_facts(inspected)
        moves = [(fresh, lib / changes["file"]), (details, lib / changes["details"])] \
            + ([(portrait, lib / changes["portrait"])] if changes["portrait"] else []) \
            + ([(new_thumb, thumb)] if has_thumb else [])
    else:
        raise ValueError(NO_FILE_TO_REPLACE)
    with _library_lock:
        index = library_index()
        try:
            kept = _own_item(index, item_id)
        except ValueError:   # removed while Blender read the new file: nothing of it is kept
            for path, _dest in moves:
                path.unlink(missing_ok=True)
            raise
        old = [library_item_path(kept, key) for key in ("file", "thumb", "portrait", "drawing")]
        for path, dest in moves:
            path.replace(dest)
        new = {dest for _path, dest in moves}
        for path in old:   # (a picture of another type than the old one, a portrait or a thumbnail the new file has not)
            if path and path not in new:
                path.unlink(missing_ok=True)
        kept.pop("drawing", None)
        if kind == "character":
            if kept.get("note") in ("", NO_ALPHA_NOTE):   # (a note of the creator's own stays)
                kept["note"] = "" if changes["alpha"] else NO_ALPHA_NOTE
            prov = kept.get("prov") or {}
            if prov.get("text") in PLAIN_FILE_TEXTS:   # (a plain file of the creator's is said as the new file is)
                kept["prov"] = dict(prov, text=facts["prov"]["text"])
        kept.update(changes, updated=datetime.now().isoformat(timespec="seconds"))
        save_library_index(index)
    common.log(f"Library: the file of {name} ({item_id}) was replaced")
    return dict(kept)


def library_uses(item_id: str) -> list[dict]:
    """The videos that use a library item, by title: `copies`, how many copies of it the video's edit holds (they
    stay when the item is removed; an edit started from a template counts once), and `scenes`, the numbers of the
    script's scenes whose 3D shot casts it (they are rendered from the library's own file, so they cannot be
    rendered again once it is removed)."""
    out, root = [], Path(config.PROJECTS_DIR)
    kind = (library_item(item_id) or {}).get("kind")
    for project in sorted(root.iterdir()) if root.is_dir() else []:
        if not project.is_dir():
            continue
        try:
            doc = editor.load_document(project)
        except (OSError, ValueError):
            doc = None
        mine = [a for a in ((doc or {}).get("assets") or {}).values()
                if isinstance(a, dict) and (a.get("prov") or {}).get("library") == item_id]
        if kind == "rig":   # (its parts are pictures of the edit too: the character counts, not its parts)
            mine = [a for a in mine if a.get("kind") == "rig"]
        copies = min(1, len(mine)) if kind == "template" else len(mine)
        scenes = []
        script = project / "script.json"
        if script.exists():
            try:
                listed = common.load_json(script).get("scenes") or []
            except (OSError, ValueError, AttributeError):
                listed = []
            for k, scene in enumerate(listed, 1):
                shot = scene.get("scene3d") if isinstance(scene, dict) else None
                cast = shot.get("cast") if isinstance(shot, dict) else None
                if any(isinstance(m, dict) and m.get("model") == item_id for m in cast or []):
                    scenes.append(k)
        if copies or scenes:
            out.append({"slug": project.name, "title": _project_title(project), "copies": copies, "scenes": scenes})
    out.sort(key=lambda u: u["title"].lower())
    return out


# ----------------------------------------------------------------------------
# Templates: a whole edit with its media, and a new video started from one
# ----------------------------------------------------------------------------
def _template_thumbnail(project: Path, doc: dict, dest: Path) -> bool:
    """The edit's middle frame, drawn by the compositor at THUMB_SIZE on its longer side; False with nothing to draw."""
    from PIL import Image
    from . import compose
    frames = editor.timeline_length(doc)
    if not frames:
        return False
    W, H = editor.canvas_size(doc)
    size = (THUMB_SIZE, max(1, round(THUMB_SIZE * H / W))) if W >= H else (max(1, round(THUMB_SIZE * W / H)), THUMB_SIZE)
    sources = compose.Sources(project, doc)
    try:
        arr = compose.render_frame(doc, frames // 2, size, False, sources)
    finally:
        sources.close()
    dest.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(arr).save(dest, "PNG")
    return True


def save_template(project: Path, name: str, note: str = "") -> dict:
    """The project's edit saved as a template: the document (its clips, canvas, style and muting, with only the
    assets the clips use, a rig's parts and mouth pictures included) as <item>.json, each asset's file copied in
    as <item>-<asset id>.<ext> (a narration's word timings beside it as <item>-<asset id>-align.json) and a
    thumbnail of the middle frame. apply_template starts a video from it."""
    project = Path(project)
    name = " ".join(str(name or "").split())[:80]
    note = " ".join(str(note or "").split())[:300]
    with editor.editor_lock(project):
        doc = editor.load_document(project)
    if doc is None:
        raise ValueError("This video has no edit yet")
    if not doc["clips"]:
        raise ValueError("There is nothing to save: the timeline is empty")
    length = editor.timeline_length(doc)
    used = editor.range_assets(doc, 0, length)
    for aid, a in used:
        if a["kind"] != "rig" and not (project / a["file"]).is_file():
            raise ValueError(f"The file {a['file']} is missing from the video's folder")
    item_id = f"lib-{editor.new_id()}"
    title = _project_title(project)
    with _library_lock:
        index = library_index()   # read first: a damaged index stops the save before any file is copied
        lib = library_dir()
        lib.mkdir(parents=True, exist_ok=True)
        copied, files = [], {}
        stored = {k: v for k, v in doc.items() if k not in ("rev", "saved")}
        stored["assets"] = {}
        try:
            for aid, a in used:
                a = dict(a)
                if a["kind"] != "rig":
                    src = project / a["file"]
                    dest = lib / f"{item_id}-{aid}{src.suffix.lower()}"
                    shutil.copy2(src, dest)
                    copied.append(dest)
                    files[aid] = a["file"] = dest.name
                    if a.get("align") and (project / a["align"]).is_file():
                        adest = lib / f"{item_id}-{aid}-align.json"
                        shutil.copy2(project / a["align"], adest)
                        copied.append(adest)
                        files[f"{aid}.align"] = a["align"] = adest.name
                    else:
                        a.pop("align", None)
                kept = _keep_drawing(f"{item_id}-{aid}", _drawing_of(project, doc, aid))
                if kept:   # drawn in the app: the video that starts from the template can open it in the tool
                    copied.append(lib / kept["drawing"])
                    files[f"{aid}.drawing"] = kept["drawing"]
                stored["assets"][aid] = a
            path = lib / f"{item_id}.json"
            common.save_json(path, stored)
            copied.append(path)
            thumb = lib / THUMBS_DIR / f"{item_id}.png"
            try:
                has_thumb = _template_thumbnail(project, doc, thumb)
            except Exception as e:   # a picture the compositor could not draw: the template is kept without one
                common.log(f"Library: no thumbnail for the template {name or title} ({type(e).__name__}: {str(e)[:120]})")
                has_thumb = False
        except Exception as e:
            for f in copied:
                f.unlink(missing_ok=True)
            raise ValueError(f"Could not save the template ({type(e).__name__}: {str(e)[:120]})") from None
        item = {"id": item_id, "kind": "template", "name": name or title or "Template", "file": path.name, "files": files,
                "thumb": f"{THUMBS_DIR}/{thumb.name}" if has_thumb else None, "canvas": doc["canvas"], "frames": length,
                "clips": len(doc["clips"]), "assets": len(used), "uses_ai": editor.uses_ai_media(doc, 0, length),
                "alpha": False, "note": note, "project": project.name, "project_title": title,
                "prov": {"text": f"Template · from {title}", "chosen": "template"},
                "created": datetime.now().isoformat(timespec="seconds")}
        index.append(item)
        save_library_index(index)
    common.log(f"Library: saved the template {item['name']} ({item_id}) from {project.name}")
    return item


def apply_template(project: Path, item_id: str) -> dict:
    """A library template as the project's edit, saved as a new revision (an edit already there is kept as a
    revision first): every file copied into editor/media/ as the video's own (<asset id>.<ext>, a narration's
    word timings as <asset id>.align.json), each asset carrying the template's library id and source video in its
    provenance, the proxies and waveforms started. Returns the saved document."""
    project = Path(project)
    with _library_lock:
        item = library_item(item_id)
        if not item or item.get("kind") != "template":
            raise ValueError("That template no longer exists")
        lib = library_dir()
        path = library_item_path(item)
        if not path or not path.is_file():
            raise ValueError(f"The library file for the template {item.get('name') or item_id} is missing")
        for rel in (item.get("files") or {}).values():
            if not rel or not (lib / rel).is_file():
                raise ValueError(f"A file of the template {item.get('name') or item_id} is missing from the library")
        stored = common.load_json(path)
        with editor.editor_lock(project):
            current = editor.load_document(project)
            dest_dir = project / editor.EDITOR_DIR / "media"
            dest_dir.mkdir(parents=True, exist_ok=True)
            assets, derived = {}, []
            for aid, a in (stored.get("assets") or {}).items():
                a = dict(a)
                if a["kind"] != "rig":
                    src = lib / a["file"]
                    dest = dest_dir / f"{aid}{src.suffix.lower()}"
                    shutil.copy2(src, dest)
                    a["file"] = dest.relative_to(project).as_posix()
                    if a.get("align"):
                        adest = dest_dir / f"{aid}.align.json"
                        shutil.copy2(lib / a["align"], adest)
                        a["align"] = adest.relative_to(project).as_posix()
                    derived.append((aid, a["kind"]))
                a["prov"] = dict(a.get("prov") or {}, library=item["id"], from_project=item.get("project"))
                assets[aid] = a
            if current:
                editor.keep_revision(project, current, "replace")
            doc = editor.save_document(project, dict(stored, assets=assets), None, keep="template")
            for key, rel in (item.get("files") or {}).items():
                if key.endswith(".drawing") and key[:-len(".drawing")] in assets:
                    _restore_drawing(project, lib / rel, key[:-len(".drawing")])
    for aid, kind in derived:
        editor.start_derived(project, aid, kind)
    common.log(f"Library: {project.name} starts from the template {item['name']} ({item_id}): {len(doc['clips'])} clips")
    return doc
