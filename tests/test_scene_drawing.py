"""A scene's drawing (TASK-100): flat shapes, text and arrows that the app renders exactly, still or with a move.
Claude draws one for a scene (Claude faked here), the script keeps it, and it becomes the scene's visual."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

import pipeline as pl
import webui as wu
from helpers import H, fake_usage, needs_ffmpeg, new_project, project, run_job
from test_assistant import on, tool  # noqa: F401  (the Assistant switched on, and a tool run as a turn runs it)
from videogen import claude, drawing

# A lamp over a table: the pool of light slides to the right and grows (two shapes move)
LAMP = {"name": "Lamp over a table", "width": 320, "height": 180, "background": "#101020", "seconds": 1, "shapes": [
    {"type": "rect", "x": 0, "y": 140, "w": 320, "h": 40, "fill": "#403020"},
    {"type": "ellipse", "cx": 80, "cy": 150, "rx": 30, "ry": 8, "fill": "#ffee99",
     "to": {"cx": 240, "rx": 50}},
    {"type": "polygon", "points": [[150, 20], [170, 20], [110, 150], [50, 150]], "fill": "#ffee9940",
     "to": {"points": [[150, 20], [170, 20], [290, 150], [190, 150]]}},
    {"type": "text", "x": 160, "y": 100, "text": "light", "size": 20, "fill": "#ffffff"}]}
STILL = {"name": "Three boxes", "width": 400, "height": 200, "background": "#ffffff", "shapes": [
    {"type": "rect", "x": 20, "y": 60, "w": 100, "h": 80, "r": 10, "fill": "#2060c0"},
    {"type": "line", "points": [[130, 100], [270, 100]], "stroke": "#202020", "width": 6, "arrow": "end"},
    {"type": "rect", "x": 280, "y": 60, "w": 100, "h": 80, "fill": "#c04020", "stroke": "#202020", "width": 4},
    {"type": "text", "x": 70, "y": 30, "text": "before", "size": 24, "fill": "#202020"}]}


def answer(text: str, stop: str = "end_turn"):
    """Claude's answer as the SDK gives it: content blocks with text, a stop reason and the usage."""
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason=stop, stop_details=None,
                           usage=fake_usage(1200, 5000), model="claude-sonnet-5-5")


def fake_claude(monkeypatch, *answers) -> list:
    """claude_answer answering these texts in order; returns the calls (model, system, the messages as they were)."""
    calls: list = []
    left = list(answers)

    def fake(model, system, messages, max_tokens=16000, task="", doing="answer"):
        calls.append(SimpleNamespace(model=model, system=system, messages=list(messages), max_tokens=max_tokens,
                                     task=task, doing=doing))
        resp = answer(left.pop(0))
        claude.record_usage(model, task, [resp])
        return resp
    monkeypatch.setattr(pl, "claude_answer", fake)
    return calls


def set_drawing(slug, bad: bool = False, **args):
    """The Assistant's set_drawing as a turn runs it: its result, or (bad) what it answers when it refuses."""
    text, refused = pl.run_tool(wu.ASSISTANT_HOST, slug, "set_drawing", {"project": "", **args})
    assert refused == bad, text
    return text if bad else json.loads(text)


def test_text_and_arrows_are_checked_and_drawn():
    pic = drawing.clean_picture({"width": 400, "height": 200, "background": "#000000", "shapes": [
        {"type": "text", "x": 200, "y": 50, "text": "  Hello   there ", "size": 40, "fill": "#ffffff"},
        {"type": "line", "points": [[40, 150], [360, 150]], "stroke": "#ff0000", "width": 8, "arrow": True}]})
    text, line = pic["shapes"]
    assert text["text"] == "Hello there" and text["anchor"] == "middle" and line["arrow"] == "end"
    img = drawing.picture_image(pic, (400, 200)).convert("RGB")
    assert img.size == (400, 200) and img.getpixel((10, 10)) == (0, 0, 0)
    letters = img.crop((100, 25, 300, 75))
    assert letters.getextrema()[0][1] > 200, "white letters about where the text was put"
    assert img.crop((0, 80, 400, 120)).getextrema() == ((0, 0),) * 3, "and nothing between the two"
    assert img.getpixel((200, 150)) == (255, 0, 0) and img.getpixel((200, 159)) == (0, 0, 0)   # the line is 8 wide
    assert img.getpixel((335, 159)) == (255, 0, 0), "its head is wider than the line"
    assert img.getpixel((364, 150)) == (0, 0, 0) and img.getpixel((40, 162)) == (0, 0, 0)       # no head at its start
    assert drawing.text_width("Hello there", 40) > drawing.text_width("Hello", 40) > 40
    for shape, why in (({"type": "text", "x": 1, "y": 1, "text": " "}, "text is 1 to 120 characters on one line"),
                       ({"type": "text", "x": 1, "y": 1, "text": "A", "anchor": "left"}, "anchor is one of start, middle, end"),
                       ({"type": "line", "points": [[0, 0], [9, 9]], "arrow": "tail"}, "arrow is end, start or both"),
                       ({"type": "star"}, "Shape 1: type is one of ellipse, circle, rect, polygon, line, text")):
        with pytest.raises(ValueError) as e:
            drawing.clean_picture({"shapes": [shape]})
        assert why in str(e.value)


def test_a_picture_is_kept_tidy_and_read_back_the_same():
    kept = drawing.tidy_picture(dict(LAMP, by="claude"))
    assert drawing.tidy_picture(kept) == kept and json.loads(json.dumps(kept)) == kept
    assert (kept["by"], kept["seconds"], kept["play"], kept["background"]) == ("claude", 1, "back", "#101020")
    assert kept["shapes"][0] == {"type": "rect", "x": 0, "y": 140, "w": 320, "h": 40, "r": 0, "fill": "#403020",
                                 "stroke": None, "width": 0}
    assert kept["shapes"][1]["to"] == {"cx": 240, "rx": 50}, "only what changes is kept in to"
    assert kept["shapes"][2]["fill"] == "#ffee9940" and len(kept["shapes"][2]["to"]["points"]) == 4
    assert "to" not in kept["shapes"][3]
    # Its own size and no move unless it says; a move back to "not turned" is a move too
    spun = drawing.tidy_picture({"shapes": [{"type": "rect", "x": 10, "y": 10, "w": 50, "h": 20, "fill": "red",
                                             "rotate": 30, "to": {"rotate": 0, "fill": None, "stroke": "#000", "width": 2}}]})
    assert (spun["width"], spun["height"], spun["by"], spun["seconds"]) == (1600, 900, "you", pl.DRAWING_SECONDS)
    assert spun["shapes"][0]["to"] == {"rotate": 0, "fill": None, "stroke": "#000000", "width": 2}
    assert drawing.clean_picture(spun)["shapes"][0]["to"]["rotate"] == 0
    still = drawing.tidy_picture({"seconds": 5, "play": "hold", "shapes": [{"type": "circle", "cx": 5, "cy": 5, "r": 3, "fill": "#123456"}]})
    assert "seconds" not in still and "play" not in still, "nothing moves: no length is kept"
    assert still["shapes"] == [{"type": "circle", "cx": 5, "cy": 5, "r": 3, "fill": "#123456", "stroke": None, "width": 0}]
    dot = {"type": "circle", "cx": 5, "cy": 5, "r": 3, "fill": "red"}
    for spec, why in (({"shapes": []}, "shapes is a list of 1 to 400 shapes"),
                      ([dot], "A drawing is an object"),
                      ({"shapes": [dict(dot, to={"text": "x"})]}, "Shape 1: to gives the values it moves to"),
                      ({"shapes": [dict(dot, to={"cx": "far"})]}, "Shape 1's to's centre's x is a number"),
                      ({"shapes": [{"type": "line", "points": [[0, 0], [1, 1]], "to": {"points": [[0, 0], [1, 1], [2, 2]]}}]},
                       "to's points are as many as its own (2)"),
                      ({"play": "loop", "shapes": [dot]}, "play is back"),
                      ({"seconds": 30, "shapes": [dict(dot, to={"cx": 9})]}, "seconds is a number from 1 to 12")):
        with pytest.raises(ValueError) as e:
            drawing.tidy_picture(spec)
        assert why in str(e.value), str(e.value)


def test_a_moving_shape_glides_and_fades():
    d = drawing.clean_picture({"width": 400, "height": 200, "shapes": [
        {"type": "circle", "cx": 100, "cy": 100, "r": 10, "fill": "#ff0000", "to": {"cx": 300, "r": 30, "fill": "#ff000000"}},
        {"type": "line", "points": [[0, 0], [100, 0]], "to": {"points": [[0, 100], [100, 200]], "stroke": "#00000000"}},
        {"type": "rect", "x": 0, "y": 0, "w": 10, "h": 10, "fill": "blue"}]})
    ball, line, box = (drawing.shape_at(s, 0.5) for s in d["shapes"])
    assert (ball["cx"], ball["cy"], ball["rx"], ball["ry"], ball["fill"]) == (200, 100, 20, 20, (255, 0, 0, 128))
    assert line["points"] == [(0, 50), (100, 100)] and line["stroke"] == (0, 0, 0, 128), "a colour ending in 00 fades out"
    assert box is d["shapes"][2] and drawing.shape_at(d["shapes"][0], 1.0)["cx"] == 300
    moments = drawing.picture_moments(2, 30)
    assert len(moments) == 60 and moments[0] == 0 and moments[-1] == 1 and moments == sorted(moments)
    assert moments[1] - moments[0] < moments[30] - moments[29], "it starts gently"
    # The frames: the ball where it is at that moment, on white paper when the drawing has no background
    start = drawing.picture_image(d, (400, 200), 0.0, paper=drawing.PICTURE_PAPER).convert("RGB")
    end = drawing.picture_image(d, (400, 200), 1.0, paper=drawing.PICTURE_PAPER).convert("RGB")
    assert start.getpixel((100, 100)) == (255, 0, 0) and start.getpixel((300, 100)) == (255, 255, 255)
    assert end.getpixel((100, 100)) == (255, 255, 255) and end.getpixel((300, 100)) == (255, 255, 255), "faded out"
    assert drawing.picture_image(d, (400, 200)).getpixel((300, 100)) == (0, 0, 0, 0), "see-through without paper"
    # A wider frame holds the whole drawing in its middle; a clip's shared base gives the same frame
    wide = drawing.picture_image(d, (600, 200), paper=drawing.PICTURE_PAPER).convert("RGB")
    assert wide.getpixel((200, 100)) == (255, 0, 0) and wide.getpixel((100, 5)) == (0, 0, 255)
    base = drawing.picture_base(d, (400, 200), 2, drawing.PICTURE_PAPER)
    assert base[0] == 0
    shared = drawing.picture_canvas(d, (400, 200), 0.5, 2, drawing.PICTURE_PAPER, base).reduce(2)
    assert shared.tobytes() == drawing.picture_image(d, (400, 200), 0.5, 2, drawing.PICTURE_PAPER).tobytes()


@needs_ffmpeg
def test_a_moving_drawing_is_a_clip_that_goes_there_and_back_or_holds(tmp_path, monkeypatch):
    d = drawing.clean_picture(LAMP)
    out = drawing.picture_clip(d, tmp_path / "back.mp4", size=(320, 180), fps=10)
    # 0.4 s of rest, the move (1 s), 1.2 s of rest, and the way back without its two end frames
    assert pl.media_duration(out) == pytest.approx(0.4 + 1.0 + 1.2 + 0.8, abs=0.11)

    def lit(clip: Path, at: float) -> tuple[bool, bool]:
        """Whether the table is lit on the left (where the pool starts) and on the right (where it ends)."""
        png = tmp_path / f"{clip.stem}-{at}.png"
        pl.run(["ffmpeg", "-y", "-ss", f"{at}", "-i", clip, "-frames:v", "1", png])
        img = Image.open(png).convert("RGB")
        return img.getpixel((80, 150))[0] > 200, img.getpixel((240, 150))[0] > 200
    assert lit(out, 0.1) == (True, False) and lit(out, 2.0) == (False, True) and lit(out, 3.35) == (True, False)
    monkeypatch.setattr(drawing, "PICTURE_HOLD", 6.0)
    held = drawing.picture_clip(drawing.clean_picture(dict(LAMP, play="hold")), tmp_path / "hold.mp4", size=(320, 180), fps=10)
    assert pl.media_duration(held) == pytest.approx(6.0, abs=0.2) and lit(held, 5.5) == (False, True)
    with pytest.raises(ValueError, match="Nothing in this drawing moves"):
        drawing.picture_clip(drawing.clean_picture(STILL), tmp_path / "still.mp4")


@needs_ffmpeg
def test_a_scene_keeps_its_drawing_and_shows_it(client, fakes):
    slug, P = new_project(client)
    script = project(client, slug)["script"]
    script["scenes"][1]["drawing"] = STILL
    script["scenes"][2]["drawing"] = {"shapes": [{"type": "star"}]}
    r = client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script})
    assert r.status_code == 400 and "Scene 3's drawing: Shape 1: type is one of" in r.get_json()["error"]
    script["scenes"][2]["drawing"] = LAMP
    saved = client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script}).get_json()["script"]["scenes"]
    assert saved[1]["drawing"]["by"] == "you" and saved[1]["drawing"]["shapes"][1]["arrow"] == "end"
    assert "drawing" not in saved[0] and saved[2]["drawing"]["seconds"] == 1
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "use_drawing", "scene": 0})
    assert r.status_code == 400 and r.get_json()["error"] == "Scene 1 has no drawing yet"
    est = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "use_drawing", "scene": 1}).get_json()
    assert est["items"] == [], "rendering a drawing is free"
    run_job(client, slug, action="use_drawing", scene=1)
    a = pl.load_json(P / "assets.json")[1]
    assert (a["source"], a["chosen"], a["kind"], a["provider"], a["license"], a["credit"]) == (
        "drawing", "drawing", "image", "Your drawing", "Drawn by you", "")
    img = Image.open(a["path"]).convert("RGB")
    assert img.size == (pl.W, pl.H) and img.getpixel((5, 5)) == (255, 255, 255)
    assert img.getpixel((340, 540)) == (32, 96, 192), "the left box, where the drawing puts it (4.8 pixels a unit)"
    assert pl.provenance_text(a) == "Your drawing"
    # As an extra shot beside the picture; and the moving one as a clip
    run_job(client, slug, action="use_drawing", scene=1, shot=2)
    a = pl.load_json(P / "assets.json")[1]
    assert a["shots"][0]["source"] == "drawing" and pl.load_json(P / "script.json")["scenes"][1]["shots"] == 2
    j = run_job(client, slug, action="use_drawing", scene=2)
    clip = pl.load_json(P / "assets.json")[2]
    assert clip["kind"] == "video" and clip["source"] == "drawing" and Path(clip["path"]).suffix == ".mp4"
    assert pl.media_duration(Path(clip["path"])) == pytest.approx(0.4 + 1.0 + 1.2 + 1.0 - 2 / pl.FPS, abs=0.1)
    assert any("Scene 3 now shows the drawing “Lamp over a table” (1 s of movement)" in line for line in j["lines"])
    # Saved without it, the drawing is gone (the scene keeps its visual)
    del script["scenes"][1]["drawing"]
    saved = client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script}).get_json()["script"]["scenes"]
    assert "drawing" not in saved[1] and pl.load_json(P / "assets.json")[1]["source"] == "drawing"


def test_claude_draws_a_scene_and_a_drawing_it_cannot_use_goes_back_once(client, fakes, monkeypatch):
    slug, P = new_project(client)
    calls = fake_claude(monkeypatch, 'Here it is: {"shapes": [{"type": "blob"}]}',
                        "```json\n" + json.dumps(dict(STILL, by="you")) + "\n```")
    est = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "draw_scene", "scene": 1}).get_json()
    assert [(i["service"], i["what"], i["usd"]) for i in est["items"]] == [("Claude", "draw the picture for scene 2", 0.07)]
    assert client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "draw_scene", "scene": 9}).status_code == 400
    j = run_job(client, slug, action="draw_scene", scene=1, prompt="  a box that turns\n into another ")
    assert j["label"] == "Claude draws scene 2" and len(calls) == 2
    first, second = calls
    assert first.model == "claude-sonnet-5-5" and first.task == "draw" and first.max_tokens >= 16000
    assert "one JSON object and nothing else" in first.system and '"arrow": "end", "start" or "both"' in first.system
    assert f"The look of this channel's drawings: {pl.DRAWING_STYLE}" in first.system
    assert "A move takes 4 seconds unless the scene needs another length." in first.system
    asked = first.messages[0]["content"]
    assert len(first.messages) == 1 and "The scene's narration: “This is narration number 1 for the test video.”" in asked
    assert "Said just before it: “This is narration number 0" in asked and "Said just after it: “This is narration number 2" in asked
    assert "What the creator asks for: a box that turns into another" in asked
    assert [m["role"] for m in second.messages] == ["user", "assistant", "user"]
    assert second.messages[1]["content"][0].text.startswith("Here it is"), "the first answer goes back as it came"
    assert "That drawing cannot be used: Shape 1: type is one of" in second.messages[2]["content"]
    kept = pl.load_json(P / "script.json")["scenes"][1]["drawing"]
    assert (kept["name"], kept["by"], len(kept["shapes"])) == ("Three boxes", "claude", 4)
    a = pl.load_json(P / "assets.json")[1]
    assert (a["source"], a["provider"], a["license"]) == ("drawing", "Claude", "Drawn by Claude for this video (AI-generated)")
    assert pl.provenance_text(a) == "Drawn by Claude · AI-generated"
    spent = [c for c in pl.load_costs(P) if c["task"] == "draw"]
    assert len(spent) == 2 and {c["what"] for c in spent} == {"Drawings for scenes"} and all(c["job"] == j["id"] for c in spent)
    assert any("Claude's drawing could not be used (Shape 1: type is one of" in line and "asking once more" in line
               for line in j["lines"])
    assert any("Scene 2's drawing “Three boxes”: 4 shapes" in line for line in j["lines"])
    # Once drawings are recorded, the estimate is their average
    est = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "draw_scene", "scene": 2}).get_json()
    assert est["items"][0]["usd"] == round(pl.claude_usd("claude-sonnet-5-5", pl.usage_counts(fake_usage(1200, 5000))), 2)
    # A model of its own for drawing, when the settings name one
    monkeypatch.setattr(pl, "DRAWING_MODEL", "claude-opus-5-5")
    assert pl.task_model("draw") == "claude-opus-5-5" and pl.task_model("write") == "claude-sonnet-5-5"
    est = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "draw_scene", "scene": 2}).get_json()
    assert est["items"][0]["usd"] == 0.15, "no drawing recorded with this model yet: the guess from its price"


def test_a_drawing_claude_cannot_get_right_fails_and_changes_nothing(client, fakes, monkeypatch):
    slug, P = new_project(client)
    calls = fake_claude(monkeypatch, "I would rather describe it.", '{"shapes": []}')
    j = run_job(client, slug, want="failed", action="draw_scene", scene=2)
    assert len(calls) == 2 and "The answer holds no JSON object" in calls[1].messages[2]["content"]
    assert "Claude's drawing for scene 3 could not be used: shapes is a list of 1 to 400 shapes" in j["error"]
    assert "drawing" not in pl.load_json(P / "script.json")["scenes"][2]
    assert len([c for c in pl.load_costs(P) if c["task"] == "draw"]) == 2, "both answers were paid for"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "draw_scene", "scene": 2})
    assert r.status_code == 409 and "ANTHROPIC_API_KEY" in r.get_json()["error"]


def test_a_plain_answer_is_streamed_recorded_and_checked(monkeypatch, tmp_path):
    sent: list = []
    resp = answer("{}")

    class Stream:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def get_final_message(self):
            return resp

    def stream(**request):
        sent.append(request)
        return Stream()
    monkeypatch.setattr(claude, "anthropic_client", lambda: SimpleNamespace(messages=SimpleNamespace(stream=stream)))
    messages = [{"role": "user", "content": "Draw it"}]
    with pl.charged_to(tmp_path):
        got = pl.claude_answer("claude-sonnet-5-5", "System", messages, max_tokens=24000, task="draw", doing="draw it")
        assert got is resp and sent[0] == {"model": "claude-sonnet-5-5", "max_tokens": 24000, "system": "System",
                                           "messages": messages, "thinking": {"type": "adaptive"}}
        resp.stop_reason = "refusal"
        with pytest.raises(RuntimeError, match="Claude declined to draw it"):
            pl.claude_answer("claude-sonnet-5-5", "System", messages, task="draw", doing="draw it")
        resp.stop_reason = "max_tokens"
        with pytest.raises(RuntimeError, match="cut off while trying to draw it"):
            pl.claude_answer("claude-sonnet-5-5", "System", messages, task="draw", doing="draw it")
    spent = pl.load_costs(tmp_path)
    assert len(spent) == 3 and spent[0]["task"] == "draw" and spent[0]["what"] == "Drawings for scenes", "paid even when refused"
    assert spent[0]["usd"] == pytest.approx((1200 * 2 + 5000 * 10) / 1_000_000)
    assert drawing.json_object('Sure.\n```json\n{"a": {"b": 1}}\n```') == {"a": {"b": 1}}
    for text, why in (("none", "holds no JSON object"), ("{oops}", "is not valid JSON")):
        with pytest.raises(ValueError, match=why):
            drawing.json_object(text)


def test_the_settings_keep_the_drawing_model_look_and_length(client):
    r = client.get("/api/status").get_json()["settings"]
    assert r["DRAWING_MODEL"] == "" and r["DRAWING_SECONDS"] == 4 and r["DRAWING_STYLE"].startswith("Flat, clean explainer")
    r = client.put("/api/settings", headers=H, json={"DRAWING_MODEL": " claude-opus-5-5 ", "DRAWING_SECONDS": 30,
                                                     "DRAWING_STYLE": "Chalk  on a blackboard."})
    assert r.status_code == 200, r.get_json()
    assert (pl.DRAWING_MODEL, pl.DRAWING_SECONDS, pl.DRAWING_STYLE) == ("claude-opus-5-5", 12.0, "Chalk on a blackboard.")
    assert pl.task_model("draw") == "claude-opus-5-5"
    moving = {"shapes": [{"type": "circle", "cx": 5, "cy": 5, "r": 3, "fill": "red", "to": {"cx": 50}}]}
    assert drawing.tidy_picture(moving)["seconds"] == 12, "a move's length when the drawing gives none"
    assert client.put("/api/settings", headers=H, json={"DRAWING_MODEL": "", "DRAWING_SECONDS": 4, "DRAWING_STYLE": ""}).status_code == 200
    assert pl.DRAWING_STYLE.startswith("Flat, clean explainer") and pl.task_model("draw") == pl.ANTHROPIC_MODEL
    names = [k for _, _, keys in pl.ASSIST_SETTING_SECTIONS for k in keys]
    assert {"DRAWING_MODEL", "DRAWING_STYLE", "DRAWING_SECONDS"} <= set(names)


def test_the_assistant_draws_a_scene_itself_and_can_undo_it(client, fakes, on):
    slug, P = new_project(client, "Drawing from chat topic")
    out = set_drawing(slug, scene=2, name="Three boxes", width=400, height=200, background="#ffffff",
                      shapes=STILL["shapes"], seconds=0, play="")
    assert out["done"] == "scene 2's drawing set to “Three boxes” (4 shapes)" and "run_action use_drawing" in out["next"]
    kept = pl.load_json(P / "script.json")["scenes"][1]["drawing"]
    assert kept["by"] == "claude" and kept["width"] == 400 and "seconds" not in kept
    assert "drawing “Three boxes” (4 shapes, not shown yet)" in tool(slug, "project_brief", project="")
    assert tool(slug, "scene_details", project="", scene=2)["script"]["drawing"]["shapes"][1]["arrow"] == "end"
    run_job(client, slug, action="use_drawing", scene=1)   # (what run_action use_drawing starts: free, no card)
    assert pl.load_manifest(P)[1]["provider"] == "Claude"
    assert "drawing “Three boxes” (4 shapes, shown)" in tool(slug, "project_brief", project="")
    # A move, at the settings' length unless given; then a drawing it cannot use says which shape is wrong
    moved = set_drawing(slug, scene=2, name="Lamp", width=0, height=0, background="", shapes=LAMP["shapes"],
                        seconds=0, play="hold")
    assert moved["done"] == "scene 2's drawing set to “Lamp” (4 shapes, 2 moving for 4 s) in place of “Three boxes”"
    kept = pl.load_json(P / "script.json")["scenes"][1]["drawing"]
    assert (kept["width"], kept["height"], kept["play"], kept["background"]) == (1600, 900, "hold", None)
    why = set_drawing(slug, bad=True, scene=2, name="Bad", width=0, height=0, background="",
                      shapes=[STILL["shapes"][0], {"type": "text", "x": 1, "y": 1, "text": ""}], seconds=0, play="")
    assert "The drawing cannot be used: Shape 2: text is 1 to 120 characters" in why
    assert tool(slug, "undo", project="", change=moved["change"])["undone"] == moved["change"]
    assert pl.load_json(P / "script.json")["scenes"][1]["drawing"]["name"] == "Three boxes"
    gone = set_drawing(slug, scene=2, name="", width=0, height=0, background="", shapes=[], seconds=0, play="")
    assert gone["done"] == "scene 2's drawing “Three boxes” removed" and "next" not in gone
    assert "drawing" not in pl.load_json(P / "script.json")["scenes"][1]
    assert "Scene 1 has no drawing to remove" in set_drawing(slug, bad=True, scene=1, name="", width=0, height=0,
                                                             background="", shapes=[], seconds=0, play="")


def test_the_assistant_is_told_when_to_draw(client, on):
    tools = {t["name"]: t for t in pl.assistant.assist_definitions()}
    assert "set_drawing" in tools and drawing.PICTURE_HELP in tools["set_drawing"]["description"]
    assert "Movement only when the narration describes something changing" in tools["set_drawing"]["description"]
    system = pl.assistant.ASSIST_SYSTEM
    assert "set_drawing" in system and "run_action use_drawing" in system and "look_at_visuals at the scene" in system
    assert "use_drawing" in pl.assistant.ASSIST_ACTIONS and "draw_scene" not in pl.assistant.ASSIST_ACTIONS
    assert pl.assistant.placed_note("use_drawing", {"scene": 1, "shot": 2}) == "Then shown as shot 2 of scene 2, beside its main visual"
