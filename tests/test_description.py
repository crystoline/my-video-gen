"""A description as YouTube shows one (TASK-110): how it is put together, what Claude is asked (faked), the job for a
script and the job for an Editor export, the hashtags kept last at upload, the Assistant's two actions, the settings
and the page."""
from __future__ import annotations

import io
import itertools
import json
from pathlib import Path

import pytest
from dotenv import dotenv_values

import pipeline as pl
import webui as wu
from helpers import H, new_project, project, run_job
from test_assistant import on   # noqa: F401 (a fixture)
from test_costs import FakeClient, fake_client, no_costs_left_behind, response   # noqa: F401 (the last but one: a fixture)
from test_editor_ui import animation

PLAN = {"hook": "Why does the sky turn red at sunset?  The answer is in the air itself.",
        "summary": "Sunlight looks white, but it is a mix of colours.\n\nAt sunset the light crosses more air, and only the red is left.",
        "heading": "In this video:",
        "points": ["Why the sky is blue by day", "- What changes at sunset", "  ", "Why dust makes it redder"],
        "hashtags": ["#Sunset", "sky science", "sunset", "2024", "Why The Sky Is Red!", "Physics"]}
BODY = ("Why does the sky turn red at sunset? The answer is in the air itself.\n\n"
        "Sunlight looks white, but it is a mix of colours.\n\n"
        "At sunset the light crosses more air, and only the red is left.\n\n"
        "In this video:\n• Why the sky is blue by day\n• What changes at sunset\n• Why dust makes it redder")
TAGS = "#Sunset #skyscience #WhyTheSkyIsRed"
AI_NOTE = "Narration uses an AI-generated voice. Script researched and reviewed by the channel."


def claude_writes(monkeypatch, plan=PLAN) -> dict:
    """Claude's structured answer, faked: what it was asked is kept."""
    seen = {}

    def fake(model, system, prompt, schema, max_tokens=16000, task=""):
        seen.update(model=model, system=system, prompt=prompt, schema=schema.__name__, task=task, calls=seen.get("calls", 0) + 1)
        return schema(**plan)

    monkeypatch.setattr(pl, "claude_json", fake)
    return seen


def test_a_description_is_put_together_as_youtube_shows_one(monkeypatch):
    # The hook first, the summary's paragraphs, the points under their heading, then the hashtags: three unless
    # Settings say otherwise, each cleaned to letters and digits, none twice, none without a letter
    assert pl.compose_description(PLAN) == f"{BODY}\n\n{TAGS}"
    assert pl.compose_description(PLAN, closing="  Subscribe for a new video\nevery week. ", hashtags=4) \
        == f"{BODY}\n\nSubscribe for a new video every week.\n\n{TAGS} #Physics"
    assert pl.compose_description(PLAN, hashtags=0) == BODY
    assert [pl.hashtag(t) for t in ("#Sunset", "sky science", "2024", "", "Été_2", "!!")] == ["#Sunset", "#skyscience", "", "", "#Été_2", ""]
    # Without points there is no heading; without a heading the points get the usual one; nothing gives nothing
    assert pl.compose_description({"hook": "One line.", "summary": "", "points": [], "hashtags": []}) == "One line."
    assert pl.compose_description({"hook": "One line.", "points": ["a"], "hashtags": []}) == "One line.\n\nIn this video:\n• a"
    assert pl.compose_description({}) == ""
    # What Settings say is what a description ends with
    monkeypatch.setenv("DESCRIPTION_CLOSING", "  More every  Friday. ")
    monkeypatch.setenv("DESCRIPTION_HASHTAGS", "1")
    pl.configure()
    assert (pl.DESCRIPTION_CLOSING, pl.DESCRIPTION_HASHTAGS) == ("More every Friday.", 1)
    assert pl.compose_description(PLAN) == f"{BODY}\n\nMore every Friday.\n\n#Sunset"
    for given, kept in (("99", 15), ("-4", 0), ("soon", 3), ("", 3), ("2.9", 2)):
        monkeypatch.setenv("DESCRIPTION_HASHTAGS", given)
        pl.configure()
        assert pl.DESCRIPTION_HASHTAGS == kept, given


def test_claude_is_asked_for_what_the_video_says(monkeypatch):
    seen = claude_writes(monkeypatch)
    script = {"title": "Why Sunsets Are Red", "scenes": [{"narration": "The  sky is blue by day."},
                                                         {"narration": "", "seconds": 2},
                                                         {"narration": "At sunset it turns red."}]}
    channel = dict(pl.get_channel(), about="the sky above us", language="es", brief={"audience": "curious teens"}, age="13-17")
    assert pl.describe_video(script, channel) == f"{BODY}\n\n{TAGS}"
    assert seen["task"] == "description" and seen["schema"] == "VideoDescription" and seen["model"] == pl.ANTHROPIC_MODEL
    assert "Video title: Why Sunsets Are Red" in seen["prompt"]
    assert "The sky is blue by day.\nAt sunset it turns red." in seen["prompt"], "the narration in order, a silent scene left out"
    assert "YouTube description in Spanish" in seen["prompt"] and "at most 100 characters" in seen["prompt"]
    assert "no request to like or subscribe" in seen["prompt"] and "Words shown on screen" not in seen["prompt"]
    assert "a channel about the sky above us" in seen["system"] and "curious teens" in seen["system"] and "teenagers" in seen["system"]
    # Words on screen are given too; a long video is shown up to a limit; nothing to write from is refused unasked
    pl.write_description("T", ["word " * 4000], channel, ["  A  title ", ""])
    assert "Words shown on screen: A title\n" in seen["prompt"] and " […]\n" in seen["prompt"]
    assert len(seen["prompt"]) < pl.DESCRIPTION_SAID + 2000
    calls = seen["calls"]
    with pytest.raises(ValueError, match="nothing to write a description from"):
        pl.write_description("T", ["  ", ""], channel, [])
    assert seen["calls"] == calls
    claude_writes(monkeypatch, {"hook": " ", "summary": "", "heading": "", "points": [], "hashtags": []})
    with pytest.raises(RuntimeError, match="empty description"):
        pl.write_description("T", ["Something."], channel)


def test_the_upload_keeps_the_hashtags_last():
    assert pl.split_hashtags(f"{BODY}\n\n{TAGS}\n") == (BODY, TAGS)
    assert pl.split_hashtags("A line with a #tag in it\nand more") == ("A line with a #tag in it\nand more", "")
    assert pl.split_hashtags("  #One   #Two ") == ("", "#One #Two") and pl.split_hashtags("") == ("", "")
    script = {"title": "T", "description": f"{BODY}\n\n{TAGS}", "scenes": [{"narration": f"Scene {k}."} for k in range(6)],
              "chapters": [{"scene": 0, "title": "Intro"}, {"scene": 2, "title": "Middle"}, {"scene": 5, "title": "Finale"}]}
    timeline = [{"duration": d} for d in (30, 25, 40, 5, 50, 70)]
    desc = pl.build_description(script, [{"credit": "Photo by A"}], timeline)
    assert desc.startswith("Why does the sky turn red at sunset?") and desc.endswith(f"\n\n{AI_NOTE}\n\n{TAGS}")
    assert desc.index("In this video:") < desc.index("Chapters:") < desc.index("Visual credits:") < desc.index(AI_NOTE)
    assert desc.count("#Sunset") == 1
    # A long description gives way before its hashtags do; one without hashtags is as it always was
    long = pl.build_description(dict(script, description="x" * 6000 + "\n\n#One #Two"), [], None)
    assert len(long) == 4900 and long.endswith("x\n\n#One #Two")
    assert pl.build_description({"description": "About it."}, [], None) == f"About it.\n\n{AI_NOTE}"


def test_the_job_writes_the_description_into_the_script(client, fakes, monkeypatch):
    slug, p = new_project(client)
    e = client.post(f"/api/projects/{slug}/estimate", json={"action": "description"}, headers=H).get_json()
    assert [(i["service"], i["what"]) for i in e["items"]] == [("Claude", "write the description")]
    monkeypatch.setenv("DESCRIPTION_CLOSING", "More every Friday.")
    pl.configure()
    fake_client(monkeypatch, FakeClient(response(json.dumps(PLAN), inp=3000, out=200)))
    j = run_job(client, slug, action="description")
    assert j["label"] == "Write the description"
    assert any("Description written (" in line and "Why does the sky turn red at sunset?" in line for line in j["lines"])
    assert project(client, slug)["script"]["description"] == f"{BODY}\n\nMore every Friday.\n\n{TAGS}"
    assert pl.load_json(p / "script.json")["title"].startswith("Title for"), "the rest of the script stays"
    [entry] = [c for c in pl.load_costs(p) if c["task"] == "description"]
    assert entry["job"] == j["id"] and entry["what"] == "Video description" and entry["service"] == "Claude"
    assert wu.STAGES["description"] == ("Description", "script") and wu.NEEDS["description"] == ("claude",)
    # Without a key the job is refused with what to set up, as the other Claude jobs are
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    r = client.post(f"/api/projects/{slug}/jobs", json={"action": "description"}, headers=H)
    assert r.status_code == 409 and "ANTHROPIC_API_KEY" in r.get_json()["error"]


_revs = itertools.count(500)


def edit_with(p, clips: list[dict], assets: dict | None = None) -> dict:
    """A finished export of a made-up edit (no FFmpeg: nothing reads its video). Each has a revision of its own,
    since an export's id is its revision, its layout and the second it started."""
    doc = json.loads(json.dumps(pl.load_document(p) or {"canvas": "16:9", "assets": {}, "clips": []}))
    doc["assets"].update(assets or {})
    doc.update(clips=clips, rev=next(_revs))
    record = pl.new_export(p, doc, "16:9", 0, 300, False)
    record.update(status="done", finished=record["started"])
    pl.save_export(p, record)
    (pl.export_dir(p, record["id"]) / "video.mp4").write_bytes(bytes(64))
    return record


SAID = "The sky turns red at sunset because the light crosses more air."
ASSETS = {"pic1": {"kind": "image", "name": "Sunset", "prov": {"text": "Photo · Pexels", "credit": "Photo by Ana on Pexels"}},
          "nar1": {"kind": "audio", "name": "Line", "prov": {"provider": "ElevenLabs", "chosen": "ai",
                                                             "text": "ElevenLabs narration · AI voice", "ai": {"text": SAID}}}}
CLIPS = [{"id": "b1", "track": "bg", "asset": "pic1", "start": 0, "len": 300},
         {"id": "t1", "track": "title", "text": "Why sunsets are red", "start": 0, "len": 60},
         {"id": "n1", "track": "nar", "asset": "nar1", "start": 30, "len": 200},
         {"id": "k2", "track": "cap", "text": "at sunset", "start": 90, "len": 60},
         {"id": "k1", "track": "cap", "text": "The sky turns red", "start": 30, "len": 60}]


def test_an_export_gets_a_description_of_its_own(client, monkeypatch):
    slug, p = animation(client, "Red Sky")
    record = edit_with(p, CLIPS, ASSETS)
    url, jobs = f"/api/projects/{slug}/editor/exports/{record['id']}", f"/api/projects/{slug}/jobs"
    # What the export says: the text its narration was made from (it holds more than the captions do), and its titles
    assert pl.export_said(p, record) == ([SAID], ["Why sunsets are red"])
    captions_only = edit_with(p, CLIPS[3:] + [dict(CLIPS[2], id="n2", asset="nar2")],
                              {"nar2": {"kind": "audio", "name": "Imported", "prov": {"text": "Your file"}}})
    assert pl.export_said(p, captions_only) == (["The sky turns red", "at sunset"], [])
    before = client.get(url).get_json()["defaults"]
    credits = "Credits:\n- Photo by Ana on Pexels\n- ElevenLabs narration · AI voice\n\nContains AI-generated media.\n\nNarration uses an AI-generated voice."
    assert before["description"] == credits and before["written"] is False
    e = client.post(f"/api/projects/{slug}/estimate", json={"action": "editor_describe", "export": record["id"]}, headers=H).get_json()
    assert [(i["service"], i["what"]) for i in e["items"]] == [("Claude", "write the description")]
    # The job asks Claude with what the export says and shows, and keeps the text with the export
    seen = claude_writes(monkeypatch)
    j = run_job(client, slug, action="editor_describe", export=record["id"])
    assert j["label"] == f"Write the description of {record['name']}"
    assert "Video title: Red Sky" in seen["prompt"] and SAID in seen["prompt"] and "Words shown on screen: Why sunsets are red" in seen["prompt"]
    assert pl.export_description(p, record["id"]) == f"{BODY}\n\n{TAGS}"
    # The Publish screen starts with it: Claude's text, the export's credits and disclosures, the hashtags last
    after = client.get(url).get_json()["defaults"]
    assert after["description"] == f"{BODY}\n\n{credits}\n\n{TAGS}" and after["written"] is True
    assert dict(after, description="", written=False) == dict(before, description="")
    assert client.get(f"/api/projects/{slug}/editor/exports/{captions_only['id']}").get_json()["defaults"]["written"] is False
    # Refused before anything is queued: an unknown export, an unfinished one, one that says and shows nothing
    post = lambda **b: client.post(jobs, headers=H, json={"action": "editor_describe", **b})   # noqa: E731
    r = post(export="nope")
    assert r.status_code == 400 and r.get_json()["error"] == "Unknown export"
    unfinished = edit_with(p, CLIPS, ASSETS)
    pl.save_export(p, dict(unfinished, status="rendering"))
    r = post(export=unfinished["id"])
    assert r.status_code == 400 and "finished export" in r.get_json()["error"]
    silent = edit_with(p, CLIPS[:1], ASSETS)
    assert pl.export_said(p, silent) == ([], [])
    r = post(export=silent["id"])
    assert r.status_code == 400 and "no narration, captions or titles" in r.get_json()["error"]
    with pytest.raises(ValueError, match="no narration, captions or titles"):
        pl.describe_export(p, silent["id"])
    assert seen["calls"] == 1
    assert "editor_describe" in wu.EDITOR_ACTIONS and wu.STAGES["editor_describe"] == ("Description", "editor")


def test_an_export_without_words_of_its_own_falls_back_on_the_scripts_narration(client, fakes):
    slug, p = new_project(client)
    record = edit_with(p, [dict(CLIPS[0])], ASSETS)   # (a picture only: no captions, no narration made in the Editor)
    said, titles = pl.export_said(p, record)
    assert said == [s["narration"] for s in pl.load_json(p / "script.json")["scenes"]] and len(said) > 1 and titles == []
    assert pl.export_said(p, dict(record, id="r1-16x9-missing")) == ([], []), "an export without its copy of the edit"


def test_the_assistant_starts_both_from_a_card(client, fakes, on):   # noqa: F811
    slug, p = new_project(client, "Description card topic")
    with pytest.raises(pl.CardNeeded) as asked:
        pl.run_tool(wu.ASSISTANT_HOST, slug, "run_action", {"project": "", "action": "description", "scene": 0, "options": {}})
    card = asked.value.card
    assert card["title"] == "Write the description" and card["action"] == "description" and card["project"] == slug
    assert [(i["service"], i["what"]) for i in card["estimate"]["items"]] == [("Claude", "write the description")]
    ani, pa = animation(client, "Card for an export")
    record = edit_with(pa, CLIPS, ASSETS)
    with pytest.raises(pl.CardNeeded) as asked:
        pl.run_tool(wu.ASSISTANT_HOST, ani, "run_action", {"project": "", "action": "editor_describe", "scene": 0,
                                                             "options": {"export": record["id"]}})
    card = asked.value.card
    assert card["title"] == "Write the description of an export" and card["data"] == {"export": record["id"], "action": "editor_describe"}
    assert not pl.export_description(pa, record["id"]), "nothing is written before the creator decides"
    assert "run_action description" in pl.assistant.ASSIST_SYSTEM and "run_action editor_describe" in pl.assistant.ASSIST_SYSTEM
    assert "options.export" in pl.ASSIST_ACTIONS["editor_describe"][1] and "closing line" in pl.ASSIST_ACTIONS["description"][1]


def test_descriptions_have_settings_and_a_closing_line_with_a_hashtag_survives(client):
    s = client.get("/api/status").get_json()["settings"]
    assert (s["DESCRIPTION_CLOSING"], s["DESCRIPTION_HASHTAGS"]) == ("", 3)
    closing = 'Subscribe for more #science: say "hi" at https://example.org/#top'
    r = client.put("/api/settings", headers=H, json={"DESCRIPTION_CLOSING": f"  {closing}\n", "DESCRIPTION_HASHTAGS": 5})
    assert r.status_code == 200, r.get_json()
    assert (pl.DESCRIPTION_CLOSING, pl.DESCRIPTION_HASHTAGS) == (closing, 5)
    assert pl.compose_description(PLAN) == f"{BODY}\n\n{closing}\n\n{TAGS} #Physics"
    # .env keeps the line whole: read back as at a restart, the " #science" is not taken for a comment
    kept = dotenv_values(stream=io.StringIO(wu.ENV_PATH.read_text(encoding="utf-8")))
    assert kept["DESCRIPTION_CLOSING"] == closing and kept["DESCRIPTION_HASHTAGS"] == "5"
    assert wu.env_value("plain text, no comment") == "plain text, no comment" and wu.env_value("a\\b #c") == '"a\\\\b #c"'
    assert wu.env_value("#first") == '"#first"' and wu.env_value("'quoted'") == "\"'quoted'\"" and wu.env_value("") == ""
    assert client.put("/api/settings", headers=H, json={"DESCRIPTION_HASHTAGS": 99}).status_code == 200 and pl.DESCRIPTION_HASHTAGS == 15
    assert client.put("/api/settings", headers=H, json={"DESCRIPTION_HASHTAGS": 0, "DESCRIPTION_CLOSING": ""}).status_code == 200
    assert (pl.DESCRIPTION_CLOSING, pl.DESCRIPTION_HASHTAGS) == ("", 0) and pl.compose_description(PLAN) == BODY
    r = client.put("/api/settings", headers=H, json={"DESCRIPTION_HASHTAGS": "many"})
    assert r.status_code == 400 and r.get_json()["error"] == "DESCRIPTION_HASHTAGS must be a number"
    names = [k for _, _, keys in pl.ASSIST_SETTING_SECTIONS for k in keys]
    assert {"DESCRIPTION_CLOSING", "DESCRIPTION_HASHTAGS"} <= set(names)
    example = (Path(pl.__file__).parent / ".env.example").read_text(encoding="utf-8")
    assert all(line in example.splitlines() for line in ("DESCRIPTION_CLOSING=", "DESCRIPTION_HASHTAGS=3"))


def test_the_page_offers_claudes_description():
    web = Path(pl.__file__).parent / "webui"
    app_js, editor_js = (web / "app.js").read_text(encoding="utf-8"), (web / "editor.js").read_text(encoding="utf-8")
    for text in ('id: "write-description"', 'startJob("description", null,', "Write again with Claude", 'id: "set-description"',
                 'id: "description-closing"', 'id: "description-hashtags"', "S.metaOpen", 'j.action === "description"'):
        assert text in app_js, text
    for text in ('class: "ed-describe"', 'action: "editor_describe"', "async describeExport()", "pub.defaults.written",
                 "Claude wrote the description: read it before you upload"):
        assert text in editor_js, text
