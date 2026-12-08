"""Voices for children's videos and cartoon characters (TASK-081): a soft children's narrator read a little slower,
a voice of its own for each character (never the narrator's or another character's), lines said by the character
they belong to, and a mouth that moves with its own lines only. ElevenLabs and fal.ai are faked."""
from __future__ import annotations

import shutil

import pytest

import pipeline as pl
import webui as wu
from helpers import H, needs_ffmpeg, run_job
from test_assistant import on, tool, tool_error   # noqa: F401 (on is a fixture)
from test_drawing import animation, pip
from test_fal_voices import Fal, tone

CAST = "elevenAAA,elevenBBB,elevenCCC"   # ElevenLabs voices: ready in the tests (ELEVENLABS_API_KEY is set)


def draw(slug, name, **more) -> dict:
    """The Assistant draws a character called `name` (as test_drawing's Pip) into the video's edit."""
    import json
    text, failed = pl.run_tool(wu.ASSISTANT_HOST, slug, "draw_character", dict(pip(name=name), project="", **more))
    assert not failed, text
    return json.loads(text)


@pytest.fixture(autouse=True)
def clean():
    pl.channels_path().unlink(missing_ok=True)
    shutil.rmtree(pl.samples_dir(), ignore_errors=True)
    yield
    pl.channels_path().unlink(missing_ok=True)


def settings(monkeypatch, **env):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    pl.configure()


def for_kids(P, age="4-7"):
    pl.save_meta(P, dict(pl.load_meta(P), age=age))


def first_channel(**more):
    data = pl.load_channels()
    data["channels"][0].update(more)
    pl.save_channels(data)


def test_the_defaults_are_a_soft_minimax_narrator_and_ten_character_voices(monkeypatch):
    for k in ("KIDS_VOICE", "KIDS_VOICE_SPEED", "CHARACTER_VOICES"):
        monkeypatch.delenv(k, raising=False)
    pl.configure()
    assert (pl.KIDS_VOICE, pl.KIDS_VOICE_SPEED) == ("minimax:Calm_Woman", 0.9)
    assert len(pl.CHARACTER_VOICES) == 10 and len(set(pl.CHARACTER_VOICES)) == 10
    assert all(pl.clean_voice(v) == v for v in pl.CHARACTER_VOICES)
    assert not [p for p in pl.settings_problems() if "KIDS" in p or "CHARACTER" in p]
    settings(monkeypatch, KIDS_VOICE_SPEED="2", KIDS_VOICE="kokoro:zz_nobody", CHARACTER_VOICES="elevenAAA,minimax:Bad;Voice")
    problems = " ".join(pl.settings_problems())
    assert "KIDS_VOICE_SPEED is 2; use 0.7 to 1.2" in problems
    assert "KIDS_VOICE has 'kokoro:zz_nobody', which is not a voice" in problems
    assert "CHARACTER_VOICES has 'minimax:Bad;Voice', which is not a voice" in problems
    assert pl.character_voice_list() == ["elevenAAA"], "a voice that is not one is skipped"


def test_a_childrens_video_is_read_by_the_soft_narrator_a_little_slower(client, monkeypatch):
    slug, P = animation(client, "Why is the sky blue?")
    settings(monkeypatch, KIDS_VOICE="minimax:Calm_Woman", KIDS_VOICE_SPEED="0.85", FAL_KEY="fal-test-key")
    v = pl.video_voice(P)
    assert (v["id"], v["from"], v["speed"]) == ("test-voice", "settings", 1.0), "a video for adults: as before"
    for_kids(P)
    v = pl.video_voice(P)
    assert {k: v[k] for k in ("id", "name", "from", "provider", "voice_id", "speed")} == {
        "id": "minimax:Calm_Woman", "name": "Calm Woman", "from": "kids", "provider": "minimax",
        "voice_id": "Calm_Woman", "speed": 0.85}
    assert pl.voice_label(v) == "Calm Woman (MiniMax)"
    assert client.get(f"/api/projects/{slug}/editor").get_json()["voices"]["narrator"] == {
        "id": "minimax:Calm_Woman", "name": "Calm Woman", "from": "kids", "provider": "minimax",
        "label": "Calm Woman (MiniMax)"}
    settings(monkeypatch, FAL_KEY="")
    v = pl.video_voice(P)
    assert (v["id"], v["from"], v["speed"]) == ("test-voice", "settings", 0.85), "no FAL_KEY: the usual voice, slower"
    settings(monkeypatch, FAL_KEY="fal-test-key", KIDS_VOICE="")
    assert pl.video_voice(P)["from"] == "settings", "no children's narrator set"
    settings(monkeypatch, KIDS_VOICE="minimax:Calm_Woman")
    first_channel(voice_id="grownUpVoice1", voice_name="Grown Up")   # a channel for adults: its voice is not for kids
    assert pl.video_voice(P)["from"] == "kids"
    first_channel(age="4-7")   # a children's channel with a voice of its own keeps it
    v = pl.video_voice(P)
    assert (v["id"], v["from"], v["speed"]) == ("grownUpVoice1", "channel", 0.85)
    pl.save_meta(P, dict(pl.load_meta(P), voice={"id": "minimax:Wise_Woman", "name": "Wise Woman"}))
    v = pl.video_voice(P)
    assert (v["id"], v["from"], v["speed"]) == ("minimax:Wise_Woman", "video", 0.85), "the video's own voice first"


@needs_ffmpeg
def test_the_childrens_narrator_speaks_slower_through_fal_and_elevenlabs(client, fakes, monkeypatch, tmp_path):
    slug, P = animation(client, "Why is the sky blue? Slowly")
    for_kids(P)
    settings(monkeypatch, KIDS_VOICE="minimax:Calm_Woman", KIDS_VOICE_SPEED="0.8", FAL_KEY="fal-test-key")
    fal = Fal(monkeypatch, tone(tmp_path / "t.mp3"))
    j = run_job(client, slug, action="editor_narrate", text="The sky is blue.", name="")
    assert j["label"] == "Narrate 16 characters with MiniMax (fal.ai)"
    [(_, args)] = fal.speech()
    assert args["voice_setting"]["voice_id"] == "Calm_Woman" and args["voice_setting"]["speed"] == 0.8
    settings(monkeypatch, KIDS_VOICE="softEleven1")
    run_job(client, slug, action="editor_narrate", text="Light scatters.", name="")
    assert (fakes.voices[-1], fakes.speeds[-1]) == ("softEleven1", 0.8)
    for_kids(P, "18+")
    run_job(client, slug, action="editor_narrate", text="For grown ups.", name="")
    assert (fakes.voices[-1], fakes.speeds[-1]) == (None, 1.0), "a video for adults: the default voice and speed"


def test_each_character_is_given_a_voice_no_one_else_speaks_in(monkeypatch):
    settings(monkeypatch, CHARACTER_VOICES=f"{CAST},minimax:Lively_Girl")
    assert pl.pick_character_voice("test-voice", [])["id"] == "elevenAAA"
    assert pl.pick_character_voice("elevenAAA", [])["id"] == "elevenBBB", "never the narrator's"
    assert pl.pick_character_voice("test-voice", ["elevenAAA"])["id"] == "elevenBBB"
    assert pl.pick_character_voice("test-voice", ["elevenAAA", "elevenBBB", "elevenCCC"])["id"] == "elevenAAA", \
        "every one used (MiniMax needs FAL_KEY): the one fewest speak in, first in the list"
    assert pl.pick_character_voice("test-voice", ["elevenAAA", "elevenBBB", "elevenAAA"])["id"] == "elevenCCC"
    settings(monkeypatch, FAL_KEY="fal-test-key")
    picked = pl.pick_character_voice("test-voice", ["elevenAAA", "elevenBBB", "elevenCCC"])
    assert {k: picked[k] for k in ("id", "name", "from", "provider")} == {
        "id": "minimax:Lively_Girl", "name": "Lively Girl", "from": "character", "provider": "minimax"}
    settings(monkeypatch, CHARACTER_VOICES="elevenAAA")
    assert pl.pick_character_voice("elevenAAA", []) is None, "only the narrator's: none to give"


@needs_ffmpeg
def test_the_editor_reads_a_line_as_a_character_in_a_voice_of_its_own(client, fakes, on, monkeypatch):
    ani, P = animation(client, "Sunny and Blu")
    settings(monkeypatch, CHARACTER_VOICES="")
    zed = draw(ani, "Zed")
    assert zed["voice"].startswith("none") and "voice" not in pl.load_document(P)["assets"][zed["asset"]]
    settings(monkeypatch, CHARACTER_VOICES=CAST)
    sunny = draw(ani, "Sunny")
    assert sunny["voice"] == "ElevenLabs voice elevenAAA" and sunny["done"].endswith(", voice ElevenLabs voice elevenAAA)")
    text = "Hello, I am the sun."
    est = client.post(f"/api/projects/{ani}/estimate", headers=H,
                      json={"action": "editor_narrate", "text": text, "speaker": sunny["asset"]}).get_json()
    assert est["voice"] == {"id": "elevenAAA", "name": "", "from": "character", "provider": "elevenlabs",
                            "label": "ElevenLabs voice elevenAAA", "character": "Sunny", "narrator": False}
    assert est["items"][0]["service"] == "ElevenLabs" and est["items"][0]["what"] == "narrate 20 characters as Sunny"
    narrator = client.post(f"/api/projects/{ani}/estimate", headers=H,
                           json={"action": "editor_narrate", "text": text}).get_json()["voice"]
    assert (narrator["id"], narrator["character"], narrator["label"]) == ("test-voice", None, "ElevenLabs voice test-voice")
    j = run_job(client, slug=ani, action="editor_narrate", text=text, name="", speaker=sunny["asset"])
    assert j["label"] == "Narrate 20 characters as Sunny with ElevenLabs"
    assert (fakes.voices[-1], fakes.speeds[-1]) == ("elevenAAA", 1.0)
    doc = pl.load_document(P)
    [line] = [a for a in doc["assets"].values() if ((a.get("prov") or {}).get("ai") or {}).get("job") == j["id"]]
    assert line["speaker"] == sunny["asset"] and line["meta"].startswith("Sunny · Narration")
    assert line["prov"]["ai"]["voice"] == "elevenAAA"
    # Zed has no voice yet: it is given one now (not Sunny's, not the narrator's) and keeps it
    est = client.post(f"/api/projects/{ani}/estimate", headers=H,
                      json={"action": "editor_narrate", "text": "Hi.", "speaker": zed["asset"]}).get_json()
    assert est["voice"]["id"] == "elevenBBB"
    run_job(client, slug=ani, action="editor_narrate", text="Hi.", name="", speaker=zed["asset"])
    assert fakes.voices[-1] == "elevenBBB"
    assert pl.load_document(P)["assets"][zed["asset"]]["voice"] == {"id": "elevenBBB", "name": ""}
    voices = client.get(f"/api/projects/{ani}/editor").get_json()["voices"]["characters"]
    assert {v["label"] for v in voices.values()} == {"ElevenLabs voice elevenAAA", "ElevenLabs voice elevenBBB"}
    # Only a character speaks; with no voice to give, the narrator's reads it
    r = client.post(f"/api/projects/{ani}/estimate", headers=H,
                    json={"action": "editor_narrate", "text": "Hi.", "speaker": line_id(doc, j["id"])})
    assert r.status_code == 400 and "must be a character of this edit" in r.get_json()["error"]
    settings(monkeypatch, CHARACTER_VOICES="")
    third = draw(ani, "Moon")
    est = client.post(f"/api/projects/{ani}/estimate", headers=H,
                      json={"action": "editor_narrate", "text": "Hi.", "speaker": third["asset"]}).get_json()
    assert (est["voice"]["id"], est["voice"]["narrator"], est["voice"]["character"]) == ("test-voice", True, "Moon")


def line_id(doc, job_id):
    return next(k for k, a in doc["assets"].items() if ((a.get("prov") or {}).get("ai") or {}).get("job") == job_id)


def test_a_storyboard_gives_each_line_to_its_speaker_in_a_voice_of_its_own(client, fakes, on, monkeypatch):
    ani, P = animation(client, "Sunny and Blu talk")
    settings(monkeypatch, CHARACTER_VOICES="")
    zed = draw(ani, "Zed")
    settings(monkeypatch, CHARACTER_VOICES=CAST)
    sunny = draw(ani, "Sunny")
    blu = draw(ani, "Blu", voice="minimax:Decent_Boy")
    assert blu["voice"] == "Decent Boy (MiniMax)"
    text, failed = pl.run_tool(wu.ASSISTANT_HOST, ani, "draw_character", dict(pip(name="Bad"), voice="kokoro:zz_nobody", project=""))
    assert failed and "voice: A Kokoro voice is" in text, text
    beats = [{"seconds": 4, "narration": "One sunny day.",
              "characters": [{"asset": sunny["asset"]}, {"asset": blu["asset"], "speaks": True}],
              "lines": [{"speaker": "Sunny", "text": "Hello Blu!"}, {"speaker": "blu", "text": "Hi Sunny."},
                        {"speaker": "The narrator", "text": "They waved."}]},
             {"seconds": 1, "characters": [{"asset": zed["asset"], "speaks": True}],
              "lines": [{"speaker": "Zed", "text": "I am late, " * 8}, {"speaker": "Sunny", "text": "Come on!"}]}]
    assert "no character is called 'Bob' (speakers: blu, sunny, zed" in tool_error(
        ani, "storyboard", project="", beats=[{"seconds": 2, "lines": [{"speaker": "Bob", "text": "Hi"}]}])
    assert "line 1 needs its text" in tool_error(ani, "storyboard", project="",
                                                 beats=[{"seconds": 2, "lines": [{"speaker": "Zed"}]}])
    story = tool(ani, "storyboard", project="", beats=beats)
    S, B, Z = sunny["asset"], blu["asset"], zed["asset"]
    assert [(m["options"]["name"], m["options"].get("speaker"), m["options"]["text"], m["options"]["place_at"])
            for m in story["to_make"]] == [
        ("Beat 1", None, "One sunny day.", 0.0), ("Beat 1 · Sunny", S, "Hello Blu!", 0.0),
        ("Beat 1 · Blu", B, "Hi Sunny.", 0.0), ("Beat 1", None, "They waved.", 0.0),
        ("Beat 2 · Zed", Z, ("I am late, " * 8).strip(), 4.0), ("Beat 2 · Sunny", S, "Come on!", 4.0)]
    assert story["voices"] == {"narrator": "ElevenLabs voice test-voice", "Sunny": "ElevenLabs voice elevenAAA",
                               "Blu": "Decent Boy (MiniMax)", "Zed": "ElevenLabs voice elevenBBB"}
    assert story["voices_given"] == {"Zed": "ElevenLabs voice elevenBBB"}
    assert len(story["warnings"]) == 1 and story["warnings"][0].startswith("Beat 2's lines take about 7 s to say")
    doc = pl.load_document(P)
    assert doc["assets"][Z]["voice"] == {"id": "elevenBBB", "name": ""}, "the voice given is kept on it"
    mouth = lambda aid: next(p["id"] for p in doc["assets"][aid]["parts"] if p.get("shapes"))
    chars = {c["asset"]: c for c in doc["clips"] if c["track"] == "char"}
    assert chars[S]["mouth"] == {"part": mouth(S), "own": True}, "a speaker's mouth follows its own lines"
    assert chars[B]["mouth"] == {"part": mouth(B), "own": True}
    assert chars[Z]["mouth"] == {"part": mouth(Z), "own": True}
    # Without lines, speaks still follows whatever narration plays (as before)
    plain = tool(ani, "storyboard", project="", beats=[{"seconds": 2, "narration": "The end.",
                                                       "characters": [{"asset": S, "speaks": True}]}])
    assert plain["to_make"][0]["options"] == {"text": "The end.", "name": "Beat 1", "place_at": 5.0, "place_len": 2.0, "captions": True}
    doc = pl.load_document(P)
    assert [c["mouth"] for c in doc["clips"] if c["track"] == "char"][-1] == {"part": mouth(S)}


@needs_ffmpeg
def test_lines_placed_at_one_beat_follow_each_other_on_narration(client, fakes, monkeypatch):
    ani, P = animation(client, "One line after another")
    jobs = [run_job(client, slug=ani, action="editor_narrate", text=t, name="")["id"]
            for t in ("First line here.", "Second line.", "Third.")]
    for jid in jobs:
        pl.place_result(wu.ASSISTANT_HOST, ani, jid, {"place_at": 1.0, "captions": False})
    doc = pl.load_document(P)
    nar = sorted((c for c in doc["clips"] if c["track"] == "nar"), key=lambda c: c["start"])
    fps, gap = pl.FPS, round(pl.LINE_GAP * pl.FPS)
    assert nar[0]["start"] == fps
    assert nar[1]["start"] == nar[0]["start"] + nar[0]["len"] + gap
    assert nar[2]["start"] == nar[1]["start"] + nar[1]["len"] + gap


def test_the_library_keeps_a_characters_voice_for_the_next_video(client, on, monkeypatch):
    settings(monkeypatch, CHARACTER_VOICES=CAST)
    ani, P = animation(client, "Sunny in the library")
    sunny = draw(ani, "Sunny")
    lib = sunny["library"]
    item = lambda: next(it for it in client.get("/api/library").get_json()["items"] if it["id"] == lib)
    assert item()["voice"] == {"id": "elevenAAA", "name": ""}
    r = client.put(f"/api/library/{lib}/voice", headers=H, json={"voice": "kokoro:af_heart", "name": "Heart"})
    assert r.status_code == 200 and r.get_json()["item"]["voice"] == {"id": "kokoro:af_heart", "name": "Heart"}
    assert any(it["id"] == lib and it["voice"]["id"] == "kokoro:af_heart" for it in r.get_json()["library"]["items"])
    other, Q = animation(client, "Sunny again")
    r = client.post(f"/api/projects/{other}/editor/library", headers=H, json={"item": lib})
    assert r.status_code == 200, r.get_json()
    assert pl.load_document(Q)["assets"][r.get_json()["asset"]]["voice"] == {"id": "kokoro:af_heart", "name": "Heart"}
    for bad, why in (({"voice": "kokoro:zz_nobody"}, "Kokoro voice"), ({"voice": ""}, None)):
        r = client.put(f"/api/library/{lib}/voice", headers=H, json=bad)
        if why:
            assert r.status_code == 400 and why in r.get_json()["error"]
    assert "voice" not in item(), "an empty voice takes it away"
    r = client.put("/api/library/nothing-here/voice", headers=H, json={"voice": "elevenAAA"})
    assert r.status_code == 400 and "no longer exists" in r.get_json()["error"]


def test_the_childrens_narrator_and_the_character_voices_are_settings(client):
    r = client.put("/api/settings", headers=H, json={
        "KIDS_VOICE": " minimax:Sweet_Girl_2 ", "KIDS_VOICE_SPEED": 0.85,
        "CHARACTER_VOICES": ["minimax:Lively_Girl", " kokoro:af_heart ", "minimax:Lively_Girl", ""]})
    assert r.status_code == 200, r.get_json()
    s = r.get_json()["settings"]
    assert (s["KIDS_VOICE"], s["KIDS_VOICE_SPEED"], s["CHARACTER_VOICES"]) == (
        "minimax:Sweet_Girl_2", 0.85, ["minimax:Lively_Girl", "kokoro:af_heart"])
    env = wu.ENV_PATH.read_text(encoding="utf-8")
    assert "KIDS_VOICE=minimax:Sweet_Girl_2" in env and "CHARACTER_VOICES=minimax:Lively_Girl,kokoro:af_heart" in env
    r = client.put("/api/settings", headers=H, json={"KIDS_VOICE": "", "CHARACTER_VOICES": []})
    assert r.status_code == 200 and (pl.KIDS_VOICE, pl.CHARACTER_VOICES) == ("", []), "both can be turned off"
    for bad, why in (({"KIDS_VOICE": "kokoro:zz_nobody"}, "Kokoro voice"),
                     ({"CHARACTER_VOICES": "elevenAAA"}, "list of up to 30 voices"),
                     ({"CHARACTER_VOICES": ["minimax:Bad;Voice"]}, "MiniMax voice ID")):
        r = client.put("/api/settings", headers=H, json=bad)
        assert r.status_code == 400 and why in r.get_json()["error"], (bad, r.get_json())
