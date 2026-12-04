"""The Assistant (docs/ASSISTANT_PRD.md): its thread routes, the turn loop against a fake Claude (what is sent,
what the tools return, how a turn ends), what each turn costs, and what the dock is shown."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import pipeline as pl
import webui as wu
from helpers import H, FakeAnthropic, FakeResponse, fake_usage, new_project, say, use, wait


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
    assert client.get("/api/status").get_json()["assistant"] == {"on": False, "model": "claude-opus-5-5"}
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
    assert first["fallbacks"] == "default" and first["betas"] == ["server-side-fallback-2026-07-01"]
    assert "thinking" not in first and "tool_choice" not in first and first["cache_control"] == {"type": "ephemeral"}
    tools = {t["name"]: t for t in first["tools"]}
    assert {"list_projects", "project_brief", "scene_details", "open_page"} <= set(tools)
    assert tools["project_brief"]["strict"] is True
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


def test_a_refused_optional_part_is_left_out_and_remembered(client, on, monkeypatch):
    refused = RuntimeError("fallbacks: this beta is not enabled for your organization")
    refused.status_code = 400
    other = RuntimeError("max_tokens: too large")
    other.status_code = 400
    monkeypatch.setattr(pl.assistant, "_assist_unsupported", set())
    fake = claude_answers(monkeypatch, refused, FakeResponse(say("Hello.")), FakeResponse(say("Again.")), other)
    tid = new_thread(client)
    assert turn_of(ask(client, tid, "Hi"))["status"] == "done"
    assert "fallbacks" in fake.requests[0] and "fallbacks" not in fake.requests[1] and "betas" not in fake.requests[1]
    assert fake.requests[1]["cache_control"] == {"type": "ephemeral"}
    ask(client, tid, "Hi again")
    assert "fallbacks" not in fake.requests[2]   # remembered for the model
    view = ask(client, tid, "Once more", want="failed")
    assert turn_of(view)["status"] == "failed" and "max_tokens: too large" in turn_of(view)["note"]
    assert len(fake.requests) == 4   # any other 400 is the turn's error, not retried
