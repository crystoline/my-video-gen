"""Choosing a voice (TASK-078): per channel and per video, from the provider's list with samples. A video keeps the
voice it was first narrated in, and scenes narrated in another voice are narrated again. ElevenLabs is faked."""
from __future__ import annotations

import pytest

import pipeline as pl
from helpers import H, needs_ffmpeg, new_project, project, run_job


@pytest.fixture(autouse=True)
def no_channels_file():
    pl.channels_path().unlink(missing_ok=True)
    yield
    pl.channels_path().unlink(missing_ok=True)


def channel_voice(voice_id: str, name: str = ""):
    data = pl.load_channels()
    data["channels"][0].update(voice_id=voice_id, voice_name=name)
    pl.save_channels(data)


def test_a_voice_is_kept_as_an_elevenlabs_id_or_as_provider_and_id():
    assert pl.parse_voice("Abc12345") == ("elevenlabs", "Abc12345")
    assert pl.parse_voice("elevenlabs:Abc12345") == ("elevenlabs", "Abc12345") and pl.parse_voice("") == ("", "")
    assert pl.clean_voice("elevenlabs:Abc12345") == "Abc12345" and pl.clean_voice(" ") == ""
    for bad, why in (("bad id!", "letters and digits"), ("nosuch:abc", "Unknown voice provider")):
        with pytest.raises(ValueError, match=why):
            pl.clean_voice(bad)
    c = pl.clean_channel({"name": "Tales", "about": "stories", "voice_id": "elevenlabs:Rachel12345", "voice_name": " Rachel "})
    assert (c["voice_id"], c["voice_name"]) == ("Rachel12345", "Rachel")
    assert pl.clean_channel({"name": "Tales", "about": "stories", "voice_name": "Orphan"})["voice_name"] == ""
    assert pl.channel_voice(c) == {"id": "Rachel12345", "name": "Rachel", "from": "channel"}
    assert pl.channel_voice({}) == {"id": "test-voice", "name": "", "from": "settings"}   # (ELEVENLABS_VOICE_ID)


def test_a_video_takes_its_own_voice_else_its_channels_else_the_default(client, fakes):
    slug, P = new_project(client)
    p = project(client, slug)
    assert p["voice"] == {"id": "test-voice", "name": "", "from": "settings", "provider": "elevenlabs", "voice_id": "test-voice",
                          "speed": 1.0}
    channel_voice("ChannelVoice123", "Adam")
    p = project(client, slug)
    assert (p["voice"]["id"], p["voice"]["name"], p["voice"]["from"]) == ("ChannelVoice123", "Adam", "channel")
    assert p["channel_voice"] == {"id": "ChannelVoice123", "name": "Adam", "from": "channel"}
    r = client.put(f"/api/projects/{slug}/voice", headers=H, json={"voice": "Rachel12345", "name": "  Rachel  "})
    assert r.status_code == 200 and r.get_json()["voice"]["from"] == "video" and r.get_json()["voice"]["name"] == "Rachel"
    assert pl.load_meta(P)["voice"] == {"id": "Rachel12345", "name": "Rachel"}
    r = client.put(f"/api/projects/{slug}/voice", headers=H, json={"voice": ""})   # back to the channel's
    assert r.get_json()["voice"]["from"] == "channel" and "voice" not in pl.load_meta(P)
    for bad in ("bad id!", "nosuch:abc"):
        assert client.put(f"/api/projects/{slug}/voice", headers=H, json={"voice": bad}).status_code == 400


@needs_ffmpeg
def test_changing_a_videos_voice_narrates_again_only_the_scenes_in_another_voice(client, fakes):
    slug, P = new_project(client)
    run_job(client, slug, action="voiceover")
    assert fakes.voices == [None] * 4   # (the default voice, from .env)
    assert pl.load_meta(P)["voice"] == {"id": "test-voice", "name": ""}, "the video keeps the voice it was narrated in"
    assert {pl.audio_files(P, i)["voice"].read_text() for i in range(4)} == {"test-voice"}
    channel_voice("ChannelVoice123", "Adam")   # a new voice for the channel: this video is finished, it stays as it is
    p = project(client, slug)
    assert p["voice_todo"] == [] and p["voice"]["from"] == "video"
    r = client.put(f"/api/projects/{slug}/voice", headers=H, json={"voice": "Rachel12345", "name": "Rachel"})
    assert r.get_json()["voice_todo"] == [0, 1, 2, 3]
    run_job(client, slug, action="voiceover")
    assert fakes.voices[4:] == ["Rachel12345"] * 4 and project(client, slug)["voice_todo"] == []
    # A clip from before voices were recorded counts as made in the channel's voice
    pl.audio_files(P, 0)["voice"].unlink()
    assert project(client, slug)["voice_todo"] == [0]
    r = client.put(f"/api/projects/{slug}/voice", headers=H, json={"voice": ""})   # the channel's voice again
    assert r.get_json()["voice"]["id"] == "ChannelVoice123" and r.get_json()["voice_todo"] == [1, 2, 3]
    # One scene narrated again: its voice file goes with it
    run_job(client, slug, action="revoice", scene=1)
    assert fakes.voices[-1] == "ChannelVoice123" and pl.audio_files(P, 1)["voice"].read_text() == "ChannelVoice123"


def test_the_voices_are_listed_from_elevenlabs_and_kept_for_ten_minutes(client, monkeypatch):
    monkeypatch.setattr(pl, "_VOICE_LISTS", {})
    asked = []

    class Resp:
        status_code, text = 200, ""

        def json(self):
            return {"voices": [
                {"voice_id": "Zed00000001", "name": "Zed", "category": "premade", "preview_url": "https://x/zed.mp3",
                 "labels": {"gender": "male", "age": "old", "accent": "british", "description": "gravelly"}},
                {"voice_id": "Amy00000001", "name": "amy", "category": "cloned", "labels": None},
                {"name": "no id"}]}

    def get(url, headers=None, timeout=None, **kw):
        asked.append((url, headers["xi-api-key"]))
        return Resp()

    monkeypatch.setattr(pl.HTTP, "get", get)
    r = client.get("/api/voices").get_json()
    assert r["error"] is None and [v["name"] for v in r["voices"]] == ["amy", "Zed"]
    zed = r["voices"][1]
    assert zed == {"id": "Zed00000001", "name": "Zed", "provider": "elevenlabs", "about": "male · old · british · gravelly",
                   "preview": "https://x/zed.mp3", "group": "premade"}
    assert r["voices"][0]["about"] == "" and r["voices"][0]["group"] == "cloned"
    assert asked == [("https://api.elevenlabs.io/v1/voices", "test-not-a-real-key")]
    client.get("/api/voices?provider=elevenlabs")
    assert len(asked) == 1, "kept for ten minutes"
    assert client.get("/api/voices?provider=nosuch").status_code == 400
    assert client.get("/api/status").get_json()["voice_providers"] == [
        ["elevenlabs", "ElevenLabs"], ["minimax", "MiniMax (fal.ai)"], ["kokoro", "Kokoro (fal.ai)"]]
    # Without a key: a message, and nothing asked; a refusal is shown as ElevenLabs gave it
    monkeypatch.setattr(pl, "ELEVENLABS_API_KEY", "")
    r = client.get("/api/voices").get_json()
    assert r["voices"] == [] and "ELEVENLABS_API_KEY" in r["error"] and len(asked) == 1
    monkeypatch.setattr(pl, "ELEVENLABS_API_KEY", "another-key")
    Resp.status_code, Resp.text = 401, "invalid_api_key"
    r = client.get("/api/voices").get_json()
    assert r["voices"] == [] and r["error"] == "ElevenLabs error 401: invalid_api_key" and len(asked) == 2


@needs_ffmpeg
def test_the_editors_narration_speaks_in_the_videos_voice(client, fakes):
    r = client.post("/api/projects", headers=H, json={"kind": "animation", "title": "Voice in the editor", "canvas": "16:9"})
    slug = r.get_json()["slug"]
    client.put(f"/api/projects/{slug}/voice", headers=H, json={"voice": "Rachel12345", "name": "Rachel"})
    j = run_job(client, slug, action="editor_narrate", text="Mars looks red because of rust.", name="")
    assert fakes.voices[-1] == "Rachel12345"
    doc = pl.load_document(pl.PROJECTS_DIR / slug)
    [a] = [a for a in doc["assets"].values() if ((a.get("prov") or {}).get("ai") or {}).get("job") == j["id"]]
    assert a["prov"]["ai"]["voice"] == "Rachel12345"
