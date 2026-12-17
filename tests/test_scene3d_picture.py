"""A 3D character from a picture with AI (TASK-125, docs/SCENES_3D_PLAN.md): what each picture-to-3D family is
asked and what is read from its answer; the job with stand-ins for fal.ai and Blender (the price first, the picture
uploaded once, the character with its AI label and its recorded spend, a model without a skeleton, a failure after
the service answered keeping what was paid for); the Assistant's card with its price; the two settings; and with
the real Blender, a walk and a run that came as two files joined into one character."""
from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

import pipeline as pl
from helpers import H, REAL_BLENDER, FakeResponse, needs_blender, run_job, say, use, wait
from test_ai import fal  # noqa: F401  (the fake fal.ai: its queue, its storage and its files)
from test_assistant import ask, card_of, claude_answers, decide, new_thread, on, quick   # noqa: F401 (on and quick are fixtures)
from test_editor import rgba_png, upload
from test_editor_ui import animation
from test_scene3d import use_blender
from test_scene3d_built import pip
from test_scene3d_edit import blender   # noqa: F401 (a fixture)

FILES = "https://v3.fal.media/files/"
MESHY = {   # an answer as fal.ai documents Meshy's, with a skeleton
    "model_glb": {"url": FILES + "plain.glb", "content_type": "model/gltf-binary"},
    "model_urls": {"glb": {"url": FILES + "plain.glb"}, "fbx": {"url": FILES + "plain.fbx"}, "usdz": None},
    "thumbnail": {"url": FILES + "thumb.png"}, "seed": 7, "rig_task_id": "rig-1",
    "rigged_character_glb": {"url": FILES + "rigged.glb"}, "rigged_character_fbx": {"url": FILES + "rigged.fbx"},
    "basic_animations": {"walking_glb": {"url": FILES + "walk.glb"}, "walking_fbx": {"url": FILES + "walk.fbx"},
                         "walking_armature_glb": {"url": FILES + "walk-bones.glb"},
                         "running_glb": {"url": FILES + "run.glb"}, "running_armature_glb": {"url": FILES + "run-bones.glb"}}}


def test_each_family_is_asked_in_its_own_words_and_its_answer_is_read():
    u = "https://v3.fal.media/files/rover.jpg"
    assert pl.model3d_request("meshy/v7.1/image-to-3d", u) == {"image_url": u, "pose_mode": "a-pose", "enable_rigging": True}
    assert pl.model3d_request("fal-ai/hunyuan3d/v2", u) == {"input_image_url": u, "textured_mesh": True}
    assert pl.model3d_request("fal-ai/hunyuan3d-v3/image-to-3d", u) == {"input_image_url": u}
    assert pl.model3d_request("fal-ai/trellis", u) == {"image_url": u}
    # The character with a skeleton is the one taken, and the walk and the run that came as files of their own
    assert pl.model3d_files(MESHY) == (FILES + "rigged.glb", {"Walking": FILES + "walk.glb", "Running": FILES + "run.glb"})
    assert pl.model3d_files(dict(MESHY, rigged_character_glb=None, basic_animations=None)) == (FILES + "plain.glb", {})
    assert pl.model3d_files({"model_urls": {"glb": {"url": FILES + "m.glb"}}}) == (FILES + "m.glb", {})
    assert pl.model3d_files({"model_mesh": {"url": FILES + "white.glb", "file_name": "white_mesh.glb"}, "seed": 1}) == (FILES + "white.glb", {})
    assert pl.model3d_files({"detail": "busy"}) == ("", {}) and pl.model3d_files({"model_mesh": "nothing"}) == ("", {})
    assert pl.model3d_files(dict(MESHY, basic_animations={"walking_glb": None, "running_glb": {"url": FILES + "run.glb"}}))[1] == {"Running": FILES + "run.glb"}


@pytest.fixture
def joins(blender, monkeypatch):   # noqa: F811
    """The stand-in Blender of test_scene3d_edit, which here also "joins" clips: what it was given (each file by
    what it holds), answered with a file that starts as a .glb does. `fail` makes the next join fail."""
    seen = {"calls": [], "fail": False}

    def run(script, args, timeout=120, **more):
        if script != "join_clips.py":
            return blender.run(script, args, timeout, **more)
        seen["calls"].append({a.split("=", 1)[0]: Path(a.split("=", 1)[1]).read_bytes() for a in map(str, args[1:])})
        if seen["fail"]:
            seen["fail"] = False
            raise RuntimeError("Blender stopped: MVG Running: the file has no skeleton that moves")
        Path(args[0]).write_bytes(b"glTF joined")
        return "MVG joined"

    monkeypatch.setattr(pl, "run_blender", run)
    return seen


def models_of(p: Path) -> dict:
    return {k: a for k, a in pl.load_document(p)["assets"].items() if a["kind"] == "model"}


def test_a_picture_becomes_a_3d_character_through_fal_and_what_was_paid_for_is_kept(client, joins, fal, monkeypatch):   # noqa: F811 (joins first: its Blender reads the settings again)
    slug, p = animation(client, "A character from a picture")
    r = upload(client, slug, rgba_png(), "rover.png", name="Rover drawing.png")
    assert r.status_code == 200, r.get_json()
    aid = r.get_json()["asset"]
    assert client.get(f"/api/projects/{slug}/editor").get_json()["setup"]["model_ai"] == []
    e = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "editor_model_ai", "source": aid}).get_json()
    assert [(i["service"], i["what"], i["usd"]) for i in e["items"]] == [("fal.ai", "make a 3D character from 1 picture", 1.4)]
    # A wrong request is refused before anything is sent
    for bad in ({"source": "nope"}, {}):
        assert client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "editor_model_ai", **bad}).status_code == 400, bad
    assert fal.calls["posts"] == [] and fal.calls["uploads"] == []

    # Meshy answers with a skeleton, a walk and a run: all three are downloaded and joined into one character
    fetched = []
    monkeypatch.setattr(pl, "download", lambda url, dest: (fetched.append(url), dest.write_bytes(b"glTF " + url.encode())))
    fal.state["result"] = MESHY
    j = run_job(client, slug, action="editor_model_ai", source=aid, name="  Rover   the dog ")
    [(_, _, data, _)] = fal.calls["uploads"]
    assert data[:2] == b"\xff\xd8", "the picture goes up once, as a JPEG"
    [(url, _, body)] = fal.calls["posts"]
    assert url == "https://queue.fal.run/meshy/v7.1/image-to-3d"
    assert body == {"image_url": FILES + "uploaded1.jpg", "pose_mode": "a-pose", "enable_rigging": True}
    assert fetched == [FILES + "rigged.glb", FILES + "walk.glb", FILES + "run.glb"]
    assert joins["calls"] == [{"Walking": b"glTF " + (FILES + "walk.glb").encode(), "Running": b"glTF " + (FILES + "run.glb").encode()}]
    assert j["stage"] == {"name": "Reading it in Blender", "step": 4, "of": 4}
    [(mid, a)] = models_of(p).items()
    assert a["name"] == "Rover the dog" and (p / a["file"]).read_bytes() == b"glTF joined"
    assert a["prov"] == {"provider": "fal.ai", "chosen": "ai", "license": "Your own model", "credit": "",
                         "text": "3D character · AI-generated · fal.ai · from Rover drawing.png",
                         "ai": {"model": "meshy/v7.1/image-to-3d", "from": aid, "job": j["id"]}}
    assert not list((p / "uploads").glob("model3d_*")), "nothing is left behind once it is in the edit"
    spent = pl.load_costs(p)[-1]
    assert (spent["service"], spent["task"], spent["usd"], spent["job"]) == ("fal.ai", "model3d", 1.4, j["id"])
    assert spent["what"] == "3D character from Rover drawing.png" and spent["model"] == "meshy/v7.1/image-to-3d"

    # Clips that cannot be joined: the character still joins the edit, without them
    joins["fail"] = True
    run_job(client, slug, action="editor_model_ai", source=aid)
    [b] = [m for k, m in models_of(p).items() if k != mid]
    assert b["name"] == "Rover drawing in 3D" and (p / b["file"]).read_bytes() == b"glTF " + (FILES + "rigged.glb").encode()

    # A model without a skeleton: asked in its own words, nothing to join
    monkeypatch.setattr(pl, "AI_MODEL3D_MODEL", "fal-ai/trellis")
    monkeypatch.setattr(pl, "AI_MODEL3D_COST", 0.02)
    fal.state["result"] = {"model_mesh": {"url": FILES + "statue.glb"}, "timings": {}}
    j3 = run_job(client, slug, action="editor_model_ai", source=aid, name="Statue")
    assert fal.calls["posts"][-1][0] == "https://queue.fal.run/fal-ai/trellis" and fal.calls["posts"][-1][2] == {"image_url": FILES + "uploaded3.jpg"}
    assert len(joins["calls"]) == 2
    [c] = [m for m in models_of(p).values() if m["name"] == "Statue"]
    assert (p / c["file"]).read_bytes() == b"glTF " + (FILES + "statue.glb").encode() and c["prov"]["ai"]["job"] == j3["id"]
    assert pl.load_costs(p)[-1]["usd"] == pytest.approx(0.02)

    # What the service made is paid for, so a failure after its answer keeps what was downloaded and says where
    before, paid = len(models_of(p)), len(pl.load_costs(p))
    monkeypatch.setattr(pl, "download", lambda url, dest: dest.write_bytes(b"<html>not a model</html>"))
    j4 = run_job(client, slug, "failed", action="editor_model_ai", source=aid)
    [kept] = (p / "uploads").glob("model3d_*")
    assert "is not a .glb file" in j4["error"] and "it is paid for" in j4["error"] and f"uploads/{kept.name}" in j4["error"]
    assert (kept / "character.glb").read_bytes() == b"<html>not a model</html>"
    assert len(models_of(p)) == before and len(pl.load_costs(p)) == paid + 1, "the spend is recorded all the same"
    # An answer without a model fails the job, and nothing joins the edit
    fal.state["result"] = {"detail": "busy"}
    j5 = run_job(client, slug, "failed", action="editor_model_ai", source=aid)
    assert "answered without a model" in j5["error"] and len(models_of(p)) == before
    # It needs fal.ai and 3D scenes, each refused with its fix
    monkeypatch.setattr(pl, "AI_VISUALS", "off")
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "editor_model_ai", "source": aid})
    assert r.status_code == 409 and "FAL_KEY" in r.get_json()["error"]
    monkeypatch.setattr(pl, "AI_VISUALS", "images")
    monkeypatch.setattr(pl, "SCENES_3D", False)
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "editor_model_ai", "source": aid})
    assert r.status_code == 409 and "Switch 3D scenes on" in r.get_json()["error"]
    assert "Switch 3D scenes on" in " ".join(client.get(f"/api/projects/{slug}/editor").get_json()["setup"]["model_ai"])


def test_the_assistant_offers_it_on_a_card_with_its_price_and_hears_what_the_character_can_do(client, fakes, on, quick, joins, fal, monkeypatch):   # noqa: F811
    slug, p = animation(client, "A character from a picture, asked for")
    aid = upload(client, slug, rgba_png(), "rover.png", name="Rover drawing.png").get_json()["asset"]
    assert "editor_model_ai" in pl.PLAN_ACTIONS and "editor_model_ai" in pl.system_text()
    monkeypatch.setattr(pl, "download", lambda url, dest: dest.write_bytes(b"glTF " + url.encode()))
    fal.state["result"] = MESHY
    fake = claude_answers(monkeypatch,
                          FakeResponse(use("run_action", "tu1", project="", action="editor_model_ai", scene=0,
                                           options={"source": aid, "name": "Rover"}), stop="tool_use"),
                          FakeResponse(say("Rover is a 3D character now.")))
    tid = new_thread(client, slug)
    card = card_of(ask(client, tid, "Make Rover 3D from his drawing", slug))
    assert card["waiting"] and card["title"] == "Make the 3D character Rover from a picture"
    assert [(i["service"], i["what"], i["usd"]) for i in card["estimate"]["items"]] == [("fal.ai", "make a 3D character from 1 picture", 1.4)]
    assert fal.calls["posts"] == [] and fal.calls["uploads"] == [] and not models_of(p), "nothing is sent before the creator decides"
    out = decide(client, tid, card["id"], "confirm", slug)
    wait(client, out["started"]["id"])
    [(mid, a)] = models_of(p).items()
    outcome = json.loads(fake.requests[1]["messages"][-1]["content"][0]["content"])
    assert outcome["status"] == "done" and outcome["confirmed"] and outcome["editor_changed"] == slug and outcome["asset"] == mid
    assert "Walking" in outcome["clips"] and outcome["holds_in"] and "scene3d" in outcome["next"]   # (the stand-in reads the sample robot)
    assert a["name"] == "Rover" and a["prov"]["ai"]["job"] == out["started"]["id"]
    # Not now: nothing is sent, and nothing is spent
    fake = claude_answers(monkeypatch,
                          FakeResponse(use("run_action", "tu2", project="", action="editor_model_ai", scene=0,
                                           options={"source": aid}), stop="tool_use"),
                          FakeResponse(say("Left as it is.")))
    def paid() -> int:
        return len([c for c in pl.load_costs(p) if c["service"] == "fal.ai"])

    posts = len(fal.calls["posts"])
    assert paid() == 1
    card = card_of(ask(client, tid, "And one more", slug))
    assert card["title"] == "Make a 3D character from a picture"
    decide(client, tid, card["id"], "decline", slug)
    assert len(fal.calls["posts"]) == posts and paid() == 1 and len(models_of(p)) == 1


def test_its_model_and_its_price_are_settings(client):
    for bad in ({"AI_MODEL3D_MODEL": "not a model"}, {"AI_MODEL3D_COST": -1}):
        assert client.put("/api/settings", headers=H, json=bad).status_code == 400, bad
    r = client.put("/api/settings", headers=H, json={"AI_MODEL3D_MODEL": "fal-ai/trellis", "AI_MODEL3D_COST": 0.02})
    assert r.status_code == 200, r.get_json()
    st = client.get("/api/status").get_json()["settings"]
    assert st["AI_MODEL3D_MODEL"] == pl.AI_MODEL3D_MODEL == "fal-ai/trellis" and st["AI_MODEL3D_COST"] == pl.AI_MODEL3D_COST == 0.02


@needs_blender
def test_the_real_blender_joins_a_walk_and_a_run_that_came_as_two_files(monkeypatch, tmp_path):
    monkeypatch.setenv("SCENES_3D", "on")
    use_blender(monkeypatch, REAL_BLENDER)
    plan = pl.plan_shaped(pl.clean_shaped(pip()), 30)
    files = {}
    for name, clip, called in (("Walking", "Walking", "Armature|walking_man|baselayer"), ("Running", "Wave", "Armature|running|baselayer")):
        one = dict(plan, clips=[dict(c, name=called) for c in plan["clips"] if c["name"] == clip])   # one movement in a file, named as a service names it
        pl.save_json(tmp_path / f"{name}.json", one)
        pl.run_blender("make_model.py", [tmp_path / f"{name}.json", tmp_path / f"{name}.glb"], timeout=300)
        files[name] = tmp_path / f"{name}.glb"
    alone = pl.inspect_model(files["Walking"], tmp_path / "alone.json")
    pl.run_blender("join_clips.py", [tmp_path / "joined.glb", *(f"{n}={f}" for n, f in files.items())], timeout=300)
    read = pl.inspect_model(tmp_path / "joined.glb", tmp_path / "joined.json")
    assert {c["name"]: c["seconds"] for c in read["clips"]} == {"Walking": 0.8, "Running": 1.6}, "each under its name, at its whole length"
    walk = next(c for c in read["clips"] if c["name"] == "Walking")
    assert walk["pace"] == pytest.approx(alone["clips"][0]["pace"], abs=0.01), "it walks as it did in its own file"
    assert (read["triangles"], read["bones"], read["hands"], read["expressions"]) == (
        alone["triangles"], alone["bones"], alone["hands"], alone["expressions"]), "one character, not two"
    model = pl.model_details(read, tmp_path / "joined.glb", "Joined")
    assert model["roles"]["walk"] == "Walking" and model["roles"]["run"] == "Running"
    # No clip is written twice (the importer leaves a track of its own on the skeleton that is kept): a file like
    # that breaks glTF's rule of one channel for one target, and every program that opens it complains
    raw = (tmp_path / "joined.glb").read_bytes()
    for a in json.loads(raw[20:20 + struct.unpack("<I", raw[12:16])[0]])["animations"]:
        targets = [(c["target"]["node"], c["target"]["path"]) for c in a["channels"]]
        assert len(targets) == len(set(targets)), f"{a['name']} moves a bone twice"
    # It has no clip to stand about in, so it keeps the pose it stopped in until its next clip eases in. Each kept
    # pose ends where that clip begins on its track: Blender refused the strip (and the render failed) when a
    # stretched pose ended a hair past its frames, as it did for one in two
    marks = ("left", "centre", "right", "centre", "left", "centre", "right", "centre")
    acts = [{"who": "Jo", "at": 0.2 + 2.3 * k, "for": 1.3 + 0.1 * (k % 3), "to": [mark, "front"]} | ({"clip": "Running"} if k % 2 else {})
            for k, mark in enumerate(marks)]
    models = {"joined": model}
    plan = pl.plan_shot(pl.clean_shot({"cast": [{"name": "Jo", "model": "joined", "at": ["far_left", "front"]}], "seconds": 19,
                                       "acts": acts}, models), models, (1920, 1080), 30)
    assert sum(1 for s in plan["cast"][0]["strips"] if s.get("hold")) >= len(marks) - 1, plan["cast"][0]["strips"]
    [still] = pl.render_stills(plan, tmp_path / "work", pl.render_quality("draft", (1920, 1080)), [300])
    assert Path(still).is_file()
    # A file that is not there fails the join (the job then keeps the character without its clips), and writes nothing
    with pytest.raises(RuntimeError):
        pl.run_blender("join_clips.py", [tmp_path / "bad.glb", f"Walking={files['Walking']}", f"Running={tmp_path / 'nothing.glb'}"], timeout=120)
    assert not (tmp_path / "bad.glb").exists()
