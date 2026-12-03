"""Word timings for an imported sound (TASK-058): ElevenLabs speech-to-text (faked) times every word of a narration
clip that has none, the mouth track follows, the words become captions under the clip, the spend is recorded in
seconds; what is refused."""
from __future__ import annotations

import io

import pytest
from PIL import Image

import pipeline as pl
from helpers import H, needs_ffmpeg, run_job
from test_editor_ui import animation

# What the fake Scribe hears: two sentences, a pause between them, one word with its own character timings
WORDS = [
    {"text": "Mars", "start": 0.10, "end": 0.40, "type": "word"},
    {"text": " ", "start": 0.40, "end": 0.45, "type": "spacing"},
    {"text": "is", "start": 0.45, "end": 0.60, "type": "word",
     "characters": [{"text": "i", "start": 0.45, "end": 0.52}, {"text": "s", "start": 0.52, "end": 0.60}]},
    {"text": " ", "start": 0.60, "end": 0.65, "type": "spacing"},
    {"text": "red.", "start": 0.65, "end": 1.00, "type": "word"},
    {"text": "(wind)", "start": 1.00, "end": 1.50, "type": "audio_event"},
    {"text": "Dust", "start": 1.60, "end": 1.90, "type": "word"},
    {"text": " ", "start": 1.90, "end": 1.95, "type": "spacing"},
    {"text": "everywhere!", "start": 1.95, "end": 2.50, "type": "word"},
]
ANSWER = {"language_code": "eng", "text": "Mars is red. Dust everywhere!", "words": WORDS}


def test_the_answer_becomes_character_timings_and_caption_cues():
    align = pl.stt_alignment(ANSWER)
    assert "".join(align["characters"]) == "Mars is red.Dust everywhere!", "the words with their spacing; audio events are left out"
    assert align["start"][0] == 0.10 and align["end"][3] == pytest.approx(0.40), "a word's characters spread evenly over it"
    i = align["characters"].index("i")
    assert (align["start"][i], align["end"][i], align["end"][i + 1]) == (0.45, 0.52, 0.60), "given character timings are kept"
    assert len(align["characters"]) == len(align["start"]) == len(align["end"])
    assert pl.stt_cues(ANSWER) == [(0.10, 1.00, "Mars is red."), (1.60, 2.50, "Dust everywhere!")], "cues break at sentence ends"
    long = {"words": [{"text": f"w{i}", "start": i * 0.3, "end": i * 0.3 + 0.2, "type": "word"} for i in range(10)]}
    assert [c[2] for c in pl.stt_cues(long)] == ["w0 w1 w2 w3 w4 w5 w6", "w7 w8 w9"], "or after seven words"
    slow = {"words": [{"text": f"w{i}", "start": i * 1.5, "end": i * 1.5 + 1.0, "type": "word"} for i in range(5)]}
    assert [c[2] for c in pl.stt_cues(slow)] == ["w0 w1 w2", "w3 w4"], "or at four seconds"
    with pytest.raises(ValueError, match="No speech"):
        pl.stt_alignment({"words": [{"text": "(music)", "start": 0, "end": 1, "type": "audio_event"}]})
    # The mouth track reads the file the alignment makes
    assert set(pl.visemes(align, 75)) <= set("csor") and len(pl.visemes(align, 75)) == 75


def wav_bytes(seconds: float = 2.6) -> bytes:
    import math
    import struct
    import wave
    rate, n = 8000, int(8000 * seconds)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / 7.0))) for i in range(n)))
    return buf.getvalue()


def upload_wav(client, slug, name="interview.wav"):
    r = client.post(f"/api/projects/{slug}/editor/media", headers=H, content_type="multipart/form-data",
                    data={"file": (io.BytesIO(wav_bytes()), name), "name": name})
    assert r.status_code == 200, r.get_json()
    return r.get_json()["asset"], r.get_json()["doc"]


@needs_ffmpeg
def test_an_imported_sound_gets_its_word_timings_and_captions_through_a_job(client, monkeypatch):
    calls = []
    monkeypatch.setattr(pl, "stt", lambda path: (calls.append(path.name), ANSWER)[1])
    monkeypatch.setattr(pl, "ELEVENLABS_STT_COST_PER_HOUR", 0.0)
    slug, p = animation(client, "Word timings of an interview")
    aid, doc = upload_wav(client, slug)
    a = doc["assets"][aid]
    assert a["kind"] == "audio" and a.get("align") is None and a["frames"] == 78
    # The clip on Narration, starting at frame 30 and skipping the first half second of the sound
    doc["clips"].append({"id": "n1", "track": "nar", "asset": aid, "start": 30, "len": 60, "in": 15})
    r = client.put(f"/api/projects/{slug}/editor", json={"rev": doc["rev"], "doc": doc, "keep": "autosave"}, headers=H)
    assert r.status_code == 200, r.get_json()
    assert client.get(f"/api/projects/{slug}/editor").get_json()["mouths"] == {}, "no timings yet"
    e = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "editor_align", "source": aid}).get_json()
    assert [(i["service"], i["what"], i["usd"]) for i in e["items"]] == [("ElevenLabs", "transcribe 0:03 of sound", None)]
    assert "no price set" in e["text"]
    monkeypatch.setattr(pl, "ELEVENLABS_STT_COST_PER_HOUR", 36.0)   # a dollar a hundred seconds, so 2.6 s is 3 cents
    e = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "editor_align", "source": aid}).get_json()
    assert e["items"][0]["usd"] == pytest.approx(0.03) and e["usd"] == 0.03
    for bad in ({"source": "nope"}, {}):
        assert client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "editor_align", **bad}).status_code == 400, bad
    assert calls == [], "nothing was sent"
    j = run_job(client, slug, action="editor_align", source=aid)
    assert j["label"] == "Find the word timings of interview.wav" and calls == [f"{aid}.wav"]
    assert j["stage"] == {"name": "Adding the word timings to the edit", "step": 2, "of": 2}
    doc = pl.load_document(p)
    a = doc["assets"][aid]
    assert a["align"] == f"editor/media/{aid}.align.json" and (p / a["align"]).is_file()
    assert a["meta"] == "Imported audio · 0:03 · word timings"
    assert a["prov"]["timings"] == {"model": "scribe_v1", "job": j["id"], "text": "Mars is red. Dust everywhere!"}
    assert a["prov"]["text"] == "Your file", "the sound is still the creator's"
    payload = client.get(f"/api/projects/{slug}/editor").get_json()
    assert len(payload["mouths"][aid]) == 78 and "o" in payload["mouths"][aid], "the mouth track follows the words"
    assert payload["setup"]["align"] == []
    # The captions: under the clip, linked to it, shifted by the clip's start and its offset into the sound, cut at its end
    caps = sorted((c for c in doc["clips"] if c["track"] == "cap"), key=lambda c: c["start"])
    assert [(c["text"], c["start"], c["len"], c["link"]) for c in caps] == [
        ("Mars is red.", 30, 15, "n1"),            # 0.10 s to 1.00 s, minus the 0.5 s offset: frames 30 to 45
        ("Dust everywhere!", 63, 27, "n1")]        # 1.60 s to 2.50 s: frames 63 to 90 (the clip ends at 90)
    costs = pl.load_costs(p)
    assert costs[-1]["service"] == "ElevenLabs" and costs[-1]["task"] == "transcribe" and costs[-1]["seconds"] == 2.6
    assert costs[-1]["usd"] == pytest.approx(0.026) and costs[-1]["job"] == j["id"]
    assert pl.entry_usd(costs[-1]) == pytest.approx(0.026), "priced as recorded, not by characters"
    # Done once: a second request is refused before anything is sent
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "editor_align", "source": aid})
    assert r.status_code == 400 and "already has its word timings" in r.get_json()["error"] and len(calls) == 1
    # Without captions, only the timings
    bid, doc = upload_wav(client, slug, "second.wav")
    j2 = run_job(client, slug, action="editor_align", source=bid, captions=False)
    doc = pl.load_document(p)
    assert doc["assets"][bid]["align"] and len([c for c in doc["clips"] if c["track"] == "cap"]) == 2
    # Without the ElevenLabs key the job is refused with the fix
    monkeypatch.setattr(pl, "ELEVENLABS_API_KEY", "")
    cid, _ = upload_wav(client, slug, "third.wav")
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "editor_align", "source": cid})
    assert r.status_code == 409 and "ELEVENLABS_API_KEY" in r.get_json()["error"]


def test_the_settings_page_prices_the_transcription(client):
    s = client.get("/api/status").get_json()["settings"]
    assert "ELEVENLABS_STT_COST_PER_HOUR" in s and s["ELEVENLABS_STT_MODEL"] == "scribe_v1"
