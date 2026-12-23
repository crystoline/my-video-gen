"""What the app makes, made at an export's size (TASK-141, docs/HIDEF_PLAN.md D3 to D5): a chart drawn again from
its kept numbers, a drawing and each part of a drawn character from their kept shapes, each kept for its size beside
the edit, which never changes; kept data used only where it draws the picture the edit shows; what is scaled up said
before the export starts; and a 3D scene rendered at the export's size on request, on the renders' queue with its
Stop, the export following by itself. Blender's run is the stand-in of test_scene3d_edit, but for the last test,
which renders a few small frames with the real one. Nothing is paid."""
from __future__ import annotations

import json
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageChops

import pipeline as pl
import webui as wu
from helpers import H, REAL_BLENDER, job, needs_blender, needs_ffmpeg, png_bytes, project, run_job, wait
from test_assistant import on, tool   # noqa: F401 (on is a fixture)
from test_charts import BASE
from test_draw_tool import DISC, drawn, figure
from test_drawing import animation
from test_editor import rgba_png, upload
from test_editor_chart import chart
from test_editor_export import edge, frame_of, near
from test_scene3d_edit import blender, character, place, scene, shot   # noqa: F401 (blender is a fixture)
from videogen import sized

SMALL = {"16:9": (640, 360), "9:16": (360, 640)}
NONE_DRAWN = {"chart": 0, "drawing": 0, "character": 0}


def put(client, slug, doc) -> dict:
    r = client.put(f"/api/projects/{slug}/editor", json={"doc": doc, "rev": doc["rev"]}, headers=H)
    assert r.status_code == 200, r.get_json()
    return r.get_json()["doc"]


def shown_in(client, slug, *clips) -> dict:
    """The edit with these clips on its timeline (each: an asset, its track, its start and length, its pose)."""
    doc = client.get(f"/api/projects/{slug}/editor").get_json()["doc"]
    doc["clips"] = [{"id": f"c{n}", **c} for n, c in enumerate(clips, 1)]
    return put(client, slug, doc)


def estimate(client, slug, **asked) -> dict:
    r = client.post(f"/api/projects/{slug}/estimate", json={"action": "editor_export", **asked}, headers=H)
    assert r.status_code == 200, r.get_json()
    return r.get_json()["export"]


def exports(client, slug) -> list[dict]:
    return client.get(f"/api/projects/{slug}/editor/exports").get_json()


def far(a, b, side: int = 240) -> int:
    """How far apart two pictures are once each is `side` pixels wide: the largest difference of any pixel there
    (what they show and where, whatever their sizes and however sharp each is)."""
    size = (side, max(1, round(side * a.height / a.width)))
    small = [x.convert("RGB").resize(size, Image.LANCZOS) for x in (a, b)]
    return max(hi for _lo, hi in ImageChops.difference(*small).getextrema())


def blue_box(picture) -> list[int]:
    """The box around the blue of a frame (Dot's body and arm)."""
    px = np.asarray(picture.convert("RGB")).astype(np.int16)
    ys, xs = np.nonzero((px[..., 2] > 200) & (px[..., 0] < 160))
    return [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]


def frame(p, doc, size) -> Image.Image:
    return Image.fromarray(np.asarray(pl.render_frame(doc, 0, size, False, pl.Sources(p, doc))))


def sized_files(p) -> list[str]:
    folder = sized.sized_dir(p)
    return sorted(f.name for f in folder.iterdir() if f.suffix != ".json") if folder.is_dir() else []


def test_two_pictures_are_the_same_when_no_block_of_them_differs():
    a = Image.new("RGB", (320, 180), (10, 20, 30))
    assert sized.same_picture(a, a.copy()) and sized.apart(a, a.copy()) == 0
    noise = np.asarray(a).astype(np.int16) + np.random.default_rng(3).integers(-8, 9, (180, 320, 3))
    assert sized.same_picture(a, Image.fromarray(noise.clip(0, 255).astype(np.uint8))), "an encoding's noise is the same picture"
    marked = a.copy()
    marked.paste((250, 250, 250), (100, 100, 108, 116))   # (a stroke of a letter: half a block)
    assert not sized.same_picture(a, marked) and sized.apart(a, marked) > 50
    assert not sized.same_picture(a, a.resize((160, 90))), "another size is another picture"
    clear = Image.new("RGBA", (320, 180), (10, 20, 30, 0))
    assert not sized.same_picture(clear, Image.new("RGB", (320, 180), (200, 200, 200))), "transparency counts as colour does"
    faint = clear.copy()
    faint.paste((35, 103, 255, 64), (5, 0, 6, 180))   # (a quarter of a pixel of an edge, in the shape's full colour)
    assert sized.apart(clear, faint) < 8, "a faint edge is a faint difference, whatever colour it has"
    tiny = Image.new("RGBA", (3, 9), (1, 2, 3, 255))
    assert sized.same_picture(tiny, tiny.copy()), "a picture smaller than a block is one block"
    assert [sized.export_scale("16:9", level) for level in (None, "1080p", "1440p", "4K")] == [1, 1, Fraction(4, 3), 2]
    assert sized._grown((99, 149, 301, 351), Fraction(4, 3)) == (132, 199, 401, 468) and sized._grown((0, 0, 1, 1), 2) == (0, 0, 2, 2)


def test_a_still_chart_is_drawn_again_at_the_exports_size_and_kept_for_it(client):
    slug, p = animation(client, "A chart at 4K")
    aid = chart(client, slug, chart={**BASE, "animate": False}).get_json()["asset"]
    doc = shown_in(client, slug, {"track": "bg", "asset": aid, "start": 0, "len": 90})
    small, saved = doc["assets"][aid], pl.load_document(p)
    assert (small["kind"], small["width"], small["height"]) == ("image", 1920, 1080)
    # Asked before anything is made (the dialog's estimate): it will be drawn at the size, and nothing is made yet
    parts = pl.export_parts(p, doc, "16:9", "2160p", 0, 90)
    assert parts["drawn"] == {**NONE_DRAWN, "chart": 1} and parts["pending"] == {aid} and parts["scaled"] == []
    waiting = parts["document"]["assets"][aid]
    assert (waiting["file"], waiting["width"], waiting["height"]) == (small["file"], 3840, 2160) and sized_files(p) == []
    # The export's document: the chart points at its picture drawn at 3840×2160; the edit is as it was
    big, report = pl.sized_document(p, doc, "16:9", "2160p", 0, 90)
    a = big["assets"][aid]
    assert report["drawn"] == {**NONE_DRAWN, "chart": 1} and report["made"] == 1 and report["pending"] == set()
    assert a["file"].startswith("editor/cache/sized/") and a["file"].endswith(".png") and (a["width"], a["height"]) == (3840, 2160)
    assert {k: v for k, v in a.items() if k not in ("file", "width", "height")} == {k: v for k, v in small.items() if k not in ("file", "width", "height")}
    assert doc["assets"][aid] == small and pl.load_document(p) == saved and big["clips"] == doc["clips"], "the edit itself does not change"
    with Image.open(p / a["file"]) as img:
        large = img.convert("RGB")
    with Image.open(p / small["file"]) as img:
        own = img.convert("RGB")
    whole = (0, 0, 3840, 2160)
    drew, up = edge(large, whole), edge(own.resize((3840, 2160), Image.BICUBIC), whole)
    print(f"a chart at 4K: drawn {drew:.1f}, the 1080p chart scaled up {up:.1f}; apart {far(large, own)}")
    assert large.size == (3840, 2160) and far(large, own) < 70, "the same chart, laid out the same way (its edges are sharper)"
    assert drew > 1.2 * up, "its lettering and its bars are drawn at the size, not scaled up"
    assert pl.scaled_up(p, big, (3840, 2160), 0, 90) == []
    # Asked again, nothing is made; each size keeps its own (D5); at 1080p the document is the edit's own
    again, report = pl.sized_document(p, doc, "16:9", "2160p", 0, 90)
    assert again["assets"][aid] == a and report["made"] == 0 and len(sized_files(p)) == 1
    mid, report = pl.sized_document(p, doc, "16:9", "1440p", 0, 90)
    m = mid["assets"][aid]
    assert (m["width"], m["height"]) == (2560, 1440) and report["made"] == 1 and m["file"] != a["file"] and len(sized_files(p)) == 2
    with Image.open(p / m["file"]) as img:
        assert img.size == (2560, 1440)
    plain, report = pl.sized_document(p, doc, "16:9", "1080p", 0, 90)
    assert plain is doc and report["drawn"] == NONE_DRAWN and report["made"] == 0
    # Only what the export's frames show is made; a clip that ended just before them may still fade out there
    _, report = pl.sized_document(p, doc, "16:9", "2160p", 300, 400)
    assert report["drawn"] == NONE_DRAWN
    _, report = pl.sized_document(p, doc, "16:9", "2160p", 100, 160)
    assert report["drawn"] == {**NONE_DRAWN, "chart": 1}
    # Drawn again in place with other numbers: the kept numbers are the new chart's. A revision from before still
    # shows the earlier picture, which those numbers do not draw: it is left as it is, and named as scaled up
    r = chart(client, slug, chart={**BASE, "animate": False, "items": [{"label": "Venus", "value": 108}, {"label": "Jupiter", "value": 778}]},
              replace=aid)
    assert r.status_code == 200, r.get_json()
    new = pl.load_document(p)
    assert new["assets"][aid]["file"] != small["file"] and (p / small["file"]).is_file()
    old, report = pl.sized_document(p, doc, "16:9", "2160p", 0, 90)
    assert old["assets"][aid] == small and report["drawn"] == NONE_DRAWN and report["made"] == 0
    assert pl.scaled_up(p, old, (3840, 2160), 0, 90) == [
        {"id": aid, "name": small["name"], "kind": "chart", "width": 1920, "height": 1080, "by": 2.0}]
    now, report = pl.sized_document(p, new, "16:9", "2160p", 0, 90)
    assert report["drawn"] == {**NONE_DRAWN, "chart": 1} and report["made"] == 1
    with Image.open(p / now["assets"][aid]["file"]) as img, Image.open(p / new["assets"][aid]["file"]) as own:
        print(f"another chart: apart {far(img, large)}; the new chart at both sizes: apart {far(img, own)}")
        assert img.size == (3840, 2160) and far(img, own) < 70 and far(img, large) > 120, "the new chart, not the earlier one"


@needs_ffmpeg
def test_a_chart_that_builds_is_made_again_as_a_clip_and_the_export_shows_it(client, monkeypatch, tmp_path):
    monkeypatch.setattr(pl, "CANVASES", SMALL)
    monkeypatch.setattr(pl, "timed_exports", lambda: [])
    slug, p = animation(client, "A chart clip at twice the size")
    out = chart(client, slug, chart={**BASE, "seconds": 1}, length=2).get_json()
    aid = out["asset"]
    small = out["doc"]["assets"][aid]
    assert (small["kind"], small["width"], small["height"], small["frames"]) == ("video", 640, 360, 60)
    doc = shown_in(client, slug, {"track": "bg", "asset": aid, "start": 0, "len": 60})
    # The estimate: the clip is drawn again at the size, which takes its own time, and nothing is scaled up
    est = estimate(client, slug, size="4K")
    assert (est["width"], est["height"], est["todo"], est["drawn"]) == (1280, 720, 60, {**NONE_DRAWN, "chart": 1})
    assert est["draw_seconds"] > 0 and est["seconds"] >= est["draw_seconds"] and est["scaled"] == [] and sized_files(p) == []
    assert (est["scenes3d"]["shown"], est["scenes3d"]["todo"]) == (0, [])
    plain = estimate(client, slug)
    assert plain["drawn"] == NONE_DRAWN and plain["draw_seconds"] == 0 and plain["scenes3d"] is None and plain["scaled"] == []
    run_job(client, slug, action="editor_export", layout="16:9", size="1080p")
    done = run_job(client, slug, action="editor_export", layout="16:9", size="4K")
    assert any("At 1280x720: 1 chart(s), drawing(s) and drawn character(s) are drawn at this size (1 file(s) made now)" in line
               for line in done["lines"])
    records = {e["size"]: e for e in exports(client, slug)}
    assert (records["2160p"]["drawn"], records["2160p"]["scenes3d"]) == (1, 0) and "drawn" not in records["1080p"]
    # The larger clip: the same frames at twice the size, its last one the whole chart drawn at that size
    [name] = sized_files(p)
    clip = sized.sized_dir(p) / name
    assert name.endswith(".mp4") and pl.video_frames(clip) == 60 and pl.probe_media(clip)["width"] == 1280
    whole = pl.chart_painter(pl.read_chart(p, aid)["chart"], (1280, 720), p)(1.0).convert("RGB")
    assert sized.same_picture(frame_of(clip, 59, tmp_path / "last.png"), whole)
    assert pl.load_document(p)["assets"][aid] == small, "the edit shows its own clip as before"
    # ... and the export shows it: what the 1080p export shows, sharper than that export scaled up
    frames = {level: frame_of(p / "editor" / "exports" / e["id"] / "video.mp4", 59, tmp_path / f"{level}.png")
              for level, e in records.items()}
    box = (0, 0, 1280, 720)
    drew, up = edge(frames["2160p"], box), edge(frames["1080p"].resize((1280, 720), Image.BICUBIC), box)
    print(f"a chart clip at twice the size: drawn {drew:.1f}, the smaller export scaled up {up:.1f}; "
          f"the export's frame and the chart drawn at the size: apart {sized.apart(frames['2160p'], whole)}")
    assert frames["2160p"].size == (1280, 720) and sized.apart(frames["2160p"], whole) < 30 and drew > 1.2 * up
    again = estimate(client, slug, size="4K")
    assert (again["todo"], again["draw_seconds"]) == (0, 0), "the picture and the larger clip are kept"


def test_a_drawing_is_drawn_again_from_its_shapes_cut_out_or_a_backdrop(client, monkeypatch):
    monkeypatch.setattr(pl, "CHARACTER_SIZE", 400)
    slug, p = animation(client, "Drawings at a larger size")
    sun = drawn(client, slug, kind="picture", drawing=DISC).get_json()["asset"]
    sky = drawn(client, slug, kind="picture", drawing=dict(DISC, name="Sky", background="#102030")).get_json()["asset"]
    photo = upload(client, slug, png_bytes(size=(1600, 900)), "photo.png", name="Photo").get_json()["asset"]
    doc = shown_in(client, slug, {"track": "bg", "asset": sky, "start": 0, "len": 60},
                   {"track": "char", "asset": sun, "start": 0, "len": 60, "x": 50, "y": 50},
                   {"track": "bg", "asset": photo, "start": 60, "len": 30})
    assert [(doc["assets"][a]["width"], doc["assets"][a]["height"]) for a in (sun, sky)] == [(402, 402), (1920, 1080)]
    monkeypatch.setattr(pl, "CHARACTER_SIZE", 640)   # (the setting was changed since: the cut-out's own size says what it was)
    for level, grow, (item, backdrop) in (("1440p", Fraction(4, 3), ((536, 536), (2560, 1440))), ("2160p", 2, ((804, 804), (3840, 2160)))):
        big, report = pl.sized_document(p, doc, "16:9", level, 0, 90)
        assert report["drawn"] == {**NONE_DRAWN, "drawing": 2} and report["made"] == 2 and report["pending"] == set()
        assert big["assets"][photo] == doc["assets"][photo], "a photo is pixels: it stays as it is"
        a, b = big["assets"][sun], big["assets"][sky]
        with Image.open(p / a["file"]) as img:
            cut = img.copy()
        with Image.open(p / doc["assets"][sun]["file"]) as img:
            own = img.copy()
        assert cut.mode == "RGBA" and cut.size == item == (a["width"], a["height"])
        middle = round(201 * grow)
        assert cut.getpixel((middle, middle)) == (255, 0, 0, 255) and cut.getpixel((2, 2))[3] == 0
        assert far(cut.getchannel("A"), own.getchannel("A"), side=134) < 24, "the same disc in the same place"
        whole = (0, 0, *item)
        drew, up = edge(cut.getchannel("A"), whole), edge(own.getchannel("A").resize(item, Image.BICUBIC), whole)
        assert drew > 1.2 * up, (level, drew, up)
        with Image.open(p / b["file"]) as img:
            back = img.convert("RGB")
        assert back.size == backdrop == (b["width"], b["height"]) and back.getpixel((5, 5)) == (16, 32, 48)
        assert back.getpixel((round(360 * grow), round(360 * grow))) == (255, 0, 0)
        with Image.open(p / doc["assets"][sky]["file"]) as img:
            assert far(back, img) < 16
        # The frame of the export: what the edit's frame shows
        size = pl.export_size("16:9", level)
        assert far(frame(p, big, size), frame(p, doc, (1920, 1080))) < 24
        listed = pl.scaled_up(p, big, size, 0, 90)
        assert sorted((e["id"], e["kind"]) for e in listed) == sorted([(photo, "picture"), (sun, "drawing")]), \
            "the item is a Character, 36 % of the frame's width: still shown larger than it is drawn, and said"
    assert pl.load_document(p)["assets"][sun]["file"] == doc["assets"][sun]["file"] and len(sized_files(p)) == 4
    # Drawn again in place: an earlier document shows the earlier picture, which the kept shapes do not draw
    wide = dict(DISC, name="Blue pill", shapes=[dict(DISC["shapes"][0], fill="#0000ff", rx=100)])
    assert drawn(client, slug, kind="picture", drawing=wide, replace=sun).status_code == 200
    old, report = pl.sized_document(p, doc, "16:9", "2160p", 0, 60)
    assert old["assets"][sun] == doc["assets"][sun] and report["drawn"] == {**NONE_DRAWN, "drawing": 1}
    new = pl.load_document(p)
    now, report = pl.sized_document(p, new, "16:9", "2160p", 0, 60)
    assert (new["assets"][sun]["width"], new["assets"][sun]["height"]) == (642, 322), "cut out at the setting as it is now: 640"
    assert report["drawn"] == {**NONE_DRAWN, "drawing": 2} and (now["assets"][sun]["width"], now["assets"][sun]["height"]) == (1284, 644)


def test_a_flip_book_of_drawings_is_drawn_picture_by_picture(client, monkeypatch):
    monkeypatch.setattr(pl, "CHARACTER_SIZE", 400)
    slug, p = animation(client, "A flip-book at a larger size")
    one = drawn(client, slug, kind="picture", drawing=DISC).get_json()["asset"]
    two = drawn(client, slug, kind="picture", drawing=dict(DISC, name="Moon", shapes=[dict(DISC["shapes"][0], fill="#dddddd")])).get_json()["asset"]
    r = client.post(f"/api/projects/{slug}/editor/flip", headers=H, json={"name": "Day and night", "pictures": [one, two], "rate": 2})
    assert r.status_code == 200, r.get_json()
    flip = r.get_json()["asset"]
    doc = shown_in(client, slug, {"track": "char", "asset": flip, "start": 0, "len": 30, "x": 50, "y": 50})
    assert (doc["assets"][flip]["width"], doc["assets"][flip]["height"]) == (402, 402)
    big, report = pl.sized_document(p, doc, "16:9", "2160p", 0, 30)
    assert report["drawn"] == {**NONE_DRAWN, "drawing": 2} and report["made"] == 2
    assert [(big["assets"][a]["width"], big["assets"][a]["height"]) for a in (one, two, flip)] == [(804, 804)] * 3
    assert big["assets"][flip]["pictures"] == [one, two] and big["assets"][flip]["file"] == doc["assets"][flip]["file"]
    size = pl.export_size("16:9", "2160p")
    for n in (0, 15):   # (each picture in its turn, where the edit's frame has it)
        drew = Image.fromarray(np.asarray(pl.render_frame(big, n, size, False, pl.Sources(p, big))))
        own = Image.fromarray(np.asarray(pl.render_frame(doc, n, (1920, 1080), False, pl.Sources(p, doc))))
        assert far(drew, own) < 24
    assert [e["by"] for e in pl.scaled_up(p, big, size, 0, 30)] == [1.72] and [e["by"] for e in pl.scaled_up(p, doc, size, 0, 30)] == [3.44]
    # One of its pictures replaced by a photo: that one stays, the other is drawn, and the flip-book keeps its own size
    photo = upload(client, slug, rgba_png((64, 32)), "hand.png", name="Hand").get_json()["asset"]
    mixed = dict(big, assets=dict(doc["assets"], **{flip: dict(doc["assets"][flip], pictures=[one, photo]), photo: pl.load_document(p)["assets"][photo]}))
    out, report = pl.sized_document(p, mixed, "16:9", "2160p", 0, 30)
    assert report["drawn"] == {**NONE_DRAWN, "drawing": 1} and out["assets"][flip]["width"] == 402 and out["assets"][one]["width"] == 804


def test_a_drawn_characters_parts_are_drawn_larger_in_the_same_proportion(client, monkeypatch):
    monkeypatch.setattr(pl, "CHARACTER_SIZE", 400)
    slug, p = animation(client, "Dot at a larger size")
    rid = drawn(client, slug, kind="character", drawing=figure()).get_json()["asset"]
    doc = shown_in(client, slug, {"track": "char", "asset": rid, "start": 0, "len": 30, "x": 50, "y": 50, "scale": 100})
    rig = doc["assets"][rid]
    pictures = [part["asset"] for part in rig["parts"]] + list(rig["parts"][2]["shapes"].values())
    assert len(set(pictures)) == 6, "the body, the arm, the closed mouth and the mouth's three other shapes"
    est = pl.export_parts(p, doc, "16:9", "2160p", 0, 30)
    assert est["drawn"] == {**NONE_DRAWN, "character": 1} and est["pending"] == {rid} and sized_files(p) == []
    own = frame(p, doc, (1920, 1080))
    for level, grow in (("1440p", Fraction(4, 3)), ("2160p", Fraction(2))):
        big, report = pl.sized_document(p, doc, "16:9", level, 0, 30)
        assert report["drawn"] == {**NONE_DRAWN, "character": 1} and report["made"] == 6 and report["pending"] == set()
        assert big["assets"][rid] == rig, "the rig is as it was: its parts are placed by percentages"
        for pid in pictures:
            small, large = doc["assets"][pid], big["assets"][pid]
            assert large["file"].startswith("editor/cache/sized/") and large["file"] != small["file"]
            assert abs(large["width"] - small["width"] * grow) <= 0.5 and abs(large["height"] - small["height"] * grow) <= 0.5
            with Image.open(p / large["file"]) as img:
                assert img.size == (large["width"], large["height"]) and img.mode == "RGBA"
        # The export's frame shows what the edit's frame shows, and sharper than the edit's own parts scaled up
        size = pl.export_size("16:9", level)
        whole = (0, 0, *size)
        drew, up = frame(p, big, size), frame(p, doc, size)
        print(f"a drawn character at {level}: drawn {edge(drew, whole):.2f}, scaled up {edge(up, whole):.2f}; apart {far(drew, own)}; "
              f"its body at {blue_box(drew)}, in the edit's frame at {blue_box(own)}")
        assert far(drew, own) < 64 and far(drew, up) < 64 and edge(drew, whole) > (1.25 if grow == 2 else 1.08) * edge(up, whole)
        assert blue_box(drew) == pytest.approx([v * grow for v in blue_box(own)], abs=2.5), "each part within a pixel or two of its place"
        # It is still shown larger than drawn (a Character is 36 % of the frame's width), and said so; less than before
        [said], [before] = pl.scaled_up(p, big, size, 0, 30), pl.scaled_up(p, doc, size, 0, 30)
        assert (said["id"], said["kind"]) == (rid, "character") and before["by"] == pytest.approx(said["by"] * grow, rel=0.02)
    assert len(sized_files(p)) == 12
    # A part moved in the Inspector is still drawn from its shapes (its place is the rig's, its picture the drawing's);
    # a part given another picture is left alone, and the others are drawn
    other = upload(client, slug, rgba_png((64, 32)), "hand.png", name="Hand").get_json()["asset"]
    moved = client.get(f"/api/projects/{slug}/editor").get_json()["doc"]
    moved["assets"][rid]["parts"][0]["x"] += 4
    moved["assets"][rid]["parts"][1]["asset"] = other
    moved = put(client, slug, moved)
    big, report = pl.sized_document(p, moved, "16:9", "2160p", 0, 30)
    assert report["drawn"] == {**NONE_DRAWN, "character": 1} and report["made"] == 0
    assert big["assets"][other] == moved["assets"][other] and pictures[1] not in [x["asset"] for x in big["assets"][rid]["parts"]]
    assert big["assets"][pictures[0]]["width"] == 2 * doc["assets"][pictures[0]]["width"]


def test_a_parts_box_is_found_a_pixel_beside_where_its_rounded_shapes_say(client, monkeypatch):
    """A part's picture covers its shapes to the pixel, as they were drawn; the kept shapes are rounded to a
    hundredth of a unit, which can put an edge on the next pixel."""
    monkeypatch.setattr(pl, "CHARACTER_SIZE", 400)
    slug, p = animation(client, "A part on a pixel's edge")
    spec = figure()
    spec["parts"][0]["shapes"][0].update(x=99.996, y=149.996)
    rid = drawn(client, slug, kind="character", drawing=spec).get_json()["asset"]
    doc = shown_in(client, slug, {"track": "char", "asset": rid, "start": 0, "len": 30, "x": 50, "y": 50})
    body = doc["assets"][doc["assets"][rid]["parts"][0]["asset"]]
    kept = pl.read_drawn(p, rid)["parts"][0]["shapes"][0]
    assert (kept["x"], kept["y"]) == (100.0, 150.0) and (body["width"], body["height"]) == (203, 203), "drawn from 98, kept as from 100"
    big, report = pl.sized_document(p, doc, "16:9", "2160p", 0, 30)
    large = big["assets"][doc["assets"][rid]["parts"][0]["asset"]]
    assert report["drawn"]["character"] == 1 and (large["width"], large["height"]) == (406, 406)
    with Image.open(p / large["file"]) as img, Image.open(p / body["file"]) as own:
        apart = far(img.getchannel("A"), own.getchannel("A"), side=203)
        print(f"a part found a pixel beside its guess: apart {apart} (a pixel off would be 255)")
        assert apart < 100, "the body where its own picture has it (to the quarter of a pixel its edge was drawn on)"
    size = pl.export_size("16:9", "2160p")
    drew, own = frame(p, big, size), frame(p, doc, (1920, 1080))
    assert far(drew, own) < 64 and blue_box(drew) == pytest.approx([2 * v for v in blue_box(own)], abs=2.5)


@needs_ffmpeg
def test_the_estimate_names_what_is_scaled_up_before_the_export(client, tmp_path):
    slug, p = animation(client, "What is scaled up")
    photo = upload(client, slug, png_bytes(size=(1280, 720)), "photo.png", name="Photo").get_json()["asset"]
    pl.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=teal:s=1280x720:r=30:d=1", "-pix_fmt", "yuv420p", tmp_path / "dust.mp4"])
    clip = upload(client, slug, (tmp_path / "dust.mp4").read_bytes(), "dust.mp4", name="Dust storm").get_json()["asset"]
    rover = upload(client, slug, rgba_png((64, 32)), "rover.png", name="Rover").get_json()["asset"]
    large = upload(client, slug, png_bytes(size=(4000, 2250)), "large.png", name="Large").get_json()["asset"]
    made = chart(client, slug, chart={**BASE, "animate": False}).get_json()["asset"]
    shown_in(client, slug, {"track": "bg", "asset": photo, "start": 0, "len": 60},
             {"track": "char", "asset": rover, "start": 0, "len": 60, "x": 50, "y": 50, "scale": 50,
              "kfs": [{"f": 0, "x": 50, "y": 50, "scale": 50, "rot": 0, "op": 100}, {"f": 30, "x": 50, "y": 50, "scale": 100, "rot": 0, "op": 100}]},
             {"track": "bg", "asset": made, "start": 60, "len": 60}, {"track": "bg", "asset": large, "start": 120, "len": 60},
             {"track": "bg", "asset": clip, "start": 180, "len": 30})
    est = estimate(client, slug, size="1440p")
    assert est["scaled"] == [{"id": rover, "name": "Rover", "kind": "picture", "width": 64, "height": 32, "by": 14.4},
                             {"id": clip, "name": "Dust storm", "kind": "clip", "width": 1280, "height": 720, "by": 2.0},
                             {"id": photo, "name": "Photo", "kind": "picture", "width": 1280, "height": 720, "by": 2.0}], \
        "at its largest moment, the most enlarged first; a chart is drawn at the size and a larger picture is not enlarged"
    assert est["drawn"] == {**NONE_DRAWN, "chart": 1} and (est["scenes3d"]["shown"], est["scenes3d"]["size"]) == (0, [2560, 1440])
    assert [(e["name"], e["by"]) for e in estimate(client, slug, size="1080p")["scaled"]] == [("Rover", 10.8), ("Dust storm", 1.5), ("Photo", 1.5)]
    assert [(e["name"], e["by"]) for e in estimate(client, slug, size="4K")["scaled"]] == [("Rover", 21.6), ("Dust storm", 3.0), ("Photo", 3.0)]
    # Only what the range shows, at what it shows there
    doc = pl.load_document(p)
    assert pl.export_parts(p, doc, "16:9", "1440p", 60, 180)["scaled"] == []
    assert [e["kind"] for e in pl.export_parts(p, doc, "16:9", "1440p", 180, 210)["scaled"]] == ["clip"]
    assert [(e["name"], e["kind"], e["by"]) for e in pl.scaled_up(p, doc, (2560, 1440), 60, 180)] == [("Distance from the Sun", "chart", 1.33)], \
        "the edit's own document at that size: a chart that is not drawn again is named"
    assert [(e["name"], e["by"]) for e in pl.scaled_up(p, doc, (2560, 1440), 0, 1)] == [("Rover", 7.2), ("Photo", 2.0)]


@needs_ffmpeg
def test_a_3d_scene_is_rendered_at_the_exports_size_on_request_and_the_export_follows(client, fakes, blender, monkeypatch, tmp_path):
    slug, p, robot, sid = scene(client, "A 3D scene at 1440p")
    run_job(client, slug, action="editor_scene3d", asset=sid)   # (the edit's own render: final, 1920×1080)
    place(client, slug, sid, 30)
    doc = pl.load_document(p)
    assert (doc["assets"][sid]["width"], doc["assets"][sid]["height"]) == (1920, 1080) and blender.runs == [30]
    stand_in = blender.run

    def run(script, args, *more, **named):   # (the stand-in's frames at 2560×1440 are green, to tell the two renders apart)
        said = stand_in(script, args, *more, **named)
        plan = json.loads(Path(args[0]).read_text(encoding="utf-8"))["plans"][0]
        if plan["size"] == [2560, 1440]:
            for _frame, path in plan["render"]:
                Image.new("RGB", (2560, 1440), (20, 200, 60)).save(path, "PNG")
        return said

    monkeypatch.setattr(pl, "run_blender", run)
    # The estimate: the scene is not rendered at this size, what rendering it takes, and that it is scaled up otherwise
    est = estimate(client, slug, size="1440p")
    s = est["scenes3d"]
    assert (s["size"], s["shown"], s["rendered"], s["frames"], s["stale"], s["problems"]) == ([2560, 1440], 1, 0, 30, [], [])
    assert [(t["id"], t["name"], t["frames"], t["of"]) for t in s["todo"]] == [(sid, "Pip waves", 30, 30)]
    assert s["seconds"] == s["todo"][0]["seconds"] > 0 and s["time"] == pl.minutes_text(s["seconds"]) and "rendering" not in est
    assert est["scaled"] == [{"id": sid, "name": doc["assets"][sid]["name"], "kind": "3D scene", "width": 1920, "height": 1080, "by": 1.33}]
    assert estimate(client, slug)["scenes3d"] is None, "at 1080p the edit's own clip is the right size"
    after = estimate(client, slug, size="1440p", scenes3d=True)
    assert after["scaled"] == [] and after["todo"] == 30 and after["scenes3d"]["todo"] == s["todo"], "asked with the scenes first: the export that follows"
    # Asked with its 3D scenes first: a render job on the renders' queue, which queues the export when it is done
    rendering = wait(client, job(client, slug, action="editor_export", layout="16:9", size="1440p", scenes3d=True))
    assert rendering["label"] == f"Render 1 3D scene at 2560×1440, then export revision {doc['rev']}" and rendering["stops"] is True
    assert blender.runs == [30, 30] and blender.plans[-1]["size"] == [2560, 1440] and blender.plans[-1]["samples"] == blender.plans[0]["samples"]
    assert any("Rendered the 3D scene “Pip waves” at 2560×1440 for a larger export: 30 frames" in line for line in rendering["lines"])
    exporting = wait(client, rendering["then"])
    assert exporting["label"] == f"Export revision {doc['rev']} (16:9, 1440p)" and "then" not in exporting
    history = {e["id"]: e for e in wu.job_history(slug)}
    assert history[rendering["id"]]["retry"] == {"action": "editor_export", "layout": "16:9", "size": "1440p", "scenes3d": True}
    assert history[exporting["id"]]["retry"] == {"action": "editor_export", "layout": "16:9", "size": "1440p"}, "tried again, an export keeps its size"
    [e] = [x for x in exports(client, slug) if x["size"] == "1440p"]
    assert (e["width"], e["height"], e["status"], e["scenes3d"], e["drawn"], e["frames"]) == (2560, 1440, "done", 1, 0, 30)
    shows = frame_of(p / "editor" / "exports" / e["id"] / "video.mp4", 15, tmp_path / "shows.png")
    assert shows.size == (2560, 1440) and near(shows.getpixel((1280, 720)), (20, 200, 60)), "the clip rendered at the size is what the export shows"
    # The edit is as it was: its clip is its own render, and the scene keeps which render each size has
    assert pl.load_document(p) == doc
    kept = pl.read_scene3d(p, sid)
    assert list(kept["sized"]) == ["2560x1440"] and kept["sized"]["2560x1440"]["key"] and kept["render"]["size"] == [1920, 1080]
    clip = p / "editor" / "cache" / "scenes3d" / kept["sized"]["2560x1440"]["key"] / "clip.mp4"
    assert pl.video_frames(clip) == 30 and pl.probe_media(clip)["width"] == 2560
    big, report = pl.sized_document(p, doc, "16:9", "1440p", 0, 30)
    assert p / big["assets"][sid]["file"] == clip and (big["assets"][sid]["width"], big["assets"][sid]["height"]) == (2560, 1440)
    assert [(x["id"], x["state"]) for x in report["scenes"]] == [(sid, "rendered")]
    # Asked again, nothing is rendered: the export alone is queued, and its picture is kept
    est = estimate(client, slug, size="1440p")
    assert (est["scenes3d"]["rendered"], est["scenes3d"]["todo"], est["scaled"], est["todo"]) == (1, [], [], 0)
    again = run_job(client, slug, action="editor_export", layout="16:9", size="1440p", scenes3d=True)
    assert "then" not in again and again["label"] == exporting["label"] and blender.runs == [30, 30]
    assert pl.render_scenes3d(p, "16:9", "1440p", 0, 30) == []
    # Without it, an export at another size scales the edit's clip up, and its record says so
    run_job(client, slug, action="editor_export", layout="16:9", size="4K")
    [e] = [x for x in exports(client, slug) if x["size"] == "2160p"]
    assert (e["scenes3d"], e["drawn"]) == (0, 0) and blender.runs == [30, 30]
    # The scene changed in the edit after its render: a render at another size would not show what the edit shows.
    # It is left out, scaled up, and said with why
    pl.save_scene3d(p, shot(robot, acts=[{"who": "Pip", "at": 0, "clip": "Dance"}]), sid)
    s = estimate(client, slug, size="1440p")["scenes3d"]
    assert (s["rendered"], s["todo"]) == (0, []) and s["stale"] == [{"name": "Pip waves", "why": "its acts were changed after it was rendered"}]
    assert pl.render_scenes3d(p, "16:9", "4K", 0, 30) == [] and blender.runs == [30, 30]
    with pytest.raises(ValueError, match="is not rendered at another size: its acts were changed after it was rendered. Render it in the Editor first"):
        pl.render_sized(p, sid, (3840, 2160))
    with pytest.raises(ValueError, match="That is not a 3D scene with a clip in this edit"):
        pl.render_sized(p, robot, (3840, 2160))


@needs_ffmpeg
def test_the_render_for_an_export_is_stopped_and_goes_on_from_its_frames(client, fakes, blender, monkeypatch, tmp_path):
    slug, p, _robot, sid = scene(client, "A larger render stopped")
    run_job(client, slug, action="editor_scene3d", asset=sid)
    place(client, slug, sid, 30)
    blender.held(12)
    asked = dict(action="editor_export", layout="16:9", size="1440p", scenes3d=True)
    first = job(client, slug, **asked)
    assert blender.waiting.wait(20), "the render started"
    running = client.get(f"/api/jobs/{first}?since=0").get_json()
    assert running["status"] == "running" and running["stops"] is True
    assert running["stage"] == {"name": "Rendering the 3D scenes", "step": 12, "of": 30}
    # The video is free meanwhile; the dialog finds the render again; one such render at a time
    assert project(client, slug)["job"] is None
    assert estimate(client, slug, size="1440p")["rendering"] == first
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json=asked)
    assert r.status_code == 409 and "being rendered for an export already" in r.get_json()["error"]
    assert client.post(f"/api/jobs/{first}/stop", headers=H).status_code == 200
    stopped = wait(client, first, "stopped")
    assert "then" not in stopped and exports(client, slug) == [], "no export follows a stopped render"
    assert project(client, slug)["failure"] is None, "a Stop is no failure to fix"
    est = estimate(client, slug, size="1440p")
    assert "rendering" not in est and [(t["frames"], t["of"]) for t in est["scenes3d"]["todo"]] == [(18, 30)], "the 12 are kept"
    # Asked again, it renders the other 18, and the export follows
    blender.release()
    rendering = run_job(client, slug, **asked)
    assert blender.runs == [30, 30, 18] and rendering["stage"] == {"name": "Rendering the 3D scenes", "step": 30, "of": 30}
    wait(client, rendering["then"])
    [e] = exports(client, slug)
    assert (e["size"], e["scenes3d"], e["status"]) == ("1440p", 1, "done")
    assert not list((p / "editor" / "cache" / "scenes3d").glob("*/frames")), "the frames go once the clip is made"
    # Blender no longer set up: the dialog is told why the choice is off, the request is refused, and an export
    # without it still works (the scene is scaled up)
    monkeypatch.setenv("BLENDER_PATH", str(tmp_path / "gone"))
    pl.configure()
    s = estimate(client, slug, size="4K")["scenes3d"]
    assert len(s["todo"]) == 1 and len(s["problems"]) == 1 and "BLENDER_PATH points to" in s["problems"][0]
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json=dict(asked, size="4K"))
    assert r.status_code == 409 and "BLENDER_PATH points to" in r.get_json()["error"]
    done = run_job(client, slug, action="editor_export", layout="16:9", size="4K")
    assert done["label"].endswith("(16:9, 4K)") and blender.runs == [30, 30, 18]


@needs_ffmpeg
def test_the_export_that_follows_is_of_the_edit_as_it_is_then(client, fakes, blender):
    slug, p, _robot, sid = scene(client, "Edited while its scenes render")
    run_job(client, slug, action="editor_scene3d", asset=sid)
    place(client, slug, sid, 30)
    blender.held(5)
    first = job(client, slug, action="editor_export", layout="16:9", size="1440p", scenes3d=True, range="all", captions=False)
    assert blender.waiting.wait(20)
    doc = client.get(f"/api/projects/{slug}/editor").get_json()["doc"]
    doc["clips"].append({"id": "t1", "track": "title", "text": "Later", "start": 30, "len": 30})
    doc = put(client, slug, doc)   # (the video is free: a title is added after the scene while it renders)
    blender.release()
    rendering = wait(client, first)
    exporting = wait(client, rendering["then"])
    assert exporting["label"] == f"Export revision {doc['rev']} (16:9, 1440p)"
    [e] = exports(client, slug)
    assert (e["frames"], e["rev"], e["captions"], e["scenes3d"]) == (60, doc["rev"], False, 1), "the whole timeline, as it is now"


@needs_ffmpeg
def test_the_assistant_is_told_what_an_export_scaled_up(client, on, monkeypatch):
    monkeypatch.setattr(pl, "CANVASES", SMALL)
    slug, _p = animation(client, "Told what was scaled up")
    photo = upload(client, slug, png_bytes(size=(320, 180)), "photo.png", name="Photo").get_json()["asset"]
    shown_in(client, slug, {"track": "bg", "asset": photo, "start": 0, "len": 30})
    out = tool(slug, "run_action", project="", action="editor_export", options={"layout": "16:9", "size": "1440p"})
    assert out["status"] == "done" and out["label"].endswith("(16:9, 1440p)") and "scenes3d" not in out
    assert out["scaled_up"] == ["Photo (picture, 320×180, shown at 2.67 times its size)"]
    plain = tool(slug, "run_action", project="", action="editor_export", options={"layout": "16:9"})
    assert plain["scaled_up"] == ["Photo (picture, 320×180, shown at 2.0 times its size)"]
    # What it is told of many pictures, and of 3D scenes that are not rendered at the size or are out of date
    assert pl.export_told({}) == {} and pl.export_told({"scaled": [], "scenes3d": {"size": [2560, 1440], "todo": [], "stale": []}}) == {}
    many = [{"id": f"a{n}", "name": "" if n else "Sky", "kind": "clip", "width": 1280, "height": 720, "by": 2.0} for n in range(14)]
    told = pl.export_told({"scaled": many, "scenes3d": {"size": [2560, 1440], "time": "about 1 h 45 min", "todo": [{}, {}],
                                                       "stale": [{"name": "The moon", "why": "its camera was changed after it was rendered"}]}})
    assert told["scaled_up"][:2] == ["Sky (clip, 1280×720, shown at 2.0 times its size)", "a clip (clip, 1280×720, shown at 2.0 times its size)"]
    assert len(told["scaled_up"]) == 13 and told["scaled_up"][-1] == "and 2 more"
    assert told["scenes3d"] == ("2 of this export's 3D scenes are not rendered at 2560×1440, so their clips were scaled up. The creator can "
                                "have them rendered at that size first: the Editor's Export dialog offers it (about 1 h 45 min on this "
                                "computer). 1 3D scene is out of date in the edit and was scaled up (The moon: its camera was changed "
                                "after it was rendered): it is rendered in the Editor first.")
    one = pl.export_told({"scenes3d": {"size": [3840, 2160], "time": "about 9 minutes", "todo": [{}], "stale": []}})
    assert one["scenes3d"].startswith("1 of this export's 3D scenes is not rendered at 3840×2160, so its clip was scaled up. The creator can have it rendered")
    assert "you cannot ask for that" in pl.ASSIST_ACTIONS["editor_export"][1]


@needs_blender
@needs_ffmpeg
def test_the_real_blender_renders_a_scene_at_the_exports_size(client, fakes, monkeypatch, tmp_path):
    for name, value in (("SCENES_3D", "on"), ("BLENDER_PATH", str(REAL_BLENDER)), ("SCENE3D_SAMPLES", "4"), ("SCENE3D_STEP", "3")):
        monkeypatch.setenv(name, value)
    pl.configure()
    monkeypatch.setattr(pl, "CANVASES", {"16:9": (384, 216), "9:16": (216, 384)})
    slug, p = animation(client, "A real scene at a larger size")
    robot = character(client, slug)
    sid, _plan = pl.save_scene3d(p, shot(robot, 1))
    run_job(client, slug, action="editor_scene3d", asset=sid)
    place(client, slug, sid, 30)
    doc = pl.load_document(p)
    small = doc["assets"][sid]
    assert (small["width"], small["height"], small["frames"]) == (384, 216, 30)
    made = pl.render_scenes3d(p, "16:9", "1440p", 0, 30)
    assert [(m["id"], m["name"], m["frames"]) for m in made] == [(sid, "Pip waves", 10)] and made[0]["seconds"] > 0
    big, report = pl.sized_document(p, doc, "16:9", "1440p", 0, 30)
    large = big["assets"][sid]
    assert [x["state"] for x in report["scenes"]] == ["rendered"] and (large["width"], large["height"]) == (512, 288)
    facts = pl.probe_media(p / large["file"])
    assert (facts["width"], facts["height"]) == (512, 288) and pl.video_frames(p / large["file"]) == 30
    # The same shot, with more of it to see: what the edit's clip shows, sharper than that clip scaled up
    a = frame_of(p / large["file"], 15, tmp_path / "large.png")
    b = frame_of(p / small["file"], 15, tmp_path / "small.png").resize((512, 288), Image.BICUBIC)
    whole = (0, 0, 512, 288)
    print(f"the real Blender at 512×288: rendered {edge(a, whole):.1f}, the 384×216 clip scaled up {edge(b, whole):.1f}; apart {far(a, b)}")
    assert far(a, b) < 40 and edge(a, whole) > edge(b, whole)
    assert pl.load_document(p) == doc and pl.render_scenes3d(p, "16:9", "1440p", 0, 30) == []
