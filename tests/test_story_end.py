"""A laid-out storyboard plays to its end (TASK-095): the music plays again, crossfading, until the layout ends;
when a line runs past the last pictures, they and the music there last until it ends; a background to make is named
after its place, and so is its card. ElevenLabs and fal.ai are faked."""
from __future__ import annotations

import pytest

import pipeline as pl
import webui as wu
from helpers import needs_ffmpeg, run_job
from test_ai import fal   # noqa: F401 (the fake fal.ai)
from test_assistant import on, storyboard_animation, tool   # noqa: F401 (on is a fixture)


def ids():
    n = iter(range(1000))
    return lambda: f"m{next(n)}"


def test_the_music_plays_again_crossfading_until_the_layout_ends():
    fps, x = pl.FPS, round(pl.MUSIC_CROSSFADE * pl.FPS)
    end = min(fps, pl.MAX_FADE)
    tune = pl.music_clips("a", "calm.mp3", 20 * fps, 0, 50 * fps, ids(), vol=60)
    assert [(c["start"], c["len"], c.get("fade_in", 0), c["fade_out"]) for c in tune] == [
        (0, 20 * fps, 0, x), (20 * fps - x, 20 * fps, x, x), (40 * fps - 2 * x, 10 * fps + 2 * x, x, end)]
    assert {c["vol"] for c in tune} == {60} and len({c["id"] for c in tune}) == 3
    assert [(c["len"], c["fade_out"]) for c in pl.music_clips("a", "x", 60 * fps, 0, 50 * fps, ids())] == [(50 * fps, end)]
    short = pl.music_clips("a", "x", 2 * fps, 0, 5 * fps, ids())   # too short to crossfade: one after another
    assert [(c["start"], c["len"], c.get("fade_in", 0), c["fade_out"]) for c in short] == [
        (0, 2 * fps, 0, 0), (2 * fps, 2 * fps, 0, 0), (4 * fps, fps, 0, min(fps // 2, end))]


@needs_ffmpeg
def test_the_pictures_and_music_last_until_the_last_line_ends(client, fakes, on, monkeypatch, tmp_path):
    ani, P, rover, cat = storyboard_animation(client, "The last line runs over", monkeypatch, tmp_path)
    tool(ani, "storyboard", project="", music="calm.mp3", beats=[
        {"seconds": 2, "title": "Hello", "background": {"asset": rover}, "characters": [{"library": cat}]}])
    said = lambda text: run_job(client, slug=ani, action="editor_narrate", text=text, name="")["id"]
    # A short line ends in time: nothing changes
    put = pl.place_result(wu.ASSISTANT_HOST, ani, said("Hi."), {"place_at": 0.0, "place_len": 2.0, "captions": False})
    assert "ran past" not in put["placed"]
    fps = pl.FPS
    ends = lambda doc, track: {c["start"] + c["len"] for c in doc["clips"] if c["track"] == track}
    doc = pl.load_document(P)
    assert ends(doc, "bg") == ends(doc, "char") == ends(doc, "title") == ends(doc, "mus") == {2 * fps}
    # A long one after it runs past the end: the background, the character, the title and the music last until it ends
    long = "This line takes a good deal longer to say than the beat lasts."
    put = pl.place_result(wu.ASSISTANT_HOST, ani, said(long), {"place_at": 0.0, "place_len": 2.0, "captions": False})
    doc = pl.load_document(P)
    line = max((c for c in doc["clips"] if c["track"] == "nar"), key=lambda c: c["start"])
    want = line["start"] + line["len"] + round(pl.END_TAIL * fps)
    assert put["placed"].endswith(f"; it ran past the end, so the pictures and music there now last to "
                                  f"{pl.assist_seconds(want):g} s"), put
    assert ends(doc, "bg") == ends(doc, "char") == ends(doc, "title") == {want}
    music = sorted((c for c in doc["clips"] if c["track"] == "mus"), key=lambda c: c["start"])
    track = doc["assets"][music[0]["asset"]]["frames"]
    assert music[0]["len"] == min(want, track) and max(c["start"] + c["len"] for c in music) == want
    if want > track:   # (the 3-second track ended: it plays again from its start, crossfading)
        assert music[1]["start"] < music[0]["len"] and music[0]["fade_out"] == music[1]["fade_in"] > 0
    # A line that starts after the pictures end is left alone
    put = pl.place_result(wu.ASSISTANT_HOST, ani, said("Later."), {"place_at": 30.0, "captions": False})
    assert "ran past" not in put["placed"] and ends(pl.load_document(P), "bg") == {want}


def test_a_background_to_make_is_named_after_its_place(client, fakes, on, fal, monkeypatch, tmp_path):
    ani, P, rover, cat = storyboard_animation(client, "Named places", monkeypatch, tmp_path)
    prompt = "A cosy backyard at night: a picnic blanket on soft grass, a telescope and fireflies"
    out = tool(ani, "storyboard", project="", beats=[
        {"seconds": 2, "background": {"prompt": prompt, "key": "backyard_night"}},
        {"seconds": 2, "title": "Into space", "background": {"prompt": "Deep space"}},
        {"seconds": 2, "background": {"prompt": "A plain"}}])
    names = [m["options"].get("name") for m in out["to_make"]]
    assert names == ["Backyard night", "Into space", None], "its place, else its beat's title"
    with pytest.raises(pl.CardNeeded) as got:
        pl.run_tool(wu.ASSISTANT_HOST, ani, "plan", {"project": "", "title": "Backgrounds", "steps": [],
                                                     "storyboard": out["change"]})
    assert [s["title"] for s in got.value.card["steps"]] == [
        "Make the background “Backyard night” with AI", "Make the background “Into space” with AI",
        "Make a background with AI"]
    # The job names what it makes: by the name given (numbered after the first), else the prompt cut at a word
    for name, want in (("Backyard night", ["Backyard night", "Backyard night 2"]),
                       ("", ["A cosy backyard at night: a picnic blanket on soft grass…"] * 2)):
        j = run_job(client, slug=ani, action="editor_generate", kind="still", prompt=prompt, takes=1, name=name)
        doc = pl.load_document(P)   # (the fake fal.ai always answers with two images)
        assert [a["name"] for a in doc["assets"].values()
                if ((a.get("prov") or {}).get("ai") or {}).get("job") == j["id"]] == want
    assert pl.cut_words(prompt, 60) == "A cosy backyard at night: a picnic blanket on soft grass…"
    assert pl.cut_words("Short", 60) == "Short" and pl.cut_words("x" * 70, 10) == "x" * 9 + "…"
