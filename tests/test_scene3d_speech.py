"""Speech in a 3D shot (TASK-121, docs/SCENES_3D_PLAN.md D7 and D8): the lines its cast says are read from the
timeline when a render starts, and their letters reach the builder frame by frame; another character's line moves
no mouth; a shot lasts until its last line is said; a line voiced again makes its scene stale, and no other; a
mouth as the model allows. Blender is the stand-in of test_scene3d_edit (it keeps what it was given), the voice
is faked; one test builds a nod with the real Blender."""
from __future__ import annotations

import json
import re

import pytest

import pipeline as pl
from helpers import H, REAL_BLENDER, needs_blender, needs_ffmpeg, run_job
from test_assistant import on, tool   # noqa: F401 (on is a fixture)
from test_character_voices import line_id
from test_editor_ui import animation
from test_scene3d import ROBOT, use_blender
from test_scene3d_edit import blender, character, shown   # noqa: F401 (blender is a fixture)


def cast(*members) -> list:
    return [{"name": name, "model": model, "at": [across, "front"]} for name, model, across in members]


def written(p, cast_: list, seconds: float = 2, **more) -> str:
    sid, _plan = pl.save_scene3d(p, dict({"name": "A talk", "stage": {"kit": "park"}, "cast": cast_, "seconds": seconds,
                                          "camera": {"frame": "wide", "on": []}, "acts": []}, **more))
    return sid


def voiced(client, slug, p, speaker, text: str, name: str) -> str:
    """A line voiced in the Editor (the faked voice gives its word timings): the narration's asset id."""
    j = run_job(client, slug=slug, action="editor_narrate", text=text, name=name, **({"speaker": speaker} if speaker else {}))
    return line_id(pl.load_document(p), j["id"])


def put(client, slug, p, *clips) -> dict:
    """Clips put on the timeline as (id, track, asset, start, len)."""
    doc = pl.load_document(p)
    doc["clips"] += [{"id": cid, "track": track, "asset": aid, "start": start, "len": n} for cid, track, aid, start, n in clips]
    r = client.put(f"/api/projects/{slug}/editor", json={"doc": doc, "rev": doc["rev"]}, headers=H)
    assert r.status_code == 200, r.get_json()
    return r.get_json()["doc"]


def test_a_mouth_as_the_model_allows_from_its_letters():
    robot = ROBOT["robot"]
    letters = "c" * 30 + "sooorrssccssoo" + "c" * 46   # (two short words, a breath between them)
    assert pl.speaking(letters, 30) == [(31, 45)] and pl.speaking("c" * 20, 30) == []
    assert pl.speaking("o" + "c" * 20 + "o", 30) == [(1, 2), (22, 23)], "a real silence ends a line"
    # The sample robot has no mouth: its head nods while it speaks, and is still again after
    assert pl.mouth_way(robot) == "nod" and robot["mouth"] == {"open": "", "round": ""}
    assert pl.mouth_keys(robot, letters, 30) == ([], {"name": "Head", "keys": [[31, 0.0], [35, 7.0], [39, 0.0], [43, 7.0], [49, 0.0]]})
    assert pl.mouth_keys(robot, "c" * 90, 30) == ([], None)
    # A jaw opens by each letter; shape keys open and round; a talk clip plays where the character would stand about
    jawed = dict(robot, jaw="Jaw")
    assert pl.mouth_way(jawed) == "jaw"
    assert pl.mouth_keys(jawed, letters, 30)[1]["keys"][:4] == [[30, 0.0], [31, 4.9], [32, 14.0], [33, 14.0]]
    named = pl.model_details({"clips": [], "expressions": ["Angry", "Mouth_Open", "viseme_O"], "box": None}, "m.glb")
    assert named["mouth"] == {"open": "Mouth_Open", "round": "viseme_O"} and pl.mouth_way(dict(named, roles={"talk": ""})) == "keys"
    keys, bone = pl.mouth_keys(dict(robot, mouth=named["mouth"]), letters, 30)
    assert bone is None and keys[:3] == [[30, "Mouth_Open", 0.0], [31, "Mouth_Open", 0.35], [32, "Mouth_Open", 1.0]]
    assert [30, "viseme_O", 0.0] in keys and [35, "viseme_O", 1.0] in keys
    talker = {"robot": dict(robot, head="", roles=dict(robot["roles"], talk="Yes"))}
    assert pl.mouth_way(talker["robot"]) == "clip" and pl.mouth_way(dict(robot, head="")) == ""
    shot = pl.clean_shot({"cast": cast(("Mo", "robot", "right")), "seconds": 3, "acts": [{"who": "Mo", "at": 1.2, "clip": "Wave"}]}, talker)
    plan = pl.plan_shot(shot, talker, (640, 360), says={"Mo": letters})
    assert plan["cast"][0]["strips"] == [{"clip": "Idle", "start": 1, "end": 31}, {"clip": "Yes", "start": 31, "end": 37, "ease": 3},
                                         {"clip": "Wave", "start": 37, "end": 91, "once": True, "ease": 3}], \
        "it talks until its act's clip, which is not cut into (each eases into the next, TASK-122)"
    assert plan["cast"][0]["bone"] is None and plan["cast"][0]["says"] == letters
    quiet = pl.plan_shot(shot, talker, (640, 360))
    assert [s["clip"] for s in quiet["cast"][0]["strips"]] == ["Idle", "Wave"] and quiet["cast"][0]["says"] == ""


@needs_ffmpeg
def test_a_casts_lines_reach_the_builder_frame_by_frame_lengthen_the_shot_and_make_only_it_stale(client, fakes, on, blender):
    slug, p = animation(client, "A talk in 3D")
    robot, other = character(client, slug), character(client, slug)
    talk = written(p, cast(("Pip", robot, "left"), ("Mo", robot, "right"), ("Zed", other, "far_right")))
    silent = written(p, cast(("Pip", robot, "centre")), name="Nobody speaks")
    pips = voiced(client, slug, p, robot, "Hello there, Mo!", "Beat 1 · Pip")
    mos = voiced(client, slug, p, robot, "Hello, Pip.", "Beat 1 · Mo")
    narrators = voiced(client, slug, p, None, "They met in the park.", "Beat 1")
    doc = pl.load_document(p)
    n = {aid: doc["assets"][aid]["frames"] for aid in (pips, mos, narrators)}
    track = {aid: pl.mouth_track(p, doc["assets"][aid]) for aid in (pips, mos, narrators)}
    assert all(set(t) - {"c"} for t in track.values()), "the faked voice gives each line its letters"
    # The lines on the timeline from 3 s: Pip's, then Mo's, the narrator's under both. The scenes are not on it yet
    at, gap = 90, 6
    doc = put(client, slug, p, ("n1", "nar", pips, at + 10, n[pips]), ("n2", "nar", mos, at + 10 + n[pips] + gap, n[mos]),
              ("n3", "nar", narrators, at, n[narrators]))
    shot = pl.read_scene3d(p, talk)["shot"]
    assert pl.scene_lines(p, doc, talk, shot) == {"says": {}, "seconds": 2.0, "lines": ""}, "nowhere yet: no lines"
    said = pl.scene_lines(p, doc, talk, shot, at=3.0)
    # Each speaks its own line and no other's (two cast from one 3D character are told apart by the line's name),
    # Zed says nothing, and the narrator's line moves no mouth
    ends = 10 + n[pips] + gap + n[mos]
    assert said["seconds"] == round(ends / 30 + 0.5, 2) > 2.0, "the shot lasts until half a second after its last line"
    frames = pl.frame_at(said["seconds"], 30) - 1
    assert set(said["says"]) == {"Pip", "Mo"}
    assert said["says"]["Pip"] == ("c" * 10 + track[pips]).ljust(frames, "c")[:frames]
    assert said["says"]["Mo"] == ("c" * (10 + n[pips] + gap) + track[mos]).ljust(frames, "c")[:frames]
    assert len(said["lines"]) == 16
    # Rendered where its clip will go: what the builder is given, frame by frame
    run_job(client, slug, action="editor_scene3d", asset=talk, quality="draft", at=3.0)
    built = {m["name"]: m for m in blender.plans[-1]["cast"]}
    assert blender.plans[-1]["frames"] == frames == blender.runs[-1]
    assert built["Pip"]["says"] == said["says"]["Pip"] and built["Mo"]["says"] == said["says"]["Mo"] and built["Zed"]["says"] == ""
    assert built["Pip"]["bone"]["name"] == "Head" and built["Zed"]["bone"] is None
    first_nod = built["Pip"]["bone"]["keys"][0][0]
    assert first_nod == 1 + 10 + track[pips].index(next(ch for ch in track[pips] if ch != "c")), "Pip nods from its first sound"
    assert built["Mo"]["bone"]["keys"][0][0] > first_nod + n[pips] - len(track[pips].rstrip("c")) + gap, "Mo, after Pip"
    asset = pl.load_document(p)["assets"][talk]
    assert asset["frames"] == frames
    # Placed there, the scene is as rendered; the one nobody speaks in is rendered and placed after it
    doc = put(client, slug, p, ("s1", "bg", talk, at, frames))
    run_job(client, slug, action="editor_scene3d", asset=silent, quality="draft", at=20.0)
    doc = put(client, slug, p, ("s2", "bg", silent, 600, 60))
    states = lambda: {sid: (s["state"], s["why"]) for sid, s in shown(client, slug)["scenes3d"].items()}   # noqa: E731
    assert states() == {talk: ("rendered", ""), silent: ("rendered", "")}
    assert tool(slug, "health_check", project="") == "A talk in 3D: the checks found nothing to fix."
    # Mo's line voiced again: the scene it is said in is stale and says why, and no other
    again = voiced(client, slug, p, robot, "Good morning, Pip. How do you do?", "Beat 1 · Mo")
    doc = pl.load_document(p)
    line = next(c for c in doc["clips"] if c["id"] == "n2")
    line.update(asset=again, len=doc["assets"][again]["frames"])
    assert client.put(f"/api/projects/{slug}/editor", json={"doc": doc, "rev": doc["rev"]}, headers=H).status_code == 200
    why = "its characters' lines were voiced, moved or changed after it was rendered"
    assert states() == {talk: ("stale", why), silent: ("rendered", "")}
    summary = tool(slug, "editor_summary", project="")
    assert next(s for s in summary["scenes3d"] if s["id"] == talk)["why"] == why
    assert {c["speaks"] for c in summary["characters"]} == {"it has no mouth, so it nods while it speaks"}
    [finding] = tool(slug, "health_check", project="")["findings"]
    assert finding["code"] == "scene3d_stale" and finding["text"] == f"The 3D scene “A talk” in the edit is out of date: {why}."
    assert finding["fixes"] == [{"tool": "run_action", "label": "Render “A talk” again (free; it takes time, which its card or outcome says)",
                                 "args": {"project": slug, "action": "editor_scene3d", "options": {"asset": talk, "quality": "draft"}}}]
    # Rendered again in place: longer now, its clip grown with it, and up to date
    run_job(client, slug, action="editor_scene3d", asset=talk, quality="draft")
    doc = pl.load_document(p)
    longer = doc["assets"][talk]["frames"]
    assert longer > frames and next(c for c in doc["clips"] if c["id"] == "s1")["len"] == longer
    assert states() == {talk: ("rendered", ""), silent: ("rendered", "")}
    # A shot placed inside the time the talk asks for is laid over it: only a tail its lines gave a shot is cut
    over = written(p, cast(("Pip", robot, "centre")), 1, name="Over it")
    out = tool(slug, "run_action", project="", action="editor_scene3d", scene=0,
               options={"asset": over, "quality": "draft", "place_at": 4.0})
    assert out["placed"] == "“Over it” placed at 4.0 s on Background"
    assert next(c for c in pl.load_document(p)["clips"] if c["id"] == "s1")["len"] == longer
    doc = pl.load_document(p)
    # A line moved: stale again. Off the timeline, a scene has no lines to be out of date with
    doc["clips"] = [dict(c, start=c["start"] + 15) if c["id"] == "n1" else c for c in doc["clips"]]
    assert client.put(f"/api/projects/{slug}/editor", json={"doc": doc, "rev": doc["rev"]}, headers=H).status_code == 200
    assert states()[talk] == ("stale", why)
    doc = pl.load_document(p)
    doc["clips"] = [c for c in doc["clips"] if c["id"] != "s1"]
    assert client.put(f"/api/projects/{slug}/editor", json={"doc": doc, "rev": doc["rev"]}, headers=H).status_code == 200
    assert states()[talk] == ("rendered", "")
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "editor_scene3d", "asset": talk, "at": "soon"})
    assert r.status_code == 400 and "at is the time in seconds" in r.get_json()["error"]


@needs_blender
def test_the_real_blender_nods_a_head_over_its_clip_while_it_speaks(monkeypatch, tmp_path):
    use_blender(monkeypatch, REAL_BLENDER)
    shot = pl.clean_shot({"cast": cast(("Mo", "robot", "centre")), "seconds": 3, "camera": {"frame": "wide", "on": ["Mo"]},
                          "acts": [{"who": "Mo", "at": 0, "clip": "Sitting"}]}, ROBOT)   # (sat down, it holds still)
    plan = pl.plan_shot(shot, ROBOT, (320, 180), says={"Mo": "c" * 30 + "o" * 15 + "c" * 45})
    assert plan["cast"][0]["bone"] == {"name": "Head", "keys": [[31, 0.0], [35, 7.0], [39, 0.0], [43, 7.0], [50, 0.0]]}
    job = tmp_path / "nod.json"
    pl.save_json(job, {"plans": [{k: plan[k] for k in ("fps", "frames", "stage", "cast", "camera", "look")}
                                 | {"size": [320, 180], "samples": 4, "render": [], "had": 0, "check": [25, 31, 35, 39, 43, 60]}]})
    seen = json.loads(re.search(r"^MVG check (.*)$", pl.run_blender("build_scene.py", [job]), re.M).group(1))
    assert [row["turned"] for row in seen] == pytest.approx([0, 0, 7, 0, 7, 0], abs=0.05), "7 degrees down and back, twice"
