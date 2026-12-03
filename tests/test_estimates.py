"""Before a job starts, the browser shows what it will spend, including paid work the job triggers on the way."""
from __future__ import annotations

import os

import pipeline as pl
import webui as wu
from helpers import H, new_project, project


def estimate(client, slug, **body):
    r = client.post(f"/api/projects/{slug}/estimate", json=body, headers=H)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def settings(**values):
    os.environ.update({k: str(v) for k, v in values.items()})
    pl.configure()


def test_voiceover_counts_the_characters_still_to_narrate(client, fakes):
    slug, P = new_project(client)
    script = project(client, slug)["script"]
    chars = sum(len(s["narration"].strip()) for s in script["scenes"])
    e = estimate(client, slug, action="voiceover")
    assert e["elevenlabs_chars"] == chars and e["usd"] == 0
    assert e["text"] == f"• ElevenLabs: narrate 4 scenes ({chars:,} characters)"
    e = estimate(client, slug, action="revoice", scene=2)
    assert e["elevenlabs_chars"] == len(script["scenes"][2]["narration"].strip())
    assert client.post(f"/api/projects/{slug}/estimate", json={"action": "revoice", "scene": 9}, headers=H).status_code == 400
    assert estimate(client, slug, action="thumbnail")["items"] == [], "free work needs no confirmation"


def test_render_includes_the_paid_work_it_triggers(client, fakes):
    slug, P = new_project(client)
    assert estimate(client, slug, action="render")["items"] == []
    script = pl.load_json(P / "script.json")
    script["scenes"][1]["visual"]["source"] = "ai"
    pl.save_json(P / "script.json", script)
    settings(AUTO_CHAPTERS="true", AI_VISUALS="images", FAL_KEY="fal-test", AI_IMAGE_COST="0.03", AUTO_PICK="auto")
    e = estimate(client, slug, action="render")
    assert [(i["service"], i["what"], i["usd"]) for i in e["items"]] == [
        ("Claude", "write the image prompts for 1 scene", 0.01),
        ("fal.ai", "1 AI image for scenes set to AI-generated", 0.03),
        ("Claude", "picks 3 visuals from search previews", 0.03),
        ("Claude", "suggest chapters for the description", 0.01)]
    assert e["usd"] == 0.08 and e["text"].endswith("Estimated spend: about $0.08")
    assert [i["service"] for i in estimate(client, slug, action="visuals")["items"]] == ["Claude", "fal.ai", "Claude"], \
        "fetching visuals does not suggest chapters"
    assert [i["service"] for i in estimate(client, slug, action="find_visual", scene=1)["items"]] == ["Claude", "fal.ai"]
    settings(CLAUDE_IMAGE_PROMPTS="false")   # without Claude's prompts, only the image is paid for
    assert [i["service"] for i in estimate(client, slug, action="find_visual", scene=1)["items"]] == ["fal.ai"]


def test_several_ai_takes_are_priced_with_claudes_pick(client, fakes):
    """TASK-050: each scene set to AI-generated costs AI_TAKES images and one look by Claude, when finding its visual
    and when preparing the whole video."""
    slug, P = new_project(client)
    script = pl.load_json(P / "script.json")
    script["scenes"][1]["visual"].update(source="ai", prompt="a lava river")
    pl.save_json(P / "script.json", script)
    settings(AI_VISUALS="images", FAL_KEY="fal-test", AI_IMAGE_COST="0.03", AI_TAKES="3")
    e = estimate(client, slug, action="find_visual", scene=1)
    assert [(i["service"], i["what"], i["usd"]) for i in e["items"]] == [
        ("fal.ai", "3 AI images for scenes set to AI-generated (3 takes each)", 0.09),
        ("Claude", "keeps the best take for 1 scene", 0.01)]
    settings(AUTO_AI_IMAGES="2")
    whats = {i["what"]: i["usd"] for i in estimate(client, slug, action="prepare")["items"]}
    assert whats["up to 6 AI images where no real footage exists (3 takes of each)"] == 0.18
    assert whats["keeps the best take for up to 2 scenes"] == 0.02
    settings(AI_TAKES="1")
    e = estimate(client, slug, action="find_visual", scene=1)
    assert [(i["service"], i["what"]) for i in e["items"]] == [("fal.ai", "1 AI image for scenes set to AI-generated")]


def test_claude_steps_and_translations_are_estimated(client, fakes):
    slug, P = new_project(client)
    settings(FACTCHECK_SEARCHES=8)
    e = estimate(client, slug, action="factcheck")
    assert e["usd"] == 0.12 and "up to 8 web searches" in e["text"]
    # a rewrite writes, suggests transitions and picture motion (CLAUDE_DIRECTION), and fact-checks
    assert [i["what"].split(" with ")[0] for i in estimate(client, slug, action="rewrite")["items"]] == [
        "write a new script", "suggest transitions, picture motion and pauses", "fact-check the script"]
    assert "Spanish" in estimate(client, slug, action="dub", language="es")["text"]

    assert estimate(client, slug, action="upload")["items"] == []
    settings(CAPTION_LANGUAGES="es,fr")
    assert "Spanish, French" in estimate(client, slug, action="upload")["text"]
    (P / "translations").mkdir()
    pl.save_json(P / "translations" / "es.json", {"hash": pl.script_hash(pl.load_json(P / "script.json")),
                                                  "translation": {}})
    e = estimate(client, slug, action="translate")
    assert "into French" in e["text"] and "Spanish" not in e["text"], "a saved translation is reused for free"

    v = estimate(client, slug, action="generate_visual", scene=0, kind="video")
    assert v["items"][0]["what"] == "a 5-second AI video clip" and v["usd"] == pl.AI_VIDEO_COST


def test_a_missing_price_is_said_rather_than_guessed():
    s = wu.estimate_summary([wu._cost("fal.ai", "1 AI image", 0)])
    assert s["text"] == "• fal.ai: 1 AI image (no price set)" and s["usd"] == 0


def test_generating_from_the_editor_is_priced_per_take(client, fakes):
    slug, P = new_project(client)
    settings(AI_IMAGE_COST=0.05, AI_VIDEO_COST=0.5, AI_ANIMATE_COST=0.2)
    line = lambda e: e["text"].splitlines()[0]   # the items, then the total
    e = estimate(client, slug, action="editor_generate", kind="still", takes=3)
    assert e["usd"] == 0.15 and line(e) == "• fal.ai: 3 AI images (about $0.15)" and e["spent"] == 0
    assert estimate(client, slug, action="editor_generate", kind="still", takes=9)["usd"] == 0.15, "takes are clamped"
    e = estimate(client, slug, action="editor_generate", kind="clip", takes=2)
    assert e["usd"] == 1.0 and line(e) == "• fal.ai: 2 5-second AI video clips (about $1.00)"
    e = estimate(client, slug, action="editor_generate", kind="animate", takes=1)
    assert e["usd"] == 0.2 and line(e) == "• fal.ai: animate the picture into 1 5-second clip (about $0.20)"
    settings(AI_REMOVE_BG_COST=0.02)
    e = estimate(client, slug, action="editor_remove_bg", source="x")
    assert e["usd"] == 0.02 and line(e) == "• fal.ai: remove the background of 1 picture (about $0.02)"
    settings(AI_IMAGE_COST=0)
    assert line(estimate(client, slug, action="editor_generate", kind="still", takes=1)) == "• fal.ai: 1 AI image (no price set)"
    assert estimate(client, slug, action="editor_export", layout="9:16")["items"] == [], "exporting is free"
