"""The shared library (TASK-037 and TASK-039): a character saved from one video's edit, listed with its thumbnail,
added to another video as a project-local copy with provenance, and removed without touching the videos that use
it; a finished export saved as a rendered clip that another video adds with its picture and its sound."""
from __future__ import annotations

import io
import wave

import pytest
from PIL import Image

import pipeline as pl
from helpers import H, needs_ffmpeg, png_bytes, run_job

SMALL = {"16:9": (640, 360), "9:16": (360, 640)}


def rgba_png(size=(64, 32)) -> bytes:
    img = Image.new("RGBA", size, (255, 0, 0, 0))
    img.putpixel((1, 1), (255, 0, 0, 255))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def animation(client, title: str):
    r = client.post("/api/projects", json={"kind": "animation", "title": title, "canvas": "9:16"}, headers=H)
    assert r.status_code == 200, r.get_json()
    slug = r.get_json()["slug"]
    return slug, pl.PROJECTS_DIR / slug


def with_picture(client, title: str, data: bytes, filename: str):
    """An animation project whose edit shows one uploaded picture on Characters (clip c1)."""
    slug, p = animation(client, title)
    r = client.post(f"/api/projects/{slug}/editor/media", headers=H, content_type="multipart/form-data",
                    data={"file": (io.BytesIO(data), filename), "name": filename})
    assert r.status_code == 200, r.get_json()
    aid, doc = r.get_json()["asset"], r.get_json()["doc"]
    doc["clips"].append({"id": "c1", "track": "char", "asset": aid, "name": filename, "start": 0, "len": 90})
    r = client.put(f"/api/projects/{slug}/editor", json={"rev": doc["rev"], "doc": doc, "keep": "autosave"}, headers=H)
    assert r.status_code == 200, r.get_json()
    return slug, p, aid


def test_a_character_saved_from_one_video_is_added_to_another_and_outlives_the_entry(client):
    slug_a, pa, aid = with_picture(client, "Rover episode one", rgba_png(), "rover.png")
    rev = pl.load_document(pa)["rev"]
    r = client.post("/api/library", json={"project": slug_a, "asset": aid, "clip": "c1", "name": "  Rover   the  robot "},
                    headers=H)
    assert r.status_code == 200, r.get_json()
    item = r.get_json()["item"]
    assert item["kind"] == "character" and item["name"] == "Rover the robot" and item["alpha"] and item["note"] == ""
    assert item["project"] == slug_a and item["project_title"] == "Rover episode one"
    assert (item["width"], item["height"]) == (64, 32) and item["frames"] is None and item["created"]
    assert item["prov"]["text"] == "Your drawing · original" and item["prov"]["chosen"] == "upload"
    assert item["id"].startswith("lib-") and item["file"] == f"{item['id']}.png" and item["thumb"] == f"thumbs/{item['id']}.png"
    assert item["file_url"].startswith(f"/library/{item['id']}.png?v=") and item["thumb_url"].startswith("/library/thumbs/")
    # The files and the thumbnail
    lib = pl.library_dir()
    assert lib == pl.LIBRARY_DIR and (lib / item["file"]).read_bytes() == rgba_png()
    with Image.open(lib / item["thumb"]) as thumb:
        assert thumb.mode == "RGBA" and thumb.size == (64, 32)   # smaller than THUMB_SIZE: kept as it is
    assert any(it["id"] == item["id"] for it in pl.load_json(lib / "index.json"))
    # The clip is marked as saved, in a new revision the reply carries
    editor = r.get_json()["editor"]
    assert editor["doc"]["rev"] == rev + 1 and editor["doc"]["clips"][0]["saved"] == item["id"]
    assert pl.load_document(pa)["clips"][0]["saved"] == item["id"]
    # Listed and served
    listed = client.get("/api/library").get_json()
    assert listed["dir"].endswith("library")
    assert any(it["id"] == item["id"] and it["thumb_url"] for it in listed["items"])
    served = client.get(item["thumb_url"])
    assert served.status_code == 200 and served.mimetype == "image/png" and served.cache_control.immutable
    assert client.get(f"/library/{item['id']}.png").status_code == 200
    assert client.get("/library/nope.png").status_code == 404
    assert pl.library_path("../projects") is None and pl.library_path("thumbs") is None
    # Added to another video: a copy in its folder, with provenance from the library
    slug_b, pb = animation(client, "Rover episode two")
    r = client.post(f"/api/projects/{slug_b}/editor/library", json={"item": item["id"]}, headers=H)
    assert r.status_code == 200, r.get_json()
    bid = r.get_json()["asset"]
    b = r.get_json()["doc"]["assets"][bid]
    assert b["file"].startswith("editor/media/") and (pb / b["file"]).read_bytes() == rgba_png()
    assert b["kind"] == "image" and b["alpha"] and b["name"] == "Rover the robot" and (b["width"], b["height"]) == (64, 32)
    assert b["meta"] == "Character · from Rover episode one"
    assert b["prov"]["library"] == item["id"] and b["prov"]["from_project"] == slug_a
    assert b["prov"]["text"] == "Your drawing · original" and b["prov"]["chosen"] == "upload"
    assert r.get_json()["urls"][bid]["file"].startswith(f"/files/{slug_b}/editor/media/")
    # Removing the entry deletes its files; both videos still open, and the second keeps its copy
    r = client.delete(f"/api/library/{item['id']}", headers=H)
    assert r.status_code == 200 and all(it["id"] != item["id"] for it in r.get_json()["items"])
    assert not (lib / item["file"]).exists() and not (lib / item["thumb"]).exists()
    assert client.get(f"/api/projects/{slug_b}/editor").get_json()["doc"]["assets"][bid] == b
    assert (pb / b["file"]).exists()
    assert client.get(f"/api/projects/{slug_a}/editor").get_json()["doc"]["clips"][0]["saved"] == item["id"]
    assert client.delete(f"/api/library/{item['id']}", headers=H).status_code == 400
    r = client.post(f"/api/projects/{slug_b}/editor/library", json={"item": item["id"]}, headers=H)
    assert r.status_code == 400 and "no longer exists" in r.get_json()["error"]


def test_a_picture_without_transparency_saves_with_the_note_and_every_character_clip_of_it_is_marked(client):
    slug, p, aid = with_picture(client, "Opaque", png_bytes((10, 20, 30), (40, 40)), "photo.png")
    doc = pl.load_document(p)
    doc["clips"].append({"id": "c2", "track": "char", "asset": aid, "name": "photo.png", "start": 90, "len": 30})
    doc["clips"].append({"id": "b1", "track": "bg", "asset": aid, "name": "photo.png", "start": 0, "len": 30})
    pl.save_document(p, doc, None)
    r = client.post("/api/library", json={"project": slug, "asset": aid, "name": ""}, headers=H)
    assert r.status_code == 200, r.get_json()
    item = r.get_json()["item"]
    assert not item["alpha"] and item["note"] == pl.NO_ALPHA_NOTE and item["name"] == "photo.png"
    with Image.open(pl.library_dir() / item["thumb"]) as thumb:
        assert thumb.size == (40, 40)
    saved = {c["id"]: c.get("saved") for c in r.get_json()["editor"]["doc"]["clips"]}
    assert saved == {"c1": item["id"], "c2": item["id"], "b1": None}
    assert pl.library_item(item["id"])["note"] == pl.NO_ALPHA_NOTE
    assert pl.library_items("character")[0]["id"] == item["id"]   # newest first
    assert pl.library_items("render") == [] and pl.library_item("lib-nope") is None
    # A big picture gets a thumbnail no larger than THUMB_SIZE on its longer side
    slug2, p2, aid2 = with_picture(client, "Big", png_bytes((1, 2, 3), (800, 200)), "wide.png")
    r = client.post("/api/library", json={"project": slug2, "asset": aid2, "name": "Wide"}, headers=H)
    with Image.open(pl.library_dir() / r.get_json()["item"]["thumb"]) as thumb:
        assert thumb.size == (pl.THUMB_SIZE, pl.THUMB_SIZE // 4)


def test_refusals(client):
    slug, p, aid = with_picture(client, "Refusals", rgba_png(), "rover.png")
    assert client.post("/api/library", json={"project": slug, "asset": "nope", "name": "x"}, headers=H).status_code == 400
    assert client.post("/api/library", json={"project": slug, "name": "x"}, headers=H).status_code == 400
    assert client.post("/api/library", json={"project": "no-such-video", "asset": aid}, headers=H).status_code == 404
    doc = pl.load_document(p)
    doc["assets"]["s"] = {"kind": "audio", "file": "editor/media/s.wav", "name": "S", "frames": 10}
    pl.save_document(p, doc, None)
    r = client.post("/api/library", json={"project": slug, "asset": "s", "name": "x"}, headers=H)
    assert r.status_code == 400 and "Only a picture" in r.get_json()["error"]
    assert client.post(f"/api/projects/{slug}/editor/library", json={}, headers=H).status_code == 400
    assert client.post(f"/api/projects/{slug}/editor/library", json={"item": "lib-nope"}, headers=H).status_code == 400
    assert client.delete("/api/library/lib-nope", headers=H).status_code == 400


def test_a_damaged_index_is_reported_and_never_overwritten(client, tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "LIBRARY_DIR", tmp_path / "lib")
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "index.json").write_text("{not json", encoding="utf-8")
    r = client.get("/api/library")
    assert r.status_code == 400 and "not valid JSON" in r.get_json()["error"]
    slug, p, aid = with_picture(client, "Damaged", rgba_png(), "rover.png")
    r = client.post("/api/library", json={"project": slug, "asset": aid, "name": "Rover"}, headers=H)
    assert r.status_code == 400
    assert (tmp_path / "lib" / "index.json").read_text(encoding="utf-8") == "{not json"
    assert [f.name for f in (tmp_path / "lib").iterdir()] == ["index.json"]   # nothing was copied
    assert pl.load_document(p)["clips"][0].get("saved") is None


@needs_ffmpeg
def test_a_render_saved_to_the_library_adds_to_another_video_with_its_sound(client, monkeypatch):
    monkeypatch.setattr(pl, "CANVASES", SMALL)
    monkeypatch.setattr(pl, "EDITOR_CHUNK_SECONDS", 2.0)
    slug_a, pa, aid = with_picture(client, "Render source", rgba_png(), "rover.png")
    run_job(client, slug_a, action="editor_export", layout="9:16", range="all", captions=False)
    export = client.get(f"/api/projects/{slug_a}/editor/exports").get_json()[0]
    assert export["status"] == "done" and export["frames"] == 90 and export.get("library") is None and not export["in_library"]
    r = client.post("/api/library", json={"project": slug_a, "export": export["id"]}, headers=H)
    assert r.status_code == 200, r.get_json()
    item = r.get_json()["item"]
    assert item["kind"] == "render" and item["name"] == f"Render source · Export r{export['rev']}"
    assert item["frames"] == 90 and item["seconds"] == 3 and item["layout"] == "9:16" and item["audio"] and not item["alpha"]
    assert (item["width"], item["height"]) == (360, 640) and item["export"] == export["id"] and item["rev"] == export["rev"]
    assert item["project"] == slug_a and item["project_title"] == "Render source" and item["file"] == f"{item['id']}.mp4"
    assert not item["captions"] and item["note"] == "" and item["created"]
    assert item["prov"]["text"] == f"Rendered from Render source · r{export['rev']}" and item["prov"]["chosen"] == "render"
    assert item["prov"]["credits"] == [{"name": "rover.png", "provenance": "Your drawing · original", "credit": ""}]
    assert item["prov"]["credit"] == "Your drawing · original" and item["prov"].get("ai") is None
    lib = pl.library_dir()
    assert pl.video_frames(lib / item["file"]) == 90 and pl.probe_media(lib / item["file"])["audio"]
    with Image.open(lib / item["thumb"]) as thumb:
        assert thumb.mode == "RGBA" and thumb.size == (108, 192)   # the export's frame, 360×640, at THUMB_SIZE
    assert item["file_url"].startswith(f"/library/{item['id']}.mp4?v=") and client.get(item["file_url"]).status_code == 200
    # The export record says so (the dialog's Saved to library, the Video tab's chip); saving again returns the item
    e = r.get_json()["export"]
    assert e["id"] == export["id"] and e["library"] == item["id"] and e["in_library"] and e["credits"] and e["publish"] is None
    assert pl.load_export(pa, export["id"])["library"] == item["id"]
    assert client.get(f"/api/projects/{slug_a}/editor/exports").get_json()[0]["in_library"]
    again = client.post("/api/library", json={"project": slug_a, "export": export["id"]}, headers=H).get_json()
    assert again["item"]["id"] == item["id"] and len(pl.library_items("render")) == 1
    # Added to another video: a clip with sound, exactly as long as the export, with a waveform and a proxy
    slug_b, pb = animation(client, "Render target")
    r = client.post(f"/api/projects/{slug_b}/editor/library", json={"item": item["id"]}, headers=H)
    assert r.status_code == 200, r.get_json()
    bid = r.get_json()["asset"]
    b = r.get_json()["doc"]["assets"][bid]
    assert b["kind"] == "video" and b["audio"] and b["frames"] == 90 and (b["width"], b["height"]) == (360, 640)
    assert b["name"] == item["name"] and b["meta"] == "Rendered clip · 0:03 · from Render source"
    assert b["prov"]["library"] == item["id"] and b["prov"]["from_project"] == slug_a and b["prov"]["chosen"] == "render"
    assert b["prov"]["text"] == item["prov"]["text"] and b["prov"]["credits"] == item["prov"]["credits"]
    assert r.get_json()["urls"][bid]["waveform"] == f"/api/projects/{slug_b}/editor/waveform/{bid}"
    assert len(client.get(f"/api/projects/{slug_b}/editor/waveform/{bid}").get_json()) == 90
    pl.wait_derived()
    assert pl.proxy_path(pb, bid).exists()
    # One asset, two clips: the picture on Background and the sound on Sound effects; a silent clip cannot
    doc = r.get_json()["doc"]
    doc["clips"] = [{"id": "b1", "track": "bg", "asset": bid, "start": 0, "len": 90},
                    {"id": "a1", "track": "sfx", "asset": bid, "start": 0, "len": 90}]
    r = client.put(f"/api/projects/{slug_b}/editor", json={"rev": doc["rev"], "doc": doc}, headers=H)
    assert r.status_code == 200, r.get_json()
    with pytest.raises(ValueError, match="a video cannot go on Sound effects"):
        pl.validate_document(dict(doc, assets={bid: dict(b, audio=False)}))
    # The second video exports with the render's picture and sound, crediting what the render contained
    run_job(client, slug_b, action="editor_export", layout="9:16", range="all", captions=False)
    out = client.get(f"/api/projects/{slug_b}/editor/exports").get_json()[0]
    video = pb / "editor" / "exports" / out["id"] / "video.mp4"
    assert out["frames"] == 90 and pl.video_frames(video) == 90 and pl.probe_media(video)["audio"]
    assert out["credits"] == [{"name": item["name"], "provenance": item["prov"]["text"], "credit": "Your drawing · original"}]
    # Refusals: an unknown export, one that is still rendering
    assert client.post("/api/library", json={"project": slug_a, "export": "nope"}, headers=H).status_code == 400
    unfinished = dict(pl.load_export(pa, export["id"]), id="r0-9x16-unfinished", status="rendering", library=None)
    (pa / "editor" / "exports" / unfinished["id"]).mkdir()
    pl.save_export(pa, unfinished)
    r = client.post("/api/library", json={"project": slug_a, "export": unfinished["id"]}, headers=H)
    assert r.status_code == 400 and "finished" in r.get_json()["error"]


def test_a_character_rig_is_assembled_saved_and_added_to_another_video_with_its_poses(client):
    slug_a, pa, body = with_picture(client, "Rig episode one", rgba_png((100, 100)), "body.png")
    r = client.post(f"/api/projects/{slug_a}/editor/media", headers=H, content_type="multipart/form-data",
                    data={"file": (io.BytesIO(rgba_png((50, 50))), "arm.png"), "name": "arm.png"})
    arm = r.get_json()["asset"]
    r = client.post(f"/api/projects/{slug_a}/editor/rig", json={"name": "  Rover  rig ", "parts": [body, arm]}, headers=H)
    assert r.status_code == 200, r.get_json()
    rid, doc = r.get_json()["asset"], r.get_json()["doc"]
    rig = doc["assets"][rid]
    assert rig["kind"] == "rig" and rig["name"] == "Rover rig" and (rig["width"], rig["height"]) == (100, 100)
    assert [(p["id"], p["asset"], p["name"], p["w"], p.get("parent")) for p in rig["parts"]] == \
        [("p1", body, "body", 100, None), ("p2", arm, "arm", 50, None)], "parts at their size against the first picture"
    assert rig["meta"] == "Character rig · 2 parts" and rig["prov"]["text"] == "Character rig · your drawing"
    assert r.get_json()["urls"][rid] == {"file": None, "proxy": None, "waveform": None}
    for bad in ({"parts": []}, {"parts": ["nope"]}, {"parts": [rid]}):
        assert client.post(f"/api/projects/{slug_a}/editor/rig", json=bad, headers=H).status_code == 400, bad
    # A pivot, a parent and a pose; a clip holding the pose along its length
    rig["parts"][1].update(x=75, px=0, parent="p1")
    rig["poses"] = {"wave": {"p2": {"rot": -90, "dx": 0, "dy": 0}}}
    doc["clips"].append({"id": "r1", "track": "char", "asset": rid, "name": "Rover rig", "start": 0, "len": 60,
                         "poses": [{"f": 0, "pose": "rest"}, {"f": 30, "pose": "wave"}]})
    r = client.put(f"/api/projects/{slug_a}/editor", json={"rev": doc["rev"], "doc": doc, "keep": "autosave"}, headers=H)
    assert r.status_code == 200, r.get_json()
    assert pl.export_credits(r.get_json()["doc"], 0, 60) == [
        {"name": "body.png", "provenance": "Your drawing · original", "credit": ""},
        {"name": "Rover rig", "provenance": "Character rig · your drawing", "credit": ""},
        {"name": "arm.png", "provenance": "Your drawing · original", "credit": ""}], "each picture once: the body's own clip first, then the rig and the part it alone uses"
    # Saved to the library with every part and the poses
    r = client.post("/api/library", json={"project": slug_a, "asset": rid, "clip": "r1", "name": "Rover rig"}, headers=H)
    assert r.status_code == 200, r.get_json()
    item = r.get_json()["item"]
    assert item["kind"] == "rig" and item["file"] is None and item["file_url"] is None and item["thumb_url"]
    assert sorted(item["files"]) == ["p1", "p2"] and item["poses"] == {"wave": {"p2": {"rot": -90, "dx": 0, "dy": 0}}}
    assert [p["parent"] for p in item["parts"]] == [None, "p1"] and item["parts"][1]["px"] == 0
    assert item["parts"][0]["prov"]["text"] == "Your drawing · original" and item["parts"][1]["width"] == 50
    lib = pl.library_dir()
    assert all((lib / f).is_file() for f in item["files"].values()) and (lib / item["thumb"]).is_file()
    assert r.get_json()["editor"]["doc"]["clips"][-1]["saved"] == item["id"]
    # Added to a second video: the parts come in as its own pictures, the rig points at them, the poses travel
    slug_b, pb = animation(client, "Rig episode two")
    r = client.post(f"/api/projects/{slug_b}/editor/library", json={"item": item["id"]}, headers=H)
    assert r.status_code == 200, r.get_json()
    rid_b, doc_b = r.get_json()["asset"], r.get_json()["doc"]
    rig_b = doc_b["assets"][rid_b]
    assert rig_b["kind"] == "rig" and rig_b["poses"] == item["poses"] and rig_b["prov"]["library"] == item["id"]
    assert rig_b["meta"] == "Character rig · 2 parts · from Rig episode one"
    parts_b = [doc_b["assets"][p["asset"]] for p in rig_b["parts"]]
    assert [a["kind"] for a in parts_b] == ["image", "image"] and all((pb / a["file"]).is_file() for a in parts_b)
    assert parts_b[0]["name"] == "Rover rig · body" and parts_b[0]["prov"]["library"] == item["id"]
    assert parts_b[1]["meta"] == "Part of Rover rig · from Rig episode one"
    assert (rig_b["parts"][1]["parent"], rig_b["parts"][1]["px"], rig_b["parts"][1]["x"]) == ("p1", 0, 75)
    # Removing the item deletes every file; the videos keep their copies
    assert client.delete(f"/api/library/{item['id']}", headers=H).status_code == 200
    assert not any((lib / f).exists() for f in item["files"].values()) and not (lib / item["thumb"]).exists()
    assert all((pb / a["file"]).is_file() for a in parts_b)


def test_a_speaking_rig_travels_through_the_library_with_its_mouth_shapes(client):
    slug_a, pa, body = with_picture(client, "Mouth episode one", rgba_png((100, 100)), "body.png")

    def upload(name):
        r = client.post(f"/api/projects/{slug_a}/editor/media", headers=H, content_type="multipart/form-data",
                        data={"file": (io.BytesIO(rgba_png((50, 20))), name), "name": name})
        assert r.status_code == 200, r.get_json()
        return r.get_json()["asset"]

    closed, opened = upload("closed.png"), upload("open.png")
    r = client.post(f"/api/projects/{slug_a}/editor/rig", json={"name": "Talker", "parts": [body, closed]}, headers=H)
    assert r.status_code == 200, r.get_json()
    rid, doc = r.get_json()["asset"], r.get_json()["doc"]
    # A narration with word timings in the video's folder, as the pipeline leaves it: one "a" over the first second
    (pa / "audio").mkdir(exist_ok=True)
    (pa / "audio" / "n.mp3").write_bytes(b"")
    pl.save_json(pa / "audio" / "n.json", {"characters": ["a"], "start": [0.0], "end": [1.0]})
    doc["assets"]["nar"] = {"kind": "audio", "file": "audio/n.mp3", "name": "Narration", "frames": 60, "align": "audio/n.json"}
    doc["assets"][rid]["parts"][1]["shapes"] = {"open": opened}
    doc["clips"] += [{"id": "n1", "track": "nar", "asset": "nar", "start": 0, "len": 60},
                     {"id": "r1", "track": "char", "asset": rid, "name": "Talker", "start": 0, "len": 60, "mouth": {"part": "p2", "nar": "n1"}}]
    r = client.put(f"/api/projects/{slug_a}/editor", json={"rev": doc["rev"], "doc": doc, "keep": "autosave"}, headers=H)
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["mouths"] == {"nar": "o" * 30 + "c" * 30}, "the preview gets a mouth track per narration with timings"
    assert r.get_json()["doc"]["clips"][-1]["mouth"] == {"part": "p2", "nar": "n1"}
    assert [c["name"] for c in pl.export_credits(r.get_json()["doc"], 0, 60)] == ["body.png", "Narration", "Talker", "closed.png", "open.png"]
    # Saved: the mouth's other picture travels as <item>-<part>-<shape>.png
    r = client.post("/api/library", json={"project": slug_a, "asset": rid, "clip": "r1", "name": "Talker"}, headers=H)
    assert r.status_code == 200, r.get_json()
    item = r.get_json()["item"]
    assert sorted(item["files"]) == ["p1", "p2", "p2.open"] and item["files"]["p2.open"].endswith("-p2-open.png")
    assert item["parts"][1]["shapes"]["open"]["width"] == 50 and "shapes" not in item["parts"][0]
    lib = pl.library_dir()
    assert all((lib / f).is_file() for f in item["files"].values())
    # Added to another video: the shape is that video's own picture and the part points at it
    slug_b, pb = animation(client, "Mouth episode two")
    r = client.post(f"/api/projects/{slug_b}/editor/library", json={"item": item["id"]}, headers=H)
    assert r.status_code == 200, r.get_json()
    rid_b, doc_b = r.get_json()["asset"], r.get_json()["doc"]
    mouth_b = doc_b["assets"][rid_b]["parts"][1]
    shape_b = doc_b["assets"][mouth_b["shapes"]["open"]]
    assert shape_b["kind"] == "image" and shape_b["name"] == "Talker · closed · open" and (pb / shape_b["file"]).is_file()
    assert shape_b["meta"] == "Part of Talker · from Mouth episode one" and shape_b["prov"]["library"] == item["id"]
    assert "shapes" not in doc_b["assets"][rid_b]["parts"][0]
    # Removing the item deletes the shape's file too
    assert client.delete(f"/api/library/{item['id']}", headers=H).status_code == 200
    assert not any((lib / f).exists() for f in item["files"].values())


def wav_bytes(seconds: float = 1.0) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\0\0" * int(8000 * seconds))
    return buf.getvalue()


def test_an_edit_saved_as_a_template_starts_other_videos(client):
    slug_a, pa, body = with_picture(client, "Template episode one", rgba_png((100, 100)), "body.png")
    # A narration with word timings and a title beside the picture; a picture no clip uses stays behind
    (pa / "audio").mkdir(exist_ok=True)
    (pa / "audio" / "n.wav").write_bytes(wav_bytes())
    pl.save_json(pa / "audio" / "n.json", {"characters": ["a"], "start": [0.0], "end": [1.0]})
    doc = client.get(f"/api/projects/{slug_a}/editor").get_json()["doc"]
    doc["assets"]["nar"] = {"kind": "audio", "file": "audio/n.wav", "name": "Narration", "frames": 30, "align": "audio/n.json"}
    doc["assets"]["spare"] = {"kind": "image", "file": "assets/spare.png", "name": "Spare", "width": 10, "height": 10}
    doc["clips"] += [{"id": "n1", "track": "nar", "asset": "nar", "start": 0, "len": 30},
                     {"id": "t1", "track": "title", "text": "Hello", "start": 0, "len": 30}]
    r = client.put(f"/api/projects/{slug_a}/editor", json={"rev": doc["rev"], "doc": doc, "keep": "autosave"}, headers=H)
    assert r.status_code == 200, r.get_json()
    # An empty edit is no template
    slug_e, _ = animation(client, "Template episode empty")
    r = client.post("/api/library", json={"project": slug_e, "template": True, "name": "Empty"}, headers=H)
    assert r.status_code == 400 and "nothing to save" in r.get_json()["error"]
    # Saved: the document with the assets its clips use, their files, the word timings and a thumbnail
    r = client.post("/api/library", json={"project": slug_a, "template": True, "name": "  Explainer ", "note": "Two layers"}, headers=H)
    assert r.status_code == 200, r.get_json()
    item = r.get_json()["item"]
    assert item["kind"] == "template" and item["name"] == "Explainer" and item["note"] == "Two layers"
    assert (item["canvas"], item["clips"], item["frames"], item["assets"], item["uses_ai"]) == ("9:16", 3, 90, 2, False)
    assert sorted(item["files"]) == sorted([body, "nar", "nar.align"]) and item["file"].endswith(".json")
    assert item["file_url"] is None and item["thumb_url"], "a template shows its thumbnail, not its document"
    lib = pl.library_dir()
    assert all((lib / f).is_file() for f in item["files"].values()) and (lib / item["thumb"]).is_file()
    stored = pl.load_json(lib / item["file"])
    assert set(stored["assets"]) == {body, "nar"} and stored["assets"]["nar"]["align"] == item["files"]["nar.align"]
    assert [c["id"] for c in stored["clips"]] == ["c1", "n1", "t1"] and "rev" not in stored
    assert any(it["id"] == item["id"] for it in client.get("/api/library").get_json()["items"])
    # A new video from the Videos page starts as the template, on the template's canvas, with its own copies
    r = client.post("/api/projects", json={"kind": "animation", "title": "Template episode two", "canvas": "16:9", "template": item["id"]}, headers=H)
    assert r.status_code == 200, r.get_json()
    slug_b, ed = r.get_json()["slug"], r.get_json()["editor"]
    pb, doc_b = pl.PROJECTS_DIR / slug_b, ed["doc"]
    assert doc_b["canvas"] == "9:16" and [c["id"] for c in doc_b["clips"]] == ["c1", "n1", "t1"] and doc_b["rev"] == 2
    assert set(doc_b["assets"]) == {body, "nar"}
    for aid in (body, "nar"):
        a = doc_b["assets"][aid]
        assert a["file"].startswith("editor/media/") and (pb / a["file"]).is_file(), a
        assert a["prov"]["library"] == item["id"] and a["prov"]["from_project"] == slug_a
    assert (pb / doc_b["assets"]["nar"]["align"]).is_file() and ed["mouths"] == {"nar": "o" * 30}, "the word timings came along"
    # The Start screen's way: an edit with clips is replaced only when asked, and kept as a revision first
    r = client.post(f"/api/projects/{slug_b}/editor/template", json={"item": item["id"]}, headers=H)
    assert r.status_code == 409
    r = client.post(f"/api/projects/{slug_b}/editor/template", json={"item": item["id"], "replace": True}, headers=H)
    assert r.status_code == 200 and r.get_json()["doc"]["rev"] == 3
    assert any(rv["reason"] == "replace" for rv in client.get(f"/api/projects/{slug_b}/editor/revisions").get_json())
    # A blank edit takes a template without asking; wrong items are refused and make no video
    slug_c, _ = animation(client, "Template episode three")
    assert client.post(f"/api/projects/{slug_c}/editor/template", json={"item": item["id"]}, headers=H).status_code == 200
    assert client.post(f"/api/projects/{slug_c}/editor/template", json={"item": "lib-nope", "replace": True}, headers=H).status_code == 400
    r = client.post("/api/projects", json={"kind": "animation", "title": "Template episode four", "template": "lib-nope"}, headers=H)
    assert r.status_code == 400 and not (pl.PROJECTS_DIR / "template-episode-four").exists()
    # Removing the template deletes its document, files and thumbnail; the videos keep their copies
    assert client.delete(f"/api/library/{item['id']}", headers=H).status_code == 200
    assert not (lib / item["file"]).exists() and not (lib / item["thumb"]).exists()
    assert not any((lib / f).exists() for f in item["files"].values())
    assert all((pb / a["file"]).is_file() for a in doc_b["assets"].values())
