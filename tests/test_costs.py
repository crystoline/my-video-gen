"""What each video has cost: every paid call is recorded in the project's costs.json, totalled per video and per
job, and the estimates use the measured Claude amounts once there are some."""
from __future__ import annotations

import os
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

import pipeline as pl
from helpers import H, needs_ffmpeg, new_project, project, run_job


def clear_costs():
    for path in [pl.ledger_path(None)] + list(pl.PROJECTS_DIR.glob(f"*/{pl.COSTS_FILE}")):
        path.unlink(missing_ok=True)


@pytest.fixture(autouse=True)
def no_costs_left_behind():
    """Each test starts with no recorded calls (earlier tests narrate and generate with fakes), and none outlive
    it, since recorded Claude calls change every later estimate."""
    clear_costs()
    yield
    clear_costs()


def usage(inp=0, out=0, write=0, read=0, searches=0):
    return SimpleNamespace(input_tokens=inp, output_tokens=out, cache_creation_input_tokens=write,
                           cache_read_input_tokens=read, server_tool_use=SimpleNamespace(web_search_requests=searches))


def response(text="", stop="end_turn", blocks=(), **counts):
    content = [SimpleNamespace(type=b) for b in blocks] + ([SimpleNamespace(type="text", text=text)] if text else [])
    return SimpleNamespace(stop_reason=stop, stop_details=None, content=content, usage=usage(**counts))


class FakeClient:
    """Stands in for anthropic.Anthropic(): returns the given responses in order."""
    def __init__(self, *responses):
        self.responses, self.messages = list(responses), self

    def create(self, **request):
        return self.responses.pop(0)


def fake_client(monkeypatch, client: FakeClient) -> None:
    monkeypatch.setattr(pl, "anthropic_client", lambda: client)


class Answer(BaseModel):
    value: int


def counts(**given):
    base = {"input_tokens": 0, "output_tokens": 0, "cache_write_tokens": 0, "cache_write_1h_tokens": 0,
            "cache_read_tokens": 0, "searches": 0}
    return dict(base, **given)


def test_claude_prices_cover_tokens_cache_and_web_searches():
    assert pl.claude_usd("claude-sonnet-5-5", counts(input_tokens=1_000_000, output_tokens=100_000, searches=3)) \
        == pytest.approx(2 + 1 + 0.03)
    # 5-minute cache writes at their rate, 1-hour ones at twice the input rate, reads at the cache-read rate
    assert pl.claude_usd("claude-sonnet-5-5", counts(cache_write_tokens=200_000, cache_write_1h_tokens=100_000,
                                                     cache_read_tokens=1_000_000)) == pytest.approx(0.25 + 0.4 + 0.1)
    assert pl.claude_usd("claude-opus-5-5", counts(output_tokens=1_000_000)) == pytest.approx(20)
    assert pl.claude_usd("claude-haiku-5-5", counts(input_tokens=200_000)) == pytest.approx(0.1), \
        "Haiku costs five times more above 100,000 prompt tokens"
    assert pl.claude_usd("claude-future-9", counts(input_tokens=1000)) is None


def test_a_claude_call_is_charged_to_the_project_even_when_refused(monkeypatch, tmp_path):
    P = tmp_path / "video"
    fake_client(monkeypatch, FakeClient(
        response('{"value": 3}', inp=1000, out=500), response(stop="refusal", inp=400, out=10)))
    with pl.charged_to(P, "job1"):
        assert pl.claude_json("claude-sonnet-5-5", "system", "prompt", Answer, task="chapters").value == 3
        with pytest.raises(RuntimeError, match="declined"):
            pl.claude_json("claude-sonnet-5-5", "system", "prompt", Answer, task="chapters")
    first, refused = pl.load_costs(P)
    assert first == dict(first, service="Claude", task="chapters", what="Chapters", model="claude-sonnet-5-5",
                         input_tokens=1000, output_tokens=500, job="job1")
    assert first["usd"] == pytest.approx((1000 * 2 + 500 * 10) / 1e6) and "searches" not in first
    assert refused["usd"] == pytest.approx((400 * 2 + 10 * 10) / 1e6)


def test_research_records_its_continued_requests_as_one_call(monkeypatch, tmp_path):
    P = tmp_path / "video"
    fake_client(monkeypatch, FakeClient(
        response(stop="pause_turn", blocks=["server_tool_use"] * 2, inp=100, out=50, searches=2),
        response("notes", blocks=["server_tool_use"], inp=200, out=100, searches=1)))
    with pl.charged_to(P):
        assert pl.claude_research("claude-opus-5-5", "system", "prompt", 8) == ("notes", 3)
    [entry] = pl.load_costs(P)
    assert (entry["task"], entry["searches"], entry["input_tokens"], entry["output_tokens"]) == ("research", 3, 300, 150)
    assert entry["usd"] == pytest.approx((300 * 4 + 150 * 20) / 1e6 + 3 * 0.01)


def test_calls_outside_a_video_go_to_the_projects_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(pl, "PROJECTS_DIR", tmp_path)
    fake_client(monkeypatch, FakeClient(response('{"value": 1}', inp=10, out=10)))
    pl.claude_json("claude-sonnet-5-5", "system", "prompt", Answer, task="topics")
    assert [e["task"] for e in pl.load_costs(None)] == ["topics"] and (tmp_path / "costs.json").exists()


def test_the_command_line_charges_the_video_and_says_what_it_cost(monkeypatch, tmp_path):
    logs = []
    monkeypatch.setattr(pl, "LOG_HOOKS", [logs.append])

    def steps(project, topic, args):   # a run that pays for something, then fails
        pl.record_cost("fal.ai", "image", "1 AI image", usd=0.03)
        raise RuntimeError("render failed")
    monkeypatch.setattr(pl, "run_steps", steps)
    with pytest.raises(RuntimeError, match="render failed"):
        pl.process(tmp_path / "video", "Topic", SimpleNamespace())
    assert [e["usd"] for e in pl.load_costs(tmp_path / "video")] == [0.03]
    assert logs[-1].endswith("Spent on this video so far: $0.03: fal.ai $0.03 (1 call)")


def test_recording_never_stops_the_work(tmp_path, monkeypatch):
    logs = []
    monkeypatch.setattr(pl, "LOG_HOOKS", [logs.append])
    (tmp_path / "costs.json").mkdir()   # something that cannot be read or written as the ledger
    pl.record_cost("fal.ai", "image", "1 AI image", usd=0.03, project=tmp_path)
    assert any("could not be recorded" in line for line in logs)
    assert pl.load_costs(tmp_path) == []


def test_totals_name_each_service_and_price_narration_when_asked(monkeypatch):
    entries = [{"service": "Claude", "task": "research", "usd": 0.15, "searches": 8},
               {"service": "Claude", "task": "write", "usd": 0.06},
               {"service": "fal.ai", "task": "image", "usd": 0.1, "count": 4},
               {"service": "ElevenLabs", "task": "narrate", "characters": 1000}]
    s = pl.cost_summary(entries)
    assert (s["usd"], s["characters"], s["searches"], s["calls"]) == (0.31, 1000, 8, 4)
    assert pl.describe_costs(s) == "$0.31: Claude $0.21 (2 calls, 8 web searches), fal.ai $0.10 (1 call) " \
                                   "and 1,000 ElevenLabs characters"
    assert [t["label"] for t in s["tasks"]] == ["Fact-check research (with web search)", "AI images",
                                                 "Writing the script", "Narration"]
    monkeypatch.setattr(pl, "ELEVENLABS_COST_PER_1K", 0.2)
    s = pl.cost_summary(entries)
    assert s["usd"] == pytest.approx(0.51)
    assert pl.describe_costs(s) == "$0.51: Claude $0.21 (2 calls, 8 web searches), ElevenLabs $0.20 " \
                                   "(1,000 characters), fal.ai $0.10 (1 call)"
    assert pl.describe_costs(pl.cost_summary([])) == ""
    assert pl.describe_costs(pl.cost_summary([{"service": "Claude", "task": "pick", "usd": 0.002}])) \
        == "under $0.01: Claude under $0.01 (1 call)"


def test_a_job_says_what_it_spent_and_the_video_keeps_the_total(client, fakes, monkeypatch):
    slug, P = new_project(client)
    plan = '{"chapters": [{"scene": 0, "title": "Opening"}, {"scene": 2, "title": "The answer"}]}'
    fake_client(monkeypatch, FakeClient(response(plan, inp=3000, out=200)))
    j = run_job(client, slug, action="chapters")
    usd = (3000 * 2 + 200 * 10) / 1e6
    assert any(line.endswith("Spent on this job: $0.01: Claude $0.01 (1 call)") for line in j["lines"])
    [entry] = pl.load_costs(P)
    assert entry["job"] == j["id"] and entry["usd"] == pytest.approx(usd)
    costs = project(client, slug)["costs"]
    assert costs["calls"] == 1 and costs["tasks"][0]["label"] == "Chapters" and costs["usd"] == round(usd, 2)
    total = client.get("/api/costs").get_json()
    assert total["videos"]["calls"] == 1 and total["outside"]["calls"] == 0


def test_estimates_use_the_measured_claude_amounts(client, fakes, monkeypatch):
    slug, P = new_project(client)
    os.environ["ANTHROPIC_MODEL"] = "claude-haiku-5-5"   # a model no other test records calls for
    pl.configure()
    r = client.post(f"/api/projects/{slug}/estimate", json={"action": "chapters"}, headers=H).get_json()
    assert r["usd"] == 0.01, "a guess until a call is recorded"
    for usd in (0.02, 0.04):
        pl.record_cost("Claude", "chapters", "Chapters", usd=usd, project=P, model="claude-haiku-5-5")
    pl.record_cost("Claude", "chapters", "Chapters", usd=0.5, project=P, model="claude-opus-5-5")   # another model
    r = client.post(f"/api/projects/{slug}/estimate", json={"action": "chapters"}, headers=H).get_json()
    assert r["usd"] == 0.03


def test_narration_is_priced_in_estimates_once_a_price_is_set(client, fakes):
    slug, P = new_project(client)
    chars = sum(len(s["narration"].strip()) for s in project(client, slug)["script"]["scenes"])
    os.environ["ELEVENLABS_COST_PER_1K"] = "0.2"
    pl.configure()
    e = client.post(f"/api/projects/{slug}/estimate", json={"action": "voiceover"}, headers=H).get_json()
    usd = round(chars / 1000 * 0.2, 2)
    assert e["usd"] == usd and e["text"] == f"• ElevenLabs: narrate 4 scenes ({chars:,} characters, about ${usd:.2f})\n" \
                                            f"Estimated spend: about ${usd:.2f}"


@needs_ffmpeg
def test_narration_is_recorded_in_characters(client, fakes):
    slug, P = new_project(client)
    script = project(client, slug)["script"]
    j = run_job(client, slug, action="voiceover")
    entries = pl.load_costs(P)
    assert [e["characters"] for e in entries] == [len(s["narration"].strip()) for s in script["scenes"]]
    assert {e["service"] for e in entries} == {"ElevenLabs"} and all(e["job"] == j["id"] for e in entries)
    assert any(f"{sum(e['characters'] for e in entries):,} ElevenLabs characters" in line for line in j["lines"])
