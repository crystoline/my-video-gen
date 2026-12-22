"""The Assistant (docs/ASSISTANT_PRD.md): its thread routes, the turn loop against a fake Claude (what is sent,
what the tools return, how a turn ends), what each turn costs, and what the dock is shown."""
from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import pipeline as pl
import webui as wu
from helpers import (H, FakeAnthropic, FakeResponse, fake_usage, new_project, png_bytes, project, run_job,
                     say, use, wait)
from test_ai import fal  # noqa: F401  (the fake fal.ai)


@pytest.fixture()
def on(monkeypatch):
    monkeypatch.setenv("ASSISTANT", "on")
    pl.configure()


def claude_answers(monkeypatch, *responses) -> FakeAnthropic:
    fake = FakeAnthropic(*responses)
    monkeypatch.setattr(pl, "anthropic_client", lambda: fake)
    return fake


def new_thread(client, slug=None) -> str:
    r = client.post("/api/assistant/threads" + (f"?project={slug}" if slug else ""), json={}, headers=H)
    assert r.status_code == 200, r.get_json()
    return r.get_json()["id"]


def ask(client, tid, text, slug=None, context=None, want="done") -> dict:
    q = f"?project={slug}" if slug else ""
    r = client.post(f"/api/assistant/threads/{tid}/messages{q}", json={"text": text, "context": context or {}}, headers=H)
    assert r.status_code == 200, r.get_json()
    wait(client, r.get_json()["job"]["id"], want)
    return client.get(f"/api/assistant/threads/{tid}{q}").get_json()


def turn_of(view) -> dict:
    return [i for i in view["items"] if i["type"] == "turn"][-1]


def test_off_by_default_answers_404(client):
    assert client.get("/api/status").get_json()["assistant"] == {"on": False, "model": "claude-opus-5-5", "chips": True}
    assert client.get("/api/assistant/threads").status_code == 404
    assert client.post("/api/assistant/threads", json={}, headers=H).status_code == 404


def test_settings_switch_it_on_and_check_values(client):
    r = client.put("/api/settings", json={"ASSISTANT": "on", "ASSISTANT_EFFORT": "high", "ASSISTANT_MAX_STEPS": 8}, headers=H)
    assert r.status_code == 200, r.get_json()
    st = r.get_json()
    assert st["assistant"]["on"] is True
    assert st["settings"]["ASSISTANT_EFFORT"] == "high" and st["settings"]["ASSISTANT_MAX_STEPS"] == 8
    assert "ASSISTANT=on" in wu.ENV_PATH.read_text(encoding="utf-8")
    bad = client.put("/api/settings", json={"ASSISTANT_EFFORT": "max"}, headers=H)
    assert bad.status_code == 400 and "ASSISTANT_EFFORT" in bad.get_json()["error"]
    assert client.get("/api/status").get_json()["settings"]["ASSISTANT_EFFORT"] == "high"


def test_general_threads_new_list_rename_delete(client, on):
    tid = new_thread(client)
    assert (pl.ASSISTANT_DIR / f"{tid}.json").exists()
    listed = client.get("/api/assistant/threads").get_json()["threads"]
    assert [t["id"] for t in listed][:1] == [tid] and listed[0]["title"] == "New thread"
    r = client.patch(f"/api/assistant/threads/{tid}", json={"title": "  Ideas   for March "}, headers=H)
    assert r.get_json()["title"] == "Ideas for March"
    assert client.patch(f"/api/assistant/threads/{tid}", json={"title": " "}, headers=H).status_code == 400
    assert client.get("/api/assistant/threads/t000000000000").status_code == 404
    assert client.get("/api/assistant/threads/..%2F..%2Fsecrets").status_code == 404
    assert client.delete(f"/api/assistant/threads/{tid}", headers=H).status_code == 200
    assert not (pl.ASSISTANT_DIR / f"{tid}.json").exists()


def test_a_turn_reads_the_brief_and_answers(client, fakes, on, monkeypatch):
    slug, p = new_project(client, "Assistant brief topic")
    fake = claude_answers(monkeypatch,
                          FakeResponse(say("Let me read it."), use("project_brief", "tu1", project=""), stop="tool_use"),
                          FakeResponse(say("It is about **light**: four scenes, about a minute."),
                                       usage=fake_usage(3000, 120)))
    tid = new_thread(client, slug)
    assert (p / "assistant" / f"{tid}.json").exists()
    view = ask(client, tid, "What is this video about?", slug,
               {"route": f"#/p/{slug}/script", "where": "the Script tab", "scene": 2})

    first, second = fake.requests
    assert first["model"] == "claude-opus-5-5" and first["output_config"] == {"effort": "medium"}
    assert first["fallbacks"] == "default"
    assert first["betas"] == ["server-side-fallback-2026-07-01", "thinking-binding-controls-2026-08-01"]
    assert first["thinking"] == {"type": "adaptive", "block_binding": {"prefix_mismatch_behavior": "drop_block"}}
    assert "tool_choice" not in first and first["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
    tools = {t["name"]: t for t in first["tools"]}
    assert {"list_projects", "project_brief", "scene_details", "open_page"} <= set(tools)
    assert not any("strict" in t for t in first["tools"]), "no strict tools: the API refuses their grammar as too large"
    assert tools["project_brief"]["input_schema"]["additionalProperties"] is False
    assert slug in first["system"][-1]["text"]
    user, note = first["messages"]
    assert user == {"role": "user", "content": [{"type": "text", "text": "What is this video about?"}]}
    assert note["role"] == "system" and "the Script tab" in note["content"] and "Scene 2 is selected" in note["content"]
    result = second["messages"][-1]["content"][0]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "tu1" and not result.get("is_error")
    assert "Title for Assistant brief topic" in result["content"]
    assert "Scene 1 (0:00" in result["content"] and "This is narration number 0 for the test video." in result["content"]
    assert "Scene 4 (" in result["content"]

    kinds = [i["type"] for i in view["items"]]
    assert kinds == ["user", "assistant", "tool", "assistant", "turn"]
    assert view["items"][2]["says"] == "Reading the brief of this video" and view["items"][2]["done"]
    assert view["title"] == "What is this video about?"
    turn = turn_of(view)
    assert turn["status"] == "done" and turn["model"] == "claude-opus-5-5" and not turn["fallback"]
    # two requests at claude-opus-5-5's rates: (1000 x 4 + 200 x 20) + (3000 x 4 + 120 x 20) per million
    assert turn["usd"] == pytest.approx(0.008 + 0.0144)
    charged = [e for e in pl.load_costs(p) if e["task"] == "assistant"]
    assert len(charged) == 2 and all(e["what"] == "Assistant" and e["model"] == "claude-opus-5-5" for e in charged)
    assert client.get(f"/api/assistant/threads?project={slug}").get_json()["threads"][0]["usd"] == pytest.approx(0.0224)
    # the turn is not one of the video's jobs, and chatting does not change it
    assert all(j["action"] != "assistant" for j in client.get("/api/jobs").get_json())
    assert not any(j.get("action") == "assistant" for j in wu.job_history(slug))


def test_open_page_checks_the_route_and_the_view_links_it(client, fakes, on, monkeypatch):
    slug, _ = new_project(client, "Assistant open page topic")
    claude_answers(monkeypatch,
                   FakeResponse(use("open_page", "a", route=f"#/p/{slug}/visuals", label="the Visuals tab"),
                                use("open_page", "b", route="https://example.org", label="elsewhere"),
                                use("open_page", "c", route="#/p/no-such-video/script", label="nothing"), stop="tool_use"),
                   FakeResponse(say("Opened the Visuals tab.")))
    tid = new_thread(client, slug)
    view = ask(client, tid, "Show me the visuals", slug)
    tools = [i for i in view["items"] if i["type"] == "tool"]
    assert tools[0]["open"] == {"route": f"#/p/{slug}/visuals", "label": "the Visuals tab"} and not tools[0]["error"]
    assert "is not a page of the app" in tools[1]["error"] and "open" not in tools[1]
    assert tools[2]["error"] and "open" not in tools[2]


def test_scene_details_numbers_scenes_from_one(client, fakes, on, monkeypatch):
    slug, _ = new_project(client, "Assistant scene topic")
    fake = claude_answers(monkeypatch,
                          FakeResponse(use("scene_details", "a", project=slug, scene=4),
                                       use("scene_details", "b", project="", scene=9), stop="tool_use"),
                          FakeResponse(say("Scene 4 is the last.")))
    ask(client, new_thread(client, slug), "Tell me about scene 4", slug)
    ok, bad = fake.requests[1]["messages"][-1]["content"]
    assert '"scene":4' in ok["content"] and "narration number 3" in ok["content"]
    assert bad["is_error"] and "scenes 1 to 4" in bad["content"]


def test_a_general_thread_asks_which_video(client, fakes, on, monkeypatch):
    slug, _ = new_project(client, "Assistant general topic")
    fake = claude_answers(monkeypatch,
                          FakeResponse(use("project_brief", "a", project=""), use("list_projects", "b"), stop="tool_use"),
                          FakeResponse(say("You have a few videos.")))
    ask(client, new_thread(client), "Which videos do I have?")
    which, listing = fake.requests[1]["messages"][-1]["content"]
    assert which["is_error"] and "Which video?" in which["content"]
    assert f'"slug":"{slug}"' in listing["content"]
    assert "general thread" in fake.requests[0]["system"][-1]["text"]


def test_max_steps_stops_and_asks_for_a_summary(client, on, monkeypatch):
    monkeypatch.setenv("ASSISTANT_MAX_STEPS", "2")
    pl.configure()
    fake = claude_answers(monkeypatch, *[FakeResponse(use("list_projects", f"u{k}"), stop="tool_use") for k in range(2)],
                          FakeResponse(say("I looked twice; listing them again is left.")))
    view = ask(client, new_thread(client), "Keep looking")
    assert len(fake.requests) == 3
    last = fake.requests[2]
    assert last["tool_choice"] == {"type": "none"}
    assert last["messages"][-1]["role"] == "system" and "used its 2 tool calls" in last["messages"][-1]["content"]
    turn = turn_of(view)
    assert turn["status"] == "max_steps" and turn["steps"] == 2


def test_a_fallback_answer_is_priced_per_attempt_and_named(client, fakes, on, monkeypatch):
    slug, p = new_project(client, "Assistant fallback topic")
    iterations = [SimpleNamespace(type="message", model="claude-opus-5-5", input_tokens=1000, output_tokens=50,
                                  cache_creation_input_tokens=0, cache_read_input_tokens=0, cache_creation=None),
                  SimpleNamespace(type="fallback_message", model="claude-sonnet-5-5", input_tokens=1000, output_tokens=300,
                                  cache_creation_input_tokens=0, cache_read_input_tokens=0, cache_creation=None)]
    fake = claude_answers(monkeypatch,
                          FakeResponse({"type": "thinking", "thinking": "declined attempt", "signature": "s1"},
                                       {"type": "fallback", "from": {"model": "claude-opus-5-5"},
                                        "to": {"model": "claude-sonnet-5-5"},
                                        "trigger": {"type": "refusal", "category": "cyber"}},
                                       say("Here is how gravity works."), model="claude-sonnet-5-5",
                                       usage=fake_usage(2000, 350, iterations=iterations)),
                          FakeResponse(say("Sure.")))
    tid = new_thread(client, slug)
    view = ask(client, tid, "Explain gravity for kids", slug)
    assert [i["type"] for i in view["items"]] == ["user", "notice", "assistant", "turn"]
    assert view["items"][1]["text"].startswith("claude-sonnet-5-5 answered")
    turn = turn_of(view)
    assert turn["model"] == "claude-sonnet-5-5" and turn["fallback"]
    charged = {e["model"]: e["usd"] for e in pl.load_costs(p) if e["task"] == "assistant"}
    assert charged == {"claude-opus-5-5": pytest.approx(0.005), "claude-sonnet-5-5": pytest.approx(0.005)}
    assert turn["usd"] == pytest.approx(0.01)
    ask(client, tid, "Thanks", slug)
    sent = fake.requests[1]["messages"][2]
    assert sent["role"] == "assistant" and [b["type"] for b in sent["content"]] == ["fallback", "text"]
    stored = pl.thread_load(slug, tid)["messages"][2]["content"]
    assert [b["type"] for b in stored] == ["thinking", "fallback", "text"]   # the thread itself is never edited


def test_a_refusal_and_a_cut_off_answer_say_so(client, on, monkeypatch):
    claude_answers(monkeypatch, FakeResponse(stop="refusal", explanation="This touches a restricted topic."),
                   FakeResponse(say("The first half of a long"), stop="max_tokens"))
    tid = new_thread(client)
    view = ask(client, tid, "Something it will not do")
    assert turn_of(view)["status"] == "refusal" and turn_of(view)["note"] == "This touches a restricted topic."
    assert [m["role"] for m in pl.thread_load(None, tid)["messages"]] == ["user", "system"]   # nothing empty kept
    view = ask(client, tid, "Something long")
    assert turn_of(view)["status"] == "max_tokens"


def test_a_failed_request_leaves_the_thread_ready_for_the_next_message(client, on, monkeypatch):
    fake = claude_answers(monkeypatch, RuntimeError("connection reset"), FakeResponse(say("Back again.")))
    tid = new_thread(client)
    view = ask(client, tid, "First try", want="failed")
    assert turn_of(view)["status"] == "failed" and "connection reset" in turn_of(view)["note"]
    view = ask(client, tid, "Second try")
    sent = fake.requests[1]["messages"]
    assert [m["role"] for m in sent] == ["user", "user", "system"]   # the unanswered note is gone
    assert [m["content"][0]["text"] for m in sent[:2]] == ["First try", "Second try"]
    assert [i["type"] for i in view["items"]] == ["user", "turn", "user", "assistant", "turn"]


def test_a_model_without_system_messages_gets_the_note_in_the_user_message(client, on, monkeypatch):
    refused = RuntimeError("messages.1: role 'system' is not supported on this model")
    refused.status_code = 400
    monkeypatch.setattr(pl.assistant, "_assist_unsupported", set())
    fake = claude_answers(monkeypatch, refused, FakeResponse(say("Hello.")))
    view = ask(client, new_thread(client), "Hi", context={"where": "the Videos page", "route": "#/"})
    assert turn_of(view)["status"] == "done"
    sent = fake.requests[1]["messages"]
    assert [m["role"] for m in sent] == ["user"]
    assert sent[0]["content"][-1]["text"].startswith("<app-note>Now:") and "the Videos page" in sent[0]["content"][-1]["text"]
    assert [i["type"] for i in view["items"]] == ["user", "assistant", "turn"]   # the note is not shown


def test_a_busy_thread_refuses_a_second_message_and_stop_ends_the_turn(client, on, monkeypatch):
    import threading
    monkeypatch.setenv("ASSISTANT_STREAM", "off")   # (a streamed answer stops where it is: see the streaming tests)
    pl.configure()
    release, asked = threading.Event(), threading.Event()

    def slow(request):
        asked.set()
        release.wait(10)
        return FakeResponse(use("list_projects", "x"), stop="tool_use")

    claude_answers(monkeypatch, slow)
    tid = new_thread(client)
    r = client.post(f"/api/assistant/threads/{tid}/messages", json={"text": "Look"}, headers=H)
    job_id = r.get_json()["job"]["id"]
    again = client.post(f"/api/assistant/threads/{tid}/messages", json={"text": "Again"}, headers=H)
    assert again.status_code == 409
    assert client.get(f"/api/assistant/threads/{tid}").get_json()["job"]["id"] == job_id
    assert client.delete(f"/api/assistant/threads/{tid}", headers=H).status_code == 409
    assert asked.wait(10)   # Stop while Claude is answering: the request finishes, its tool call does not run
    assert client.post(f"/api/assistant/threads/{tid}/stop", headers=H).get_json() == {"stopping": True}
    release.set()
    wait(client, job_id)
    view = client.get(f"/api/assistant/threads/{tid}").get_json()
    assert turn_of(view)["status"] == "stopped"
    tool = [i for i in view["items"] if i["type"] == "tool"][0]
    assert tool["error"] == "Not run: the creator pressed Stop."


def test_an_interrupted_turn_is_shown_as_such_and_settled(client, on, monkeypatch):
    t = pl.thread_new(None)
    t["messages"] = [{"role": "user", "content": [{"type": "text", "text": "Before the restart"}]},
                     {"role": "system", "content": "Now: then."},
                     {"role": "assistant", "content": [use("list_projects", "lost")]}]
    t["turns"] = [{"id": "gone", "start": 0, "end": None, "status": "running", "usd": 0.001}]
    pl.thread_update(None, t["id"], messages=t["messages"], turns=t["turns"])
    view = client.get(f"/api/assistant/threads/{t['id']}").get_json()
    assert turn_of(view)["status"] == "interrupted"
    fake = claude_answers(monkeypatch, FakeResponse(say("Picking up again.")))
    ask(client, t["id"], "Go on")
    sent = fake.requests[0]["messages"]
    assert [m["role"] for m in sent] == ["user", "system", "assistant", "user", "user", "system"]
    assert sent[3]["content"] == [{"type": "tool_result", "tool_use_id": "lost", "is_error": True,
                                   "content": "Not run: the turn ended before this tool ran."}]
    assert sent[4]["content"] == [{"type": "text", "text": "Go on"}]


def test_record_usage_without_iterations_is_one_entry(monkeypatch, tmp_path):
    recorded = []
    monkeypatch.setattr(pl.costs, "record_cost", lambda *a, **k: recorded.append((a, k)))
    usd = pl.record_usage("claude-opus-5-5", "write", [SimpleNamespace(usage=fake_usage(1_000_000, 0))])
    assert usd == pytest.approx(4.0) and len(recorded) == 1 and recorded[0][1]["model"] == "claude-opus-5-5"
    assert pl.record_usage("claude-opus-5-5", "write", [SimpleNamespace(usage=None)]) is None
    assert pl.record_usage("claude-unknown", "write", [SimpleNamespace(usage=fake_usage())]) is None


def test_the_dock_is_served_and_the_page_has_its_places(client):
    page = client.get("/").get_data(as_text=True)
    assert 'id="assistant-toggle"' in page and '<aside id="assistant"' in page and "/static/assistant.css" in page
    assert page.index('<main id="app">') < page.index('<aside id="assistant"')   # beside the routed view, not in it
    assert client.get("/static/assistant.js").status_code == 200
    assert client.get("/static/assistant.css").status_code == 200


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is not installed")
def test_the_dock_passes_its_node_test():
    """webui/assistant.js on a stand-in DOM: mounting outside #app, following the page, sending, the working row,
    the safe Markdown, turn endings and the unread badge."""
    root = Path(pl.__file__).resolve().parent
    r = subprocess.run(["node", "--test", str(root / "webui" / "tests" / "assistant.test.mjs")], capture_output=True,
                       text=True, cwd=root)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-3000:]


def test_open_page_knows_an_animation_has_only_the_editor_and_log():
    class Host:
        def call(self, method, path, data=None):
            return [{"slug": "ani", "kind": "animation"}, {"slug": "vid", "kind": "video"}]

    assert pl.page_route(Host(), "#/p/ani/editor") == "#/p/ani/editor"
    assert pl.page_route(Host(), "#/p/vid/visuals") == "#/p/vid/visuals"
    assert pl.page_route(Host(), "#/settings/assistant") == "#/settings/assistant"
    for bad, why in (("#/p/ani/visuals", "only the editor and log"), ("#/p/gone/script", "no video gone"),
                     ("#/p/vid/secrets", "has the tabs"), ("javascript:alert(1)", "not a page")):
        with pytest.raises(pl.AssistantError, match=why):
            pl.page_route(Host(), bad)


def think(text: str) -> dict:
    return {"type": "thinking", "thinking": text, "signature": "sig-" + text}


def thought(request) -> list[str]:
    """The thinking a request sends back, in order."""
    return [b["thinking"] for m in request["messages"] if m["role"] == "assistant" and isinstance(m["content"], list)
            for b in m["content"] if b["type"] == "thinking"]


def test_thinking_is_sent_back_only_with_the_instructions_and_tools_it_was_made_with(client, on, monkeypatch):
    fake = claude_answers(monkeypatch, *(FakeResponse(think(f"t{k}"), say(f"Answer {k}.")) for k in range(1, 7)))
    tid = new_thread(client)
    ask(client, tid, "One")
    ask(client, tid, "Two")
    assert thought(fake.requests[1]) == ["t1"]   # same instructions and tools: the thinking goes back
    path = pl.ASSISTANT_DIR / f"{tid}.json"
    saved = json.loads(path.read_text())
    first_answer = [m["role"] for m in saved["messages"]].index("assistant")
    assert set(saved["binding"]) == {"print", "since"} and saved["binding"]["since"] == first_answer
    del saved["binding"]   # a thread from before the binding, made with other instructions
    path.write_text(json.dumps(saved))
    ask(client, tid, "Three")
    assert thought(fake.requests[2]) == []   # left out: the API would refuse it as bound elsewhere
    ask(client, tid, "Four")
    assert thought(fake.requests[3]) == ["t3"]   # the thinking made since goes back
    monkeypatch.setattr(pl.assistant, "ASSIST_SYSTEM", pl.assistant.ASSIST_SYSTEM + " Changed.")
    ask(client, tid, "Five")
    assert thought(fake.requests[4]) == []   # the instructions changed (an update of the app)
    monkeypatch.setattr(pl.assistant, "assist_definitions",
                        lambda real=pl.assistant.assist_definitions: list(reversed(real())))
    ask(client, tid, "Six")
    assert thought(fake.requests[5]) == ["t5"]   # the same tools in another order are the same tools
    stored = pl.thread_load(None, tid)["messages"]
    assert [b["thinking"] for m in stored if m["role"] == "assistant" for b in m["content"]
            if b["type"] == "thinking"] == ["t1", "t2", "t3", "t4", "t5", "t6"]   # the thread itself is never edited
    assert all(len([m for m in r["messages"] if m["role"] == "assistant"]) == k for k, r in enumerate(fake.requests))


def test_thinking_the_api_drops_as_bound_elsewhere_is_not_sent_again(client, on, monkeypatch):
    dropped = FakeResponse(think("t2"), say("Answer 2."))
    dropped.input_transformations = [{"type": "thinking_dropped", "reason": "prefix_binding_mismatch",
                                      "path": "messages.1.content.0"},
                                     {"type": "something_new", "reason": "prefix_binding_mismatch"}]
    fake = claude_answers(monkeypatch, FakeResponse(think("t1"), say("Answer 1.")), dropped,
                          FakeResponse(think("t3"), say("Answer 3.")))
    tid = new_thread(client)
    ask(client, tid, "One")
    ask(client, tid, "Two")
    first, second = fake.requests[:2]
    assert second["thinking"] == {"type": "adaptive", "block_binding": {"prefix_mismatch_behavior": "drop_block"}}
    assert pl.ASSIST_BINDING_BETA in second["betas"] and thought(second) == ["t1"]
    assert pl.assistant.binding_drops(dropped) == 1
    ask(client, tid, "Three")
    assert thought(fake.requests[2]) == ["t2"]   # t1 was dropped: not sent again; t2 was made without it


def test_thinking_bound_elsewhere_is_left_out_and_the_request_sent_again(client, on, monkeypatch):
    bound = RuntimeError('messages.2.content.0: Invalid `signature` in `thinking` block. The block is bound to a different conversation. Remove the block, or set `thinking.block_binding.prefix_mismatch_behavior` to "drop_block".')
    bound.status_code = 400
    monkeypatch.setattr(pl.assistant, "_assist_unsupported", {("claude-opus-5-5", "thinking_binding")})
    fake = claude_answers(monkeypatch, FakeResponse(think("t1"), say("Answer 1.")), bound,
                          FakeResponse(think("t2"), say("Answer 2.")), FakeResponse(think("t3"), say("Answer 3.")))
    tid = new_thread(client)
    ask(client, tid, "One")
    view = ask(client, tid, "Two")
    assert turn_of(view)["status"] == "done" and len(fake.requests) == 3
    assert "thinking" not in fake.requests[1] and thought(fake.requests[1]) == ["t1"]
    assert thought(fake.requests[2]) == []   # sent again without the thinking made before
    assert ("claude-opus-5-5", "fallbacks") not in pl.assistant._assist_unsupported   # nothing else turned off
    ask(client, tid, "Three")
    assert thought(fake.requests[3]) == ["t2"]


def test_a_refused_thinking_binding_is_left_out_and_remembered(client, on, monkeypatch):
    refused = RuntimeError("thinking.block_binding: Extra inputs are not permitted")
    refused.status_code = 400
    monkeypatch.setattr(pl.assistant, "_assist_unsupported", set())
    fake = claude_answers(monkeypatch, refused, FakeResponse(say("Hello.")), FakeResponse(say("Again.")))
    tid = new_thread(client)
    ask(client, tid, "Hi")
    assert "thinking" in fake.requests[0] and pl.ASSIST_BINDING_BETA in fake.requests[0]["betas"]
    assert "thinking" not in fake.requests[1] and fake.requests[1]["betas"] == [pl.ASSIST_FALLBACK_BETA]
    ask(client, tid, "Hi again")
    assert "thinking" not in fake.requests[2]   # remembered for the model


def test_a_refused_optional_part_is_left_out_and_remembered(client, on, monkeypatch):
    refused = RuntimeError("fallbacks: this beta is not enabled for your organization")
    refused.status_code = 400
    other = RuntimeError("max_tokens: too large")
    other.status_code = 400
    monkeypatch.setattr(pl.assistant, "_assist_unsupported", set())
    fake = claude_answers(monkeypatch, refused, FakeResponse(say("Hello.")), FakeResponse(say("Again.")), other)
    tid = new_thread(client)
    assert turn_of(ask(client, tid, "Hi"))["status"] == "done"
    assert "fallbacks" in fake.requests[0] and "fallbacks" not in fake.requests[1]
    assert fake.requests[1]["betas"] == [pl.ASSIST_BINDING_BETA]
    assert fake.requests[1]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
    ask(client, tid, "Hi again")
    assert "fallbacks" not in fake.requests[2]   # remembered for the model
    view = ask(client, tid, "Once more", want="failed")
    assert turn_of(view)["status"] == "failed" and "max_tokens: too large" in turn_of(view)["note"]
    assert len(fake.requests) == 4   # any other 400 is the turn's error, not retried


# ----------------------------------------------------------------------------
# TASK-067: the read tools and the health check
# ----------------------------------------------------------------------------
def tool(slug, name, **args):
    """A tool run as a turn would run it; its result parsed when it is JSON."""
    text, bad = pl.run_tool(wu.ASSISTANT_HOST, slug, name, args)
    assert not bad, text
    try:
        return json.loads(text)
    except ValueError:
        return text


def tool_error(slug, name, **args) -> str:
    text, bad = pl.run_tool(wu.ASSISTANT_HOST, slug, name, args)
    assert bad, text
    return text


def planted_state(**more) -> dict:
    """A project's state as GET /api/projects/<slug> gives it, with one of each problem of the fix catalogue."""
    clip = {"kind": "video", "url": "/files/x/a.mp4", "chosen": "auto", "length": 3.0, "start": None, "end": None,
            "query": "rocket", "shots": []}
    picture = lambda chosen: {"kind": "image", "url": "/files/x/b.jpg", "chosen": chosen, "query": "moon", "shots": []}
    scenes = [{"narration": "A long first scene " * 6, "visual": {"source": "stock_video", "query": "rocket"}},
              {"narration": "", "seconds": 3, "visual": {"source": "nasa", "query": "moon"}},
              {"narration": "The moon is 300,000 km away.", "visual": {"source": "nasa", "query": "moon"}},
              {"narration": "Fourth.", "visual": {"source": "nasa", "query": "moon craters"}},
              {"narration": "Fifth.", "visual": {"source": "nasa", "query": "moon"}},
              {"narration": "Sixth.", "visual": {"source": "nasa", "query": "moon"}}]
    state = {
        "slug": "planted", "title": "Planted", "kind": "video", "minutes": 3.0, "target_minutes": 3,
        "script": {"scenes": scenes},
        "scene_info": [{"audio": {"state": "current"}, "asset": clip, "shot_plan": [{"seconds": 12.0, "loops": True}]},
                       {"audio": {"state": "silent"}, "asset": None, "shot_plan": []},
                       {"audio": {"state": "current"}, "asset": picture("auto"), "shot_plan": [{"seconds": 4.0, "loops": False}]},
                       {"audio": {"state": "current"}, "asset": picture("fallback"), "shot_plan": []},
                       {"audio": {"state": "current"}, "asset": picture(None), "shot_plan": []},
                       {"audio": {"state": "missing"}, "asset": None, "shot_plan": []}],
        "factcheck": {"issues": [{"scene": 2, "problem": "It is 384,400 km.", "fixed_narration": "The moon is 384,400 km away."},
                                 {"scene": None, "problem": "In a deleted scene", "fixed_narration": "x"}]},
        "video": "outdated", "video_changes": ["scene 3's narration"], "voice_todo": [], "visuals_ready": 4,
        "thumbnail_url": "/files/x/thumbnail.jpg", "thumbnail_outdated": True, "thumbnail_changes": ["the title"],
        "short": {"first": 0, "last": 3, "seconds": 75.0, "max_seconds": 60, "scene_seconds": [12.0, 3.0, 4.0, 2.0, 2.0, 2.0]},
        "youtube": {"url": "https://youtu.be/abc", "synthetic": False}, "uses_ai": True,
        "translations": {"languages": ["de", "fr"], "uploaded": {"de": "captions+title"}},
        "failure": {"label": "Re-voice scene 4", "status": "failed", "error": "ElevenLabs said no", "tab": "script",
                    "retry": {"action": "revoice", "scene": 3}},
        "setup": {"voiceover": ["Choose an ElevenLabs voice."], "build": ["Choose an ElevenLabs voice."], "upload": []},
    }
    state.update(more)
    return state


def test_the_health_check_finds_each_problem_of_the_catalogue_with_its_fixes():
    found = pl.health_findings(planted_state())
    assert [(f["code"], f["scene"]) for f in found] == [
        ("job_failed", 4), ("not_set_up", None), ("factcheck_issue", 3), ("clip_loops", 1), ("silent_no_visual", 2),
        ("fallback_visual", 4), ("provenance_missing", 5), ("no_visual", 6), ("render_outdated", None),
        ("thumbnail_outdated", None), ("short_long", None), ("ai_undisclosed", None), ("translations_missing", None)]
    by = {f["code"]: f for f in found}
    assert by["job_failed"]["fixes"][0] == {"tool": "run_action", "label": "Run “Re-voice scene 4” again",
                                            "args": {"project": "planted", "action": "revoice", "scene": 4}}
    assert by["job_failed"]["fixes"][1]["args"] == {"route": "#/p/planted/script", "label": "the script tab"}
    assert by["not_set_up"]["text"] == "Not set up (voiceover, build): Choose an ElevenLabs voice."
    assert [x["tool"] for x in by["factcheck_issue"]["fixes"]] == ["apply_factcheck_fix", "set_narration"]
    assert "384,400" in by["factcheck_issue"]["text"]
    assert by["clip_loops"]["text"] == "Scene 1 lasts 12.0 s but its clip lasts 3.0 s, so a clip plays more than once."
    assert [(x["tool"], x["args"]) for x in by["clip_loops"]["fixes"]] == [
        ("set_shots", {"project": "planted", "scene": 1, "shots": 2}), ("search_visuals", {"project": "planted", "scene": 1}),
        ("set_narration", {"project": "planted", "scene": 1})]
    assert by["render_outdated"]["text"] == "The render is outdated: scene 3's narration."
    assert by["render_outdated"]["fixes"][0]["args"]["action"] == "build"   # two scenes still have no visual
    assert "75 s" in by["short_long"]["text"] and "scenes 1 to 4" in by["short_long"]["text"]
    assert by["translations_missing"]["text"].endswith("in: fr.") and by["ai_undisclosed"]["fixes"] == []
    # Each one goes away when its problem does
    fine = planted_state(failure=None, setup={}, factcheck=None, video="ready", thumbnail_outdated=False, youtube=None,
                         short={"seconds": 40, "max_seconds": 60, "scene_seconds": []},
                         scene_info=[{"audio": {"state": "current"}, "asset": {"kind": "image", "url": "/f", "chosen": "you"},
                                      "shot_plan": [{"seconds": 4, "loops": False}]}] * 6)
    assert pl.health_findings(fine) == []
    assert [f["code"] for f in pl.health_findings(dict(fine, minutes=6.5))] == ["length_off"]
    assert pl.health_findings(dict(fine, minutes=6.5))[0]["fixes"][1]["args"] == {"project": "planted", "action": "rewrite", "minutes": 3}
    recorded_disclosure = dict(fine, youtube={"url": "u", "synthetic": True}, translations={"languages": []})
    assert pl.health_findings(recorded_disclosure) == [] and pl.health_findings(dict(recorded_disclosure, youtube={"url": "u"})) == []


def test_the_health_check_reads_a_planted_project(client, fakes, on, monkeypatch):
    monkeypatch.setenv("CAPTION_LANGUAGES", "de,fr")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", "")
    pl.configure()
    slug, p = new_project(client, "Health check topic")
    script = pl.load_json(p / "script.json")
    script["scenes"][0]["narration"] = " ".join(["word"] * 30)   # about 12 s
    script["scenes"][1].update(narration="", seconds=3)         # a silent pause
    pl.save_json(p / "script.json", script)
    (p / "assets").mkdir(exist_ok=True)
    manifest = []
    for i in range(4):
        path = p / "assets" / f"scene_{i:02d}.{'mp4' if i == 0 else 'jpg'}"
        path.write_bytes(b"x")
        manifest.append(None if i == 1 else {"kind": "video" if i == 0 else "image", "path": str(path), "seconds": 3,
                                             "source": "stock_video", "provider": "pexels", "chosen": "auto",
                                             "id": f"pexels-{i}", "query": "q"})
    pl.save_json(p / "assets.json", manifest)
    (p / "final.mp4").write_bytes(b"x")   # a render older than the narration it needs
    pl.save_json(p / "youtube.json", {"video_id": "abc", "url": "https://youtu.be/abc", "synthetic": True,
                                      "translations": {"de": "captions+title"}})
    state = client.get(f"/api/projects/{slug}").get_json()
    meta = pl.load_meta(p)
    pl.save_meta(p, dict(meta, minutes=state["minutes"]))   # on target, so the length is not a finding
    out = tool(slug, "health_check", project="")
    codes = [(f["code"], f["scene"]) for f in out["findings"]]
    assert codes[0] == ("not_set_up", None)
    assert out["findings"][0]["text"].startswith("Not set up (voiceover, build): Choose an ElevenLabs voice")
    assert [c for c in codes if c[0] != "not_set_up"] == [
        ("factcheck_issue", 3), ("clip_loops", 1), ("silent_no_visual", 2), ("render_outdated", None),
        ("translations_missing", None)]
    by = {f["code"]: f for f in out["findings"]}
    assert by["clip_loops"]["text"].startswith("Scene 1 lasts ") and "its clip lasts 3.0 s" in by["clip_loops"]["text"]
    assert by["clip_loops"]["fixes"][0]["args"] == {"project": slug, "scene": 1, "shots": 2}
    assert by["factcheck_issue"]["fixes"][0] == {"tool": "apply_factcheck_fix", "args": {"project": slug, "scene": 3},
                                                 "label": "Put the fact-checker's wording into scene 3"}
    assert by["render_outdated"]["fixes"][0]["args"]["action"] == "build"
    assert by["translations_missing"]["text"].endswith("in: fr.")
    # Fixed on the Script tab's terms: the fact-checker's wording put in, and the finding is gone
    script["scenes"][2]["narration"] = "Corrected scene two."
    pl.save_json(p / "script.json", script)
    assert "factcheck_issue" not in [f["code"] for f in tool(slug, "health_check", project="")["findings"]]


def test_the_read_tools_summarise_a_video(client, fakes, on, monkeypatch):
    slug, p = new_project(client, "Read tools topic")
    # The edit: none yet, then an animation with a title
    assert "has no edit yet" in tool(slug, "editor_summary", project="")
    r = client.post("/api/projects", json={"kind": "animation", "title": "Rover cartoon", "canvas": "9:16"}, headers=H)
    ani = r.get_json()["slug"]
    doc = client.get(f"/api/projects/{ani}/editor").get_json()["doc"]
    doc["clips"].append({"id": "t1", "track": "title", "text": "Mars", "start": 0, "len": 60, "preset": "fade"})
    assert client.put(f"/api/projects/{ani}/editor", json={"rev": doc["rev"], "doc": doc}, headers=H).status_code == 200
    ed = tool(None, "editor_summary", project=ani)
    assert ed["canvas"] == "9:16" and ed["seconds"] == 2.0 and ed["exports"] == [] and ed["characters"] == []
    assert ed["tracks"] == {"Titles (title)": [{"id": "t1", "name": "Mars", "start": 0.0, "end": 2.0, "effects": ["preset fade"]}]}
    # Costs: one video, and all of them in a general thread
    costs = tool(slug, "costs_summary", project="")
    assert costs["video"] == "Title for Read tools topic" and isinstance(costs["by_task"], list) and costs["total"]
    every = tool(None, "costs_summary", project="")
    assert {"all_videos", "outside_videos", "per_video"} <= set(every) and slug in [v["slug"] for v in every["per_video"]]
    # Setup: whether keys are set, never the keys
    setup = tool(slug, "setup_status", project="")
    assert setup["keys_set"]["anthropic"] is True and setup["route"] == "#/settings/setup"
    assert setup["video"] == "Title for Read tools topic" and isinstance(setup["steps_not_set_up"], dict)
    assert "test-not-a-real-key" not in json.dumps(setup)
    # Jobs: the list, one job with its log, an unknown one
    jobs = tool(slug, "job_status", job="")
    created = next(j for j in jobs["latest"] if j["project"] == slug and j["action"] == "create")
    one = tool(slug, "job_status", job=created["id"])
    assert one["status"] == "done" and one["label"] == created["label"] and isinstance(one["log"], list)
    assert "Unknown job" in tool_error(slug, "job_status", job="nope")
    assert "is not a job id" in tool_error(slug, "job_status", job="../../etc")
    # The activity log's last lines
    (p / "activity.log").write_text("".join(f"2026-12-04 10:{k:02d} line {k}\n" for k in range(30)), encoding="utf-8")
    assert tool(slug, "activity_tail", project="", lines=3) == "2026-12-04 10:27 line 27\n2026-12-04 10:28 line 28\n2026-12-04 10:29 line 29"
    # Retention: none before the upload, then per scene with the biggest drops
    assert "not on YouTube yet" in tool(slug, "retention", project="")
    pl.save_json(p / "youtube.json", {"video_id": "abc", "url": "https://youtu.be/abc"})
    assert tool(slug, "retention", project="")["retention"] is None
    pl.save_json(p / "stats.json", {"video": {"views": 120, "avg_view_percent": 41.5,
                                              "retention": [[0, 1.0], [0.25, 0.5], [1.0, 0.4]]}})
    ret = tool(slug, "retention", project="")
    assert ret["views"] == 120 and len(ret["scenes"]) == 4 and ret["scenes"][0]["start"] == 100.0
    assert ret["biggest_drops"][0] == 1 and ret["scenes"][0]["starts"].startswith("This is narration number 0")


def test_search_visuals_finds_candidates_the_picker_can_use(client, fakes, on, monkeypatch):
    slug, p = new_project(client, "Search tool topic")
    asked = []

    def search(source, query, page):
        asked.append((source, query, page))
        return [{"id": "pexels-77", "kind": "video", "provider": "pexels", "source": "stock_video", "title": "Night sky",
                 "thumb": "https://example.org/t.jpg", "duration": 9, "width": 1920, "height": 1080,
                 "credit": "Someone on Pexels"}], []

    monkeypatch.setattr(pl, "search_candidates", search)
    out = tool(slug, "search_visuals", project="", scene=2, query="  night   sky ", source="stock_video")
    assert asked == [("stock_video", "night sky", 1)]
    assert out["scene"] == 2 and out["query"] == "night sky" and out["source"] == "stock_video"
    assert out["results"] == [{"id": "pexels-77", "kind": "video", "provider": "pexels", "title": "Night sky",
                               "thumb": "https://example.org/t.jpg", "seconds": 9, "size": "1920x1080",
                               "credit": "Someone on Pexels"}]
    assert "pexels-77" in wu.CANDIDATES   # so picking it later works as the picker's does
    tool(slug, "search_visuals", project="", scene=1, query="", source="")
    assert asked[-1] == ("nasa", "query 0", 1)   # the scene's own source and query
    assert "numbered from 1" in tool_error(slug, "search_visuals", project="", scene=0, query="", source="")
    assert "Unknown scene" in tool_error(slug, "search_visuals", project="", scene=9, query="", source="")


def test_settings_values_names_each_section_and_never_a_key(client, on):
    out = tool(None, "settings_values", section="")
    names = [s["name"] for sec in out["sections"] for s in sec["settings"]]
    assert sorted(names) == sorted(wu.current_settings())   # every setting, in exactly one section
    text = json.dumps(out)
    assert "test-not-a-real-key" not in text and "API_KEY" not in text and "ACCESS_TOKEN" not in text
    sound = tool(None, "settings_values", section="sound")["sections"]
    assert [s["section"] for s in sound] == ["sound"] and sound[0]["route"] == "#/settings/sound"
    tone = next(s for s in sound[0]["settings"] if s["name"] == "VOICE_TONE")
    assert tone["value"] == "soft" and "natural = untouched" in tone["does"]
    assert tool_error(None, "settings_values", section="keys").startswith('settings_values: section must be one of "", "channels"')
    # The Settings page has a place for each section, so #/settings/<section> opens it
    app_js = (Path(pl.__file__).resolve().parent / "webui" / "app.js").read_text(encoding="utf-8")
    for sid, _title, _keys in pl.ASSIST_SETTING_SECTIONS:
        assert (f'id: "set-{sid}"' if sid != "setup" else 'id: "setup"') in app_js, sid


def test_no_tool_is_strict_and_each_call_is_checked_against_its_schema(client, fakes, on):
    from helpers import strict_problems
    defs = {d["name"]: d for d in pl.assist_definitions()}
    assert not any("strict" in d for d in defs.values()) and strict_problems(list(defs.values())) == []
    for d in defs.values():   # every schema names each input and nothing else
        schema = d["input_schema"]
        assert schema["additionalProperties"] is False and schema["required"] == list(schema["properties"])
    # A call that does not fit is answered with what the tool takes, before it runs
    assert tool_error(None, "list_projects", page=2) == "list_projects takes no page: its inputs are none."
    assert tool_error(None, "scene_details", project="") == ("scene_details needs scene: call it again with every "
                                                              'input ("" or 0 where one does not apply).')
    assert tool_error(None, "scene_details", project="", scene="2") == 'scene_details: scene must be a whole number, not "2".'
    assert tool_error(None, "set_shots", project="", scene=1, shots=True) == "set_shots: shots must be a whole number, not true."
    assert tool_error(None, "search_visuals", project="", scene=1, query="x", source="flickr").startswith(
        'search_visuals: source must be one of "", "nasa"')
    assert tool_error(None, "set_video_details", project="", title="", description="", tags=["a", 2],
                      thumbnail_text="") == "set_video_details: tags[1] must be a string, not 2."
    brief = {"audience": "children", "tone": "warm"}
    assert tool_error(None, "create_project", mode="topic", topic="Cats", title="", script="", minutes=3, canvas="",
                      channel="", auto=False, brief=brief) == "create_project: brief needs style."
    assert tool_error(None, "create_project", mode="topic", topic="Cats", title="", script="", minutes=3, canvas="",
                      channel="", auto=False, brief=dict(brief, style="", mood="calm")).startswith(
        "create_project: brief takes no mood: it has audience, tone, style")
    assert tool_error(None, "plan", project="", title="x", steps=[{"action": "upload_everything"}]).startswith(
        'plan: steps[0].action must be one of "factcheck"')
    # A null means the default, or an input's empty value: these reach the tool and fail only on what they mean
    assert tool_error(None, "storyboard", project="", beats=[{"seconds": 2}], music=None, style=None,
                      start=None).startswith("Which video?")
    slug, _ = new_project(client, "Strict-free topic")
    assert f"(slug {slug}," in tool(slug, "project_brief", project=None)
    assert tool(slug, "scene_details", project=None, scene=1)["scene"] == 1
    assert defs["search_visuals"]["input_schema"]["properties"]["source"]["enum"][0] == ""


def test_an_upload_records_the_disclosure(client, fakes, on, monkeypatch):
    slug, p = new_project(client, "Disclosure topic")
    monkeypatch.setattr(wu, "project_state", lambda s, detail=False: {"video": "ready"})
    monkeypatch.setattr(pl, "upload", lambda *a, **k: "vid123")
    monkeypatch.setenv("CAPTION_LANGUAGES", "")
    pl.configure()
    wu.job_upload(slug, "private", None, False)
    assert pl.load_json(p / "youtube.json")["synthetic"] is False


# ----------------------------------------------------------------------------
# TASK-068: edit tools, undo and the refresh
# ----------------------------------------------------------------------------
def voiced_project(client, topic: str):
    """A video whose four scenes have a narration clip and a picture (planted files, nothing generated)."""
    slug, p = new_project(client, topic)
    script = pl.load_json(p / "script.json")
    (p / "audio").mkdir(exist_ok=True)
    (p / "assets").mkdir(exist_ok=True)
    manifest = []
    for i, scene in enumerate(script["scenes"]):
        f = pl.audio_files(p, i)
        f["mp3"].write_bytes(f"clip of scene {i}".encode())
        f["txt"].write_text(scene["narration"].strip(), encoding="utf-8")
        (p / "assets" / f"scene_{i:02d}.jpg").write_bytes(f"picture of scene {i}".encode())
        manifest.append({"kind": "image", "path": str(p / "assets" / f"scene_{i:02d}.jpg"), "source": "nasa",
                         "provider": "NASA", "chosen": "auto", "id": f"nasa-{i}", "query": f"query {i}"})
    pl.save_json(p / "assets.json", manifest)
    return slug, p


def clip_of(p, i) -> str:
    return pl.audio_files(p, i)["mp3"].read_bytes().decode()


def test_script_edits_change_the_script_and_undo_puts_scenes_and_files_back(client, fakes, on):
    slug, p = voiced_project(client, "Script edit topic")
    narration = [s["narration"] for s in pl.load_json(p / "script.json")["scenes"]]
    out = tool(slug, "set_narration", project="", scene=2, narration="  A  shorter line. ")
    assert out["done"] == "scene 2's narration changed" and out["project_changed"] == slug
    assert out["narration_to_voice"] == [2]
    assert pl.load_json(p / "script.json")["scenes"][1]["narration"] == "A shorter line."
    assert (p / "assistant" / "undo" / f"{out['change']}.json").exists()
    assert "Assistant: scene 2's narration changed" in (p / "activity.log").read_text(encoding="utf-8")
    narrated = out["change"]
    # Moving a scene moves its narration clip and picture with it
    moved = tool(slug, "move_scene", project="", scene=1, to=3)["change"]
    assert [s["narration"] for s in pl.load_json(p / "script.json")["scenes"]] == \
        ["A shorter line.", narration[2], narration[0], narration[3]]
    assert clip_of(p, 2) == "clip of scene 0" and pl.load_manifest(p)[2]["id"] == "nasa-0"
    # Deleting one sends its files to .trash; Undo brings them back with its visual's record
    deleted = tool(slug, "delete_scene", project="", scene=4)["change"]
    assert len(pl.load_json(p / "script.json")["scenes"]) == 3 and not pl.audio_files(p, 3)["mp3"].exists()
    assert tool(slug, "undo", project="", change=deleted)["undone"] == deleted
    assert pl.load_json(p / "script.json")["scenes"][3]["narration"] == narration[3]
    assert clip_of(p, 3) == "clip of scene 3" and (p / "assets" / "scene_03.jpg").read_bytes() == b"picture of scene 3"
    assert pl.load_manifest(p)[3]["id"] == "nasa-3"
    assert "already undone" in tool_error(slug, "undo", project="", change=deleted)
    # Undo in reverse order: the move, then the narration
    tool(slug, "undo", project="", change=moved)
    assert clip_of(p, 0) == "clip of scene 0" and pl.load_manifest(p)[0]["id"] == "nasa-0"
    tool(slug, "undo", project="", change=narrated)
    assert [s["narration"] for s in pl.load_json(p / "script.json")["scenes"]] == narration
    assert client.get(f"/api/projects/{slug}").get_json()["voice_todo"] == []   # the clips match their narration again
    assert "undid “scene 2's narration changed”" in (p / "activity.log").read_text(encoding="utf-8")
    # A change the creator edited over is not undone
    again = tool(slug, "set_narration", project="", scene=1, narration="Changed by the Assistant.")["change"]
    script = pl.load_json(p / "script.json")
    script["scenes"][0]["narration"] = "Changed by the creator."
    assert client.put(f"/api/projects/{slug}/script", json={"script": script}, headers=H).status_code == 200
    assert "has changed since" in tool_error(slug, "undo", project="", change=again)
    assert "There is no change" in tool_error(slug, "undo", project="", change="../../etc/passwd")


def test_each_script_tool_does_what_the_script_tab_does(client, fakes, on):
    slug, p = new_project(client, "Each script tool topic")
    scenes = lambda: pl.load_json(p / "script.json")["scenes"]
    first = scenes()[0]["narration"]
    tool(slug, "split_scene", project="", scene=1, first="Part one.", second="Part two.")
    assert [s["narration"] for s in scenes()[:2]] == ["Part one.", "Part two."] and len(scenes()) == 5
    assert scenes()[1]["visual"] == {"source": "nasa", "query": "query 0"}
    assert tool(slug, "join_scenes", project="", scene=1)["done"] == "scenes 1 and 2 joined"
    assert scenes()[0]["narration"] == "Part one. Part two." and len(scenes()) == 4
    tool(slug, "add_scene", project="", after=0, narration="", source="nasa", query="earth", seconds=3)
    assert scenes()[0] == {"narration": "", "visual": {"source": "nasa", "query": "earth"}, "seconds": 3.0}
    assert "a silent scene lasts" in tool_error(slug, "add_scene", project="", after=0, narration="", source="nasa",
                                                query="earth", seconds=0)   # the Script tab's own check
    tool(slug, "set_visual", project="", scene=2, source="stock_video", query=" rocket  launch ")
    tool(slug, "set_shots", project="", scene=2, shots=2)
    tool(slug, "set_transition", project="", scene=2, transition="fadeblack")
    tool(slug, "set_pause", project="", scene=2, seconds=1.5)
    assert scenes()[1]["visual"]["query"] == "rocket launch" and scenes()[1]["shots"] == 2
    assert scenes()[1]["transition"] == "fadeblack" and scenes()[1]["pause"] == 1.5
    tool(slug, "set_shots", project="", scene=2, shots=0)
    tool(slug, "set_transition", project="", scene=2, transition="")
    tool(slug, "set_pause", project="", scene=2, seconds=-1)
    assert not {"shots", "transition", "pause"} & set(scenes()[1])
    assert "is not in the music library" in tool_error(slug, "set_music_cue", project="", scene=2, music="nope.mp3")
    tool(slug, "set_music_cue", project="", scene=2, music="none")
    assert scenes()[1]["music"] == "none"
    out = tool(slug, "set_video_details", project="", title="A better title", description="", tags=["x", "y"],
               thumbnail_text="")
    assert out["done"] == "the video's title, tags changed"
    script = pl.load_json(p / "script.json")
    assert script["title"] == "A better title" and script["tags"] == ["x", "y"] and script["description"] == "Desc"
    # The fact-checker's fix (the fake one names scene 3 of the original order, now scene 4)
    issue_scene = pl.load_json(p / "factcheck.json")["issues"][0]["scene"] + 1
    assert tool(slug, "apply_factcheck_fix", project="", scene=issue_scene)["done"].endswith("fix applied")
    assert scenes()[issue_scene - 1]["narration"] == "Corrected scene two."
    assert "no unresolved fact-check issue" in tool_error(slug, "apply_factcheck_fix", project="", scene=issue_scene)
    assert "scenes 1 to 5" in tool_error(slug, "delete_scene", project="", scene=9)
    assert first not in [s["narration"] for s in scenes()]


def test_an_editor_edit_is_one_saved_revision_and_undo_restores_the_document(client, fakes, on):
    r = client.post("/api/projects", json={"kind": "animation", "title": "Editor edit cartoon", "canvas": "9:16"}, headers=H)
    ani = r.get_json()["slug"]
    doc = client.get(f"/api/projects/{ani}/editor").get_json()["doc"]
    doc["clips"] += [{"id": "t1", "track": "title", "text": "Mars", "start": 0, "len": 60},
                     {"id": "t2", "track": "title", "text": "Moon", "start": 30, "len": 60}]
    doc = client.put(f"/api/projects/{ani}/editor", json={"rev": doc["rev"], "doc": doc}, headers=H).get_json()["doc"]

    class Racing:   # the open Editor saves once while the Assistant's change is on its way
        raced = False

        def call(self, method, path, data=None):
            if method == "PUT" and path.endswith("/editor") and not self.raced:
                self.raced = True
                mine = client.get(f"/api/projects/{ani}/editor").get_json()["doc"]
                mine["clips"].append({"id": "t9", "track": "title", "text": "The creator's", "start": 200, "len": 30})
                assert client.put(f"/api/projects/{ani}/editor", json={"rev": mine["rev"], "doc": mine}, headers=H).status_code == 200
            return wu.ASSISTANT_HOST.call(method, path, data)

    ops = [{"op": "time", "clip": "t1", "start": 1, "length": 3}, {"op": "text", "clip": "t2", "text": "Hello"},
           {"op": "forward", "clip": "t1"}, {"op": "preset", "clip": "t1", "preset": "fade"},
           {"op": "effects", "clip": "t1", "shadow": True},
           {"op": "add", "track": "title", "start": 4, "length": 1, "text": "New"}, {"op": "duck", "db": 9}]
    text, bad = pl.run_tool(Racing(), ani, "editor_apply", {"project": "", "ops": ops})
    assert not bad, text
    out = json.loads(text)
    assert out["editor_changed"] == ani and out["done"].startswith("the edit: Mars now 1 to 4 s; t2's text set to “Hello”")
    got = client.get(f"/api/projects/{ani}/editor").get_json()["doc"]
    clips = {c["id"]: c for c in got["clips"]}
    assert "t9" in clips, "the creator's save meanwhile is kept: the operations ran again on it"
    assert clips["t1"]["start"] == 30 and clips["t1"]["len"] == 90 and clips["t1"]["preset"] == "fade" and clips["t1"]["shadow"]
    assert clips["t2"]["text"] == "Hello"
    order = [c["id"] for c in got["clips"] if c["id"] in ("t1", "t2")]
    assert order == ["t2", "t1"] and got["duck"] == 9 and any(c.get("text") == "New" for c in got["clips"])
    reasons = [r["reason"] for r in client.get(f"/api/projects/{ani}/editor/revisions").get_json()]
    assert reasons[:2] == ["assistant", "before the Assistant's change"]
    # A bad operation saves nothing
    rev = got["rev"]
    assert "there is no clip 'nope'" in tool_error(ani, "editor_apply", project="", ops=[{"op": "remove", "clip": "nope"}])
    assert "must be at least" in tool_error(ani, "editor_apply", project="", ops=[{"op": "time", "clip": "t1", "length": 0}])
    assert "only Background clips have a transition" in tool_error(   # the Editor's own check of the document
        ani, "editor_apply", project="", ops=[{"op": "transition", "clip": "t1", "effect": "fade", "seconds": 0.5}])
    assert client.get(f"/api/projects/{ani}/editor").get_json()["doc"]["rev"] == rev
    # Undo: the document before the change, as a new revision
    tool(ani, "undo", project="", change=out["change"])
    back = client.get(f"/api/projects/{ani}/editor").get_json()["doc"]
    assert back["rev"] == rev + 1 and {c["id"] for c in back["clips"]} == {"t1", "t2", "t9"}
    assert next(c for c in back["clips"] if c["id"] == "t1")["start"] == 0 and back["duck"] == doc["duck"] != 9
    second = tool(ani, "editor_apply", project="", ops=[{"op": "remove", "clip": "t2"}])["change"]
    client.put(f"/api/projects/{ani}/editor", json={"rev": rev + 2, "doc": back}, headers=H)   # the creator edits on
    assert "has changed since" in tool_error(ani, "undo", project="", change=second)


def test_edits_wait_for_the_creators_unsaved_work(client, fakes, on, monkeypatch):
    slug, p = new_project(client, "Unsaved work topic")
    fake = claude_answers(monkeypatch,
                          FakeResponse(use("set_narration", "toolu_1", project="", scene=1, narration="New words."), stop="tool_use"),
                          FakeResponse(say("The page has unsaved edits: save them first.")),
                          FakeResponse(use("set_narration", "toolu_2", project="", scene=1, narration="New words."), stop="tool_use"),
                          FakeResponse(say("Done.")))
    tid = new_thread(client, slug)
    before = pl.load_json(p / "script.json")["scenes"][0]["narration"]
    ask(client, tid, "Shorten scene 1", slug=slug, context={"slug": slug, "route": f"#/p/{slug}/script", "dirty": True})
    result = fake.requests[1]["messages"][-1]["content"][0]
    assert result["is_error"] and "unsaved edits" in result["content"]
    assert pl.load_json(p / "script.json")["scenes"][0]["narration"] == before
    # Unsaved work on another video's page does not hold this one back
    view = ask(client, tid, "Again", slug=slug, context={"slug": "another-video", "dirty": True, "editor_dirty": True})
    assert pl.load_json(p / "script.json")["scenes"][0]["narration"] == "New words."
    card = next(i for i in view["items"] if i["type"] == "tool" and i.get("change"))
    assert card["change"]["what"] == "scene 1's narration changed" and card["change"]["kind"] == "script"
    assert card["change"]["project"] == slug and card["change"]["undone"] is False and card["change"]["to_voice"] == [1]
    # The Editor's unsaved changes hold back an Editor edit (checked before anything is read)
    pl.assistant._assist_turn.set({"slug": slug, "tid": tid, "context": {"slug": slug, "editor_dirty": True}})
    try:
        assert "The Editor has unsaved changes" in tool_error(slug, "editor_apply", project="", ops=[{"op": "duck", "db": 3}])
    finally:
        pl.assistant._assist_turn.set(None)


def test_a_change_cards_undo_reverts_it_and_tells_the_thread(client, fakes, on, monkeypatch):
    slug, p = new_project(client, "Change card topic")
    before = pl.load_json(p / "script.json")["scenes"][1]["narration"]
    claude_answers(monkeypatch,
                   FakeResponse(use("set_narration", "toolu_1", project="", scene=2, narration="Short."), stop="tool_use"),
                   FakeResponse(say("Scene 2 now says: Short.")))
    tid = new_thread(client, slug)
    view = ask(client, tid, "Shorten scene 2", slug=slug)
    change = next(i for i in view["items"] if i.get("change"))["change"]
    url = f"/api/assistant/threads/{tid}/undo?project={slug}"
    refused = client.post(url, json={"project": slug, "change": change["id"], "context": {"slug": slug, "dirty": True}}, headers=H)
    assert refused.status_code == 409 and "unsaved edits" in refused.get_json()["error"]
    r = client.post(url, json={"project": slug, "change": change["id"], "context": {"slug": slug}}, headers=H)
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["project_changed"] == slug
    assert pl.load_json(p / "script.json")["scenes"][1]["narration"] == before
    card = next(i for i in r.get_json()["thread"]["items"] if i.get("change"))
    assert card["change"]["undone"] is True
    assert [i["type"] for i in r.get_json()["thread"]["items"]] == ["user", "tool", "assistant", "turn"]   # the note is hidden
    note = pl.thread_load(slug, tid)["messages"][-1]
    assert note["role"] == "user" and "pressed Undo" in note["content"][0]["text"]
    again = client.post(url, json={"project": slug, "change": change["id"]}, headers=H)
    assert again.status_code == 409 and "already undone" in again.get_json()["error"]


def test_a_request_to_change_a_setting_is_answered_with_its_section(client, on, monkeypatch):
    env_before = wu.ENV_PATH.read_text(encoding="utf-8")
    fake = claude_answers(monkeypatch,
                          FakeResponse(use("settings_values", "toolu_1", section="sound"), stop="tool_use"),
                          FakeResponse(say("I can't change settings. The music level is MUSIC_VOLUME (0.1 now) in "
                                           "[Settings → Sound](#/settings/sound).")))
    tid = new_thread(client)
    view = ask(client, tid, "Turn the music down")
    tool_item = next(i for i in view["items"] if i["type"] == "tool")
    assert tool_item["open"] == {"route": "#/settings/sound", "label": "Settings → Sound"}
    result = json.loads(fake.requests[1]["messages"][-1]["content"][0]["content"])
    volume = next(s for s in result["sections"][0]["settings"] if s["name"] == "MUSIC_VOLUME")
    assert volume["value"] == 0.1 and volume["does"]
    assert wu.ENV_PATH.read_text(encoding="utf-8") == env_before
    assert "You never change Settings" in fake.requests[0]["system"][0]["text"]
    edits = [d["name"] for d in pl.assist_definitions() if pl.ASSIST_TOOLS[d["name"]].kind == "edit"]
    assert not [n for n in edits if "setting" in n]   # no tool writes Settings


# ---------------------------------------------------------------- TASK-069: job tools and the cards
@pytest.fixture()
def quick(monkeypatch):
    monkeypatch.setattr("videogen.assistant.ASSIST_POLL", 0.02)   # (a turn looks at the job it waits for often)


def decide(client, tid, card_id, decision, slug=None, want="done") -> dict:
    q = f"?project={slug}" if slug else ""
    r = client.post(f"/api/assistant/threads/{tid}/cards/{card_id}{q}", json={"decision": decision, "context": {}},
                    headers=H)
    assert r.status_code == 200, r.get_json()
    out = r.get_json()
    wait(client, out["job"]["id"], want)
    out["view"] = client.get(f"/api/assistant/threads/{tid}{q}").get_json()
    return out


def card_of(view) -> dict:
    return [i for i in view["items"] if i.get("card")][-1]["card"]


def project_jobs(slug) -> list:
    return [j for j in wu.all_jobs() if j.project == slug and j.action != "create"]   # (besides writing the script)


def test_a_paid_action_waits_on_its_card_and_starts_on_confirm(client, fakes, on, quick, monkeypatch):
    slug, p = new_project(client, "Card confirm topic")
    fake = claude_answers(monkeypatch,
                          FakeResponse(say("I'll narrate it."), use("run_action", "tu1", project="", action="voiceover",
                                                                    scene=0, options={}), stop="tool_use"),
                          FakeResponse(say("The narration is done: four scenes.")))
    tid = new_thread(client, slug)
    view = ask(client, tid, "Narrate the video", slug)
    assert len(fake.requests) == 1 and not project_jobs(slug), "nothing starts before the creator decides"
    card = card_of(view)
    assert card["waiting"] and view["waiting"] == card["id"] and turn_of(view)["status"] == "waiting"
    assert card["title"] == "Narrate the scenes that need it" and card["status"] == "waiting" and card["project"] == slug
    item = card["estimate"]["items"][0]
    assert item["service"] == "ElevenLabs" and item["what"] == "narrate 4 scenes" and item["chars"] > 0
    assert "data" not in card and card["spent"] is not None and card["video"]
    q = f"?project={slug}"
    assert client.post(f"/api/assistant/threads/{tid}/cards/k0000000000{q}", json={"decision": "confirm"},
                       headers=H).status_code == 409
    assert client.post(f"/api/assistant/threads/{tid}/cards/{card['id']}{q}", json={"decision": "maybe"},
                       headers=H).status_code == 400
    out = decide(client, tid, card["id"], "confirm", slug)
    assert out["started"]["label"] == "Generate the voiceover" and out["started"]["project"] == slug
    wait(client, out["started"]["id"])
    assert pl.voiceover_todo(p, pl.load_json(p / "script.json")) == []
    result = fake.requests[1]["messages"][-1]["content"][0]
    assert result["tool_use_id"] == "tu1" and not result.get("is_error")
    outcome = json.loads(result["content"])
    assert outcome["status"] == "done" and outcome["confirmed"] and outcome["label"] == "Generate the voiceover"
    assert outcome["project_changed"] == slug and outcome["log"]
    view = out["view"]
    card = card_of(view)
    assert card["status"] == "confirmed" and not card["waiting"] and card["job_label"] == "Generate the voiceover"
    assert [i["status"] for i in view["items"] if i["type"] == "turn"] == ["card", "done"]
    assert view["waiting"] is None and view["items"][-2]["text"] == "The narration is done: four scenes."
    assert client.post(f"/api/assistant/threads/{tid}/cards/{card['id']}{q}", json={"decision": "confirm"},
                       headers=H).status_code == 409   # decided once
    history = json.loads((p / "jobs.json").read_text())
    assert any(j["action"] == "voiceover" and j["status"] == "done" for j in history), "a job like the button's"


def test_not_now_and_a_new_message_decline_the_card(client, fakes, on, quick, monkeypatch):
    slug, p = new_project(client, "Card decline topic")
    fake = claude_answers(monkeypatch,
                          FakeResponse(use("run_action", "tu1", project="", action="revoice", scene=2, options={}),
                                       stop="tool_use"),
                          FakeResponse(say("All right, not now.")),
                          FakeResponse(use("project_brief", "tu2", project=""),
                                       use("run_action", "tu3", project="", action="write_prompt", scene=1, options={}),
                                       use("run_action", "tu4", project="", action="voiceover", scene=0, options={}),
                                       stop="tool_use"),
                          FakeResponse(say("Fine: the video as it is.")))
    tid = new_thread(client, slug)
    view = ask(client, tid, "Voice scene 2 again", slug)
    card = card_of(view)
    assert card["title"] == "Narrate scene 2 again"
    out = decide(client, tid, card["id"], "decline", slug)
    assert out["started"] is None and not project_jobs(slug)
    result = fake.requests[1]["messages"][-1]["content"][0]
    assert result["is_error"] and result["content"].startswith("Declined (the creator chose Not now)")
    assert card_of(out["view"])["status"] == "declined"
    # A tiny Claude cost is still carded; a second card in the same answer waits for the first; then a new message
    monkeypatch.setitem(wu.CLAUDE_COST, "prompts", 0.001)
    view = ask(client, tid, "Write scene 1's prompt and narrate", slug)
    card = card_of(view)
    assert card["title"] == "Write the image prompt for scene 1" and card["estimate"]["usd"] == 0
    assert card["estimate"]["items"][0]["service"] == "Claude"
    view = ask(client, tid, "Never mind", slug)
    sent = fake.requests[3]["messages"]
    results, text = sent[-3]["content"], sent[-2]["content"]
    assert [r["tool_use_id"] for r in results] == ["tu2", "tu3", "tu4"]
    assert not results[0].get("is_error") and "Title for Card decline topic" in results[0]["content"]
    assert results[1]["is_error"] and "sent a new message" in results[1]["content"]
    assert results[2]["is_error"] and "one card at a time" in results[2]["content"]
    assert text == [{"type": "text", "text": "Never mind"}] and sent[-1]["role"] == "system"
    assert not project_jobs(slug) and card_of(view)["status"] == "declined"


def test_a_free_action_starts_at_once_and_its_outcome_returns(client, fakes, on, quick, monkeypatch):
    monkeypatch.setattr(pl, "AUTO_PICK", "off")   # (no Claude pick: finding a visual is free)
    slug, p = new_project(client, "Free action topic")
    fake = claude_answers(monkeypatch,
                          FakeResponse(use("run_action", "tu1", project="", action="find_visual", scene=2, options={}),
                                       stop="tool_use"),
                          FakeResponse(say("Scene 2 has another visual.")))
    tid = new_thread(client, slug)
    r = client.post(f"/api/assistant/threads/{tid}/messages?project={slug}", json={"text": "Another visual for 2"},
                    headers=H)
    turn = r.get_json()["job"]["id"]
    wait(client, turn)
    lines = client.get(f"/api/jobs/{turn}?since=0").get_json()["lines"]
    assert any(line.endswith("Waiting for: Find another visual for scene 2") for line in lines)
    result = json.loads(fake.requests[1]["messages"][-1]["content"][0]["content"])
    assert result["status"] == "done" and result["label"] == "Find another visual for scene 2" and "confirmed" not in result
    view = client.get(f"/api/assistant/threads/{tid}?project={slug}").get_json()
    tool_item = next(i for i in view["items"] if i["type"] == "tool")
    assert "card" not in tool_item and tool_item["job"]["status"] == "done" and tool_item["job"]["project"] == slug
    assert tool_item["says"] == "Find another visual for scene 2"
    history = json.loads((p / "jobs.json").read_text())
    assert any(j["action"] == "find_visual" for j in history)
    assert "scene" in tool_error(slug, "run_action", project="", action="find_visual", scene=0, options={})
    assert tool_error(slug, "run_action", project="", action="delete_everything", scene=0, options={}).startswith(
        'run_action: action must be one of "factcheck"')


def test_publishing_is_carded_even_when_free_and_confirm_keeps_the_buttons_checks(client, fakes, on, quick,
                                                                                 monkeypatch, tmp_path):
    monkeypatch.setenv("CAPTION_LANGUAGES", "")
    pl.configure()
    monkeypatch.setattr(pl, "YT_TOKEN", tmp_path / "no-token.json")   # not signed in, and not set up
    monkeypatch.setattr(pl, "YT_CLIENT_SECRETS", tmp_path / "no-client-secret.json")
    slug, p = new_project(client, "Publish card topic")
    fake = claude_answers(monkeypatch,
                          FakeResponse(use("run_action", "tu1", project="", action="upload", scene=0,
                                           options={"privacy": "unlisted", "synthetic": False}), stop="tool_use"),
                          FakeResponse(say("The upload could not start: sign in to YouTube first.")))
    tid = new_thread(client, slug)
    card = card_of(ask(client, tid, "Upload it unlisted", slug))
    assert card["estimate"]["items"] == [] and card["title"] == "Upload to YouTube"
    assert card["publish"] == {"service": "YouTube", "privacy": "unlisted", "publish_at": None, "what": "the video",
                               "channel": "Science & space", "disclosure": False, "locked": False, "note": None}
    out = decide(client, tid, card["id"], "confirm", slug)
    assert out["started"] is None and "Uploading is not set up" in out["error"]   # the button's own refusal
    result = fake.requests[1]["messages"][-1]["content"][0]
    assert result["is_error"] and "the job could not start: Uploading is not set up" in result["content"]
    assert card_of(out["view"])["status"] == "failed" and not project_jobs(slug)


def test_the_picker_uses_one_of_its_searchs_candidates(client, fakes, on, quick, monkeypatch):
    slug, p = new_project(client, "Picker topic")
    found = [{"id": "pexels-91", "kind": "video", "provider": "pexels", "source": "stock_video", "title": "Clouds",
              "thumb": "https://example.org/c.jpg", "url": "https://example.org/c.mp4", "duration": 8,
              "width": 1920, "height": 1080, "credit": "Someone on Pexels"}]
    monkeypatch.setattr(pl, "search_candidates", lambda source, query, page: (found, []))
    claude_answers(monkeypatch,
                   FakeResponse(use("search_visuals", "tu1", project="", scene=3, query="clouds", source="stock_video"),
                                stop="tool_use"),
                   FakeResponse(say("Here are some clouds: pick one.")))
    tid = new_thread(client, slug)
    view = ask(client, tid, "Find clouds for scene 3", slug)
    picker = next(i for i in view["items"] if i.get("picker"))["picker"]
    assert picker["tool"] == "tu1" and picker["scene"] == 3 and picker["picked"] is None
    assert picker["results"] == [{"id": "pexels-91", "kind": "video", "provider": "pexels", "title": "Clouds",
                                  "thumb": "https://example.org/c.jpg", "seconds": 8, "credit": "Someone on Pexels"}]
    q = f"?project={slug}"
    bad = client.post(f"/api/assistant/threads/{tid}/pick{q}", json={"tool": "tu1", "candidate": "https://evil/x.mp4"},
                      headers=H)
    assert bad.status_code == 400 and "not one of the search's results" in bad.get_json()["error"]
    assert client.post(f"/api/assistant/threads/{tid}/pick{q}", json={"tool": "tu9", "candidate": "pexels-91"},
                       headers=H).status_code == 400
    r = client.post(f"/api/assistant/threads/{tid}/pick{q}", json={"tool": "tu1", "candidate": "pexels-91"}, headers=H)
    assert r.status_code == 200, r.get_json()
    started = r.get_json()["started"]
    assert started["label"] == "Use the picked visual for scene 3" and started["project"] == slug
    wait(client, started["id"])
    assert pl.load_manifest(p)[2]["provider"] == "pexels"
    view = r.get_json()["thread"]
    assert next(i for i in view["items"] if i.get("picker"))["picker"]["picked"] == "pexels-91"
    note = pl.thread_load(slug, tid)["messages"][-1]["content"][0]["text"]
    assert "picked “Clouds” (pexels-91) from the search for scene 3" in note
    again = client.post(f"/api/assistant/threads/{tid}/pick{q}", json={"tool": "tu1", "candidate": "pexels-91"},
                        headers=H)
    assert again.status_code == 400 and "already picked" in again.get_json()["error"]


def test_run_action_offers_every_action_of_the_buttons():
    actions = set(pl.ASSIST_ACTIONS)
    assert set(wu.ACTIONS) <= actions and set(wu.EDITOR_ACTIONS) <= actions
    assert {"rewrite", "revoice", "find_visual", "pick_visual", "generate_visual", "animate_visual", "write_prompt",
            "use_chart", "preview", "dub", "upload", "upload_short"} <= actions
    d = pl.ASSIST_TOOLS["run_action"].definition()
    assert "strict" not in d and d["input_schema"]["properties"]["action"]["enum"] == list(pl.ASSIST_ACTIONS)
    assert set(pl.ASSIST_PUBLISH) == {"upload", "upload_short", "editor_publish", "editor_instagram"}


# ---------------------------------------------------------------- TASK-070: the review
def make_render(p: Path, seconds: int = 4) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size=640x360:rate=10:duration={seconds}",
                    "-pix_fmt", "yuv420p", str(p / "final.mp4")], check=True)


def test_a_review_sends_the_checks_as_data_and_stills_of_the_render(client, fakes, on, monkeypatch):
    import base64
    import io
    from PIL import Image
    slug, p = new_project(client, "Review topic")
    fake = claude_answers(monkeypatch,
                          FakeResponse(use("review_video", "tu1", project=""), stop="tool_use"),
                          FakeResponse(say("**Checks**\n- Nothing is rendered yet. [Build the video](#fix)")),
                          FakeResponse(use("review_video", "tu2", project=""), stop="tool_use"),
                          FakeResponse(say("**Visuals**\n- Scene 1 is a test card. [Find another visual for scene 1](#fix)")),
                          FakeResponse(use("review_video", "tu3", project=""), stop="tool_use"),
                          FakeResponse(say("No stills this time.")))
    tid = new_thread(client, slug)
    ask(client, tid, "How is this video?", slug)
    result = fake.requests[1]["messages"][-1]["content"][0]["content"]
    data = json.loads(result)
    assert data["stills"] == "None: the video has not been rendered." and "audience" not in data
    state = client.get(f"/api/projects/{slug}").get_json()
    assert data["findings"] == pl.health_findings(state) and data["findings"], "the app's own checks, as data"
    assert "Scene 1 (0:00" in data["brief"] and data["video"] == state["title"]
    assert "(#fix)" in fake.requests[0]["system"][0]["text"] and "**Checks**" in fake.requests[0]["system"][0]["text"]
    # Rendered: eight stills, each after its caption with its time and scene
    make_render(p)
    view = ask(client, tid, "And now that it is rendered?", slug)
    blocks = fake.requests[3]["messages"][-1]["content"][0]["content"]
    assert blocks[0]["type"] == "text" and json.loads(blocks[0]["text"])["stills"].startswith("8 stills of the render follow")
    images = [b for b in blocks if b["type"] == "image"]
    captions = [b["text"] for b in blocks[1:] if b["type"] == "text"]
    assert len(images) == 8 and len(captions) == 8 and captions[0] == "Still 1 of 8: 0:00, scene 1"
    assert [b["type"] for b in blocks[1:5]] == ["text", "image", "text", "image"]
    picture = Image.open(io.BytesIO(base64.b64decode(images[0]["source"]["data"])))
    assert picture.format == "JPEG" and picture.size == (320, 180) and images[0]["source"]["media_type"] == "image/jpeg"
    shown = json.dumps(view)
    assert images[0]["source"]["data"][:40] not in shown, "the dock is not sent the pictures"
    line = [i for i in view["items"] if i["type"] == "tool"][-1]
    assert line["says"] == "Gathering the video for a review" and line["done"] and not line["error"]
    assert view["items"][-2]["text"].endswith("[Find another visual for scene 1](#fix)")
    # Frames off in Settings: none sent
    monkeypatch.setenv("ASSISTANT_FRAMES", "false")
    pl.configure()
    ask(client, tid, "Once more", slug)
    result = fake.requests[5]["messages"][-1]["content"][0]["content"]
    assert isinstance(result, str) and "does not allow frames" in json.loads(result)["stills"]


def test_stills_fall_in_their_scenes():
    starts = pl.review_scene_starts({"script": {"scenes": [{"narration": "a"}, {"narration": "b"}, {"narration": "c"}]},
                              "short": {"scene_seconds": [2.0, 1.0, 1.0]}})
    assert starts == [0.0, 2.0, 3.0]
    assert pl.review_scene_starts({"script": {"scenes": [{"narration": " ".join(["w"] * 150)}, {"narration": "x"}]}})[1] == \
        pytest.approx(150 * 60 / pl.WORDS_PER_MINUTE)


# ---------------------------------------------------------------- TASK-071: a new video, plans, the Editor
KIDS = {"audience": "children aged 6 to 9", "tone": "playful and warm", "style": "bright cartoon colours"}


def test_a_new_video_from_the_chat_is_carded_and_its_brief_reaches_the_writer(client, fakes, on, quick, monkeypatch):
    seen = []
    write = pl.write_script

    def writer(topic, minutes, previous, channel=None):
        seen.append(channel)
        return write(topic, minutes, previous, channel=channel)

    monkeypatch.setattr(pl, "write_script", writer)
    fake = claude_answers(monkeypatch,
                          FakeResponse(use("create_project", "tu1", mode="topic", topic="What is gravity", title="",
                                           script="", minutes=3, canvas="", channel="", auto=False, brief=KIDS),
                                       stop="tool_use"),
                          FakeResponse(say("The script is written: read it on the Script tab, then tell me to go on.")))
    tid = new_thread(client)
    card = card_of(ask(client, tid, "Make a video for kids about what gravity is"))
    assert card["title"] == "Write and fact-check a video about “What is gravity”" and card["project"] is None
    assert card["brief"] == "audience: children aged 6 to 9; tone: playful and warm; style: bright cartoon colours"
    assert [i["what"] for i in card["estimate"]["items"]][0] == "write the script" and card["estimate"]["usd"] > 0
    assert not (pl.PROJECTS_DIR / "what-is-gravity").exists(), "nothing is created before the creator confirms"
    out = decide(client, tid, card["id"], "confirm")
    assert out["started"]["project"] == "what-is-gravity" and out["started"]["label"] == "Write and fact-check the script"
    p = pl.PROJECTS_DIR / "what-is-gravity"
    assert pl.load_meta(p)["brief"] == KIDS and (p / "script.json").exists()
    assert seen[0]["brief"] == KIDS and "This video's brief: audience: children aged 6 to 9" in pl.writer_system(seen[0])
    assert "Corrected narration suits that audience" in pl.factcheck_system(pl.project_channel(p))
    result = json.loads(fake.requests[1]["messages"][-1]["content"][0]["content"])
    assert result["created"] == "what-is-gravity" and result["status"] == "done"
    assert card_of(out["view"])["project"] == "what-is-gravity"
    assert client.get("/api/projects/what-is-gravity").get_json()["brief"] == KIDS
    blocks = pl.system_blocks("what-is-gravity", wu.ASSISTANT_HOST)
    assert any("This video's brief: audience: children aged 6 to 9" in b["text"] for b in blocks)
    assert "topic" in tool_error(None, "create_project", mode="topic", topic=" ", title="", script="", minutes=3,
                                 canvas="", channel="", auto=False, brief=KIDS)
    # An animation is free: made at once, with its brief
    made = tool(None, "create_project", mode="animation", topic="", title="Gravity cartoon", script="", minutes=0,
                canvas="16:9", channel="", auto=False, brief=dict(KIDS, style=""))
    assert made["created"] == "gravity-cartoon"
    assert pl.load_meta(pl.PROJECTS_DIR / "gravity-cartoon")["brief"] == {"audience": "children aged 6 to 9",
                                                                         "tone": "playful and warm"}


def test_a_plan_runs_its_steps_in_order_and_a_failure_stops_it(client, fakes, on, quick, monkeypatch):
    monkeypatch.setattr(pl, "AUTO_PICK", "off")
    slug, p = new_project(client, "Plan topic")
    steps = [{"action": "voiceover", "scene": 0, "options": {}}, {"action": "visuals", "scene": 0, "options": {}},
             {"action": "import_to_editor", "scene": 0, "options": {"canvas": "16:9"}}]
    fake = claude_answers(monkeypatch,
                          FakeResponse(use("plan", "tu1", project="", title="Narrate, fetch visuals, open the Editor",
                                           steps=steps), stop="tool_use"),
                          FakeResponse(say("All three steps are done.")),
                          FakeResponse(use("plan", "tu2", project="", title="Voice scene 1 again and render",
                                           steps=[{"action": "revoice", "scene": 1, "options": {}},
                                                  {"action": "render", "scene": 0, "options": {}}]), stop="tool_use"),
                          FakeResponse(say("Scene 1 could not be voiced.")))
    tid = new_thread(client, slug)
    card = card_of(ask(client, tid, "Get it ready and put it in the Editor", slug))
    assert card["kind"] == "plan" and card["waiting"] and not card["checkpoint"]
    assert [s["title"] for s in card["steps"]] == ["Narrate the scenes that need it", "Fetch the missing visuals",
                                                   "Put the scenes into the Editor (16:9)"]
    assert card["steps"][0]["estimate"]["items"][0]["service"] == "ElevenLabs" and card["steps"][1]["estimate"]["items"] == []
    assert card["estimate"]["elevenlabs_chars"] == card["steps"][0]["estimate"]["elevenlabs_chars"] > 0
    assert not project_jobs(slug)
    q = f"?project={slug}"
    out = decide(client, tid, card["id"], "confirm", slug)
    assert out["started"] is None
    result = json.loads(fake.requests[1]["messages"][-1]["content"][0]["content"])
    assert [s["status"] for s in result["steps"]] == ["done", "done", "done"] and "stopped" not in result
    assert [j.action for j in sorted(project_jobs(slug), key=lambda j: j.created)] == ["voiceover", "visuals"]
    assert pl.load_document(p) is not None, "the scenes are in the Editor"
    assert [s["status"] for s in card_of(out["view"])["steps"]] == ["done", "done", "done"]
    assert card_of(out["view"])["status"] == "confirmed"
    lines = client.get(f"/api/jobs/{out['job']['id']}?since=0").get_json()["lines"]
    assert any(line.endswith("Step 2 of 3: Fetch the missing visuals") for line in lines)
    # A failed step stops the plan; the steps after it do not run
    def refuse(*a, **k):
        raise RuntimeError("ElevenLabs refused the request")
    monkeypatch.setattr(pl, "tts", refuse)
    card = card_of(ask(client, tid, "Voice scene 1 again and render", slug))
    out = decide(client, tid, card["id"], "confirm", slug)
    result = fake.requests[3]["messages"][-1]["content"][0]
    assert result["is_error"]
    data = json.loads(result["content"])
    assert [s["status"] for s in data["steps"]] == ["failed", "not run"] and "ElevenLabs refused" in data["steps"][0]["error"]
    assert data["stopped"].startswith("Step 1 (Narrate scene 1 again) failed")
    assert not any(j.action == "render" for j in project_jobs(slug))
    assert client.post(f"/api/assistant/threads/{tid}/cards/{card['id']}{q}", json={"decision": "steps"},
                       headers=H).status_code == 409


def test_a_plan_keeps_its_checkpoints_and_can_go_step_by_step(client, fakes, on, quick, monkeypatch):
    slug, p = new_project(client, "Checkpoint topic")
    assert "writes the script" in tool_error(slug, "plan", project="", title="x", steps=[
        {"action": "rewrite", "scene": 0, "options": {}}, {"action": "voiceover", "scene": 0, "options": {}}])
    assert tool_error(slug, "plan", project="", title="x", steps=[   # (publishing is not among a plan's actions)
        {"action": "render", "scene": 0, "options": {}}, {"action": "upload", "scene": 0, "options": {}}]).startswith(
        'plan: steps[1].action must be one of "factcheck"')
    assert "never part of a plan" in str(pytest.raises(pl.AssistantError, pl.plan_step, None, slug, {"action": "upload"}).value)
    assert "1 to 40 steps" in tool_error(slug, "plan", project="", title="x", steps=[])
    assert "Unknown scene" in tool_error(slug, "plan", project="", title="x", steps=[
        {"action": "revoice", "scene": 40, "options": {}}])
    fake = claude_answers(monkeypatch,
                          FakeResponse(use("plan", "tu1", project="", title="Rewrite it shorter",
                                           steps=[{"action": "factcheck", "scene": 0, "options": {}},
                                                  {"action": "rewrite", "scene": 0, "options": {"minutes": 2}}]),
                                       stop="tool_use"),
                          FakeResponse(say("Then one at a time: the fact-check first.")))
    tid = new_thread(client, slug)
    card = card_of(ask(client, tid, "Check it and rewrite it shorter", slug))
    assert card["checkpoint"] and card["steps"][1]["title"] == "Write a new script"
    q = f"?project={slug}"
    bad = client.post(f"/api/assistant/threads/{tid}/cards/{card['id']}{q}", json={"decision": "nonsense"}, headers=H)
    assert bad.status_code == 400
    out = decide(client, tid, card["id"], "steps", slug)
    result = fake.requests[1]["messages"][-1]["content"][0]
    assert not result.get("is_error") and result["content"].startswith("The creator chose step by step")
    assert card_of(out["view"])["status"] == "steps" and not project_jobs(slug)


def test_import_to_editor_puts_the_scenes_in_and_asks_before_replacing(client, fakes, on):
    slug, p = new_project(client, "Import tool topic")
    out = tool(slug, "import_to_editor", project="", canvas="16:9", replace=False)
    assert out["editor_changed"] == slug and out["open"] == f"#/p/{slug}/editor" and pl.load_document(p)["canvas"] == "16:9"
    assert "already has an edit" in tool_error(slug, "import_to_editor", project="", canvas="9:16", replace=False)
    assert tool(slug, "import_to_editor", project="", canvas="9:16", replace=True)["editor_changed"] == slug
    assert pl.load_document(p)["canvas"] == "9:16"
    assert "Assistant: the prepared scenes put into the Editor (16:9)" in (p / "activity.log").read_text()


def test_a_brief_is_checked_kept_with_your_own_script_and_creating_is_estimated(client, fakes):
    for bad in ({"audience": "a" * 161}, "kids"):
        r = client.post("/api/projects", headers=H, json={"topic": "Brief check topic", "minutes": 3, "brief": bad})
        assert r.status_code == 400, r.get_json()
    assert not (pl.PROJECTS_DIR / "brief-check-topic").exists()
    r = client.post("/api/projects", headers=H, json={"mode": "manual", "title": "Tides for kids", "suggest": False,
                                                       "factcheck": False, "script": "The Moon pulls the sea. " * 12,
                                                       "brief": {"audience": "  children   aged 8 ", "tone": ""}})
    assert r.status_code == 200, r.get_json()
    wait(client, r.get_json()["job"]["id"])
    assert client.get("/api/projects/tides-for-kids").get_json()["brief"] == {"audience": "children aged 8"}

    def est(**data):
        r = client.post("/api/create-estimate", json=data, headers=H)
        assert r.status_code == 200, r.get_json()
        return r.get_json()
    written = [i["what"] for i in est(topic="x", minutes=3)["items"]]
    assert written[0] == "write the script" and written[-1].startswith("fact-check the script")
    assert est(mode="manual", suggest=False, factcheck=False)["items"] == []
    assert [i["what"] for i in est(mode="manual")["items"]] == ["suggest the visuals, description and tags", written[-1]]
    assert est(kind="animation") == {"items": [], "usd": 0, "elevenlabs_chars": 0, "text": ""}
    whole = [i["what"] for i in est(topic="x", minutes=10, auto=True)["items"]]
    assert whole[0] == "write the script" and "suggest on-screen text and charts" in whole


# ---------------------------------------------------------------- TASK-072: context, chips, pictures and notes
def test_the_context_names_the_editors_clip_and_playhead(client, on, monkeypatch):
    c = {"route": "#/p/x/editor", "where": "the Editor of “X”", "page": "project", "tab": "editor", "frame": 375,
         "clip": {"id": "k3f9", "name": "Chibi walk", "track": "char"}, "editor_dirty": True}
    text = pl.context_text(c, None)
    assert "The creator is on the Editor of “X” (#/p/x/editor)." in text
    assert "In the Editor the playhead is at 12.5 s." in text
    assert "The selected clip is “Chibi walk” (id k3f9, on the char track)." in text
    assert "They have unsaved changes in the Editor." in text
    for odd in ({"tab": "script", "frame": 30}, {"tab": "editor", "frame": True}, {"tab": "editor", "frame": -4},
                {"clip": "k3f9"}, {"clip": {"name": "no id"}}, "nonsense"):
        assert "playhead" not in pl.context_text(odd, None) and "selected clip" not in pl.context_text(odd, None)
    fake = claude_answers(monkeypatch, FakeResponse(say("The walk starts there.")))
    tid = new_thread(client)
    ask(client, tid, "What is at the playhead?", context=c)
    note = fake.requests[0]["messages"][1]
    assert note["role"] == "system" and "playhead is at 12.5 s" in note["content"] and "“Chibi walk”" in note["content"]
    assert '"This scene", "this clip", "here" and "now" mean those' in ASSIST_SYSTEM_TEXT(fake)
    assert client.put("/api/settings", json={"ASSISTANT_CHIPS": False}, headers=H).status_code == 200
    assert client.get("/api/status").get_json()["assistant"]["chips"] is False
    chips = [x for s in tool(None, "settings_values", section="assistant")["sections"] for x in s["settings"]
             if x["name"] == "ASSISTANT_CHIPS"]
    assert chips[0]["value"] is False and chips[0]["does"].startswith("Quick-action chips")


def ASSIST_SYSTEM_TEXT(fake) -> str:
    return fake.requests[0]["system"][0]["text"]


def b64_png(size=(1600, 900), color=(40, 80, 160), mode="RGB") -> str:
    import base64
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new(mode, size, color).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def test_a_picture_goes_to_claude_and_is_kept_as_a_visual_or_in_the_editor(client, fakes, on, monkeypatch):
    import base64
    import io
    from PIL import Image
    slug, p = new_project(client, "Attachment topic")
    tool(slug, "import_to_editor", project="", canvas="16:9", replace=False)

    def keep_it(request):   # (Claude reads the attachment's id from the note before the picture)
        note = [b["text"] for b in request["messages"][-2]["content"] if b["type"] == "text"][0]
        aid = note.split("attachment ")[1].split(".")[0]
        return FakeResponse(use("save_attachment", "tu1", project="", attachment=aid, place="visual", scene=2, shot=1),
                            use("save_attachment", "tu2", project="", attachment=aid, place="editor", scene=0, shot=0),
                            stop="tool_use")
    fake = claude_answers(monkeypatch, keep_it, FakeResponse(say("It is scene 2's visual, and in the Editor's media.")))
    tid = new_thread(client, slug)
    q = f"?project={slug}"
    sent = b64_png(mode="RGBA", color=(200, 30, 30, 0))
    r = client.post(f"/api/assistant/threads/{tid}/messages{q}", headers=H,
                    json={"text": "Use this sketch for scene 2, and put it in the editor", "context": {},
                          "images": [{"name": "my sketch.png", "type": "image/png", "data": sent}]})
    assert r.status_code == 200, r.get_json()
    wait(client, r.get_json()["job"]["id"])
    user = fake.requests[0]["messages"][-2]["content"]
    assert [b["type"] for b in user] == ["text", "image", "text"]
    assert user[0]["text"].startswith("<app-note>The creator attached a picture: my sketch.png (1600×900), attachment a")
    assert user[1]["source"]["media_type"] == "image/jpeg" and user[2]["text"].startswith("Use this sketch")
    with Image.open(io.BytesIO(base64.b64decode(user[1]["source"]["data"]))) as im:
        assert im.size == (1024, 576) and im.getpixel((10, 10))[0] > 240, "a transparent picture is sent on white"
    view = client.get(f"/api/assistant/threads/{tid}{q}").get_json()
    me = [i for i in view["items"] if i["type"] == "user"][0]
    assert me["text"] == "Use this sketch for scene 2, and put it in the editor"
    aid = me["attachments"][0]["id"]
    assert me["attachments"] == [{"id": aid, "name": "my sketch.png"}]
    got = client.get(f"/api/assistant/threads/{tid}/files/{aid}{q}")
    assert got.status_code == 200 and got.data == base64.b64decode(sent), "the original is kept as sent"
    assert client.get(f"/api/assistant/threads/{tid}/files/a0000000000{q}").status_code == 404
    shown = pl.load_manifest(p)[1]
    assert shown["provider"] == "Your file via the Assistant" and shown["chosen"] == "upload"
    doc = pl.load_document(p)
    added = [a for a in doc["assets"].values() if (a.get("prov") or {}).get("text") == "Your file via the Assistant"]
    assert len(added) == 1 and added[0]["name"] == "my sketch.png"
    tools = [i for i in view["items"] if i["type"] == "tool"]
    assert tools[0]["says"] == "Using the picture for scene 2" and tools[0]["refresh"] == {"kind": "project", "project": slug}
    assert "change" not in tools[0] and tools[1]["change"]["kind"] == "editor" and "refresh" not in tools[1]
    assert "Assistant: the picture my sketch.png used for scene 2" in (p / "activity.log").read_text()
    tool(slug, "undo", project="", change=tools[1]["change"]["id"])
    assert not [a for a in pl.load_document(p)["assets"].values() if (a.get("prov") or {}).get("text", "").endswith("Assistant")]
    # A picture alone is a message; what is not a picture, or too many, is refused before the turn
    claude_answers(monkeypatch, FakeResponse(say("A blue rectangle.")))
    r = client.post(f"/api/assistant/threads/{tid}/messages{q}", headers=H,
                    json={"text": "", "context": {}, "images": [{"name": "b.png", "type": "image/png", "data": b64_png((40, 30))}]})
    wait(client, r.get_json()["job"]["id"])
    assert [i for i in client.get(f"/api/assistant/threads/{tid}{q}").get_json()["items"] if i["type"] == "user"][1]["text"] == ""
    for images, said in (([{"name": "notes.doc", "data": base64.b64encode(b"hello").decode()}], "is not a PNG, JPG or WebP"),
                         ([{"name": "x.png", "data": "%%%"}], "did not arrive whole"),
                         ([{"name": "x.png", "data": sent}] * 5, "at most 4 pictures")):
        r = client.post(f"/api/assistant/threads/{tid}/messages{q}", headers=H, json={"text": "Look", "images": images})
        assert r.status_code == 400 and said in r.get_json()["error"], r.get_json()
    assert "There is no attachment" in tool_error(slug, "save_attachment", project="", attachment="a0123456789",
                                                  place="editor", scene=0, shot=0)
    folder = p / "assistant" / "files"
    assert len(list(folder.glob(f"{tid}-*"))) == 2
    assert client.delete(f"/api/assistant/threads/{tid}{q}", headers=H).status_code == 200
    assert not list(folder.glob(f"{tid}-*")), "a deleted thread takes its pictures with it"


def test_remember_keeps_notes_the_system_prompt_carries(client, fakes, on, monkeypatch, tmp_path):
    monkeypatch.setattr("videogen.config.ASSISTANT_DIR", str(tmp_path / "general"))
    slug, p = new_project(client, "Notes topic")
    assert "Notes" not in json.dumps(pl.system_blocks(slug, wu.ASSISTANT_HOST))
    out = tool(slug, "remember", project="", note="  Always  end with the question of the week. ")
    assert out["done"] == f"noted for {slug}: Always end with the question of the week."
    tool(slug, "remember", project="", note="Scene 3 keeps the NASA clip.")
    tool(None, "remember", project="", note="I spell in British English.")
    assert (p / "assistant" / "notes.md").read_text() == ("- Always end with the question of the week.\n"
                                                         "- Scene 3 keeps the NASA clip.\n")
    assert (tmp_path / "general" / "notes.md").read_text() == "- I spell in British English.\n"
    texts = [b["text"] for b in pl.system_blocks(slug, wu.ASSISTANT_HOST)]
    assert "Your notes about this video (the creator asked you to remember them):\n- Always end" in texts[-2]
    assert texts[-1].endswith("remember them):\n- I spell in British English.")
    general = [b["text"] for b in pl.system_blocks(None, wu.ASSISTANT_HOST)]
    assert "British English" in general[-1] and not any("question of the week" in t for t in general)
    assert "300 characters" in tool_error(slug, "remember", project="", note="x" * 301)
    assert "no video 'nope'" in tool_error(None, "remember", project="nope", note="Hi")
    q = f"?project={slug}"
    assert client.get(f"/api/assistant/notes{q}").get_json()["text"].startswith("- Always end")
    r = client.put(f"/api/assistant/notes{q}", json={"text": "- Only this one.\r\n\r\n"}, headers=H)
    assert r.status_code == 200 and r.get_json()["text"] == "- Only this one."
    assert (p / "assistant" / "notes.md").read_text() == "- Only this one.\n"
    assert client.put(f"/api/assistant/notes{q}", json={"text": "x" * 4001}, headers=H).status_code == 400
    assert client.put(f"/api/assistant/notes{q}", json={"text": "  "}, headers=H).get_json()["text"] == ""
    assert not (p / "assistant" / "notes.md").exists()
    assert client.get("/api/assistant/notes").get_json() == {"project": None, "text": "- I spell in British English.",
                                                            "max": 4000}
    assert pl.thread_list(slug) == [], "the notes are not a thread"


# ---------------------------------------------------------------- TASK-073: an animation from a brief
def storyboard_animation(client, title: str, monkeypatch, tmp_path):
    """An animation with a picture in its edit, a character in the library and a track in the music folder."""
    from test_editor import rgba_png, upload
    r = client.post("/api/projects", json={"kind": "animation", "title": title, "canvas": "16:9"}, headers=H)
    ani = r.get_json()["slug"]
    p = pl.PROJECTS_DIR / ani
    rover = upload(client, ani, rgba_png(), "rover.png", name="Rover").get_json()["asset"]
    cat, _ = pl.save_character(p, rover, "Cat")
    music = tmp_path / "music"
    music.mkdir()
    pl.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=3", "-ar", "44100", "-ac", "1",
            music / "calm.mp3"])
    monkeypatch.setattr("videogen.config.MUSIC_PATH", music)
    return ani, p, rover, cat["id"]


def test_a_storyboard_lays_out_the_free_parts_as_one_change_and_lists_the_paid_ones(client, fakes, on, monkeypatch,
                                                                                    tmp_path):
    ani, p, rover, cat = storyboard_animation(client, "Storyboard cartoon", monkeypatch, tmp_path)
    lib = tool(ani, "library_items")
    assert {"id": cat, "kind": "character", "name": "Cat"}.items() <= next(i for i in lib["items"] if i["id"] == cat).items()
    assert lib["music"] == ["calm.mp3"]
    before = client.get(f"/api/projects/{ani}/editor").get_json()["doc"]
    beats = [{"seconds": 3, "title": "Rover  wakes up", "background": {"asset": rover},
              "characters": [{"library": cat, "preset": "bounce"}], "narration": "Rover wakes up on Mars."},
             {"seconds": 2, "background": {"prompt": "A red  dusty plain at dusk"},
              "characters": [{"asset": rover, "x": 10, "y": 70, "to_x": 90, "scale": 30, "flip": True}]}]
    # A mistake anywhere changes nothing
    for bad, why in ((dict(beats[0], seconds=0), "Beat 1's seconds is a number from 1 to 60"),
                     (dict(beats[0], background={"library": "nope"}), "there is no library item 'nope'"),
                     (dict(beats[0], characters=[{"asset": rover, "preset": "spin"}]), "preset is slide_in, bounce"),
                     (dict(beats[0], background={"asset": "zzz"}), "there is no picture or clip 'zzz'")):
        assert why in tool_error(ani, "storyboard", project="", beats=[bad])
    assert "no music track 'nope.mp3'" in tool_error(ani, "storyboard", project="", beats=beats, music="nope.mp3")
    assert "1 to 40 beats" in tool_error(ani, "storyboard", project="", beats=[])
    assert client.get(f"/api/projects/{ani}/editor").get_json()["doc"]["rev"] == before["rev"]
    out = tool(ani, "storyboard", project="", beats=beats, music="calm.mp3", style="anime")
    assert out["editor_changed"] == ani and out["beats"] == [{"beat": 1, "start": 0.0, "end": 3.0},
                                                             {"beat": 2, "start": 3.0, "end": 5.0}]
    assert out["done"] == ("the edit: 2 beat(s) laid out from 0.0 to 5.0 s (6 clips, 1 from the library, music "
                           "“calm.mp3” played 2 times to fill it)")
    assert out["to_make"] == [
        {"action": "editor_narrate", "scene": 0, "options": {"text": "Rover wakes up on Mars.", "name": "Beat 1",
                                                             "place_at": 0.0, "place_len": 3.0, "captions": True}},
        {"action": "editor_generate", "scene": 0, "options": {"kind": "still", "style": "anime", "takes": 1,
                                                              "prompt": "A red dusty plain at dusk", "place_at": 3.0,
                                                              "place_len": 2.0}}]
    doc = client.get(f"/api/projects/{ani}/editor").get_json()["doc"]
    clips = doc["clips"]
    by_track = {t: [c for c in clips if c["track"] == t] for t in ("bg", "char", "title", "mus")}
    assert [(c["asset"], c["start"], c["len"]) for c in by_track["bg"]] == [(rover, 0, 90)]
    copied = by_track["char"][0]["asset"]
    assert doc["assets"][copied]["prov"]["library"] == cat and copied != rover
    first, walker = by_track["char"]
    assert (first["x"], first["y"], first["scale"], first["preset"], first["kfs"]) == (50.0, 62.0, 45.0, "bounce", [])
    assert walker["start"] == 90 and walker["len"] == 60 and walker["face"] and walker["flip"]
    assert [(k["f"], k["x"], k["y"], k["scale"]) for k in walker["kfs"]] == [(0, 10.0, 70.0, 30.0), (60, 90.0, 70.0, 30.0)]
    assert [(c["text"], c["y"], c["preset"], c["len"]) for c in by_track["title"]] == [("Rover wakes up", 14.0, "fade", 90)]
    music, again = by_track["mus"]
    frames = doc["assets"][music["asset"]]["frames"]
    assert (music["start"], music["len"]) == (0, frames) and frames < 150, "as long as the track, which is shorter"
    assert (again["asset"], again["start"], again["len"], again["fade_out"]) == (
        music["asset"], frames, 150 - frames, min(30, (150 - frames) // 2)), \
        "then again from its start to the end (a 3-second track is too short to crossfade)"
    assert doc["assets"][music["asset"]]["prov"]["text"] == "Your file via the Assistant"
    # Undo takes the layout back, and what it brought in (the library's copy, the music)
    tool(ani, "undo", project="", change=out["change"])
    back = client.get(f"/api/projects/{ani}/editor").get_json()["doc"]
    assert back["clips"] == before["clips"] and set(back["assets"]) == set(before["assets"])
    # The next storyboard starts after what the edit has, or where it is told
    one = [{"seconds": 1, "title": "The end"}]
    assert tool(ani, "storyboard", project="", beats=one)["beats"] == [{"beat": 1, "start": 0.0, "end": 1.0}]
    again = tool(ani, "storyboard", project="", beats=one)
    assert again["beats"] == [{"beat": 1, "start": 1.0, "end": 2.0}] and "to_make" not in again
    assert tool(ani, "storyboard", project="", beats=one, start=10)["beats"] == [{"beat": 1, "start": 10.0, "end": 11.0}]

def test_a_storyboards_paid_parts_are_placed_at_their_beats_when_their_jobs_finish(client, fakes, on, fal, quick,
                                                                                    monkeypatch, tmp_path):
    ani, p, rover, cat = storyboard_animation(client, "Placed cartoon", monkeypatch, tmp_path)
    out = tool(ani, "storyboard", project="", beats=[
        {"seconds": 3, "background": {"asset": rover}, "narration": "Rover wakes up. He looks around."},
        {"seconds": 2, "background": {"prompt": "A red plain"}}])
    assert "place_at is for editor_narrate" in tool_error(ani, "run_action", project="", action="editor_export",
                                                          options={"layout": "16:9", "place_at": 1})
    assert "place_at is the time in seconds" in tool_error(ani, "run_action", project="", action="editor_narrate",
                                                           options={"text": "Hi", "place_at": -1})
    fake = claude_answers(monkeypatch,
                          FakeResponse(use("plan", "tu1", project="", title="Narration and a background",
                                           steps=out["to_make"]), stop="tool_use"),
                          FakeResponse(say("Both are on the timeline.")),
                          FakeResponse(use("run_action", "tu2", project="", action="editor_narrate", scene=0,
                                           options={"text": "The end.", "name": "Outro", "place_at": 5}),
                                       stop="tool_use"),
                          FakeResponse(say("The outro is at 5 s.")))
    tid = new_thread(client, ani)
    card = card_of(ask(client, tid, "Make the paid parts", ani))
    assert [s["title"] for s in card["steps"]] == ["Narrate “Beat 1” in ElevenLabs voice test-voice",
                                                   "Make a background with AI"]
    assert [s["then"] for s in card["steps"]] == ["Then placed on Narration at 0 s, with its captions",
                                                  "Then placed on Background at 3 s for 2 s"]
    assert all("place_at" not in s["data"] for s in card["steps"]), "the job's own request is the button's"
    out = decide(client, tid, card["id"], "confirm", ani)
    result = json.loads(fake.requests[1]["messages"][-1]["content"][0]["content"])
    assert [s["status"] for s in result["steps"]] == ["done", "done"] and result["editor_changed"] == ani
    assert result["steps"][0]["placed"] == "“Narration · Beat 1” placed at 0.0 s on Narration, with 2 captions"
    assert result["steps"][1]["placed"].endswith("” placed at 3.0 s on Background")
    doc = pl.load_document(p)
    nar = next(c for c in doc["clips"] if c["track"] == "nar")
    jobs = {s["job"] for s in result["steps"]}
    assert nar["start"] == 0 and doc["assets"][nar["asset"]]["prov"]["ai"]["job"] in jobs
    caps = [c for c in doc["clips"] if c["track"] == "cap"]
    assert [c["text"] for c in caps] == ["Rover wakes up.", "He looks around."] and {c["link"] for c in caps} == {nar["id"]}
    assert caps[0]["start"] == 0 and caps[1]["start"] > caps[0]["start"] and caps[1]["start"] + caps[1]["len"] <= nar["len"]
    bg = [c for c in doc["clips"] if c["track"] == "bg"][-1]
    assert (bg["start"], bg["len"]) == (90, 60) and doc["assets"][bg["asset"]]["prov"]["ai"]["job"] in jobs
    view = out["view"]
    item = next(i for i in view["items"] if i.get("card") and i["card"]["id"] == card["id"])
    assert item["refresh"] == {"kind": "editor", "project": ani}, "the dock reloads the Editor"
    assert [s.get("placed") for s in card_of(view)["steps"]] == [s["placed"] for s in result["steps"]]
    # One job alone: its card says where the result goes, and it goes there (no captions unless asked)
    card = card_of(ask(client, tid, "And an outro at 5 s", ani))
    assert card["then"] == "Then placed on Narration at 5 s" and "place" in card and "data" not in card
    decide(client, tid, card["id"], "confirm", ani)
    outcome = json.loads(fake.requests[3]["messages"][-1]["content"][0]["content"])
    assert outcome["placed"] == "“Narration · Outro” placed at 5.0 s on Narration" and outcome["editor_changed"] == ani
    doc = pl.load_document(p)
    assert [c["start"] for c in doc["clips"] if c["track"] == "nar"] == [0, 150]
    assert len([c for c in doc["clips"] if c["track"] == "cap"]) == 2
    # A result that cannot be placed stays in the media, and says so
    gone = pl.place_result(wu.ASSISTANT_HOST, ani, "j-none", {"place_at": 1})
    assert gone["not_placed"].startswith("The result was made but not placed (its result is not in the Editor's media)")


def test_caption_cues_come_from_a_narrations_character_timings():
    text = "One two. Three"
    align = {"characters": list(text), "start": [i * 0.1 for i in range(len(text))],
             "end": [(i + 1) * 0.1 for i in range(len(text))]}
    cues = pl.align_cues(align)
    assert [c[2] for c in cues] == ["One two.", "Three"]
    assert [c[:2] for c in cues] == [pytest.approx((0.0, 0.8)), pytest.approx((0.9, 1.4))]
    assert pl.align_cues({}) == []


# ---------------------------------------------------------------- the answer streamed (TASK-074)
def test_the_answer_streams_to_the_turns_job_request_by_request(client, on, monkeypatch):
    fake = claude_answers(monkeypatch, FakeResponse(say("Let me look."), use("list_projects", "u1"), stop="tool_use"),
                          FakeResponse(say("You have **no videos** yet."), say("Start one from the Videos page.")))
    tid = new_thread(client)
    seen = []
    pl.run_turn(wu.ASSISTANT_HOST, None, tid, "What videos do I have?", live=lambda text, n: seen.append((n, text)))
    assert fake.calls == ["stream", "stream"] and all(s.closed for s in fake.streams)
    first = [t for n, t in seen if n == 1]
    assert first == ["", "Let ", "Let me ", "Let me look."]   # word by word, each the text so far
    second = [t for n, t in seen if n == 2]
    assert second[0] == "" and second[-1] == "You have **no videos** yet.\n\nStart one from the Videos page."
    assert all(b.startswith(a) for a, b in zip(second, second[1:]))
    view = client.get(f"/api/assistant/threads/{tid}").get_json()
    assert [i["type"] for i in view["items"]] == ["user", "assistant", "tool", "assistant", "assistant", "turn"]
    assert turn_of(view)["status"] == "done"
    # Through the web interface: the job carries the text so far, from the start, for the dock to poll
    claude_answers(monkeypatch, FakeResponse(say("Two words.")))
    r = client.post(f"/api/assistant/threads/{tid}/messages", json={"text": "And now?"}, headers=H)
    assert r.get_json()["job"]["live"] in ({"text": "", "request": 0}, {"text": "", "request": 1},
                                           {"text": "Two ", "request": 1}, {"text": "Two words.", "request": 1})
    j = wait(client, r.get_json()["job"]["id"])
    assert j["live"] == {"text": "Two words.", "request": 1}


def test_streaming_off_sends_the_request_whole(client, on, monkeypatch):
    monkeypatch.setenv("ASSISTANT_STREAM", "off")
    pl.configure()
    fake = claude_answers(monkeypatch, FakeResponse(say("Hello.")))
    tid = new_thread(client)
    r = client.post(f"/api/assistant/threads/{tid}/messages", json={"text": "Hi"}, headers=H)
    assert "live" not in r.get_json()["job"]
    j = wait(client, r.get_json()["job"]["id"])
    assert "live" not in j and fake.calls == ["create"]
    assert client.get("/api/status").get_json()["settings"]["ASSISTANT_STREAM"] is False
    assert client.put("/api/settings", json={"ASSISTANT_STREAM": True}, headers=H).status_code == 200
    assert pl.ASSISTANT_STREAM is True


def test_a_fallback_midway_starts_the_streamed_text_again(client, on, monkeypatch):
    fake = claude_answers(monkeypatch, FakeResponse(
        say("I would rather not"), {"type": "fallback", "from": {"model": "claude-opus-5-5"},
                                    "to": {"model": "claude-sonnet-5-5"}, "trigger": {"type": "refusal", "category": None}},
        say("Stars twinkle because air moves."), model="claude-sonnet-5-5"))
    tid = new_thread(client)
    seen = []
    pl.run_turn(wu.ASSISTANT_HOST, None, tid, "Why do stars twinkle?", live=lambda text, n: seen.append(text))
    restart = seen.index("", 1)   # (after "I would rather not" the text starts again)
    assert seen[restart - 1] == "I would rather not" and seen[-1] == "Stars twinkle because air moves."
    assert all(b.startswith(a) for a, b in zip(seen[restart:], seen[restart + 1:]))
    view = client.get(f"/api/assistant/threads/{tid}").get_json()
    assert [i["type"] for i in view["items"]] == ["user", "notice", "assistant", "turn"]
    assert fake.calls == ["stream"]


def test_stop_ends_a_streamed_answer_where_it_is_and_keeps_its_text(client, on, monkeypatch):
    long = "Once upon a time a small ball wanted to learn ping pong, and every morning it practised at the park."
    fake = claude_answers(monkeypatch, FakeResponse(say(long), use("list_projects", "u1"), stop="tool_use",
                                                    usage=fake_usage(1500, 300)))
    tid = new_thread(client)
    seen = []
    pl.run_turn(wu.ASSISTANT_HOST, None, tid, "Tell me a story", live=lambda text, n: seen.append(text),
                stopped=lambda: len(seen) >= 6)   # (Stop after five words)
    assert fake.streams[0].closed and seen[-1] == "Once upon a time a "
    t = pl.thread_load(None, tid)
    assert t["messages"][-1] == {"role": "assistant", "content": [{"type": "text", "text": "Once upon a time a "}]}
    view = client.get(f"/api/assistant/threads/{tid}").get_json()
    assert [i["type"] for i in view["items"]] == ["user", "assistant", "turn"]   # the tool call was never made
    assert turn_of(view)["status"] == "stopped" and turn_of(view)["priced"] is True
    spent = [e for e in pl.load_costs(None) if e["task"] == "assistant"][-1]
    assert spent["input_tokens"] == 1500 and spent["output_tokens"] == 5   # (19 characters received: at least 5)
    # The thread goes on: the kept text is sent back as the answer it was
    claude_answers(monkeypatch, FakeResponse(say("The end.")))
    view = ask(client, tid, "Go on")
    assert turn_of(view)["status"] == "done"
    # Stop as the answer begins: nothing is kept, and the input it was sent still counts
    fake = claude_answers(monkeypatch, FakeResponse(say("Never shown.")))
    before = len(pl.thread_load(None, tid)["messages"])
    pl.run_turn(wu.ASSISTANT_HOST, None, tid, "Again", stopped=lambda: bool(fake.streams))
    t = pl.thread_load(None, tid)
    assert [m["role"] for m in t["messages"][before:]] == ["user", "system"] and t["turns"][-1]["status"] == "stopped"
    spent = [e for e in pl.load_costs(None) if e["task"] == "assistant"][-1]
    assert spent["input_tokens"] == 1000 and spent["output_tokens"] == 1


def test_a_declined_streamed_answer_keeps_nothing_it_wrote(client, on, monkeypatch):
    claude_answers(monkeypatch, FakeResponse(say("Here is how to"), stop="refusal", explanation="A restricted topic."))
    tid = new_thread(client)
    view = ask(client, tid, "Something it declines")
    assert [i["type"] for i in view["items"]] == ["user", "turn"]
    assert turn_of(view)["status"] == "refusal" and turn_of(view)["note"] == "A restricted topic."
    assert [m["role"] for m in pl.thread_load(None, tid)["messages"]] == ["user", "system"]


def test_a_streamed_answer_through_the_sdk_is_kept_as_the_api_sent_it(client, on, monkeypatch):
    """The SDK's own stream over a mocked connection: the events of a real answer (a decline midway, then the
    fallback model's text), the request as it goes out, and the message the SDK assembles, saved unchanged."""
    import anthropic
    import httpx2
    fallback = {"type": "fallback", "from": {"model": "claude-opus-5-5"}, "to": {"model": "claude-sonnet-5-5"},
                "trigger": {"type": "refusal", "category": None}}
    used = {"input_tokens": 1500, "output_tokens": 1, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
    events = [
        {"type": "message_start", "message": {"id": "msg_1", "type": "message", "role": "assistant", "content": [],
                                              "model": "claude-opus-5-5", "stop_reason": None, "stop_sequence": None,
                                              "usage": used}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "I would rather"}},
        {"type": "content_block_stop", "index": 0},
        {"type": "content_block_start", "index": 1, "content_block": fallback},
        {"type": "content_block_stop", "index": 1},
        {"type": "content_block_start", "index": 2, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 2, "delta": {"type": "text_delta", "text": "Stars twinkle "}},
        {"type": "content_block_delta", "index": 2, "delta": {"type": "text_delta", "text": "because moving "}},
        {"type": "content_block_delta", "index": 2, "delta": {"type": "text_delta", "text": "air bends their light."}},
        {"type": "content_block_stop", "index": 2},
        {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None},
         "usage": {"output_tokens": 40, "iterations": [
             dict(used, type="message", model="claude-opus-5-5", output_tokens=10),
             dict(used, type="fallback_message", model="claude-sonnet-5-5", output_tokens=30)]}},
        {"type": "message_stop"},
    ]
    body = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()
    sent = []

    def answer(request):
        sent.append((request.headers.get("anthropic-beta"), json.loads(request.content)))
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=body)

    sdk = anthropic.Anthropic(api_key="sk-test", base_url="http://claude.test", max_retries=0,
                              http_client=httpx2.Client(transport=httpx2.MockTransport(answer)))
    monkeypatch.setattr(pl, "anthropic_client", lambda: sdk)
    tid = new_thread(client)
    seen = []
    pl.run_turn(wu.ASSISTANT_HOST, None, tid, "Why do stars twinkle?", live=lambda text, n: seen.append(text))
    beta, request = sent[0]
    assert request["stream"] is True and request["fallbacks"] == "default" and pl.ASSIST_FALLBACK_BETA in beta
    assert pl.ASSIST_BINDING_BETA in beta and request["thinking"]["block_binding"] == {"prefix_mismatch_behavior": "drop_block"}
    assert seen == ["", "I would rather", "", "Stars twinkle ", "Stars twinkle because moving ",
                    "Stars twinkle because moving air bends their light."]
    kept = pl.thread_load(None, tid)["messages"][-1]
    assert kept == {"role": "assistant", "content": [{"type": "text", "text": "I would rather"}, fallback,
                                                     {"type": "text", "text": "Stars twinkle because moving air bends their light."}]}
    view = client.get(f"/api/assistant/threads/{tid}").get_json()
    assert [i["type"] for i in view["items"]] == ["user", "notice", "assistant", "turn"]
    assert turn_of(view)["model"] == "claude-sonnet-5-5" and turn_of(view)["fallback"] is True
    charged = {e["model"]: e["output_tokens"] for e in pl.load_costs(None) if e["task"] == "assistant"}
    assert charged == {"claude-opus-5-5": 10, "claude-sonnet-5-5": 30}


def test_on_screen_text_is_set_replaced_and_removed(client, fakes, on, monkeypatch):
    slug, p = new_project(client, "On-screen text topic")
    scenes = lambda: pl.load_json(p / "script.json")["scenes"]
    out = tool(slug, "set_on_screen_text", project="", scene=2, text="  Narration   no. 1 ", anchor="number")
    assert out["done"] == "scene 2's on-screen text set to “Narration no. 1”, from the word “number”"
    assert scenes()[1]["callout"] == {"text": "Narration no. 1", "anchor": "number"} and "note" not in out
    assert "; on-screen text “Narration no. 1” (from “number”)" in tool(slug, "project_brief", project="")
    out = tool(slug, "set_on_screen_text", project="", scene=2, text="Tilt: 23.4°", anchor="")
    assert out["done"] == "scene 2's on-screen text set to “Tilt: 23.4°” (it was “Narration no. 1”)"
    assert scenes()[1]["callout"] == {"text": "Tilt: 23.4°", "anchor": ""}
    assert tool(slug, "undo", project="", change=out["change"])["undone"] == out["change"]
    assert scenes()[1]["callout"]["text"] == "Narration no. 1"
    out = tool(slug, "set_on_screen_text", project="", scene=2, text="", anchor="")
    assert out["done"] == "scene 2's on-screen text “Narration no. 1” removed" and "callout" not in scenes()[1]
    for args, why in (({"text": "x" * 33, "anchor": ""}, "at most 32 characters, and “xxx"),
                      ({"text": "Fine", "anchor": "blue sky"}, "one word of the narration, not “blue sky”"),
                      ({"text": "Fine", "anchor": "Uranus"}, "“Uranus” is not a word of scene 3's narration"),
                      ({"text": "", "anchor": ""}, "Scene 3 has no on-screen text to remove")):
        assert why in tool_error(slug, "set_on_screen_text", project="", scene=3, **args)
    assert "There is no scene 9" in tool_error(slug, "set_on_screen_text", project="", scene=9, text="A", anchor="")
    monkeypatch.setattr("videogen.config.CALLOUTS", False)
    out = tool(slug, "set_on_screen_text", project="", scene=1, text="Off for now", anchor="video.")
    assert scenes()[0]["callout"]["anchor"] == "video." and "Settings → Video (CALLOUTS)" in out["note"]


def test_a_chart_is_set_from_the_chat_and_drawn_as_the_scene_picture(client, fakes, on):
    slug, p = new_project(client, "Chart from chat topic")
    assert client.put("/api/settings", headers=H, json={"CHART_ANIMATE": False}).status_code == 200   # (a picture: no FFmpeg here)
    bars = [{"label": "Northern winter", "value": 89}, {"label": "Northern summer", "value": 93.6}]
    out = tool(slug, "set_chart", project="", scene=3, title="Days in each half", unit="days", bars=bars)
    assert out["done"] == "scene 3's chart set to “Days in each half” (2 bars, still)" and "use_chart" in out["next"]
    chart = pl.load_json(p / "script.json")["scenes"][2]["chart"]
    assert chart == {"title": "Days in each half", "unit": "days", "items": [{"label": "Northern winter", "value": 89.0},
                                                                             {"label": "Northern summer", "value": 93.6}]}
    assert "chart “Days in each half” (2 bars, still; not shown yet)" in tool(slug, "project_brief", project="")
    run_job(client, slug, action="use_chart", scene=2)   # (what run_action use_chart starts: free, no card)
    assert pl.load_manifest(p)[2]["source"] == "chart"
    assert "chart “Days in each half” (2 bars, still; shown)" in tool(slug, "project_brief", project="")
    for kw, why in ((dict(bars=bars[:1]), "2 to 8 bars, not 1"),
                    (dict(bars=bars * 5), "2 to 8 bars, not 10"),
                    (dict(bars=[bars[0], {"label": "", "value": 1}]), "Bar 2 needs a label"),
                    (dict(bars=[bars[0], {"label": "x" * 25, "value": 1}]), "Bar 2 needs a label of 1 to 24 characters"),
                    (dict(bars=[bars[0], {"label": "Less", "value": -1}]), "Bar 2 (“Less”) needs a number of 0 or more"),
                    (dict(bars=[bars[0], {"label": "Yes", "value": True}]), "bars[1].value must be a number"),
                    (dict(bars=bars, title=""), "needs a title of 1 to 60 characters"),
                    (dict(bars=bars, unit="light-seconds"), "The unit is at most 12 characters")):
        args = {"title": "T", "unit": "", **kw}
        assert why in tool_error(slug, "set_chart", project="", scene=3, **args)
    out = tool(slug, "set_chart", project="", scene=3, title="", unit="", bars=[])
    assert out["done"] == "scene 3's chart “Days in each half” removed" and "next" not in out
    assert "chart" not in pl.load_json(p / "script.json")["scenes"][2]
    assert tool(slug, "undo", project="", change=out["change"])["undone"] == out["change"]
    assert pl.load_json(p / "script.json")["scenes"][2]["chart"]["title"] == "Days in each half"
    assert "Scene 1 has no chart to remove" in tool_error(slug, "set_chart", project="", scene=1, title="", unit="", bars=[])


def test_a_chart_from_the_chat_has_a_kind_a_look_a_build_and_a_background(client, fakes, on):
    slug, p = new_project(client, "Chart kinds from chat topic")
    parts = [{"label": "Nitrogen", "value": 78}, {"label": "Oxygen", "value": 21}, {"label": "The rest", "value": 1}]
    base = dict(project="", scene=2, title="What the air is made of", unit="%", bars=parts)
    items = [{"label": b["label"], "value": float(b["value"])} for b in parts]

    def kept():
        return pl.load_json(p / "script.json")["scenes"][1]["chart"]

    out = tool(slug, "set_chart", **base, kind="donut", look="light", build="off", seconds=0, background="#0B1F3A")
    assert out["done"] == "scene 2's chart set to “What the air is made of” (a ring of 3 parts, on #0b1f3a, still)"
    assert "options.shot" in out["next"]
    assert kept() == {"title": "What the air is made of", "unit": "%", "items": items, "type": "donut", "theme": "light",
                      "animate": False, "background": "#0b1f3a"}
    # Claude sends every input; a null where one does not apply is the default, and the chart keeps only what was chosen
    out = tool(slug, "set_chart", **base, kind=None, look=None, build=None, seconds=None, background=None)
    assert kept() == {"title": "What the air is made of", "unit": "%", "items": items}
    assert out["done"].endswith("(3 bars, building up in 2 s) in place of “What the air is made of”")
    # The picture the scene shows now goes behind the chart, kept for the video's charts
    assert "Scene 2 has no visual there yet" in tool_error(slug, "set_chart", **base, kind="pie", background="scene")
    r = client.post(f"/api/projects/{slug}/scenes/1/visual", headers=H, content_type="multipart/form-data",
                    data={"file": (io.BytesIO(png_bytes((200, 40, 40))), "sky.png"), "credit": "", "shot": "1"})
    assert r.status_code == 200, r.get_json()
    out = tool(slug, "set_chart", **base, kind="pie", build="on", seconds=1.5, background="scene")
    picture = kept()["background"]
    assert re.fullmatch(r"bg_[0-9a-f]{12}\.jpg", picture) and (p / "charts" / picture).is_file()
    assert (kept()["type"], kept()["animate"], kept()["seconds"]) == ("pie", True, 1.5)
    assert "(a pie of 3 parts, over a picture, building up in 1.5 s)" in out["done"]
    assert ("chart “What the air is made of” (a pie of 3 parts, over a picture, building up in 1.5 s; not shown yet)"
            in tool(slug, "project_brief", project=""))
    # A kept picture is given again by its name; the chart, still now, is shown beside the scene's picture
    tool(slug, "set_chart", **base, kind="pie", build="off", background=picture)
    assert kept()["background"] == picture and kept()["animate"] is False
    run_job(client, slug, action="use_chart", scene=1, shot=2)   # (what run_action use_chart with options.shot 2 starts)
    assert "(a pie of 3 parts, over a picture, still; shown as shot 2)" in tool(slug, "project_brief", project="")
    out = tool(slug, "set_chart", **base, kind="column", build="off", background=picture)
    assert out["next"] == "the scene still shows the chart as it was: run_action use_chart with options.shot 2 draws it again (free)"
    for kw, why in ((dict(kind="radar"), "kind must be one of"),
                    (dict(look="neon"), "look must be one of"),
                    (dict(build="yes"), "build must be one of"),
                    (dict(seconds=9), "builds up in 0.5 to 6 seconds"),
                    (dict(seconds=0.2), "builds up in 0.5 to 6 seconds"),
                    (dict(background="blue"), "background is empty, a colour as #rrggbb"),
                    (dict(background="bg_0123456789ab.jpg"), "keeps no picture bg_0123456789ab.jpg"),
                    (dict(kind="pie", bars=[{"label": "a", "value": 0}, {"label": "b", "value": 0}]), "add up to more than 0")):
        assert why in tool_error(slug, "set_chart", **{**base, **kw}), kw
    assert kept()["type"] == "column"                                   # (a refused call changes nothing)
    # A chart is not a background for a chart
    run_job(client, slug, action="use_chart", scene=1)
    assert "is a chart itself" in tool_error(slug, "set_chart", **base, background="scene")
    out = tool(slug, "set_chart", **base, kind="line", build="off", background=picture)
    assert out["next"] == "the scene still shows the chart as it was: run_action use_chart draws it again (free)"
    # What Claude is told
    d = next(t for t in pl.assist_definitions() if t["name"] == "set_chart")
    assert d["input_schema"]["required"] == ["project", "scene", "title", "unit", "bars", "kind", "look", "build",
                                             "seconds", "background"]
    assert d["input_schema"]["properties"]["kind"]["enum"] == ["", "bar", "column", "line", "pie", "donut"]
    assert "a pie or a ring" in pl.assistant.ASSIST_SYSTEM and "beside the scene's other visuals" in pl.ASSIST_ACTIONS["use_chart"][1]


def test_the_assistant_is_told_it_can_set_on_screen_text_and_charts(client, on):
    names = {t["name"] for t in pl.assistant.assist_definitions()}
    assert {"set_on_screen_text", "set_chart"} <= names
    assert "set_on_screen_text" in pl.assistant.ASSIST_SYSTEM and "run_action use_chart" in pl.assistant.ASSIST_SYSTEM


def states(view) -> list[tuple]:
    return [(s["label"], s["state"]) + ((s["note"],) if s.get("note") else ()) for s in view["suggestions"]]


def test_fix_chips_become_a_list_that_follows_what_became_of_each(client, fakes, on, quick, monkeypatch):
    slug, p = new_project(client, "Suggestions topic")
    chips = ["Put “Tilt” on screen in scene 2", "Use the chart for scene 3", "Narrate scene 2 again",
             "Add a second shot to scene 4", "Find a new visual for scene 1"]
    review = say("**Checks**\n" + "\n".join(f"- Point {k}. [{c}](#fix)" for k, c in enumerate(chips)))
    fake = claude_answers(monkeypatch,
                          FakeResponse(review),
                          FakeResponse(use("set_on_screen_text", "tu1", project="", scene=2, text="Tilt", anchor=""),
                                       stop="tool_use"),
                          FakeResponse(say("Scene 2 shows “Tilt”. Also: [Narrate scene 2 again](#fix)")),
                          FakeResponse(use("run_action", "tu2", project="", action="use_chart", scene=3, options={}),
                                       stop="tool_use"),
                          FakeResponse(say("Scene 3 has no chart yet.")),
                          FakeResponse(use("run_action", "tu3", project="", action="revoice", scene=2, options={}),
                                       stop="tool_use"),
                          FakeResponse(say("All right, not now.")),
                          FakeResponse(say("Both are done.")),
                          FakeResponse(use("suggestions", "tu4", marks=[{"label": "use the chart for scene 3",
                                                                          "state": "skipped",
                                                                          "note": "no numbers to chart"}]),
                                       stop="tool_use"),
                          FakeResponse(say("Two are left.")))
    tid = new_thread(client, slug)
    view = ask(client, tid, "Review this video", slug)
    assert states(view) == [(c, "open") for c in chips]   # (offered again later: still one item)
    view = ask(client, tid, "Put “Tilt” on screen in scene 2", slug)
    assert states(view)[0] == (chips[0], "done") and len(view["suggestions"]) == 5
    view = ask(client, tid, "use the chart for scene 3.", slug)   # (as typed: case and a full stop do not count)
    label, state, note = states(view)[1]
    assert state == "failed" and "Scene 3 has no chart yet" in note
    view = ask(client, tid, "Narrate scene 2 again", slug)
    assert states(view)[2] == (chips[2], "asked")   # (its card waits)
    out = decide(client, tid, card_of(view)["id"], "decline", slug)
    assert states(out["view"])[2] == (chips[2], "declined", "nothing was started")
    # The creator's own marks: Skip, Done and Reopen, each refused when it names nothing of the thread
    url = f"/api/assistant/threads/{tid}/suggestions?project={slug}"
    r = client.post(url, json={"label": chips[3], "state": "skipped"}, headers=H)
    assert r.status_code == 200 and r.get_json()["thread"]["suggestions"][3]["state"] == "skipped"
    assert r.get_json()["thread"]["suggestions"][3]["by"] == "creator"
    r = client.post(url, json={"label": chips[0], "state": "open"}, headers=H)
    assert r.get_json()["thread"]["suggestions"][0]["state"] == "open"
    assert client.post(url, json={"label": "Paint it red", "state": "done"}, headers=H).status_code == 400
    assert client.post(url, json={"label": chips[0], "state": "failed"}, headers=H).status_code == 400
    # Several asked in one message: each line is asked for, and asking again lifts the creator's mark
    view = ask(client, tid, f"Please do these, one after another:\n- {chips[3]}\n- {chips[4]}", slug)
    assert states(view)[3:] == [(chips[3], "answered", "nothing was changed"), (chips[4], "answered", "nothing was changed")]
    assert "add a second shot to scene 4" not in pl.thread_load(slug, tid)["marks"]
    # Claude reads the list and marks what cannot be done
    view = ask(client, tid, "What is left?", slug)
    assert states(view)[1] == (chips[1], "skipped", "no numbers to chart") and view["suggestions"][1]["by"] == "assistant"
    listed = json.loads(fake.requests[-1]["messages"][-1]["content"][0]["content"])
    assert listed["counts"] == {"open": 1, "skipped": 1, "declined": 1, "answered": 2}
    assert listed["suggestions"][0] == {"label": chips[0], "state": "open", "by": "creator"}
    # Switched off, the thread shows the chips only
    monkeypatch.setattr("videogen.config.ASSISTANT_SUGGESTIONS", False)
    assert client.get(f"/api/assistant/threads/{tid}?project={slug}").get_json()["suggestions"] == []


def test_what_became_of_a_suggestion_follows_its_turn(client):
    chip = {"type": "assistant", "text": "[Make the clip](#fix)"}
    ask_ = {"type": "user", "text": "Make the clip"}
    end = {"type": "turn", "status": "done"}
    card = lambda status, job: {"type": "tool", "card": {"status": status}, **({"job": job} if job else {})}
    after = lambda *mid: pl.assistant.suggestion_list({}, [chip, ask_, *mid, end])[0]
    assert after(card("confirmed", {"status": "done"}))["state"] == "done"
    failed = after(card("confirmed", {"status": "failed", "label": "Generate AI visuals", "error": "fal.ai answered 422"}))
    assert (failed["state"], failed["note"]) == ("failed", "Generate AI visuals failed: fal.ai answered 422")
    assert after({"type": "tool", "error": "No chart", "done": True}, {"type": "tool", "change": {"id": "c1"}})["state"] == "done"
    assert after({"type": "tool", "done": True})["state"] == "answered"   # (a read, then words: nothing changed)
    running = pl.assistant.suggestion_list({}, [chip, ask_, {"type": "tool", "card": {"status": "waiting"}},
                                               {"type": "turn", "status": "waiting"}])[0]
    assert running["state"] == "asked"


def test_a_suggestion_key_ignores_case_spaces_and_the_full_stop(client):
    assert pl.suggestion_key("  Use the CHART for  scene 3. ") == "use the chart for scene 3"
    assert pl.assistant.asked_keys("Do these:\n- Use the chart for scene 3\n2. Narrate scene 4\nthanks") == \
        ["do these: - use the chart for scene 3 2. narrate scene 4 thanks", "use the chart for scene 3", "narrate scene 4"]
    assert pl.assistant.ASSIST_TOOLS["suggestions"].kind == "read"
    assert "call suggestions when they ask what is left" in pl.assistant.ASSIST_SYSTEM


def test_a_generated_visual_goes_where_the_card_says(client, fakes, on, quick, fal, monkeypatch):
    slug, p = new_project(client, "Placed visual topic")
    fake = claude_answers(monkeypatch,
                          FakeResponse(use("run_action", "tu1", project="", action="generate_visual", scene=2,
                                           options={"prompt": "the lava cools", "shot": 2}), stop="tool_use"),
                          FakeResponse(say("Scene 2 needs a picture first.")),
                          FakeResponse(use("run_action", "tu2", project="", action="generate_visual", scene=2,
                                           options={"prompt": "a lava river", "count": 2, "shot": 1}),
                                       stop="tool_use"),
                          FakeResponse(say("Scene 2 shows it now.")),
                          FakeResponse(use("run_action", "tu3", project="", action="generate_visual", scene=2,
                                           options={"prompt": "the lava cools", "shot": 2}), stop="tool_use"),
                          FakeResponse(say("Not now, then.")),
                          FakeResponse(use("run_action", "tu4", project="", action="generate_visual", scene=3,
                                           options={"prompt": "a cold rock", "kind": "image"}), stop="tool_use"),
                          FakeResponse(say("Not now, then.")))
    tid = new_thread(client, slug)
    view = ask(client, tid, "Make a second picture for scene 2", slug)
    result = fake.requests[1]["messages"][-1]["content"][0]
    assert result["is_error"] and "Scene 2 needs its main visual before extra shots" in result["content"]
    assert not [i for i in view["items"] if i.get("card")] and not fal.calls["posts"]   # (no card: refused first)
    view = ask(client, tid, "Make two pictures for scene 2 and use one", slug)
    card = card_of(view)
    assert card["title"] == "Generate 2 AI images for scene 2"
    assert card["then"].startswith("Then used as scene 2's main visual and shot 2. Scene 2 lasts ")
    assert ": each new picture is on screen " in card["then"]
    out = decide(client, tid, card["id"], "confirm", slug)
    wait(client, out["started"]["id"])
    outcome = json.loads(fake.requests[3]["messages"][-1]["content"][0]["content"])
    assert outcome["status"] == "done" and any(line.startswith("Scene 2 now uses") for line in outcome["log"])
    assert any(line.startswith("Kept in the AI visuals: ai:") for line in outcome["log"])
    assert pl.load_json(p / "assets.json")[1]["id"] == pl.ai_items(p)[0]["id"]
    # Declined: nothing was set beforehand, so nothing changes
    script = (p / "script.json").read_text()
    card = card_of(ask(client, tid, "And a second shot for it", slug))
    assert card["title"] == "Generate an AI image for scene 2"
    assert card["then"].startswith("Then used as shot 2 of scene 2, beside its main visual. Scene 2 lasts ")
    decide(client, tid, card["id"], "decline", slug)
    assert (p / "script.json").read_text() == script and len(pl.ai_items(p)) == 2
    assert [s["id"] for s in pl.load_json(p / "assets.json")[1]["shots"]] == [pl.ai_items(p)[1]["id"]]
    # No shot: the card says the video does not change
    card = card_of(ask(client, tid, "Make a picture for scene 3 to look at", slug))
    assert card["then"] == "Kept in the AI visuals: nothing in the video changes until one is picked"
    decide(client, tid, card["id"], "decline", slug)
    assert "options.shot" in pl.assistant.ASSIST_SYSTEM and "no set_shots before a card" in pl.assistant.ASSIST_SYSTEM


LOOK_FOUND = [{"id": "pexels-7", "kind": "image", "provider": "pexels", "source": "stock_photo", "title": "Sun",
               "thumb": "https://example.org/sun.jpg", "url": "https://example.org/sun-big.jpg", "credit": "Someone"},
              {"id": "pexels-8", "kind": "video", "provider": "pexels", "source": "stock_video", "title": "Orbit",
               "thumb": "https://example.org/orbit.jpg", "url": "https://example.org/orbit.mp4", "duration": 8,
               "credit": "Someone"}]


def blocks_of(out) -> tuple[dict, list[str], list[dict]]:
    """A tool result with pictures: its data, the captions and the image blocks."""
    assert isinstance(out, list) and out[0]["type"] == "text"
    return (json.loads(out[0]["text"]), [b["text"] for b in out[1:] if b["type"] == "text"],
            [b for b in out if b["type"] == "image"])


def test_the_assistant_looks_at_a_scenes_visuals_and_at_search_results(client, fakes, on, quick, monkeypatch):
    import base64
    import io
    from PIL import Image
    slug, p = new_project(client, "Look topic")
    assert tool(slug, "look_at_visuals", project="", scene=2, candidates=[])["note"] == "The scene has no visual yet."
    # Scene 2 shows a 3-second clip, then a picture as its second shot
    (p / "ai").mkdir(exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=3:size=640x360:rate=24",
                    "-pix_fmt", "yuv420p", str(p / "ai" / "clip.mp4")], check=True)
    (p / "ai" / "pic.png").write_bytes(png_bytes())
    pl.use_visual(p, 1, {"kind": "video", "file": "clip.mp4", "id": "ai:clip", "credit": "AI clip", "source": "ai",
                         "provider": "AI (fal.ai)"})
    pl.use_visual(p, 1, {"kind": "image", "file": "pic.png", "id": "ai:pic", "credit": "AI picture", "source": "ai",
                         "provider": "AI (fal.ai)"}, shot=2)
    script = project(client, slug)["script"]
    script["scenes"][1]["shots"] = 2
    assert client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script}).status_code == 200
    out, bad = pl.run_tool(wu.ASSISTANT_HOST, slug, "look_at_visuals", {"project": "", "scene": 2, "candidates": []})
    assert not bad
    data, captions, images = blocks_of(out)
    assert data["scene"] == 2 and data["narration"] and [v["shot"] for v in data["visuals"]] == [1, 2]
    clip, pic = data["visuals"]
    assert clip["kind"] == "video" and abs(clip["clip_seconds"] - 3) < 0.2 and pic["kind"] == "image"
    assert clip["on_screen"] + pic["on_screen"] == pytest.approx(data["seconds"], abs=0.2)
    assert captions[0].startswith("Scene 2, shot 1 (its main visual): a clip from AI (fal.ai), on screen ")
    assert "The clip lasts 3.0 s" in captions[0] and "frames at 0.24 s, 1.5 s, 2.76 s of the file" in captions[0]
    assert captions[1].startswith("Scene 2, shot 2 (an extra shot): a picture from AI (fal.ai)")
    assert [b["source"]["type"] for b in images] == ["base64", "base64"]   # (the video's own files: small copies)
    strip, still = (Image.open(io.BytesIO(base64.b64decode(b["source"]["data"]))) for b in images)
    assert strip.size == (3 * 200 + 2 * 6, 112) and max(still.size) == 320   # (an even height: 200 x 112)
    assert all(len(b["source"]["data"]) < 40000 for b in images)   # (small: the upload stays short)
    # Search results: by their links (nothing uploaded); one not found in this video's searches says so
    monkeypatch.setattr(pl, "search_candidates", lambda source, query, page: (LOOK_FOUND, []))
    tool(slug, "search_visuals", project="", scene=2, query="sun", source="stock_photo")
    out, bad = pl.run_tool(wu.ASSISTANT_HOST, slug, "look_at_visuals",
                           {"project": "", "scene": 2, "candidates": ["pexels-8", "pexels-7", "pexels-99"]})
    data, captions, images = blocks_of(out)
    assert [b["source"] for b in images] == [{"type": "url", "url": "https://example.org/orbit.jpg"},
                                             {"type": "url", "url": "https://example.org/sun.jpg"}]
    assert captions == ["pexels-8: a clip (its first frame) from pexels, 8 s, “Orbit”", "pexels-7: a picture from pexels, “Sun”"]
    assert data["results"][2] == {"id": "pexels-99", "error": "not in a search result for this video: call search_visuals again"}
    other, _ = new_project(client, "Another look topic")
    assert "not in a search result" in tool(other, "look_at_visuals", project="", scene=1, candidates=["pexels-7"])["results"][0]["error"]
    # Switched off in Settings: refused, with what to do instead
    monkeypatch.setattr("videogen.config.ASSISTANT_LOOK", False)
    assert "does not allow pictures" in tool_error(slug, "look_at_visuals", project="", scene=2, candidates=[])
    assert "look_at_visuals" in pl.assistant.ASSIST_SYSTEM and "never by its title alone" in pl.assistant.ASSIST_SYSTEM


def test_a_picture_the_api_cannot_fetch_is_left_out_and_the_turn_goes_on(client, fakes, on, quick, monkeypatch):
    slug, p = new_project(client, "Unfetched topic")
    monkeypatch.setattr(pl, "search_candidates", lambda source, query, page: (LOOK_FOUND, []))
    unfetched = RuntimeError("messages.3.content.0.content.2.image.source.url: Unable to download the file. "
                             "Please verify the URL and try again.")
    unfetched.status_code = 400
    fake = claude_answers(monkeypatch,
                          FakeResponse(use("search_visuals", "tu1", project="", scene=2, query="sun", source="stock_photo"),
                                       stop="tool_use"),
                          FakeResponse(use("look_at_visuals", "tu2", project="", scene=2, candidates=["pexels-7"]),
                                       stop="tool_use"),
                          unfetched,
                          FakeResponse(say("I could not see that one.")))
    tid = new_thread(client, slug)
    view = ask(client, tid, "Which sun picture suits scene 2?", slug)
    assert turn_of(view)["status"] == "done" and view["items"][-2]["text"] == "I could not see that one."
    sent, again = (fake.requests[k]["messages"][-1]["content"][0] for k in (2, 3))
    assert sent["tool_use_id"] == again["tool_use_id"] == "tu2"
    assert sent["content"][2] == {"type": "image", "source": {"type": "url", "url": "https://example.org/sun.jpg"}}
    assert again["content"][2] == {"type": "text", "text": "[The picture at https://example.org/sun.jpg could not be "
                                                           "fetched, so it is not shown.]"}
    assert '"type": "url"' not in (p / "assistant" / f"{tid}.json").read_text()   # (kept so: not sent again)
    other = RuntimeError("messages.1: some other problem")
    other.status_code = 400
    assert not pl.assistant.unfetched_picture(other) and pl.assistant.unfetched_picture(unfetched)


def test_a_clip_card_says_how_it_fills_the_scene(client, fakes, on, quick, monkeypatch):
    import re
    monkeypatch.setattr(pl, "FAL_KEY", "fal-secret")
    monkeypatch.setattr(pl, "AI_VISUALS", "images_and_video")
    slug, p = new_project(client, "Covered scene topic")
    script = project(client, slug)["script"]
    script["scenes"][1]["narration"] = " ".join(["Lava flows slowly down the side of the mountain at night."] * 4)
    assert client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script}).status_code == 200
    claude_answers(monkeypatch,
                   FakeResponse(use("run_action", "tu1", project="", action="generate_visual", scene=2,
                                    options={"prompt": "lava", "kind": "video", "shot": 1}), stop="tool_use"),
                   FakeResponse(say("Not now, then.")),
                   FakeResponse(use("run_action", "tu2", project="", action="generate_visual", scene=2,
                                    options={"prompt": "lava", "kind": "video", "count": 3, "shot": 1}), stop="tool_use"),
                   FakeResponse(say("Not now, then.")))
    tid = new_thread(client, slug)
    card = card_of(ask(client, tid, "Make a clip for scene 2", slug))
    assert card["title"] == "Generate an AI clip for scene 2"
    m = re.fullmatch(r"Then used as scene 2's main visual\. Scene 2 lasts ([\d.]+) s: with what it has now, the "
                     r"5-second clip would play about (\d+) times to fill it; more shots would cover it without repeats",
                     card["then"])
    assert m and int(m[2]) == round(float(m[1]) / 5)
    decide(client, tid, card["id"], "decline", slug)
    card = card_of(ask(client, tid, "Make clips that cover scene 2", slug))
    assert card["title"] == "Generate 3 AI clips for scene 2" and card["estimate"]["items"][0]["what"] == "3 5-second AI video clips"
    assert card["then"].startswith("Then used as scene 2's main visual, shot 2 and shot 3. Scene 2 lasts ")
    m = re.search(r"Scene 2 lasts ([\d.]+) s: (.*)", card["then"])
    each = float(m[1]) / 3
    assert m[2] == (f"each new clip is on screen about {round(each, 1):g} s of its 5 s" if each < 4.9 else
                    "each new clip plays once" if each <= 5.25 else
                    f"each new clip is on screen about {round(each, 1):g} s, a little longer than its 5 s, so it starts "
                    "again briefly" if each < 7.5 else m[2])
    decide(client, tid, card["id"], "decline", slug)
    assert "Cover the whole scene" in pl.assistant.ASSIST_SYSTEM and "1 to 3 clips" in pl.assistant.ASSIST_ACTIONS["generate_visual"][1]


def test_an_answer_offers_few_fix_chips_the_most_important_first(client, fakes, on, quick, monkeypatch):
    slug, p = new_project(client, "Few chips topic")
    fake = claude_answers(monkeypatch, FakeResponse(use("review_video", "tu1", project=""), stop="tool_use"),
                          FakeResponse(say("Fine.")))
    tid = new_thread(client, slug)
    ask(client, tid, "Review this video", slug)
    system = fake.requests[0]["system"][0]["text"]
    assert "Offer at most 5 chips in one answer, the most important first" in system and "{max_chips}" not in system
    result = fake.requests[1]["messages"][-1]["content"][0]["content"]
    data = json.loads(result if isinstance(result, str) else result[0]["text"])
    assert data["chips"] == "Offer at most 5 fixes as chips in this answer, the most important first; say how many more you found."
    # The number comes from Settings → Assistant (1 to 15)
    r = client.put("/api/settings", json={"ASSISTANT_MAX_CHIPS": 3}, headers=H)
    assert r.status_code == 200 and r.get_json()["settings"]["ASSISTANT_MAX_CHIPS"] == 3 and pl.ASSISTANT_MAX_CHIPS == 3
    assert "Offer at most 3 chips in one answer" in pl.assistant.system_text()
    assert any("ASSISTANT_MAX_CHIPS" in keys for _, _, keys in pl.assistant.ASSIST_SETTING_SECTIONS)
    for value, kept in ((40, 15), (0, 1)):
        assert client.put("/api/settings", json={"ASSISTANT_MAX_CHIPS": value}, headers=H).status_code == 200
        assert pl.ASSISTANT_MAX_CHIPS == kept


def test_a_summarised_thread_keeps_asking_for_compaction(client, on, monkeypatch):
    """The API takes a compaction block back only in a request that asks for compaction (a 400 on 2026-12-22: the
    request after the summary, its prompt short again, went without)."""
    monkeypatch.setattr(pl.assistant, "_assist_unsupported", set())
    summary = {"type": "compaction", "content": "The creator said hello twice.", "encrypted_content": "abc"}
    fake = claude_answers(monkeypatch,
                          FakeResponse(say("First."), usage=fake_usage(input_tokens=pl.ASSIST_COMPACT_AT + 1)),
                          FakeResponse(summary, say("Second."), usage=fake_usage(input_tokens=38000)),
                          FakeResponse(say("Third.")))
    tid = new_thread(client)
    views = [ask(client, tid, text) for text in ("Hi", "And?", "Still there?")]
    edit = {"edits": [{"type": "compact_20260112"}]}
    assert [(pl.ASSIST_COMPACT_BETA in r["betas"], r.get("context_management")) for r in fake.requests] == [
        (False, None), (True, edit), (True, edit)]
    assert summary in [b for m in fake.requests[2]["messages"] if isinstance(m["content"], list) for b in m["content"]]
    assert {"type": "notice", "text": "Earlier messages were summarised to keep the thread short."} in views[2]["items"]


def test_a_thread_stays_in_the_cache_for_an_hour_and_a_full_read_is_named(client, fakes, on, quick, monkeypatch):
    monkeypatch.setattr(pl.assistant, "_assist_unsupported", set())
    slug, p = new_project(client, "Cache hour topic")

    def usage(written, read):
        u = fake_usage(input_tokens=2)
        u.cache_creation_input_tokens, u.cache_read_input_tokens = written, read
        u.cache_creation = SimpleNamespace(ephemeral_1h_input_tokens=written, ephemeral_5m_input_tokens=0)
        return u
    refused = RuntimeError("cache_control.ttl: Extra inputs are not permitted")
    refused.status_code = 400
    fake = claude_answers(monkeypatch,
                          FakeResponse(say("First."), usage=usage(15000, 0)),    # a new thread: written, not "again"
                          FakeResponse(say("Second."), usage=usage(600, 15000)),   # read from the cache
                          FakeResponse(say("Third."), usage=usage(16000, 0)),   # after a long pause: all of it again
                          refused, FakeResponse(say("Fourth."), usage=usage(500, 16000)),
                          FakeResponse(say("Fifth.")))
    tid = new_thread(client, slug)
    views = [ask(client, tid, text, slug) for text in ("Hi", "And?", "Back again")]
    assert fake.requests[0]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
    assert [turn_of(v)["reread"] for v in views] == [0, 0, 16000]
    # A write to the hour-long cache is recorded as such (it costs twice the input rate)
    rows = json.loads((p / "costs.json").read_text())
    rows = rows if isinstance(rows, list) else rows.get("entries") or rows.get("items") or []
    assistant_rows = [r for r in rows if r.get("task") == "assistant"]
    assert [r.get("cache_write_1h_tokens") for r in assistant_rows[:3]] == [15000, 600, 16000]
    # An API that refuses the hour is asked again with the default five minutes, from then on
    ask(client, tid, "Once more", slug)
    assert fake.requests[3]["cache_control"]["ttl"] == "1h" and fake.requests[4]["cache_control"] == {"type": "ephemeral"}
    # Switched off in Settings → Assistant: five minutes
    monkeypatch.setattr(pl.assistant, "_assist_unsupported", set())
    monkeypatch.setattr("videogen.config.ASSISTANT_CACHE_HOUR", False)
    ask(client, tid, "And now?", slug)
    assert fake.requests[5]["cache_control"] == {"type": "ephemeral"}


def test_text_files_go_to_claude_as_their_text(client, fakes, on, monkeypatch):
    import base64

    def enc(raw: bytes) -> str:
        return base64.b64encode(raw).decode("ascii")

    slug, p = new_project(client, "Text files topic")

    def keep_it(request):   # (Claude tries to keep the storyboard as a picture: refused)
        note = request["messages"][-2]["content"][0]["text"]
        aid = note.split("attachment ")[1].split(".")[0]
        return FakeResponse(use("save_attachment", "tu1", project="", attachment=aid, place="editor", scene=0, shot=0),
                            stop="tool_use")
    fake = claude_answers(monkeypatch, keep_it, FakeResponse(say("It is text, so I read it.")),
                          FakeResponse(say("A long one, read.")))
    tid = new_thread(client, slug)
    q = f"?project={slug}"
    board = ('scene,title,narration\n1,Backyard mystery,"Narrator: Look up!\nLeo: Luna, look!"\n'
             '2,A curious question,"Luna: Maybe it only looks like it is blinking."\n')
    script = json.dumps({"title": "Why do stars twinkle?", "scenes": [{"scene": 1}, {"scene": 2}]})
    files = [{"name": "storyboard.csv", "type": "text/csv", "data": enc(board.replace("\n", "\r\n").encode("utf-8-sig"))},
             {"name": "script.json", "type": "application/json", "data": enc(script.encode())},
             {"name": "notes.txt", "type": "text/plain", "data": enc("Let’s find out!\n".encode("cp1252"))}]
    r = client.post(f"/api/assistant/threads/{tid}/messages{q}", headers=H,
                    json={"text": "Make the video from these", "context": {}, "images": files})
    assert r.status_code == 200, r.get_json()
    wait(client, r.get_json()["job"]["id"])
    user = fake.requests[0]["messages"][-2]["content"]
    assert [b["type"] for b in user] == ["text"] * 4, "each file as its text, then the message"
    assert user[0]["text"].startswith("<app-note>The creator attached a file: storyboard.csv (CSV, 2 rows under a "
                                      f"header of 3 columns: scene, title, narration; {len(board)} characters), attachment a")
    assert user[0]["text"].endswith(f'Its text follows.</app-note>\n<file name="storyboard.csv">\n{board}\n</file>'), \
        "its text whole, without the byte-order mark, with plain line endings"
    assert "(JSON: an object with title, scenes (2 items); " in user[1]["text"] and script in user[1]["text"]
    assert "(text, 2 lines; 16 characters)" in user[2]["text"] and "Let’s find out!" in user[2]["text"], \
        "a file saved in Windows' Western encoding is read as such"
    assert user[3]["text"] == "Make the video from these"
    view = client.get(f"/api/assistant/threads/{tid}{q}").get_json()
    me = [i for i in view["items"] if i["type"] == "user"][0]
    assert me["text"] == "Make the video from these", "the files' text is not shown as the message"
    assert [(a["name"], a.get("kind"), a.get("format")) for a in me["attachments"]] == [
        ("storyboard.csv", "text", "CSV"), ("script.json", "text", "JSON"), ("notes.txt", "text", "text")]
    got = client.get(f"/api/assistant/threads/{tid}/files/{me['attachments'][0]['id']}{q}")
    assert got.status_code == 200 and got.mimetype == "text/plain" and got.headers["X-Content-Type-Options"] == "nosniff"
    assert got.get_data(as_text=True) == board
    tools = [i for i in view["items"] if i["type"] == "tool"]
    assert "storyboard.csv is a text file, not a picture" in tools[0]["error"]
    assert "inside the note's <file> tags" in pl.assistant.ASSIST_SYSTEM

    def refused(name, raw):
        r = client.post(f"/api/assistant/threads/{tid}/messages{q}", headers=H,
                        json={"text": "Look", "images": [{"name": name, "data": enc(raw)}]})
        assert r.status_code == 400, r.get_json()
        return r.get_json()["error"]
    assert "broken.json is not valid JSON (Expecting value at line 1, column 18)" in refused("broken.json", b'{"scenes": [1, 2,]}')
    assert "clip.csv is not a text file" in refused("clip.csv", b"a,b\x00c")
    assert "blank.md is empty" in refused("blank.md", b" \n\n")
    assert "notes.doc is not a PNG, JPG or WebP picture, or a .md, .txt, .json or .csv file" in refused("notes.doc", b"hi")
    monkeypatch.setattr("videogen.config.ASSISTANT_FILE_CHARS", 50)
    assert "long.txt has 60 characters, more than the 50 Settings → Assistant allow" in refused("long.txt", b"x" * 60)
    r = client.post(f"/api/assistant/threads/{tid}/messages{q}", headers=H, json={"text": "y" * 51, "context": {}})
    assert r.status_code == 400 and "That message is too long (51 characters; 50 at most" in r.get_json()["error"]
    monkeypatch.setattr("videogen.config.ASSISTANT_FILE_CHARS", 100000)   # (the default: a long brief pasted whole)
    r = client.post(f"/api/assistant/threads/{tid}/messages{q}", headers=H,
                    json={"text": "Scene 1: " + "z" * 30000, "context": {}})
    assert r.status_code == 200, r.get_json()
    wait(client, r.get_json()["job"]["id"])
    assert len(fake.requests[-1]["messages"][-2]["content"][-1]["text"]) == 30009
    for value, kept in ((1000, 5000), (10 ** 7, 500000), (40000, 40000)):
        assert client.put("/api/settings", json={"ASSISTANT_FILE_CHARS": value}, headers=H).status_code == 200
        assert pl.ASSISTANT_FILE_CHARS == kept
    assert any("ASSISTANT_FILE_CHARS" in keys for _, _, keys in pl.assistant.ASSIST_SETTING_SECTIONS)

