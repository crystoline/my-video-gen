"""Characters Claude draws (TASK-080): a drawing in simple shapes becomes a character rig whose parts line up as
drawn, turn about their joints, speak with a mouth and keep their poses; the Assistant draws one and storyboards it
walking, speaking and waving. Nothing is paid: the drawing is what Claude wrote."""
from __future__ import annotations

import json

import numpy as np
import pytest
from PIL import Image

import pipeline as pl
import webui as wu
from helpers import H
from test_assistant import on, tool, tool_error   # noqa: F401 (on is a fixture)
from test_editor import rgba_png, upload


def pip(**more) -> dict:
    """A small character in a 400 x 400 box: at CHARACTER_SIZE 400 one unit is one pixel."""
    spec = {"name": "Pip", "width": 400, "height": 400, "parts": [
        {"name": "body", "shapes": [{"type": "rect", "x": 100, "y": 150, "w": 200, "h": 200, "fill": "#ff8800"}]},
        {"name": "arm", "pivot": [295, 195], "parent": "body",
         "shapes": [{"type": "rect", "x": 290, "y": 180, "w": 100, "h": 30, "fill": "#ffaa44"}]},
        {"name": "head", "parent": "body", "pivot": [200, 160],
         "shapes": [{"type": "circle", "cx": 200, "cy": 100, "r": 60, "fill": "#ffd0a0", "stroke": "#222222", "width": 6}]},
        {"name": "mouth", "parent": "head",
         "shapes": [{"type": "line", "points": [[180, 120], [200, 130], [220, 120]], "smooth": True, "width": 4}],
         "mouth": {"small": [{"type": "ellipse", "cx": 200, "cy": 125, "rx": 10, "ry": 5, "fill": "#660000"}],
                   "open": [{"type": "ellipse", "cx": 200, "cy": 128, "rx": 14, "ry": 10, "fill": "#660000"}],
                   "round": [{"type": "circle", "cx": 200, "cy": 127, "r": 8, "fill": "#660000"}]}}],
        "poses": {"wave": {"arm": {"rot": -60}}, "jump": {"body": {"dy": -20}},
                  "step_a": {"arm": {"rot": 10}}, "step_b": {"arm": {"rot": -10}}}}
    spec.update(more)
    return spec


def animation(client, title: str) -> tuple[str, object]:
    r = client.post("/api/projects", json={"kind": "animation", "title": title, "canvas": "16:9"}, headers=H)
    slug = r.get_json()["slug"]
    return slug, pl.PROJECTS_DIR / slug


def test_a_drawing_is_checked_and_a_mistake_names_its_part_and_shape():
    body = {"name": "body", "shapes": [{"type": "rect", "x": 0, "y": 0, "w": 10, "h": 10, "fill": "red"}]}
    for spec, why in (
            ({"parts": []}, "parts is a list of 1 to 24"),
            ({"width": 10, "parts": [body]}, "width is a number from 50 to 4000"),
            ({"parts": [{"name": "body", "shapes": [{"type": "star"}]}]}, "Part 'body''s shape 1: type is one of"),
            ({"parts": [{"name": "body", "shapes": [{"type": "circle", "cx": 5, "cy": 5, "r": 3, "fill": "#zz0000"}]}]},
             "is not a colour"),
            ({"parts": [{"name": "body", "shapes": [{"type": "circle", "cx": 5, "cy": 5, "r": 3}]}]},
             "neither a fill nor an outline"),
            ({"parts": [{"name": "body", "shapes": [{"type": "polygon", "points": [[0, 0], [1, 1]], "fill": "red"}]}]},
             "points is a list of 3 to 200"),
            ({"parts": [body, dict(body)]}, "Two parts are called 'body'"),
            ({"parts": [dict(body, parent="tail")]}, "follows 'tail', which is not another part"),
            ({"parts": [dict(body, mouth={"small": body["shapes"], "open": body["shapes"]})]},
             "mouth gives the shapes of each of small, open, round"),
            ({"parts": [dict(body, mouth={k: body["shapes"] for k in ("small", "open", "round")}),
                        dict(body, name="beak", mouth={k: body["shapes"] for k in ("small", "open", "round")})]},
             "Only one part can be the mouth"),
            ({"parts": [body], "poses": {"flap": {"wing": {"rot": 20}}}}, "moves 'wing', which is not a part"),
            ({"parts": [body], "poses": {"rest": {"body": {"rot": 20}}}}, "cannot be a pose's name"),
            ({"parts": [body], "poses": {"spin": {"body": {"rot": 720}}}}, "rot is a number from -360 to 360")):
        with pytest.raises(ValueError, match=why.replace("(", r"\(").replace(")", r"\)")):
            pl.clean_drawing(spec)
    line = pl.clean_drawing({"parts": [{"name": "smile", "shapes": [{"type": "line", "points": [[0, 0], [10, 5]]}]}]})
    s = line["parts"][0]["shapes"][0]
    assert s["stroke"] == (0, 0, 0, 255) and s["width"] == 8.0, "a line is black, 1/100 of the box wide, unless told"
    assert (line["name"], line["width"], line["height"], line["poses"]) == ("Character", 600.0, 800.0, {})


def test_shapes_are_drawn_with_smooth_edges_blended_colours_and_nothing_around_them():
    d = pl.clean_drawing({"width": 100, "height": 100, "parts": [{"name": "ball", "shapes": [
        {"type": "circle", "cx": 50, "cy": 50, "r": 40, "fill": "#ff0000"},
        {"type": "ellipse", "cx": 50, "cy": 50, "rx": 10, "ry": 10, "fill": "#0000ff80"},
        {"type": "rect", "x": 45, "y": 5, "w": 10, "h": 10, "fill": "#00ff00", "rotate": 45}]}]})
    img = pl.render_shapes(d["parts"][0]["shapes"], (0, 0, 100, 100), 1.0)
    assert img.size == (100, 100) and img.mode == "RGBA"
    assert img.getpixel((0, 0))[3] == 0 and img.getpixel((50, 75)) == (255, 0, 0, 255)
    r, g, b, a = img.getpixel((50, 50))
    assert a == 255 and 120 < r < 135 and 120 < b < 135 and g == 0, "a see-through colour is blended over the red"
    alpha = np.asarray(img)[..., 3]
    assert ((alpha > 0) & (alpha < 255)).sum() > 50, "the edges are smooth, not jagged"
    assert img.getpixel((50, 10))[1] > 200, "a turned square stays where it was drawn"


def test_a_drawn_character_becomes_a_rig_whose_parts_line_up_as_drawn(client, monkeypatch):
    monkeypatch.setattr(pl, "CHARACTER_SIZE", 400)
    slug, p = animation(client, "Pip the drawn character")
    media = p / pl.EDITOR_DIR / "media"
    before = set(media.glob("*")) if media.exists() else set()
    r = client.post(f"/api/projects/{slug}/editor/draw", headers=H, json={"drawing": pip(parts=pip()["parts"] + [
        {"name": "tail", "parent": "nobody", "shapes": [{"type": "circle", "cx": 1, "cy": 1, "r": 1, "fill": "red"}]}])})
    assert r.status_code == 400 and "follows 'nobody'" in r.get_json()["error"]
    assert (set(media.glob("*")) if media.exists() else set()) == before, "a mistake leaves no files behind"
    r = client.post(f"/api/projects/{slug}/editor/draw", headers=H, json={"drawing": pip()})
    assert r.status_code == 200, r.get_json()
    out = r.get_json()
    rig = out["doc"]["assets"][out["asset"]]
    assert (rig["kind"], rig["name"], rig["width"], rig["height"]) == ("rig", "Pip", 400, 400)
    assert rig["meta"] == "Character rig · 4 parts · drawn by Claude" and rig["prov"]["ai"]["drawn"] is True
    body, arm, head, mouth = rig["parts"]
    assert [x["name"] for x in rig["parts"]] == ["body", "arm", "head", "mouth"]
    assert (body["x"], body["y"], body["w"], body["px"], body["py"], body.get("parent")) == (50.0, 62.5, 50.5, 50.0, 50.0, None)
    assert (arm["x"], arm["y"], arm["w"], arm["px"], arm["py"], arm["parent"]) == (85.0, 48.75, 25.5, 5.882, 50.0, body["id"])
    assert head["parent"] == body["id"] and mouth["parent"] == head["id"]
    assets = out["doc"]["assets"]
    assert (assets[body["asset"]]["width"], assets[body["asset"]]["height"]) == (202, 202)
    with Image.open(p / assets[body["asset"]]["file"]) as img:
        assert img.getpixel((101, 101)) == (255, 136, 0, 255) and img.getpixel((0, 0))[3] == 0
    sizes = {(assets[a]["width"], assets[a]["height"]) for a in (mouth["asset"], *mouth["shapes"].values())}
    assert set(mouth["shapes"]) == {"small", "open", "round"} and len(sizes) == 1, "the mouth's pictures share one box"
    assert rig["poses"]["wave"] == {arm["id"]: {"rot": -60.0, "dx": 0.0, "dy": 0.0}}
    assert rig["poses"]["jump"] == {body["id"]: {"rot": 0.0, "dx": 0.0, "dy": -5.0}}, "units become percent of the box"
    # Kept in the library for any video, with its poses and its mouth
    item = next(i for i in client.get("/api/library").get_json()["items"] if i["id"] == out["library"])
    assert item["kind"] == "rig" and set(item["poses"]) == {"wave", "jump", "step_a", "step_b"}
    assert [x["id"] for x in item["parts"] if x.get("shapes")] == [mouth["id"]]
    r = client.post(f"/api/projects/{slug}/editor/draw", headers=H, json={"drawing": pip(name="Pip 2"), "library": False})
    assert r.get_json()["library"] is None
    # On the timeline it shows, its arm turned in the wave pose
    doc = client.get(f"/api/projects/{slug}/editor").get_json()["doc"]
    doc["clips"].append({"id": "pip", "track": "char", "asset": out["asset"], "start": 0, "len": 30, "x": 50, "y": 50,
                         "scale": 100, "poses": [{"f": 0, "pose": "wave"}]})
    saved = client.put(f"/api/projects/{slug}/editor", headers=H, json={"doc": doc, "rev": doc["rev"]})
    assert saved.status_code == 200, saved.get_json()
    doc = saved.get_json()["doc"]
    frame = np.asarray(pl.render_frame(doc, 0, pl.CANVASES["16:9"], False, pl.Sources(p, doc)))
    orange = (np.abs(frame[..., 0].astype(int) - 255) < 8) & (np.abs(frame[..., 1].astype(int) - 136) < 8) & (frame[..., 2] < 8)
    assert orange.sum() > 1000, "the body is drawn"


def test_the_assistant_draws_a_character_and_storyboards_it_walking_speaking_and_waving(client, fakes, on, monkeypatch):
    monkeypatch.setattr(pl, "CHARACTER_SIZE", 400)
    ani, p = animation(client, "Pip goes for a walk")
    sky = upload(client, ani, rgba_png(), "sky.png", name="Sky").get_json()["asset"]
    spec = pip()
    bad = dict(spec, parts=[dict(spec["parts"][0], shapes=[{"type": "star"}])])
    text, failed = pl.run_tool(wu.ASSISTANT_HOST, ani, "draw_character", dict(bad, project=""))
    assert failed and "Part 'body''s shape 1: type is one of" in text
    text, failed = pl.run_tool(wu.ASSISTANT_HOST, ani, "draw_character", dict(spec, project=""))
    assert not failed, text
    out = json.loads(text)
    assert out["editor_changed"] == ani and out["speaks"] is True and out["library"]
    assert out["poses"] == ["jump", "step_a", "step_b", "wave"]
    assert out["done"] == "the edit: Pip drawn (4 parts, poses jump, step_a, step_b, wave)"
    pip_id = out["asset"]
    for bad_char, why in (({"asset": pip_id, "pose": "dance"}, "'dance' is not one of its poses"),
                          ({"asset": sky, "speaks": True}, "no mouth to speak with"),
                          ({"asset": sky, "pose": "wave"}, "only a character rig has poses")):
        assert why in tool_error(ani, "storyboard", project="", beats=[{"seconds": 2, "characters": [bad_char]}])
    assert "transition is one of" in tool_error(ani, "storyboard", project="", beats=[{"seconds": 2, "transition": "spin"}])
    beats = [{"seconds": 2, "background": {"asset": sky}, "narration": "Pip goes for a walk.",
              "characters": [{"asset": pip_id, "x": 10, "to_x": 90, "poses": ["step_a", "step_b"], "speaks": True}]},
             {"seconds": 1, "background": {"asset": sky}, "transition": "wipeleft",
              "characters": [{"library": out["library"], "pose": "wave", "preset": "bounce"}]}]
    story = tool(ani, "storyboard", project="", beats=beats)
    doc = client.get(f"/api/projects/{ani}/editor").get_json()["doc"]
    fps = pl.FPS
    walker, waver = [c for c in doc["clips"] if c["track"] == "char"]
    half = round(fps / 2)
    assert walker["poses"] == [{"f": f, "pose": ("step_a", "step_b")[i % 2], "ease": "ease_in_out"}
                               for i, f in enumerate(range(0, 2 * fps, half))]
    mouth = next(x["id"] for x in doc["assets"][pip_id]["parts"] if x.get("shapes"))
    assert walker["mouth"] == {"part": mouth} and walker["face"] and len(walker["kfs"]) == 2
    assert waver["poses"] == [{"f": 0, "pose": "wave", "ease": "ease_in_out"}] and waver["preset"] == "bounce"
    copied = doc["assets"][waver["asset"]]
    assert copied["kind"] == "rig" and copied["prov"]["library"] == out["library"] and waver["asset"] != pip_id
    first_bg, second_bg = [c for c in doc["clips"] if c["track"] == "bg"]
    assert "transition" not in first_bg or first_bg["transition"] is None
    assert second_bg["transition"] == {"effect": "wipeleft", "frames": half}
    assert story["to_make"] == [{"action": "editor_narrate", "scene": 0, "options": {
        "text": "Pip goes for a walk.", "name": "Beat 1", "place_at": 0.0, "place_len": 2.0, "captions": True}}]


def test_the_character_size_is_a_setting(client):
    assert client.put("/api/settings", headers=H, json={"CHARACTER_SIZE": 512}).status_code == 200
    assert pl.CHARACTER_SIZE == 512 and client.get("/api/status").get_json()["settings"]["CHARACTER_SIZE"] == 512
    client.put("/api/settings", headers=H, json={"CHARACTER_SIZE": 1024})
    assert pl.CHARACTER_SIZE == 1024


def test_a_character_size_out_of_range_is_named(monkeypatch):
    monkeypatch.setattr(pl, "CHARACTER_SIZE", 5000)
    assert any("CHARACTER_SIZE" in x for x in pl.settings_problems())
