"""More of a 3D shot's camera (TASK-131): it goes around what it frames (orbit) and rises over it (crane), and a
shallow focus keeps what it frames sharp while what is behind goes soft. The moves and the lens's opening are
arithmetic; one test renders two small frames with the real Blender, reads their pixels, and compares where
Blender's own camera puts a character with the arithmetic."""
from __future__ import annotations

import json
import math
import re

import pytest
from PIL import Image, ImageChops, ImageStat

import pipeline as pl
from helpers import REAL_BLENDER, needs_blender
from test_scene3d import ROBOT, UPRIGHT, WIDE, refusal, shot_with, use_blender
from videogen import scene3d

PAIR = [{"name": "Pip", "model": "robot", "at": ["left", "front"]}, {"name": "Mo", "model": "robot", "at": ["right", "back"]}]
AROUND = ("orbit_left", "orbit_right", "crane_up", "crane_down")


def planned(size=WIDE, acts=(), **camera) -> dict:
    data = {"cast": PAIR, "seconds": 2, "acts": list(acts), "camera": dict({"on": ["Pip", "Mo"]}, **camera)}
    return pl.plan_shot(pl.clean_shot(data, ROBOT), ROBOT, size, 30)


def looks_from(key: list) -> tuple[float, float, float]:
    """A camera's key as the degrees sideways and up it looks from, and how far it is from what it looks at."""
    _frame, place, aim = key
    v, far = [p - a for p, a in zip(place, aim)], math.dist(place, aim)
    return math.degrees(math.atan2(v[0], -v[1])), math.degrees(math.asin(v[2] / far)), far


def test_the_camera_goes_around_what_it_frames_and_rises_over_it_within_the_angles_there_are():
    assert set(AROUND) < set(pl.MOVES) and pl.FOCUSES == ("deep", "shallow")
    assert pl.clean_shot(shot_with(camera={"move": "crane_up", "focus": "shallow"}), ROBOT)["camera"] == {
        "frame": "wide", "on": [], "angle": "front", "move": "crane_up", "focus": "shallow"}
    for camera, where in (({"move": "orbit"}, "camera.move"), ({"focus": "soft"}, "camera.focus")):
        assert f"{where}: " in refusal(shot_with(camera=camera))
    widest, highest = scene3d.VIEW["right"][0], scene3d.VIEW["high"][1]
    for size in (WIDE, UPRIGHT):
        for angle in pl.ANGLES:
            for move in AROUND:
                plan = planned(size, angle=angle, move=move)
                keys = plan["camera"]["keys"]
                sides, ups, fars = zip(*(looks_from(k) for k in keys))
                # never further round or higher than a still camera goes (the sets are built to be seen from there)
                assert max(abs(s) for s in sides) <= widest + 0.01 and max(ups) <= highest + 0.01, (angle, move)
                if move.startswith("orbit"):
                    assert sides[-1] - sides[0] == pytest.approx(40 if move == "orbit_right" else -40, abs=0.05)
                    assert max(ups) - min(ups) < 0.05 and max(fars) - min(fars) < 0.001, "level, and as far all the way"
                else:
                    heights = [k[1][2] for k in keys][::1 if move == "crane_up" else -1]
                    assert heights == sorted(heights) and heights[-1] > heights[0] + 2, "it rises all the way"
                    assert max(sides) - min(sides) < 0.05 and max(ups) == pytest.approx(17 if angle == "low" else highest, abs=0.05)
                # and what it frames is in the frame from start to end
                report = pl.shot_report(plan)
                assert all(row["inside"] == 1 for c in report["characters"] for row in c["at"]), (size, angle, move)
                assert not any("outside" in w or "out of" in w for w in report["warnings"]), report["warnings"]
    # A camera that does not go around is where it was before
    assert looks_from(planned(angle="left")["camera"]["keys"][0])[:2] == pytest.approx(scene3d.VIEW["left"], abs=0.01)


def test_a_far_frame_shows_the_place_and_the_camera_flies_in_and_out():
    # (TASK-137) far: who it frames stands in the lower part of the frame, about a third of it tall, with the place
    # around: the camera is much further back than for a wide frame, with a wider lens
    assert pl.FRAMINGS == ("far", "wide", "medium", "close") and {"fly_in", "fly_out"} < set(pl.MOVES)
    alone = lambda size, **camera: pl.plan_shot(pl.clean_shot({"cast": [dict(PAIR[0], at=["centre", "front"])], "seconds": 2,   # noqa: E731
                                                               "camera": dict({"on": ["Pip"]}, **camera)}, ROBOT), ROBOT, size, 30)
    for size in (WIDE, UPRIGHT):
        far, wide = alone(size, frame="far"), alone(size, frame="wide")
        assert (far["camera"]["lens"], wide["camera"]["lens"]) == (28.0, 35.0)
        report = pl.shot_report(far)
        assert report["warnings"] == [], report["warnings"]
        for row in report["characters"][0]["at"]:
            left, top, right, bottom = row["box"]
            assert row["inside"] == 1 and 0.15 < bottom - top < 0.4 and bottom > 0.6 and top > 0.3, (size, row)
        tall = lambda plan: (lambda box: box[3] - box[1])(pl.shot_report(plan)["characters"][0]["at"][0]["box"])   # noqa: E731
        assert tall(wide) > 2.2 * tall(far)
        for angle in pl.ANGLES:   # from every angle, with every move, who it frames stays in the frame
            for move in pl.MOVES:
                report = pl.shot_report(alone(size, frame="far", angle=angle, move=move))
                assert all(row["inside"] == 1 for row in report["characters"][0]["at"]), (size, angle, move)
    # A camera that flies in starts far away and above, and ends where a still camera stands; one that flies out
    # leaves from there the same way. Never higher than the angles there are
    highest = scene3d.VIEW["high"][1]
    for size in (WIDE, UPRIGHT):
        for angle in pl.ANGLES:
            still = looks_from(planned(size, angle=angle)["camera"]["keys"][0])
            for move in ("fly_in", "fly_out"):
                plan = planned(size, angle=angle, move=move)
                keys = plan["camera"]["keys"] if move == "fly_in" else plan["camera"]["keys"][::-1]
                sides, ups, fars = zip(*(looks_from(k) for k in keys))
                assert (sides[-1], ups[-1], fars[-1]) == pytest.approx(still, abs=0.01), (angle, move)
                assert fars[0] == pytest.approx(scene3d.FLY[0] * fars[-1], rel=0.01) and list(fars) == sorted(fars, reverse=True)
                assert ups[0] == pytest.approx(min(highest, scene3d.VIEW[angle][1] + scene3d.FLY[1]), abs=0.05) and max(ups) <= highest + 0.01
                assert max(sides) - min(sides) < 0.05, "straight in"
                report = pl.shot_report(plan)
                assert all(row["inside"] == 1 for c in report["characters"] for row in c["at"]), (size, angle, move)
                assert not any("outside" in w or "out of" in w for w in report["warnings"]), report["warnings"]
    # The Assistant is told of both, and to make a shot look like a place
    camera = pl.assistant.SHOT_PROPS["camera"]["properties"]
    assert "far (the place" in camera["frame"]["description"] and "fly_in comes from far away" in camera["move"]["description"]
    told = " ".join(pl.assistant.ASSIST_SYSTEM_3D.replace("\\\n", "").split())
    assert "never like a flat picture with a figure in front of it" in told and "show the place first, with a far frame or a fly_in" in told
    assert "Never write a run of shots that are all wide, from the front and still" in told


def test_a_shallow_focus_opens_the_lens_as_wide_as_keeps_what_it_frames_sharp():
    assert "fstop" not in planned(frame="close", on=["Pip"])["camera"]
    walk = [{"who": "Pip", "at": 0, "to": ["right", "front"]}]
    for size in (WIDE, UPRIGHT):
        for acts, camera in (((), {"frame": "close", "on": ["Pip"]}), ((), {"frame": "medium"}), ((), {"frame": "wide", "move": "orbit_left"}),
                             ((), {"frame": "medium", "on": ["Mo"], "angle": "high", "move": "push_in"}),
                             (walk, {"frame": "medium", "on": ["Pip"], "move": "follow"}), (walk, {"frame": "wide", "on": ["Pip"]})):
            plan = planned(size, acts, focus="shallow", **camera)
            cam, cut = plan["camera"], scene3d.CUT[camera["frame"]]
            cast = {m["name"]: m for m in plan["cast"]}
            on_it, behind = 0.0, 0.0
            for frame, place, aim in cam["keys"]:
                # what it frames: the one it follows where it is now, else each of them wherever it stands in the shot
                spots = [(n, scene3d.at_frame(cast[n]["pos"], frame) if camera.get("move") == "follow" else k[1:])
                         for n in camera.get("on", ["Pip", "Mo"]) for k in cast[n]["pos"][:None if camera.get("move") != "follow" else 1]]
                box = scene3d.union([scene3d.body_box(spot, cast[n]["size"], cut) for n, spot in spots])
                sharp_at = math.dist(place, aim)
                on_it = max([on_it] + [scene3d.soft(cam["lens"], cam["fstop"], sharp_at, scene3d.on_screen(place, aim, cam["lens"], size, c)[2])
                                       for c in scene3d.corners(box)])
                behind = max(behind, scene3d.soft(cam["lens"], cam["fstop"], sharp_at, None))
            assert on_it <= scene3d.SHARP * 1.01 and on_it < behind <= scene3d.SOFT * 1.01, (size, camera, on_it, behind)
            assert on_it == pytest.approx(scene3d.SHARP, rel=0.01) or behind == pytest.approx(scene3d.SOFT, rel=0.01), "as wide as that allows"
    # A point twice as far as where the lens is sharp is half as soft as one far away, and one where it is sharp is not soft
    assert scene3d.soft(50, 2, 4, 8) == pytest.approx(scene3d.soft(50, 2, 4, None) / 2) and scene3d.soft(50, 2, 4, 4) == 0
    assert scene3d.soft(50, 2, 4, None) == pytest.approx(50 * 50 / (2 * (4000 - 50)) / 36)   # (a thin lens: f² / (N (s - f)), of 36 mm)


@needs_blender
def test_the_real_blender_goes_around_a_character_and_blurs_what_is_behind_it(monkeypatch, tmp_path):
    use_blender(monkeypatch, REAL_BLENDER)
    stripes, size = tmp_path / "stripes.png", (640, 360)
    picture = Image.new("RGB", (1600, 900), "white")
    for x in range(0, 1600, 8):   # (stripes about 4 pixels wide in the frame, where the blur behind is about 6)
        picture.paste((0, 0, 0), (x, 0, x + 4, 900))
    picture.save(stripes)
    pictures = {"pic1": stripes}

    def planned_with(focus: str) -> dict:
        data = {"cast": [dict(PAIR[0], at=["centre", "front"])], "seconds": 1, "stage": {"kit": "park", "backdrop": "pic1"},
                "camera": {"frame": "close", "on": ["Pip"], "move": "orbit_right", "focus": focus}}
        return pl.plan_shot(pl.clean_shot(data, ROBOT, pictures), ROBOT, size, 12, pictures=pictures)

    plans = {focus: planned_with(focus) for focus in pl.FOCUSES}
    job = tmp_path / "camera.json"
    pl.save_json(job, pl.for_blender({"plans": [   # (its paths as the Blender in use reads them: TASK-129)
        {k: plan[k] for k in ("fps", "frames", "stage", "cast", "camera", "look")}
        | {"size": list(size), "samples": 4, "had": 0, "check": [1, 12], "render": [[6, str(tmp_path / f"{focus}.png")]]}
        for focus, plan in plans.items()]}))
    said = pl.run_blender("build_scene.py", [job], timeout=600)
    # Blender's own camera puts the character where the arithmetic does, at both ends of the way round
    plan = plans["shallow"]
    for row in json.loads(re.findall(r"^MVG check (.*)$", said, re.M)[-1]):
        box = scene3d.screen_box(*scene3d.camera_at(plan["camera"], row["frame"]), plan["camera"]["lens"], size,
                                 scene3d.body_box((0.0, 0.0), plan["cast"][0]["size"], (0.0, 1.0, 1.0)))
        assert row["box"] == pytest.approx(box, abs=0.005), row
    seen = {focus: Image.open(tmp_path / f"{focus}.png").convert("L") for focus in plans}
    # Behind the character the picture's stripes run together; the character's own face is as it was
    above = (0, 0, size[0], 12)                                             # over its head: the picture only
    face = (size[0] // 2 - 60, size[1] // 2 - 40, size[0] // 2 + 60, size[1] // 2 + 40)
    contrast = {focus: ImageStat.Stat(img.crop(above)).stddev[0] for focus, img in seen.items()}
    changed = ImageStat.Stat(ImageChops.difference(seen["deep"], seen["shallow"]).crop(face)).mean[0]
    assert contrast["deep"] > 60 and contrast["shallow"] < 0.5 * contrast["deep"], contrast
    assert changed < 3, changed
