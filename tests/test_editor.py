"""The Editor's timeline document (TASK-028): validation, saving with revisions, projects that are only an edit,
media added in the editor and captions from an SRT file."""
from __future__ import annotations

import io
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

import pipeline as pl
from helpers import H, job, needs_ffmpeg, new_project, png_bytes, wait

IMG = {"kind": "image", "file": "assets/x.png", "name": "X", "width": 100, "height": 50}
CLIP = {"kind": "video", "file": "assets/c.mp4", "name": "C", "width": 1920, "height": 1080, "frames": 90}
WAV = {"kind": "audio", "file": "audio/a.wav", "name": "A", "frames": 120}


def doc_with(assets=None, clips=None, **extra) -> dict:
    d = pl.new_document("9:16")
    d["assets"].update(assets or {})
    d["clips"].extend(clips or [])
    d.update(extra)
    return d


def animation(client, title: str, canvas: str = "9:16"):
    r = client.post("/api/projects", json={"kind": "animation", "title": title, "canvas": canvas}, headers=H)
    assert r.status_code == 200, r.get_json()
    slug = r.get_json()["slug"]
    return slug, pl.PROJECTS_DIR / slug


def test_a_document_validates_and_fills_in_the_defaults():
    d = doc_with({"a": IMG, "v": CLIP, "s": WAV}, [
        {"id": "t", "track": "title", "text": "Hi", "start": 0, "len": 30},
        {"id": "c", "track": "char", "asset": "a", "start": 10, "len": 40, "kfs": [{"f": 0, "x": -25}, {"f": 20}]},
        {"id": "b", "track": "bg", "asset": "v", "start": 0, "len": 60, "in": 30,
         "transition": {"effect": "fade", "frames": 15}},
        {"id": "n", "track": "nar", "asset": "s", "start": 0, "len": 120, "vol": 70},
        {"id": "k", "track": "cap", "link": "n", "text": "Hello", "start": 5, "len": 30}])
    clean = pl.validate_document(d)
    title = clean["clips"][0]
    assert (title["x"], title["y"], title["scale"], title["rot"], title["op"]) == (50, 50, 100, 0, 100)
    assert clean["clips"][1]["kfs"][0] == {"f": 0, "x": -25, "y": 50, "scale": 100, "rot": 0, "op": 100}
    assert clean["clips"][2]["in"] == 30 and clean["clips"][2]["transition"] == {"effect": "fade", "frames": 15}
    assert "x" not in clean["clips"][3] and clean["clips"][3]["vol"] == 70   # sound has no pose
    assert pl.timeline_length(clean) == 120 and pl.canvas_size(clean) == (1080, 1920)
    assert clean["version"] == 1 and clean["rev"] == 0


@pytest.mark.parametrize("clip, reason", [
    ({"id": "z", "track": "fx", "asset": "v", "start": 0, "len": 10}, "track"),
    ({"id": "z", "track": "bg", "asset": "nope", "start": 0, "len": 10}, "unknown asset"),
    ({"id": "z", "track": "bg", "asset": "v", "start": 0, "len": 40, "kfs": [{"f": 10}, {"f": 5}]}, "in order"),
    ({"id": "z", "track": "bg", "asset": "v", "start": 0, "len": 40, "kfs": [{"f": 50}]}, "past the clip"),
    ({"id": "z", "track": "bg", "asset": "v", "start": 0, "len": 80, "in": 30}, "runs past the end"),
    ({"id": "z", "track": "bg", "asset": "s", "start": 0, "len": 10}, "cannot go on Background"),
    ({"id": "z", "track": "nar", "asset": "a", "start": 0, "len": 10}, "cannot go on Narration"),
    ({"id": "z", "track": "char", "asset": "a", "start": 0, "len": 10, "transition": {"effect": "fade", "frames": 5}}, "Background"),
    ({"id": "z", "track": "title", "start": 0, "len": 10}, "needs its text"),
    ({"id": "z", "track": "cap", "text": "x", "link": "b", "start": 0, "len": 10}, "not a narration clip"),
    ({"id": "z", "track": "sfx", "asset": "s", "start": 0, "len": 10, "x": 10}, "pose"),
    ({"id": "b", "track": "bg", "asset": "v", "start": 0, "len": 10}, "twice"),
    ({"id": "z", "track": "mus", "asset": "s", "start": 0, "len": 10, "fade_in": 90}, "fade_in"),
    ({"id": "z", "track": "bg", "asset": "a", "start": 0, "len": 10, "in": 3}, "no offset"),
    ({"id": "z", "track": "bg", "asset": "v", "start": 0, "len": 40, "kfs": [{"f": 0, "ease": "wobble"}, {"f": 9}]}, "ease"),
])
def test_what_the_document_refuses(clip, reason):
    base = [{"id": "b", "track": "bg", "asset": "v", "start": 0, "len": 60}]
    with pytest.raises(ValueError, match=reason):
        pl.validate_document(doc_with({"a": IMG, "v": CLIP, "s": WAV}, base + [clip]))
    with pytest.raises(ValueError, match="muted"):
        pl.validate_document(doc_with({"v": CLIP}, base, muted={"bg": True}))
    with pytest.raises(ValueError, match="canvas"):
        pl.new_document("4:3")


def test_keys_carry_their_curve_to_the_next():
    """TASK-049: a keyframe and a pose key may name the curve to the next key; none is linear and is left out."""
    d = doc_with({"v": CLIP}, [{"id": "b", "track": "bg", "asset": "v", "start": 0, "len": 60,
                               "kfs": [{"f": 0, "x": 0, "ease": "ease_out"}, {"f": 30, "x": 100, "ease": "linear"}, {"f": 40}]}])
    kfs = pl.validate_document(d)["clips"][0]["kfs"]
    assert [k.get("ease") for k in kfs] == ["ease_out", "linear", None]
    assert pl.pose_at(d["clips"][0], 15)["x"] == pytest.approx(100 * (1 - 0.5 ** 3))   # half the time, seven eighths of the way
    assert set(pl.EASES) == {"linear", "ease_in", "ease_out", "ease_in_out", "overshoot", "hold"}


def test_the_music_ducking_is_part_of_the_document(monkeypatch):
    """TASK-048: a new edit ducks by EDITOR_DUCK_DB, an older document without the field does not, and the depth
    is checked."""
    assert pl.new_document("9:16")["duck"] == pl.EDITOR_DUCK_DB == 6
    assert pl.validate_document({"canvas": "16:9"})["duck"] == 0
    monkeypatch.setattr(pl, "EDITOR_DUCK_DB", 0.0)
    assert pl.new_document("16:9")["duck"] == 0
    with pytest.raises(ValueError, match="duck"):
        pl.validate_document({"canvas": "16:9", "duck": 30})
    with pytest.raises(ValueError, match="duck"):
        pl.validate_document({"canvas": "16:9", "duck": -1})


def test_a_sound_may_sit_on_any_audio_track():
    """TASK-047: a sound is not bound to Sound effects; the same file validates as narration, an effect or music."""
    d = doc_with({"s": WAV}, [{"id": f"a{i}", "track": t, "asset": "s", "start": i * 10, "len": 20} for i, t in enumerate(pl.AUDIO_TRACKS)])
    assert [c["track"] for c in pl.validate_document(d)["clips"]] == ["nar", "sfx", "mus"]


def test_saving_numbers_the_revisions_and_refuses_a_stale_one(tmp_path):
    p = tmp_path / "proj"
    p.mkdir()
    assert pl.load_document(p) is None
    one = pl.save_document(p, pl.new_document("16:9"), 0)
    assert one["rev"] == 1 and one["saved"] and pl.load_document(p)["rev"] == 1
    two = pl.save_document(p, dict(one, canvas="9:16"), 1)
    assert two["rev"] == 2 and pl.load_document(p)["canvas"] == "9:16"
    with pytest.raises(pl.StaleRevision) as e:
        pl.save_document(p, one, 1)
    assert e.value.current["rev"] == 2 and "revision 2" in str(e.value) and "revision 1" in str(e.value)
    assert pl.load_document(p)["canvas"] == "9:16"   # the stale save changed nothing
    three = pl.save_document(p, one, None)   # None: no check (the import, jobs)
    assert three["rev"] == 3 and pl.load_document(p)["canvas"] == "16:9"
    assert pl.list_revisions(p) == []   # nothing asked to keep one


def test_revisions_are_kept_throttled_pruned_and_restored(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "EDITOR_REVISIONS", 3)
    p = tmp_path / "proj"
    p.mkdir()
    d = pl.new_document("9:16")
    pl.save_document(p, d, 0, keep="autosave")   # rev 1: the first is kept
    pl.save_document(p, d, 1, keep="autosave")   # rev 2: too soon after it
    assert [r["rev"] for r in pl.list_revisions(p)] == [1]
    titled = dict(d, clips=[{"id": "t", "track": "title", "text": "v3", "start": 0, "len": 45}])
    pl.save_document(p, titled, 2, keep="leave")   # rev 3: leaving always keeps one
    monkeypatch.setattr(pl, "REVISION_EVERY", 0.0)
    for rev in (3, 4, 5):
        pl.save_document(p, d, rev, keep="autosave")   # revs 4, 5, 6 all kept now
    kept = pl.list_revisions(p)
    assert [r["rev"] for r in kept] == [6, 5, 4]   # pruned to EDITOR_REVISIONS, newest first
    assert kept[0]["reason"] == "autosave" and kept[0]["clips"] == 0 and kept[0]["canvas"] == "9:16"
    with pytest.raises(ValueError, match="revision 3"):
        pl.restore_revision(p, 3)   # pruned away
    pl.save_document(p, titled, 6, keep="leave")   # rev 7 with the title
    restored = pl.restore_revision(p, 5)   # the plain document again, as rev 8
    assert restored["rev"] == 8 and restored["clips"] == [] and pl.load_document(p)["rev"] == 8
    assert [(r["rev"], r["reason"]) for r in pl.list_revisions(p)][:2] == [(8, "restore"), (7, "leave")]
    assert pl.list_revisions(p)[1]["clips"] == 1 and pl.list_revisions(p)[1]["frames"] == 45


def test_a_project_can_be_only_an_edit(client):
    slug, p = animation(client, "Rover short")
    assert slug == "rover-short"
    assert not (p / "script.json").exists() and (p / "editor" / "timeline.json").exists()
    assert pl.load_meta(p)["kind"] == "animation" and pl.load_meta(p)["canvas"] == "9:16"
    card = next(c for c in client.get("/api/projects").get_json() if c["slug"] == slug)
    assert card["kind"] == "animation" and card["step"] == "edit" and card["title"] == "Rover short"
    assert card["editor"] == {"exists": True, "rev": 1, "canvas": "9:16", "clips": 0, "frames": 0, "seconds": 0,
                              "saved": card["editor"]["saved"], "exports": 0, "step": "edit"}
    detail = client.get(f"/api/projects/{slug}").get_json()
    assert detail["script"] is None and detail["scenes"] == 0 and detail["editor"]["canvas"] == "9:16"
    # The document round trip: read, change, save with the revision it was based on
    got = client.get(f"/api/projects/{slug}/editor").get_json()
    assert got["doc"]["rev"] == 1 and got["size"] == [1080, 1920] and got["frames"] == 0
    assert got["tracks"]["char"] == "Characters" and got["state"]["exists"]
    doc = got["doc"]
    doc["clips"].append({"id": "t1", "track": "title", "text": "Mars", "start": 0, "len": 60})
    r = client.put(f"/api/projects/{slug}/editor", json={"rev": 1, "doc": doc}, headers=H)
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["doc"]["rev"] == 2 and r.get_json()["frames"] == 60
    assert r.get_json()["doc"]["clips"][0]["x"] == 50   # the pose filled in
    stale = client.put(f"/api/projects/{slug}/editor", json={"rev": 1, "doc": doc}, headers=H)
    assert stale.status_code == 409 and stale.get_json()["stale"]
    assert stale.get_json()["current"]["doc"]["rev"] == 2 and "revision 2" in stale.get_json()["error"]
    bad = client.put(f"/api/projects/{slug}/editor", json={"rev": 2, "doc": dict(doc, canvas="4:3")}, headers=H)
    assert bad.status_code == 400 and "canvas" in bad.get_json()["error"]
    assert client.put(f"/api/projects/{slug}/editor", json={"rev": "2", "doc": doc}, headers=H).status_code == 400
    assert client.put(f"/api/projects/{slug}/editor", json={"rev": 2, "doc": doc, "keep": "x"}, headers=H).status_code == 400
    # Revisions over the API
    r = client.put(f"/api/projects/{slug}/editor", json={"rev": 2, "doc": doc, "keep": "leave"}, headers=H)
    assert r.status_code == 200 and r.get_json()["doc"]["rev"] == 3
    revs = client.get(f"/api/projects/{slug}/editor/revisions").get_json()
    assert [(x["rev"], x["reason"]) for x in revs][0] == (3, "leave")
    r = client.post(f"/api/projects/{slug}/editor/restore", json={"rev": 3}, headers=H)
    assert r.status_code == 200 and r.get_json()["doc"]["rev"] == 4
    # A new blank document replaces the edit only when asked to, and keeps it first
    assert client.post(f"/api/projects/{slug}/editor/new", json={"canvas": "16:9"}, headers=H).status_code == 409
    r = client.post(f"/api/projects/{slug}/editor/new", json={"canvas": "16:9", "replace": True}, headers=H)
    assert r.status_code == 200 and r.get_json()["doc"] == dict(pl.new_document("16:9"), rev=5, saved=r.get_json()["doc"]["saved"])
    assert client.get(f"/api/projects/{slug}/editor/revisions").get_json()[0]["reason"] == "replace"
    # What creating refuses
    assert client.post("/api/projects", json={"kind": "animation", "title": "Rover short"}, headers=H).status_code == 409
    assert client.post("/api/projects", json={"kind": "animation", "title": " "}, headers=H).status_code == 400
    assert client.post("/api/projects", json={"kind": "animation", "title": "Wide", "canvas": "4:3"}, headers=H).status_code == 400


def test_a_script_project_starts_an_edit_and_the_editor_waits_for_jobs(client, fakes):
    slug, p = new_project(client)
    got = client.get(f"/api/projects/{slug}/editor").get_json()
    assert got["doc"] is None and not got["state"]["exists"]
    r = client.post(f"/api/projects/{slug}/editor/new", json={"canvas": "16:9"}, headers=H)
    assert r.status_code == 200 and r.get_json()["size"] == [1920, 1080]
    card = client.get(f"/api/projects/{slug}").get_json()
    assert card["kind"] == "video" and card["step"] == "review" and card["editor"]["exists"]   # the script workflow is untouched
    fakes.factcheck_delay = 1.5
    running = job(client, slug, action="factcheck")
    doc = r.get_json()["doc"]
    assert client.put(f"/api/projects/{slug}/editor", json={"rev": 1, "doc": doc}, headers=H).status_code == 409
    assert client.post(f"/api/projects/{slug}/editor/restore", json={"rev": 1}, headers=H).status_code == 409
    wait(client, running)
    assert client.put(f"/api/projects/{slug}/editor", json={"rev": 1, "doc": doc}, headers=H).status_code == 200


def rgba_png(size=(64, 32)) -> bytes:
    img = Image.new("RGBA", size, (255, 0, 0, 0))
    img.putpixel((1, 1), (255, 0, 0, 255))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def upload(client, slug, data: bytes, filename: str, **form):
    return client.post(f"/api/projects/{slug}/editor/media", headers=H, content_type="multipart/form-data",
                       data={"file": (io.BytesIO(data), filename), **form})


def test_pictures_added_in_the_editor(client):
    slug, p = animation(client, "Pictures")
    r = upload(client, slug, rgba_png(), "rover.png", name="Rover drawing")
    assert r.status_code == 200, r.get_json()
    aid = r.get_json()["asset"]
    a = r.get_json()["doc"]["assets"][aid]
    assert a["kind"] == "image" and a["alpha"] and (a["width"], a["height"]) == (64, 32) and a.get("frames") is None
    assert a["name"] == "Rover drawing" and a["meta"] == "Transparent PNG · 64×32"
    assert a["prov"] == {"provider": "Your file", "chosen": "upload", "text": "Your drawing · original", "license": "",
                         "credit": ""}
    assert a["file"].startswith("editor/media/") and (p / a["file"]).exists()
    assert r.get_json()["urls"][aid]["file"].startswith(f"/files/{slug}/editor/media/") and r.get_json()["doc"]["rev"] == 2
    r = upload(client, slug, png_bytes((10, 20, 30), (40, 40)), "photo.png")
    b = r.get_json()["doc"]["assets"][r.get_json()["asset"]]
    assert not b["alpha"] and b["meta"] == "Image · 40×40" and b["prov"]["text"] == "Your file" and b["name"] == "photo.png"
    assert len(r.get_json()["doc"]["assets"]) == 2
    bad = upload(client, slug, b"not an image at all", "x.png")
    assert bad.status_code == 400 and "x.png" in bad.get_json()["error"]
    assert not list((p / "editor" / "media").glob("*.png"))[2:]   # the bad file was not kept
    assert upload(client, slug, b"abc", "notes.txt").status_code == 400
    assert upload(client, slug, b"", "").status_code == 400


@needs_ffmpeg
def test_clips_sounds_and_srt_files_added_in_the_editor(client, tmp_path):
    slug, p = animation(client, "Media")
    clip = tmp_path / "clip.mp4"
    pl.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc2=duration=3:size=320x180:rate=25", "-pix_fmt", "yuv420p",
            "-c:v", "libx264", "-preset", "ultrafast", clip])
    r = upload(client, slug, clip.read_bytes(), "clip.mp4")
    assert r.status_code == 200, r.get_json()
    vid = r.get_json()["asset"]
    v = r.get_json()["doc"]["assets"][vid]
    assert v["kind"] == "video" and v["frames"] == 90 and (v["width"], v["height"]) == (320, 180)
    assert v["meta"] == "Imported clip · 0:03"
    pl.wait_derived()
    proxy = p / "editor" / "proxies" / f"{vid}.mp4"
    assert proxy.exists() and pl.media_duration(proxy) == pytest.approx(3, abs=0.1)
    assert client.get(f"/api/projects/{slug}/editor").get_json()["urls"][vid]["proxy"].startswith(f"/files/{slug}/editor/proxies/")
    wav = tmp_path / "tone.wav"
    pl.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-af", "volume=4", "-ar", "44100", wav])
    r = upload(client, slug, wav.read_bytes(), "tone.wav", name="Motor hum")
    assert r.status_code == 200, r.get_json()
    sid = r.get_json()["asset"]
    s = r.get_json()["doc"]["assets"][sid]
    assert s["kind"] == "audio" and s["frames"] == 60 and s["meta"] == "Imported audio · 0:02" and s["name"] == "Motor hum"
    assert r.get_json()["urls"][sid]["waveform"] == f"/api/projects/{slug}/editor/waveform/{sid}"
    pl.wait_derived()
    assert (p / "editor" / "waveforms" / f"{sid}.json").exists()
    peaks = client.get(f"/api/projects/{slug}/editor/waveform/{sid}").get_json()
    assert len(peaks) == 60 and max(peaks) == pytest.approx(0.5, abs=0.02) and all(0 <= x <= 1 for x in peaks)
    assert client.get(f"/api/projects/{slug}/editor/waveform/{vid}").status_code == 404
    srt = "1\n00:00:00,500 --> 00:00:01,500\nHello\n\n2\n00:00:02,000 --> 00:00:03,000\nWorld\nagain\n"
    r = upload(client, slug, srt.encode(), "captions.srt", at="30")
    assert r.status_code == 200, r.get_json()
    caps = [c for c in r.get_json()["doc"]["clips"] if c["track"] == "cap"]
    assert [(c["text"], c["start"], c["len"]) for c in caps] == [("Hello", 45, 30), ("World again", 90, 30)]
    assert all("link" not in c for c in caps) and r.get_json()["asset"] is None
    assert upload(client, slug, b"no cues here", "empty.srt").status_code == 400
    # A clip on the timeline cannot run past its source
    doc = r.get_json()["doc"]
    doc["clips"].append({"id": "bg", "track": "bg", "asset": vid, "start": 0, "len": 100})
    r = client.put(f"/api/projects/{slug}/editor", json={"rev": doc["rev"], "doc": doc}, headers=H)
    assert r.status_code == 400 and "runs past" in r.get_json()["error"]
    # The imported sound may sit on Music, or any audio track, not only Sound effects (TASK-047)
    doc["clips"] = [c for c in doc["clips"] if c["id"] != "bg"] + [{"id": "hum", "track": "mus", "asset": sid, "start": 0, "len": 60, "vol": 35}]
    r = client.put(f"/api/projects/{slug}/editor", json={"rev": doc["rev"], "doc": doc}, headers=H)
    assert r.status_code == 200, r.get_json()


def test_the_editor_settings_are_saved_and_checked(client):
    r = client.put("/api/settings", json={"EDITOR_REVISIONS": 20, "EDITOR_PROXY_HEIGHT": 720}, headers=H)
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["settings"]["EDITOR_REVISIONS"] == 20 and pl.EDITOR_PROXY_HEIGHT == 720
    assert client.put("/api/settings", json={"EDITOR_REVISIONS": 2}, headers=H).status_code == 400
    assert client.put("/api/settings", json={"EDITOR_PROXY_HEIGHT": 4000}, headers=H).status_code == 400
    assert pl.EDITOR_REVISIONS == 20
    # The music ducking of a new edit (TASK-048)
    r = client.put("/api/settings", json={"EDITOR_DUCK_DB": 10}, headers=H)
    assert r.status_code == 200 and r.get_json()["settings"]["EDITOR_DUCK_DB"] == 10 and pl.new_document()["duck"] == 10
    assert client.put("/api/settings", json={"EDITOR_DUCK_DB": 30}, headers=H).status_code == 400
    assert client.put("/api/settings", json={"EDITOR_DUCK_DB": 6}, headers=H).status_code == 200


def test_the_editor_files_are_served(client):
    for name, kind in (("editor.js", "javascript"), ("pose.js", "javascript"), ("editor.css", "css"),
                       ("fonts/Geist-Bold.ttf", "font")):
        r = client.get(f"/static/{name}")
        assert r.status_code == 200 and (kind in r.content_type or name.endswith(".ttf")), (name, r.content_type)
    page = client.get("/").get_data(as_text=True)
    assert "editor.css" in page and "app.js" in page
    assert client.get("/static/../webui.py").status_code == 404


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is not installed")
def test_the_editor_module_passes_its_node_smoke_test():
    """webui/editor.js mounted on a stand-in DOM in Node: every part renders and every edit path runs."""
    root = Path(pl.__file__).resolve().parent
    r = subprocess.run(["node", "--test", str(root / "webui" / "tests" / "editor.test.mjs")], capture_output=True, text=True, cwd=root)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-3000:]


RIG = {"kind": "rig", "file": "", "name": "Rover", "width": 100, "height": 100,
       "parts": [{"id": "body", "asset": "a", "name": "Body"},
                 {"id": "arm", "asset": "a", "name": "Arm", "x": 75, "w": 50, "px": 0, "parent": "body"}],
       "poses": {"wave": {"arm": {"rot": -60}}}}
RIG_CLIP = {"id": "c", "track": "char", "asset": "r", "start": 0, "len": 60}


def test_a_character_rig_validates_and_its_clip_holds_poses():
    clip = dict(RIG_CLIP, poses=[{"f": 0, "pose": "rest"}, {"f": 30, "pose": "wave"}])
    clean = pl.validate_document(doc_with({"a": IMG, "r": RIG}, [clip]))
    rig = clean["assets"]["r"]
    assert rig["parts"][0] == {"id": "body", "asset": "a", "name": "Body", "x": 50, "y": 50, "w": 100, "px": 50, "py": 50}, "no parent is left out"
    assert rig["parts"][1]["parent"] == "body" and rig["parts"][1]["px"] == 0
    assert rig["poses"]["wave"]["arm"] == {"rot": -60, "dx": 0, "dy": 0}, "a pose fills in what it leaves out"
    assert clean["clips"][0]["poses"] == [{"f": 0, "pose": "rest"}, {"f": 30, "pose": "wave"}]
    assert clean["clips"][0]["x"] == 50, "a rig's clip is posed like any character"


@pytest.mark.parametrize("rig, clip, reason", [
    (dict(RIG, file="x.png"), None, "made of parts, not a file"),
    (dict(RIG, parts=[]), None, "at least one part"),
    (dict(RIG, width=None), None, "size of its box"),
    (dict(RIG, parts=[RIG["parts"][0], dict(RIG["parts"][1], asset="v")]), None, "needs a picture"),
    (dict(RIG, parts=[{"id": "p", "asset": "a", "parent": "nope"}]), None, "unknown part"),
    (dict(RIG, parts=[{"id": "a1", "asset": "a", "parent": "a2"}, {"id": "a2", "asset": "a", "parent": "a1"}]), None, "loop"),
    (dict(RIG, parts=[{"id": "p", "asset": "a"}, {"id": "p", "asset": "a"}]), None, "same id"),
    (dict(RIG, poses={"x": {"nope": {"rot": 1}}}), None, "unknown part"),
    (dict(RIG, poses={"rest": {}}), None, "usable pose name"),
    (dict(IMG, parts=[{"id": "p", "asset": "a"}]), None, "only a character rig has parts"),
    (None, dict(RIG_CLIP, track="bg"), "Characters only"),
    (None, dict(RIG_CLIP, poses=[{"f": 0, "pose": "nope"}]), "does not have"),
    (None, dict(RIG_CLIP, asset="a", poses=[{"f": 0, "pose": "wave"}]), "only a character rig has poses"),
    (None, dict(RIG_CLIP, poses=[{"f": 9, "pose": "wave"}, {"f": 3, "pose": "wave"}]), "in order"),
    (None, dict(RIG_CLIP, poses=[{"f": 70, "pose": "wave"}]), "past the clip"),
    (None, dict(RIG_CLIP, **{"in": 3}), "no offset"),
])
def test_what_a_rig_refuses(rig, clip, reason):
    with pytest.raises(ValueError, match=reason):
        pl.validate_document(doc_with({"a": IMG, "v": CLIP, "r": RIG if rig is None else rig}, [RIG_CLIP if clip is None else clip]))


MOUTH_RIG = dict(RIG, parts=[RIG["parts"][0], dict(RIG["parts"][1], shapes={"open": "a", "round": "a"})])
NAR = {"id": "n", "track": "nar", "asset": "w", "start": 0, "len": 60}


def test_a_rig_part_with_mouth_shapes_speaks_with_a_narration():
    clip = dict(RIG_CLIP, mouth={"part": "arm", "nar": "n"})
    clean = pl.validate_document(doc_with({"a": IMG, "w": WAV, "r": MOUTH_RIG}, [clip, NAR]))
    assert clean["clips"][0]["mouth"] == {"part": "arm", "nar": "n"}
    assert clean["assets"]["r"]["parts"][1]["shapes"] == {"open": "a", "round": "a"}
    assert "shapes" not in clean["assets"]["r"]["parts"][0], "a part that is no mouth has no shapes"
    loose = pl.validate_document(doc_with({"a": IMG, "w": WAV, "r": MOUTH_RIG}, [dict(RIG_CLIP, mouth={"part": "arm"})]))
    assert loose["clips"][0]["mouth"] == {"part": "arm"}, "following whatever narration plays"
    assert [aid for aid, _ in pl.range_assets(loose, 0, 60)] == ["r", "a"], "a mouth's pictures are credited once, after the rig"


@pytest.mark.parametrize("rig, clip, reason", [
    (dict(RIG, parts=[RIG["parts"][0], dict(RIG["parts"][1], shapes={"grin": "a"})]), None, "is not a mouth shape"),
    (dict(RIG, parts=[RIG["parts"][0], dict(RIG["parts"][1], shapes={"open": "v"})]), None, "open mouth of part arm needs a picture"),
    (None, dict(RIG_CLIP, mouth={"part": "nope"}), "is not a part of"),
    (None, dict(RIG_CLIP, mouth={"part": "arm", "nar": "c"}), "not a narration clip"),
    (None, dict(RIG_CLIP, asset="a", mouth={"part": "arm"}), "only a character rig has poses and a mouth"),
    (None, {"id": "c", "track": "cap", "text": "Hi", "start": 0, "len": 10, "mouth": {"part": "arm"}}, "only picture clips"),
])
def test_what_a_mouth_refuses(rig, clip, reason):
    with pytest.raises(ValueError, match=reason):
        pl.validate_document(doc_with({"a": IMG, "v": CLIP, "w": WAV, "r": MOUTH_RIG if rig is None else rig},
                                      [RIG_CLIP if clip is None else clip, NAR]))


def test_mouth_letters_follow_the_spoken_characters(tmp_path):
    align = {"characters": list("ma po"), "start": [0.0, 0.1, 0.2, 0.3, 0.4], "end": [0.1, 0.2, 0.3, 0.4, 0.5]}
    track = pl.visemes(align, 18)   # 0.6 s at 30 fps: three frames a character, closed after the last
    assert track == "ccc" + "ooo" + "ccc" + "ccc" + "rrr" + "ccc"
    assert [pl.viseme(ch) for ch in ("É", "7", "t", "!", "", "W", "B")] == ["o", "s", "s", "c", "c", "r", "c"]
    assert pl.visemes({}, 3) == "ccc" and pl.visemes(align, 0) == ""
    # a narration asset's track comes from its timings file; nothing without one
    (tmp_path / "audio").mkdir()
    pl.save_json(tmp_path / "audio" / "n.json", align)
    asset = {"kind": "audio", "file": "audio/n.mp3", "frames": 18, "align": "audio/n.json"}
    assert pl.mouth_track(tmp_path, asset) == track
    assert pl.mouth_track(tmp_path, dict(asset, frames=None)) == track[:15], "no length: as long as the timings"
    assert pl.mouth_track(tmp_path, dict(asset, align="audio/missing.json")) is None
    assert pl.mouth_track(tmp_path, {"kind": "audio", "file": "audio/x.wav"}) is None
    assert pl.mouth_tracks(tmp_path, {"assets": {"n": asset, "i": IMG}}) == {"n": track}
    assert pl.mouth_tracks(tmp_path, None) == {}
