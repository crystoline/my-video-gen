"""The Assistant's 3D tools (TASK-119, docs/SCENES_3D_PLAN.md): a shot written as data, answered with what it will
show, and undone; each refusal answered with what is wrong; the look's frames sent to Claude; a short render
started at once and a long one waiting on its card for its time; the clip placed at its time; a render the creator
stops. The run of Blender is the stand-in of test_scene3d_edit; Claude is FakeAnthropic."""
from __future__ import annotations

import base64
import io
import json

from PIL import Image

import pipeline as pl
import webui as wu
from helpers import H, FakeResponse, needs_ffmpeg, say, use, wait
from test_assistant import ask, blocks_of, card_of, claude_answers, decide, new_thread, on, quick, tool, tool_error   # noqa: F401 (on and quick are fixtures)
from test_editor_ui import animation
from test_scene3d_edit import blender, character, scene, shot, shown   # noqa: F401 (blender is a fixture)


def written(model: str, asset: str = "", **changes) -> dict:
    """What a scene3d call sends: every input, the shot of test_scene3d_edit with `changes`."""
    return dict(shot(model, **changes), project="", asset=asset, look="")


def write(slug, model: str, asset: str = "", **changes) -> dict:
    """A scene3d call run as a turn runs it (its own input `name` is why helpers' tool() cannot carry it)."""
    text, bad = pl.run_tool(wu.ASSISTANT_HOST, slug, "scene3d", written(model, asset, **changes))
    assert not bad, text
    return json.loads(text)


def refused(slug, model: str, asset: str = "", **changes) -> str:
    text, bad = pl.run_tool(wu.ASSISTANT_HOST, slug, "scene3d", written(model, asset, **changes))
    assert bad, text
    return text


def render(uid: str, sid: str, **options) -> FakeResponse:
    return FakeResponse(use("run_action", uid, project="", action="editor_scene3d", scene=0,
                            options=dict(asset=sid, **options)), stop="tool_use")


def result_of(fake, request: int) -> dict:
    return json.loads(fake.requests[request]["messages"][-1]["content"][0]["content"])


def test_the_assistant_writes_a_shot_reads_what_it_will_show_and_undo_takes_it_back(client, fakes, on, blender, monkeypatch):
    slug, p = animation(client, "A shot the Assistant writes")
    robot = character(client, slug)
    fake = claude_answers(monkeypatch, FakeResponse({"type": "tool_use", "id": "tu1", "name": "scene3d", "input": written(robot)}, stop="tool_use"),
                          FakeResponse(say("Pip waves in the park.")))
    tid = new_thread(client, slug)
    view = ask(client, tid, "Make a 3D shot of Pip waving", slug)
    first = fake.requests[0]
    assert {"scene3d", "look_at_scene3d"} <= {t["name"] for t in first["tools"]}
    assert "3D scenes (Blender" in first["system"][0]["text"] and "Never render again a shot that did not change" in first["system"][0]["text"]
    result = result_of(fake, 1)
    sid = result["asset"]
    assert result["state"] == "data" and result["warnings"] == [] and result["editor_changed"] == slug
    assert result["render_takes"] == {"draft": "under a minute", "final": "under a minute"}
    [who] = result["characters"]
    assert who["name"] == "Pip" and [(m["when"], m["inside"]) for m in who["at"]] == [("start", 1.0), ("middle", 1.0), ("end", 1.0)]
    assert pl.read_scene3d(p, sid)["shot"]["cast"][0]["model"] == robot
    assert sid not in pl.load_document(p)["assets"], "nothing is rendered, and the document is not touched"
    change = next(i for i in view["items"] if i.get("change"))["change"]
    assert change["what"] == "the edit: 3D shot “Pip waves” written (1 s, with Pip)" and change["project"] == slug
    assert "Assistant: the edit: 3D shot “Pip waves” written" in (p / "activity.log").read_text(encoding="utf-8")
    # The edit as the Assistant reads it: the 3D character with what it can do, and the scene with its state
    summary = tool(slug, "editor_summary", project="")
    assert summary["scenes3d"] == [{"id": sid, "name": "Pip waves", "seconds": 1.0, "cast": ["Pip"], "set": "park", "state": "data",
                                    "on_timeline": False, "rendering": False}]
    [cast] = summary["characters"]
    assert cast["id"] == robot and cast["kind"] == "model" and cast["expressions"] == ["Angry", "Surprised", "Sad"]
    assert {"name": "Wave", "plays": "once"}.items() <= next(c for c in cast["clips"] if c["name"] == "Wave").items()
    assert cast["roles"]["walk"] == "Walking"
    # What acting needs (TASK-122): the clips that sit it down and get it up, and the hands it can hold a thing in
    assert cast["roles"]["sit"] == "Sitting" and cast["roles"]["stand"] == "Standing" and cast["hands"] == ["left", "right"]
    holds = next(t for t in first["tools"] if t["name"] == "scene3d")["input_schema"]["properties"]["cast"]["items"]["properties"]["holds"]
    assert set(holds["properties"]) == {"thing", "hand", "colour"} and "ball, balloon, flower, flag, cup" in holds["properties"]["thing"]["description"]
    assert "To sit, an act with the model's sit clip" in first["system"][0]["text"] and "may hold one small thing" in first["system"][0]["text"]
    # Written again in place; a change is undone only while the shot is as that change left it
    again = write(slug, robot, sid, camera={"frame": "close", "on": ["Pip"]})
    assert again["asset"] == sid and again["done"] == "the edit: 3D shot “Pip waves” written again (1 s, with Pip)"
    assert pl.read_scene3d(p, sid)["shot"]["camera"]["frame"] == "close"
    assert "has changed since that change" in tool_error(slug, "undo", project="", change=change["id"])
    assert tool(slug, "undo", project="", change=again["change"])["editor_changed"] == slug
    assert pl.read_scene3d(p, sid)["shot"]["camera"]["frame"] == "wide"
    # The card's Undo takes a new scene out again, unsaved work in the Editor or not (its data is not in the document)
    r = client.post(f"/api/assistant/threads/{tid}/undo?project={slug}", headers=H,
                    json={"project": slug, "change": change["id"], "context": {"slug": slug, "editor_dirty": True}})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["editor_changed"] == slug and pl.read_scene3d(p, sid) is None and shown(client, slug)["scenes3d"] == {}
    assert "scenes3d" not in tool(slug, "editor_summary", project="")
    # With 3D scenes off, the Assistant has neither the tools nor the instructions
    monkeypatch.setenv("SCENES_3D", "")
    pl.configure()
    assert not {"scene3d", "look_at_scene3d"} & {d["name"] for d in pl.assist_definitions()}
    assert "3D scenes (Blender" not in pl.assistant.system_text()
    assert "Switch 3D scenes on in Settings" in refused(slug, robot)


def test_a_shot_that_cannot_be_built_is_refused_with_what_is_wrong_and_a_poor_one_is_warned_about(client, fakes, on, blender):
    slug, p = animation(client, "Shots refused")
    robot = character(client, slug)
    pip = {"name": "Pip", "model": robot, "at": ["centre", "front"]}
    for changes, why in (
            ({"cast": [dict(pip, model="nobody")]}, "cast.0.model: there is no 3D character 'nobody' here"),
            ({"acts": [{"who": "Pip", "at": 0, "clip": "Fly"}]}, "acts.0.clip: 'Fly' is not a clip of Pip's model (Dance, "),
            ({"acts": [{"who": "Pip", "at": 0, "feels": "Bored"}]}, "acts.0.feels: 'Bored' is not an expression of Pip's model (Angry, Surprised, Sad"),
            ({"acts": [{"who": "Pip", "at": 3, "clip": "Wave"}]}, "acts.0.at: 3 s is at or after the shot's end (1 s)"),
            ({"acts": [{"who": "Mo", "at": 0, "clip": "Wave"}]}, "acts.0.who: 'Mo' is not in the cast (Pip)"),
            ({"cast": [dict(pip, at=["middle", "front"])]}, 'a place is [across, depth], e.g. ["left", "front"]'),
            ({"cast": [pip, dict(pip, name="Mo")]}, "cast.1.at: Mo and Pip both start at centre front"),
            ({"cast": [pip, dict(pip, at=["left", "front"])]}, "cast.1.name: Pip is cast twice"),
            ({"stage": {"kit": "moon"}}, "stage.kit: Input should be 'park', 'beach', 'snow', 'room', 'plain', 'forest', 'desert', 'street', 'space', 'none', 'city', 'school', 'classroom', 'playground', 'space_station', 'farm' or 'bedroom'"),
            ({"cast": [dict(pip, holds={"thing": "sword", "hand": "right", "colour": ""})]},
             "cast.0.holds.thing: Input should be 'ball', 'balloon', 'flower', 'flag' or 'cup'"),
            ({"seconds": 45}, "seconds: Input should be less than or equal to 20"),
            ({"camera": {"frame": "wide", "on": [], "move": "follow"}}, "camera.move: follow needs the character to follow"),
            ({"asset": "0badc0de"}, "'0badc0de' is not a 3D scene of this edit"),
            ({"seconds": "long"}, "scene3d: seconds must be a number")):
        said = refused(slug, robot, **changes)
        assert why in said, said
    assert shown(client, slug)["scenes3d"] == {} and not list((p / "editor").glob("scenes3d/*.json")), "nothing is kept"
    # What the numbers show is answered in words, and the shot is kept: the judgement is Claude's
    out = write(slug, robot, cast=[dict(pip, holds={"thing": "flag", "hand": "", "colour": ""}), dict(pip, name="Mo", at=["centre", "back"])],
                camera={"frame": "wide", "on": ["Pip", "Mo"]})
    assert out["state"] == "data" and any(w.startswith("Mo is mostly hidden behind Pip at the start") for w in out["warnings"])
    kept = pl.read_scene3d(p, out["asset"])["shot"]["cast"]
    assert kept[1]["name"] == "Mo" and kept[0]["holds"] == {"thing": "flag", "hand": "right"} and "holds" not in kept[1]


def test_the_look_sends_claude_rough_frames_of_the_shot_and_draws_them_once(client, fakes, on, blender, monkeypatch):
    slug, p, _robot, sid = scene(client, "A shot looked at", seconds=2)
    fake = claude_answers(monkeypatch,
                          FakeResponse(use("look_at_scene3d", "tu1", project="", asset=sid, seconds=[]), stop="tool_use"),
                          FakeResponse(say("Pip is in the frame throughout.")))
    tid = new_thread(client, slug)
    view = ask(client, tid, "How does the shot look?", slug)
    data, captions, images = blocks_of(fake.requests[1]["messages"][-1]["content"][0]["content"])
    assert data["frames"] == [0.0, 0.97, 1.97] and data["asset"] == sid and data["warnings"] == []
    assert data["characters"][0]["name"] == "Pip"
    assert captions == [f"Pip waves at {t:g} s of 2 s (a rough draft frame)" for t in (0, 0.97, 1.97)]
    sizes = [Image.open(io.BytesIO(base64.b64decode(b["source"]["data"]))).size for b in images]
    assert sizes == [(400, 225)] * 3 and blender.runs == [3], "three small frames, drawn by one run of Blender"
    assert next(i for i in view["items"] if i["type"] == "tool")["says"] == "Looking at the 3D shot"
    assert sid not in pl.load_document(p)["assets"] and shown(client, slug)["scenes3d"][sid]["state"] == "data"
    # Asked again, nothing is drawn again; another moment is one more frame
    out, bad = pl.run_tool(wu.ASSISTANT_HOST, slug, "look_at_scene3d", {"project": "", "asset": sid, "seconds": []})
    assert not bad and blender.runs == [3]
    out, bad = pl.run_tool(wu.ASSISTANT_HOST, slug, "look_at_scene3d", {"project": "", "asset": sid, "seconds": [0.5]})
    assert not bad and blender.runs == [3, 1] and blocks_of(out)[1] == ["Pip waves at 0.5 s of 2 s (a rough draft frame)"]
    # What it refuses, a Blender that is not there, and Settings switching the look off
    for args, why in (({"asset": sid, "seconds": [0, 0.5, 1, 1.5]}, "One look shows up to 3 moments of a 3D scene"),
                      ({"asset": sid, "seconds": [-1]}, "seconds are times in the shot, from 0"),
                      ({"asset": "0badc0de", "seconds": []}, "That is not a 3D scene of this edit")):
        assert why in tool_error(slug, "look_at_scene3d", project="", **args)

    def broken(*args, **kwargs):
        raise RuntimeError("Blender ended with an error: out of memory")

    monkeypatch.setattr(pl, "run_blender", broken)
    assert "Blender ended with an error" in tool_error(slug, "look_at_scene3d", project="", asset=sid, seconds=[1])
    monkeypatch.setattr("videogen.config.ASSISTANT_LOOK", False)
    assert "does not allow pictures" in tool_error(slug, "look_at_scene3d", project="", asset=sid, seconds=[])
    monkeypatch.setattr("videogen.config.ASSISTANT_LOOK", True)
    monkeypatch.setenv("BLENDER_PATH", str(p / "no-blender-here"))
    pl.configure()
    assert "A 3D shot cannot be drawn yet:" in tool_error(slug, "look_at_scene3d", project="", asset=sid, seconds=[])
    assert "cannot_render_yet" in write(slug, _robot, sid), "a shot is still written"


@needs_ffmpeg
def test_a_short_render_starts_at_once_a_long_one_waits_on_its_card_and_the_clip_is_placed(client, fakes, on, quick, blender,
                                                                                         monkeypatch):
    slug, p, _robot, sid = scene(client, "Renders by the Assistant")
    monkeypatch.setattr(pl, "all_costs", lambda: pl.load_costs(p))   # (this video's recorded renders only)
    fake = claude_answers(monkeypatch, render("tu1", sid, quality="draft", place_at=4), FakeResponse(say("The draft is at 4 s.")),
                          render("tu2", sid, place_at=9), FakeResponse(say("Not now, then.")),
                          render("tu3", sid, place_at=9), FakeResponse(say("The final is in.")))
    tid = new_thread(client, slug)
    # Short (under the creator's limit): it starts at once, and its clip goes on Background, as long as the shot
    r = client.post(f"/api/assistant/threads/{tid}/messages?project={slug}", headers=H,
                    json={"text": "Render a draft and put it at 4 s", "context": {}})
    turn = r.get_json()["job"]["id"]
    wait(client, turn)
    result = result_of(fake, 1)
    assert result["status"] == "done" and result["label"] == "Render the 3D scene “Pip waves” as a draft"
    assert result["placed"] == "“Pip waves” placed at 4.0 s on Background" and result["editor_changed"] == slug
    assert result["estimated"] == "under a minute" and "confirmed" not in result
    [clip] = [c for c in pl.load_document(p)["clips"] if c.get("asset") == sid]
    assert (clip["track"], clip["start"], clip["len"], clip["name"]) == ("bg", 120, 30, "Pip waves")
    waited = [line for line in client.get(f"/api/jobs/{turn}?since=0").get_json()["lines"] if "Waiting for: Render the 3D scene" in line]
    assert 1 <= len(waited) <= 2, "the render's 30 frames are not 30 lines of the turn"
    view = client.get(f"/api/assistant/threads/{tid}?project={slug}").get_json()
    item = next(i for i in view["items"] if i["type"] == "tool")
    assert "card" not in item and item["job"]["status"] == "done" and item["says"] == "Render a 3D scene"
    assert tool(slug, "editor_summary", project="")["scenes3d"][0].items() >= {
        "state": "rendered", "quality": "draft", "on_timeline": True}.items()
    # Long (here: any render, the limit being 0): a card says its time, and nothing starts before Confirm
    monkeypatch.setattr(pl, "SCENE3D_CARD_MINUTES", 0)
    renders = lambda: [j for j in wu.all_jobs() if j.project == slug and j.action == "editor_scene3d"]   # noqa: E731
    card = card_of(ask(client, tid, "Now the final", slug))
    assert card["title"] == "Render a 3D scene" and card["estimate"]["items"] == [] and not card["estimate"]["usd"]
    assert card["then"] == ("This computer: render 30 frames of “Pip waves” with Blender at 1920×1080, under a minute "
                            "(free). Then placed on Background at 9 s")
    out = decide(client, tid, card["id"], "decline", slug)
    assert out["started"] is None and len(renders()) == 1 and card_of(out["view"])["status"] == "declined"
    declined = fake.requests[3]["messages"][-1]["content"][0]
    assert declined["is_error"] and declined["content"].startswith("Declined (the creator chose Not now)")
    assert pl.load_document(p)["assets"][sid]["width"] == 640, "still the draft"
    card = card_of(ask(client, tid, "Go ahead after all", slug))
    out = decide(client, tid, card["id"], "confirm", slug)
    result = result_of(fake, 5)
    assert result["confirmed"] is True and result["status"] == "done" and result["editor_changed"] == slug
    assert result["placed"] == "“Pip waves” is on the timeline already: its clip there shows this render"
    doc = pl.load_document(p)
    assert doc["assets"][sid]["width"] == 1920 and [c["start"] for c in doc["clips"] if c.get("asset") == sid] == [120]
    assert len(renders()) == 2 and blender.runs == [30, 30]
    # A shot that did not change is not rendered again: its estimate says so, and place_at only fits a render
    assert write(slug, _robot, sid)["render_takes"]["final"] == "nothing: it is rendered already"
    for options, why in (({"asset": sid, "place_at": -1}, "place_at is the time in seconds"),
                         ({"asset": sid, "place_at": 2, "place_len": 3}, "A 3D scene's render takes place_at only"),
                         ({"asset": "0badc0de"}, "That is not a 3D scene of this edit"),
                         ({"asset": sid, "quality": "best"}, "A 3D scene is rendered as final or as draft")):
        assert why in tool_error(slug, "run_action", project="", action="editor_scene3d", scene=0, options=options)


@needs_ffmpeg
def test_a_render_the_creator_stops_is_told_to_the_turn_with_what_is_kept(client, fakes, on, quick, blender, monkeypatch):
    slug, p, _robot, sid = scene(client, "A render stopped under the Assistant")
    fake = claude_answers(monkeypatch, render("tu1", sid, quality="draft", place_at=0),
                          FakeResponse(say("You stopped it; its frames are kept.")))
    tid = new_thread(client, slug)
    blender.held(10)
    r = client.post(f"/api/assistant/threads/{tid}/messages?project={slug}", headers=H,
                    json={"text": "Render the draft", "context": {}})
    assert blender.waiting.wait(20), "the render started"
    [running] = [j for j in wu.all_jobs() if j.project == slug and j.action == "editor_scene3d"]
    listed = next(j for j in client.get("/api/jobs?active=1").get_json() if j["id"] == running.id)
    assert listed["stops"] is True and listed["asset"] == sid, "the Editor's page follows a render it did not start"
    assert client.post(f"/api/jobs/{running.id}/stop", headers=H).status_code == 200
    wait(client, r.get_json()["job"]["id"])
    result = result_of(fake, 1)
    assert result["status"] == "stopped" and "the frames it finished are kept" in result["note"]
    assert "placed" not in result and "editor_changed" not in result
    assert sid not in pl.load_document(p)["assets"] and not [c for c in pl.load_document(p)["clips"] if c.get("asset") == sid]


def test_a_library_3d_character_is_cast_by_its_library_id_and_copied_in_once(client, fakes, on, blender):
    slug, _p = animation(client, "Robo's home")
    robot = character(client, slug)
    r = client.post("/api/library", json={"project": slug, "asset": robot, "name": "Robo"}, headers=H)
    assert r.status_code == 200, r.get_json()
    item = r.get_json()["item"]
    listed = next(i for i in tool(None, "library_items")["items"] if i["id"] == item["id"])
    assert listed["kind"] == "model" and "Wave" in listed["clips"] and listed["expressions"] == ["Angry", "Surprised", "Sad"]
    second, q = animation(client, "Robo visits")
    out = write(second, item["id"])
    [copy] = [aid for aid, a in pl.load_document(q)["assets"].items() if a["kind"] == "model"]
    assert out["added_to_the_edit"] == [f"Robo (3D character {copy}, from the library)"]
    assert pl.read_scene3d(q, out["asset"])["shot"]["cast"][0]["model"] == copy
    again = write(second, item["id"], name="Robo again")
    assert "added_to_the_edit" not in again and pl.read_scene3d(q, again["asset"])["shot"]["cast"][0]["model"] == copy
    assert [a["kind"] for a in pl.load_document(q)["assets"].values()].count("model") == 1, "one copy, found again"
