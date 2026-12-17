"""Acting in a 3D shot (TASK-122): a walk goes at the pace its clip steps at, and the clip is played faster when
the walk must hurry; each clip eases into the next, and a gap is the last pose kept (sat down, it stays sat); a turn
takes as long as its angle; a character that walks while it sits is warned about; a small thing in a hand. The
arithmetic needs no Blender; one test builds a shot with the real one and follows a foot, the hips and a hand."""
from __future__ import annotations

import json
import re

import pytest

import pipeline as pl
from helpers import REAL_BLENDER, needs_blender
from test_scene3d import ROBOT, use_blender

WIDE = (1920, 1080)
ANN = {"name": "Ann", "model": "robot", "at": ["far_left", "front"]}


def planned(models=ROBOT, **shot) -> dict:
    return pl.plan_shot(pl.clean_shot(shot, models), models, WIDE, 30)


def test_a_walk_goes_at_the_pace_its_clip_steps_at_and_steps_faster_when_it_must_hurry():
    robot = ROBOT["robot"]
    # What Blender read in the clips (the model's own units a second), scaled to the robot's height on the stage
    assert robot["clips"]["Walking"]["pace"] == 3.761 and robot["clips"]["Running"]["pace"] == 6.982 and "pace" not in robot["clips"]["Idle"]
    assert pl.pace_of(robot, "Walking") == pytest.approx(1.867, abs=0.001) and pl.pace_of(robot, "Running") == pytest.approx(3.466, abs=0.001)
    unread = dict(robot, clips={name: {k: v for k, v in c.items() if k != "pace"} for name, c in robot["clips"].items()})
    assert (pl.pace_of(unread, "Walking"), pl.pace_of(unread, "Running"), pl.pace_of(unread, "")) == (pl.WALK_SPEED, pl.RUN_SPEED, pl.WALK_SPEED)
    assert pl.pace_of(dict(robot, clips={"Walking": {"seconds": 1, "plays": "loop", "pace": 0.2}}), "Walking") == pl.WALK_SPEED, "too slow to be a walk"

    def walk(models=ROBOT, seconds=5, **act):
        plan = planned(models, cast=[ANN], seconds=seconds, acts=[dict({"who": "Ann", "at": 0, "to": ["centre", "front"]}, **act)])
        return plan["cast"][0]["walks"][0]["until"], plan["cast"][0]["strips"][0], plan["warnings"]

    # At its own pace the clip plays as it is: 4.4 units at 1.867 a second
    assert walk() == (2.37, {"clip": "Walking", "start": 1, "end": 72}, [])
    assert walk({"robot": unread})[0] == 2.93, "a model whose pace was not read walks at the usual one, as before"
    assert walk(clip="Running") == (1.27, {"clip": "Running", "start": 1, "end": 39}, [])
    # With less time its steps are quicker, and the clip is played that much faster: nothing slides, nothing is said
    assert walk(**{"for": 1.6}) == (1.6, {"clip": "Walking", "start": 1, "end": 49, "rate": 1.473}, [])
    # A hurry is said; past twice as fast, and under half, its feet slide
    tail = " (start the walk sooner, put its next act later, give the act its Running clip, or start it from a nearer mark)"
    assert walk(**{"for": 1.3})[1:] == ({"clip": "Walking", "start": 1, "end": 40, "rate": 1.813}, [
        "Ann hurries to centre front: it has 1.3 s and its usual pace takes 2.4 s, so it steps 1.8 times as fast as its clip" + tail])
    assert walk(**{"for": 1.0})[1:] == ({"clip": "Walking", "start": 1, "end": 31, "rate": 2.0}, [
        "Ann hurries to centre front: it has 1.0 s and its usual pace takes 2.4 s, so its feet slide" + tail])
    assert walk(seconds=8, **{"for": 6})[1:] == ({"clip": "Walking", "start": 1, "end": 181, "rate": 0.5}, [
        'Ann takes 6.0 s to centre front and its usual pace takes 2.4 s, so its feet slide (give the act a shorter "for", or start the walk later)'])


def test_each_clip_eases_into_the_next_a_gap_keeps_the_last_pose_and_a_turn_takes_as_long_as_its_angle():
    ann = dict(ANN, at=["left", "front"])
    sat = planned(cast=[ann], seconds=5, acts=[{"who": "Ann", "at": 0.5, "clip": "Sitting"}, {"who": "Ann", "at": 3, "clip": "Standing"},
                                                {"who": "Ann", "at": 4, "faces": "away"}])
    # Sitting down is played once and its last pose is kept until it gets up; every clip after the first eases in
    assert sat["cast"][0]["strips"] == [
        {"clip": "Idle", "start": 1, "end": 16}, {"clip": "Sitting", "start": 16, "end": 29, "once": True, "ease": 6},
        {"clip": "Sitting", "start": 29, "end": 91, "hold": True}, {"clip": "Standing", "start": 91, "end": 104, "once": True, "ease": 6},
        {"clip": "Idle", "start": 104, "end": 151, "ease": 6}]
    assert sat["warnings"] == [] and sat["cast"][0]["yaw"] == [[1, 0.0], [121, 0.0], [139, -180.0]], "half a turn: 18 frames"
    turned = planned(cast=[ann], seconds=4, acts=[{"who": "Ann", "at": 1, "faces": "right"}, {"who": "Ann", "at": 2, "faces": "left"}])
    assert turned["cast"][0]["yaw"] == [[1, 0.0], [31, 0.0], [40, 90.0], [61, 90.0], [79, -90.0]], "a quarter turn: 9 frames"
    # A clip eases in over no more than half of itself, or of the one before; a clip kept to the end of the shot
    laid = [{"clip": "Idle", "start": 1, "end": 31}, {"clip": "Yes", "start": 31, "end": 37}, {"clip": "Death", "start": 37, "end": 60, "once": True}]
    assert pl.eased(laid, 91, 30) == [laid[0], dict(laid[1], ease=3), dict(laid[2], ease=3), {"clip": "Death", "start": 60, "end": 91, "hold": True}]
    assert pl.eased([], 91, 30) == [] and pl.eased(laid[:1], 31, 30) == laid[:1]
    # Sat down, it gets up before it does anything else: said when it does not, with the clip that gets it up
    acts = [{"who": "Ann", "at": 0.5, "clip": "Sitting"}, {"who": "Ann", "at": 2, "clip": "Wave"},
            {"who": "Ann", "at": 3.9, "clip": "Sitting"}, {"who": "Ann", "at": 4.5, "to": ["centre", "front"]}]
    said = [w for w in planned(cast=[ann], seconds=6, acts=acts)["warnings"] if "sitting" in w]
    assert said == ["Ann is sitting when it plays Wave at 2 s, so it is on its feet at once: give it its Standing clip first (0.4 s), then this act",
                    "Ann is sitting when it walks to centre front at 4.5 s, so it is on its feet at once: give it its Standing clip first (0.4 s), then this act"]
    robot = ROBOT["robot"]
    stuck = {"robot": dict(robot, roles=dict(robot["roles"], stand=""))}
    assert planned(stuck, cast=[ann], seconds=6, acts=acts[2:])["warnings"][-1] == \
        "Ann is sitting when it walks to centre front at 4.5 s, so it is on its feet at once: its model has no clip for getting up"
    # The clips that sit a model down and get it up are found by their names; one that stands about is not a getting up
    named = pl.model_details({"clips": [{"name": n, "seconds": 1} for n in ("Standing Idle", "Sit Down", "Stand Up", "Sitting Idle")],
                              "expressions": [], "box": None}, "m.glb")
    assert named["roles"]["idle"] == "Standing Idle" and named["roles"]["sit"] == "Sit Down" and named["roles"]["stand"] == "Stand Up"
    assert named["hands"] is None, "a model added before hands were read"
    # A pack's names (KayKit's): the clip that gets up has "sit" in its name too, and is the one that goes with the clip that sits down
    pack = pl.model_details({"clips": [{"name": n, "seconds": 1} for n in ("Idle", "Lie_Down", "Lie_StandUp", "Sit_Chair_Down", "Sit_Chair_Idle",
                                                                             "Sit_Chair_StandUp", "Sit_Floor_Down", "Sit_Floor_StandUp")],
                             "expressions": [], "box": None}, "m.glb")
    assert pack["roles"]["idle"] == "Idle" and pack["roles"]["sit"] == "Sit_Chair_Down" and pack["roles"]["stand"] == "Sit_Chair_StandUp"
    assert {n: pack["clips"][n]["plays"] for n in ("Sit_Chair_Down", "Sit_Chair_StandUp", "Lie_StandUp")} == {
        "Sit_Chair_Down": "hold", "Sit_Chair_StandUp": "once", "Lie_StandUp": "once"}


def test_a_small_thing_in_a_hand_is_checked_and_planned():
    holding = lambda holds, models=ROBOT: pl.clean_shot({"cast": [dict(ANN, holds=holds)], "seconds": 2}, models)["cast"][0]   # noqa: E731
    assert holding({"thing": "flag"})["holds"] == {"thing": "flag", "hand": "right"}
    assert "holds" not in holding({}) and "holds" not in holding({"thing": "", "hand": "", "colour": ""}), "what a tool call sends for none"
    plan = planned(cast=[dict(ANN, holds={"thing": "balloon", "hand": "left", "colour": "#f2c230"})], seconds=2, acts=[])
    assert plan["cast"][0]["holds"] == {"thing": "balloon", "bone": "Palm2.L", "colour": "#f2c230", "size": 0.32}
    assert planned(cast=[ANN], seconds=2, acts=[])["cast"][0]["holds"] is None
    robot = ROBOT["robot"]
    for holds, models, says in (
            ({"thing": "sword"}, ROBOT, "cast.0.holds.thing: Input should be 'ball', 'balloon', 'flower', 'flag' or 'cup'"),
            ({"thing": "cup", "hand": "both"}, ROBOT, "cast.0.holds.hand: Input should be 'left' or 'right'"),
            ({"thing": "cup", "hand": "left"}, {"robot": dict(robot, hands={"left": "", "right": "Palm"})},
             "cast.0.holds: Ann's model has no left hand to hold a thing in (it has a right one)"),
            ({"thing": "cup"}, {"robot": dict(robot, hands={"left": "", "right": ""})},
             "cast.0.holds: Ann's model has no right hand to hold a thing in (it has no hands)"),
            ({"thing": "cup"}, {"robot": dict(robot, hands=None)},
             "cast.0.holds: Ann's hands were not read when its 3D character was added: add the character to the edit again")):
        with pytest.raises(ValueError) as e:
            holding(holds, models)
        assert says in str(e.value)
    # A shot with a thing in a hand is another shot: its clip is not the one kept without it
    quality = pl.render_quality("draft", WIDE)
    assert pl.shot_key(plan, quality) != pl.shot_key(planned(cast=[ANN], seconds=2, acts=[]), quality)


@needs_blender
def test_the_real_blender_walks_without_sliding_stays_sat_eases_and_carries_a_thing(monkeypatch, tmp_path):
    use_blender(monkeypatch, REAL_BLENDER)
    pip = {"name": "Pip", "model": "robot", "at": ["far_left", "front"], "faces": "right", "holds": {"thing": "balloon", "hand": "left"}}
    mo = {"name": "Mo", "model": "robot", "at": ["right", "front"]}
    plan = pl.plan_shot(pl.clean_shot({"cast": [pip, mo], "seconds": 6, "camera": {"frame": "wide", "on": []}, "acts": [
        {"who": "Pip", "at": 0.5, "to": ["centre", "front"]}, {"who": "Pip", "at": 4, "clip": "Wave"},
        {"who": "Mo", "at": 0.5, "clip": "Sitting"}, {"who": "Mo", "at": 3, "clip": "Standing"}]}, ROBOT), ROBOT, (320, 180))
    assert plan["warnings"] == [] and plan["cast"][0]["walks"] == [{"to": "centre front", "from": 0.5, "until": 2.87}]
    # A second shot in the same run of Blender: Ann must be at the centre in 1.6 s, so its clip is played faster
    hurry = pl.plan_shot(pl.clean_shot({"cast": [ANN], "seconds": 3, "camera": {"frame": "wide", "on": []}, "acts": [
        {"who": "Ann", "at": 0, "to": ["centre", "front"], "for": 1.6}]}, ROBOT), ROBOT, (320, 180))
    assert hurry["warnings"] == [] and hurry["cast"][0]["strips"][0] == {"clip": "Walking", "start": 1, "end": 49, "rate": 1.473}
    job = tmp_path / "acting.json"
    pl.save_json(job, {"plans": [{k: shot[k] for k in ("fps", "frames", "stage", "cast", "camera", "look")}
                                 | {"size": [320, 180], "samples": 4, "render": [], "had": 0, "check": list(range(1, frames + 1)),
                                    "watch": ["Foot.L", "Foot.R", "Hips", "LowerArm.R", "Palm2.R"]}
                                 for shot, frames in ((plan, 130), (hurry, 60))]})
    seen, hurried = (json.loads(line) for line in re.findall(r"^MVG check (.*)$", pl.run_blender("build_scene.py", [job]), re.M))
    at = {name: {row["frame"]: row for row in seen if row["name"] == name} for name in ("Pip", "Mo")}
    bone = lambda who, frame, name: at[who][frame]["bones"][name]   # noqa: E731
    # Pip walks at its clip's pace: while a foot is down (the lowest tenth of its height) it stays where it is on the
    # ground, on average. At the usual pace of before, 1.5 a second, it went backwards at 0.37
    def slide(rows: dict, frames: range) -> tuple[float, float, int]:
        """How fast the body goes, and how fast a foot on the ground slides on average (over how many frames)."""
        over = []
        for foot in ("Foot.L", "Foot.R"):
            heights = [rows[f]["bones"][foot][2] for f in frames]
            low, tall = min(heights), max(heights) - min(heights)
            over += [(rows[f + 1]["bones"][foot][0] - rows[f]["bones"][foot][0]) * 30 for f in frames
                     if max(rows[f]["bones"][foot][2], rows[f + 1]["bones"][foot][2]) <= low + 0.1 * tall]
        return (rows[frames[-1] + 1]["at"][0] - rows[frames[0]]["at"][0]) / len(frames) * 30, sum(over) / len(over), len(over)

    body, slid, over = slide(at["Pip"], range(24, 82))
    assert body == pytest.approx(1.867, abs=0.01) and over > 20
    assert abs(slid) < 0.2, f"a foot on the ground slides at {slid:+.2f} units a second"
    # Hurried, Ann goes half as fast again and its feet step that much faster: they keep up (played as it is, the
    # clip would let them slide forwards at 0.88)
    ann = {row["frame"]: row for row in hurried}
    body, slid, over = slide(ann, range(4, 46))
    assert body == pytest.approx(2.75, abs=0.02) and over > 10
    assert abs(slid) < 0.3, f"hurried, a foot on the ground slides at {slid:+.2f} units a second"
    assert [row[2:4] for row in ann[1]["laid"] if row[1].startswith("Walking")][0] == [1.0, 49.0], "and the faster strip ends where the walk does"
    # Its balloon is in its hand at every frame, wherever the hand goes
    assert {row["held"][0] for row in at["Pip"].values()} == {0.0}
    assert max(row["held"][1] for row in at["Pip"].values()) - min(row["held"][1] for row in at["Pip"].values()) > 0.1
    # Before its wave its arm hangs as the model's own pose has it (a bone no clip moves is not put straight out),
    # and the wave comes in over six frames, not at once
    assert bone("Pip", 1, "LowerArm.R")[2] == pytest.approx(bone("Mo", 1, "LowerArm.R")[2], abs=0.01) and bone("Pip", 1, "LowerArm.R")[2] < 1.0
    hand = lambda f: bone("Pip", f, "Palm2.R")   # noqa: E731
    far = lambda a, b: sum((x - y) ** 2 for x, y in zip(hand(a), hand(b))) ** 0.5   # noqa: E731
    assert far(121, 127) > 0.3 and far(121, 122) < 0.25 * far(121, 127), "the hand starts gently"
    # Mo sits down, stays sat, and gets up at 3 s
    hips = lambda f: bone("Mo", f, "Hips")[2]   # noqa: E731
    assert hips(10) > 0.6 and all(hips(f) < 0.45 for f in range(29, 92)) and hips(110) > 0.6
    assert abs(hips(17) - hips(16)) < 0.02, "and starts to sit gently"
    laid = at["Mo"][1]["laid"]
    assert {row[6] for row in laid} == {"NOTHING"} and [row[2:4] for row in laid if row[1].startswith("Sitting") and row[3] - row[2] > 50] == [[29.0, 91.0]]
