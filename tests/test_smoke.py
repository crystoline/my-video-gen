"""The live check of the services (python pipeline.py --smoke): the plan, the command without and with --yes,
a service that fails, the transcription skipped without a sound, --only, and the spend recorded, with every
service faked. Nothing here reaches a real service."""
from __future__ import annotations

import json
import sys

from types import SimpleNamespace

import pytest

import pipeline as pl
from helpers import FakeResponse, FakeStream, fake_blender, say
from videogen import config, costs, smoke


class Calls:
    """Stand-ins for the calls the check makes, in the modules that define them (through pipeline.<name>),
    recording the order they were made in; the ids in `fail` refuse the request."""

    def __init__(self, monkeypatch, fail=()):
        self.made: list[str] = []
        self.fail = set(fail)
        for name in ("claude_json", "fal_upload", "fal_run", "tts", "stt", "youtube_channel", "ig_account",
                     "blender_test_frame"):
            monkeypatch.setattr(pl, name, getattr(self, name))
        self.requests: list[dict] = []
        client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(
            create=self.assistant, stream=lambda **request: FakeStream(self.assistant(**request)))))
        monkeypatch.setattr(pl, "anthropic_client", lambda: client)

    def _hit(self, name):
        self.made.append(name)
        if name in self.fail:
            raise RuntimeError(f"{name} refused the request (401)")

    def claude_json(self, model, system, prompt, schema, max_tokens=16000, task=""):
        self._hit("claude")
        assert schema is smoke.SmokeAnswer and task == "smoke" and max_tokens <= 100
        costs.record_cost("Claude", task, costs.TASK_LABELS[task], usd=0.0002, model=model, input_tokens=60, output_tokens=12)
        return schema(ok=True)

    def assistant(self, **request):
        self._hit("assistant")
        self.requests.append(request)
        return FakeResponse(say("ok"))

    def fal_upload(self, data, content_type, file_name):
        self._hit("fal_upload")
        assert data[:8] == b"\x89PNG\r\n\x1a\n" and content_type == "image/png" and len(data) < 2000
        return "https://fal.example/smoke.png"

    def fal_run(self, model, arguments, timeout=900):
        self._hit("fal")
        assert model == config.AI_REMOVE_BG_MODEL and arguments == {"image_url": "https://fal.example/smoke.png"}
        return {"image": {"url": "https://fal.example/cut.png"}}

    def tts(self, text, mp3, align_path, prev_text="", next_text="", voice_id=None):
        self._hit("narrate")
        assert text == "Hello." and voice_id == "test-voice"
        mp3.write_bytes(b"ID3" + b"\0" * 300)
        n = len(text)
        align_path.write_text(json.dumps({"characters": list(text), "start": [i * 0.15 for i in range(n)],
                                          "end": [(i + 1) * 0.15 for i in range(n)]}), encoding="utf-8")

    def stt(self, path):
        self._hit("transcribe")
        assert path.exists() and path.suffix == ".mp3"
        return {"text": "Hello.", "words": [{"text": "Hello.", "start": 0.0, "end": 0.9, "type": "word"}]}

    def youtube_channel(self):
        self._hit("youtube")
        return {"id": "UC1", "title": "Test Channel", "url": "https://www.youtube.com/channel/UC1"}

    def ig_account(self):
        self._hit("instagram")
        return {"id": "178", "username": "tester", "name": "Tester", "quota_usage": 2, "quota_total": 25,
                "api": "instagram", "upload": "link"}


    def blender_test_frame(self, folder):
        self._hit("blender")
        return {"file": folder / "blender-test.png", "renderer": "Test Graphics"}


def everything_set_up(monkeypatch, tmp_path):
    """fal.ai, a YouTube sign-in, Instagram and a stand-in Blender on top of the test environment's Claude and
    ElevenLabs keys, and the ledger in a folder of this test's own."""
    monkeypatch.setenv("BLENDER_PATH", str(fake_blender(tmp_path / "blender")))
    monkeypatch.setenv("PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setenv("FAL_KEY", "test-fal")
    monkeypatch.setenv("AI_VISUALS", "images")
    monkeypatch.setenv("INSTAGRAM_ACCESS_TOKEN", "test-token")
    monkeypatch.setenv("INSTAGRAM_USER_ID", "178")
    monkeypatch.setenv("YT_TOKEN", str(tmp_path / "youtube_token.json"))
    pl.configure()
    config.YT_TOKEN.write_text("{}", encoding="utf-8")


def run_cli(monkeypatch, capsys, *argv) -> tuple[int, str]:
    monkeypatch.setattr(sys, "argv", ["pipeline.py", *argv])
    with pytest.raises(SystemExit) as e:
        pl.main()
    return (e.value.code or 0), capsys.readouterr().out


def smoke_entries() -> list[dict]:
    return [e for e in costs.load_costs(None) if e["task"] == "smoke"]


def not_signed_in(monkeypatch, tmp_path):
    """No YouTube sign-in, whatever another test of the session saved at the shared token path."""
    monkeypatch.setenv("YT_TOKEN", str(tmp_path / "no-youtube-token.json"))
    pl.configure()


def test_the_plan_names_each_service_with_its_smallest_call_and_what_it_costs(monkeypatch, tmp_path):
    # The test environment has Claude and ElevenLabs keys and a voice, no fal.ai, no YouTube sign-in, no Instagram
    not_signed_in(monkeypatch, tmp_path)
    monkeypatch.setenv("ELEVENLABS_COST_PER_1K", "0.30")
    monkeypatch.setenv("ELEVENLABS_STT_COST_PER_HOUR", "0.40")
    pl.configure()
    plan = {c["id"]: c for c in smoke.smoke_checks()}
    assert list(plan) == ["claude", "assistant", "fal", "narrate", "transcribe", "youtube", "instagram", "blender"]
    assert plan["blender"]["usd"] == 0 and "BLENDER_PATH points to" in plan["blender"]["blocked"]
    assert plan["assistant"]["blocked"] == "" and 0.01 < plan["assistant"]["usd"] < 0.2
    assert "claude-opus-5-5" in plan["assistant"]["what"] and plan["assistant"]["unit"].endswith(" tokens")
    assert plan["claude"]["blocked"] == "" and 0 < plan["claude"]["usd"] < 0.01 and "claude-sonnet-5-5" in plan["claude"]["what"]
    assert "FAL_KEY" in plan["fal"]["blocked"] and plan["fal"]["usd"] == 0.01 and "fal-ai/birefnet" in plan["fal"]["what"]
    assert plan["narrate"]["blocked"] == "" and plan["narrate"]["usd"] == pytest.approx(6 / 1000 * 0.30)
    assert "test-voice" in plan["narrate"]["what"] and "Hello." in plan["narrate"]["what"]
    assert plan["transcribe"]["blocked"] == "" and plan["transcribe"]["usd"] == pytest.approx(1 / 3600 * 0.40)
    assert plan["youtube"]["usd"] == 0 and "--login" in plan["youtube"]["blocked"]
    assert plan["instagram"]["usd"] == 0 and "INSTAGRAM_ACCESS_TOKEN" in plan["instagram"]["blocked"]
    assert smoke.smoke_spend([c for c in plan.values() if not c["blocked"]]).startswith("about $0.")
    # Without the ElevenLabs prices, those two calls are unpriced and the spend is given in their units
    monkeypatch.setenv("ELEVENLABS_COST_PER_1K", "")
    monkeypatch.setenv("ELEVENLABS_STT_COST_PER_HOUR", "")
    pl.configure()
    plan = {c["id"]: c for c in smoke.smoke_checks()}
    assert plan["narrate"]["usd"] is None and plan["transcribe"]["usd"] is None
    line = smoke.smoke_spend([c for c in plan.values() if not c["blocked"]])
    assert line.startswith("about $0.") and "plus 6 characters and about a second of sound" in line
    assert "ELEVENLABS_COST_PER_1K" in line
    # Without a voice anywhere, the narration cannot run
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", "")
    pl.configure()
    assert "No voice" in {c["id"]: c for c in smoke.smoke_checks()}["narrate"]["blocked"]


def test_without_yes_the_command_prints_the_plan_and_calls_nothing(monkeypatch, capsys, tmp_path):
    not_signed_in(monkeypatch, tmp_path)
    calls = Calls(monkeypatch)
    code, out = run_cli(monkeypatch, capsys, "--smoke")
    assert code == 0 and calls.made == []
    for service in ("Claude", "fal.ai", "ElevenLabs", "YouTube", "Instagram"):
        assert service in out
    assert "not ready: FAL_KEY" in out and "not ready: Not signed in to YouTube" in out
    assert "Planned spend:" in out and "Nothing was called. Add --yes" in out


def test_with_yes_each_service_is_called_once_and_the_spend_is_recorded(monkeypatch, capsys, tmp_path):
    everything_set_up(monkeypatch, tmp_path)
    calls = Calls(monkeypatch)
    code, out = run_cli(monkeypatch, capsys, "--smoke", "--yes")
    assert code == 0, out
    assert calls.made == ["claude", "assistant", "fal_upload", "fal", "narrate", "transcribe", "youtube", "instagram",
                          "blender"]
    assert "8 of 8 calls answered. Spent:" in out and "✗" not in out
    assert "✓ Blender: Blender 4.5.18 LTS rendered a frame on Test Graphics" in out
    request = calls.requests[0]   # a turn's request: its instructions, every tool, none to be used
    assert request["model"] == "claude-opus-5-5" and request["tool_choice"] == {"type": "none"}
    assert len(request["tools"]) == len(pl.ASSIST_TOOLS) and request["system"][0]["text"] == pl.assistant.system_text()
    assert request["messages"][0]["content"].startswith("This is a connection check")
    assert "✓ Assistant: claude-opus-5-5 took the request with" in out and "streamed its answer “ok”" in out
    assert "✓ Claude: claude-sonnet-5-5 answered" in out
    assert "✓ fal.ai: fal-ai/birefnet answered with a picture" in out
    assert "303 bytes of sound, 0.9 s with word timings" in out and "heard “Hello.”" in out
    assert "signed in as Test Channel" in out and "@tester, 2 of 25 posts used today" in out
    entries = smoke_entries()
    assert [e["service"] for e in entries] == ["Claude", "Claude", "fal.ai", "ElevenLabs", "ElevenLabs"]
    assert entries[0]["usd"] == 0.0002 and entries[1]["model"] == "claude-opus-5-5" and entries[2]["usd"] == 0.01
    assert entries[3]["characters"] == 6 and entries[4]["seconds"] == 0.9 and entries[4]["model"] == "scribe_v1"
    assert all("project" not in e for e in entries) and costs.ledger_path(None) == tmp_path / "projects" / "costs.json"


def test_a_failing_service_does_not_stop_the_others_and_the_exit_code_says_so(monkeypatch, capsys, tmp_path):
    everything_set_up(monkeypatch, tmp_path)
    calls = Calls(monkeypatch, fail={"fal", "youtube"})
    code, out = run_cli(monkeypatch, capsys, "--smoke", "--yes")
    assert code == 1
    assert calls.made == ["claude", "assistant", "fal_upload", "fal", "narrate", "transcribe", "youtube", "instagram",
                          "blender"]
    assert "✗ fal.ai: RuntimeError: fal refused the request (401)" in out and "✗ YouTube: RuntimeError" in out
    assert "6 of 8 calls answered, 2 failed." in out
    assert [e["service"] for e in smoke_entries()] == ["Claude", "Claude", "ElevenLabs", "ElevenLabs"]   # a refused call is not billed


def test_the_transcription_is_skipped_when_the_narration_made_no_sound(monkeypatch, capsys, tmp_path):
    everything_set_up(monkeypatch, tmp_path)
    calls = Calls(monkeypatch, fail={"narrate"})
    code, out = run_cli(monkeypatch, capsys, "--smoke", "--yes", "--only", "narrate,transcribe")
    assert code == 1 and calls.made == ["narrate"]
    assert "✗ ElevenLabs: RuntimeError: narrate refused" in out
    assert "– ElevenLabs: the narration check made no sound to transcribe" in out
    assert "0 of 2 calls answered, 1 failed, 1 skipped." in out and smoke_entries() == []


def test_only_picks_the_checks_and_an_unknown_one_is_refused(monkeypatch, capsys, tmp_path):
    everything_set_up(monkeypatch, tmp_path)
    calls = Calls(monkeypatch)
    code, out = run_cli(monkeypatch, capsys, "--smoke", "--yes", "--only", "youtube, instagram")
    assert code == 0 and calls.made == ["youtube", "instagram"]
    assert "2 of 2 calls answered. Spent: nothing (these calls are free)." in out and "Claude" not in out
    code, out = run_cli(monkeypatch, capsys, "--smoke", "--only", "tiktok")
    assert code == 2 and calls.made == ["youtube", "instagram"] and "Unknown check: tiktok" in out


def test_nothing_runs_before_any_setup_and_a_check_that_is_not_ready_is_counted(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "")
    not_signed_in(monkeypatch, tmp_path)
    calls = Calls(monkeypatch)
    code, out = run_cli(monkeypatch, capsys, "--smoke", "--yes")
    assert code == 1 and calls.made == [] and "Nothing can be checked yet" in out
    everything_set_up(monkeypatch, tmp_path)   # (keeps the empty keys: only fal.ai, YouTube and Instagram can run)
    code, out = run_cli(monkeypatch, capsys, "--smoke", "--yes")
    assert code == 0 and calls.made == ["fal_upload", "fal", "youtube", "instagram", "blender"]
    assert "4 of 4 calls answered, 4 not ready. Spent: about $0.01." in out
