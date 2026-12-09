"""Characters already in the edit are changed where they are (TASK-094): poses set on a drawn character's clip at
the moments they are wanted, a drawn character recast in a picture's place keeping its clips and the lines already
voiced, many clips removed in one step (a narration with its captions) with a short note, and timed poses in a
storyboard. ElevenLabs is faked."""
from __future__ import annotations

import pipeline as pl
from helpers import run_job
from test_assistant import on, tool, tool_error   # noqa: F401 (on is a fixture)
from test_character_voices import CAST, clean, draw, line_id, settings   # noqa: F401 (clean is a fixture)
from test_drawing import animation
from test_editor import rgba_png, upload


def mouth_part(doc, aid):
    return next(p["id"] for p in doc["assets"][aid]["parts"] if p.get("shapes"))


def clips_of(P, track):
    return [c for c in pl.load_document(P)["clips"] if c["track"] == track]


def test_poses_are_set_on_a_drawn_characters_clip_where_it_is(client, on):
    ani, P = animation(client, "Poses where it stands")
    S = draw(ani, "Sunny")["asset"]   # (poses wave, jump, step_a, step_b)
    tool(ani, "storyboard", project="", start=0, beats=[{"seconds": 6, "characters": [{"asset": S}]}])
    [clip] = clips_of(P, "char")
    fps, ease = pl.FPS, "ease_in_out"
    done = tool(ani, "editor_apply", project="", ops=[{"op": "poses", "clip": clip["id"], "poses": [
        {"pose": "jump", "at": 4}, {"pose": "wave", "at": 0}]}])
    assert done["done"] == "the edit: Sunny's poses set to wave at 0 s, jump at 4 s"
    hold = 4 * fps - round(pl.POSE_CHANGE * fps)
    assert clips_of(P, "char")[0]["poses"] == [{"f": 0, "pose": "wave", "ease": ease},
                                               {"f": hold, "pose": "wave", "ease": ease},
                                               {"f": 4 * fps, "pose": "jump", "ease": ease}], "held, then easing in"
    tool(ani, "editor_apply", project="", ops=[{"op": "poses", "clip": clip["id"], "poses": ["step_a", "step_b"],
                                                "every": 2}])
    assert [(k["f"], k["pose"]) for k in clips_of(P, "char")[0]["poses"]] == [
        (0, "step_a"), (2 * fps, "step_b"), (4 * fps, "step_a")]
    tool(ani, "editor_apply", project="", ops=[{"op": "poses", "clip": clip["id"], "poses": []}])
    assert not clips_of(P, "char")[0].get("poses")
    for poses, why in ((["fly"], "'fly' is not one of its poses (jump, rest, step_a, step_b, wave)"),
                       (["wave", {"pose": "jump", "at": 1}], "all names or all {pose, at}"),
                       ([{"pose": "wave", "at": 1}, {"pose": "jump", "at": 1}], "two poses at 1 s"),
                       ([{"at": 1}], "None is not one of its poses")):
        assert why in tool_error(ani, "editor_apply", project="", ops=[{"op": "poses", "clip": clip["id"], "poses": poses}])
    tool(ani, "editor_apply", project="", ops=[{"op": "add", "track": "title", "start": 0, "text": "Hi"}])
    [title] = clips_of(P, "title")
    assert "is not a drawn character" in tool_error(ani, "editor_apply", project="",
                                                     ops=[{"op": "poses", "clip": title["id"], "poses": ["wave"]}])
    # A storyboard holds a pose until a moment of the beat, and a cycled pose may last up to the beat's length
    tool(ani, "storyboard", project="", beats=[{"seconds": 8, "characters": [
        {"asset": S, "poses": [{"pose": "wave", "at": 0}, {"pose": "jump", "at": 6}]}]},
        {"seconds": 20, "characters": [{"asset": S, "poses": ["wave", "jump"], "pose_seconds": 15}]}])
    timed, cycled = clips_of(P, "char")[1:]
    assert [(k["f"], k["pose"]) for k in timed["poses"]] == [(0, "wave"), (6 * fps - round(pl.POSE_CHANGE * fps), "wave"),
                                                             (6 * fps, "jump")]
    assert all("held" not in k for k in timed["poses"])
    assert [(k["f"], k["pose"]) for k in cycled["poses"]] == [(0, "wave"), (15 * fps, "jump")]
    assert "pose_seconds is a number from 0.1 to 60" in tool_error(
        ani, "storyboard", project="", beats=[{"seconds": 8, "characters": [{"asset": S, "poses": ["wave", "jump"],
                                                                             "pose_seconds": 61}]}])


def test_a_drawn_character_takes_a_pictures_place_and_its_lines_for_free(client, fakes, on, monkeypatch, tmp_path):
    ani, P = animation(client, "Leo drawn in place of his picture")
    settings(monkeypatch, CHARACTER_VOICES=CAST, LIBRARY_DIR=str(tmp_path / "library"))   # (a library of its own: other tests look for no Leo)
    pic = upload(client, ani, rgba_png(), "Leo.png", name="Leo.png").get_json()["asset"]
    tool(ani, "storyboard", project="", start=0, beats=[{"seconds": 3, "characters": [{"asset": pic, "x": 30}]},
                                                        {"seconds": 3, "characters": [{"asset": pic, "x": 60, "flip": True}]}])
    j = run_job(client, slug=ani, action="editor_narrate", text="Look up!", name="", speaker=pic)
    doc = pl.load_document(P)
    line, voice = line_id(doc, j["id"]), doc["assets"][pic]["voice"]
    assert voice["id"] == "elevenAAA", "given when it first spoke"
    tool(ani, "editor_apply", project="", ops=[{"op": "add", "track": "nar", "start": 0, "asset": line}])
    settings(monkeypatch, CHARACTER_VOICES="")
    rig = draw(ani, "Leo")["asset"]   # (no voice of its own)
    voiced = len(fakes.voices)
    done = tool(ani, "editor_apply", project="", ops=[{"op": "recast", "asset": pic, "to": rig}])
    assert done["done"] == "the edit: Leo.png recast as Leo: 2 clips, 1 line now said by it, with its voice"
    doc = pl.load_document(P)
    chars = [c for c in doc["clips"] if c["track"] == "char"]
    assert [(c["asset"], c["name"], c["x"], bool(c.get("flip"))) for c in chars] == [(rig, "Leo", 30.0, False),
                                                                                     (rig, "Leo", 60.0, True)]
    assert all(c["mouth"] == {"part": mouth_part(doc, rig), "own": True} for c in chars), "it speaks the line"
    assert doc["assets"][line]["speaker"] == rig and doc["assets"][rig]["voice"] == voice
    assert len(fakes.voices) == voiced, "nothing was voiced again"
    assert "is not on the timeline and says no line" in tool_error(
        ani, "editor_apply", project="", ops=[{"op": "recast", "asset": pic, "to": rig}])
    assert "the same character" in tool_error(ani, "editor_apply", project="",
                                              ops=[{"op": "recast", "asset": rig, "to": rig}])
    assert "to is a character of this edit" in tool_error(ani, "editor_apply", project="",
                                                         ops=[{"op": "recast", "asset": rig, "to": line}])
    # Undo brings the picture back, with its line
    tool(ani, "undo", project="", change=done["change"])
    doc = pl.load_document(P)
    assert {c["asset"] for c in doc["clips"] if c["track"] == "char"} == {pic} and doc["assets"][line]["speaker"] == pic


def test_many_clips_go_in_one_step_with_a_short_note(client, fakes, on):
    ani, P = animation(client, "Clear the layout")
    S = draw(ani, "Sunny")["asset"]
    tool(ani, "storyboard", project="", start=0,
         beats=[{"seconds": 2, "title": f"Part {n}", "characters": [{"asset": S}]} for n in range(1, 9)])
    j = run_job(client, slug=ani, action="editor_narrate", text="One two three four.", name="")
    doc = pl.load_document(P)
    tool(ani, "editor_apply", project="", ops=[{"op": "add", "track": "nar", "start": 0, "asset": line_id(doc, j["id"])}])
    # Captions follow the narration and Sunny's first clip speaks with it
    doc = pl.load_document(P)
    [nar] = [c for c in doc["clips"] if c["track"] == "nar"]
    doc["clips"] += [{"id": "cap1", "track": "cap", "text": "One two", "start": 0, "len": 10, "link": nar["id"]},
                     {"id": "cap2", "track": "cap", "text": "three four", "start": 10, "len": 10, "link": nar["id"]}]
    first = next(c for c in doc["clips"] if c["track"] == "char")
    first["mouth"] = {"part": mouth_part(doc, S), "nar": nar["id"]}
    pl.save_document(P, doc, None)
    # Fourteen steps: the note names ten and counts the rest
    steps = [{"op": "preset", "clip": c["id"], "preset": "fade"} for c in doc["clips"] if c["track"] in ("char", "title")][:14]
    done = tool(ani, "editor_apply", project="", ops=steps)["done"]
    assert done.count("preset set to fade") == 10 and done.endswith("; and 4 more changes")
    # A narration goes with its captions (named one by one: three), and the mouth that followed it lets go
    done = tool(ani, "editor_apply", project="", ops=[{"op": "remove", "clips": [nar["id"], "cap1"]}])["done"]
    assert done.endswith("removed; One two removed; three four removed") and done.count(" removed") == 3
    assert clips_of(P, "cap") == [] and clips_of(P, "char")[0]["mouth"] == {"part": mouth_part(doc, S)}
    # Characters and titles cleared in one step: counted by track
    done = tool(ani, "editor_apply", project="", ops=[{"op": "clear", "tracks": ["char", "title"], "from": 0, "to": 100}])
    assert done["done"] == "the edit: 16 clips removed: 8 on Characters (Sunny ×8); 8 on Titles"
    assert clips_of(P, "char") == [] and clips_of(P, "title") == []
    for ops, why in (([{"op": "clear", "tracks": ["char"]}], "no clip on those tracks starts in that time"),
                     ([{"op": "clear", "tracks": ["people"]}], "clear: tracks is a list of title, char"),
                     ([{"op": "remove", "clips": ["nope"]}], "there is no clip 'nope'"),
                     ([{"op": "remove", "clips": []}], "clips is a list of clip ids")):
        assert why in tool_error(ani, "editor_apply", project="", ops=ops)
