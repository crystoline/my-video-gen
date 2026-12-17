"""A 3D scene in an edit and its render job (TASK-118, docs/SCENES_3D_PLAN.md D6, D10 to D12): a shot's data kept
for the edit; its render on the renders' own queue, beside the video's other jobs; Stop, and going on from the
frames that were finished; the clip put in the edit, and made again in place; the estimate in minutes and the
card rule; a stale scene named with its reason; a model's credit reaching the post's text. The run of Blender is
replaced by a stand-in that writes small pictures one at a time and can be held and stopped."""
from __future__ import annotations

import io
import json
import shutil
import threading
import time
from pathlib import Path

import pytest
from PIL import Image

import pipeline as pl
import webui as wu
from helpers import H, fake_blender, job, needs_ffmpeg, project, run_job, wait
from test_editor_ui import animation
from videogen import scene3d

ROBOT_GLB = scene3d.ASSETS / "RobotExpressive.glb"


class Renderer:
    """Stands in for the run of Blender: it writes each frame asked for as a small picture and says so, as the
    builder does. With `hold`, it waits after that many frames of a run until `go` is set; a Stop ends it there."""

    def __init__(self):
        self.runs: list[int] = []   # the frames each run was asked for
        self.plans: list[dict] = []   # what each run was given to build
        self.hold: int | None = None
        self.waiting, self.go = threading.Event(), threading.Event()

    def run(self, script, args, timeout=120, on_line=None, stop=None, stall=None):
        assert script == "build_scene.py"
        plan = json.loads(Path(args[0]).read_text(encoding="utf-8"))["plans"][0]
        self.runs.append(len(plan["render"]))
        self.plans.append(plan)
        if plan.get("save"):   # (the scene written as a Blender file: TASK-127)
            Path(plan["save"]).write_bytes(b"BLENDER stand-in " + json.dumps(plan["camera"]).encode())
        for done, (frame, path) in enumerate(plan["render"], 1):
            if self.hold is not None and done > self.hold:
                self.waiting.set()
                while not self.go.is_set():
                    if stop is not None and stop.is_set():
                        raise scene3d.Stopped("Stopped: Blender was ended, and what it had finished is kept")
                    time.sleep(0.01)
            if plan["stage"].get("clear"):   # a layer's frame: clear, with something solid in its middle
                w, h = plan["size"]
                picture = Image.new("RGBA", (w, h), (0, 0, 0, 0))
                picture.paste((230, 120, 20, 255), (w // 4, h // 4, 3 * w // 4, 3 * h // 4))
            else:
                picture = Image.new("RGB", tuple(plan["size"]), (40 + frame % 200, 90, 160))
            picture.save(path, "PNG")
            on_line(f"MVG frame {plan['had'] + done} {plan['had'] + len(plan['render'])} 0.01")
        return "MVG renderer: Test Graphics (None)"

    def held(self, after: int) -> None:
        self.hold = after
        self.waiting.clear()
        self.go.clear()

    def release(self) -> None:
        self.hold = None
        self.go.set()


@pytest.fixture
def blender(monkeypatch, tmp_path):
    """3D scenes switched on, with stand-ins for Blender's program, its reading of a model and its renders."""
    monkeypatch.setenv("SCENES_3D", "on")
    monkeypatch.setenv("BLENDER_PATH", str(fake_blender(tmp_path / "stand-in")))
    pl.configure()

    def inspect(model, details, portrait=None):
        shutil.copy2(ROBOT_GLB.with_suffix(".json"), details)
        if portrait:
            Image.new("RGBA", (64, 64), (255, 120, 20, 200)).save(portrait)
        return pl.load_json(details)

    renderer = Renderer()
    monkeypatch.setattr(pl, "inspect_model", inspect)
    monkeypatch.setattr(pl, "run_blender", renderer.run)
    yield renderer
    renderer.release()   # (a failed test leaves no render waiting on the renders' queue)


def character(client, slug, **form) -> str:
    """A 3D character added to the edit (the sample robot, or a .glb with how it may be used): its asset id."""
    before = set(pl.load_document(pl.PROJECTS_DIR / slug)["assets"])
    data = form or {"sample": "1"}
    if form:
        data = dict(form, file=(io.BytesIO(ROBOT_GLB.read_bytes()), "Fox.glb"))
    r = client.post(f"/api/projects/{slug}/editor/model", data=data, headers=H, content_type="multipart/form-data")
    assert r.status_code == 200, r.get_json()
    wait(client, r.get_json()["id"])
    [aid] = set(pl.load_document(pl.PROJECTS_DIR / slug)["assets"]) - before
    return aid


def shot(model: str, seconds: float = 1, **changes) -> dict:
    return dict({"name": "Pip waves", "stage": {"kit": "park", "seed": 3},
                 "cast": [{"name": "Pip", "model": model, "at": ["centre", "front"]}], "seconds": seconds,
                 "camera": {"frame": "wide", "on": ["Pip"]}, "acts": [{"who": "Pip", "at": 0, "clip": "Wave"}]}, **changes)


def scene(client, title: str, seconds: float = 1) -> tuple[str, Path, str, str]:
    """An edit with the sample robot and one 3D scene's data: the video, its folder, the robot's id, the scene's."""
    slug, p = animation(client, title)
    robot = character(client, slug)
    sid, plan = pl.save_scene3d(p, shot(robot, seconds))
    assert plan["frames"] == round(seconds * 30) and plan["size"] == [1920, 1080]
    return slug, p, robot, sid


def shown(client, slug) -> dict:
    return client.get(f"/api/projects/{slug}/editor").get_json()


def estimate(client, slug, sid, quality="final"):
    return client.post(f"/api/projects/{slug}/estimate", headers=H,
                       json={"action": "editor_scene3d", "asset": sid, "quality": quality})


def place(client, slug, sid, length: int) -> None:
    doc = shown(client, slug)["doc"]
    doc["clips"].append({"id": "scene", "track": "bg", "asset": sid, "start": 0, "len": length})
    r = client.put(f"/api/projects/{slug}/editor", json={"doc": doc, "rev": doc["rev"]}, headers=H)
    assert r.status_code == 200, r.get_json()


def proxy_seconds(p, sid, want: float) -> float:
    """The length of a scene's preview proxy once it is made (in a thread) from a clip about `want` seconds long."""
    path, seconds = pl.proxy_path(p, sid), 0.0
    for _ in range(150):
        try:
            seconds = pl.probe_media(path)["duration"] if path.exists() else 0.0
        except (RuntimeError, ValueError):   # (still being written)
            seconds = 0.0
        if abs(seconds - want) < 0.2:
            break
        time.sleep(0.1)
    return seconds


def test_a_shot_is_kept_for_the_edit_checked_first_and_shown_as_not_rendered(client, fakes, blender):
    slug, p, robot, sid = scene(client, "A shot kept")
    kept = pl.read_scene3d(p, sid)
    assert kept["render"] is None and kept["shot"]["cast"][0]["model"] == robot and kept["shot"]["look"] == "soft"
    assert pl.clean_shot(kept["shot"], pl.project_models(p, pl.load_document(p))) == kept["shot"], "kept as cleaned"
    assert shown(client, slug)["scenes3d"] == {sid: {"id": sid, "name": "Pip waves", "seconds": 1.0, "cast": ["Pip"],
                                                    "set": "park", "state": "data", "why": ""}}
    assert sid not in pl.load_document(p)["assets"], "data only: nothing joins the edit until it is rendered"
    with pytest.raises(ValueError, match=r"The 3D shot was not saved: acts.0.clip: 'Fly' is not a clip of Pip's model"):
        pl.save_scene3d(p, shot(robot, acts=[{"who": "Pip", "at": 0, "clip": "Fly"}]), sid)
    assert pl.read_scene3d(p, sid) == kept, "a refused shot changes nothing"
    with pytest.raises(ValueError, match="That is not a 3D scene of this edit"):
        pl.save_scene3d(p, shot(robot), "0badc0de")
    for bad in ("../../timeline", "", None, "zz"):   # (asked for by name: only an id is looked up)
        assert pl.read_scene3d(p, bad) is None
    for body in ({"asset": "0badc0de"}, {"asset": "../x"}, {"asset": sid, "quality": "best"}, {}):
        r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "editor_scene3d", **body})
        assert r.status_code == 400, body
    assert blender.runs == []


@needs_ffmpeg
def test_a_render_runs_beside_a_narration_of_the_same_video_and_both_join_the_edit(client, fakes, blender):
    slug, p, _robot, sid = scene(client, "A render beside a narration")
    blender.held(10)
    render = job(client, slug, action="editor_scene3d", asset=sid, quality="draft")
    assert blender.waiting.wait(20), "the render started"
    running = client.get(f"/api/jobs/{render}?since=0").get_json()
    assert running["status"] == "running" and running["stops"] is True
    assert running["label"] == "Render the 3D scene “Pip waves” as a draft"
    assert running["stage"] == {"name": "Rendering", "step": 10, "of": 30}
    # The video is free meanwhile: its page shows no job, the edit is saved, a narration is made
    assert project(client, slug)["job"] is None
    payload = shown(client, slug)
    assert payload["scenes3d"][sid]["job"] == {"id": render, "status": "running", "stage": running["stage"]}
    assert payload["setup"]["scene3d"] == []
    doc = dict(payload["doc"], duck=6)
    assert client.put(f"/api/projects/{slug}/editor", json={"doc": doc, "rev": doc["rev"]}, headers=H).status_code == 200
    narrated = run_job(client, slug, action="editor_narrate", text="Hello there.", name="Greeting")
    assert narrated["status"] == "done" and client.get(f"/api/jobs/{render}").get_json()["status"] == "running"
    # ... but the same scene is rendered by one job at a time
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "editor_scene3d", "asset": sid})
    assert r.status_code == 409 and "being rendered already" in r.get_json()["error"]
    blender.release()
    done = wait(client, render)
    assert any("Rendered the draft of the 3D scene “Pip waves”: 30 frames at 640×360" in line for line in done["lines"])
    doc = pl.load_document(p)
    assert doc["duck"] == 6 and doc["assets"][sid]["kind"] == "video", "the render joined the edit as it is now"
    assert [a["name"] for a in doc["assets"].values() if a["kind"] == "audio"] == ["Narration · Greeting"]
    asset = doc["assets"][sid]
    assert (asset["frames"], asset["width"], asset["height"], asset["meta"]) == (30, 640, 360, "3D scene · draft · 0:01")
    prov = asset["prov"]
    assert (prov["provider"], prov["chosen"], prov["credit"], prov["text"]) == (
        "Blender", "scene3d", "", "3D scene · rendered on this computer with Blender")
    state = shown(client, slug)["scenes3d"][sid]
    assert (state["state"], state["quality"], state["frames"], state["size"], state["samples"]) == ("rendered", "draft", 30, [640, 360], 4)
    assert "job" not in state and state["took"] > 0
    # The render is recorded as this computer's work, free, with its frames
    [entry] = [e for e in pl.load_costs(p) if e.get("task") == "scene3d"]
    assert (entry["service"], entry["usd"], entry["frames"], entry["job"]) == (pl.LOCAL_SERVICE, 0.0, 30, render)


@needs_ffmpeg
def test_a_render_is_stopped_and_goes_on_from_its_frames(client, fakes, blender):
    slug, p, _robot, sid = scene(client, "A render stopped")
    blender.held(12)
    render = job(client, slug, action="editor_scene3d", asset=sid, quality="draft")
    assert blender.waiting.wait(20)
    assert client.post(f"/api/jobs/{render}/stop", headers=H).status_code == 200
    stopped = wait(client, render, "stopped")
    assert stopped["error"] == "Stopped: Blender was ended, and what it had finished is kept"
    assert sid not in pl.load_document(p)["assets"] and shown(client, slug)["scenes3d"][sid]["state"] == "data"
    assert project(client, slug)["failure"] is None, "a Stop is no failure to fix"
    assert [e["status"] for e in wu.job_history(slug) if e["id"] == render] == ["stopped"]
    frames = list((p / "editor" / "cache" / "scenes3d").glob("*/frames/f*.png"))
    assert len(frames) == 12 and [e["frames"] for e in pl.load_costs(p) if e.get("task") == "scene3d"] == [12]
    e = estimate(client, slug, sid, "draft").get_json()
    assert (e["frames"], e["of"], e["confirm"]) == (18, 30, False)
    assert e["text"] == ("• This computer: render 18 frames of “Pip waves” with Blender at 640×360 (the other 12 are kept "
                         "from before), under a minute (free)")
    # Had the web interface stopped instead, the render is offered again with its request
    history = wu.job_history(slug)
    pl.save_json(p / "jobs.json", history + [dict(history[-1], id="lost-in-a-restart", status="running", error=None)])
    failure = project(client, slug)["failure"]
    assert (failure["status"], failure["stage"], failure["tab"]) == ("interrupted", "3D scene", "editor")
    assert failure["retry"] == {"action": "editor_scene3d", "asset": sid, "quality": "draft"}
    # Started again, it renders the other 18 only
    blender.release()
    run_job(client, slug, **failure["retry"])
    assert project(client, slug)["failure"] is None
    assert blender.runs == [30, 18] and pl.load_document(p)["assets"][sid]["frames"] == 30
    assert not list((p / "editor" / "cache" / "scenes3d").glob("*/frames")), "the frames go once the clip is made"
    # A render still waiting its turn is stopped before it starts; other jobs have no Stop
    other, _plan = pl.save_scene3d(p, shot(pl.read_scene3d(p, sid)["shot"]["cast"][0]["model"], name="Pip again", seconds=2))
    blender.held(0)
    first = job(client, slug, action="editor_scene3d", asset=sid)   # (final this time: another render)
    assert blender.waiting.wait(20)
    second = job(client, slug, action="editor_scene3d", asset=other, quality="draft")
    assert client.post(f"/api/jobs/{second}/stop", headers=H).get_json()["status"] == "stopped", "at once, not at its turn"
    assert wait(client, second, "stopped")["error"] == "Stopped before it started"
    third = job(client, slug, action="editor_scene3d", asset=other, quality="draft")   # (and it can be queued anew)
    blender.release()
    wait(client, first)
    wait(client, third)
    assert blender.runs == [30, 18, 30, 60] and [e["status"] for e in wu.job_history(slug) if e["id"] == second] == ["stopped"]
    narration = job(client, slug, action="editor_narrate", text="Hello there.", name="Greeting")
    r = client.post(f"/api/jobs/{narration}/stop", headers=H)
    assert r.status_code == 409 and r.get_json()["error"] == "Only a 3D render can be stopped"
    wait(client, narration)
    assert client.post("/api/jobs/nope/stop", headers=H).status_code == 404


@needs_ffmpeg
def test_a_scene_is_rendered_again_in_place_and_says_why_it_was_stale(client, fakes, blender):
    slug, p, robot, sid = scene(client, "Rendered again in place", seconds=2)
    run_job(client, slug, action="editor_scene3d", asset=sid, quality="draft")
    first = pl.load_document(p)["assets"][sid]
    assert first["frames"] == 60 and (p / first["file"]).is_file()
    place(client, slug, sid, 60)
    assert proxy_seconds(p, sid, 2.0) == pytest.approx(2.0, abs=0.1)
    # The shot is changed: the scene in the edit is stale, and says what changed
    pl.save_scene3d(p, shot(robot, 1, camera={"frame": "close", "on": ["Pip"]}, name="Pip waves closer"), sid)
    state = shown(client, slug)["scenes3d"][sid]
    assert (state["state"], state["why"], state["name"]) == ("stale", "its length and camera were changed after it was rendered",
                                                             "Pip waves closer")
    pl.save_scene3d(p, shot(robot, 2, acts=[{"who": "Pip", "at": 0.5, "clip": "Jump"}]), sid)
    assert shown(client, slug)["scenes3d"][sid]["why"] == "its acts were changed after it was rendered"
    pl.save_scene3d(p, shot(robot, 2, name="Only its name"), sid)
    assert shown(client, slug)["scenes3d"][sid]["state"] == "rendered", "a name is not in the picture"
    pl.save_scene3d(p, shot(robot, 1, camera={"frame": "close", "on": ["Pip"]}), sid)
    # Rendered again: the same asset with a new file, its clip kept and cut to the shorter shot, its proxy made again
    before = pl.load_document(p)["rev"]
    run_job(client, slug, action="editor_scene3d", asset=sid, quality="draft")
    doc = pl.load_document(p)
    again = doc["assets"][sid]
    assert again["file"] != first["file"] and (p / first["file"]).is_file(), "an earlier revision keeps its own file"
    assert (again["frames"], again["added"], doc["rev"]) == (30, first["added"], before + 1)
    assert [(c["id"], c["start"], c["len"]) for c in doc["clips"]] == [("scene", 0, 30)]
    assert shown(client, slug)["scenes3d"][sid]["state"] == "rendered"
    assert proxy_seconds(p, sid, 1.0) == pytest.approx(1.0, abs=0.1)
    # Rendered once more with nothing changed: nothing is rendered and the edit is left as it is
    j = run_job(client, slug, action="editor_scene3d", asset=sid, quality="draft")
    assert blender.runs == [60, 30] and pl.load_document(p)["rev"] == before + 1
    assert any("nothing was rendered" in line for line in j["lines"])
    # Its character taken out of the edit: stale with that reason, and a render is refused with it before it is queued
    doc = pl.load_document(p)
    del doc["assets"][robot]
    assert client.put(f"/api/projects/{slug}/editor", json={"doc": doc, "rev": doc["rev"]}, headers=H).status_code == 200
    assert shown(client, slug)["scenes3d"][sid]["why"] == "its character Pip is no longer in the edit"
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "editor_scene3d", "asset": sid})
    assert r.status_code == 400 and r.get_json()["error"].startswith("This 3D scene cannot be rendered: cast.0.model: there is no 3D character")


@needs_ffmpeg
def test_a_render_is_estimated_in_minutes_from_recorded_renders_and_waits_for_confirm_when_long(client, fakes, blender, monkeypatch):
    slug, p, _robot, sid = scene(client, "A render estimated", seconds=10)
    monkeypatch.setattr(pl, "all_costs", lambda: pl.load_costs(p))   # (this video's renders only, not the other tests')
    e = estimate(client, slug, sid).get_json()   # nothing recorded yet: a second a frame at 1920×1080 and 16 passes
    assert (e["frames"], e["of"], e["seconds"], e["minutes"], e["confirm"], e["usd"]) == (300, 300, 308, 5.1, True, 0)
    assert e["text"] == "• This computer: render 300 frames of “Pip waves” with Blender at 1920×1080, about 5 minutes (free)"
    draft = estimate(client, slug, sid, "draft").get_json()
    assert (draft["seconds"], draft["confirm"]) == (23, False) and "at 640×360, under a minute (free)" in draft["text"]
    with pl.charged_to(p, "earlier"):   # this computer's own renders at that size and passes: 0.2 s a frame
        pl.record_cost(pl.LOCAL_SERVICE, "scene3d", "an earlier shot", 0.0, frames=100, seconds=20.0, size=[1920, 1080], samples=16)
    e = estimate(client, slug, sid).get_json()
    assert (e["seconds"], e["confirm"]) == (68, False) and "about 1 minute (free)" in e["text"]
    for minutes, waits in ((1, True), (0, True), (2, False)):
        monkeypatch.setattr(pl, "SCENE3D_CARD_MINUTES", minutes)
        assert estimate(client, slug, sid).get_json()["confirm"] is waits, minutes
    assert estimate(client, slug, "0badc0de").status_code == 400
    # Rendered, there is nothing left to wait for, even when every render waits
    monkeypatch.setattr(pl, "SCENE3D_CARD_MINUTES", 0)
    run_job(client, slug, action="editor_scene3d", asset=sid, quality="draft")
    e = estimate(client, slug, sid, "draft").get_json()
    assert (e["frames"], e["seconds"], e["confirm"]) == (0, 0, False)
    assert e["text"] == "• This computer: “Pip waves” is rendered already at 640×360; its clip is used (free, no wait)"
    # The setting is saved in Settings and kept in range
    r = client.put("/api/settings", json={"SCENE3D_CARD_MINUTES": 7.5}, headers=H)
    assert r.status_code == 200 and pl.SCENE3D_CARD_MINUTES == 7.5 and r.get_json()["settings"]["SCENE3D_CARD_MINUTES"] == 7.5
    r = client.put("/api/settings", json={"SCENE3D_CARD_MINUTES": 500}, headers=H)
    assert r.status_code == 400 and "SCENE3D_CARD_MINUTES" in r.get_json()["error"] and pl.SCENE3D_CARD_MINUTES == 7.5


@needs_ffmpeg
def test_the_credit_of_a_cast_model_reaches_the_text_of_a_post(client, fakes, blender):
    slug, p = animation(client, "A credit carried")
    robot = character(client, slug)
    fox = character(client, slug, name="Fox", licence="credit", credit="Fox by Jane Doe (CC BY 4.0)")
    cast = [{"name": "Pip", "model": robot, "at": ["left", "front"]}, {"name": "Fen", "model": fox, "at": ["right", "front"]},
            {"name": "Fay", "model": fox, "at": ["centre", "back"]}]
    sid, _plan = pl.save_scene3d(p, shot(robot, cast=cast, camera={"frame": "wide", "on": ["Pip", "Fen"]}))
    run_job(client, slug, action="editor_scene3d", asset=sid, quality="draft")
    assert pl.load_document(p)["assets"][sid]["prov"]["credit"] == "Fox by Jane Doe (CC BY 4.0)", "each credit once"
    place(client, slug, sid, 30)
    doc = pl.load_document(p)
    assert pl.export_credits(doc, 0, 30) == [{"name": "Pip waves", "provenance": "3D scene · rendered on this computer with Blender",
                                              "credit": "Fox by Jane Doe (CC BY 4.0)"}]
    assert "Credits:\n- Fox by Jane Doe (CC BY 4.0)" in pl.post_text(p, doc, 0, 30)
    assert not pl.uses_ai_media(doc, 0, 30)
    assert proxy_seconds(p, sid, 1.0) > 0   # (its proxy is made in a thread: let it finish before the folder goes)
