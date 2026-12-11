"""The eraser rubs part of a filled shape out (TASK-111): the shape stays one shape and keeps the eraser's ways as
its `cuts`, which the app's renderer leaves unpainted just where the drawing tool shows them gone. Nothing is paid."""
from __future__ import annotations

import json
import math
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

import pipeline as pl
from test_draw_tool import DISC, drawn, figure, kept
from test_drawing import animation
from videogen import drawing

ROOT = Path(pl.__file__).resolve().parent
# A red sheet, and a rub across it: the eraser was 40 wide, and the sheet's own box was this one
SHEET = {"type": "rect", "x": 100, "y": 100, "w": 200, "h": 100, "r": 0, "fill": "#ff0000", "stroke": None, "width": 0}
WAY = {"points": [[150, 130], [250, 170]], "width": 40, "box": [100, 100, 300, 200]}


def painted(shapes, W=400, H=300, t=0.0, **more):
    """A picture of these shapes on white paper, one pixel to a unit."""
    d = drawing.clean_picture({"width": W, "height": H, "shapes": shapes, **more})
    return np.asarray(drawing.picture_image(d, (W, H), t=t, paper=drawing.PICTURE_PAPER).convert("RGB")).astype(int)


def middles(W=400, H=300):
    """The middle of every pixel: (xs, ys)."""
    ys, xs = np.mgrid[0:H, 0:W] + 0.5
    return xs, ys


def away(xs, ys, pts):
    """How far each place is from a way (a run of points; one point is a dab)."""
    best = np.full(np.shape(xs), np.inf)
    for (ax, ay), (bx, by) in list(zip(pts, pts[1:])) or [(pts[0], pts[0])]:
        dx, dy = bx - ax, by - ay
        along = dx * dx + dy * dy
        t = np.clip(((xs - ax) * dx + (ys - ay) * dy) / along, 0, 1) if along else 0
        best = np.minimum(best, np.hypot(xs - ax - t * dx, ys - ay - t * dy))
    return best


def colour(img, rgb, slack=0):
    return (np.abs(img - np.array(rgb)) <= slack).all(axis=2)


def test_what_the_eraser_rubbed_out_of_a_filled_shape_is_left_unpainted():
    img = painted([dict(SHEET, cuts=[WAY])])
    xs, ys = middles()
    d = away(xs, ys, WAY["points"])
    inside = (xs > 102) & (xs < 298) & (ys > 102) & (ys < 198)
    red, white = colour(img, (255, 0, 0)), colour(img, (255, 255, 255))
    assert int((d < 18).sum()) > 4000 and white[d < 18].all(), "the eraser's way, with its round ends, is paper again"
    assert int((inside & (d > 22)).sum()) > 9000 and red[inside & (d > 22)].all(), "and the rest of the sheet is as it was"
    assert white[~((xs > 98) & (xs < 302) & (ys > 98) & (ys < 202))].all()
    assert (painted([SHEET]) == painted([dict(SHEET, cuts=[])])).all() and red[150, 110]
    # Resized one way and turned since it was rubbed: the hole is stretched and turned with it. A place of the
    # picture is turned back about the sheet's middle, then laid from the sheet's box onto the cut's.
    wide = dict(SHEET, x=150, y=200, w=400, rotate=30, cuts=[WAY])
    img = painted([wide], 700, 500)
    xs, ys = middles(700, 500)
    a = math.radians(-30)
    px = 350 + math.cos(a) * (xs - 350) - math.sin(a) * (ys - 250)
    py = 250 + math.sin(a) * (xs - 350) + math.cos(a) * (ys - 250)
    d = away(100 + (px - 150) / 2, 100 + (py - 200), WAY["points"])
    inside = (px > 153) & (px < 547) & (py > 203) & (py < 297)
    red, white = colour(img, (255, 0, 0)), colour(img, (255, 255, 255))
    assert int((d < 17).sum()) > 8000 and white[d < 17].all(), "twice as wide as it was rubbed, and no taller"
    assert int((inside & (d > 23)).sum()) > 20000 and red[inside & (d > 23)].all()
    # What lies behind shows through the hole as it is, also behind a see-through fill; the outline is rubbed too
    back = {"type": "rect", "x": 20, "y": 20, "w": 360, "h": 260, "r": 0, "fill": "#00ff00", "stroke": None, "width": 0}
    glass = dict(SHEET, fill="#ff000080", stroke="#0000ff", width=10, cuts=[{"points": [[60, 150], [140, 150]], "width": 30, "box": [100, 100, 300, 200]}])
    img = painted([back, glass])
    assert tuple(img[150, 100]) == (0, 255, 0) and tuple(img[150, 130]) == (0, 255, 0), "the outline and the fill, under the eraser"
    assert tuple(img[120, 100]) == (0, 0, 255), "the outline beside it"
    assert colour(img, (128, 127, 0), slack=2)[150, 200] and colour(img, (128, 127, 0), slack=2)[172, 130], "the fill, blended as ever"
    assert (img == painted([back, {k: v for k, v in glass.items() if k != "cuts"}]))[:, 170:].all(), "nothing else changed"
    # A circle and a shape of points have cuts as well
    ring = {"type": "circle", "cx": 200, "cy": 150, "r": 80, "fill": "#ff0000",
            "cuts": [{"points": [[200, 150]], "width": 60, "box": [120, 70, 280, 230]}]}
    img = painted([ring])
    assert tuple(img[150, 200]) == (255, 255, 255) and tuple(img[150, 225]) == (255, 255, 255) and tuple(img[150, 235]) == (255, 0, 0)
    kite = {"type": "polygon", "points": [[200, 40], [340, 150], [200, 260], [60, 150]], "fill": "#ff0000",
            "cuts": [{"points": [[60, 150], [340, 150]], "width": 20, "box": [60, 40, 340, 260]}]}
    img = painted([kite])
    assert tuple(img[150, 200]) == (255, 255, 255) and tuple(img[130, 200]) == (255, 0, 0) and tuple(img[170, 200]) == (255, 0, 0)


def refused(shape, words):
    with pytest.raises(ValueError) as e:
        drawing.clean_picture({"width": 400, "height": 300, "shapes": [shape]})
    assert words in str(e.value), str(e.value)


def test_cuts_are_checked_and_kept_with_the_shape():
    pic = {"name": "", "width": 400, "height": 300, "background": None, "shapes": [dict(SHEET, cuts=[WAY])], "by": "you"}
    assert drawing.tidy_picture(pic) == pic, "the script keeps them as the tool sends them"
    assert "cuts" not in drawing.tidy_picture(dict(pic, shapes=[dict(SHEET, cuts=[])]))["shapes"][0]
    assert drawing.clean_picture(pic)["shapes"][0]["cuts"] == [{"points": [(150.0, 130.0), (250.0, 170.0)], "width": 40.0, "box": (100.0, 100.0, 300.0, 200.0)}]
    # A mistake names the shape and the cut
    line = {"type": "line", "points": [[0, 0], [100, 100]], "stroke": "#000000", "width": 4}
    refused(dict(line, cuts=[WAY]), "Shape 1: only a rect, an ellipse, a circle or a polygon has cuts")
    refused({"type": "text", "x": 100, "y": 100, "text": "Sun", "cuts": [WAY]}, "only a rect, an ellipse, a circle or a polygon has cuts")
    refused(dict(SHEET, cuts=[WAY] * 65), "Shape 1: cuts is a list of up to 64 ways the eraser went")
    refused(dict(SHEET, cuts=WAY), "cuts is a list of up to 64 ways")
    refused(dict(SHEET, cuts=[[150, 130]]), "Shape 1's cut 1 is an object with points, width and box")
    refused(dict(SHEET, cuts=[dict(WAY, colour="#ffffff")]), "Shape 1's cut 1 is an object with points, width and box")
    refused(dict(SHEET, cuts=[WAY, dict(WAY, points=[])]), "Shape 1's cut 2: points is a list of 1 to 200 [x, y] pairs")
    refused(dict(SHEET, cuts=[dict(WAY, points=[[1, 2, 3]])]), "points is a list of 1 to 200 [x, y] pairs")
    refused(dict(SHEET, cuts=[dict(WAY, points=[[1, 2]] * 201)]), "points is a list of 1 to 200 [x, y] pairs")
    refused(dict(SHEET, cuts=[dict(WAY, points=[[1, "2"]])]), "Shape 1's cut 1's point 1 is a number from -800 to 1200")
    refused(dict(SHEET, cuts=[dict(WAY, points=[[1, 5000]])]), "is a number from -800 to 1200")
    refused(dict(SHEET, cuts=[dict(WAY, width=0)]), "Shape 1's cut 1's width is a number from 0.1 to 400")
    refused(dict(SHEET, cuts=[dict(WAY, box=[100, 100, 300])]), "box is [x0, y0, x1, y1], the shape's own box when it was rubbed")
    refused(dict(SHEET, cuts=[dict(WAY, box=[100, 100, 100, 200])]), "box is [x0, y0, x1, y1] with x1 past x0 and y1 past y0")
    assert len(drawing.clean_picture(dict(pic, shapes=[dict(SHEET, cuts=[WAY] * 64)]))["shapes"][0]["cuts"]) == 64
    # A part of a character keeps them too
    spec = figure()
    spec["parts"][0]["shapes"][0]["cuts"] = [{"points": [[200, 250]], "width": 50, "box": [100, 150, 300, 350]}]
    d = pl.clean_drawing(spec)
    assert d["parts"][0]["shapes"][0]["cuts"][0]["box"] == (100.0, 150.0, 300.0, 350.0)
    assert pl.tidy_drawing(d, "you")["parts"][0]["shapes"][0]["cuts"] == spec["parts"][0]["shapes"][0]["cuts"]
    # A shape that moves takes its cuts along: its `to` holds only what moves
    hole = {"points": [[300, 300]], "width": 40, "box": [250, 250, 350, 350]}
    slide = dict(DISC, shapes=[dict(DISC["shapes"][0], cuts=[hole])])
    assert drawing.tidy_picture(slide) == slide and slide["shapes"][0]["to"] == {"cx": 900}
    s = drawing.clean_picture(slide)["shapes"][0]
    assert s["to"]["cuts"] == s["cuts"] and s["to"]["cx"] == 900
    for t, cx in ((0.0, 300), (0.5, 600), (1.0, 900)):
        img = painted(slide["shapes"], 1600, 900, t, seconds=3, play="hold")
        assert tuple(img[300, cx]) == (255, 255, 255) and tuple(img[300, cx + 35]) == (255, 0, 0), f"the hole is in the disc's middle at {t}"
    # Placed anew by the Inspector (grown twice about its corner): the same cuts, laid onto the new box
    grown = drawing.placed_shape(drawing.tidy_picture(pic)["shapes"][0], 2.0, (100.0, 100.0), (50.0, 50.0))
    assert (grown["x"], grown["y"], grown["w"], grown["h"], grown["cuts"]) == (50, 50, 400, 200, [WAY])
    img = painted([grown], 500, 300)
    xs, ys = middles(500, 300)
    d = away(100 + (xs - 50) / 2, 100 + (ys - 50) / 2, WAY["points"])
    inside = (xs > 53) & (xs < 447) & (ys > 53) & (ys < 247)
    assert colour(img, (255, 255, 255))[d < 18].all() and colour(img, (255, 0, 0))[inside & (d > 22)].all()


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is not installed")
def test_the_tool_and_the_app_agree_on_what_a_rub_leaves():
    """The tool's eraser rubs three shapes (a sheet that is turned, and widened one way after the rub; a disc; a
    curved shape with an outline, turned after the rub), and tells for a grid of places whether something is painted
    there. The app paints the drawing the tool would save: at every place that is not on an edge it agrees."""
    code = """
import { toModel, fromModel, erased, settled, rubbedOut, fitted, turned, rawBox, centreOf, hits } from './webui/draw.js';
const rub = (s, way, r) => { way.forEach((p, k) => { s = erased(s, p, r, way[k - 1] || p)[0]; }); return settled(s); };
let sheet = rub({ type: 'rect', x: 120, y: 100, w: 260, h: 160, r: 0, fill: '#2563eb', stroke: '#111827', width: 8, rotate: 25 },
  [[80, 120], [220, 200], [300, 150], [420, 260]], 22);
sheet = fitted(sheet, rawBox(sheet), [120, 100, 510, 260]);   // half as wide again, after the rub
let disc = rub({ type: 'ellipse', cx: 720, cy: 200, rx: 150, ry: 110, fill: '#f97316', stroke: null, width: 0 }, [[720, 200]], 40);
disc = rub(disc, [[560, 120], [610, 200], [650, 260], [700, 330]], 15);
let blob = rub({ type: 'polygon', points: [[150, 420], [420, 400], [520, 560], [330, 660], [140, 600]], smooth: true, fill: '#22c55e', stroke: '#111827', width: 6 },
  [[100, 520], [300, 540], [560, 500]], 18);
blob = turned(blob, centreOf(blob), 15);
const dot = rub({ type: 'ellipse', cx: 880, cy: 560, rx: 30, ry: 30, fill: '#ef4444', stroke: null, width: 0 }, [[880, 560]], 40);
const shapes = [sheet, disc, blob], plain = shapes.map(({ cuts, ...rest }) => rest);
const m = toModel('picture', null);
m.width = 1000; m.height = 700; m.name = 'Rubbed';
m.parts[0].shapes.push(...shapes);
const marks = [];
for (let y = 3.5; y < 700; y += 7) for (let x = 3.5; x < 1000; x += 7) {
  const at = list => [[0, 0], [2.5, 0], [-2.5, 0], [0, 2.5], [0, -2.5]].map(([dx, dy]) => list.some(s => hits(s, x + dx, y + dy, 0)));
  const on = at(shapes), was = at(plain);
  if (on.every(v => v === on[0]) && was.every(v => v === was[0])) marks.push([x, y, on[0] ? 1 : 0, was[0] ? 1 : 0]);
}
console.log(JSON.stringify({ drawing: fromModel('picture', m), marks, cuts: shapes.map(s => s.cuts.length), left: shapes.map(rubbedOut), dot: rubbedOut(dot) }));
"""
    r = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    out, marks = got["drawing"], np.array(got["marks"])
    assert got["cuts"] == [1, 2, 1] and got["left"] == [False, False, False] and got["dot"] is True
    assert drawing.tidy_picture(out) == out, "what the tool saves is what the script keeps"
    assert [len(s["cuts"]) for s in out["shapes"]] == [1, 2, 1] and out["shapes"][0]["cuts"][0]["box"] == [120, 100, 380, 260]
    img = painted(out["shapes"], 1000, 700)
    ink = (np.abs(img - 255).max(axis=2) > 40)[marks[:, 1].astype(int), marks[:, 0].astype(int)]
    on, was = marks[:, 2] == 1, marks[:, 3] == 1
    counts = (len(marks), int(on.sum()), int((was & ~on).sum()))
    assert counts[0] > 13000 and counts[1] > 2800 and counts[2] > 700, f"places, places on the shapes, places rubbed out of them: {counts}"
    wrong = marks[ink != on]
    assert len(wrong) == 0, f"{len(wrong)} places differ, the first at {wrong[:5].tolist()}"
    # Rubbed out, the paint is gone and nothing else is: against the same shapes whole
    whole = painted([{k: v for k, v in s.items() if k != "cuts"} for s in out["shapes"]], 1000, 700)
    differs = (np.abs(whole - img).max(axis=2) > 40)[marks[:, 1].astype(int), marks[:, 0].astype(int)]
    assert (differs == (was & ~on)).all()


def test_a_picture_with_a_rub_is_kept_and_cut_out_with_its_hole(client, monkeypatch):
    monkeypatch.setattr(pl, "CHARACTER_SIZE", 400)
    slug, p = animation(client, "A rubbed disc")
    hole = {"points": [[300, 300]], "width": 40, "box": [250, 250, 350, 350]}
    r = drawn(client, slug, kind="picture", drawing=dict(DISC, shapes=[dict(DISC["shapes"][0], cuts=[hole])]))
    assert r.status_code == 200, r.get_json()
    out = r.get_json()
    a = out["doc"]["assets"][out["asset"]]
    assert (a["width"], a["height"], a["alpha"]) == (402, 402, True), "cut out around the whole disc, as before"
    with Image.open(p / a["file"]) as img:
        assert img.getpixel((201, 201))[3] == 0, "see-through where it was rubbed"
        assert img.getpixel((201, 60)) == (255, 0, 0, 255) and img.getpixel((201, 100)) == (255, 0, 0, 255)
        assert img.getpixel((201, 140))[3] == 0 and img.getpixel((2, 2))[3] == 0
    assert kept(client, slug, out["asset"]).get_json()["drawing"]["shapes"][0]["cuts"] == [hole], "the tool opens it with the rub"
    bad = drawn(client, slug, kind="picture", drawing=dict(DISC, shapes=[dict(DISC["shapes"][0], cuts=[dict(hole, width=0)])]))
    assert bad.status_code == 400 and "Shape 1's cut 1's width is a number" in bad.get_json()["error"]


def test_the_eraser_says_what_it_does():
    js = (ROOT / "webui" / "draw.js").read_text(encoding="utf-8")
    css = (ROOT / "webui" / "style.css").read_text(encoding="utf-8")
    assert 'id: "draw-whole"' in js and '"Remove whole shapes"' in js
    assert "Drag over a line or a shape to rub part of it out. Hold Shift to remove whole whatever the eraser touches." in js
    assert "Shift does the same while you hold it." in js and "The eraser rubs out what is on top" in js
    assert "hold Shift to remove it whole, or draw it again" in js
    assert ".draw-ring.whole" in css
    assert "cuts" not in drawing.PICTURE_HELP, "Claude draws whole shapes: cuts are the eraser's"
