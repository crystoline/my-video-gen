"""Storyboards with 3D beats (TASK-120, docs/SCENES_3D_PLAN.md): a beat's shot written beside the layout as one
change with one Undo, its set shared by key, its lines said by its cast, its render after its lines in the plan and
placed at its beat, and a 3D beat refused while 3D scenes are off. Blender is the stand-in of test_scene3d_edit,
Claude is FakeAnthropic and the voice is faked."""
from __future__ import annotations

import json

import pipeline as pl
import webui as wu
from helpers import H, FakeResponse, needs_ffmpeg, say, use, wait
from test_assistant import ask, card_of, claude_answers, decide, new_thread, on, quick, tool, tool_error   # noqa: F401 (on and quick are fixtures)
from test_editor import rgba_png, upload
from test_editor_ui import animation
from test_scene3d_edit import blender, character, estimate, shown   # noqa: F401 (blender is a fixture)

PARK = {"park": {"kit": "park", "seed": 3}}


def member(name: str, model: str, across: str = "centre", depth: str = "front") -> dict:
    return {"name": name, "model": model, "at": [across, depth]}


def beat(seconds: float, cast: list, acts: list | None = None, lines: list | None = None, **more) -> dict:
    """A 3D beat in the park: its cast, what they do and what they say."""
    return dict({"seconds": seconds, "lines": lines or [],
                 "scene3d": {"stage": "park", "cast": cast, "camera": {"frame": "wide", "on": [m["name"] for m in cast]},
                             "acts": acts or []}}, **more)


def lay_out(slug, beats: list, **more) -> dict:
    return tool(slug, "storyboard", project="", beats=beats, stages=PARK, **more)


def test_a_storyboard_of_2d_and_3d_beats_is_one_change_and_its_undo_takes_the_shots_out(client, fakes, on, blender, monkeypatch):
    slug, p = animation(client, "A cartoon in 3D")
    robot = character(client, slug)
    sky = upload(client, slug, rgba_png(), "sky.png", name="Sky").get_json()["asset"]
    rev = pl.load_document(p)["rev"]
    pip = member("Pip", robot, "off_left")
    # What cannot be laid out is refused with what is wrong, and nothing is kept: no scene, no revision
    for bad, why in (
            ({"seconds": 2, "scene3d": {"stage": "beach", "cast": [pip]}}, "Beat 1's scene3d: there is no set 'beach' in stages (park)"),
            (beat(2, [pip], background={"asset": sky}), "Beat 1 is a 3D beat, and its shot is its whole picture: leave out background"),
            (beat(2, [pip], transition="fade", camera="push_in"), "leave out transition, camera (the camera is scene3d.camera"),
            (beat(2, [pip], [{"who": "Pip", "at": 0, "clip": "Fly"}]), "Beat 1: The 3D shot was not saved: acts.0.clip: 'Fly' is not a clip of Pip's model"),
            (beat(25, [pip]), "Beat 1: The 3D shot was not saved: seconds: Input should be less than or equal to 20"),
            ({"seconds": 2, "scene3d": {"cast": [pip], "seconds": 4}}, "Beat 1's scene3d is an object with name, stage, cast, camera, acts, look"),
            (beat(2, [dict(pip, model=sky)]), "cast.0.model: there is no 3D character"),
            (beat(2, [pip], lines=[{"speaker": "Mo", "text": "Hello"}]), "Beat 1's line 1: no character is called 'Mo' (speakers: pip, robot")):
        said = tool_error(slug, "storyboard", project="", beats=[bad], stages=PARK)
        assert why in said, said
    assert "stages holds the sets of 3D beats by key" in tool_error(slug, "storyboard", project="", beats=[beat(2, [pip])], stages={"park": "green"})
    assert shown(client, slug)["scenes3d"] == {} and pl.load_document(p)["rev"] == rev, "nothing is kept"
    # A 2D beat, then two shots of one park: Pip walks in and speaks, then stands somewhere else
    out = lay_out(slug, [
        {"seconds": 2, "title": "Hello", "background": {"asset": sky}, "narration": "Once upon a time."},
        beat(2, [pip], [{"who": "Pip", "at": 0, "to": ["left", "front"]}], [{"speaker": "Pip", "text": "Hello, park!"}], title="Pip arrives"),
        beat(1, [member("Pip", robot, "right")])])
    two, three = out["beats"][1]["scene3d"], out["beats"][2]["scene3d"]
    assert out["beats"] == [{"beat": 1, "start": 0.0, "end": 2.0}, {"beat": 2, "start": 2.0, "end": 4.0, "scene3d": two},
                            {"beat": 3, "start": 4.0, "end": 5.0, "scene3d": three}]
    assert out["done"] == "the edit: 3 beat(s) laid out from 0.0 to 5.0 s (3 clips, 2 3D shots written)"
    kept = pl.read_scene3d(p, two)["shot"]
    assert (kept["name"], kept["seconds"], kept["cast"][0]["model"]) == ("Pip arrives", 2.0, robot)
    assert kept["stage"] == pl.read_scene3d(p, three)["shot"]["stage"] == {"kit": "park", "seed": 3, "items": []}, "one set"
    assert pl.read_scene3d(p, three)["shot"]["name"] == "Beat 3"
    doc = pl.load_document(p)
    assert sorted((c["track"], c["start"], c["len"]) for c in doc["clips"]) == [("bg", 0, 60), ("title", 0, 60), ("title", 60, 60)]
    assert two not in doc["assets"] and three not in doc["assets"], "a shot is on the timeline once it is rendered"
    # What is to make, in order: a beat's lines, then its render, each placed at its beat
    steps = [(s["action"], s["options"].get("name") or s["options"].get("asset"), s["options"]["place_at"]) for s in out["to_make"]]
    assert steps == [("editor_narrate", "Beat 1", 0.0), ("editor_narrate", "Beat 2 · Pip", 2.0), ("editor_scene3d", two, 2.0),
                     ("editor_scene3d", three, 4.0)]
    assert out["to_make"][1]["options"]["speaker"] == robot and out["to_make"][2]["options"]["quality"] == "final"
    assert set(out["voices"]) == {"narrator", "Robot"}, "Pip reads in its 3D character's voice"
    takes = sum(estimate(client, slug, sid).get_json()["seconds"] for sid in (two, three))
    assert out["renders"] == f"2 3D shots to render, {pl.minutes_text(takes)} on this computer in all (free): say so before the plan"
    assert out["next"].startswith("Look at each 3D shot first (look_at_scene3d with its beat's scene3d id)")
    assert f'storyboard "{out["change"]}" (and steps [])' in out["next"]
    jump = "Pip ends beat 2 at left front and starts beat 3 at right front on the same set, so it jumps: start it where it stood"
    assert [w for w in out["warnings"] if "jumps" in w] == [jump + ", or walk it there in beat 2."]
    assert sorted(s["name"] for s in tool(slug, "editor_summary", project="")["scenes3d"]) == ["Beat 3", "Pip arrives"]
    # One Undo: the layout and both shots
    assert tool(slug, "undo", project="", change=out["change"])["editor_changed"] == slug
    assert pl.load_document(p)["clips"] == [] and shown(client, slug)["scenes3d"] == {}
    assert pl.read_scene3d(p, two) is None and pl.read_scene3d(p, three) is None
    # Set apart, or after a 2D beat, a character is where the shot says: nothing to warn about
    apart = lay_out(slug, [beat(1, [member("Pip", robot, "left")]), {"seconds": 1}, beat(1, [member("Pip", robot, "right")])])
    assert not [w for w in apart.get("warnings", []) if "jumps" in w]
    # With 3D scenes off, a 3D beat is refused with the reason, and the storyboard does not offer one
    offered = lambda: next(d for d in pl.assist_definitions() if d["name"] == "storyboard")["input_schema"]   # noqa: E731
    assert "stages" in offered()["properties"] and "scene3d" in offered()["properties"]["beats"]["items"]["properties"]
    assert "A cartoon in 3D is a storyboard whose beats are 3D shots" in pl.assistant.system_text()
    monkeypatch.setenv("SCENES_3D", "")
    pl.configure()
    said = tool_error(slug, "storyboard", project="", beats=[{"seconds": 1}, beat(1, [pip])], stages=PARK)
    assert "Beat 2 is a 3D beat, and 3D scenes are switched off: the creator switches them on in Settings → 3D scenes" in said
    assert "stages" not in offered()["properties"] and "stages" not in offered()["required"]
    assert "scene3d" not in offered()["properties"]["beats"]["items"]["properties"]
    assert lay_out(slug, [{"seconds": 1, "title": "Still 2D"}])["done"].endswith("(1 clips)"), "a 2D storyboard as before"


@needs_ffmpeg
def test_a_3d_storyboards_plan_voices_a_beats_lines_then_renders_its_shot_and_places_each(client, fakes, on, quick, blender,
                                                                                         monkeypatch):
    slug, p = animation(client, "A cartoon planned")
    robot = character(client, slug)
    out = lay_out(slug, [beat(1, [member("Pip", robot)], [{"who": "Pip", "at": 0, "clip": "Wave"}],
                              [{"speaker": "Pip", "text": "Hi!"}], title="Pip waves"),
                         beat(1, [member("Pip", robot)])])
    one, two = (b["scene3d"] for b in out["beats"])
    fake = claude_answers(monkeypatch,
                          FakeResponse(use("plan", "tu1", project="", title="The cartoon", steps=[], storyboard=out["change"],
                                           part=0), stop="tool_use"),
                          FakeResponse(say("Both shots are on the timeline.")))
    tid = new_thread(client, slug)
    card = card_of(ask(client, tid, "Make it", slug))
    steps = card["steps"]
    assert steps[0]["title"].startswith("Narrate “Beat 1 · Pip” in ")
    assert [s["title"] for s in steps[1:]] == ["Render the 3D shot “Pip waves”", "Render the 3D shot “Beat 2”"]
    assert [s["then"] for s in steps] == ["Then placed on Narration at 0 s, with its captions",
                                          "Then placed on Background at 0 s", "Then placed on Background at 1 s"]
    assert steps[1]["estimate"] == {"items": [], "usd": 0, "elevenlabs_chars": 0, "seconds": steps[1]["estimate"]["seconds"],
                                    "time": "under a minute of rendering (free)"}
    assert card["estimate"]["render"] == pl.minutes_text(sum(s["estimate"]["seconds"] for s in steps[1:]))
    assert steps[1]["data"] == {"action": "editor_scene3d", "asset": one, "quality": "final", "at": 0.0}, \
        "the job's own request, with where its clip will go (its lines are read there)"
    assert blender.runs == [], "nothing is rendered before Confirm"
    decide(client, tid, card["id"], "confirm", slug)
    result = json.loads(fake.requests[1]["messages"][-1]["content"][0]["content"])
    assert [s["status"] for s in result["steps"]] == ["done"] * 3 and result["editor_changed"] == slug
    assert [s["placed"] for s in result["steps"][1:]] == [
        "“Pip waves” placed at 0.0 s on Background",
        "“Beat 2” placed at 1.0 s on Background; “Pip waves” before it, which lasted until its last line, now ends there"]
    doc = pl.load_document(p)
    assert sorted((c["asset"], c["start"], c["len"]) for c in doc["clips"] if c["track"] == "bg") == sorted([(one, 0, 30), (two, 30, 30)])
    [line] = [c for c in doc["clips"] if c["track"] == "nar"]
    assert line["start"] == 0 and doc["assets"][line["asset"]]["speaker"] == robot
    longer = pl.load_document(p)["assets"][one]["frames"]
    assert blender.runs == [longer, 30] and longer > 30, "each shot rendered once, after its line, which the first lasts for"
    assert blender.plans[0]["cast"][0]["says"].strip("c"), "and Pip nods at its line"
    assert [s["state"] for s in tool(slug, "editor_summary", project="")["scenes3d"]] == ["rendered", "rendered"]
    # Rendered already: the plan's step says so, and its time is nothing
    fake = claude_answers(monkeypatch, FakeResponse(use("plan", "tu2", project="", title="Again", storyboard="", part=0, steps=[
        {"action": "editor_scene3d", "scene": 0, "options": {"asset": one}}]), stop="tool_use"), FakeResponse(say("Nothing to do.")))
    card = card_of(ask(client, tid, "Render the first again", slug))
    assert card["steps"][0]["estimate"]["time"] == "rendered already (free)" and "render" not in card["estimate"]
    decide(client, tid, card["id"], "decline", slug)


@needs_ffmpeg
def test_a_render_the_creator_stops_ends_its_plan_and_says_who_stopped_it(client, fakes, on, quick, blender, monkeypatch):
    slug, p = animation(client, "A plan stopped")
    robot = character(client, slug)
    out = lay_out(slug, [beat(1, [member("Pip", robot)]), beat(1, [member("Pip", robot)], title="Later")])
    fake = claude_answers(monkeypatch,
                          FakeResponse(use("plan", "tu1", project="", title="Two shots", steps=[], storyboard=out["change"],
                                           part=0), stop="tool_use"),
                          FakeResponse(say("You stopped the first shot.")))
    tid = new_thread(client, slug)
    card = card_of(ask(client, tid, "Render them", slug))
    blender.held(10)
    r = client.post(f"/api/assistant/threads/{tid}/cards/{card['id']}?project={slug}", headers=H,
                    json={"decision": "confirm", "context": {}})
    assert r.status_code == 200, r.get_json()
    assert blender.waiting.wait(20), "the first render started"
    [running] = [j for j in wu.all_jobs() if j.project == slug and j.action == "editor_scene3d"]
    assert client.post(f"/api/jobs/{running.id}/stop", headers=H).status_code == 200
    wait(client, r.get_json()["job"]["id"])
    result = json.loads(fake.requests[1]["messages"][-1]["content"][0]["content"])
    assert [s["status"] for s in result["steps"]] == ["stopped", "not run"]
    assert result["stopped"].startswith("The creator stopped step 1 (Render the 3D shot “Beat 1”), so the steps after it did not run")
    assert "editor_changed" not in result and not [c for c in pl.load_document(p)["clips"] if c["track"] == "bg"]


def test_a_library_3d_character_is_cast_by_its_library_id_once_and_two_names_on_it_share_its_voice(client, fakes, on, blender):
    home, _ = animation(client, "Where Robo lives")
    r = client.post("/api/library", json={"project": home, "asset": character(client, home), "name": "Robo"}, headers=H)
    assert r.status_code == 200, r.get_json()
    robo = r.get_json()["item"]["id"]
    slug, p = animation(client, "Robo visits twice")
    models = lambda: [aid for aid, a in pl.load_document(p)["assets"].items() if a["kind"] == "model"]   # noqa: E731
    # A 3D character is cast in a shot, never placed as a picture; a refused storyboard copies nothing in
    said = tool_error(slug, "storyboard", project="", beats=[{"seconds": 1, "characters": [{"library": robo}]}])
    assert "a 3D character is cast in a beat's scene3d" in said
    said = tool_error(slug, "storyboard", project="", stages=PARK,
                      beats=[beat(1, [member("Pip", robo)], [{"who": "Pip", "at": 0, "clip": "Fly"}])])
    assert "'Fly' is not a clip of Pip's model (Dance, " in said and models() == []
    pair = [member("Pip", robo, "left"), member("Mo", robo, "right")]
    out = lay_out(slug, [beat(2, pair, lines=[{"speaker": "Pip", "text": "Hi, Mo."}, {"speaker": "Mo", "text": "Hi, Pip."}])])
    [copy] = models()
    assert [m["model"] for m in pl.read_scene3d(p, out["beats"][0]["scene3d"])["shot"]["cast"]] == [copy, copy]
    lines = [s["options"] for s in out["to_make"] if s["action"] == "editor_narrate"]
    assert [(o["name"], o["speaker"]) for o in lines] == [("Beat 1 · Pip", copy), ("Beat 1 · Mo", copy)]
    assert any(w.startswith("Pip and Mo are one 3D character (Robo), which has one voice, so they sound alike.") for w in out["warnings"])
    assert "1 from the library" in out["done"]
    again = lay_out(slug, [beat(1, [member("Pip", robo)])])
    assert models() == [copy] and "from the library" not in again["done"], "the copy is found again"
    assert pl.read_scene3d(p, again["beats"][0]["scene3d"])["shot"]["cast"][0]["model"] == copy
