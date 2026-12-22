"""A scene opened in Blender (TASK-127): a 3D scene written as a Blender file of its own, opened in Blender's window,
and rendered from the file as the creator left it. The flow runs with the stand-in Blender of test_scene3d_edit (and
never opens a window); one test writes a file with the real Blender, changes it there and renders from it."""
from __future__ import annotations

import json
import subprocess

import numpy as np
import pytest
from PIL import Image

import pipeline as pl
from helpers import H, REAL_BLENDER, FakeResponse, needs_blender, needs_ffmpeg, run_job, say, wait
from test_assistant import claude_answers, new_thread, on, quick, tool   # noqa: F401 (on and quick are fixtures)
from test_scene3d import use_blender
from test_scene3d_assistant import render, result_of, write
from test_scene3d_edit import blender, scene, shot, shown   # noqa: F401 (blender is a fixture)
from videogen import compose


@pytest.fixture
def opened(monkeypatch):
    """No test opens Blender's window: the files it would open are kept."""
    files = []
    monkeypatch.setattr(pl, "start_blender", files.append)
    return files


def open_in_blender(client, slug, sid, **data):
    return client.post(f"/api/projects/{slug}/editor/scene3d/{sid}/blend", json=data, headers=H)


def from_file(client, slug, sid, want="done") -> dict:
    return run_job(client, slug, want, action="editor_scene3d", asset=sid, quality="draft", source="blend")


@needs_ffmpeg
def test_a_scene_is_written_as_a_blender_file_opened_and_rendered_from_it(client, fakes, blender, opened, monkeypatch):
    slug, p, robot, sid = scene(client, "Opened in Blender")
    file, state = pl.blend_path(p, sid), lambda: shown(client, slug)["scenes3d"][sid]
    assert "blend" not in state()
    # Without a file a render from one is refused before it is queued, and so is a source the app does not know
    for source, why in (("blend", "This 3D scene has no Blender file yet"), ("cloud", "from its data, or from its Blender file")):
        r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "editor_scene3d", "asset": sid, "source": source})
        assert r.status_code == 400 and why in r.get_json()["error"]
    # Open in Blender: the file is written from the shot as it is (nothing is rendered), and Blender is started on it
    out = open_in_blender(client, slug, sid)
    assert out.status_code == 200, out.get_json()
    data, plan = out.get_json(), blender.plans[-1]
    assert data["wrote"] and data["opened"] and opened == [file] and file.is_file() and blender.runs == [0]
    assert plan["save"].endswith(f"{sid}.part.blend") and plan["size"] == [1920, 1080] and plan["cast"][0]["name"] == "Pip"
    assert data["scene"]["blend"].items() >= {"changed": False, "older": False}.items() and data["scene"]["blend"]["at"]
    assert sorted(f.name for f in file.parent.iterdir()) == [f"{sid}.blend", f"{sid}.json"], "nothing else is left beside it"
    # Opened again: the file as it is; it is not written again
    assert open_in_blender(client, slug, sid).get_json()["wrote"] is False and len(blender.plans) == 1 and opened == [file, file]
    # The creator changes it in Blender and saves
    file.write_bytes(b"BLENDER changed by hand")
    assert state()["blend"]["changed"] is True and state()["state"] == "data"
    # Rendered from the file: Blender is given the file to open, not a shot to build
    est = client.post(f"/api/projects/{slug}/estimate", headers=H,
                      json={"action": "editor_scene3d", "asset": sid, "quality": "draft", "source": "blend"}).get_json()
    assert "with Blender at 640×360, from its Blender file" in est["text"]
    done = from_file(client, slug, sid)
    plan = blender.plans[-1]
    assert done["label"] == "Render the 3D scene “Pip waves” as a draft from its Blender file"
    assert plan["open"] == str(file) and "cast" not in plan and plan["size"] == [640, 360] and len(plan["render"]) == 30
    assert any("from its Blender file" in line for line in done["lines"])
    assert (state()["state"], state()["from"]) == ("rendered", "blend")
    # The same file again: nothing is rendered
    from_file(client, slug, sid)
    assert blender.runs == [0, 30]
    # Changed in Blender once more: out of date, and a render from the file renders anew
    file.write_bytes(b"BLENDER changed again")
    assert (state()["state"], state()["why"]) == ("stale", "its Blender file was changed after it was rendered")
    from_file(client, slug, sid)
    assert blender.runs == [0, 30, 30] and state()["state"] == "rendered"
    # The shot's data is changed (as the Assistant would): the file still shows the shot as it was
    pl.save_scene3d(p, shot(robot, 1, camera={"frame": "close", "on": ["Pip"]}), sid)
    assert state()["blend"].items() >= {"changed": True, "older": True}.items()
    assert (state()["state"], state()["why"]) == ("stale", "its camera was changed after it was rendered")
    # Written again: the file is replaced by the shot as it is now (here without opening it)
    out = open_in_blender(client, slug, sid, again=True, open=False).get_json()
    assert out["wrote"] and not out["opened"] and len(opened) == 2
    assert out["scene"]["blend"].items() >= {"changed": False, "older": False}.items()
    assert file.read_bytes().startswith(b"BLENDER stand-in") and b"close" not in b"BLENDER changed again"
    # Rendered from its data: the scene no longer says that it shows the file
    run_job(client, slug, action="editor_scene3d", asset=sid, quality="draft")
    assert "from" not in state() and "open" not in blender.plans[-1]
    # Rendered from the file, which is then lost: out of date, with why
    from_file(client, slug, sid)
    file.unlink()
    assert (state()["state"], state()["why"], "blend" in state()) == ("stale", "its Blender file is gone", False)
    # What cannot be: a scene that is not one, a Blender that fails, 3D scenes switched off
    assert open_in_blender(client, slug, "0badc0de").status_code == 404

    def fails(script, args, **more):
        raise RuntimeError("Blender ended with an error: out of memory")

    monkeypatch.setattr(pl, "run_blender", fails)
    r = open_in_blender(client, slug, sid)
    assert r.status_code == 502 and "out of memory" in r.get_json()["error"] and not file.exists() and len(opened) == 2
    monkeypatch.setenv("SCENES_3D", "off")
    pl.configure()
    assert open_in_blender(client, slug, sid).status_code == 409


@needs_ffmpeg
def test_the_assistant_is_told_of_a_blender_file_and_renders_from_it(client, fakes, on, quick, blender, opened, monkeypatch):
    slug, p, robot, sid = scene(client, "A shot changed by hand")
    assert "blender_file" not in tool(slug, "editor_summary", project="")["scenes3d"][0]
    assert open_in_blender(client, slug, sid).status_code == 200
    pl.blend_path(p, sid).write_bytes(b"BLENDER changed by hand")
    said = tool(slug, "editor_summary", project="")["scenes3d"][0]["blender_file"]
    assert said.startswith("the creator opened this shot in Blender and changed it there by hand. Render it with options.source blend")
    assert "options.source (blend" in json.dumps(pl.assist_definitions()) and "Open in Blender" in pl.system_text()
    monkeypatch.setattr(pl, "all_costs", lambda: pl.load_costs(p))   # (this video's recorded renders only)
    fake = claude_answers(monkeypatch, render("tu1", sid, quality="draft", place_at=2, source="blend"),
                          FakeResponse(say("Rendered from your file.")))
    tid = new_thread(client, slug)
    r = client.post(f"/api/assistant/threads/{tid}/messages?project={slug}", headers=H,
                    json={"text": "Render my Blender changes as a draft at 2 s", "context": {}})
    wait(client, r.get_json()["job"]["id"])
    result = result_of(fake, 1)
    assert result["status"] == "done" and result["label"] == "Render the 3D scene “Pip waves” as a draft from its Blender file"
    assert blender.plans[-1]["open"] == str(pl.blend_path(p, sid)) and result["placed"].startswith("“Pip waves” placed at 2.0 s")
    assert "it was last rendered from that file" in tool(slug, "editor_summary", project="")["scenes3d"][0]["blender_file"]
    # The file changed after that render: the health check offers the render from the file, not from the data
    pl.blend_path(p, sid).write_bytes(b"BLENDER changed again")
    finding = next(f for f in tool(slug, "health_check", project="")["findings"] if f["code"] == "scene3d_stale")
    assert "its Blender file was changed after it was rendered" in finding["text"]
    assert finding["fixes"][0]["args"]["options"] == {"asset": sid, "quality": "draft", "source": "blend"}
    # A change to its data says what that means for the file
    out = write(slug, robot, sid, camera={"frame": "close", "on": ["Pip"]})
    assert "leaves out what the creator changed there by hand" in out["blender_file"]
    assert "the shot's data was changed after the file was written" in tool(slug, "editor_summary", project="")["scenes3d"][0]["blender_file"]


@needs_blender
@needs_ffmpeg
def test_the_real_blender_writes_a_scene_file_and_a_change_made_in_it_is_in_the_render(client, fakes, monkeypatch, tmp_path):
    monkeypatch.setenv("SCENES_3D", "on")
    use_blender(monkeypatch, REAL_BLENDER)
    slug, p, _robot, sid = scene(client, "Changed in the real Blender")
    red = lambda rgb: int(((rgb[..., 0] > 150) & (rgb[..., 1] < 80) & (rgb[..., 2] < 80)).sum())   # noqa: E731
    _report, [(_t, still)] = pl.scene3d_look(p, pl.load_document(p), sid, [0.5])
    assert red(np.asarray(Image.open(still).convert("RGB"))) == 0, "the shot as its data builds it has nothing red"
    file = pl.save_blend(p, pl.load_document(p), sid)
    assert file.is_file() and file.read_bytes()[:4] in (b"BLEN", b"\x28\xb5\x2f\xfd"), "a Blender file (as written, compressed)"
    assert shown(client, slug)["scenes3d"][sid]["blend"].items() >= {"changed": False, "older": False}.items()
    # A change made in Blender, as a creator would by hand: a red ball beside the character, saved into the file
    hand = tmp_path / "hand.py"
    hand.write_text("import bpy\n"
                    "bpy.ops.mesh.primitive_uv_sphere_add(radius=0.8, location=(1.6, 0, 0.8))\n"
                    "m = bpy.data.materials.new('hand'); m.use_nodes = True\n"
                    "m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (1, 0, 0, 1)\n"
                    "bpy.context.object.data.materials.append(m)\n"
                    "bpy.ops.wm.save_mainfile()\n", encoding="utf-8")
    subprocess.run([str(REAL_BLENDER), "--background", "--factory-startup", str(pl.for_blender(file)), "--python", str(pl.for_blender(hand))],
                   check=True, capture_output=True, timeout=120)
    assert shown(client, slug)["scenes3d"][sid]["blend"]["changed"] is True
    from_file(client, slug, sid)
    asset = pl.load_document(p)["assets"][sid]
    source = compose.FrameSource(p / asset["file"], 0, asset["width"], asset["height"])
    try:
        frame = np.asarray(source.get(15))
    finally:
        source.close()
    assert red(frame) > 0.02 * frame.shape[0] * frame.shape[1], "the ball is in the clip"
    assert shown(client, slug)["scenes3d"][sid]["from"] == "blend"
