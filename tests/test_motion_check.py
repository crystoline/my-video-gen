"""Before a picture is animated into a clip, Claude looks at it: the move is written for what is in the picture, or
the clip is not made (TASK-098)."""
from __future__ import annotations

import base64
import io
import json
import subprocess

import pytest

import pipeline as pl
import webui as wu
from helpers import H, needs_ffmpeg, new_project, png_bytes, project, run_job
from test_ai import fal  # noqa: F401  (the fake fal.ai)

NO_HAND = {"fits": False, "motion": "", "problem": "No hand holds the flashlight, which lies on the table.",
           "picture": "A hand holds a flashlight straight above a wooden table, a small bright circle of light below it."}
TILTS = {"fits": True, "problem": "", "picture": "",
         "motion": "The hand slowly tilts the flashlight and the bright circle stretches  into a long oval; the camera stays still."}
MOVE = "The hand slowly tilts the flashlight and the bright circle stretches into a long oval; the camera stays still"


def claude(monkeypatch, answers: list, asked: list):
    """A fake of Claude's look at a picture: it records what it was shown and gives the next answer."""
    def fake(model, system, prompt, schema, max_tokens=16000, task=""):
        asked.append({"model": model, "system": system, "content": prompt, "task": task})
        return schema(**answers.pop(0))
    monkeypatch.setattr(pl, "claude_json", fake)


def a_clip(fal, monkeypatch, tmp_path):
    clip = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=2:size=640x360:rate=24",
                    "-pix_fmt", "yuv420p", str(clip)], check=True)
    fal.state["result"] = {"video": {"url": "https://v3.fal.media/files/clip.mp4"}}
    monkeypatch.setattr(pl, "download", lambda u, dest: dest.write_bytes(clip.read_bytes()))


def test_claude_is_shown_the_picture_with_the_narration_and_the_move(tmp_path, monkeypatch):
    asked = []
    claude(monkeypatch, [dict(TILTS)], asked)
    pic = tmp_path / "p.png"
    pic.write_bytes(png_bytes())   # 1600 x 900
    plan = pl.plan_motion({"narration": "Tilt it, and the light smears into an oval."}, pic, "Still camera as the  beam tilts")
    assert plan.fits and asked[0]["task"] == "motion" and asked[0]["model"] == pl.VISION_MODEL
    assert pl.task_model("motion") == pl.VISION_MODEL, "priced as a look at a picture"
    words, image, question = asked[0]["content"]
    assert words["text"] == ("Narration over the clip:\nTilt it, and the light smears into an oval.\n\n"
                             "The move asked for: Still camera as the beam tilts\n\nThe picture:")
    from PIL import Image
    shown = Image.open(io.BytesIO(base64.b64decode(image["source"]["data"])))
    assert image["source"]["media_type"] == "image/jpeg" and shown.size == (768, 432), "a small copy"
    assert question["text"].startswith("Can this picture show that move?")
    for rule in ("the picture is the clip's first frame", "is moved by the hand that holds it",
                 "describe the picture that would work as the move's first frame"):
        assert rule in asked[0]["system"], rule
    assert pl.plan_motion({}, tmp_path / "missing.png", "x") is None and len(asked) == 1, "an unreadable picture: not asked"
    # No move given: the slow push-in is what is asked about
    claude(monkeypatch, [dict(TILTS)], asked)
    pl.plan_motion({}, pic, "")
    assert f"The move asked for: {pl.ANIMATE_MOTION}" in asked[-1]["content"][0]["text"]


def test_when_claude_looks_and_what_an_unattended_run_keeps(tmp_path, monkeypatch):
    asked = []
    pic = tmp_path / "p.png"
    pic.write_bytes(png_bytes())
    script = {"scenes": [{"narration": "Tilt it.", "visual": {"prompt": "A flashlight on a table"}}]}
    (tmp_path / "script.json").write_text(json.dumps(script), encoding="utf-8")
    saved = lambda: json.loads((tmp_path / "script.json").read_text(encoding="utf-8"))["scenes"][0]["visual"]["prompt"]  # noqa: E731
    # Off in Settings (as the tests' own settings are): not asked, unless this once; on: asked, unless not this once
    assert not pl.CLAUDE_MOTION_CHECK and not pl.motion_checked() and pl.motion_checked(True)
    assert pl.motion_for(tmp_path, 0, pic, "The beam tilts") == "The beam tilts" and not asked
    monkeypatch.setattr(pl, "CLAUDE_MOTION_CHECK", True)
    assert pl.motion_checked() and not pl.motion_checked(False)
    assert pl.motion_for(tmp_path, 0, pic, "The beam tilts", check=False) == "The beam tilts" and not asked
    # It fits: Claude's move for this picture (or the move as given when Claude wrote none)
    claude(monkeypatch, [dict(TILTS), dict(TILTS, motion=" ")], asked)
    assert pl.motion_for(tmp_path, 0, pic, "The beam tilts") == MOVE + "."
    assert pl.motion_for(tmp_path, 0, pic, "The beam tilts") == "The beam tilts"
    # It does not: an unattended run (rewrite off) leaves the script alone; otherwise the picture that would work
    # becomes the scene's image prompt
    claude(monkeypatch, [dict(NO_HAND), dict(NO_HAND), dict(NO_HAND, picture="")], asked)
    with pytest.raises(pl.PictureCannotMove) as got:
        pl.motion_for(tmp_path, 0, pic, "The beam tilts", rewrite=False)
    assert got.value.problem == "No hand holds the flashlight, which lies on the table"
    assert got.value.picture == NO_HAND["picture"] and saved() == "A flashlight on a table"
    assert f"A picture that could show it: “{NO_HAND['picture']}”" in str(got.value)
    with pytest.raises(pl.PictureCannotMove) as got:
        pl.motion_for(tmp_path, 0, pic, "The beam tilts")
    assert saved() == NO_HAND["picture"] and "is now scene 1's image prompt" in str(got.value)
    with pytest.raises(pl.PictureCannotMove) as got:
        pl.motion_for(tmp_path, 0, pic, "The beam tilts")
    assert "image prompt" not in str(got.value) and saved() == NO_HAND["picture"], "no picture described: nothing kept"
    # Claude failing, or no Claude key: the picture is animated as asked
    monkeypatch.setattr(pl, "claude_json", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("overloaded")))
    assert pl.motion_for(tmp_path, 0, pic, "The beam tilts") == "The beam tilts"
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert not pl.motion_checked(True)


@needs_ffmpeg
def test_a_scenes_picture_is_looked_at_before_it_is_animated(client, fakes, fal, monkeypatch, tmp_path):
    monkeypatch.setattr(pl, "AI_VISUALS", "images_and_video")
    monkeypatch.setattr(pl, "CLAUDE_MOTION_CHECK", True)
    answers, asked = [], []
    claude(monkeypatch, answers, asked)
    slug, P = new_project(client)
    run_job(client, slug, action="visuals")   # stock pictures (from the fake NASA search)
    est = f"/api/projects/{slug}/estimate"
    e = client.post(est, headers=H, json={"action": "animate_visual", "scene": 1}).get_json()
    assert [(i["service"], i["what"]) for i in e["items"]] == [
        ("Claude", "look at scene 2's picture and write its move"),
        ("fal.ai", "animate the picture of scene 2 into a 5-second clip")]
    e = client.post(est, headers=H, json={"action": "animate_visual", "scene": 1, "check": False}).get_json()
    assert [i["service"] for i in e["items"]] == ["fal.ai"]
    a_clip(fal, monkeypatch, tmp_path)

    # The picture cannot show the move: nothing is uploaded or sent to fal.ai, the job says why, and the picture
    # that would work is the scene's image prompt
    answers.append(dict(NO_HAND))
    j = run_job(client, slug, want="failed", action="animate_visual", scene=1, prompt="The beam tilts")
    assert not fal.calls["posts"] and not fal.calls["uploads"]
    assert "nothing was sent to fal.ai: No hand holds the flashlight, which lies on the table." in j["error"]
    assert "is now scene 2's image prompt" in j["error"] and "untick “Claude looks at the picture first”" in j["error"]
    assert project(client, slug)["script"]["scenes"][1]["visual"]["prompt"] == NO_HAND["picture"]
    assert pl.load_json(P / "assets.json")[1]["kind"] == "image", "it stays a picture"
    assert "The move asked for: The beam tilts" in asked[-1]["content"][0]["text"]
    assert not [c for c in pl.load_costs(P) if c["service"] == "fal.ai"], "nothing was paid to fal.ai"

    # It can: fal.ai gets the move Claude wrote for this picture
    answers.append(dict(TILTS))
    run_job(client, slug, action="animate_visual", scene=1, prompt="The beam tilts")
    assert fal.calls["posts"][-1][2]["prompt"] == MOVE
    assert pl.load_json(P / "assets.json")[1]["kind"] == "video"

    # Unticked for this clip: animated as asked, and Claude is not shown the picture
    run_job(client, slug, action="animate_visual", scene=2, prompt="Clouds drift past", check=False)
    assert fal.calls["posts"][-1][2]["prompt"] == "Clouds drift past" and len(asked) == 2


@needs_ffmpeg
def test_an_ai_image_is_looked_at_before_it_becomes_a_clip(client, fakes, fal, monkeypatch, tmp_path):
    monkeypatch.setattr(pl, "AI_VISUALS", "images_and_video")
    answers, asked = [], []
    claude(monkeypatch, answers, asked)
    slug, P = new_project(client)
    run_job(client, slug, action="generate_visual", scene=0, prompt="a flashlight on a table", count=1)
    still = pl.ai_items(P)[0]
    est, ask = f"/api/projects/{slug}/estimate", {"action": "generate_visual", "scene": 0, "source": still["id"]}
    assert [i["service"] for i in client.post(est, headers=H, json=ask).get_json()["items"]] == ["fal.ai"], "off in Settings"
    e = client.post(est, headers=H, json=dict(ask, check=True)).get_json()   # (asked for this once)
    assert [(i["service"], i["what"]) for i in e["items"]] == [
        ("Claude", "look at the picture and write its move"), ("fal.ai", "animate an AI image into a 5-second clip")]
    monkeypatch.setattr(pl, "CLAUDE_MOTION_CHECK", True)
    a_clip(fal, monkeypatch, tmp_path)
    posts = len(fal.calls["posts"])

    answers.append(dict(NO_HAND))
    j = run_job(client, slug, want="failed", **dict(ask, prompt="The beam tilts"))
    assert len(fal.calls["posts"]) == posts and "No hand holds the flashlight" in j["error"]
    assert project(client, slug)["script"]["scenes"][0]["visual"]["prompt"] == NO_HAND["picture"]
    assert [i["kind"] for i in pl.ai_items(P)].count("video") == 0

    answers.append(dict(TILTS))
    run_job(client, slug, **dict(ask, prompt="The beam tilts"))
    assert fal.calls["posts"][-1][2]["prompt"] == f"{MOVE}. The picture: a flashlight on a table"
    assert pl.ai_items(P)[-1]["kind"] == "video" and pl.ai_items(P)[-1]["from"] == still["id"]
    run_job(client, slug, **dict(ask, prompt="Waves roll in", check=False))
    assert fal.calls["posts"][-1][2]["prompt"] == "Waves roll in. The picture: a flashlight on a table" and len(asked) == 2


def test_the_look_is_a_setting_and_the_assistant_knows_it(client):
    assert client.put("/api/settings", headers=H, json={"CLAUDE_MOTION_CHECK": True}).status_code == 200
    assert pl.CLAUDE_MOTION_CHECK is True and wu.current_settings()["CLAUDE_MOTION_CHECK"] is True
    assert client.put("/api/settings", headers=H, json={"CLAUDE_MOTION_CHECK": False}).status_code == 200
    assert pl.CLAUDE_MOTION_CHECK is False
    assert "options.check" in pl.assistant.ASSIST_ACTIONS["animate_visual"][1]
    system = pl.assistant.system_text()
    assert "Before a picture is animated the app has Claude look at it" in system
    assert "puts the picture that would work in the scene's image prompt" in system
