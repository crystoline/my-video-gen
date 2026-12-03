"""A sheet of characters cut into pictures (TASK-052): the figures found on a transparent or a plain sheet, the boxes
kept becoming pictures of their own with the sheet's credit, and the plain background cleared around each figure."""
from __future__ import annotations

import io

import numpy as np
import pytest
from PIL import Image, ImageDraw

import pipeline as pl
from helpers import H
from test_editor import upload
from test_editor_ui import animation

# The figures on the test sheet: (left, top, right, bottom), the right and bottom edges excluded
FIGURES = [(40, 44, 141, 201), (240, 60, 341, 201), (440, 60, 541, 201), (240, 230, 301, 281)]


def sheet_png(mode: str = "RGB") -> bytes:
    """A 600×300 sheet: three blue figures in a row (each with a white eye inside it, the first with a hat 4 px above
    its head), a fourth below the second, and a one-pixel speck in a corner; white or transparent around them."""
    img = Image.new(mode, (600, 300), (255, 255, 255) if mode == "RGB" else (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    blue = (30, 90, 160) + ((255,) if mode == "RGBA" else ())
    white = (255, 255, 255) + ((255,) if mode == "RGBA" else ())
    for x in (40, 240, 440):
        d.rectangle([x, 60, x + 100, 200], fill=blue)
        d.rectangle([x + 20, 80, x + 40, 100], fill=white)
    d.rectangle([40, 44, 140, 56], fill=blue)
    d.rectangle([240, 230, 300, 280], fill=blue)
    d.point((590, 290), fill=blue)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def noise_png() -> bytes:
    buf = io.BytesIO()
    Image.fromarray(np.random.default_rng(1).integers(0, 255, (120, 200, 3), dtype=np.uint8)).save(buf, "PNG")
    return buf.getvalue()


def holds(box, left, top, right, bottom, slack=16) -> bool:
    """The box holds the figure, with at most `slack` pixels to spare on each side."""
    x, y, w, h = box
    return 0 <= left - x <= slack and 0 <= top - y <= slack and 0 <= x + w - right <= slack and 0 <= y + h - bottom <= slack


@pytest.mark.parametrize("mode", ["RGB", "RGBA"])
def test_the_figures_on_a_sheet_are_found(client, mode):
    slug, p = animation(client, f"Sheet {mode}")
    aid = upload(client, slug, sheet_png(mode), "cast.png", name="Cast sheet.png").get_json()["asset"]
    r = client.get(f"/api/projects/{slug}/editor/sheet/{aid}")
    assert r.status_code == 200, r.get_json()
    found = r.get_json()
    assert (found["width"], found["height"]) == (600, 300)
    assert found["background"] == ("plain" if mode == "RGB" else "transparent")
    # Four boxes in reading order: the hat with its figure, the speck left out
    assert len(found["boxes"]) == 4, found["boxes"]
    for box, figure in zip(found["boxes"], FIGURES):
        assert holds(box, *figure), (box, figure)


def test_a_busy_picture_gets_no_boxes_and_other_media_is_refused(client):
    slug, p = animation(client, "Busy sheet")
    aid = upload(client, slug, noise_png(), "noise.png", name="Noise.png").get_json()["asset"]
    assert client.get(f"/api/projects/{slug}/editor/sheet/{aid}").get_json() == {"width": 200, "height": 120, "background": "busy", "boxes": []}
    r = client.get(f"/api/projects/{slug}/editor/sheet/nope")
    assert r.status_code == 400 and "Choose a picture" in r.get_json()["error"]
    # Its background is no plain colour, so it cannot be cleared; the boxes alone are cut
    r = client.post(f"/api/projects/{slug}/editor/sheet", json={"source": aid, "boxes": [[0, 0, 100, 60]], "clear_bg": True}, headers=H)
    assert r.status_code == 400 and "not one plain colour" in r.get_json()["error"]
    r = client.post(f"/api/projects/{slug}/editor/sheet", json={"source": aid, "boxes": [[0, 0, 100, 60]]}, headers=H)
    assert r.status_code == 200 and r.get_json()["doc"]["assets"][r.get_json()["assets"][0]]["meta"] == "Image · cut from Noise · 100×60"


def test_the_boxes_become_pictures_with_the_sheets_credit_and_a_cleared_background(client):
    slug, p = animation(client, "Cut a sheet")
    aid = upload(client, slug, sheet_png(), "cast.png", name="Cast sheet.png").get_json()["asset"]
    boxes = client.get(f"/api/projects/{slug}/editor/sheet/{aid}").get_json()["boxes"]
    doc = client.get(f"/api/projects/{slug}/editor").get_json()["doc"]
    sheet_prov = doc["assets"][aid]["prov"]
    r = client.post(f"/api/projects/{slug}/editor/sheet", json={"source": aid, "boxes": boxes[:2], "clear_bg": True}, headers=H)
    assert r.status_code == 200, r.get_json()
    new, after = r.get_json()["assets"], r.get_json()["doc"]
    assert len(new) == 2 and after["rev"] == doc["rev"] + 1 and aid in after["assets"], "one revision; the sheet stays"
    assert len(after["clips"]) == len(doc["clips"]), "the pictures wait in Project media"
    a = after["assets"][new[0]]
    assert [after["assets"][k]["name"] for k in new] == ["Cast sheet · 1", "Cast sheet · 2"]
    assert a["kind"] == "image" and a["alpha"] is True and a["file"] == f"editor/media/{new[0]}.png" and (p / a["file"]).is_file()
    assert a["meta"] == f"Transparent PNG · cut from Cast sheet · {boxes[0][2]}×{boxes[0][3]}"
    assert a["prov"]["provider"] == sheet_prov["provider"] and a["prov"]["text"] == f"{sheet_prov['text']} · cut from Cast sheet"
    assert a["prov"]["cut"] == {"from": aid, "box": boxes[0]}
    with Image.open(p / a["file"]) as img:
        assert img.size == (boxes[0][2], boxes[0][3])
        px = np.asarray(img.convert("RGBA"))
    x, y = boxes[0][:2]
    assert px[2, 2, 3] == 0, "the white around the figure is transparent"
    assert px[150 - y, 100 - x, 3] == 255 and tuple(px[150 - y, 100 - x, :3]) == (30, 90, 160), "the figure stays"
    assert px[90 - y, 70 - x, 3] == 255 and tuple(px[90 - y, 70 - x, :3]) == (255, 255, 255), "a white eye inside it stays"
    assert px[50 - y, 90 - x, 3] == 255, "and so does its hat"
    # Without clearing, the box as it is; the numbering goes on from the pictures cut before
    r = client.post(f"/api/projects/{slug}/editor/sheet", json={"source": aid, "boxes": [[0, 0, 300.4, 150]]}, headers=H)
    b = r.get_json()["doc"]["assets"][r.get_json()["assets"][0]]
    assert (b["name"], b["alpha"], b["meta"]) == ("Cast sheet · 3", False, "Image · cut from Cast sheet · 300×150")
    assert b["prov"]["cut"] == {"from": aid, "box": [0, 0, 300, 150]}
    # Refused before anything is written
    media = sorted((p / "editor" / "media").glob("*.png"))
    for body, words in (({"source": aid, "boxes": []}, "at least one box"),
                        ({"source": aid}, "at least one box"),
                        ({"source": aid, "boxes": [[0, 0, 4, 4]]}, "Box 1 is too small"),
                        ({"source": aid, "boxes": [[0, 0, 50, 50], [700, 0, 50, 50]]}, "Box 2 is too small or outside the picture"),
                        ({"source": aid, "boxes": [[0, 0, "a", 9]]}, "Box 1 is not [x, y, width, height]"),
                        ({"source": aid, "boxes": [[0, 0, True, 9]]}, "Box 1 is not"),
                        ({"source": aid, "boxes": [[0, 0, 50]]}, "Box 1 is not"),
                        ({"source": aid, "boxes": [[0, 0, 50, 50]] * 25}, "At most 24 boxes"),
                        ({"source": "nope", "boxes": [[0, 0, 50, 50]]}, "Choose a picture")):
        r = client.post(f"/api/projects/{slug}/editor/sheet", json=body, headers=H)
        assert r.status_code == 400 and words in r.get_json()["error"], (body, r.get_json())
    assert sorted((p / "editor" / "media").glob("*.png")) == media


def test_a_transparent_sheet_keeps_its_transparency_and_an_ai_sheet_stays_ai(client):
    slug, p = animation(client, "Transparent sheet")
    aid = upload(client, slug, sheet_png("RGBA"), "cast.png", name="Cast.png").get_json()["asset"]
    doc = client.get(f"/api/projects/{slug}/editor").get_json()["doc"]
    doc["assets"][aid]["prov"] = {"provider": "fal.ai", "chosen": "ai", "text": "AI-generated · fal.ai · Cartoon style",
                                  "ai": {"model": "fal-ai/flux-2-pro", "job": "old"}}
    assert client.put(f"/api/projects/{slug}/editor", json={"rev": doc["rev"], "doc": doc}, headers=H).status_code == 200
    r = client.post(f"/api/projects/{slug}/editor/sheet", json={"source": aid, "boxes": [[30, 30, 130, 180]], "clear_bg": True}, headers=H)
    a = r.get_json()["doc"]["assets"][r.get_json()["assets"][0]]
    assert a["alpha"] is True and a["name"] == "Cast · 1"
    assert a["prov"]["chosen"] == "ai" and a["prov"]["ai"] == {"model": "fal-ai/flux-2-pro"}, "an AI still cut up is still AI media"
    with Image.open(p / a["file"]) as img:
        px = np.asarray(img.convert("RGBA"))
    assert px[0, 0, 3] == 0 and px[150 - 30, 100 - 30, 3] == 255


def test_clearing_a_large_box_holds_back_at_a_thin_outline():
    """A box above SHEET_CLEAR_PIXELS has its background found on a reduced copy; a one-pixel outline still keeps
    the white inside the figure."""
    img = Image.new("RGBA", (1800, 1300), (255, 255, 255, 255))
    d = ImageDraw.Draw(img)
    d.rectangle([300, 300, 1500, 1000], outline=(0, 0, 0, 255), width=1)   # a white figure drawn with a thin line
    out = np.asarray(pl._clear_edge_colour(img, np.array([255, 255, 255])))
    assert out[10, 10, 3] == 0 and out[650, 900, 3] == 255 and out[300, 900, 3] == 255
