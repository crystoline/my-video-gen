"""3D scenes (docs/SCENES_3D_PLAN.md). Blender is found, asked for its version and set in Settings (TASK-115): the
status with a stand-in program, with none and with one too old; a 3D job refused with the fix while other jobs are
not; a Settings save that passes with Blender missing. The stand-in only answers --version; the one test marked
needs_blender renders a frame with the real one.

A shot's data, its arithmetic and its render (TASK-116): each refusal with its place; the plan's example worked out
for both layouts; the report's warnings; a render from data to a clip with Blender's run replaced by a stand-in
that writes the frames asked for (FFmpeg is real), rendered once, gone on with after a stop, estimated from this
computer's own renders; and, with the real Blender, a dozen small frames whose boxes agree with the arithmetic."""
from __future__ import annotations

import copy
import json
import re
import shutil
from pathlib import Path

import pytest
from PIL import Image

import pipeline as pl
import webui as wu
from helpers import H, REAL_BLENDER, fake_blender, needs_blender, needs_ffmpeg
from videogen import scene3d


def use_blender(monkeypatch, path) -> None:
    monkeypatch.setenv("BLENDER_PATH", str(path))
    pl.configure()


def test_blender_is_found_asked_once_and_judged_by_its_version(monkeypatch, tmp_path):
    # The test environment points BLENDER_PATH at nothing: said as the setting's mistake, with what to do
    status = pl.blender_status()
    assert not status["found"] and not status["ready"] and status["version"] == "" and status["on"] is False
    assert "BLENDER_PATH points to" in status["problem"] and "empty it" in status["problem"]
    assert any("blender.org/download" in step for step in status["steps"])
    # A stand-in that answers as Blender 4.5: ready, asked once however often the status is read
    program = fake_blender(tmp_path / "new")
    use_blender(monkeypatch, program)
    for _ in range(3):
        status = pl.blender_status()
    assert status == {"on": False, "found": True, "path": str(program), "version": "4.5.18", "name": "Blender 4.5.18 LTS",
                      "ready": True, "problem": "", "steps": []}
    asked = tmp_path / "new" / "asked.txt"
    assert asked.read_text().count("x") == 1
    assert pl.blender_status(refresh=True)["ready"] and asked.read_text().count("x") == 2
    # One too old is found and refused by its version
    use_blender(monkeypatch, fake_blender(tmp_path / "old", "3.6.2"))
    status = pl.blender_status()
    assert status["found"] and not status["ready"] and status["version"] == "3.6.2"
    assert "too old" in status["problem"] and "4.2 or later" in status["problem"] and status["steps"]
    # A program that is not Blender says so
    use_blender(monkeypatch, fake_blender(tmp_path / "other", says="hello"))
    status = pl.blender_status()
    assert status["found"] and not status["ready"] and "did not answer as Blender (hello)" in status["problem"]
    # A Mac's Blender.app stands for the program inside it
    app = tmp_path / "Blender.app" / "Contents" / "MacOS"
    app.mkdir(parents=True)
    shutil.copy(program, app / "Blender")
    use_blender(monkeypatch, tmp_path / "Blender.app")
    assert pl.blender_status()["ready"] and pl.blender_status()["path"] == str(app / "Blender")


def test_without_the_setting_blender_is_looked_for_on_the_path_then_in_the_usual_places(monkeypatch, tmp_path):
    use_blender(monkeypatch, "")
    program = fake_blender(tmp_path / "usual")
    monkeypatch.setattr(scene3d.shutil, "which", lambda name: None)
    monkeypatch.setattr(scene3d, "blender_places", lambda: [tmp_path / "nowhere" / "blender", program])
    assert pl.find_blender() == program and pl.blender_status()["ready"]
    on_path = fake_blender(tmp_path / "path")
    monkeypatch.setattr(scene3d.shutil, "which", lambda name: str(on_path) if name == "blender" else None)
    assert pl.find_blender() == on_path
    monkeypatch.setattr(scene3d.shutil, "which", lambda name: None)
    monkeypatch.setattr(scene3d, "blender_places", lambda: [])
    status = pl.blender_status()
    assert not status["found"] and status["problem"].startswith("Blender was not found on this computer")
    assert "Settings → 3D scenes" in status["problem"]


def test_a_3d_job_is_refused_with_the_fix_and_no_other_job_is(monkeypatch, tmp_path):
    # Off: the job says where to switch 3D scenes on. On without Blender: what to install. Other jobs never mention it
    assert wu.setup_problems(tmp_path, "editor_model") == ["Switch 3D scenes on in Settings → 3D scenes."]
    monkeypatch.setenv("SCENES_3D", "on")
    pl.configure()
    problems = wu.setup_problems(tmp_path, "editor_model")
    assert len(problems) == 1 and "BLENDER_PATH points to" in problems[0] and problems[0].endswith(".")
    assert any("BLENDER_PATH" in line for line in wu.setup_problems(tmp_path, "editor_scene3d"))
    for other in ("editor_export", "render", "editor_generate", "thumbnail"):
        assert not any("Blender" in line or "3D" in line for line in wu.setup_problems(tmp_path, other)), other
    use_blender(monkeypatch, fake_blender(tmp_path / "b"))
    assert wu.setup_problems(tmp_path, "editor_model") == []
    # A missing Blender is not one of the settings problems, which stop every save and the command line
    use_blender(monkeypatch, tmp_path / "gone")
    assert pl.settings_problems() == []
    hint = wu.failure_hint("editor_scene3d", pl.blender_status()["problem"], "failed")
    assert "Settings → 3D scenes" in hint


def test_settings_are_saved_with_blender_missing_and_a_typed_path_is_checked(client, monkeypatch, tmp_path):
    st = client.get("/api/status").get_json()
    assert st["scenes3d"]["ready"] is False and st["settings"]["SCENES_3D"] is False and st["problems"] == []
    # Another setting, and 3D scenes switched on, are saved while Blender is missing
    r = client.put("/api/settings", json={"MUSIC_VOLUME": 0.2, "SCENES_3D": True}, headers=H)
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["scenes3d"]["on"] is True and pl.SCENES_3D is True and pl.MUSIC_VOLUME == 0.2
    assert "\nSCENES_3D=true\n" in wu.ENV_PATH.read_text(encoding="utf-8")
    # A newly typed path that is no program is refused by name; a real one is saved and found
    r = client.put("/api/settings", json={"BLENDER_PATH": str(tmp_path / "typo")}, headers=H)
    assert r.status_code == 400 and r.get_json()["error"].startswith("BLENDER_PATH: ")
    program = fake_blender(tmp_path / "b")
    r = client.put("/api/settings", json={"BLENDER_PATH": f"  {program} "}, headers=H)
    assert r.status_code == 200 and r.get_json()["scenes3d"]["ready"] and pl.BLENDER_PATH == str(program)
    assert client.get("/api/scenes3d/blender?refresh=1").get_json()["name"] == "Blender 4.5.18 LTS"
    # Blender removed afterwards: the page sends the same path back with every save, and the save still passes
    program.unlink()
    loaded = client.get("/api/status").get_json()["settings"]
    r = client.put("/api/settings", json=dict(loaded, MUSIC_VOLUME=0.3), headers=H)
    assert r.status_code == 200, r.get_json()
    assert pl.MUSIC_VOLUME == 0.3 and r.get_json()["scenes3d"]["found"] is False
    # Emptied, the usual places are looked in again
    r = client.put("/api/settings", json={"BLENDER_PATH": ""}, headers=H)
    assert r.status_code == 200 and pl.BLENDER_PATH == ""


def test_a_mac_and_its_display_stay_awake_while_blender_runs(monkeypatch):
    started = []
    monkeypatch.setattr(scene3d.subprocess, "Popen", lambda cmd, **kw: started.append(cmd))
    monkeypatch.setattr(scene3d.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(scene3d.sys, "platform", "darwin")
    scene3d.keep_awake(4321)
    assert started == [["caffeinate", "-d", "-i", "-w", "4321"]], "until that program ends, and no longer"
    monkeypatch.setattr(scene3d.sys, "platform", "linux")
    scene3d.keep_awake(4321)
    assert len(started) == 1


def test_running_a_script_needs_a_ready_blender(monkeypatch, tmp_path):
    try:
        pl.run_blender("test_frame.py", [tmp_path / "x.png"])
        raise AssertionError("ran without Blender")
    except RuntimeError as e:
        assert "BLENDER_PATH points to" in str(e)
    # The stand-in "runs" the script and writes nothing: said as Blender's failure to make the picture
    use_blender(monkeypatch, fake_blender(tmp_path / "b"))
    try:
        pl.blender_test_frame(tmp_path)
        raise AssertionError("no picture was written")
    except RuntimeError as e:
        assert "wrote no picture" in str(e)


@needs_blender
def test_the_real_blender_renders_one_small_frame(monkeypatch, tmp_path):
    use_blender(monkeypatch, REAL_BLENDER)
    status = pl.blender_status()
    assert status["ready"] and status["name"].startswith("Blender "), status
    made = pl.blender_test_frame(tmp_path)
    with Image.open(made["file"]) as picture:
        assert picture.size == (320, 180)
    assert made["renderer"]


# ---------------------------------------------------------------------------- the shot's data and its render (TASK-116)
ROBOT = {"robot": pl.sample_model()}
EXAMPLE = {   # the plan's example: Pip walks in and waves, Mo dances, is surprised and gives a thumbs-up
    "name": "Pip arrives",
    "stage": {"kit": "park", "seed": 3, "items": [{"kind": "bench", "at": ["right", "back"]}]},
    "cast": [{"name": "Pip", "model": "robot", "colour": "#ff6b14", "at": ["off_left", "front"]},
             {"name": "Mo", "model": "robot", "colour": "#3380ff", "at": ["right", "middle"]}],
    "seconds": 5,
    "camera": {"frame": "wide", "on": ["Pip", "Mo"], "angle": "front", "move": "push_in"},
    "acts": [{"who": "Mo", "at": 0, "clip": "Dance"},
             {"who": "Pip", "at": 0, "to": ["left", "front"]},
             {"who": "Pip", "at": 3, "clip": "Wave", "faces": "camera"},
             {"who": "Mo", "at": 2.8, "feels": "Surprised", "for": 1.2},
             {"who": "Mo", "at": 3.4, "clip": "ThumbsUp"}],
    "look": "soft"}
WIDE, UPRIGHT = (1920, 1080), (1080, 1920)


def shot_with(**changes) -> dict:
    return dict(copy.deepcopy(EXAMPLE), **changes)


def refusal(data) -> str:
    with pytest.raises(ValueError) as e:
        pl.clean_shot(data, ROBOT)
    assert str(e.value).startswith("The 3D shot was not saved: ") or "A 3D shot is an object" in str(e.value)
    return str(e.value)


def test_the_sample_robot_is_read_as_a_character_with_clips():
    robot = ROBOT["robot"]
    assert Path(robot["file"]).is_file() and len(robot["clips"]) == 14 and robot["expressions"] == ["Angry", "Surprised", "Sad"]
    assert robot["roles"] == {"idle": "Idle", "walk": "Walking", "run": "Running", "talk": "", "sit": "Sitting", "stand": "Standing"}
    assert robot["clips"]["Walking"]["plays"] == "loop" and robot["clips"]["Wave"]["plays"] == "once"
    assert robot["clips"]["Sitting"]["plays"] == "hold" and robot["clips"]["Dance"]["seconds"] == pytest.approx(3.333, abs=0.01)
    assert robot["tint"] == ["Main"] and robot["height"] == 2.0


def test_a_shot_is_kept_with_its_defaults_and_each_mistake_is_refused_with_its_place():
    shot = pl.clean_shot(EXAMPLE, ROBOT)
    assert shot["cast"][0] == {"name": "Pip", "model": "robot", "colour": "#ff6b14", "at": ["off_left", "front"], "faces": "camera"}
    assert shot["acts"][3] == {"who": "Mo", "at": 2.8, "feels": "Surprised", "for": 1.2} and shot["look"] == "soft"
    assert pl.clean_shot(shot, ROBOT) == shot
    # What a tool call sends for "nothing here" is nothing; names are matched whatever their capitals
    least = pl.clean_shot({"cast": [{"name": " Pip ", "model": "robot", "at": ["centre", "front"], "colour": None}],
                           "acts": [{"who": "pip", "at": 1, "clip": "Wave", "to": [], "for": 0, "faces": "", "feels": "NONE"}],
                           "camera": {"on": ["PIP"]}, "name": ""}, ROBOT)
    assert least["seconds"] == 5 and least["stage"] == {"kit": "park", "seed": 0, "items": []}
    assert least["camera"] == {"frame": "wide", "on": ["Pip"], "angle": "front", "move": "none", "focus": "deep"}
    assert least["acts"] == [{"who": "Pip", "at": 1.0, "clip": "Wave", "feels": "none"}]

    def cast(**changes):
        return shot_with(cast=[dict(EXAMPLE["cast"][0], **changes), EXAMPLE["cast"][1]])

    def act(**changes):
        return shot_with(acts=[dict({"who": "Pip", "at": 1}, **changes)])

    for data, where, says in (
            (cast(model="dragon"), "cast.0.model", "there is no 3D character 'dragon' here (there is: robot)"),
            (cast(at=["upstage", "front"]), "cast.0.at", "a place is [across, depth]"),
            (cast(at=["right", "middle"]), "cast.1.at", "Mo and Pip both start at right middle"),
            (cast(name="mo"), "cast.1.name", "Mo is cast twice"),
            (cast(colour="orange"), "cast.0.colour", ""),
            (cast(faces="north"), "cast.0.faces", "is not a way to face"),
            (act(clip="Moonwalk"), "acts.0.clip", "'Moonwalk' is not a clip of Pip's model (Dance, "),
            (act(feels="Happy"), "acts.0.feels", "'Happy' is not an expression of Pip's model (Angry, Surprised, Sad; none ends one)"),
            (act(to=["off_left", "sky"]), "acts.0.to", "depth is one of front, middle, back"),
            (act(), "acts.0", "an act has a clip, a place to go (to), a way to face (faces) or a feeling (feels)"),
            (act(at=5, clip="Wave"), "acts.0.at", "5 s is at or after the shot's end (5 s)"),
            (act(who="Zed", clip="Wave"), "acts.0.who", "'Zed' is not in the cast (Pip, Mo)"),
            (act(faces="Pip"), "acts.0.faces", "is not a way to face"),
            (shot_with(stage={"kit": "moon"}), "stage.kit", ""),
            (shot_with(stage={"items": [{"kind": "piano", "at": ["left", "back"]}]}), "stage.items.0.kind", ""),
            (shot_with(stage={"items": [{"kind": "tree", "at": ["off_left", "back"]}]}), "stage.items.0.at", "a place is"),
            (shot_with(seconds=21), "seconds", ""),
            (shot_with(seconds=0.5), "seconds", ""),
            (shot_with(look="clay"), "look", ""),
            (shot_with(camera={"on": ["Zed"]}), "camera.on.0", "'Zed' is not in the cast"),
            (shot_with(camera={"move": "follow"}), "camera.move", "follow needs the character to follow"),
            (shot_with(camera={"frame": "wide", "position": [0, -9, 2]}), "camera.position", ""),
            (shot_with(python="import os"), "python", ""),
            (shot_with(cast=[dict(EXAMPLE["cast"][1], name=f"R{i}", at=[a, "back"]) for i, a in
                             enumerate(pl.ACROSS + ("off_left", "off_right"))], acts=[], camera={}), "cast", ""),
            (shot_with(acts=[{"who": "Pip", "at": 0, "faces": "left"}] * 25), "acts", "")):
        said = refusal(data)
        assert f"{where}: " in said and says in said, (where, said)
    assert "A 3D shot is an object" in refusal(["not", "a", "shot"])
    # Two characters may wait off the stage on the same side
    pl.clean_shot(cast(at=["off_left", "front"]) | {"cast": [dict(m, at=["off_left", "front"]) for m in EXAMPLE["cast"]]}, ROBOT)


def test_the_example_shot_is_worked_out_by_arithmetic_in_both_layouts():
    shot = pl.clean_shot(EXAMPLE, ROBOT)
    for size in (WIDE, UPRIGHT):
        plan = pl.plan_shot(shot, ROBOT, size, 30)
        assert plan["frames"] == 150 and plan["size"] == list(size) and plan["warnings"] == []
        pip, mo = plan["cast"]
        # Pip waits out of the frame, walks in facing its way, is there before its wave and turns to the camera
        assert pip["pos"][0][0] == 1 and pip["pos"][0][1] < -plan["reach"] and pip["pos"][-1][1:] == [-plan["reach"] / 2, 0.0]
        assert pip["walks"] == [{"to": "left front", "from": 0.0, "until": pip["walks"][0]["until"]}]
        assert 1.5 < pip["walks"][0]["until"] <= 3.0
        assert pip["yaw"][0] == [1, 90.0] and pip["yaw"][-1][1] == 0.0
        assert [s["clip"] for s in pip["strips"]] == ["Walking", "Idle", "Wave", "Idle"]
        assert pip["strips"][2]["start"] == 91 and pip["strips"][-1]["end"] == 151
        assert all(a["end"] == b["start"] for a, b in zip(pip["strips"], pip["strips"][1:]))
        # Mo dances until its thumbs-up, played once, and is surprised from 2.8 s for 1.2 s
        assert [(s["clip"], s["start"]) for s in mo["strips"]] == [("Dance", 1), ("ThumbsUp", 103), ("Idle", 150)] or \
            [s["clip"] for s in mo["strips"]] == ["Dance", "ThumbsUp"]
        assert mo["feels"] == [[85, "Surprised", 0.0], [91, "Surprised", 1.0], [121, "Surprised", 1.0], [127, "Surprised", 0.0]]
        assert mo["pos"] == [[1, plan["reach"] / 2, 2.2]] and mo["yaw"] == [[1, 0.0]] and mo["colour"] == "#3380ff"
        # The camera pushes in on the two of them
        keys = plan["camera"]["keys"]
        assert plan["camera"]["lens"] == 35.0 and len(keys) > 50 and keys[0][1][1] < keys[-1][1][1] < 0
        report = pl.shot_report(plan)
        assert report["warnings"] == [] and report["seconds"] == 5
        rows = {c["name"]: {r["when"]: r for r in c["at"]} for c in report["characters"]}
        assert rows["Pip"]["start"]["inside"] == 0 and rows["Pip"]["end"]["inside"] == 1 and rows["Mo"]["start"]["inside"] == 1
        left, top, right, bottom = rows["Pip"]["end"]["box"]
        assert 0 < left < right < rows["Mo"]["end"]["box"][0] + 0.2 and 0 < top < bottom < 1
    # The same shot, the same plan (a render's key depends on it)
    assert pl.plan_shot(shot, ROBOT, WIDE, 30) == pl.plan_shot(copy.deepcopy(shot), ROBOT, WIDE, 30)


def test_every_mark_is_inside_a_wide_shot_of_the_stage_in_both_layouts():
    for size in (WIDE, UPRIGHT):
        for depth in pl.DEPTHS:
            cast = [{"name": f"R{i}", "model": "robot", "at": [across, depth]} for i, across in enumerate(pl.ACROSS)]
            for angle in pl.ANGLES:
                plan = pl.plan_shot(pl.clean_shot({"cast": cast, "camera": {"angle": angle}, "seconds": 1}, ROBOT), ROBOT, size, 30)
                report = pl.shot_report(plan)
                assert all(row["inside"] == 1 for c in report["characters"] for row in c["at"]), (size, depth, angle)
                assert not any("outside" in w or "out of" in w for w in report["warnings"]), report["warnings"]


def test_the_report_says_what_is_worth_fixing_before_a_render():
    def warnings(size=WIDE, **shot) -> list[str]:
        return pl.shot_report(pl.plan_shot(pl.clean_shot(shot, ROBOT), ROBOT, size, 30))["warnings"]

    a, b = {"name": "Ann", "model": "robot", "at": ["far_left", "front"]}, {"name": "Bo", "model": "robot", "at": ["far_right", "front"]}
    assert warnings(cast=[a, b], seconds=4) == []
    # A walk with too little time before the next act, and one the shot ends on
    said = warnings(cast=[a], seconds=4, acts=[{"who": "Ann", "at": 0, "to": ["far_right", "front"]},
                                                {"who": "Ann", "at": 1, "clip": "Wave"}])
    assert len(said) == 1 and said[0].startswith("Ann hurries to far_right front: it has 1.0 s and its usual pace takes 4.7 s")
    said = warnings(cast=[a], seconds=2, acts=[{"who": "Ann", "at": 0, "to": ["far_right", "front"], "for": 6}])
    assert len(said) == 1 and "Ann is still on the way to far_right front when the shot ends" in said[0]
    # Two that swap places walk through each other
    said = warnings(cast=[a, b], seconds=8, acts=[{"who": "Ann", "at": 0, "to": ["far_right", "front"]},
                                                  {"who": "Bo", "at": 0, "to": ["far_left", "front"]}])
    assert any(w.startswith("Ann and Bo are in the same place at ") for w in said)
    # One straight behind another is hidden
    said = warnings(cast=[dict(a, at=["centre", "front"]), dict(b, at=["centre", "back"])], seconds=2, camera={"angle": "low"})
    assert any(w.startswith("Bo is mostly hidden behind Ann at the start") for w in said)
    # A camera that follows one leaves the other behind
    said = warnings(cast=[dict(a, at=["left", "front"]), dict(b, at=["centre", "front"])], seconds=6,
                    camera={"frame": "medium", "on": ["Ann", "Bo"], "move": "follow"},
                    acts=[{"who": "Ann", "at": 0, "to": ["off_left", "front"]}])
    assert any(w.startswith("Bo is ") and "the frame at the end" in w for w in said)
    # A model with no walking clip slides, and is said to
    still = {"robot": dict(ROBOT["robot"], roles=dict(ROBOT["robot"]["roles"], walk=""))}
    plan = pl.plan_shot(pl.clean_shot({"cast": [a], "acts": [{"who": "Ann", "at": 0, "to": ["left", "front"]}]}, still), still, WIDE, 30)
    assert plan["warnings"] == ["Ann's model has no walking clip, so it slides to left front"]


class StandInBlender:
    """What stands in for the run of Blender: it reads the job the app wrote and writes each frame asked for as a
    small picture, saying so line by line as the builder does. `stop_after` ends it as a creator's Stop would."""

    def __init__(self, monkeypatch, tmp_path, stop_after: int | None = None):
        self.jobs, self.stop_after = [], stop_after
        monkeypatch.setenv("BLENDER_PATH", str(fake_blender(tmp_path / "stand-in")))
        monkeypatch.setenv("PROJECTS_DIR", str(tmp_path / "projects"))
        pl.configure()
        monkeypatch.setattr(pl, "run_blender", self.run)

    def run(self, script, args, timeout=120, on_line=None, stop=None, stall=None):
        assert script == "build_scene.py"
        job = json.loads(Path(args[0]).read_text(encoding="utf-8"))
        self.jobs.append(job)
        for plan in job["plans"]:
            for done, (frame, path) in enumerate(plan["render"], 1):
                if self.stop_after is not None and done > self.stop_after:
                    raise scene3d.Stopped("Stopped: Blender was ended, and what it had finished is kept")
                shade = 40 + frame % 200
                Image.new("RGB", tuple(plan["size"]), (shade, 90, 200 - shade % 150)).save(path, "PNG")
                on_line(f"MVG frame {plan['had'] + done} {plan['had'] + len(plan['render'])} 0.01")
        return "MVG renderer: Test Graphics (None)"

    def rendered(self) -> list[int]:
        return [len(plan["render"]) for job in self.jobs for plan in job["plans"]]


def video_size(path) -> tuple[int, int]:
    probed = pl.probe_media(path)
    return probed["width"], probed["height"]


def one_second(**changes) -> dict:
    return pl.plan_shot(pl.clean_shot(shot_with(seconds=1, acts=[{"who": "Mo", "at": 0, "clip": "Dance"}], **changes), ROBOT),
                        ROBOT, WIDE, 30)


@needs_ffmpeg
def test_a_shot_is_rendered_to_a_clip_once_and_the_render_is_recorded(monkeypatch, tmp_path):
    blender = StandInBlender(monkeypatch, tmp_path)
    plan, draft = one_second(), pl.render_quality("draft", WIDE)
    assert draft == {"kind": "draft", "size": [640, 360], "samples": 4, "step": 1}
    assert pl.render_quality("draft", UPRIGHT)["size"] == [360, 640]
    assert pl.render_quality("final", WIDE) == {"kind": "final", "size": [1920, 1080], "samples": 16, "step": 1}
    progress = []
    made = pl.render_shot(plan, tmp_path / "work", draft, on_progress=lambda done, of: progress.append((done, of)))
    assert made["cached"] is False and made["rendered"] == 30 and made["renderer"] == "Test Graphics (None)"
    assert made["file"] == tmp_path / "work" / made["key"] / "clip.mp4" and pl.video_frames(made["file"]) == 30
    assert pl.media_duration(made["file"]) == pytest.approx(1.0, abs=0.05) and video_size(made["file"]) == (640, 360)
    assert progress[0] == (1, 30) and progress[-1] == (30, 30) and not (made["file"].parent / "frames").exists()
    # What Blender was given: the plan as worked out, the frames to render, and nothing of the app's settings
    sent = blender.jobs[0]["plans"][0]
    assert sent["size"] == [640, 360] and sent["samples"] == 4 and [f for f, _ in sent["render"]] == list(range(1, 31))
    assert sent["cast"] == plan["cast"] and sent["camera"] == plan["camera"] and sent["stage"] == plan["stage"]
    # Recorded as free work of this computer, with its frames
    entry = pl.all_costs()[-1]
    assert (entry["service"], entry["task"], entry["usd"], entry["frames"]) == ("This computer", "scene3d", 0.0, 30)
    assert entry["size"] == [640, 360] and entry["samples"] == 4 and entry["what"].startswith("Pip arrives: 30 frames at 640x360")
    assert "30 3D frames rendered on this computer (free)" in pl.describe_costs(pl.cost_summary(pl.all_costs()))
    # The same shot again: nothing is rendered; a changed colour, another size or other passes are another clip
    again = pl.render_shot(pl.plan_shot(pl.clean_shot(shot_with(seconds=1, acts=[{"who": "Mo", "at": 0, "clip": "Dance"}]), ROBOT),
                                        ROBOT, WIDE, 30), tmp_path / "work", draft)
    assert again == {"file": made["file"], "key": made["key"], "cached": True, "rendered": 0, "seconds": 0.0, "renderer": ""}
    assert blender.rendered() == [30]
    recoloured = one_second(cast=[dict(EXAMPLE["cast"][0], colour="#00aa00"), EXAMPLE["cast"][1]])
    keys = {made["key"], pl.shot_key(recoloured, draft), pl.shot_key(plan, dict(draft, samples=8)),
            pl.shot_key(plan, dict(draft, size=[320, 180])), pl.shot_key(plan, dict(draft, step=2)),
            pl.shot_key(pl.plan_shot(pl.clean_shot(shot_with(seconds=1, acts=[]), ROBOT), ROBOT, WIDE, 30), draft)}
    assert len(keys) == 6
    # Every second frame rendered, each shown twice: half the frames, the same clip length
    halved = pl.render_shot(plan, tmp_path / "work", dict(draft, step=2))
    assert halved["rendered"] == 15 and pl.video_frames(halved["file"]) == 30
    assert [f for f, _ in blender.jobs[-1]["plans"][0]["render"]] == list(range(1, 31, 2))
    # A few frames to look at are kept as well, and asked for once
    stills = pl.render_stills(plan, tmp_path / "work", draft, [1, 15, 30])
    assert [Image.open(f).size for f in stills] == [(640, 360)] * 3 and blender.rendered() == [30, 15, 3]
    assert pl.render_stills(plan, tmp_path / "work", draft, [1, 15, 30]) == stills and blender.rendered() == [30, 15, 3]


@needs_ffmpeg
def test_a_stopped_render_goes_on_from_its_frames(monkeypatch, tmp_path):
    blender = StandInBlender(monkeypatch, tmp_path, stop_after=12)
    plan, draft = one_second(), pl.render_quality("draft", WIDE)
    with pytest.raises(scene3d.Stopped):
        pl.render_shot(plan, tmp_path / "work", draft)
    folder = tmp_path / "work" / pl.shot_key(plan, draft)
    assert len(list((folder / "frames").glob("f*.png"))) == 12 and not (folder / "clip.mp4").exists()
    assert pl.all_costs()[-1]["frames"] == 12 and not (folder / "frames" / "job.json").exists()
    (folder / "frames" / "f00013.png.part").write_bytes(b"half a picture")   # what a killed Blender leaves
    blender.stop_after = None
    progress = []
    made = pl.render_shot(plan, tmp_path / "work", draft, on_progress=lambda done, of: progress.append((done, of)))
    assert made["rendered"] == 18 and made["cached"] is False and pl.video_frames(made["file"]) == 30
    assert [f for f, _ in blender.jobs[-1]["plans"][0]["render"]] == list(range(13, 31))
    assert progress[0] == (13, 30) and progress[-1] == (30, 30)
    assert [e["frames"] for e in pl.all_costs() if e["task"] == "scene3d"] == [12, 18]
    # A run that ends without a frame it was asked for is a failure that says so
    monkeypatch.setattr(pl, "run_blender", lambda *a, **k: "MVG renderer: none")
    with pytest.raises(RuntimeError, match="Blender finished without 30 of 30 frames"):
        pl.render_shot(one_second(stage={"kit": "snow"}), tmp_path / "work", draft)


def test_a_render_is_estimated_from_this_computers_own_renders():
    final, draft = {"size": [1920, 1080], "samples": 16, "step": 1}, {"size": [640, 360], "samples": 4, "step": 1}
    # Until one is recorded: a second a frame at 1920x1080 and 16 passes, by pixels and passes, and Blender's start
    assert pl.frame_seconds([1920, 1080], 16, []) == 1.0 and pl.frame_seconds([1080, 1920], 32, []) == 2.0
    assert pl.render_seconds(150, final, []) == 158 and pl.render_seconds(150, dict(final, step=2), []) == 83
    assert pl.render_seconds(150, draft, []) == pytest.approx(8 + 150 * 0.05, abs=0.01)
    done = [{"task": "scene3d", "frames": 150, "seconds": 120.0, "size": [1920, 1080], "samples": 16},
            {"task": "scene3d", "frames": 50, "seconds": 60.0, "size": [1920, 1080], "samples": 16},
            {"task": "scene3d", "frames": 150, "seconds": 30.0, "size": [640, 360], "samples": 4},
            {"task": "narrate", "characters": 900}]
    assert pl.frame_seconds([1920, 1080], 16, done) == pytest.approx(0.9) and pl.frame_seconds([640, 360], 4, done) == 0.2
    assert pl.render_seconds(300, final, done) == pytest.approx(278) and pl.frame_seconds([1280, 720], 16, done) < 0.5


def test_a_renders_settings_are_saved_and_kept_in_range(client):
    shown = client.get("/api/status").get_json()["settings"]
    assert (shown["SCENE3D_SAMPLES"], shown["SCENE3D_STEP"], shown["SCENE3D_STALL"]) == (16, 1, 5)
    r = client.put("/api/settings", json={"SCENE3D_SAMPLES": 8, "SCENE3D_STEP": 2, "SCENE3D_STALL": 2.5}, headers=H)
    assert r.status_code == 200, r.get_json()
    assert (pl.SCENE3D_SAMPLES, pl.SCENE3D_STEP, pl.SCENE3D_STALL) == (8, 2, 2.5)
    assert pl.render_quality("final", UPRIGHT) == {"kind": "final", "size": [1080, 1920], "samples": 8, "step": 2}
    for key, value in (("SCENE3D_SAMPLES", 2), ("SCENE3D_STEP", 3), ("SCENE3D_STALL", 90)):
        r = client.put("/api/settings", json={key: value}, headers=H)
        assert r.status_code == 400 and key in r.get_json()["error"], (key, r.get_json())
    assert (pl.SCENE3D_SAMPLES, pl.SCENE3D_STEP, pl.SCENE3D_STALL) == (8, 2, 2.5)


@needs_blender
@needs_ffmpeg
def test_the_real_blender_builds_the_shot_where_the_arithmetic_says(monkeypatch, tmp_path):
    use_blender(monkeypatch, REAL_BLENDER)
    monkeypatch.setenv("PROJECTS_DIR", str(tmp_path / "projects"))
    pl.configure()
    shot = pl.clean_shot(shot_with(seconds=1, cast=[dict(EXAMPLE["cast"][0], at=["far_left", "front"]), EXAMPLE["cast"][1]],
                                   acts=[{"who": "Mo", "at": 0, "clip": "Dance"},
                                         {"who": "Pip", "at": 0, "to": ["left", "front"], "for": 1},
                                         {"who": "Mo", "at": 0.5, "feels": "Surprised"}]), ROBOT)
    for size in ((320, 180), (180, 320)):
        plan = pl.plan_shot(shot, ROBOT, size, 12)
        quality = {"kind": "draft", "size": list(size), "samples": 4, "step": 1}
        made = pl.render_shot(plan, tmp_path / "work", quality)
        assert made["rendered"] == 12 and pl.video_frames(made["file"]) == 12 and video_size(made["file"]) == size
        assert made["renderer"] and pl.render_shot(plan, tmp_path / "work", quality)["cached"]
        # Blender's own camera puts each character's box where the app's arithmetic does
        job = tmp_path / f"check-{size[0]}.json"
        pl.save_json(job, {"plans": [{k: plan[k] for k in ("fps", "frames", "stage", "cast", "camera", "look")}
                                     | {"size": list(size), "samples": 4, "render": [], "had": 0, "check": [1, 6, 12]}]})
        said = pl.run_blender("build_scene.py", [job])
        seen = json.loads(re.search(r"^MVG check (.*)$", said, re.M).group(1))
        assert len(seen) == 6
        for row in seen:
            member = next(m for m in plan["cast"] if m["name"] == row["name"])
            spot = scene3d.at_frame(member["pos"], row["frame"])
            assert row["at"] == pytest.approx(spot, abs=0.01), row
            box = scene3d.screen_box(*scene3d.camera_at(plan["camera"], row["frame"]), plan["camera"]["lens"], size,
                                     scene3d.body_box(spot, member["size"], (0.0, 1.0, 1.0)))   # (no head-room)
            assert row["box"] == pytest.approx(box, abs=0.005), (size, row, box)
        report = pl.shot_report(plan)
        assert report["warnings"] == [] and all(row["inside"] == 1 for c in report["characters"] for row in c["at"]), report


@needs_blender
def test_the_real_blender_lays_clips_of_any_length_one_after_another(monkeypatch, tmp_path):
    """Found by TASK-120's walkthrough: a strip whose length is not a round share of its clip (60 frames of the
    100-frame Idle), or shorter than a tenth of it, did not fit before the next one, and Blender ended."""
    use_blender(monkeypatch, REAL_BLENDER)
    shot = pl.clean_shot(shot_with(seconds=4, acts=[{"who": "Mo", "at": 0.2, "clip": "Yes", "for": 0.1},
                                                    {"who": "Mo", "at": 0.5, "clip": "Wave"},
                                                    {"who": "Pip", "at": 2, "clip": "ThumbsUp"}]), ROBOT)
    plan = pl.plan_shot(shot, ROBOT, (320, 180))
    lengths = {m["name"]: [s["end"] - s["start"] for s in m["strips"]] for m in plan["cast"]}
    assert lengths == {"Pip": [60, 47, 13], "Mo": [6, 3, 6, 55, 50]}
    job = tmp_path / "strips.json"
    pl.save_json(job, {"plans": [{k: plan[k] for k in ("fps", "frames", "stage", "cast", "camera", "look")}
                                 | {"size": [320, 180], "samples": 4, "render": [], "had": 0, "check": [1, 120]}]})
    assert len(json.loads(re.search(r"^MVG check (.*)$", pl.run_blender("build_scene.py", [job]), re.M).group(1))) == 4
