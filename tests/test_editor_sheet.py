"""A sheet of characters cut into pictures (TASK-052): the figures found on a transparent or a plain sheet, the boxes
kept becoming pictures of their own with the sheet's credit, and the plain background cleared around each figure."""
from __future__ import annotations

import io

import numpy as np
import pytest
from PIL import Image, ImageDraw

import pipeline as pl
from helpers import H, run_job
from test_ai import fal  # noqa: F401  (the fake fal.ai: its queue, its storage and its files)
from test_editor import rgba_png, upload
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


def test_each_box_is_cut_out_of_a_busy_background_by_fal(client, fal, monkeypatch):
    """TASK-053: with AI, each box is cropped, uploaded and matted by fal.ai (one request each, its price
    recorded); the transparent results join the edit numbered after the sheet. A failure part-way keeps what was
    paid for and says so; the same boxes again send nothing, and a retry pays only for the boxes still to do."""
    monkeypatch.setattr(pl, "AI_REMOVE_BG_COST", 0.02)
    slug, p = animation(client, "Busy pack")
    aid = upload(client, slug, noise_png(), "pack.png", name="Pack.png").get_json()["asset"]
    boxes = [[0, 0, 100, 60], [100, 0, 100, 60], [0, 60, 200, 60]]
    e = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "editor_cut_sheet", "source": aid, "count": 3}).get_json()
    assert [(i["service"], i["what"], i["usd"]) for i in e["items"]] == [("fal.ai", "remove the background of 3 pictures", 0.06)]
    assert client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "editor_cut_sheet", "boxes": boxes[:1]}).get_json()["usd"] == 0.02
    for bad in ({"count": 0}, {"count": 25}, {"count": True}, {}):
        r = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "editor_cut_sheet", **bad})
        assert r.status_code == 400, bad
    # Refused before anything is sent
    for bad, words in (({"source": "nope", "boxes": boxes}, "Choose a picture"), ({"source": aid, "boxes": []}, "at least one box"),
                       ({"source": aid, "boxes": [[500, 0, 50, 50]]}, "Box 1 is too small or outside")):
        r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "editor_cut_sheet", **bad})
        assert r.status_code == 400 and words in r.get_json()["error"], (bad, r.get_json())
    assert fal.calls["posts"] == [] and fal.calls["uploads"] == []
    fal.state["result"] = {"image": {"url": "https://v3.fal.media/files/cut.png", "content_type": "image/png"}}
    monkeypatch.setattr(pl, "download", lambda u, dest: dest.write_bytes(rgba_png((64, 32))))
    j = run_job(client, slug, action="editor_cut_sheet", source=aid, boxes=boxes)
    assert len(fal.calls["uploads"]) == 3 and [d[:2] for _, _, d, _ in fal.calls["uploads"]] == [b"\xff\xd8"] * 3, "each box goes up once, as a JPEG"
    assert [(url, body["image_url"]) for url, _, body in fal.calls["posts"]] == [
        ("https://queue.fal.run/fal-ai/birefnet", f"https://v3.fal.media/files/uploaded{k}.jpg") for k in (1, 2, 3)]
    assert j["stage"] == {"name": "Removing the background of picture 3 of 3", "step": 3, "of": 3}
    doc = pl.load_document(p)
    cut = [k for k, a in doc["assets"].items() if ((a.get("prov") or {}).get("cutout") or {}).get("job") == j["id"]]
    assert [doc["assets"][k]["name"] for k in cut] == ["Pack · 1", "Pack · 2", "Pack · 3"] and aid in doc["assets"]
    a = doc["assets"][cut[0]]
    assert a["alpha"] is True and a["meta"] == "Transparent PNG · cut from Pack · background removed" and (p / a["file"]).is_file()
    assert a["prov"]["cut"] == {"from": aid, "box": [0, 0, 100, 60]}
    assert a["prov"]["cutout"] == {"model": "fal-ai/birefnet", "from": aid, "job": j["id"]}
    assert len(a["added"]) == 19 and a["added"][4] == "-" and a["added"][10] == "T", "stamped when it joined (the bin lists the newest first)"
    assert pl.validate_document(doc)["assets"][cut[0]]["added"] == a["added"]
    assert a["prov"]["text"].endswith(" · cut from Pack · background removed (fal.ai)") and "ai" not in a["prov"]
    spent = [c for c in pl.load_costs(p) if c.get("job") == j["id"]]
    assert len(spent) == 3 and sum(c["usd"] for c in spent) == pytest.approx(0.06)
    assert not list((p / "uploads").glob("sheet_*")), "the crops and results on the way are removed"
    # The same boxes again: they are in Project media already, so nothing is sent or paid for
    again = run_job(client, slug, "failed", action="editor_cut_sheet", source=aid, boxes=boxes)
    assert "All 3 boxes are already cut out with fal-ai/birefnet and in Project media" in again["error"]
    assert len(fal.calls["posts"]) == 3 and not [c for c in pl.load_costs(p) if c.get("job") == again["id"]]
    # A failure part-way: the picture already paid for is added, and the error says so
    boxes = [[0, 0, 50, 60], [50, 0, 50, 60], [100, 0, 90, 60]]
    calls = {"n": 0}

    def flaky(url, dest):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("connection reset")
        dest.write_bytes(rgba_png((64, 32)))

    monkeypatch.setattr(pl, "download", flaky)
    j2 = run_job(client, slug, "failed", action="editor_cut_sheet", source=aid, boxes=boxes)
    assert "Picture 2 of 3 could not be cut out (RuntimeError: connection reset)" in j2["error"]
    assert "the 1 before it was added to Project media" in j2["error"]
    doc = pl.load_document(p)
    assert [a["name"] for a in doc["assets"].values() if ((a.get("prov") or {}).get("cutout") or {}).get("job") == j2["id"]] == ["Pack · 4"]
    assert len([c for c in pl.load_costs(p) if c.get("job") == j2["id"]]) == 2, "the second box was matted, so it was paid for"
    assert not list((p / "uploads").glob("sheet_*"))
    # Retried: the box already cut out is skipped; the other two are sent, paid for and numbered on
    monkeypatch.setattr(pl, "download", lambda u, dest: dest.write_bytes(rgba_png((64, 32))))
    posts = len(fal.calls["posts"])
    j2b = run_job(client, slug, action="editor_cut_sheet", source=aid, boxes=boxes)
    assert len(fal.calls["posts"]) == posts + 2
    mine = [a for a in pl.load_document(p)["assets"].values() if ((a.get("prov") or {}).get("cutout") or {}).get("job") == j2b["id"]]
    assert [(a["name"], a["prov"]["cut"]["box"]) for a in mine] == [("Pack · 5", boxes[1]), ("Pack · 6", boxes[2])]
    assert len([c for c in pl.load_costs(p) if c.get("job") == j2b["id"]]) == 2
    # A failure on the first box adds nothing
    monkeypatch.setattr(pl, "download", lambda u, dest: (_ for _ in ()).throw(RuntimeError("gone")))
    j3 = run_job(client, slug, "failed", action="editor_cut_sheet", source=aid, boxes=[[0, 60, 100, 60]])
    assert "Picture 1 of 1 could not be cut out" in j3["error"] and "nothing was added" in j3["error"]
    # With AI visuals off the job is refused with the fix
    monkeypatch.setattr(pl, "AI_VISUALS", "off")
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "editor_cut_sheet", "source": aid, "boxes": boxes})
    assert r.status_code == 409 and "FAL_KEY" in r.get_json()["error"]


def test_an_ai_sheet_cut_out_with_ai_stays_ai_media(client, fal, monkeypatch):
    slug, p = animation(client, "AI pack")
    aid = upload(client, slug, noise_png(), "pack.png", name="Pack.png").get_json()["asset"]
    doc = client.get(f"/api/projects/{slug}/editor").get_json()["doc"]
    doc["assets"][aid]["prov"] = {"provider": "fal.ai", "chosen": "ai", "text": "AI-generated · fal.ai · Cartoon style",
                                  "ai": {"model": "fal-ai/flux-2-pro", "job": "old"}}
    assert client.put(f"/api/projects/{slug}/editor", json={"rev": doc["rev"], "doc": doc}, headers=H).status_code == 200
    fal.state["result"] = {"image": {"url": "https://v3.fal.media/files/cut.png"}}
    monkeypatch.setattr(pl, "download", lambda u, dest: dest.write_bytes(rgba_png((64, 32))))
    j = run_job(client, slug, action="editor_cut_sheet", source=aid, boxes=[[0, 0, 100, 60]])
    [a] = [a for a in pl.load_document(p)["assets"].values() if ((a.get("prov") or {}).get("cutout") or {}).get("job") == j["id"]]
    assert a["prov"]["chosen"] == "ai" and a["prov"]["ai"] == {"model": "fal-ai/flux-2-pro"}
