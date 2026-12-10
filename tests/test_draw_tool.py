"""The drawing tool (TASK-101): what the creator draws by hand joins the edit as a see-through item, a backdrop
or a character in parts whose mouth the app opens; its drawing is kept, so the tool opens it again and draws it in
place; and the tool in the browser is held to the renderer's own curves and arrowheads. Nothing is paid."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageColor

import pipeline as pl
from helpers import H, new_project, project
from test_assistant import on, tool   # noqa: F401 (on is a fixture)
from test_drawing import animation, pip
from test_editor import rgba_png, upload
from videogen import drawing

ROOT = Path(pl.__file__).resolve().parent
VECTORS = json.loads((ROOT / "tests" / "vectors" / "draw.json").read_text(encoding="utf-8"))
SMILE = {"type": "line", "points": [[180, 120], [200, 130], [220, 120]], "smooth": True, "fill": None,
         "stroke": "#331100", "width": 4}
# A picture as the tool sends it: one disc, which would slide to the right in a scene
DISC = {"name": "Sun", "width": 1600, "height": 900, "background": None, "by": "you", "seconds": 3, "play": "hold",
        "shapes": [{"type": "ellipse", "cx": 300, "cy": 300, "rx": 50, "ry": 50, "fill": "#ff0000", "stroke": None,
                    "width": 0, "to": {"cx": 900}}]}


def figure(**more) -> dict:
    """A small character as the tool sends it, in a 400 x 400 box: at CHARACTER_SIZE 400 one unit is one pixel."""
    spec = {"name": "Dot", "width": 400, "height": 400, "by": "you", "parts": [
        {"name": "Body", "shapes": [{"type": "rect", "x": 100, "y": 150, "w": 200, "h": 200, "r": 0, "fill": "#2266ff",
                                     "stroke": None, "width": 0}]},
        {"name": "Arm", "parent": "Body", "pivot": [295, 195],
         "shapes": [{"type": "rect", "x": 290, "y": 180, "w": 100, "h": 30, "r": 0, "fill": "#88aaff", "stroke": None,
                     "width": 0}]},
        {"name": "Mouth", "parent": "Body", "mouth": "auto", "shapes": [SMILE]}]}
    spec.update(more)
    return spec


def drawn(client, slug, **body):
    return client.post(f"/api/projects/{slug}/editor/drawn", headers=H, json=body)


def kept(client, slug, aid):
    return client.get(f"/api/projects/{slug}/editor/drawn/{aid}")


def test_a_mouth_drawn_closed_is_opened_by_the_app():
    d = pl.clean_drawing(figure())
    mouth = d["parts"][2]
    assert mouth["auto"] and list(mouth["mouth"]) == ["small", "open", "round"]
    x0, y0, x1, y1 = pl.shapes_box([mouth["shapes"]])
    small, opened, rounded = (mouth["mouth"][k][0] for k in ("small", "open", "round"))
    for s in (small, opened, rounded):
        assert s["type"] == "ellipse" and (s["cx"], s["cy"]) == ((x0 + x1) / 2, (y0 + y1) / 2), "about the closed mouth's middle"
        assert s["stroke"] == (0x33, 0x11, 0, 255) and s["width"] == 4.0, "outlined as the mouth was drawn"
        assert s["fill"] == (*ImageColor.getrgb(pl.MOUTH_INSIDE), 255)
    assert small["ry"] < rounded["ry"] < opened["ry"] and rounded["rx"] < small["rx"] < opened["rx"]
    assert opened["rx"] == pytest.approx(0.44 * (x1 - x0))
    tidy = pl.tidy_drawing(d, "you")
    assert tidy["by"] == "you" and tidy["parts"][2]["mouth"] == "auto" and tidy["parts"][1]["pivot"] == [295, 195]
    assert pl.clean_drawing(tidy)["parts"][2]["mouth"] == mouth["mouth"], "kept as auto, it opens the same way again"
    # A mouth drawn with its three shapes keeps them; anything else is named
    drew = pl.clean_drawing(pip())["parts"][3]
    assert not drew["auto"] and isinstance(pl.tidy_drawing(pl.clean_drawing(pip()), "claude")["parts"][3]["mouth"], dict)
    with pytest.raises(ValueError, match="mouth gives the shapes of each of small, open, round"):
        pl.clean_drawing(figure(parts=[dict(figure()["parts"][2], mouth="wide")]))
    with pytest.raises(ValueError, match="Only one part can be the mouth"):
        pl.clean_drawing(figure(parts=[figure()["parts"][2], dict(figure()["parts"][2], name="Beak")]))


def test_a_character_drawn_by_hand_is_a_rig_of_the_creators_own(client, monkeypatch):
    monkeypatch.setattr(pl, "CHARACTER_SIZE", 400)
    slug, p = animation(client, "Dot the hand-drawn")
    assert client.get(f"/api/projects/{slug}/editor").get_json()["drawn"] == []
    r = drawn(client, slug, kind="character", drawing=figure())
    assert r.status_code == 200, r.get_json()
    out = r.get_json()
    rid, assets = out["asset"], out["doc"]["assets"]
    rig = assets[rid]
    assert (rig["kind"], rig["name"], rig["meta"]) == ("rig", "Dot", "Character rig · 3 parts · drawn by you")
    assert rig["prov"]["text"] == "Character rig · your drawing" and rig["prov"]["chosen"] == "upload"
    assert not rig["prov"].get("ai"), "nothing here is AI-made"
    body, arm, mouth = rig["parts"]
    assert [x["id"] for x in rig["parts"]] == ["p1", "p2", "p3"] and arm["parent"] == "p1" and mouth["parent"] == "p1"
    assert (arm["x"], arm["y"], arm["w"], arm["px"], arm["py"]) == (85.0, 48.75, 25.5, 5.882, 50.0), "it turns at its shoulder"
    assert set(mouth["shapes"]) == {"small", "open", "round"}, "the app drew the open mouth"
    for aid in (body["asset"], mouth["asset"], *mouth["shapes"].values()):
        prov = assets[aid]["prov"]
        assert (prov["provider"], prov["chosen"], prov["text"]) == ("Your drawing", "upload", "Your drawing · drawn in the app")
        assert not prov.get("ai") and assets[aid]["meta"] == "Part of Dot · drawn by you"
    with Image.open(p / assets[body["asset"]]["file"]) as img:
        assert img.getpixel((101, 101)) == (0x22, 0x66, 0xff, 255) and img.getpixel((0, 0))[3] == 0
    with Image.open(p / assets[mouth["shapes"]["open"]]["file"]) as img:
        middle = img.getpixel((img.width // 2, img.height // 2))
        assert middle == (*ImageColor.getrgb(pl.MOUTH_INSIDE), 255), "an open mouth, dark inside"
    assert out["drawn"] == [rid], "the rig can be opened in the tool again; its parts' pictures are not drawings of their own"
    # On the timeline it is the creator's own work, so the video does not say it uses AI media
    doc = out["doc"]
    doc["clips"].append({"id": "dot", "track": "char", "asset": rid, "start": 0, "len": 30, "x": 50, "y": 50, "scale": 100})
    saved = client.put(f"/api/projects/{slug}/editor", headers=H, json={"doc": doc, "rev": doc["rev"]})
    assert saved.status_code == 200, saved.get_json()
    assert pl.uses_ai_media(saved.get_json()["doc"], 0, 30) is False
    blue = np.asarray(pl.render_frame(saved.get_json()["doc"], 0, pl.CANVASES["16:9"], False, pl.Sources(p, saved.get_json()["doc"])))
    assert ((blue[..., 2] > 240) & (blue[..., 0] < 60)).sum() > 1000, "the body is drawn"
    # The tool gets it back as it was drawn: parts by their rig ids, the mouth still the app's to open
    back = kept(client, slug, rid).get_json()
    assert back["kind"] == "character" and back["drawing"]["by"] == "you" and back["drawing"]["name"] == "Dot"
    parts = back["drawing"]["parts"]
    assert [(x["id"], x["name"], x.get("parent")) for x in parts] == [("p1", "Body", None), ("p2", "Arm", "Body"), ("p3", "Mouth", "Body")]
    assert parts[2]["mouth"] == "auto" and parts[1]["pivot"] == [295, 195] and parts[0]["pivot"] == [200, 250]
    assert parts[0]["shapes"][0]["fill"] == "#2266ff"


def test_a_drawn_character_is_drawn_again_in_place(client, monkeypatch):
    monkeypatch.setattr(pl, "CHARACTER_SIZE", 400)
    slug, p = animation(client, "Dot drawn again")
    out = drawn(client, slug, kind="character", drawing=figure()).get_json()
    rid, doc = out["asset"], out["doc"]
    # In the Inspector since: a pose, the arm renamed and turning about its middle; a clip that waves and speaks
    rig = doc["assets"][rid]
    rig["poses"] = {"wave": {"p2": {"rot": -40, "dx": 0, "dy": 0}, "p3": {"rot": 5, "dx": 0, "dy": 0}}}
    rig["parts"][1].update(name="Right arm", px=50.0)
    doc["clips"].append({"id": "dot", "track": "char", "asset": rid, "start": 0, "len": 30, "x": 50, "y": 50, "scale": 100,
                         "poses": [{"f": 0, "pose": "wave"}], "mouth": {"part": "p3"}, "saved": "an-earlier-library-item"})
    saved = client.put(f"/api/projects/{slug}/editor", headers=H, json={"doc": doc, "rev": doc["rev"]})
    assert saved.status_code == 200, saved.get_json()
    rev = saved.get_json()["doc"]["rev"]
    back = kept(client, slug, rid).get_json()["drawing"]
    assert (back["parts"][1]["name"], back["parts"][1]["pivot"]) == ("Right arm", [340, 195]), "the Inspector's name and pivot come back"
    # Drawn again: the body recoloured, the mouth gone, a hat added
    again = dict(back, parts=[
        dict(back["parts"][0], shapes=[{"type": "rect", "x": 100, "y": 150, "w": 200, "h": 200, "fill": "#22aa44"}]),
        back["parts"][1],
        {"name": "Hat", "parent": "Body", "shapes": [{"type": "rect", "x": 150, "y": 120, "w": 100, "h": 30, "fill": "#222222"}]}])
    r = drawn(client, slug, kind="character", drawing=again, replace=rid)
    assert r.status_code == 200, r.get_json()
    out = r.get_json()
    assets = out["doc"]["assets"]
    rig = assets[rid]
    assert out["asset"] == rid and out["doc"]["rev"] > rev and out["drawn"] == [rid]
    assert [(x["id"], x["name"]) for x in rig["parts"]] == [("p1", "Body"), ("p2", "Right arm"), ("p4", "Hat")], "a part keeps its id; a new one never takes a lost one's"
    assert rig["parts"][2]["parent"] == "p1" and rig["parts"][1]["px"] == 50.0
    assert rig["poses"] == {"wave": {"p2": {"rot": -40.0, "dx": 0.0, "dy": 0.0}}}, "its poses stay, for the parts still there"
    assert rig["meta"] == "Character rig · 3 parts · drawn by you"
    clip = next(c for c in out["doc"]["clips"] if c["id"] == "dot")
    assert clip["asset"] == rid and clip["poses"][0]["pose"] == "wave", "its clip still waves"
    assert not clip.get("mouth") and not clip.get("saved"), "no mouth is left to move, and the library holds the earlier drawing"
    assert sum(1 for a in assets.values() if a["kind"] == "image") == 3, "the earlier parts' pictures left the edit"
    with Image.open(p / assets[rig["parts"][0]["asset"]]["file"]) as img:
        assert img.getpixel((101, 101)) == (0x22, 0xaa, 0x44, 255)
    back = kept(client, slug, rid).get_json()["drawing"]
    assert [x.get("id") for x in back["parts"]] == ["p1", "p2", "p4"] and back["by"] == "you"
    # A mouth drawn again takes over a clip's lost mouth; a mistake changes nothing
    doc = out["doc"]
    next(c for c in doc["clips"] if c["id"] == "dot")["mouth"] = {"part": "p4"}
    rev = client.put(f"/api/projects/{slug}/editor", headers=H, json={"doc": doc, "rev": doc["rev"]}).get_json()["doc"]["rev"]
    lips = dict(back, parts=[back["parts"][0], back["parts"][1], {"name": "Lips", "mouth": "auto", "shapes": [SMILE]}])
    out = drawn(client, slug, kind="character", drawing=lips, replace=rid).get_json()
    lips_id = next(x["id"] for x in out["doc"]["assets"][rid]["parts"] if x["name"] == "Lips")
    assert next(c for c in out["doc"]["clips"] if c["id"] == "dot")["mouth"]["part"] == lips_id == "p3"
    before = json.dumps(client.get(f"/api/projects/{slug}/editor").get_json()["doc"], sort_keys=True)
    bad = drawn(client, slug, kind="character", replace=rid, drawing=dict(lips, parts=[dict(lips["parts"][0], parent="Nobody")]))
    assert bad.status_code == 400 and "follows 'Nobody'" in bad.get_json()["error"]
    assert json.dumps(client.get(f"/api/projects/{slug}/editor").get_json()["doc"], sort_keys=True) == before
    # What was not drawn here cannot be opened or drawn again
    other = upload(client, slug, rgba_png(), "rover.png").get_json()["asset"]
    for kind, spec in (("character", figure()), ("picture", DISC)):
        bad = drawn(client, slug, kind=kind, drawing=spec, replace=other)
        assert bad.status_code == 400 and "was not drawn in the app" in bad.get_json()["error"], kind
    assert drawn(client, slug, kind="picture", drawing=DISC, replace=rid).status_code == 400, "a character is not a picture"
    for aid in (other, "nothing-of-the-kind"):
        r = kept(client, slug, aid)
        assert r.status_code == 400 and "was not drawn in the app" in r.get_json()["error"]


def test_a_character_claude_drew_opens_in_the_tool_and_stays_ai_made(client, monkeypatch):
    monkeypatch.setattr(pl, "CHARACTER_SIZE", 400)
    slug, p = animation(client, "Pip in the drawing tool")
    out = client.post(f"/api/projects/{slug}/editor/draw", headers=H, json={"drawing": pip(), "library": False}).get_json()
    rid = out["asset"]
    assert out["drawn"] == [rid]
    back = kept(client, slug, rid).get_json()
    assert back["kind"] == "character" and back["drawing"]["by"] == "claude"
    mouth = back["drawing"]["parts"][3]
    assert set(mouth["mouth"]) == {"small", "open", "round"} and mouth["mouth"]["open"][0]["ry"] == 10, "the mouth Claude drew is kept"
    back["drawing"]["parts"][0]["shapes"][0]["fill"] = "#00ff00"
    back["drawing"]["by"] = "you"   # (what the browser says does not count)
    r = drawn(client, slug, kind="character", drawing=back["drawing"], replace=rid)
    assert r.status_code == 200, r.get_json()
    assets = r.get_json()["doc"]["assets"]
    rig = assets[rid]
    assert rig["meta"] == "Character rig · 4 parts · drawn by Claude" and rig["prov"]["ai"]["drawn"] is True
    assert set(rig["poses"]) == {"wave", "jump", "step_a", "step_b"} and [x["id"] for x in rig["parts"]] == ["p1", "p2", "p3", "p4"]
    with Image.open(p / assets[rig["parts"][0]["asset"]]["file"]) as img:
        assert img.getpixel((101, 101)) == (0, 255, 0, 255)
    assert kept(client, slug, rid).get_json()["drawing"]["by"] == "claude"


def test_a_picture_drawn_by_hand_is_cut_out_or_a_backdrop(client, monkeypatch):
    monkeypatch.setattr(pl, "CHARACTER_SIZE", 400)
    slug, p = animation(client, "Things drawn by hand")
    r = drawn(client, slug, kind="picture", drawing=DISC)
    assert r.status_code == 200, r.get_json()
    out = r.get_json()
    aid = out["asset"]
    a = out["doc"]["assets"][aid]
    assert (a["kind"], a["alpha"], a["name"], a["width"], a["height"]) == ("image", True, "Sun", 402, 402), "cut out around the disc"
    assert a["meta"] == "Drawing · drawn in the app · 402×402" and a["prov"]["text"] == "Your drawing · drawn in the app"
    assert not a["prov"].get("ai") and out["drawn"] == [aid]
    with Image.open(p / a["file"]) as img:
        assert img.getpixel((201, 201)) == (255, 0, 0, 255) and img.getpixel((2, 2))[3] == 0
    back = kept(client, slug, aid).get_json()
    assert back["kind"] == "picture" and back["drawing"]["by"] == "you" and back["drawing"]["name"] == "Sun"
    assert "to" not in back["drawing"]["shapes"][0] and "seconds" not in back["drawing"], "an item is a still"
    # With a background it is a backdrop: the whole canvas, not see-through
    r = drawn(client, slug, kind="picture", drawing=dict(DISC, name="", background="#102030"))
    out = r.get_json()
    b = out["doc"]["assets"][out["asset"]]
    assert (b["alpha"], b["width"], b["height"], b["name"]) == (False, 1920, 1080, "Drawing")
    assert b["meta"] == "Backdrop · drawn in the app · 1920×1080" and sorted(out["drawn"]) == sorted([aid, out["asset"]])
    with Image.open(p / b["file"]) as img:
        assert img.convert("RGB").getpixel((5, 5)) == (16, 32, 48) and img.convert("RGB").getpixel((360, 360)) == (255, 0, 0)
    # Drawn again in place: the clip that shows it shows the new picture, and an earlier revision keeps its file
    doc = out["doc"]
    doc["clips"].append({"id": "sun", "track": "char", "asset": aid, "start": 0, "len": 30, "x": 50, "y": 50, "scale": 100,
                         "saved": "an-earlier-library-item"})
    assert client.put(f"/api/projects/{slug}/editor", headers=H, json={"doc": doc, "rev": doc["rev"]}).status_code == 200
    wide = dict(DISC, name="Blue pill", shapes=[dict(DISC["shapes"][0], fill="#0000ff", rx=100)])
    r = drawn(client, slug, kind="picture", drawing=wide, replace=aid)
    assert r.status_code == 200, r.get_json()
    out = r.get_json()
    a2 = out["doc"]["assets"][aid]
    assert out["asset"] == aid and a2["file"] != a["file"] and (p / a["file"]).exists()
    assert (a2["name"], a2["width"], a2["height"], a2["added"]) == ("Blue pill", 402, 202, a["added"])
    with Image.open(p / a2["file"]) as img:
        assert img.getpixel((201, 101)) == (0, 0, 255, 255)
    clip = next(c for c in out["doc"]["clips"] if c["id"] == "sun")
    assert clip["asset"] == aid and not clip.get("saved")
    assert kept(client, slug, aid).get_json()["drawing"]["shapes"][0]["rx"] == 100
    # A mistake is named and nothing is added
    count = len(out["doc"]["assets"])
    bad = drawn(client, slug, kind="picture", drawing=dict(DISC, shapes=[]))
    assert bad.status_code == 400 and "shapes is a list of 1 to 400" in bad.get_json()["error"]
    bad = drawn(client, slug, kind="picture", drawing=dict(DISC, shapes=[{"type": "text", "x": 1, "y": 1, "text": ""}]))
    assert bad.status_code == 400 and "Shape 1: text is 1 to 120 characters" in bad.get_json()["error"]
    assert len(client.get(f"/api/projects/{slug}/editor").get_json()["doc"]["assets"]) == count


def test_the_tools_colours_and_its_steady_pen_are_settings(client):
    s = client.get("/api/status").get_json()["settings"]
    assert s["DRAW_COLOURS"] == "" and s["DRAW_STEADY"] is True
    r = client.put("/api/settings", headers=H, json={"DRAW_COLOURS": " #111827   #ef4444 ", "DRAW_STEADY": False})
    assert r.status_code == 200, r.get_json()
    assert (pl.DRAW_COLOURS, pl.DRAW_STEADY) == ("#111827 #ef4444", False)
    s = client.get("/api/status").get_json()["settings"]
    assert s["DRAW_COLOURS"] == "#111827 #ef4444" and s["DRAW_STEADY"] is False
    assert client.put("/api/settings", headers=H, json={"DRAW_COLOURS": "", "DRAW_STEADY": True}).status_code == 200
    assert (pl.DRAW_COLOURS, pl.DRAW_STEADY) == ("", True)
    names = [k for _, _, keys in pl.ASSIST_SETTING_SECTIONS for k in keys]
    assert {"DRAW_COLOURS", "DRAW_STEADY", "DRAWING_MODEL"} <= set(names)


def test_the_renderer_answers_the_vectors_the_tool_is_held_to():
    assert len(VECTORS["spline"]) >= 4 and len(VECTORS["arrows"]) >= 5
    for c in VECTORS["spline"]:
        got = drawing._spline([tuple(q) for q in c["points"]], c["closed"])
        assert np.allclose(got, c["out"], atol=1e-6), c["name"]
    for c in VECTORS["arrows"]:
        line, heads = drawing.arrow_heads([tuple(q) for q in c["points"]], c["width"], c["arrow"])
        assert np.allclose(line, c["line"], atol=1e-6), c["name"]
        assert len(heads) == len(c["heads"]) and all(np.allclose(a, b, atol=1e-6) for a, b in zip(heads, c["heads"])), c["name"]


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is not installed")
def test_the_tool_in_the_browser_passes_the_same_vectors():
    r = subprocess.run(["node", "--test", str(ROOT / "webui" / "tests" / "draw.test.mjs")], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is not installed")
def test_what_the_tool_saves_is_what_the_app_keeps():
    code = """
import { FIGURE, toModel, fromModel, withEnd } from './webui/draw.js';
const scene = toModel('scene', null);
const box = { type: 'rect', x: 100, y: 100, w: 300, h: 200, r: 12, fill: '#3b82f6', stroke: '#111827', width: 6 };
scene.name = 'Box';
scene.parts[0].shapes.push(withEnd(box, { ...box, x: 900, rotate: 45, fill: null }),
  { type: 'line', points: [[50, 50], [400, 60.126]], fill: null, stroke: '#111827', width: 10, arrow: 'end' },
  { type: 'polygon', points: [[10, 10], [90, 20], [50, 80]], smooth: true, fill: '#22c55e80', stroke: null, width: 0 },
  { type: 'ellipse', cx: 700, cy: 500, rx: 80, ry: 40, fill: null, stroke: '#ef4444', width: 8, rotate: 30 },
  { type: 'text', x: 800, y: 80, text: 'It slides', size: 60, anchor: 'middle', fill: '#111827', stroke: null, width: 0 });
console.log(JSON.stringify({ figure: fromModel('character', toModel('character', { name: 'Figure', parts: FIGURE })), scene: fromModel('scene', scene) }));
"""
    r = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert drawing.tidy_picture(out["scene"]) == out["scene"], "the tool writes a scene's drawing just as the script keeps it"
    assert out["scene"]["shapes"][0]["to"] == {"x": 900, "rotate": 45, "fill": None} and out["scene"]["seconds"] == 4
    d = pl.clean_drawing(out["figure"])
    assert [x["name"] for x in d["parts"]] == ["Legs", "Body", "Left arm", "Right arm", "Head", "Mouth"]
    assert d["parts"][5]["auto"] and d["parts"][5]["parent"] == "Head" and d["parts"][2]["pivot"] == (178.0, 368.0)
    assert pl.tidy_drawing(d, "you")["parts"][5]["mouth"] == "auto"


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is not installed")
def test_what_the_eraser_leaves_and_what_was_locked_or_hidden_is_kept_like_any_shape():
    """(TASK-103) The eraser cuts a line into lines; a lock and a hide are the tool's own, for as long as it is open."""
    code = """
import { toModel, fromModel, erased } from './webui/draw.js';
const scene = toModel('scene', null);
const wave = { type: 'line', points: [[100, 300], [400, 420], [700, 300], [1000, 420], [1300, 300]], smooth: true, fill: null, stroke: '#111827', width: 12, arrow: 'end' };
scene.parts[0].shapes.push(...erased(wave, [700, 300], 40),
  { type: 'rect', x: 100, y: 500, w: 300, h: 200, r: 0, fill: '#92400e', stroke: null, width: 0, _lock: true },
  { type: 'ellipse', cx: 900, cy: 600, rx: 90, ry: 90, fill: '#facc15', stroke: null, width: 0, _hide: true });
console.log(JSON.stringify(fromModel('scene', scene)));
"""
    r = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert drawing.tidy_picture(out) == out, "what is left of a cut line is a line the script keeps as it is"
    assert [(s["type"], s.get("arrow")) for s in out["shapes"]] == [("line", None), ("line", "end"), ("rect", None), ("ellipse", None)]
    left, right = out["shapes"][:2]
    assert left["smooth"] and right["smooth"] and left["points"][0] == [100, 300] and right["points"][-1] == [1300, 300]
    assert left["points"][-1][0] < 660 < 740 < right["points"][0][0], "46 units either side of the eraser's middle are gone"
    assert all(len(s["points"]) <= pl.DRAW_MAX_POINTS for s in (left, right))
    assert not any(k.startswith("_") for s in out["shapes"] for k in s)
    # A mark that reaches the app all the same is dropped, not kept and not refused
    marked = dict(out, shapes=[dict(out["shapes"][2], _lock=True), dict(out["shapes"][3], _hide=True)])
    assert drawing.tidy_picture(marked)["shapes"] == out["shapes"][2:]


def test_the_assistant_knows_the_creator_can_draw(client, fakes, on):
    system = pl.assistant.ASSIST_SYSTEM
    assert "Draw it yourself" in system and "Draw in the Editor's media bin" in system
    slug, P = new_project(client, "Hand drawing topic")
    script = project(client, slug)["script"]
    script["scenes"][0]["drawing"] = dict(DISC, name="My sun")
    r = client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script})
    assert r.status_code == 200, r.get_json()
    assert "drawing “My sun” (drawn by the creator, 1 shapes, 1 moving, not shown yet)" in tool(slug, "project_brief", project="")
    script["scenes"][0]["drawing"] = dict(DISC, name="Its sun", by="claude")
    client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script})
    assert "drawing “Its sun” (1 shapes, 1 moving, not shown yet)" in tool(slug, "project_brief", project="")
