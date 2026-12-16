"""3D scenes (docs/SCENES_3D_PLAN.md). Blender is found, asked for its version and set in Settings (TASK-115): the
status with a stand-in program, with none and with one too old; a 3D job refused with the fix while other jobs are
not; a Settings save that passes with Blender missing. The stand-in only answers --version; the one test marked
needs_blender renders a frame with the real one."""
from __future__ import annotations

import shutil

from PIL import Image

import pipeline as pl
import webui as wu
from helpers import H, REAL_BLENDER, fake_blender, needs_blender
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
