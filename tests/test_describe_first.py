"""A generated picture starts from a description of the scene, not from its search words (TASK-097)."""
from __future__ import annotations

import pipeline as pl
import webui as wu
from helpers import H, new_project, project, run_job
from test_ai import fal  # noqa: F401  (the fake fal.ai)

STYLE = "Fake style: photorealistic, 35 mm, muted colours."


def test_the_prompt_writer_is_told_how_each_picture_will_move(monkeypatch):
    seen = {}

    def fake(model, system, prompt, schema, max_tokens=16000, task=""):
        seen.update(system=system, prompt=prompt)
        return schema(style="S.", prompts=[{"scene": 1, "prompt": "A hand holds a flashlight above a table."}])

    monkeypatch.setattr(pl, "claude_json", fake)
    script = {"title": "Seasons", "scenes": [
        {"narration": "Shine it straight down, then tilt it.",
         "visual": {"source": "ai", "query": "flashlight beam on table", "motion": "Still camera as the  beam tilts."}},
        {"narration": "Two.", "visual": {"query": "b"}}]}
    assert pl.write_image_prompts(script, [0]) == 1
    assert ("1. Shine it straight down, then tilt it. (search words: flashlight beam on table; when animated: "
            "Still camera as the beam tilts.)") in seen["prompt"]
    assert "2. Two. (search words: b)" in seen["prompt"], "a scene without a move reads as before"
    # What the art director is asked for: things held as they would be, a demonstration at its first moment, and a
    # still composed as the first frame of its move
    for rule in ("is held by a hand or stands on something that would hold it", "show it being done at its first moment",
                 "its result in the frame", "compose that still as the first frame of the move"):
        assert rule in seen["system"], rule


def test_generate_from_the_picker_has_claude_describe_the_picture_first(client, fakes, fal, monkeypatch):
    slug, P = new_project(client)
    url, est = f"/api/projects/{slug}/jobs", f"/api/projects/{slug}/estimate"
    words = client.get(f"/api/projects/{slug}/scenes/0/candidates?source=ai").get_json()
    assert not words["ai_prompt_written"] and words["ai_prompt"].startswith("query 0. "), "only the search words so far"
    ask = {"action": "generate_visual", "scene": 0, "prompt": words["ai_prompt"], "count": 1, "describe": True}
    e = client.post(est, headers=H, json=ask).get_json()
    assert [(i["service"], i["what"]) for i in e["items"]] == [
        ("Claude", "describe the picture for scene 1 from its narration"), ("fal.ai", "1 AI image")]

    run_job(client, slug, **ask)
    assert fakes.prompt_calls == [[0]]
    assert fal.calls["posts"][-1][2]["prompt"] == f"Written prompt for scene 1. {STYLE} No text, no watermark."
    saved = project(client, slug)["script"]
    assert saved["scenes"][0]["visual"]["prompt"] == "Written prompt for scene 1" and saved["image_style"] == STYLE
    assert all(i["prompt"].startswith("Written prompt for scene 1.") for i in pl.ai_items(P))
    assert client.get(f"/api/projects/{slug}/scenes/0/candidates?source=ai").get_json()["ai_prompt_written"]

    # Described once: the next picture uses it, and its estimate is fal.ai's alone
    e = client.post(est, headers=H, json=ask).get_json()
    assert [i["service"] for i in e["items"]] == ["fal.ai"]
    run_job(client, slug, **ask)
    assert fakes.prompt_calls == [[0]] and fal.calls["posts"][-1][2]["prompt"].startswith("Written prompt for scene 1.")

    # Words of your own go as they are; no words at all are refused, unless Claude describes the picture
    mine = "a hand tilts a flashlight over a wooden table"
    run_job(client, slug, action="generate_visual", scene=1, prompt=mine, count=1)
    assert fal.calls["posts"][-1][2]["prompt"] == mine and fakes.prompt_calls == [[0]]
    r = client.post(url, headers=H, json={"action": "generate_visual", "scene": 1, "prompt": ""})
    assert r.status_code == 400 and "Describe what the AI should make" in r.get_json()["error"]
    run_job(client, slug, action="generate_visual", scene=1, prompt="", count=1, describe=True)
    assert fakes.prompt_calls == [[0], [1]] and fal.calls["posts"][-1][2]["prompt"].startswith("Written prompt for scene 2.")

    # A clip made from words also says how the scene moves
    script = project(client, slug)["script"]
    script["scenes"][2]["visual"]["motion"] = "Slow push-in as the beam tilts."
    assert client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script}).status_code == 200
    assert wu.described_prompt(P, 2, "video", "words") == (
        f"Written prompt for scene 3. {STYLE} No text, no watermark. Movement: Slow push-in as the beam tilts.")
    assert wu.described_prompt(P, 2, "image", "words") == f"Written prompt for scene 3. {STYLE} No text, no watermark."
    assert fakes.prompt_calls == [[0], [1], [2]], "written once, then read"

    # Switched off in Settings, or with Claude failing, the words as sent still make the picture
    monkeypatch.setattr(pl, "CLAUDE_IMAGE_PROMPTS", False)
    last = dict(ask, scene=3, prompt="query 3 words")
    assert [i["service"] for i in client.post(est, headers=H, json=last).get_json()["items"]] == ["fal.ai"]
    run_job(client, slug, **last)
    assert fal.calls["posts"][-1][2]["prompt"] == "query 3 words" and len(fakes.prompt_calls) == 3
    monkeypatch.setattr(pl, "CLAUDE_IMAGE_PROMPTS", True)

    def broken(*a, **kw):
        raise RuntimeError("Claude is overloaded")

    monkeypatch.setattr(pl, "write_image_prompts", broken)
    posts = len(fal.calls["posts"])
    run_job(client, slug, **last)
    assert len(fal.calls["posts"]) == posts + 1 and fal.calls["posts"][-1][2]["prompt"] == "query 3 words"
    assert "prompt" not in project(client, slug)["script"]["scenes"][3]["visual"]


def test_the_assistant_is_told_to_describe_a_picture_in_full():
    system = pl.assistant.system_text()
    assert "says in full what the camera sees" in system and "never a few search words" in system
    assert "described as the first frame of its move" in system
    assert "options.describe" in pl.assistant.ASSIST_ACTIONS["generate_visual"][1]
