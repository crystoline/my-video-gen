"""Jobs are refused before they are queued, with the fix, when their stage is not set up."""
from __future__ import annotations

import os

import pipeline as pl
import webui as wu
from helpers import H, new_project, project, run_job


def start(client, slug, **body):
    return client.post(f"/api/projects/{slug}/jobs", json=body, headers=H)


def test_voiceover_needs_a_key_and_a_voice_for_the_channel(client, fakes):
    slug, P = new_project(client)
    assert project(client, slug)["setup"] == {"script": [], "voiceover": [], "render": [], "build": [], "upload": []}

    os.environ["ELEVENLABS_VOICE_ID"] = ""
    pl.configure()
    r = start(client, slug, action="voiceover")
    assert r.status_code == 409 and "Choose an ElevenLabs voice" in r.get_json()["error"]
    assert "Science & space" in project(client, slug)["setup"]["voiceover"][0]
    assert start(client, slug, action="revoice", scene=99).status_code == 400, "a bad request is still a bad request"

    channels = pl.load_channels()
    channels["channels"][0]["voice_id"] = "ChannelVoice123"
    pl.save_channels(channels)
    try:
        assert project(client, slug)["setup"]["voiceover"] == []
        run_job(client, slug, action="voiceover")
        assert set(fakes.voices) == {"ChannelVoice123"}
    finally:
        pl.channels_path().unlink(missing_ok=True)

    os.environ["ELEVENLABS_API_KEY"] = ""
    pl.configure()
    r = start(client, slug, action="revoice", scene=0)
    assert r.status_code == 409 and "ELEVENLABS_API_KEY" in r.get_json()["error"]


def test_upload_needs_a_sign_in_that_has_not_expired(client, fakes):
    slug, P = new_project(client)
    pl.YT_TOKEN.unlink()
    r = start(client, slug, action="upload", privacy="private")
    assert r.status_code == 409 and "--login" in r.get_json()["error"]
    pl.YT_CLIENT_SECRETS.unlink()
    assert "client_secret.json" in project(client, slug)["setup"]["upload"][0]

    pl.YT_TOKEN.write_text("{}", encoding="utf-8")
    message = "YouTube login is missing or expired. Sign in again with: python pipeline.py --login"
    wu._channel_cache.update(at=wu.time.time(), token=wu.file_version(pl.YT_TOKEN),
                             data={"status": "expired", "message": message})
    try:
        r = start(client, slug, action="upload", privacy="private")
        assert r.status_code == 409 and r.get_json()["error"] == message
    finally:
        wu._channel_cache.update(at=0.0, token=None, data=None)
    assert project(client, slug)["setup"]["upload"] == []


def test_claude_steps_need_the_anthropic_key_unless_both_options_are_off(client, fakes):
    os.environ["ANTHROPIC_API_KEY"] = ""
    r = client.post("/api/projects", json={"topic": "No key topic"}, headers=H)
    assert r.status_code == 409 and "ANTHROPIC_API_KEY" in r.get_json()["error"]
    assert not (pl.PROJECTS_DIR / "no-key-topic").exists()
    manual = {"mode": "manual", "title": "My own words", "script": "One scene.\n\nTwo scenes."}
    r = client.post("/api/projects", json=dict(manual, suggest=True, factcheck=False), headers=H)
    assert r.status_code == 409 and "turn off both Claude options" in r.get_json()["error"]
    r = client.post("/api/projects", json=dict(manual, suggest=False, factcheck=False), headers=H)
    assert r.status_code == 200, r.get_json()
