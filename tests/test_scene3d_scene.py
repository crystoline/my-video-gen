"""A 3D shot as a scene's visual (TASK-128): the scene workflow. A scene of the script keeps a shot's data, cast from
the library's 3D characters and the built-in robot; a free job renders it in the video's size and makes its clip the
scene's visual; the Assistant writes it, looks at it and starts its render. The flow runs with the stand-in Blender
of test_scene3d_edit; one test renders a scene's shot with the real Blender."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

import pipeline as pl
import webui as wu
from helpers import H, REAL_BLENDER, FakeResponse, needs_blender, needs_ffmpeg, new_project, project, run_job, say, use, wait
from test_assistant import ask, card_of, claude_answers, decide, new_thread, on, quick, tool, tool_error   # noqa: F401 (on and quick are fixtures)
from test_scene3d import use_blender
from test_scene3d_assistant import result_of
from test_scene3d_edit import blender, character, shot   # noqa: F401 (blender is a fixture)
from test_editor_ui import animation
from videogen import compose

ROBOT = "robot"   # the built-in sample, as a scene's shot casts it


def save(client, slug, script):
    return client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script})


def estimate(client, slug, scene, **more) -> dict:
    r = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "use_scene3d", "scene": scene, **more})
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def set_shot(slug, scene: int, model: str = ROBOT, bad: bool = False, **changes):
    """The Assistant's set_scene3d as a turn runs it: its result, or (bad) what it answers when it refuses."""
    args = dict(shot(model, **changes), project="", scene=scene, look=changes.get("look", ""))
    text, refused = pl.run_tool(wu.ASSISTANT_HOST, slug, "set_scene3d", args)
    assert refused == bad, text
    return text if bad else json.loads(text)


@needs_ffmpeg
def test_a_scene_keeps_its_3d_shot_and_its_render_becomes_the_scenes_visual(client, fakes, blender, monkeypatch):
    slug, P = new_project(client)
    script = project(client, slug)["script"]
    script["scenes"][1]["scene3d"] = shot(ROBOT)
    # Checked as it is saved: a layer has no place in a scene, nor a backdrop picture, nor a character nobody has
    for wrong, why in ((shot(ROBOT, stage={"kit": "none"}), "Scene 3: The 3D shot was not saved: stage.kit: a scene's visual is its whole picture"),
                       (shot(ROBOT, stage={"kit": "park", "backdrop": "abc"}), "Scene 3: The 3D shot was not saved: stage.backdrop: a scene's 3D shot has no backdrop picture"),
                       (shot("nobody"), "cast.0.model: there is no 3D character 'nobody' here (there ")):
        script["scenes"][2]["scene3d"] = wrong
        r = save(client, slug, script)
        assert r.status_code == 400 and why in r.get_json()["error"]
    del script["scenes"][2]["scene3d"]
    saved = save(client, slug, script).get_json()["script"]["scenes"]
    kept = saved[1]["scene3d"]
    assert kept["cast"][0]["model"] == ROBOT and kept["seconds"] == 1 and kept["camera"]["angle"], "kept with its defaults filled in"
    assert "scene3d" not in saved[0]
    # The job: refused for a scene without one; free, and its time is said
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "use_scene3d", "scene": 0})
    assert r.status_code == 400 and r.get_json()["error"] == "Scene 1 has no 3D shot yet"
    assert client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "use_scene3d", "scene": 0}).status_code == 400
    monkeypatch.setattr(pl, "all_costs", lambda: pl.load_costs(P))   # (this video's recorded renders only)
    est = estimate(client, slug, 1)
    assert est["items"] == [] and not est["usd"] and est["frames"] == 30 and est["confirm"] is False
    assert est["text"] == "• This computer: render 30 frames of “Pip waves” with Blender at 1920×1080, under a minute (free)"
    assert est["placement"]["shots"][0]["plays"] > 1, "a one-second clip plays again in a longer scene"
    j = run_job(client, slug, action="use_scene3d", scene=1)
    a = pl.load_json(P / "assets.json")[1]
    assert (a["source"], a["chosen"], a["kind"], a["provider"], a["license"], a["credit"]) == (
        "scene3d", "scene3d", "video", "Blender", "Rendered on this computer with Blender", "")
    clip = Path(a["path"])
    assert clip.suffix == ".mp4" and clip.parent == P / "assets" and pl.media_duration(clip) == pytest.approx(1.0, abs=0.1)
    assert blender.runs == [30] and blender.plans[0]["size"] == [pl.W, pl.H] and not blender.plans[0]["stage"].get("clear")
    assert any("Scene 2 now shows the 3D shot “Pip waves” (1 s, rendered in" in line for line in j["lines"])
    assert pl.provenance_text(a) == "3D shot · rendered on this computer with Blender" and "ai" not in a
    state = project(client, slug)
    assert state["uses_ai"] is False and state["scene_info"][1]["asset"]["source"] == "scene3d"
    # Asked again without a change, nothing is rendered again; as an extra shot the scene shows both
    assert estimate(client, slug, 1)["frames"] == 0
    j = run_job(client, slug, action="use_scene3d", scene=1, shot=2)
    assert blender.runs == [30] and any("kept from an earlier render) as shot 2" in line for line in j["lines"])
    a = pl.load_json(P / "assets.json")[1]
    assert a["shots"][0]["source"] == "scene3d" and project(client, slug)["scene_info"][1]["shots_wanted"] >= 2
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "use_scene3d", "scene": 1, "shot": 9})
    assert r.status_code == 400 and r.get_json()["error"] == "Unknown shot"
    # A long render asks first (the creator's limit), and 3D switched off says where to switch it on
    monkeypatch.setattr(pl, "SCENE3D_CARD_MINUTES", 0)
    script = project(client, slug)["script"]
    script["scenes"][1]["scene3d"] = shot(ROBOT, seconds=2)
    assert save(client, slug, script).status_code == 200
    est = estimate(client, slug, 1)
    assert est["confirm"] is True and est["frames"] == 60
    monkeypatch.setenv("SCENES_3D", "off")
    pl.configure()
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "use_scene3d", "scene": 1})
    assert r.status_code == 409 and "Switch 3D scenes on in Settings → 3D scenes." in r.get_json()["error"]
    # Saved without it, the shot is gone and the scene keeps its visual
    del script["scenes"][1]["scene3d"]
    saved = save(client, slug, script).get_json()["script"]["scenes"]
    assert "scene3d" not in saved[1] and pl.load_json(P / "assets.json")[1]["source"] == "scene3d"


@needs_ffmpeg
def test_a_library_character_is_cast_by_its_id_and_an_ai_made_one_marks_the_video(client, fakes, blender):
    home, _p = animation(client, "Robo's first home")
    r = client.post("/api/library", json={"project": home, "asset": character(client, home), "name": "Robo"}, headers=H)
    assert r.status_code == 200, r.get_json()
    item = r.get_json()["item"]
    models, provs = pl.library_models()
    assert {ROBOT, item["id"]} <= set(models) and "Wave" in models[item["id"]]["clips"] and provs[ROBOT] == {}
    # (as a character Claude built, or one fal.ai made, is kept: marked, with a credit)
    index = pl.library_index()   # (the tests share one library: this character among any others)
    mine = next(it for it in index if it["id"] == item["id"])
    mine["prov"] = dict(mine["prov"], ai={"model": "Claude", "built": True}, credit="Robo by Ada")
    pl.save_library_index(index)
    slug, P = new_project(client)
    script = project(client, slug)["script"]
    script["scenes"][0]["scene3d"] = shot(item["id"])
    assert save(client, slug, script).status_code == 200
    run_job(client, slug, action="use_scene3d", scene=0)
    a = pl.load_json(P / "assets.json")[0]
    assert a["ai"] is True and a["credit"] == "Robo by Ada"
    assert a["license"] == "Rendered on this computer with Blender · its character is AI-generated"
    assert pl.provenance_text(a) == "3D shot · rendered on this computer with Blender · its character is AI-generated"
    assert project(client, slug)["uses_ai"] is True, "YouTube's synthetic-content box is ticked for it"
    assert blender.plans[0]["cast"][0]["file"].endswith(f"{item['id']}.glb")
    # Taken out of the library, the script still saves (the shot is kept as it was), and the job says what is missing
    assert client.delete(f"/api/library/{item['id']}", headers=H).status_code == 200
    script = project(client, slug)["script"]
    script["scenes"][1]["narration"] += " And more."
    assert save(client, slug, script).status_code == 200
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "use_scene3d", "scene": 0})
    assert r.status_code == 400 and f"there is no 3D character {item['id']!r} here (there " in r.get_json()["error"]


@needs_ffmpeg
def test_a_scenes_render_is_stopped_and_goes_on_from_its_frames(client, fakes, blender):
    slug, P = new_project(client)
    script = project(client, slug)["script"]
    script["scenes"][0]["scene3d"] = shot(ROBOT)
    assert save(client, slug, script).status_code == 200
    blender.held(12)
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "use_scene3d", "scene": 0})
    assert r.status_code == 200, r.get_json()
    assert blender.waiting.wait(30)
    running = client.get(f"/api/jobs/{r.get_json()['id']}?since=0").get_json()
    assert running["stage"] == {"name": "Rendering", "step": 12, "of": 30}
    assert client.post(f"/api/jobs/{running['id']}/stop", headers=H).status_code == 200
    done = wait(client, running["id"], "stopped")
    assert "Stopped" in done["error"] and project(client, slug)["failure"] is None, "a stop is no failure"
    assert not any(pl.load_manifest(P)), "nothing was stored: the scene has no visual yet"
    blender.release()
    assert estimate(client, slug, 0)["frames"] == 18
    run_job(client, slug, action="use_scene3d", scene=0)
    assert blender.runs == [30, 18] and pl.load_json(P / "assets.json")[0]["source"] == "scene3d"
    # Any other job of a video still cannot be stopped
    other = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "use_scene3d", "scene": 0}).get_json()
    wait(client, other["id"])
    assert client.post(f"/api/jobs/{other['id']}/stop", headers=H).status_code == 200, "a finished one: nothing to stop"


@needs_ffmpeg
def test_the_assistant_writes_a_scenes_3d_shot_looks_at_it_and_renders_it(client, fakes, on, quick, blender, monkeypatch):
    slug, P = new_project(client, "3D in a scene topic")
    monkeypatch.setattr(pl, "all_costs", lambda: pl.load_costs(P))
    names = {d["name"]: d for d in pl.assist_definitions()}
    props = names["set_scene3d"]["input_schema"]["properties"]
    assert "backdrop" not in props["stage"]["properties"] and "none" not in props["stage"]["properties"]["kit"]["description"]
    assert "'robot'" in props["cast"]["items"]["properties"]["model"]["description"]
    assert "backdrop" in names["scene3d"]["input_schema"]["properties"]["stage"]["properties"], "the Editor's tool keeps its own"
    assert "set_scene3d writes the same data for one scene" in pl.assistant.system_text()
    assert "use_scene3d" in pl.assistant.ASSIST_ACTIONS
    assert pl.assistant.placed_note("use_scene3d", {"scene": 1, "shot": 2}) == "Then shown as shot 2 of scene 2, beside its main visual"
    # Written: checked, kept with the script, and answered with what it will show and how it fills its scene
    out = set_shot(slug, 2)
    assert out["done"] == "scene 2's 3D shot set to “Pip waves” (1 s, with Pip)" and out["warnings"] == []
    assert out["characters"][0]["name"] == "Pip" and out["render_takes"] == "under a minute"
    assert out["in_its_scene"].startswith("Scene 2 shows it for ") and "its clip starts again after 1 s" in out["in_its_scene"]
    assert "look_at_scene3d with this scene's number" in out["next"] and "run_action use_scene3d" in out["next"]
    assert pl.load_json(P / "script.json")["scenes"][1]["scene3d"]["cast"][0]["model"] == ROBOT
    assert "3D shot “Pip waves” (1 s, with Pip, not rendered as its visual yet)" in tool(slug, "project_brief", project="")
    assert "there is no 3D character 'nobody' here" in set_shot(slug, 2, "nobody", bad=True)
    assert "a scene's visual is its whole picture" in set_shot(slug, 2, bad=True, stage={"kit": "none"})
    assert "There is no scene 99" in set_shot(slug, 99, bad=True)
    # Looked at: rough frames of the scene's shot, and nothing changes
    looked, bad = pl.run_tool(wu.ASSISTANT_HOST, slug, "look_at_scene3d", {"project": "", "asset": "", "seconds": [0.5], "scene": 2})
    assert not bad, looked
    data = json.loads(looked[0]["text"])
    assert data["scene"] == 2 and data["frames"] == [0.5] and blender.runs == [1]
    assert [b["text"] for b in looked[1:] if b["type"] == "text"] == ["Pip waves at 0.5 s of 1 s (a rough draft frame)"]
    assert "Scene 1 has no 3D shot yet" in tool_error(slug, "look_at_scene3d", project="", asset="", seconds=[], scene=1)
    # Rendered by run_action: short, so it starts at once; the scene then shows it
    start = lambda uid: FakeResponse(use("run_action", uid, project="", action="use_scene3d", scene=2, options={}), stop="tool_use")   # noqa: E731
    fake = claude_answers(monkeypatch, start("tu1"), FakeResponse(say("Scene 2 shows the shot now.")),
                          start("tu2"), FakeResponse(say("Rendered again.")))
    tid = new_thread(client, slug)
    ask(client, tid, "Render scene 2's shot", slug)
    result = result_of(fake, 1)
    assert result["status"] == "done" and result["label"] == "Render the 3D shot for scene 2" and result["estimated"] == "under a minute"
    assert pl.load_manifest(P)[1]["source"] == "scene3d" and blender.runs == [1, 30]
    assert "3D shot “Pip waves” (1 s, with Pip, shown)" in tool(slug, "project_brief", project="")
    # Changed, and long (the limit being 0): a card says its time, and nothing starts before Confirm
    again = set_shot(slug, 2, seconds=2)
    assert again["done"].endswith("in place of “Pip waves”") and "The scene still shows the clip made before this change" in again["next"]
    assert "still shows" not in out["next"]
    monkeypatch.setattr(pl, "SCENE3D_CARD_MINUTES", 0)
    card = card_of(ask(client, tid, "And again", slug))
    assert card["title"] == "Render the 3D shot for scene 2" and card["estimate"]["items"] == []
    assert card["then"].startswith("This computer: render 60 frames of “Pip waves” with Blender at 1920×1080, ")
    assert blender.runs == [1, 30]
    decide(client, tid, card["id"], "confirm", slug)
    assert result_of(fake, 3)["confirmed"] is True and blender.runs == [1, 30, 60]
    # Removed with an empty cast (the scene keeps its visual), and Undo brings it back
    gone = set_shot(slug, 2, cast=[], camera={}, acts=[])
    assert gone["done"] == "scene 2's 3D shot “Pip waves” removed" and "next" not in gone
    assert "scene3d" not in pl.load_json(P / "script.json")["scenes"][1] and pl.load_manifest(P)[1]["source"] == "scene3d"
    assert "Scene 2 has no 3D shot to remove" in set_shot(slug, 2, bad=True, cast=[], camera={}, acts=[])
    tool(slug, "undo", project="", change=gone["change"])
    assert pl.load_json(P / "script.json")["scenes"][1]["scene3d"]["seconds"] == 2


@needs_ffmpeg
@needs_blender
def test_blender_renders_a_scenes_shot_and_the_video_shows_it(client, fakes, monkeypatch):
    monkeypatch.setenv("SCENES_3D", "on")
    monkeypatch.setenv("SCENE3D_STEP", "6")       # (every sixth frame is rendered and held: a quick run)
    monkeypatch.setenv("SCENE3D_SAMPLES", "2")
    use_blender(monkeypatch, REAL_BLENDER)
    slug, P = new_project(client)
    script = project(client, slug)["script"]
    script["scenes"][0]["scene3d"] = shot(ROBOT, look="toon")
    assert save(client, slug, script).status_code == 200
    run_job(client, slug, action="use_scene3d", scene=0)
    a = pl.load_manifest(P)[0]
    clip = Path(a["path"])
    info = pl.probe_media(clip)
    assert a["source"] == "scene3d" and (info["width"], info["height"]) == (pl.W, pl.H), "in the video's own size"
    assert info["duration"] == pytest.approx(1.0, abs=0.1) and info["alpha"] is False
    source = compose.FrameSource(clip, 0, pl.W, pl.H)
    try:
        frame = np.asarray(source.get(15))[..., :3].astype(int)
    finally:
        source.close()
    box = pl.shot_report(pl.plan_shot(pl.clean_scene_shot(shot(ROBOT, look="toon")), pl.library_models()[0],
                                      (pl.W, pl.H)))["characters"][0]["at"][1]["box"]
    body = frame[round(box[1] * pl.H):round(box[3] * pl.H), round(box[0] * pl.W):round(box[2] * pl.W)]
    sky = frame[:60].reshape(-1, 3).mean(axis=0)
    assert np.abs(body.reshape(-1, 3) - sky).sum(axis=1).max() > 120, "the robot stands where the app said, in front of the sky"
    assert np.abs(frame[-60:].reshape(-1, 3).mean(axis=0) - sky).sum() > 40, "and the ground is not the sky"
