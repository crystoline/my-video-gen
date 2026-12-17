"""Windows' own Blender started from WSL (TASK-129): it is found in Windows' Program Files, a path typed as Windows
writes it is understood, and every path Blender is given goes in Windows' form, since a Windows program cannot read a
Linux path. WSL and its wslpath are stood in for here: none of this has run on a Windows computer."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

import pipeline as pl
from videogen import scene3d

DISTRO = "\\\\wsl.localhost\\Ubuntu"
ROBOT = scene3d.ASSETS / "RobotExpressive.glb"


def exe(folder: Path) -> Path:
    """A stand-in for Windows' blender.exe: it answers --version, and otherwise prints what it was given, one per line."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "blender.exe"
    path.write_text('#!/bin/sh\n[ "$1" = "--version" ] && { echo "Blender 4.5.18 LTS"; exit 0; }\nfor a in "$@"; do printf \'ARG %s\\n\' "$a"; done\n',
                    encoding="utf-8")
    path.chmod(0o755)
    return path


@pytest.fixture
def wsl(monkeypatch, tmp_path):
    """The app as in WSL: Windows' drives under a folder of the test, and a wslpath that answers as WSL's does
    (C:\\... for a drive's files, \\\\wsl.localhost\\Ubuntu\\... for WSL's own; a path that is not there is refused)."""
    drives, asked = tmp_path / "mnt", []

    def wslpath(folder: str) -> str:
        asked.append(folder)
        assert Path(folder).exists(), "wslpath is asked only for what is there"
        if Path(folder).is_relative_to(drives):
            letter, *rest = Path(folder).relative_to(drives).parts
            return f"{letter.upper()}:\\" + "\\".join(rest)
        return DISTRO + folder.replace("/", "\\")

    which = scene3d.shutil.which
    monkeypatch.setattr("shutil.which", lambda name, *a, **kw: None if name == "blender" else which(name, *a, **kw))   # (no Linux Blender)
    monkeypatch.setattr("sys.platform", "linux")   # (the usual places are a Linux computer's, on the Mac too)
    monkeypatch.setattr(scene3d, "in_wsl", lambda: True)
    monkeypatch.setattr(scene3d, "WSL_DRIVES", drives)
    monkeypatch.setattr(scene3d, "_wslpath", wslpath)
    monkeypatch.setenv("SCENES_3D", "on")
    monkeypatch.setenv("BLENDER_PATH", "")
    pl.configure()
    return drives, asked


def back(path: str) -> Path:
    """A path Windows' Blender was given, as the Linux side knows the same file."""
    assert path.startswith(DISTRO + "\\"), path
    return Path(path[len(DISTRO):].replace("\\", "/"))


def test_windows_blender_is_found_from_wsl_and_a_windows_path_is_understood(wsl, monkeypatch, tmp_path):
    drives, _asked = wsl
    assert pl.find_blender() is None and "Blender for Windows is enough" in pl.blender_status()["steps"][1]
    old = exe(drives / "c/Program Files/Blender Foundation/Blender 4.2")
    new = exe(drives / "c/Program Files/Blender Foundation/Blender 4.5")
    assert pl.find_blender() == new and old in scene3d.blender_places(), "the newest version's folder first"
    status = pl.blender_status()
    assert status["ready"] and status["name"] == "Blender 4.5.18 LTS" and status["path"] == str(new)
    # Where it is, typed as Windows writes it or as WSL does
    other = exe(drives / "d/Tools/Blender")
    for typed in ("D:\\Tools\\Blender\\blender.exe", "d:/Tools/Blender/blender.exe", str(other)):
        assert pl.blender_program(typed) == other, typed
    assert pl.blender_program("E:\\nowhere\\blender.exe") is None
    # Outside WSL nothing of this applies: no Windows places, and a Windows path is no file here
    monkeypatch.setattr(scene3d, "in_wsl", lambda: False)
    assert new not in scene3d.blender_places() and pl.blender_program("D:\\Tools\\Blender\\blender.exe") is None
    assert "Blender for Windows" not in " ".join(pl.blender_status()["steps"])


def test_paths_go_to_windows_blender_in_windows_form_and_to_any_other_as_they_are(wsl, monkeypatch, tmp_path):
    drives, asked = wsl
    work = tmp_path / "work"
    work.mkdir()
    job = {"plans": [{"cast": [{"name": "/Pip", "file": str(ROBOT), "colour": "#ff8800"}], "frames": 30,
                      "render": [[1, str(work / "frames" / "f00001.png")], [2, str(work / "f00002.png")]],
                      "save": str(work / "scene.part.blend"), "stage": {"kit": "park", "clear": False}}]}
    # A Linux Blender (or none): everything as it is, and WSL is not asked
    assert scene3d.for_blender(job) == job and scene3d.for_blender(work) == work and asked == []
    exe(drives / "c/Program Files/Blender Foundation/Blender 4.5")
    plan = scene3d.for_blender(job)["plans"][0]
    assert plan["cast"][0] == {"name": "/Pip", "file": DISTRO + str(ROBOT).replace("/", "\\"), "colour": "#ff8800"}
    assert plan["render"] == [[1, str(work / "frames" / "f00001.png")],   # (its folder is not there: no path of the app's)
                              [2, DISTRO + str(work).replace("/", "\\") + "\\f00002.png"]]
    assert plan["save"] == DISTRO + str(work).replace("/", "\\") + "\\scene.part.blend", "a file that is not there yet"
    assert (plan["frames"], plan["stage"]) == (30, {"kit": "park", "clear": False}) and job["plans"][0]["save"] == str(work / "scene.part.blend")
    assert scene3d.for_blender(work / "deep" / "er" / "x.png") == DISTRO + str(work).replace("/", "\\") + "\\deep\\er\\x.png"
    assert scene3d.windows_path(drives / "c" / "Users" / "me" / "x.glb") == "C:\\Users\\me\\x.glb", "a file on a Windows drive"
    # The program is started with its script and what it is given in Windows' form
    out = work / "out.png"
    said = pl.run_blender("test_frame.py", [out, "plain words"])
    given = [line[4:] for line in said.splitlines() if line.startswith("ARG ")]
    assert given[given.index("--python") + 1] == DISTRO + str(scene3d.BLENDER_SCRIPTS / "test_frame.py").replace("/", "\\")
    assert given[given.index("--") + 1:] == [DISTRO + str(out).replace("/", "\\"), "plain words"]
    # Open in Blender: the scene's file in Windows' form
    started = []
    monkeypatch.setattr("subprocess.Popen", lambda cmd, **kw: started.append(cmd))
    pl.start_blender(work / "scene.blend")
    assert started[0][1] == DISTRO + str(work).replace("/", "\\") + "\\scene.blend"


def test_a_shot_is_rendered_through_windows_blender_and_its_frames_are_found(wsl, monkeypatch, tmp_path):
    drives, _asked = wsl
    exe(drives / "c/Program Files/Blender Foundation/Blender 4.5")
    seen = {}

    def windows_blender(script, args, timeout=120, on_line=None, stop=None, stall=None):
        """What Windows' Blender does with the job it is given: it reads each path as Windows writes it."""
        plan = json.loads(Path(args[0]).read_text(encoding="utf-8"))["plans"][0]
        seen.update(model=plan["cast"][0]["file"], frames=[path for _n, path in plan["render"]])
        for done, (_n, path) in enumerate(plan["render"], 1):
            Image.new("RGB", tuple(plan["size"]), (40, 90, 160)).save(back(path), "PNG")
            on_line(f"MVG frame {done} {len(plan['render'])} 0.01")
        return "MVG renderer: Test Graphics (None)"

    monkeypatch.setattr(scene3d, "run_blender", windows_blender)
    models = {"robot": pl.sample_model()}
    shot = pl.clean_shot({"cast": [{"name": "Pip", "model": "robot", "at": ["centre", "front"]}], "seconds": 1,
                          "stage": {"kit": "plain"}, "camera": {"frame": "wide", "on": ["Pip"]}}, models)
    plan, quality = pl.plan_shot(shot, models, (640, 360)), pl.render_quality("draft", (640, 360))
    made = pl.render_frames(plan, tmp_path / "frames", quality, [1, 2, 3], "a test")
    assert made["rendered"] == 3 and all(f.is_file() for f in made["files"])
    assert seen["model"] == DISTRO + str(ROBOT).replace("/", "\\") and back(seen["frames"][0]) == made["files"][0]
    assert plan["cast"][0]["file"] == str(ROBOT), "the plan itself keeps this computer's paths (its key does not change)"
