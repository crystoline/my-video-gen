"""Kokoro's voices read on this computer (TASK-099): with KOKORO_ENGINE=local the kokoro-onnx package reads them here,
free, sentence by sentence. The package is faked (a tone as long as its words), so nothing is downloaded, and fal.ai
answers nothing: it must not be asked."""
from __future__ import annotations

import os
import shutil
import sys
import types

import numpy as np
import pytest

import pipeline as pl
import webui as wu
from helpers import H, needs_ffmpeg, new_project, run_job

LETTER = 0.05   # seconds the fake engine takes over each character it reads


@pytest.fixture(autouse=True)
def clean():
    def wipe():
        pl.channels_path().unlink(missing_ok=True)
        shutil.rmtree(pl.samples_dir(), ignore_errors=True)
        pl._kokoro_loaded.clear()
    wipe()
    yield
    wipe()


def settings(**values):
    os.environ.update({k: str(v) for k, v in values.items()})
    pl.configure()


def channel_voice(voice_id: str, name: str = ""):
    data = pl.load_channels()
    data["channels"][0].update(voice_id=voice_id, voice_name=name)
    pl.save_channels(data)


class Engine:
    """kokoro-onnx's Kokoro, faked: a tone as long as the words it is given, at 24 kHz."""
    made: list = []

    def __init__(self, model_path, voices_path):
        self.model_path, self.voices_path, self.calls = model_path, voices_path, []
        Engine.made.append(self)

    def get_voices(self):
        return ["af_heart", "af_sky", "bf_emma", "bm_george"]

    def create(self, text, voice, speed=1.0, lang="en-us"):
        self.calls.append((text, voice, speed, lang))
        t = np.arange(int(24000 * LETTER * len(text))) / 24000
        return (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32), 24000


@pytest.fixture()
def kokoro(monkeypatch, tmp_path):
    """Kokoro installed on this computer (the fake package and two stand-in model files) and chosen in Settings; fal.ai
    and ElevenLabs have no key and refuse to be asked."""
    Engine.made = []
    module = types.ModuleType("kokoro_onnx")
    module.Kokoro = Engine
    monkeypatch.setitem(sys.modules, "kokoro_onnx", module)
    folder = tmp_path / "kokoro"
    folder.mkdir()
    (folder / "kokoro-v1.0.onnx").write_bytes(b"a model")
    (folder / "voices-v1.0.bin").write_bytes(b"voices")
    settings(KOKORO_ENGINE="local", KOKORO_LOCAL_DIR=folder, FAL_KEY="", ELEVENLABS_API_KEY="")

    def never(*a, **kw):
        raise AssertionError("fal.ai must not be asked while Kokoro is read on this computer")
    monkeypatch.setattr(pl, "fal_run", never)
    return Engine


def test_sentences_end_where_a_reader_stops():
    said = pl.spoken_sentences('Dr. Lee went up Mt. Etna. It was hot! Was it 3.5 times hotter? Yes… about that. '
                               '"Stop." He said so. J. K. Rowling wrote it, e.g. Mars and the U.S. Army.')
    assert [" ".join(s) for s in said] == [
        "Dr. Lee went up Mt. Etna.", "It was hot!", "Was it 3.5 times hotter?", "Yes… about that.", '"Stop."',
        "He said so.", "J. K. Rowling wrote it, e.g. Mars and the U.S. Army."]
    assert pl.spoken_sentences("One sentence with no stop") == [["One", "sentence", "with", "no", "stop"]]
    assert pl.spoken_sentences("   ") == []


def test_kokoro_is_not_read_here_until_its_package_and_files_are_there(client, fakes, monkeypatch, tmp_path):
    folder = tmp_path / "k"
    monkeypatch.setattr(pl, "KOKORO_LOCAL_PACKAGE", "kokoro_onnx_that_is_not_installed")
    assert pl.KOKORO_ENGINE == "fal" and not pl.speaks_here("kokoro"), "fal.ai until it is chosen"
    settings(KOKORO_ENGINE="local", KOKORO_LOCAL_DIR=folder, FAL_KEY="fal-test-key")
    s = client.get("/api/voices/kokoro-local").get_json()
    assert (s["engine"], s["ready"], s["package"], s["model"], s["voices"]) == ("local", False, False, "", False)
    assert s["missing"] == ["the kokoro-onnx package", "kokoro-v1.0.onnx (326 MB)", "voices-v1.0.bin (28 MB)"]
    assert s["steps"][0] == f'"{sys.executable}" -m pip install -U kokoro-onnx'
    assert s["steps"][1] == (f'curl -L --create-dirs -o "{folder / "kokoro-v1.0.onnx"}" https://github.com/thewh1teagle/'
                             "kokoro-onnx/releases/download/model-files-v1.1/kokoro-v1.0.onnx")
    assert s["steps"][2].endswith("/model-files-v1.1/voices-v1.0.bin") and "are missing" in s["problem"]
    assert not pl.voice_ready("kokoro:af_heart") and pl.voice_ready("minimax:Calm_Woman"), "fal.ai's key is not Kokoro's"
    assert any("KOKORO_ENGINE is local, but Kokoro cannot be read" in p for p in pl.settings_problems())
    # A video in a Kokoro voice says what is missing, and is not narrated
    slug, P = new_project(client)
    client.put(f"/api/projects/{slug}/voice", headers=H, json={"voice": "kokoro:af_heart"})
    [problem] = wu.setup_problems(P, "voiceover")
    assert "the kokoro-onnx package" in problem and "This video's voice is a Kokoro voice" in problem
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "voiceover"})
    assert r.status_code == 409 and "cannot be read on this computer yet" in r.get_json()["error"]
    # The picker says so too, and neither a sample nor the test is made
    r = client.get("/api/voices?provider=kokoro").get_json()
    assert r["local"] is True and r["sample_usd"] == 0 and "read on this computer" in r["note"]
    assert "cannot be read on this computer yet" in r["error"] and len(r["voices"]) == 28
    assert client.post("/api/voices/sample", headers=H, json={"voice": "kokoro:af_sky"}).status_code == 502
    r = client.post("/api/voices/kokoro-local/test", headers=H, json={})
    assert r.status_code == 502 and "kokoro-onnx package" in r.get_json()["error"]
    assert dict(client.get("/api/status").get_json()["voice_providers"])["kokoro"] == "Kokoro (this computer)"
    # With the package and the files there, it is ready: the first model file found is the one used
    monkeypatch.setitem(sys.modules, "kokoro_onnx_that_is_not_installed", types.ModuleType("kokoro_onnx_that_is_not_installed"))
    folder.mkdir()
    (folder / "voices-v1.0.bin").write_bytes(b"voices")
    (folder / "kokoro-v1.0.fp16.onnx").write_bytes(b"a smaller model")
    s = pl.kokoro_local_status()
    assert (s["ready"], s["model"], s["missing"], s["steps"], s["problem"]) == (True, "kokoro-v1.0.fp16.onnx", [], [], "")
    assert pl.voice_ready("kokoro:af_heart") and wu.setup_problems(P, "voiceover") == []
    assert client.get("/api/voices?provider=kokoro").get_json()["error"] is None
    # Settings keep the choice, and only the two engines
    r = client.put("/api/settings", headers=H, json={"KOKORO_ENGINE": "cloud"})
    assert r.status_code == 400 and "fal (through fal.ai) or local" in r.get_json()["error"]
    r = client.put("/api/settings", headers=H, json={"KOKORO_ENGINE": "fal"})
    assert r.status_code == 200 and r.get_json()["settings"]["KOKORO_ENGINE"] == "fal"
    assert dict(r.get_json()["voice_providers"])["kokoro"] == "Kokoro (fal.ai)" and "KOKORO_ENGINE=fal" in wu.ENV_PATH.read_text()
    settings(KOKORO_ENGINE="somewhere")
    assert any("KOKORO_ENGINE is 'somewhere'" in p for p in pl.settings_problems())


@needs_ffmpeg
def test_a_video_is_narrated_on_this_computer_free_and_timed_by_its_sentences(client, fakes, kokoro):
    channel_voice("kokoro:bf_emma", "Emma")
    slug, P = new_project(client)
    script = wu.load_script(P)
    script["scenes"][0]["narration"] = "Stars twinkle. The air moves! Dr. Lee saw it."
    pl.save_json(P / "script.json", script)
    texts = [s["narration"].strip() for s in script["scenes"]]
    assert wu.setup_problems(P, "voiceover") == [], "no key is needed"
    est = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "voiceover"}).get_json()
    chars = sum(len(t) for t in texts)
    assert [(i["service"], i["what"], i["usd"]) for i in est["items"]] == [
        ("This computer", f"narrate 4 scenes with Kokoro on this computer ({chars:,} characters)", None)]
    assert est["usd"] == 0 and est["elevenlabs_chars"] == 0 and est["text"].endswith("characters) (free)")
    j = run_job(client, slug, action="voiceover")
    assert j["status"] == "done" and fakes.tts_calls == []
    [engine] = kokoro.made
    assert engine.model_path.endswith("kokoro-v1.0.onnx") and engine.voices_path.endswith("voices-v1.0.bin")
    assert engine.calls[:3] == [("Stars twinkle.", "bf_emma", 1.0, "en-gb"), ("The air moves!", "bf_emma", 1.0, "en-gb"),
                                ("Dr. Lee saw it.", "bf_emma", 1.0, "en-gb")]
    assert [c[0] for c in engine.calls[3:]] == texts[1:], "a scene of one sentence is read in one go"
    # The first scene: three sentences with a pause between them, each word inside its own sentence's time
    f = pl.audio_files(P, 0)
    spoken = [14 * LETTER, 14 * LETTER, 15 * LETTER]
    total = sum(spoken) + 2 * pl.KOKORO_LOCAL_PAUSE
    assert f["mp3"].read_bytes()[:3] == b"ID3" and pl.media_duration(f["mp3"]) == pytest.approx(total, abs=0.1)
    words = pl.word_timings(pl.load_json(f["json"]))
    assert [w for w, _, _ in words] == texts[0].split()
    second, third = spoken[0] + pl.KOKORO_LOCAL_PAUSE, spoken[0] + spoken[1] + 2 * pl.KOKORO_LOCAL_PAUSE
    assert (words[0][1], words[1][2]) == (0.0, pytest.approx(spoken[0], abs=0.001))
    assert (words[2][1], words[4][2]) == (pytest.approx(second, abs=0.001), pytest.approx(second + spoken[1], abs=0.001))
    assert (words[5][1], words[-1][2]) == (pytest.approx(third, abs=0.001), pytest.approx(total, abs=0.001))
    assert not list((P / "audio").glob("*.local.wav")), "the WAV is not left behind"
    # Free, and kept in the ledger with its characters
    ledger = pl.load_costs(P)
    assert [(e["service"], e["usd"], e["characters"], e["model"], e["voice"]) for e in ledger if e["task"] == "narrate"] == [
        ("This computer", 0.0, len(t), "kokoro-onnx", "bf_emma") for t in texts]
    summary = pl.cost_summary(ledger)
    assert summary["characters"] == 0, "the total counts ElevenLabs' characters only"
    assert f"{chars:,} characters read on this computer (free)" in pl.describe_costs(summary)
    assert pl.load_meta(P)["voice"] == {"id": "kokoro:bf_emma", "name": "Emma"}
    # Narrated: nothing is left to do, and the same model stays loaded for the next reading
    assert client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "voiceover"}).get_json()["items"] == []
    run_job(client, slug, action="revoice", scene=1)
    assert len(kokoro.made) == 1 and engine.calls[-1][0] == texts[1]


@needs_ffmpeg
def test_samples_the_test_sentence_and_the_editor_are_read_here_too(client, fakes, kokoro):
    r = client.get("/api/voices?provider=kokoro").get_json()
    assert (r["local"], r["sample_usd"], r["error"]) == (True, 0, None)
    r = client.post("/api/voices/sample", headers=H, json={"voice": "kokoro:af_sky"})
    assert r.status_code == 200 and r.get_json() == {"preview": "/api/voices/sample/kokoro-af_sky.mp3"}
    assert kokoro.made[0].calls == [(pl.SAMPLE_TEXT.split("!")[0] + "!", "af_sky", 1.0, "en-us"),
                                    (pl.SAMPLE_TEXT.split("! ")[1], "af_sky", 1.0, "en-us")]
    got = client.get("/api/voices/sample/kokoro-af_sky.mp3")
    assert got.status_code == 200 and got.data[:3] == b"ID3"
    [spent] = [e for e in pl.load_costs(None) if e["what"] == "Voice sample: kokoro:af_sky"]
    assert (spent["service"], spent["usd"]) == ("This computer", 0.0)
    # A voice the voices file does not have is refused by name, and nothing is kept
    r = client.post("/api/voices/sample", headers=H, json={"voice": "kokoro:am_onyx"})
    assert r.status_code == 502 and "no voice am_onyx on this computer" in r.get_json()["error"]
    assert not (pl.samples_dir() / "kokoro-am_onyx.mp3").exists()
    # Settings' test reads a sentence whatever engine is chosen
    settings(KOKORO_ENGINE="fal")
    r = client.post("/api/voices/kokoro-local/test", headers=H, json={})
    made = r.get_json()
    assert r.status_code == 200 and made["preview"].startswith("/api/voices/sample/kokoro-local-test.mp3?t=")
    assert made["seconds"] == pytest.approx(len(pl.SAMPLE_TEXT) * LETTER - LETTER + pl.KOKORO_LOCAL_PAUSE, abs=0.15)
    assert client.get(made["preview"]).data[:3] == b"ID3" and kokoro.made[0].calls[-1][1] == "af_heart"
    settings(KOKORO_ENGINE="local")
    # The Editor's narration: named for where it was read, in the estimate, the job and the clip
    r = client.post("/api/projects", headers=H, json={"kind": "animation", "title": "Kokoro in the editor", "canvas": "16:9"})
    slug = r.get_json()["slug"]
    P = pl.PROJECTS_DIR / slug
    client.put(f"/api/projects/{slug}/voice", headers=H, json={"voice": "kokoro:bm_george", "name": "George"})
    text = "Mars looks red. It is rust."
    est = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "editor_narrate", "text": text}).get_json()
    assert est["items"][0]["service"] == "This computer" and est["items"][0]["free"] is True and "(free)" in est["text"]
    j = run_job(client, slug, action="editor_narrate", text=text, name="")
    assert j["label"] == f"Narrate {len(text)} characters with Kokoro (this computer)"
    doc = pl.load_document(P)
    [a] = [a for a in doc["assets"].values() if ((a.get("prov") or {}).get("ai") or {}).get("job") == j["id"]]
    assert (a["prov"]["provider"], a["prov"]["ai"]["model"], a["prov"]["ai"]["voice"]) == (
        "Kokoro (this computer)", "kokoro-onnx", "kokoro:bm_george")
    assert kokoro.made[0].calls[-2:] == [("Mars looks red.", "bm_george", 1.0, "en-gb"), ("It is rust.", "bm_george", 1.0, "en-gb")]
    assert [w for w, _, _ in pl.word_timings(pl.load_json(P / a["align"]))] == text.split()
    assert [e["usd"] for e in pl.load_costs(P)] == [0.0]


@needs_ffmpeg
def test_the_live_check_reads_here_when_the_default_voice_is_kokoros(client, kokoro, tmp_path):
    channel_voice("kokoro:af_heart", "Heart")
    narrate = {c["id"]: c for c in pl.smoke_checks()}["narrate"]
    assert (narrate["service"], narrate["usd"], narrate["unit"], narrate["blocked"]) == ("This computer", 0.0, "free", "")
    assert "Kokoro on this computer, voice af_heart" in narrate["what"]
    state = {"tmp": tmp_path}
    assert pl.smoke_narrate(state).endswith("bytes of sound from kokoro-onnx")
    assert state["sound"].read_bytes()[:3] == b"ID3" and state["seconds"] > 0
    assert [(e["service"], e["task"], e["usd"]) for e in pl.load_costs(None)
            if e["what"] == f"Live check: “{pl.SMOKE_TEXT}” read aloud"][-1] == ("This computer", "smoke", 0.0)
    # Not installed: the check says what stops it
    (pl.KOKORO_LOCAL_DIR / "voices-v1.0.bin").unlink()
    blocked = {c["id"]: c for c in pl.smoke_checks()}["narrate"]["blocked"]
    assert "voices-v1.0.bin (28 MB) is missing" in blocked
