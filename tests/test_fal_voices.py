"""Voices through fal.ai (TASK-079): MiniMax Speech (recommended) and Kokoro, beside ElevenLabs. fal.ai is faked: its
answers, the sound it makes (a tone made by FFmpeg) and what its speech-to-text hears."""
from __future__ import annotations

import shutil
import types

import pytest

import pipeline as pl
import webui as wu
from helpers import H, needs_ffmpeg, new_project, project, run_job


@pytest.fixture(autouse=True)
def clean():
    pl.channels_path().unlink(missing_ok=True)
    shutil.rmtree(pl.samples_dir(), ignore_errors=True)
    yield
    pl.channels_path().unlink(missing_ok=True)
    shutil.rmtree(pl.samples_dir(), ignore_errors=True)


def channel_voice(voice_id: str, name: str = ""):
    data = pl.load_channels()
    data["channels"][0].update(voice_id=voice_id, voice_name=name)
    pl.save_channels(data)


def tone(path) -> bytes:
    pl.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=1.2", "-ar", "44100", "-ac", "1", path])
    return path.read_bytes()


def word(text: str, start: float, end: float) -> dict:
    return {"text": text, "start": start, "end": end, "type": "word"}


class Fal:
    """fal.ai, faked: a speech model answers a link to `sound`; the speech-to-text hears the text read there (in
    lower case, a word every 0.3 s). Every call is kept, and the links fetched are checked."""

    def __init__(self, monkeypatch, sound: bytes, suffix: str = ".mp3"):
        self.calls, self.read, self.sound, self.suffix = [], {}, sound, suffix
        monkeypatch.setattr(pl, "FAL_KEY", "fal-test-key")
        monkeypatch.setattr(pl, "fal_run", self.run)
        monkeypatch.setattr(pl.HTTP, "get", self.get)

    def run(self, model, args, timeout=900):
        self.calls.append((model, args))
        if model == pl.FAL_STT_MODEL:
            words = self.read[args["audio_url"]].lower().split()
            return {"text": " ".join(words), "words": [word(w, i * 0.3, i * 0.3 + 0.25) for i, w in enumerate(words)]}
        url = f"https://v3.fal.media/files/sound-{len(self.calls)}{self.suffix}"
        self.read[url] = args["prompt"]
        return {"audio": {"url": url}}

    def get(self, url, timeout=None, **kw):
        assert url in self.read, url
        return types.SimpleNamespace(status_code=200, content=self.sound)

    def speech(self):
        return [(m, a) for m, a in self.calls if m != pl.FAL_STT_MODEL]


def test_minimax_and_kokoro_voices_are_kept_checked_and_listed(client, monkeypatch):
    assert pl.clean_voice(" minimax:Chinese (Mandarin)_Gentleman ") == "minimax:Chinese (Mandarin)_Gentleman"
    assert pl.clean_voice("kokoro:af_heart") == "kokoro:af_heart"
    for bad, why in (("minimax:Wise;Woman", "MiniMax voice ID"), ("kokoro:zf_xiaobei", "Kokoro voice"),
                     ("kokoro:heart", "Kokoro voice")):
        with pytest.raises(ValueError, match=why):
            pl.clean_voice(bad)
    monkeypatch.setattr(pl.HTTP, "get", lambda *a, **k: pytest.fail("fal.ai's voices are not asked for"))
    r = client.get("/api/voices?provider=minimax").get_json()
    assert len(r["voices"]) == 17 and r["voices"][0] == {
        "id": "minimax:Wise_Woman", "name": "Wise Woman", "provider": "minimax", "about": "female",
        "group": "MiniMax system voices", "preview": "", "sample": True}
    assert "Recommended" in r["note"] and "$0.10 per 1,000 characters" in r["note"] and "FAL_KEY" in r["error"]
    assert r["sample_usd"] == pytest.approx(len(pl.SAMPLE_TEXT) / 1000 * 0.10)
    r = client.get("/api/voices?provider=kokoro").get_json()
    by = {v["id"]: v for v in r["voices"]}
    assert len(by) == 28 and (by["kokoro:af_heart"]["name"], by["kokoro:af_heart"]["about"]) == ("Heart", "female · American English")
    assert by["kokoro:bm_george"]["about"] == "male · British English" and "$0.02 per 1,000 characters" in r["note"]
    monkeypatch.setattr(pl, "FAL_KEY", "fal-test-key")
    assert client.get("/api/voices?provider=kokoro").get_json()["error"] is None


def test_the_narrations_own_words_take_the_timings_speech_to_text_heard():
    text = "In 1969, Apollo 11 landed on the Moon."
    heard = {"words": [word("In", 0.0, 0.2), {"text": " ", "start": 0.2, "end": 0.3, "type": "spacing"},
                       word("nineteen", 0.3, 0.7), word("sixty-nine,", 0.7, 1.2), word("Apollo", 1.3, 1.8),
                       word("eleven", 1.9, 2.3), word("landed", 2.4, 2.8), word("on", 2.9, 3.0), word("the", 3.0, 3.1),
                       word("Moon.", 3.2, 3.6)]}
    a = pl.text_alignment(text, heard)
    assert "".join(a["characters"]) == text, "the captions show the words as written"
    timed = lambda a: [(w, round(s, 3), round(e, 3)) for w, s, e in pl.word_timings(a)]
    assert timed(a) == [("In", 0.0, 0.2), ("1969,", 0.3, 1.2), ("Apollo", 1.3, 1.8), ("11", 1.9, 2.3),
                        ("landed", 2.4, 2.8), ("on", 2.9, 3.0), ("the", 3.0, 3.1), ("Moon.", 3.2, 3.6)]
    # A word not heard at all fits between its neighbours; timings spread evenly follow each word's letters
    assert timed(pl.text_alignment("Hello big world", {"words": [word("Hello", 0.0, 0.5), word("world", 1.0, 1.5)]})) \
        == [("Hello", 0.0, 0.5), ("big", 0.5, 1.0), ("world", 1.0, 1.5)]
    assert timed(pl.even_alignment("ab cdef", 3.0)) == [("ab", 0.0, 1.0), ("cdef", 1.0, 3.0)]
    with pytest.raises(ValueError, match="No speech"):
        pl.text_alignment("Hello", {"words": [{"text": "(music)", "type": "audio_event"}]})


@needs_ffmpeg
def test_a_minimax_voice_narrates_through_fal_with_heard_timings_and_its_cost(client, fakes, monkeypatch, tmp_path):
    fal = Fal(monkeypatch, tone(tmp_path / "t.mp3"))
    slug, P = new_project(client)
    r = client.put(f"/api/projects/{slug}/voice", headers=H, json={"voice": "minimax:Wise_Woman", "name": "Wise Woman"})
    assert r.get_json()["voice"]["provider"] == "minimax"
    texts = [s["narration"].strip() for s in wu.load_script(P)["scenes"]]
    chars = sum(len(t) for t in texts)
    est = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "voiceover"}).get_json()
    [item] = est["items"]
    assert item["service"] == "fal.ai" and f"with MiniMax (fal.ai) ({chars:,} characters)" in item["what"]
    assert item["usd"] == round(chars / 1000 * 0.10 + chars / 15 / 60 * 0.03, 2) and est["elevenlabs_chars"] == 0
    run_job(client, slug, action="voiceover")
    assert fakes.voices == [], "ElevenLabs is not asked"
    speech = fal.speech()
    assert [m for m, _ in speech] == ["fal-ai/minimax/speech-2.8-hd"] * 4 and [a["prompt"] for _, a in speech] == texts
    assert speech[0][1]["voice_setting"] == {"voice_id": "Wise_Woman", "speed": 1.0, "english_normalization": True}
    assert (speech[0][1]["language_boost"], speech[0][1]["output_format"]) == ("English", "url")
    heard = [a["audio_url"] for m, a in fal.calls if m == pl.FAL_STT_MODEL]
    assert heard == list(fal.read), "each sound is heard by its fal.ai link: nothing is uploaded"
    for i, text in enumerate(texts):
        f = pl.audio_files(P, i)
        assert f["voice"].read_text() == "minimax:Wise_Woman" and pl.media_duration(f["mp3"]) > 1
        align = pl.load_json(f["json"])
        assert "".join(align["characters"]) == " ".join(text.split())
        assert [w for w, _, _ in pl.word_timings(align)] == text.split()
    ledger = [e for e in pl.load_costs(P) if e["service"] == "fal.ai"]
    spoken = [e for e in ledger if not e["what"].endswith("word timings")]
    timed = [e for e in ledger if e["what"].endswith("word timings")]
    assert [e["usd"] for e in spoken] == [round(len(t) / 1000 * 0.10, 6) for t in texts]
    assert (spoken[0]["what"], spoken[0]["model"], spoken[0]["characters"]) == (
        "Narration of scene 1", "fal-ai/minimax/speech-2.8-hd", len(texts[0]))
    assert len(timed) == 4 and all(e["usd"] == pytest.approx(e["seconds"] / 60 * 0.03, abs=1e-4) for e in timed)
    assert project(client, slug)["voice_todo"] == []
    assert pl.load_meta(P)["voice"] == {"id": "minimax:Wise_Woman", "name": "Wise Woman"}


@needs_ffmpeg
def test_a_kokoro_channel_voice_comes_as_wav_and_can_be_timed_evenly(client, fakes, monkeypatch, tmp_path):
    fal = Fal(monkeypatch, tone(tmp_path / "t.wav"), ".wav")
    monkeypatch.setattr(pl, "VOICE_TIMINGS", "even")
    channel_voice("kokoro:bf_emma", "Emma")
    slug, P = new_project(client)
    v = project(client, slug)["voice"]
    assert (v["id"], v["from"], v["provider"], v["voice_id"]) == ("kokoro:bf_emma", "channel", "kokoro", "bf_emma")
    texts = [s["narration"].strip() for s in wu.load_script(P)["scenes"]]
    run_job(client, slug, action="voiceover")
    assert [m for m, _ in fal.calls] == ["fal-ai/kokoro/british-english"] * 4, "no speech-to-text with even timings"
    assert fal.calls[0][1] == {"prompt": texts[0], "voice": "bf_emma", "speed": 1.0}
    for i, text in enumerate(texts):
        f = pl.audio_files(P, i)
        seconds = pl.media_duration(f["mp3"])
        assert f["mp3"].read_bytes()[:3] == b"ID3" and seconds == pytest.approx(1.2, abs=0.1), "the WAV became an MP3"
        words = pl.word_timings(pl.load_json(f["json"]))
        assert [w for w, _, _ in words] == text.split() and words[-1][2] == pytest.approx(seconds, abs=0.01)
    assert not list((P / "audio").glob("*.download*")), "the WAV is not left behind"
    assert [e["usd"] for e in pl.load_costs(P) if e["service"] == "fal.ai"] == [round(len(t) / 1000 * 0.02, 6) for t in texts]
    assert pl.load_meta(P)["voice"] == {"id": "kokoro:bf_emma", "name": "Emma"}


@needs_ffmpeg
def test_the_setup_checks_follow_the_voices_provider(client, fakes, monkeypatch):
    slug, P = new_project(client)
    client.put(f"/api/projects/{slug}/voice", headers=H, json={"voice": "minimax:Calm_Woman"})
    monkeypatch.setattr(pl, "ELEVENLABS_API_KEY", "")
    monkeypatch.setattr(pl, "FAL_KEY", "")
    [problem] = wu.setup_problems(P, "voiceover")
    assert "FAL_KEY" in problem and "MiniMax (fal.ai)" in problem
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "voiceover"})
    assert r.status_code == 409 and "FAL_KEY" in r.get_json()["error"]
    monkeypatch.setattr(pl, "FAL_KEY", "fal-test-key")
    assert wu.setup_problems(P, "voiceover") == [] and wu.setup_problems(P, "revoice") == [], "ElevenLabs' key is not needed"
    assert "ELEVENLABS_API_KEY" in " ".join(wu.setup_problems(P, "editor_align")), "transcribing a sound is still ElevenLabs'"
    client.put(f"/api/projects/{slug}/voice", headers=H, json={"voice": "kokoro:af_heart"})
    pl.save_meta(P, dict(pl.load_meta(P), language="es"))
    assert wu.setup_problems(P, "voiceover") == [
        "Kokoro reads English only, and this video is in Spanish: choose another voice on the Video tab (Voice)."]


@needs_ffmpeg
def test_the_editors_narration_speaks_and_is_estimated_in_a_fal_voice(client, fakes, monkeypatch, tmp_path):
    Fal(monkeypatch, tone(tmp_path / "t.mp3"))
    r = client.post("/api/projects", headers=H, json={"kind": "animation", "title": "A fal voice in the editor", "canvas": "16:9"})
    slug = r.get_json()["slug"]
    P = pl.PROJECTS_DIR / slug
    client.put(f"/api/projects/{slug}/voice", headers=H, json={"voice": "minimax:Deep_Voice_Man", "name": "Deep Voice Man"})
    text = "Mars looks red because of rust."
    est = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "editor_narrate", "text": text}).get_json()
    assert est["items"][0]["service"] == "fal.ai" and est["elevenlabs_chars"] == 0
    j = run_job(client, slug, action="editor_narrate", text=text, name="")
    assert j["label"] == f"Narrate {len(text)} characters with MiniMax (fal.ai)" and fakes.voices == []
    doc = pl.load_document(P)
    [a] = [a for a in doc["assets"].values() if ((a.get("prov") or {}).get("ai") or {}).get("job") == j["id"]]
    assert (a["prov"]["provider"], a["prov"]["ai"]["model"], a["prov"]["ai"]["voice"]) == (
        "MiniMax (fal.ai)", "fal-ai/minimax/speech-2.8-hd", "minimax:Deep_Voice_Man")
    assert a["meta"].endswith("· MiniMax (fal.ai)")
    assert [w for w, _, _ in pl.word_timings(pl.load_json(P / a["align"]))] == text.split()
    spent = [e["what"] for e in pl.load_costs(P) if e["service"] == "fal.ai"]
    assert len(spent) == 2 and spent[0].startswith("Narration in the Editor: ") and spent[1].endswith(": word timings")


def test_a_voice_sample_is_made_once_through_fal_kept_and_served(client, monkeypatch):
    fal = Fal(monkeypatch, b"ID3 a sample")
    r = client.post("/api/voices/sample", headers=H, json={"voice": "minimax:Calm_Woman"})
    assert r.status_code == 200 and r.get_json() == {"preview": "/api/voices/sample/minimax-Calm_Woman.mp3"}
    assert len(fal.calls) == 1 and fal.calls[0][1]["prompt"] == pl.SAMPLE_TEXT, "a sample has no word timings"
    assert client.post("/api/voices/sample", headers=H, json={"voice": "minimax:Calm_Woman"}).status_code == 200
    assert len(fal.calls) == 1, "made once, then kept"
    calm = next(v for v in client.get("/api/voices?provider=minimax").get_json()["voices"] if v["id"] == "minimax:Calm_Woman")
    assert calm["preview"] == "/api/voices/sample/minimax-Calm_Woman.mp3"
    got = client.get(calm["preview"])
    assert got.status_code == 200 and got.mimetype == "audio/mpeg" and got.data == b"ID3 a sample"
    for bad in ("/api/voices/sample/minimax-Nobody.mp3", "/api/voices/sample/..%2F.env", "/api/voices/sample/x.txt"):
        assert client.get(bad).status_code == 404
    [spent] = [e for e in pl.load_costs(None) if e["what"] == "Voice sample: minimax:Calm_Woman"]
    assert spent["service"] == "fal.ai" and spent["usd"] == round(len(pl.SAMPLE_TEXT) / 1000 * 0.10, 6)
    assert client.post("/api/voices/sample", headers=H, json={"voice": "Abc12345"}).status_code == 400

    def refuse(model, args, timeout=900):
        raise RuntimeError("fal.ai refused the request (401): bad key")
    monkeypatch.setattr(pl, "fal_run", refuse)
    r = client.post("/api/voices/sample", headers=H, json={"voice": "kokoro:af_sky"})
    assert r.status_code == 502 and "401" in r.get_json()["error"] and not list(pl.samples_dir().glob("kokoro-*"))


def test_smoke_reads_in_the_default_channels_fal_voice_and_settings_hold_the_prices(client, monkeypatch, tmp_path):
    channel_voice("kokoro:af_heart", "Heart")
    narrate = {c["id"]: c for c in pl.smoke_checks()}["narrate"]
    assert narrate["service"] == "fal.ai" and "fal-ai/kokoro/american-english" in narrate["what"]
    assert narrate["usd"] == pytest.approx(len(pl.SMOKE_TEXT) / 1000 * 0.02) and "FAL_KEY" in narrate["blocked"]
    fal = Fal(monkeypatch, b"ID3 hello")
    assert {c["id"]: c for c in pl.smoke_checks()}["narrate"]["blocked"] == ""
    state = {"tmp": tmp_path}
    assert "fal-ai/kokoro/american-english" in pl.smoke_narrate(state)
    assert state["sound"].read_bytes() == b"ID3 hello" and state["seconds"] > 0
    assert fal.calls == [("fal-ai/kokoro/american-english", {"prompt": pl.SMOKE_TEXT, "voice": "af_heart", "speed": 1.0})]
    assert [e["task"] for e in pl.load_costs(None) if e["what"] == f"Live check: “{pl.SMOKE_TEXT}” read aloud"
            and e["service"] == "fal.ai"] == ["smoke"]
    # Settings: the model, the prices and the timings
    r = client.put("/api/settings", headers=H, json={"VOICE_TIMINGS": "even", "MINIMAX_COST_PER_1K": 0.06,
                                                     "MINIMAX_MODEL": "fal-ai/minimax/speech-2.8-turbo"})
    assert r.status_code == 200 and (pl.VOICE_TIMINGS, pl.MINIMAX_COST_PER_1K, pl.MINIMAX_MODEL) == (
        "even", 0.06, "fal-ai/minimax/speech-2.8-turbo")
    assert client.get("/api/status").get_json()["settings"]["VOICE_TIMINGS"] == "even"
    assert client.put("/api/settings", headers=H, json={"VOICE_TIMINGS": "sometimes"}).status_code == 400
    client.put("/api/settings", headers=H, json={"VOICE_TIMINGS": "exact", "MINIMAX_COST_PER_1K": 0.1,
                                                 "MINIMAX_MODEL": "fal-ai/minimax/speech-2.8-hd"})
    monkeypatch.setattr(pl, "VOICE_TIMINGS", "sometimes")
    assert any("VOICE_TIMINGS" in p for p in pl.settings_problems())
