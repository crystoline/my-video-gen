"""Narration made in the Editor (TASK-057): typed text read by ElevenLabs (faked), estimated in characters first,
its sound and word timings joining the edit as a narration asset, the spend recorded; what is refused."""
from __future__ import annotations

import pytest

import pipeline as pl
from helpers import H, needs_ffmpeg, run_job
from test_editor_ui import animation

TEXT = "Mars looks red from Earth because its dust is rusty."


def estimate(client, slug, **body):
    return client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "editor_narrate", **body})


def test_a_narration_is_estimated_in_characters_and_refused_when_empty_too_long_or_unset_up(client, fakes, monkeypatch):
    slug, p = animation(client, "Narration estimate")
    monkeypatch.setattr(pl, "ELEVENLABS_COST_PER_1K", 0.0)
    e = estimate(client, slug, text=f"  {TEXT}  ").get_json()
    assert [(i["service"], i["what"], i["usd"], i["chars"]) for i in e["items"]] == [("ElevenLabs", "narrate 52 characters", None, 52)]
    assert e["elevenlabs_chars"] == 52 and e["usd"] == 0 and "52 characters" in e["text"]
    monkeypatch.setattr(pl, "ELEVENLABS_COST_PER_1K", 0.30)
    e = estimate(client, slug, text=TEXT).get_json()
    assert e["items"][0]["usd"] == pytest.approx(0.02) and e["usd"] == 0.02
    assert estimate(client, slug, text="   ").status_code == 400
    r = estimate(client, slug, text="x" * (pl.NARRATION_MAX_CHARS + 1))
    assert r.status_code == 400 and "2,500" in r.get_json()["error"]
    for bad in ({"text": ""}, {"text": "y" * 3000}):
        assert client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "editor_narrate", **bad}).status_code == 400, bad
    assert fakes.tts_calls == [], "nothing was sent"
    # Without the ElevenLabs key the job is refused with the fix, and the Editor's payload says what to set up
    monkeypatch.setattr(pl, "ELEVENLABS_API_KEY", "")
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "editor_narrate", "text": TEXT})
    assert r.status_code == 409 and "ELEVENLABS_API_KEY" in r.get_json()["error"]
    assert "ELEVENLABS_API_KEY" in " ".join(client.get(f"/api/projects/{slug}/editor").get_json()["setup"]["narrate"])


@needs_ffmpeg
def test_a_narration_made_in_the_editor_joins_the_edit_with_its_word_timings_and_its_spend(client, fakes, monkeypatch):
    monkeypatch.setattr(pl, "ELEVENLABS_COST_PER_1K", 0.30)
    slug, p = animation(client, "Narration made in the Editor")
    j = run_job(client, slug, action="editor_narrate", text=f"  {TEXT}  ", name="")
    assert j["label"] == "Narrate 52 characters with ElevenLabs"
    assert j["stage"] == {"name": "Adding the narration to the edit", "step": 2, "of": 2}
    doc = pl.load_document(p)
    [aid] = [k for k, a in doc["assets"].items() if ((a.get("prov") or {}).get("ai") or {}).get("job") == j["id"]]
    a = doc["assets"][aid]
    assert a["kind"] == "audio" and a["name"] == "Narration · Mars looks red from Earth because its…" and a["frames"] > 30
    assert a["file"] == f"editor/media/{aid}.mp3" and a["align"] == f"editor/media/{aid}.align.json"
    assert (p / a["file"]).is_file() and (p / a["align"]).is_file() and len(a["added"]) == 19
    assert a["meta"] == f"Narration · {pl.clock_text(a['frames'])} · ElevenLabs"
    assert a["prov"]["provider"] == "ElevenLabs" and a["prov"]["chosen"] == "ai"
    assert a["prov"]["text"] == "ElevenLabs narration · AI voice" and a["prov"]["ai"]["text"] == TEXT and a["prov"]["ai"]["job"] == j["id"]
    assert fakes.tts_calls == [f"{aid}.mp3"] and fakes.voices[-1] is None, "the default voice, once"
    payload = client.get(f"/api/projects/{slug}/editor").get_json()
    assert set(payload["mouths"][aid]) <= set("csor") and len(payload["mouths"][aid]) == a["frames"], "the word timings move a mouth"
    assert payload["urls"][aid]["waveform"] == f"/api/projects/{slug}/editor/waveform/{aid}"
    assert pl.uses_ai_media({"assets": {aid: a}, "clips": [{"id": "n", "track": "nar", "asset": aid, "start": 0, "len": a["frames"]}]}, 0, 10)
    costs = pl.load_costs(p)
    assert costs[-1]["service"] == "ElevenLabs" and costs[-1]["characters"] == 52 and costs[-1]["job"] == j["id"]
    assert costs[-1]["what"] == "Narration in the Editor: Narration · Mars looks red from Earth because its…"
    # A name of the creator's own, kept on the Narration track by its prefix
    j2 = run_job(client, slug, action="editor_narrate", text="Hello there.", name="Greeting")
    doc = pl.load_document(p)
    [b] = [x for x in doc["assets"].values() if ((x.get("prov") or {}).get("ai") or {}).get("job") == j2["id"]]
    assert b["name"] == "Narration · Greeting"
    # The function itself refuses what the endpoint refuses, before anything is sent
    with pytest.raises(ValueError, match="Type what the voice should say"):
        pl.editor_narrate(p, "  ")
    with pytest.raises(ValueError, match="2,500"):
        pl.editor_narrate(p, "z" * 2501)
    assert len(fakes.tts_calls) == 2
