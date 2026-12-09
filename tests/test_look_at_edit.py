"""The Assistant sees the edit (TASK-096): frames drawn as the export draws them, each with what it holds, a drawn
character in each of its poses and a picture of the media; and it draws the characters that talk, making one with
AI only when asked."""
from __future__ import annotations

import base64
import io

from PIL import Image

import pipeline as pl
import webui as wu
from helpers import png_bytes
from test_assistant import blocks_of, on, tool, tool_error   # noqa: F401 (on is a fixture)
from test_character_voices import clean, draw   # noqa: F401 (clean is a fixture)
from test_drawing import animation
from test_editor import upload


def picture(block) -> Image.Image:
    return Image.open(io.BytesIO(base64.b64decode(block["source"]["data"]))).convert("RGB")


def orange(px) -> bool:   # (Sunny's body, #ff8800, after JPEG)
    r, g, b = px
    return r > 200 and 100 < g < 175 and b < 70


def test_the_assistant_sees_frames_of_the_edit_and_a_drawn_character_in_its_poses(client, on, monkeypatch):
    ani, P = animation(client, "Looking at the edit")
    S = draw(ani, "Sunny")["asset"]
    sky = upload(client, ani, png_bytes(), "sky.png", name="Night sky").get_json()["asset"]
    tool(ani, "storyboard", project="", start=0, beats=[
        {"seconds": 2, "title": "Hello", "background": {"asset": sky}, "characters": [{"asset": S, "pose": "wave", "x": 30}]}])
    out, bad = pl.run_tool(wu.ASSISTANT_HOST, ani, "look_at_edit", {"project": "", "seconds": [1, 99],
                                                                    "assets": [S, sky, "nope"]})
    assert not bad, out
    data, captions, images = blocks_of(out)
    last = pl.assist_seconds(2 * pl.FPS - 1)
    assert [f["seconds"] for f in data["frames"]] == [1.0, last], "a time past the end is its last frame"
    assert data["frames"][0]["shows"] == "background “Night sky”; characters Sunny (wave); title “Hello”"
    W, H = pl.canvas_size(pl.load_document(P))
    assert captions[0] == (f"The edit at 1 s ({W} x {H}, drawn as the export draws it): background “Night sky”; "
                           "characters Sunny (wave); title “Hello”")
    frame = picture(images[0])
    assert max(frame.size) == pl.ASSIST_LOOK_EDIT and len(images[0]["source"]["data"]) < 40000
    k = frame.width / W
    assert abs(frame.getpixel((5, frame.height - 5))[2] - 160) < 30, "the night sky behind"
    assert orange(frame.getpixel((round(0.3 * W * k), round(0.62 * H * k) + 10))), "Sunny's body where it stands"
    assert captions[1].startswith(f"The edit at {last:g} s ({W} x {H}, drawn as the export draws it)")
    # Sunny in each pose, side by side; the picture on white; an unknown id says so
    assert len(images) == 4 and captions[2] == ("Sunny, a drawn character with 4 parts, in its poses from left to right: rest, jump, "
                           "step_a, step_b, wave")
    strip, w = picture(images[2]), pl.ASSIST_LOOK_POSE
    assert strip.size == (5 * (w + 6) - 6, w), "a square character: five square cells"
    assert all(orange(strip.getpixel((i * (w + 6) + w // 2, w // 2 + 18))) for i in range(5)), "its body in each pose"
    assert captions[3] == "Night sky, a picture of the media (1600 x 900)"
    assert data["assets"] == [{"id": S, "kind": "rig", "name": "Sunny", "poses": ["rest", "jump", "step_a", "step_b", "wave"]},
                              {"id": sky, "kind": "image", "name": "Night sky"},
                              {"id": "nope", "error": "not in this edit (editor_summary lists its media)"}]
    # What it refuses, and Settings switching it off
    for args, why in (({}, "Give seconds (times on the timeline) or assets"),
                      ({"seconds": [1] * 7}, "One look takes up to 6 times and 4 assets"),
                      ({"seconds": [-1]}, "seconds are times on the timeline, from 0")):
        assert why in tool_error(ani, "look_at_edit", project="", **args)
    monkeypatch.setattr("videogen.config.ASSISTANT_LOOK", False)
    assert "does not allow pictures" in tool_error(ani, "look_at_edit", project="", seconds=[1])


def test_characters_that_talk_are_drawn_and_made_with_ai_only_when_asked():
    system = pl.assistant.system_text()
    assert "Characters that talk are drawn with draw_character" in system
    assert "only a drawn character's mouth moves with its lines" in system
    assert "say first that its mouth will not move and it has no poses" in system
    assert "options.kind character" in system, "AI characters stay possible"
    assert "look_at_edit shows frames of the edit" in system
