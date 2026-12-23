"""Characters Claude builds in 3D out of basic shapes (TASK-124, docs/SCENES_3D_PLAN.md): the data checked; the
bones laid through its joints and its limbs made for both sides; the walk the app makes, by arithmetic (a foot on
the ground goes back evenly and stays at its height); the Assistant's build_character through the app with a
stand-in Blender (its picture sent to Claude, Undo, the AI label reaching a shot that casts it); and one built,
read back, walked, waved and spoken with the real Blender."""
from __future__ import annotations

import base64
import io
import json
import math
import re
from pathlib import Path

import pytest
from PIL import Image, ImageChops

import pipeline as pl
import webui as wu
from helpers import H, REAL_BLENDER, FakeResponse, needs_blender, needs_ffmpeg, run_job, say
from test_assistant import ask, blocks_of, claude_answers, new_thread, on, tool   # noqa: F401 (on is a fixture)
from test_editor_ui import animation
from test_scene3d import use_blender
from test_scene3d_edit import blender, place, shot   # noqa: F401 (blender is a fixture)

SKIN, BLUE = "#f2a33a", "#3c7be8"


def solid(shape: str, at: list, size: list, colour: str = SKIN, **more) -> dict:
    return dict({"shape": shape, "at": at, "size": size, "colour": colour}, **more)


def pip(**parts) -> dict:
    """A small character as Claude writes one: two units tall, its limbs on its left only. `parts` replace its own
    (None leaves one out)."""
    own = {"body": {"shapes": [solid("ball", [0, 1.0, 0], [0.8, 0.8, 0.6])]},
           "head": {"shapes": [solid("ball", [0, 1.7, 0], [0.6, 0.6, 0.6]),
                               solid("cone", [0, 1.7, 0.35], [0.1, 0.2, 0.1], "#e8463c", turn=[90, 0, 0]),   # a nose, to the front
                               solid("ball", [0, 1.55, 0.28], [0.2, 0.04, 0.08], "#3a1418", mouth=True)]},
           "arm": {"shapes": [solid("tube", [0.5, 1.05, 0], [0.16, 0.5, 0.16], BLUE)]},
           "hand": {"shapes": [solid("ball", [0.5, 0.7, 0], [0.2, 0.2, 0.2])]},
           "leg": {"shapes": [solid("tube", [0.2, 0.4, 0], [0.2, 0.6, 0.2], BLUE)]},
           "foot": {"shapes": [solid("box", [0.2, 0.05, 0.1], [0.24, 0.1, 0.4], "#5a3a22")]}}
    return {"name": "Pip", "parts": {k: v for k, v in (own | parts).items() if v is not None}}


def planned(**parts) -> dict:
    return pl.plan_shaped(pl.clean_shaped(pip(**parts)), 30)


def refusal(data) -> str:
    with pytest.raises(ValueError) as e:
        pl.clean_shaped(data)
    return str(e.value)


def build(slug, character: dict, refused: bool = False):
    """A build_character call run as a turn runs it (its own input `name` is why helpers' tool() cannot carry it):
    its result, or with `refused` what it was refused with."""
    out, bad = pl.run_tool(wu.ASSISTANT_HOST, slug, "build_character", dict(character, project=""))
    assert bad == refused, out
    return out if bad else json.loads(out[0]["text"] if isinstance(out, list) else out)


def test_a_character_is_checked_and_its_bones_go_through_its_joints_on_both_sides():
    made = pl.clean_shaped(dict(pip(), name="  Pip   the first "))
    assert made["name"] == "Pip the first" and list(made["parts"]) == ["body", "head", "arm", "hand", "leg", "foot"]
    assert made["parts"]["arm"] == {"joint": None, "shapes": [
        {"shape": "tube", "at": (0.5, 1.05, 0.0), "size": (0.16, 0.5, 0.16), "colour": BLUE, "turn": (0, 0, 0), "mouth": False}]}
    # What is refused, with its place
    assert refusal("Pip") == "A character to build is an object with name and parts"
    assert refusal(pip(body=None)) == "The character was not built: parts.body: a character needs a body (its other parts follow it)"
    assert "name: String should have at least 1 character" in refusal(dict(pip(), name=" "))
    assert "name: Field required" in refusal({"parts": pip()["parts"]})
    assert "parts.tail.[key]: Input should be 'body', 'head', 'arm', 'hand', 'leg' or 'foot'" in refusal(pip(tail=pip()["parts"]["arm"]))
    assert "parts.head.shapes.0.shape: Input should be 'ball', 'box', 'tube' or 'cone'" in refusal(
        pip(head={"shapes": [solid("star", [0, 1.7, 0], [0.6, 0.6, 0.6])]}))
    assert "parts.arm.shapes.0.size.1: Input should be greater than or equal to 0.005" in refusal(
        pip(arm={"shapes": [solid("tube", [0.5, 1, 0], [0.2, 0, 0.2])]}))
    assert "parts.arm.shapes.0.colour: String should match pattern" in refusal(pip(arm={"shapes": [solid("tube", [0.5, 1, 0], [0.2, 0.5, 0.2], "blue")]}))
    assert "parts.leg.shapes: List should have at least 1 item" in refusal(pip(leg={"shapes": []}))
    assert "parts.leg.shapes: List should have at most 24 items" in refusal(pip(leg={"shapes": pip()["parts"]["leg"]["shapes"] * 25}))
    assert "parts.hand.joint: Tuple should have at most 3 items" in refusal(pip(hand=dict(pip()["parts"]["hand"], joint=[0, 1, 2, 3])))
    assert "parts.foot.pivot: Extra inputs are not permitted" in refusal(pip(foot=dict(pip()["parts"]["foot"], pivot=[0, 0, 0])))

    # Its bones, in Blender's axes (x to its left, y behind it, z up): a head turns about its bottom, a limb about
    # its top, the body about the hips where its legs begin, and an ankle is under its leg
    plan = planned()
    assert plan["name"] == "Pip" and plan["fps"] == 30
    assert plan["bones"] == {
        "Hips": {"head": [0.0, 0.0, 0.7], "tail": [0.0, 0.0, 0.86], "parent": None},
        "Body": {"head": [0.0, 0.0, 0.7], "tail": [0.0, -0.075, 1.4], "parent": "Hips"},
        "Head": {"head": [0.0, -0.075, 1.4], "tail": [0.0, -0.075, 2.0], "parent": "Body"},   # (the nose is 0.45 to the front)
        "Arm.L": {"head": [0.5, 0.0, 1.3], "tail": [0.5, 0.0, 0.8], "parent": "Body"},
        "Hand.L": {"head": [0.5, 0.0, 0.8], "tail": [0.5, 0.0, 0.7], "parent": "Arm.L"},
        "Grip.L": {"head": [0.5, 0.0, 0.7], "tail": [0.5, 0.0, 0.6], "parent": "Hand.L"},   # (it keeps the hand's end in the file)
        "Leg.L": {"head": [0.2, 0.0, 0.7], "tail": [0.2, 0.0, 0.1], "parent": "Hips"},
        "Foot.L": {"head": [0.2, 0.0, 0.1], "tail": [0.2, -0.3, 0.0], "parent": "Leg.L"},
        "Arm.R": {"head": [-0.5, 0.0, 1.3], "tail": [-0.5, 0.0, 0.8], "parent": "Body"},
        "Hand.R": {"head": [-0.5, 0.0, 0.8], "tail": [-0.5, 0.0, 0.7], "parent": "Arm.R"},
        "Grip.R": {"head": [-0.5, 0.0, 0.7], "tail": [-0.5, 0.0, 0.6], "parent": "Hand.R"},
        "Leg.R": {"head": [-0.2, 0.0, 0.7], "tail": [-0.2, 0.0, 0.1], "parent": "Hips"},
        "Foot.R": {"head": [-0.2, 0.0, 0.1], "tail": [-0.2, -0.3, 0.0], "parent": "Leg.R"}}
    assert list(plan["bones"])[:3] == ["Hips", "Body", "Head"], "a parent comes before its children"
    # Its shapes: the body's and the head's once, each limb's on both sides; half sizes, across, deep and tall
    assert [s["bone"] for s in plan["shapes"]] == ["Body", "Head", "Head", "Head", "Arm.L", "Arm.R", "Hand.L", "Hand.R",
                                                   "Leg.L", "Leg.R", "Foot.L", "Foot.R"]
    nose, mouth, foot, other = plan["shapes"][2], plan["shapes"][3], plan["shapes"][10], plan["shapes"][11]
    assert nose == {"shape": "cone", "bone": "Head", "colour": "#e8463c", "at": [0.0, -0.35, 1.7], "size": [0.05, 0.05, 0.1], "turn": [90, 0, 0]}
    assert mouth["mouth"] == {"open": [1, 1, 3.5], "round": [0.55, 1, 2.75]}, "open, it is 0.7 as tall as it is wide"
    assert foot["at"] == [0.2, -0.1, 0.05] and other["at"] == [-0.2, -0.1, 0.05] and foot["size"] == other["size"] == [0.12, 0.2, 0.05]
    # A joint that is given is kept; a limb written on its right is made on its left as well, turned as a mirror shows it
    right = planned(arm={"joint": [-0.45, 1.25, 0.02], "shapes": [solid("tube", [-0.5, 1.05, 0], [0.16, 0.5, 0.16], BLUE, turn=[10, 20, 30])]})
    assert right["bones"]["Arm.R"]["head"] == [-0.45, -0.02, 1.25] and right["bones"]["Arm.L"]["head"] == [0.45, -0.02, 1.25]
    turns = {s["bone"]: (s["at"][0], s["turn"]) for s in right["shapes"] if s["bone"].startswith("Arm")}
    assert turns == {"Arm.R": (-0.5, [10, -30, 20]), "Arm.L": (0.5, [10, 30, -20])}
    # Without a hand, an arm's end is where a thing is held; without arms there is no hand, and no wave
    bare = planned(hand=None)
    assert bare["bones"]["Hand.L"] == {"head": [0.5, 0.0, 0.9], "tail": [0.5, 0.0, 0.8], "parent": "Arm.L"}
    assert bare["bones"]["Grip.L"]["head"] == [0.5, 0.0, 0.8] and bare["bones"]["Grip.R"]["head"] == [-0.5, 0.0, 0.8]
    armless = planned(arm=None, hand=None)
    assert not [b for b in armless["bones"] if b.startswith(("Arm", "Hand", "Grip"))]
    assert [c["name"] for c in armless["clips"]] == ["Idle", "Talk", "Yes", "Walking"]
    assert planned(arm=None)["bones"]["Hand.R"]["parent"] == "Body", "hands without arms follow the body"


def test_its_clips_are_made_by_the_app_and_a_walking_foot_stays_where_it_is_on_the_ground():
    plan = planned()
    clips = {c["name"]: c for c in plan["clips"]}
    assert {name: c["frames"] for name, c in clips.items()} == {"Idle": 60, "Talk": 30, "Yes": 36, "Wave": 48, "Walking": 24}
    for c in clips.values():
        assert len(c["poses"]) == c["frames"] + 1 and c["poses"][0] == c["poses"][-1], f"{c['name']} ends as it starts"
        assert all(b in plan["bones"] and len(v) == 6 for pose in c["poses"] for b, v in pose.items())
    # A wave lifts the right arm out and up; a nod tips the head forwards twice; talking moves the head and the arms
    assert clips["Wave"]["poses"][24]["Arm.R"][:3] == [0, 150, 0] and "Arm.L" not in clips["Wave"]["poses"][24]
    nods = [pose["Head"][0] for pose in clips["Yes"]["poses"]]
    assert max(nods) == 14 and nods[18] == 0 and nods[9] == nods[27] == 14
    assert set(clips["Talk"]["poses"][5]) == {"Head", "Arm.L", "Arm.R"}

    # The walk. A leg is 0.6 from hip to ankle and swings 24 degrees each way, so half a step is 0.244 and the walk
    # goes two steps in 0.8 s: 1.22 a second. Each foot from the plan's own keys: how far forwards of its hip, how high
    leg, hip, stride = 0.6, 0.7, 0.6 * math.sin(math.radians(24))
    walk = clips["Walking"]["poses"]

    def ankle(pose: dict, side: str) -> tuple[float, float]:
        lean = math.radians(-pose[f"Leg.{side}"][0])
        assert pose[f"Foot.{side}"][0] == -pose[f"Leg.{side}"][0], "its foot stays flat"
        return leg * math.sin(lean), hip + pose["Hips"][5] + pose[f"Leg.{side}"][5] - leg * math.cos(lean)

    for side, down in (("L", range(0, 13)), ("R", range(12, 25))):   # each is on the ground for half of the walk
        steps = [ankle(walk[i], side) for i in down]
        assert steps[0][0] == pytest.approx(stride, abs=1e-3) and steps[-1][0] == pytest.approx(-stride, abs=1e-3)
        assert all(h == pytest.approx(0.1, abs=2e-3) for _, h in steps), "on the ground, its ankle stays at its height"
        back = [a[0] - b[0] for a, b in zip(steps, steps[1:])]
        assert all(step == pytest.approx(stride / 6, abs=2e-3) for step in back), "and goes back evenly: nothing slides"
    lifted = [ankle(pose, "R")[1] for pose in walk[:13]]
    assert min(lifted) >= 0.1 - 2e-3 and max(lifted) == pytest.approx(0.1 + pl.STEP_LIFT * leg, abs=2e-3), "the other foot is lifted over"
    hips = [pose["Hips"][5] for pose in walk]
    assert hips[0] == hips[12] == hips[24] == -0.052 and hips[6] == hips[18] == 0 and hips[:7] == sorted(hips[:7]), \
        "the hips are lowest when both feet are down, and highest over the foot that stands"
    assert walk[0]["Arm.L"][0] == 20 and walk[0]["Leg.L"][0] == -24, "an arm goes back as its leg goes forwards"

    # Without legs its feet step; without either it rocks from side to side
    duck = {c["name"]: c for c in planned(leg=None)["clips"]}["Walking"]["poses"]
    assert planned(leg=None)["bones"]["Foot.L"]["parent"] == "Hips" and "Hips" not in duck[0]
    assert duck[0]["Foot.L"] == [0, 0, 0, 0, -0.2, 0.0] and duck[12]["Foot.L"] == [0, 0, 0, 0, 0.2, 0.0], "half its foot forwards, then back"
    assert duck[18]["Foot.L"][5] == pytest.approx(0.06) and duck[6]["Foot.R"][5] == pytest.approx(0.06)
    ghost = {c["name"]: c for c in planned(leg=None, foot=None)["clips"]}["Walking"]["poses"]
    assert ghost[6]["Body"][:3] == [0, 6, 0] and ghost[18]["Body"][:3] == [0, -6, 0] and "Foot.L" not in ghost[0]
    # A character without a head nods and talks with its body
    assert {c["name"]: c for c in planned(head=None)["clips"]}["Yes"]["poses"][9] == {"Body": [8, 0, 0, 0, 0, 0]}


@pytest.fixture
def builds(blender, monkeypatch):
    """The stand-in Blender of test_scene3d_edit, which here also "builds" a character: the plans it was given, each
    answered with a file that starts as a .glb does."""
    plans = []

    def run(script, args, timeout=120, **more):
        if script != "make_model.py":
            return blender.run(script, args, timeout, **more)
        plans.append(json.loads(Path(args[0]).read_text(encoding="utf-8")))
        Path(args[1]).write_bytes(b"glTF" + bytes(20))
        return "MVG made"

    monkeypatch.setattr(pl, "run_blender", run)
    return plans


@needs_ffmpeg
def test_the_assistant_builds_a_character_sees_it_undoes_it_and_a_shot_with_it_is_ai_media(client, fakes, on, builds, monkeypatch):
    slug, p = animation(client, "A character built")
    assert "build_character" in [d["name"] for d in pl.assist_definitions()] and "build_character" in pl.system_text()
    fake = claude_answers(monkeypatch, FakeResponse({"type": "tool_use", "id": "tu1", "name": "build_character", "input": dict(pip(), project="")}, stop="tool_use"),
                          FakeResponse(say("Pip is built.")))
    view = ask(client, new_thread(client, slug), "Build me a little orange character called Pip, in 3D.", slug)
    data, captions, images = blocks_of(fake.requests[1]["messages"][-1]["content"][0]["content"])
    doc = pl.load_document(p)
    [aid] = [a for a, asset in doc["assets"].items() if asset["kind"] == "model"]
    # (the stand-in reads every model as the sample robot: what Claude is told is what the app read in the file)
    assert data["asset"] == aid and data["editor_changed"] == slug and data["clips"][:2] == ["Dance", "Death"]
    assert data["done"].startswith("the edit: Pip built in 3D (14 clips: Dance, Death") and data["holds_in"] == ["left", "right"]
    assert data["speaks"] == "it has no mouth, so it nods while it speaks" and "undo this change" in data["next"]
    assert captions == ["Pip as built, from the front, a little above and to its left"]
    assert Image.open(io.BytesIO(base64.b64decode(images[0]["source"]["data"]))).size == (64, 64)
    row = next(i for i in view["items"] if i["type"] == "tool")
    assert row["says"] == "Building Pip in 3D" and row["change"]["what"] == data["done"] and row["change"]["id"] == data["change"]
    assert row["change"]["project"] == slug and row["change"]["kind"] == "editor", "its pictures do not hide the change from the page"
    assert len(builds) == 1 and len(builds[0]["bones"]) == 13 and len(builds[0]["shapes"]) == 12 and builds[0]["name"] == "Pip"
    # It is a 3D character of the edit, made by Claude: AI-generated, as a drawn character is
    asset = doc["assets"][aid]
    assert asset["name"] == "Pip" and asset["file"] == f"editor/models/{aid}.glb" and (p / asset["file"]).read_bytes()[:4] == b"glTF"
    assert asset["prov"] == {"provider": "Claude", "chosen": "ai", "license": "Your own model", "credit": "",
                             "text": "3D character · built from shapes by Claude · AI-generated", "ai": {"model": "Claude", "built": True}}
    # It stands as tall as it was built (here the stand-in's robot, 4.04 units: no taller than 4), where any other model is 2
    assert pl.project_models(p, doc)[aid]["height"] == 4.0 and pl.sample_model()["height"] == 2.0
    assert pl.model_details({"box": {"min": [0, 0, 0], "max": [1, 1, 1.2]}, "height": 1.2}, Path("duck.glb"))["height"] == 1.2
    # A shot that casts it is AI media once it is rendered and on the timeline
    sid, _plan = pl.save_scene3d(p, shot(aid))
    run_job(client, slug, action="editor_scene3d", asset=sid, quality="draft")
    assert pl.load_document(p)["assets"][sid]["prov"]["ai"] == {"model": "Claude", "built": True}
    place(client, slug, sid, 30)
    assert pl.uses_ai_media(pl.load_document(p), 0, 30)
    # Undo is refused now (the edit changed since); a second one is built and undone at once
    made = build(slug, dict(pip(), name="Mo"))
    assert len(builds) == 2 and len([a for a in pl.load_document(p)["assets"].values() if a["kind"] == "model"]) == 2
    assert tool(slug, "undo", project="", change=made["change"])["undone"] == made["change"]
    assert [a["name"] for a in pl.load_document(p)["assets"].values() if a["kind"] == "model"] == ["Pip"]

    # What is refused: a character that cannot be built, a Blender that fails, pictures switched off (it is still built)
    assert build(slug, pip(body=None), refused=True) == "build_character: parts needs body."
    star = build(slug, pip(head={"shapes": [solid("star", [0, 1.7, 0], [0.6, 0.6, 0.6])]}), refused=True)
    assert "The character was not built: parts.head.shapes.0.shape: Input should be 'ball', 'box', 'tube' or 'cone'" in star
    assert len(builds) == 2, "nothing was given to Blender"

    def broken(*args, **kwargs):
        raise RuntimeError("Blender failed in make_model.py: out of memory")

    monkeypatch.setattr(pl, "run_blender", broken)
    assert "Could not build Pip (Blender failed in make_model.py: out of memory)" in build(slug, pip(), refused=True)
    assert len([a for a in pl.load_document(p)["assets"].values() if a["kind"] == "model"]) == 1
    monkeypatch.undo()


def test_building_is_a_3d_tool_and_needs_blender(client, fakes, on, builds, monkeypatch):
    slug, p = animation(client, "A character not built")
    monkeypatch.setattr("videogen.config.ASSISTANT_LOOK", False)
    made = build(slug, pip())
    assert made["asset"] in pl.load_document(p)["assets"], "without pictures for Claude it is built all the same"
    r = client.post(f"/api/projects/{slug}/editor/build", json={"character": pip(body=None)}, headers=H)
    assert r.status_code == 400 and "a character needs a body" in r.get_json()["error"]
    monkeypatch.setenv("BLENDER_PATH", str(p / "no-blender-here"))
    pl.configure()
    assert "BLENDER_PATH" in build(slug, pip(), refused=True)
    monkeypatch.setenv("SCENES_3D", "off")
    pl.configure()
    assert "build_character" not in [d["name"] for d in pl.assist_definitions()] and "build_character" not in pl.system_text()


@needs_blender
def test_the_real_blender_builds_a_character_that_walks_waves_speaks_and_holds(client, fakes, monkeypatch, tmp_path):
    monkeypatch.setenv("SCENES_3D", "on")
    use_blender(monkeypatch, REAL_BLENDER)
    slug, p = animation(client, "A character built for real")
    aid, doc = pl.build_model(p, pip())
    glb, _details, portrait = pl.model_files(p, doc["assets"][aid])
    assert glb.read_bytes()[:4] == b"glTF" and doc["assets"][aid]["meta"] == "3D character · 5 clips · 2 expressions"
    # Read back by the app as any model is: its clips, its pace, its hands, its mouth
    models = pl.project_models(p, doc)
    model = models[aid]
    assert {name: (c["seconds"], c["plays"]) for name, c in model["clips"].items()} == {
        "Idle": (2.0, "loop"), "Talk": (1.0, "loop"), "Walking": (0.8, "loop"), "Wave": (1.6, "once"), "Yes": (1.2, "once")}
    assert model["roles"] == {"idle": "Idle", "walk": "Walking", "run": "", "talk": "Talk", "sit": "", "stand": ""}
    assert model["clips"]["Walking"]["pace"] == pytest.approx(4 * 0.6 * math.sin(math.radians(24)) / 0.8, abs=0.01), "as fast as its feet step"
    assert model["hands"] == {"left": "Hand.L", "right": "Hand.R"} and model["head"] == "Head" and model["tint"] == [SKIN]
    assert pl.mouth_way(model) == "keys" and model["mouth"] == {"open": "open", "round": "round"} and model["height"] == 2.0
    box = model["box"]
    assert box["min"][2] == pytest.approx(0, abs=0.01) and box["max"][2] == pytest.approx(2.0, abs=0.01)
    assert box["min"][1] == pytest.approx(-0.45, abs=0.01), "its nose points to the front"
    with Image.open(portrait) as im:
        solid_part = im.convert("RGBA").getchannel("A").point(lambda a: 255 if a > 128 else 0)
        assert im.size == (512, 512) and 0.05 < sum(solid_part.histogram()[255:]) / 512 ** 2 < 0.6, "it is in its picture, on nothing"

    # A shot: it walks in with a flag, waves; a second one: it says "o" a little after it was silent
    pace = pl.pace_of(model, "Walking")
    walks = pl.plan_shot(pl.clean_shot({"cast": [{"name": "Pip", "model": aid, "at": ["far_left", "front"], "faces": "right",
                                                   "holds": {"thing": "flag", "hand": "left"}}],
                                        "seconds": 6, "camera": {"frame": "wide", "on": []},
                                        "acts": [{"who": "Pip", "at": 0, "to": ["centre", "front"]}, {"who": "Pip", "at": 4.2, "clip": "Wave"}]},
                                       models), models, (320, 180))
    assert walks["warnings"] == [] and walks["cast"][0]["walks"][0]["until"] == pytest.approx(4.4 / pace, abs=0.02), "4.4 units at its own pace"
    talks = pl.plan_shot(pl.clean_shot({"cast": [{"name": "Pip", "model": aid, "at": ["centre", "front"]}], "seconds": 4,
                                        "camera": {"frame": "close", "on": ["Pip"]}, "acts": []}, models), models, (320, 180),
                         says={"Pip": "c" * 40 + "o" * 10 + "c" * 5 + "o" * 40 + "c" * 25})
    assert talks["cast"][0]["bone"] is None and [k for k in talks["cast"][0]["feels"] if k[0] in (53, 83)] == [
        [53, "open", 0.0], [83, "open", 1.0], [53, "round", 0.0], [83, "round", 0.0]], "shut for a breath in the line, open on a vowel"
    # (TASK-138) While it speaks and stands about it plays its Talk clip, beside the mouth that opens
    assert [(s["clip"], s["start"], s["end"]) for s in talks["cast"][0]["strips"]] == [("Idle", 1, 41), ("Talk", 41, 96), ("Idle", 96, 121)]
    job, shut, opened = tmp_path / "built.json", tmp_path / "shut.png", tmp_path / "open.png"
    common = {"size": [320, 180], "samples": 4, "had": 0}
    pl.save_json(job, pl.for_blender({"plans": [   # (its paths as the Blender in use reads them: TASK-129)
        {k: walks[k] for k in ("fps", "frames", "stage", "cast", "camera", "look")} | common
        | {"render": [], "check": list(range(1, 176)), "watch": ["Foot.L", "Foot.R", "Hand.R", "Head"]},
        {k: talks[k] for k in ("fps", "frames", "stage", "cast", "camera", "look")} | common
        | {"render": [[53, str(shut)], [83, str(opened)]]}]}))
    [seen] = [json.loads(line) for line in re.findall(r"^MVG check (.*)$", pl.run_blender("build_scene.py", [job]), re.M)]
    rows = {row["frame"]: row for row in seen}
    # While a foot is down it stays where it is on the ground, and the body goes at the walk's pace
    over = []
    for foot in ("Foot.L", "Foot.R"):
        heights = [rows[f]["bones"][foot][2] for f in range(10, 80)]
        over += [(rows[f + 1]["bones"][foot][0] - rows[f]["bones"][foot][0]) * 30 for f in range(10, 80)
                 if max(rows[f]["bones"][foot][2], rows[f + 1]["bones"][foot][2]) <= min(heights) + 0.1 * (max(heights) - min(heights))]
    body = (rows[80]["at"][0] - rows[10]["at"][0]) / 70 * 30
    assert body == pytest.approx(pace, abs=0.01) and len(over) > 40
    assert abs(sum(over) / len(over)) < 0.05 and max(abs(v) for v in over) < 0.25, "a foot on the ground does not slide"
    # It waves with its hand above its neck, and the flag stays in its other hand
    hand, neck = (lambda f: rows[f]["bones"]["Hand.R"][2]), (lambda f: rows[f]["bones"]["Head"][2])
    assert hand(120) < neck(120) - 0.3 and hand(150) > neck(150) + 0.2
    assert all(rows[f]["held"][0] < 0.01 for f in (1, 40, 120, 150))
    assert rows[150]["held"][1] == pytest.approx(0.7, abs=0.03), "at its hand's middle, where it was built"
    # A vowel opens its mouth and moves nothing else: the two frames (one turn of its Talk clip apart) differ only there
    with Image.open(shut) as a, Image.open(opened) as b:
        changed = ImageChops.difference(a.convert("RGB"), b.convert("RGB")).convert("L").point(lambda v: 255 if v > 40 else 0)
    left, top, right, bottom = changed.getbbox()
    assert sum(changed.histogram()[255:]) > 30, "its mouth opened"
    assert right - left < 60 and bottom - top < 50 and 120 < (left + right) / 2 < 200, f"only its mouth moved: {changed.getbbox()}"
