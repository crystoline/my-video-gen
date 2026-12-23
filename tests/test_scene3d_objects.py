"""Things in a 3D set that are models (TASK-139): any 3D model of the edit stands in a set as an item, behind its
mark, as tall as asked; and a thing the Assistant builds out of basic shapes (build_object), one piece with no clips.
The places are arithmetic; the app's flow runs with the stand-in Blender of test_scene3d_edit; one test builds a
snowman with the real Blender, stands it in a set and reads the frame's pixels."""
from __future__ import annotations

import json

import pytest
from PIL import Image

import pipeline as pl
import webui as wu
from helpers import H, REAL_BLENDER, needs_blender, needs_ffmpeg, run_job
from test_assistant import on   # noqa: F401 (on is a fixture)
from test_editor_ui import animation
from test_scene3d import ROBOT, use_blender
from test_scene3d_assistant import refused, write
from test_scene3d_built import builds, solid   # noqa: F401 (builds is a fixture)
from test_scene3d_edit import blender, character, shown   # noqa: F401 (blender is a fixture)

WIDE = (1920, 1080)
PIP = {"name": "Pip", "model": "robot", "at": ["centre", "front"]}
DUCK_BOX = {"min": [-0.5, -0.6, 0.0], "max": [0.5, 0.6, 1.2]}   # a unit across, 1.2 deep and 1.2 tall


def cake(**more) -> dict:
    """A thing as Claude writes one: a cake of two tiers with a cherry on it, 0.74 units tall."""
    return {"name": "Cake", "shapes": [solid("tube", [0, 0.2, 0], [1.0, 0.4, 1.0], "#f4d7a1"),
                                       solid("tube", [0, 0.5, 0], [0.7, 0.2, 0.7], "#f06aa8"),
                                       solid("ball", [0, 0.68, 0], [0.12, 0.12, 0.12], "#e8463c", mouth=True)]} | more


def with_items(items: list, kit: str = "park") -> dict:
    return {"stage": {"kit": kit, "seed": 3, "items": items}, "cast": [PIP], "seconds": 2,
            "camera": {"frame": "wide", "on": []}, "acts": []}


def test_a_3d_model_stands_in_a_set_behind_its_mark_as_tall_as_asked(tmp_path):
    file = tmp_path / "duck.glb"
    file.write_bytes(b"glTF" + bytes(40))
    models = dict(ROBOT, duck=pl.model_details({"box": DUCK_BOX, "height": 1.2}, file, "Duck"))
    kept = pl.clean_shot(with_items([{"model": "duck", "at": ["left", "middle"]},
                                     {"model": "duck", "at": ["right", "back"], "size": 3, "turn": 90, "kind": ""},
                                     {"kind": "tree", "at": ["far_left", "back"]},
                                     {"model": "duck", "at": ["far_right", "front"], "size": 8}]), models)
    # It is kept as it was written: a model or a kind, and nothing it did not say
    assert kept["stage"]["items"] == [{"model": "duck", "at": ["left", "middle"]}, {"model": "duck", "at": ["right", "back"], "size": 3.0, "turn": 90.0},
                                      {"kind": "tree", "at": ["far_left", "back"]}, {"model": "duck", "at": ["far_right", "front"], "size": 8.0}]
    assert pl.shot_models(kept) == ["robot", "duck", "duck", "duck"]
    plan = pl.plan_shot(kept, models, WIDE)
    own = [i for i in plan["stage"]["items"] if i["kind"] in ("model", "tree")][-4:]   # (after what the seed scattered)
    # Behind its mark by half its own depth and a little, so one who stands at the mark is in front of it; as tall as
    # it is cast, or as its size says; never further behind than three units
    assert own == [{"kind": "model", "file": str(file), "box": DUCK_BOX, "height": 1.2, "x": -2.2, "y": pytest.approx(2.2 + 0.6 + 0.45), "turn": 0},
                   {"kind": "model", "file": str(file), "box": DUCK_BOX, "height": 3.0, "x": 2.2, "y": pytest.approx(4.4 + 1.5 + 0.45), "turn": 90.0},
                   {"kind": "tree", "x": -4.4, "y": 4.4 + 1.4, "size": 1.0, "turn": 0},
                   {"kind": "model", "file": str(file), "box": DUCK_BOX, "height": 8.0, "x": 4.4, "y": pytest.approx(0.0 + 3.0), "turn": 0}]
    assert isinstance(pl.shot_report(plan)["warnings"], list), "the report reads a set with models in it"
    # With no place (a layer) a model is all the set there is
    layer = pl.plan_shot(pl.clean_shot(with_items([{"model": "duck", "at": ["left", "middle"]}], kit="none"), models), models, WIDE)
    assert [i["kind"] for i in layer["stage"]["items"]] == ["model"]

    # What is refused, with its place
    def refusal(items: list) -> str:
        with pytest.raises(ValueError) as e:
            pl.clean_shot(with_items(items), models)
        return str(e.value)

    one_of = "an item is a kind (one of the list) or a model (a 3D model's id), one of the two"
    assert refusal([{"at": ["left", "middle"]}]) == f"The 3D shot was not saved: stage.items.0: {one_of}"
    assert one_of in refusal([{"kind": "tree", "model": "duck", "at": ["left", "middle"]}])
    assert "stage.items.0: size and turn are for an item that is a model" in refusal([{"kind": "tree", "at": ["left", "middle"], "size": 2}])
    assert refusal([{"model": "goose", "at": ["left", "middle"]}]) == \
        "The 3D shot was not saved: stage.items.0.model: there is no 3D model 'goose' here (there are: duck, robot)"
    assert "stage.items.0.size: Input should be less than or equal to 8" in refusal([{"model": "duck", "at": ["left", "middle"], "size": 30}])
    assert "stage.items.0.kind: Input should be 'tree', 'bush'" in refusal([{"kind": "duck", "at": ["left", "middle"]}])

    # The clip is kept by what the model's file holds, not by where it is
    quality = pl.render_quality("draft", WIDE)
    key, elsewhere = pl.shot_key(plan, quality), tmp_path / "copy.glb"
    elsewhere.write_bytes(file.read_bytes())
    moved = pl.plan_shot(kept, dict(models, duck=pl.model_details({"box": DUCK_BOX, "height": 1.2}, elsewhere, "Duck")), WIDE)
    assert moved["stage"]["items"] != plan["stage"]["items"] and pl.shot_key(moved, quality) == key
    elsewhere.write_bytes(b"glTF" + bytes(41))
    assert pl.shot_key(moved, quality) != key


def test_a_thing_is_checked_and_planned_as_one_piece_with_no_clips():
    made = pl.clean_object(dict(cake(), name="  A   cake "))
    assert made["name"] == "A cake" and len(made["shapes"]) == 3 and not any(s["mouth"] for s in made["shapes"]), "a thing has no mouth"
    plan = pl.plan_object(made)
    assert plan["clips"] == [] and list(plan["bones"]) == ["Hips", "Body"] and plan["bones"]["Hips"]["parent"] is None
    assert [(s["shape"], s["bone"], s["at"], s["size"]) for s in plan["shapes"]] == [
        ("tube", "Body", [0, 0, 0.2], [0.5, 0.5, 0.2]), ("tube", "Body", [0, 0, 0.5], [0.35, 0.35, 0.1]),
        ("ball", "Body", [0, 0, 0.68], [0.06, 0.06, 0.06])], "in Blender's axes: its foot on the ground, z up"
    assert not any("mouth" in s for s in plan["shapes"])

    def refusal(data) -> str:
        with pytest.raises(ValueError) as e:
            pl.clean_object(data)
        return str(e.value)

    assert refusal("a cake") == "A thing to build is an object with name and shapes"
    assert refusal({"name": "Cake"}) == "The object was not built: shapes: Field required"
    assert "The object was not built: name: Field required" in refusal({"shapes": cake()["shapes"]})
    assert "shapes.1.shape: Input should be 'ball', 'box', 'tube' or 'cone'" in refusal(cake(shapes=[cake()["shapes"][0], solid("star", [0, 1, 0], [1, 1, 1])]))
    assert "shapes.0.colour" in refusal(cake(shapes=[solid("ball", [0, 1, 0], [1, 1, 1], "red")]))
    assert f"shapes: List should have at most {pl.MAX_OBJECT_SOLIDS} items" in refusal(cake(shapes=cake()["shapes"] * 21))
    assert "parts" in refusal(dict(cake(), parts={})), "it is not a character: it has no parts"


def build(slug, thing: dict, refused: bool = False):
    """A build_object call run as a turn runs it: its result, or with `refused` what it was refused with."""
    out, bad = pl.run_tool(wu.ASSISTANT_HOST, slug, "build_object", dict(thing, project=""))
    assert bad == refused, out
    return out if bad else json.loads(out[0]["text"] if isinstance(out, list) else out)


@needs_ffmpeg
def test_the_assistant_builds_a_thing_and_a_shot_that_stands_it_in_its_set_is_ai_media(client, fakes, on, builds, monkeypatch):
    slug, p = animation(client, "A thing built")
    names = [d["name"] for d in pl.assist_definitions()]
    assert "build_object" in names and "build_object" in pl.system_text()
    items = next(d for d in pl.assist_definitions() if d["name"] == "scene3d")["input_schema"]["properties"]["stage"]["properties"]["items"]["items"]["properties"]
    assert set(items) == {"kind", "model", "size", "turn", "at"}
    made = build(slug, cake())
    doc = pl.load_document(p)
    aid, asset = made["asset"], doc["assets"][made["asset"]]
    assert made["done"] == "the edit: Cake built in 3D, a thing for a set" and made["editor_changed"] == slug
    assert "stage.items takes {model: this id" in made["next"] and made["stands"].endswith(" units tall")
    # What Blender was given: one piece, no clips (the stand-in then reads every model as the sample robot)
    assert len(builds) == 1 and builds[0]["clips"] == [] and list(builds[0]["bones"]) == ["Hips", "Body"] and len(builds[0]["shapes"]) == 3
    assert asset["kind"] == "model" and asset["name"] == "Cake" and (p / asset["file"]).read_bytes()[:4] == b"glTF"
    assert asset["prov"] == {"provider": "Claude", "chosen": "ai", "license": "Your own model", "credit": "",
                             "text": "3D item · built from shapes by Claude · AI-generated", "ai": {"model": "Claude", "built": True}}
    # It may be taller than a character (the stand-in's robot is 4.03 units: a character is cut to 4)
    assert pl.project_models(p, doc)[aid]["height"] == pytest.approx(4.03, abs=0.01)

    # A shot stands it in its set by its id; rendered, the clip is AI media though its cast is not
    robot = character(client, slug)
    sid = write(slug, robot, stage={"kit": "park", "seed": 3, "items": [{"model": aid, "at": ["left", "middle"], "size": 0.8}]})["asset"]
    assert pl.read_scene3d(p, sid)["shot"]["stage"]["items"] == [{"model": aid, "at": ["left", "middle"], "size": 0.8}]
    run_job(client, slug, action="editor_scene3d", asset=sid, quality="draft")
    assert pl.load_document(p)["assets"][sid]["prov"]["ai"] == {"model": "Claude", "built": True}
    assert shown(client, slug)["scenes3d"][sid]["state"] == "rendered"
    # A model that is not of this edit is refused where it is
    assert "stage.items.0.model: there is no 3D model 'nothere' here" in \
        refused(slug, robot, stage={"kit": "park", "items": [{"model": "nothere", "at": ["left", "middle"]}]})
    # Undone: the thing leaves the edit, and the scene that stands it in its set says why it is out of date
    doc = pl.load_document(p)
    del doc["assets"][aid]
    assert client.put(f"/api/projects/{slug}/editor", json={"doc": doc, "rev": doc["rev"]}, headers=H).status_code == 200
    assert shown(client, slug)["scenes3d"][sid]["why"] == "a 3D model that stands in its set is no longer in the edit"
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "editor_scene3d", "asset": sid})
    assert r.status_code == 400 and "stage.items.0.model: there is no 3D model" in r.get_json()["error"]

    # What is refused: a thing that cannot be built; nothing is given to Blender
    assert "The object was not built: shapes.0.shape: Input should be 'ball', 'box', 'tube' or 'cone'" in \
        build(slug, cake(shapes=[solid("star", [0, 1, 0], [1, 1, 1])]), refused=True)
    assert len(builds) == 1
    r = client.post(f"/api/projects/{slug}/editor/build", json={"object": {"name": "Nothing"}}, headers=H)
    assert r.status_code == 400 and "shapes: Field required" in r.get_json()["error"]
    monkeypatch.setenv("SCENES_3D", "off")
    pl.configure()
    assert "build_object" not in [d["name"] for d in pl.assist_definitions()] and "build_object" not in pl.system_text()


@needs_blender
def test_the_real_blender_builds_a_snowman_and_stands_it_in_a_set(client, fakes, monkeypatch, tmp_path):
    monkeypatch.setenv("SCENES_3D", "on")
    use_blender(monkeypatch, REAL_BLENDER)
    slug, p = animation(client, "A snowman built for real")
    white, coal = "#f6f8fb", "#20242c"
    snowman = {"name": "Snowman", "shapes": [
        solid("ball", [0, 0.45, 0], [1.0, 0.9, 1.0], white), solid("ball", [0, 1.1, 0], [0.72, 0.66, 0.72], white),
        solid("ball", [0, 1.6, 0], [0.5, 0.48, 0.5], white), solid("cone", [0, 1.6, 0.34], [0.1, 0.3, 0.1], "#f08a24", turn=[90, 0, 0]),
        solid("ball", [-0.1, 1.68, 0.22], [0.06, 0.06, 0.06], coal), solid("ball", [0.1, 1.68, 0.22], [0.06, 0.06, 0.06], coal),
        solid("tube", [0, 1.86, 0], [0.5, 0.04, 0.5], coal), solid("tube", [0, 2.0, 0], [0.32, 0.28, 0.32], coal)]}
    aid, doc = pl.build_object(p, snowman)
    asset = doc["assets"][aid]
    glb, _details, portrait = pl.model_files(p, asset)
    assert glb.read_bytes()[:4] == b"glTF" and asset["meta"] == "3D item · it has no movement clips, so it stands still"
    models = pl.project_models(p, doc)
    model = models[aid]
    # Read back as any model is: no clips, as tall as it was built, its foot on the ground and its nose to the front
    assert model["clips"] == {} and model["height"] == pytest.approx(2.14, abs=0.01)
    box = model["box"]
    assert box["min"][2] == pytest.approx(0, abs=0.01) and box["max"][2] == pytest.approx(2.14, abs=0.01)
    assert box["min"][0] == pytest.approx(-0.5, abs=0.01) and box["min"][1] == pytest.approx(-0.5, abs=0.02)
    with Image.open(portrait) as im:
        assert im.size == (512, 512) and im.convert("RGBA").getchannel("A").getextrema()[1] == 255, "it is in its picture"

    # One frame of a plain place with it at the left, and one without: where the app says it stands the frame is
    # white with it and the backdrop's colour without it, and the robot is where it was
    models = dict(models, robot=pl.sample_model())

    def planned(items: list) -> dict:
        return pl.plan_shot(pl.clean_shot({"stage": {"kit": "plain", "seed": 0, "items": items, "sky": "#3050a0", "ground": "#406040"},
                                           "cast": [PIP], "seconds": 1, "camera": {"frame": "wide", "on": []}, "acts": []}, models), models, (320, 180))

    bare, stood = planned([]), planned([{"model": aid, "at": ["left", "middle"]}])
    [item] = [i for i in stood["stage"]["items"] if i["kind"] == "model"]
    assert (item["x"], item["height"]) == (-2.2, pytest.approx(2.14, abs=0.01)) and item["y"] == pytest.approx(2.2 + 0.5 + 0.45, abs=0.03)
    job, without, with_it = tmp_path / "set.json", tmp_path / "bare.png", tmp_path / "stood.png"
    common = {"size": [320, 180], "samples": 4, "had": 0}
    pl.save_json(job, pl.for_blender({"plans": [   # (its paths as the Blender in use reads them: TASK-129)
        {k: bare[k] for k in ("fps", "frames", "stage", "cast", "camera", "look")} | common | {"render": [[1, str(without)]]},
        {k: stood[k] for k in ("fps", "frames", "stage", "cast", "camera", "look")} | common | {"render": [[1, str(with_it)]]}]}))
    pl.run_blender("build_scene.py", [job])
    place_, aim = pl.camera_at(stood["camera"], 1)
    lens = stood["camera"]["lens"]

    def pixel(picture, point: tuple) -> tuple:
        across, down, far = pl.on_screen(place_, aim, lens, (320, 180), point)
        assert far > 0 and 0 < across < 1 and 0 < down < 1, (point, across, down)
        return picture.getpixel((int(across * 320), int(down * 180)))

    with Image.open(without) as a, Image.open(with_it) as b:
        a, b = a.convert("RGB"), b.convert("RGB")
        belly, head = (item["x"], item["y"] - 0.3, 0.5), (item["x"] + 0.18, item["y"], 1.55)
        for point in (belly, head):
            there, not_there = pixel(b, point), pixel(a, point)
            assert min(there) > 150 and max(there) - min(there) < 60, f"snow at {point}: {there}"
            assert not (min(not_there) > 150 and max(not_there) - min(not_there) < 60), f"nothing there without it: {not_there}"
        hat = pixel(b, (item["x"], item["y"] - 0.1, 2.0))
        assert max(hat) < 90, f"its hat is dark: {hat}"
        far_side = (2.2, 2.2, 1.0)   # (the same place on the other side of the stage: nothing stands there)
        assert max(abs(x - y) for x, y in zip(pixel(a, far_side), pixel(b, far_side))) < 12
