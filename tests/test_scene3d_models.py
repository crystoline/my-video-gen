"""3D characters in an edit and the library (TASK-117, docs/SCENES_3D_PLAN.md D5): the asset kind and its rules; the
sample robot added through its job; a .glb imported with how it may be used, Blender's reading of it replaced by a
stand-in; what is refused; the library round trip into another video. One test reads the robot with the real
Blender."""
from __future__ import annotations

import io
import shutil

import pytest
from PIL import Image

import pipeline as pl
from helpers import H, REAL_BLENDER, fake_blender, needs_blender, new_project, wait
from videogen import scene3d

ROBOT_GLB = scene3d.ASSETS / "RobotExpressive.glb"


@pytest.fixture
def scenes3d(monkeypatch, tmp_path):
    """3D scenes switched on with a stand-in Blender, and Blender's reading of a model replaced by the sample's."""
    monkeypatch.setenv("SCENES_3D", "on")
    monkeypatch.setenv("BLENDER_PATH", str(fake_blender(tmp_path / "stand-in")))
    pl.configure()
    read = []

    def inspect(model, details, portrait=None):
        read.append(model)
        shutil.copy2(ROBOT_GLB.with_suffix(".json"), details)
        if portrait:
            Image.new("RGBA", (512, 512), (255, 120, 20, 200)).save(portrait)
        return pl.load_json(details)

    monkeypatch.setattr(pl, "inspect_model", inspect)
    return read


def edit(client) -> tuple[str, object]:
    slug, p = new_project(client)
    assert client.post(f"/api/projects/{slug}/editor/new", json={"canvas": "16:9"}, headers=H).status_code == 200
    return slug, p


def add(client, slug, want="done", **form) -> dict:
    r = client.post(f"/api/projects/{slug}/editor/model", data=form, headers=H, content_type="multipart/form-data")
    assert r.status_code == 200, r.get_json()
    return wait(client, r.get_json()["id"], want)


def glb(name="Fox.glb", data: bytes | None = None):
    return (io.BytesIO(ROBOT_GLB.read_bytes() if data is None else data), name)


def models(client, slug) -> dict:
    payload = client.get(f"/api/projects/{slug}/editor").get_json()
    return {aid: (a, payload) for aid, a in payload["doc"]["assets"].items() if a["kind"] == "model"}


def test_a_3d_character_is_an_asset_with_a_voice_that_no_clip_shows():
    doc = pl.new_document("16:9")
    doc["assets"]["m1"] = {"kind": "model", "file": "editor/models/m1.glb", "name": "Pip",
                           "voice": {"id": "minimax:Calm_Woman", "name": "Calm Woman"}}
    doc["assets"]["line"] = {"kind": "audio", "file": "editor/media/line.mp3", "frames": 60, "speaker": "m1"}
    doc = pl.validate_document(doc)
    assert doc["assets"]["m1"]["voice"]["id"] == "minimax:Calm_Woman" and pl.edit_characters(doc) == ["m1"]
    for track in ("char", "bg"):
        with pytest.raises(ValueError, match="Pip is a 3D character; it plays in a 3D scene and is not placed on a track"):
            pl.validate_document(dict(doc, clips=[{"id": "c1", "track": track, "asset": "m1", "start": 0, "len": 30}]))
    with pytest.raises(ValueError, match="must be a path inside the project"):
        pl.validate_document(dict(doc, assets={"m1": {"kind": "model", "file": "../elsewhere.glb"}}))
    with pytest.raises(ValueError, match="only a character rig has parts and poses"):
        pl.validate_document(dict(doc, assets={"m1": {"kind": "model", "file": "editor/models/m1.glb", "poses": {"up": {}}}}))


def test_the_sample_robot_joins_an_edit_and_a_shot_casts_it(client, fakes, scenes3d):
    slug, p = edit(client)
    job = add(client, slug, sample="1")
    assert job["label"] == "Add the sample 3D character" and any("14 clips (Dance, " in line for line in job["lines"])
    assert scenes3d == [], "the sample needs no reading by Blender"
    (aid, (asset, payload)), = models(client, slug).items()
    assert asset["name"] == "Robot" and asset["meta"] == "3D character · 14 clips · 3 expressions"
    assert asset["file"] == f"editor/models/{aid}.glb" and (p / asset["file"]).read_bytes() == ROBOT_GLB.read_bytes()
    assert asset["prov"]["license"] == "Free to use, no credit needed (CC0)" and "Quaternius" in asset["prov"]["text"]
    assert payload["urls"][aid]["thumb"] and payload["urls"][aid]["file"] is None
    shown = payload["models"][aid]
    assert len(shown["clips"]) == 14 and shown["expressions"] == ["Angry", "Surprised", "Sad"]
    assert shown["speaks"] == "it has no mouth, so it nods while it speaks"   # (TASK-121: its dialog says so)
    assert {"name": "Walking", "seconds": 0.958, "plays": "loop"} in shown["clips"] and shown["roles"]["walk"] == "Walking"   # (not its pace: the app's own)
    assert shown["hands"] == ["left", "right"] and shown["roles"]["sit"] == "Sitting" and shown["roles"]["stand"] == "Standing"
    assert client.get(payload["urls"][aid]["thumb"]).status_code == 200
    # A shot casts it by its asset id, and no other
    mine = pl.project_models(p, pl.load_document(p))
    shot = pl.clean_shot({"cast": [{"name": "Pip", "model": aid, "at": ["centre", "front"]}],
                          "acts": [{"who": "Pip", "at": 0, "clip": "Wave"}]}, mine)
    assert pl.shot_report(pl.plan_shot(shot, mine, (1920, 1080)))["warnings"] == []
    with pytest.raises(ValueError, match=f"cast.0.model: there is no 3D character 'robot' here \\(there is: {aid}\\)"):
        pl.clean_shot({"cast": [{"name": "Pip", "model": "robot", "at": ["centre", "front"]}]}, mine)
    # It speaks in a voice of its own, as any character does
    doc = pl.load_document(p)
    doc["assets"][aid]["voice"] = {"id": "minimax:Calm_Woman", "name": "Calm Woman"}
    pl.save_document(p, doc, doc["rev"])
    voice, picked = pl.speaker_voice(p, pl.load_document(p), aid)
    assert voice["id"] == "minimax:Calm_Woman" and voice["character"] == "Robot" and picked is False
    # A model whose details were lost is not cast, by name
    pl.model_files(p, asset)[1].unlink()
    assert pl.project_models(p, pl.load_document(p)) == {}


def test_a_3d_character_is_only_added_when_3d_scenes_are_ready(client, fakes, monkeypatch, tmp_path):
    slug, p = edit(client)
    r = client.post(f"/api/projects/{slug}/editor/model", data={"sample": "1"}, headers=H)
    assert r.status_code == 409 and r.get_json()["error"] == "Switch 3D scenes on in Settings → 3D scenes."
    monkeypatch.setenv("SCENES_3D", "on")
    pl.configure()
    r = client.post(f"/api/projects/{slug}/editor/model", data={"sample": "1"}, headers=H)
    assert r.status_code == 409 and "BLENDER_PATH points to" in r.get_json()["error"]
    assert client.get(f"/api/projects/{slug}/editor").get_json()["setup"]["model"] == [r.get_json()["error"]]
    other, _ = new_project(client)   # a video without an edit
    monkeypatch.setenv("BLENDER_PATH", str(fake_blender(tmp_path / "b")))
    pl.configure()
    r = client.post(f"/api/projects/{other}/editor/model", data={"sample": "1"}, headers=H)
    assert r.status_code == 409 and "no edit yet" in r.get_json()["error"]
    assert not (p / "editor" / "models").exists()


def test_a_glb_is_imported_with_how_it_may_be_used_and_a_bad_one_is_refused(client, fakes, scenes3d, monkeypatch):
    slug, p = edit(client)
    post = lambda **form: client.post(f"/api/projects/{slug}/editor/model", data=form, headers=H,   # noqa: E731
                                      content_type="multipart/form-data")
    # Asked before anything is kept: the licence, the credit's line, the kind of file
    for form, says in (({"file": glb()}, "Say how the model may be used"),
                       ({"file": glb(), "licence": "credit"}, "Give the credit's line"),
                       ({"file": glb("Fox.fbx"), "licence": "own"}, "A 3D character is a .glb file"),
                       ({"licence": "own"}, "Choose a .glb file")):
        r = post(**form)
        assert r.status_code == 400 and says in r.get_json()["error"], (says, r.get_json())
    assert not list((p / "uploads").glob("model_*")) and scenes3d == []
    # With a credit: kept in its provenance, named after its file, read by Blender once
    job = add(client, slug, file=glb("Low Poly Fox.glb"), licence="credit", credit="  Fox by  PixelMannen (CC BY 4.0) ")
    assert job["label"] == "Add the 3D character Low Poly Fox" and len(scenes3d) == 1
    (aid, (asset, payload)), = models(client, slug).items()
    assert asset["name"] == "Low Poly Fox" and asset["prov"]["credit"] == "Fox by PixelMannen (CC BY 4.0)"
    assert asset["prov"]["license"] == "Free to use with credit" and asset["prov"]["text"] == "3D model · Fox by PixelMannen (CC BY 4.0)"
    assert sorted(f.name for f in (p / "editor" / "models").iterdir()) == [f"{aid}.glb", f"{aid}.json", f"{aid}.png"]
    assert not list((p / "uploads").glob("model_*")), "the upload is not kept twice"
    # My own, under a name of its own; a credit typed beside "own" is not kept
    add(client, slug, file=glb(), licence="own", name="Foxy", credit="nobody")
    foxy = next(a for a, _ in models(client, slug).values() if a["name"] == "Foxy")
    assert foxy["prov"]["text"] == "Your own 3D model" and foxy["prov"]["credit"] == ""
    # Not a .glb inside, nothing in it, or too large: the job says so and nothing is left behind
    before = sorted(f.name for f in (p / "editor" / "models").iterdir())
    job = add(client, slug, "failed", file=glb(data=b"<html>not a model</html>"), licence="cc0")
    assert job["error"] == "Fox is not a .glb file (it does not start as one)"
    monkeypatch.setattr(pl, "inspect_model", lambda model, details, portrait=None: {"clips": [], "triangles": 0, "box": None})
    job = add(client, slug, "failed", file=glb(), licence="cc0")
    assert job["error"] == "Could not add Fox as a 3D character (there is no shape in it)"

    def broken(model, details, portrait=None):
        raise RuntimeError("Blender failed in inspect_model.py: the file is damaged")

    monkeypatch.setattr(pl, "inspect_model", broken)
    job = add(client, slug, "failed", file=glb(), licence="cc0")
    assert "Blender failed in inspect_model.py: the file is damaged" in job["error"]
    assert sorted(f.name for f in (p / "editor" / "models").iterdir()) == before and not list((p / "uploads").glob("model_*"))
    assert len(models(client, slug)) == 2
    monkeypatch.setattr(pl, "MODEL_MAX_BYTES", 1000)
    r = post(file=glb(), licence="cc0")
    assert r.status_code == 400 and "a 3D character can be up to" in r.get_json()["error"]
    assert not list((p / "uploads").glob("model_*"))
    # A model with no clips is kept as an item that stands still
    assert pl.model_meta({"clips": [], "expressions": []}) == "3D item · it has no movement clips, so it stands still"
    assert pl.model_meta({"clips": [{"name": "Walk"}], "expressions": ["Happy"]}) == "3D character · 1 clip · 1 expression"


def test_a_3d_character_goes_to_the_library_and_into_another_video(client, fakes, scenes3d):
    slug, p = edit(client)
    add(client, slug, sample="1")
    (aid, (asset, _)), = models(client, slug).items()
    doc = pl.load_document(p)
    doc["assets"][aid]["voice"] = {"id": "minimax:Calm_Woman", "name": "Calm Woman"}
    pl.save_document(p, doc, doc["rev"])
    r = client.post("/api/library", json={"project": slug, "asset": aid, "name": "Robo"}, headers=H)
    assert r.status_code == 200, r.get_json()
    item = r.get_json()["item"]
    assert item["kind"] == "model" and item["name"] == "Robo" and item["voice"]["id"] == "minimax:Calm_Woman"
    assert len(item["clips"]) == 14 and item["expressions"] == ["Angry", "Surprised", "Sad"] and item["thumb_url"]
    assert client.get(item["thumb_url"]).status_code == 200
    lib = pl.library_dir()
    assert {f"{item['id']}.glb", f"{item['id']}.model.json"} <= {f.name for f in lib.iterdir()}
    # Into a second video as its own copy, with its voice and where it came from
    second, q = edit(client)
    r = client.post(f"/api/projects/{second}/editor/library", json={"item": item["id"]}, headers=H)
    assert r.status_code == 200, r.get_json()
    copy_id = r.get_json()["asset"]
    copy = r.get_json()["doc"]["assets"][copy_id]
    assert copy["kind"] == "model" and copy["name"] == "Robo" and copy["voice"]["name"] == "Calm Woman"
    assert copy["prov"]["library"] == item["id"] and copy["prov"]["from_project"] == slug and copy["meta"] == asset["meta"]
    assert (q / copy["file"]).read_bytes() == ROBOT_GLB.read_bytes() and r.get_json()["urls"][copy_id]["thumb"]
    assert list(pl.project_models(q, pl.load_document(q))) == [copy_id]
    # The library's voice can be changed; removed from the library, both videos keep their own
    r = client.put(f"/api/library/{item['id']}/voice", json={"voice": ""}, headers=H)
    assert r.status_code == 200 and "voice" not in r.get_json()["item"]
    assert client.delete(f"/api/library/{item['id']}", headers=H).status_code == 200
    assert not [f for f in lib.iterdir() if f.name.startswith(item["id"])] and not (lib / "thumbs" / f"{item['id']}.png").exists()
    assert list(pl.project_models(p, pl.load_document(p))) == [aid] and list(pl.project_models(q, pl.load_document(q))) == [copy_id]


@needs_blender
def test_the_real_blender_reads_the_robot_and_draws_its_portrait(client, fakes, monkeypatch):
    monkeypatch.setenv("SCENES_3D", "on")
    monkeypatch.setenv("BLENDER_PATH", str(REAL_BLENDER))
    pl.configure()
    slug, p = edit(client)
    job = add(client, slug, file=glb("RobotExpressive.glb"), licence="cc0")
    assert any("14 clips (Dance, Death, Idle, Jump, No, Punch, Running, Sitting, Standing, ThumbsUp, Walking, WalkJump, "
               "Wave, Yes); expressions Angry, Surprised, Sad" in line for line in job["lines"])
    (aid, (asset, _)), = models(client, slug).items()
    assert asset["meta"] == "3D character · 14 clips · 3 expressions"
    read = pl.load_json(pl.model_files(p, asset)[1])
    assert read == pl.load_json(ROBOT_GLB.with_suffix(".json")), "the details that come with the app are what Blender reads"
    with Image.open(pl.model_files(p, asset)[2]) as portrait:
        assert portrait.size == (512, 512) and portrait.mode == "RGBA"
        alpha = portrait.getchannel("A")
        assert alpha.getextrema() == (0, 255) and alpha.getpixel((5, 5)) == 0 and alpha.getpixel((256, 256)) == 255
