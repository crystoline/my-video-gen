"""The Assistant's list of suggestions keeps itself (TASK-112): Claude is told with each message what is not done and
ticks off what its work settles however it was asked for; a picked candidate, a placed result and an undone change
count; a turn cut short goes on with the next message; several are marked in one step; and the setting."""
from __future__ import annotations

import json
from pathlib import Path

import pipeline as pl
from helpers import H, FakeResponse, new_project, say, use
from test_assistant import ask, claude_answers, new_thread, on, quick, states, tool   # noqa: F401 (on and quick are fixtures)

TOLD = "When what you do in this turn settles one of them, however it was asked for, mark it done with suggestions before you answer."


def note_of(request) -> str:
    """The system note of the message a request answers: the last one in what was sent."""
    return [m["content"] for m in request["messages"] if m["role"] == "system"][-1]


def test_claude_is_told_what_is_not_done_and_ticks_off_what_its_work_settles(client, fakes, on, quick, monkeypatch):
    slug, p = new_project(client, "Kept list topic")
    chips = ["Put “Tilt” on screen in scene 2", "Use the chart for scene 3", "Add a second shot to scene 4"]
    review = say("**Checks**\n" + "\n".join(f"- Point {k}. [{c}](#fix)" for k, c in enumerate(chips)))
    fake = claude_answers(monkeypatch,
                          FakeResponse(review),
                          FakeResponse(use("set_on_screen_text", "tu1", project="", scene=2, text="Tilt", anchor=""),
                                       stop="tool_use"),
                          FakeResponse(use("suggestions", "tu2", marks=[
                              {"label": "put “tilt” on screen in scene 2.", "state": "done", "note": ""},
                              {"label": "A fix nobody offered", "state": "done", "note": ""}]), stop="tool_use"),
                          FakeResponse(say("Scene 2 shows “Tilt”.")),
                          FakeResponse(say("You are welcome.")),
                          FakeResponse(say("Scene 3 has no numbers to chart.")),
                          FakeResponse(say("Two are left.")),
                          FakeResponse(say("Nothing else.")))
    tid = new_thread(client, slug)
    view = ask(client, tid, "Review this video", slug)
    assert "list of suggestions" not in note_of(fake.requests[0]), "nothing is listed before the first chips"
    assert states(view) == [(c, "open") for c in chips]
    # Asked for in other words: the app cannot tell which chip that is, so the note names what is not done
    view = ask(client, tid, "Do the first one, the way you see fit", slug)
    note = note_of(fake.requests[1])
    assert note.endswith("\nNot done on the creator's list of suggestions (3):\n" + "\n".join(f"- {c}" for c in chips)
                         + "\n" + TOLD)
    assert note.startswith("Now: ") and f"This thread is about the video {slug}." in note
    assert states(view) == [(chips[0], "done"), (chips[1], "open"), (chips[2], "open")]
    assert view["suggestions"][0]["by"] == "assistant"
    # (a label that is not on the list is left out and named; the one beside it is kept)
    result = json.loads(fake.requests[3]["messages"][-1]["content"][0]["content"])
    assert result["counts"] == {"done": 1, "open": 2} and result["not_marked"] == ["A fix nobody offered"]
    assert "copy a label as it is listed here" in result["why"]
    # What is done is no longer named
    ask(client, tid, "Thanks", slug)
    note = note_of(fake.requests[4])
    assert "(2):\n- Use the chart for scene 3\n- Add a second shot to scene 4\n" in note and "Tilt" not in note
    # A chip asked for by its label is the app's to follow: the note leaves it out
    view = ask(client, tid, chips[1], slug)
    note = note_of(fake.requests[5])
    assert "(1):\n- Add a second shot to scene 4\n" in note and "Use the chart" not in note
    assert states(view)[1] == (chips[1], "answered", "nothing was changed")
    # Then it is named with what became of it
    ask(client, tid, "And now?", slug)
    assert "(2):\n- Use the chart for scene 3 (asked, nothing changed)\n- Add a second shot to scene 4\n" in note_of(fake.requests[6])
    # Switched off in Settings, a message says nothing about the list
    monkeypatch.setattr("videogen.config.ASSISTANT_SUGGESTIONS_AUTO", False)
    ask(client, tid, "Anything else?", slug)
    assert "list of suggestions" not in note_of(fake.requests[7])


def test_the_note_names_at_most_25_and_nothing_when_nothing_is_left_or_it_is_off(client, monkeypatch):
    chips = [f"Fix number {k} in scene {k}" for k in range(1, 31)]
    key = pl.suggestion_key
    t = {"id": "t1", "turns": [],
         "messages": [{"role": "assistant", "content": [{"type": "text", "text": " ".join(f"[{c}](#fix)" for c in chips)}]}],
         "marks": {key(chips[0]): {"state": "done", "by": "creator"}, key(chips[1]): {"state": "skipped", "by": "creator"},
                   key(chips[2]): {"state": "open", "by": "creator"}}}
    lines = pl.assistant.suggestions_note(t).split("\n")
    assert lines[:3] == ["", "Not done on the creator's list of suggestions (28):", "- Fix number 3 in scene 3"]
    assert lines[26:] == ["- Fix number 27 in scene 27", "- and 3 more: call suggestions to read them", TOLD]
    done = dict(t, marks={key(c): {"state": "done" if k % 2 else "skipped", "by": "creator"} for k, c in enumerate(chips)})
    assert pl.assistant.suggestions_note(done) == "", "done or set aside: nothing to name"
    monkeypatch.setattr("videogen.config.ASSISTANT_SUGGESTIONS_AUTO", False)
    assert pl.assistant.suggestions_note(t) == ""
    monkeypatch.setattr("videogen.config.ASSISTANT_SUGGESTIONS_AUTO", True)
    monkeypatch.setattr("videogen.config.ASSISTANT_SUGGESTIONS", False)
    assert pl.assistant.suggestions_note(t) == "", "no list, nothing to keep"


def test_a_pick_a_placed_result_and_an_undone_change_count(client):
    chip = {"type": "assistant", "text": "[Find a new visual for scene 1](#fix)"}
    ask_ = {"type": "user", "text": "Find a new visual for scene 1"}
    end = {"type": "turn", "status": "done"}

    def after(*mid) -> tuple:
        s = pl.assistant.suggestion_list({}, [chip, ask_, *mid, end])[0]
        return (s["state"], s.get("note"))

    assert after({"type": "tool", "picker": {"picked": None}}) == ("answered", "nothing was changed")
    assert after({"type": "tool", "picker": {"picked": "pexels-91"}}) == ("done", None), "the creator picked one"
    assert after({"type": "tool", "refresh": {"kind": "editor", "project": "x"}}) == ("done", None), "a result was placed"
    assert after({"type": "tool", "change": {"id": "c1", "undone": True}}) == ("answered", "its change was undone")
    assert after({"type": "tool", "change": {"id": "c1", "undone": True}},
                 {"type": "tool", "change": {"id": "c2", "undone": False}}) == ("done", None), "another change stands"
    assert after({"type": "tool", "change": {"id": "c1", "undone": True}}, {"type": "tool", "error": "No chart"}) == \
        ("failed", "No chart")


def test_a_turn_cut_short_goes_on_with_the_next_message(client):
    chips = {"type": "assistant", "text": "[Make the clip](#fix) [Narrate scene 2 again](#fix)"}
    a, b = {"type": "user", "text": "Make the clip"}, {"type": "user", "text": "Narrate scene 2 again"}
    go_on = {"type": "user", "text": "Continue."}
    change = {"type": "tool", "change": {"id": "c1"}}

    def end(status: str) -> dict:
        return {"type": "turn", "status": status}

    def lst(*items) -> list:
        return [(s["state"], s.get("note")) for s in pl.assistant.suggestion_list({}, [chips, *items])]

    assert lst(a, end("max_steps")) == [("asked", None), ("open", None)], "it may still go on"
    # Words that name no suggestion go on with it: what the next turn does settles it
    assert lst(a, end("max_steps"), go_on, change, end("done"))[0] == ("done", None)
    assert lst(a, change, end("stopped"), go_on, end("done"))[0] == ("done", None), "what it did before the cut counts"
    assert lst(a, end("stopped"), {"type": "user", "text": "Never mind"}, end("done"))[0] == ("answered", "nothing was changed")
    assert lst(a, end("interrupted"), go_on, end("failed"))[0] == ("failed", "the answer failed")
    assert lst(a, end("max_steps"), go_on, end("max_steps"), go_on, change, end("done"))[0] == ("done", None)
    # Another suggestion asked for: the first is settled by what was done by then
    assert lst(a, end("interrupted"), b, change, end("done")) == [("answered", "nothing was changed"), ("done", None)]
    assert lst(a, change, end("max_tokens"), b, end("done")) == [("done", None), ("answered", "nothing was changed")]
    # Asked for again itself
    assert lst(a, end("stopped"), a, change, end("done"))[0] == ("done", None)
    # A turn that ended is not gone on with: the next words are their own
    assert lst(a, end("done"), go_on, change, end("done"))[0] == ("answered", "nothing was changed")
    # A card answered Not now by a new message still says so
    assert lst(a, {"type": "tool", "card": {"status": "declined"}}, end("card"), go_on, change, end("done"))[0] == \
        ("declined", "nothing was started")


def test_several_suggestions_are_marked_in_one_step_or_not_at_all(client, fakes, on, quick, monkeypatch):
    slug, p = new_project(client, "Marked together topic")
    chips = ["Put “Tilt” on screen in scene 2", "Use the chart for scene 3", "Narrate scene 2 again",
             "Add a second shot to scene 4"]
    claude_answers(monkeypatch, FakeResponse(say("\n".join(f"- [{c}](#fix)" for c in chips))))
    tid = new_thread(client, slug)
    ask(client, tid, "Review this video", slug)
    url = f"/api/assistant/threads/{tid}/suggestions?project={slug}"
    r = client.post(url, json={"marks": [{"label": chips[0], "state": "done"},
                                         {"label": chips[1].upper() + ".", "state": "skipped", "note": "no numbers to chart"}]},
                    headers=H)
    assert r.status_code == 200, r.get_json()
    assert states(r.get_json()["thread"]) == [(chips[0], "done"), (chips[1], "skipped", "no numbers to chart"),
                                              (chips[2], "open"), (chips[3], "open")]
    assert [s["by"] for s in r.get_json()["thread"]["suggestions"][:2]] == ["creator", "creator"]
    # One that is not on the list: none of them is marked
    bad = client.post(url, json={"marks": [{"label": chips[2], "state": "done"}, {"label": "Paint it red", "state": "done"}]},
                      headers=H)
    assert bad.status_code == 400 and "There is no suggestion “Paint it red”" in bad.get_json()["error"]
    wrong = client.post(url, json={"marks": [{"label": chips[2], "state": "done"}, {"label": chips[3], "state": "failed"}]},
                        headers=H)
    assert wrong.status_code == 400 and "not “failed”" in wrong.get_json()["error"]
    for nothing in ([], "all", None, [None]):
        assert client.post(url, json={"marks": nothing}, headers=H).status_code == 400
    view = client.get(f"/api/assistant/threads/{tid}?project={slug}").get_json()
    assert states(view)[2:] == [(chips[2], "open"), (chips[3], "open")]
    # One at a time still works, and a mark is lifted by Reopen
    r = client.post(url, json={"label": chips[2], "state": "done"}, headers=H)
    assert states(r.get_json()["thread"])[2] == (chips[2], "done")
    r = client.post(url, json={"marks": [{"label": c, "state": "open"} for c in chips[:3]]}, headers=H)
    assert states(r.get_json()["thread"]) == [(c, "open") for c in chips]


def test_the_setting_the_instructions_and_the_dock_say_so(client, on):
    assert pl.assistant.config.ASSISTANT_SUGGESTIONS_AUTO is True, "on unless switched off"
    assert client.put("/api/settings", json={"ASSISTANT_SUGGESTIONS_AUTO": False}, headers=H).status_code == 200
    assert pl.assistant.config.ASSISTANT_SUGGESTIONS_AUTO is False
    row = [x for s in tool(None, "settings_values", section="assistant")["sections"] for x in s["settings"]
           if x["name"] == "ASSISTANT_SUGGESTIONS_AUTO"]
    assert row[0]["value"] is False and row[0]["does"].startswith("With each message the Assistant is told what is not done")
    root = Path(pl.__file__).parent
    assert "\nASSISTANT_SUGGESTIONS_AUTO=true\n" in (root / ".env.example").read_text(encoding="utf-8")
    assert 'check("ASSISTANT_SUGGESTIONS_AUTO", "Tell the Assistant with each message' in \
        (root / "webui" / "app.js").read_text(encoding="utf-8")
    dock = (root / "webui" / "assistant.js").read_text(encoding="utf-8")
    for words in ('"Check what is done"', '"Mark done"', '"All"', "its turn stopped before the end",
                  "mark the ones that are already done"):
        assert words in dock, words
    system = pl.assistant.ASSIST_SYSTEM
    assert "The app ticks off a chip asked for by its label; the rest is yours to tick." in system
    assert "mark it done with suggestions before your answer, and only on a tool result's word" in system
    assert "Offer a fix that is already on the list under the label it has there." in system
    about = next(d for d in pl.assist_definitions() if d["name"] == "suggestions")["description"]
    assert "your work in this turn settled it however it was asked for" in about and "named in the result" in about
