"""Flip-books (TASK-056): pictures of the edit shown in turn at a rate, made from the bin, drawn picture by picture
by the compositor, carried by templates and exports, and refused where one picture is needed."""
from __future__ import annotations

import io

import pytest
from PIL import Image

import pipeline as pl
from helpers import H
from test_editor import upload
from test_editor_ui import animation

COLOURS = [(220, 40, 40), (40, 200, 40), (40, 40, 220)]


def frame_png(colour, size=(64, 32)) -> bytes:
    """A transparent picture with a solid block of one colour in the middle (the compositor's pixel to check)."""
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    for x in range(16, 48):
        for y in range(8, 24):
            img.putpixel((x, y), (*colour, 255))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def pictures_of(client, slug, n=3) -> list[str]:
    ids = []
    for i, colour in enumerate(COLOURS[:n]):
        r = upload(client, slug, frame_png(colour), f"walk {i + 1}.png", name=f"walk {i + 1}")
        assert r.status_code == 200, r.get_json()
        ids.append(r.get_json()["asset"])
    return ids


def test_a_flip_book_is_made_from_pictures_and_the_compositor_shows_them_in_turn(client):
    slug, p = animation(client, "Flip-book walk")
    a, b, c = pictures_of(client, slug)
    r = client.post(f"/api/projects/{slug}/editor/flip", json={"name": "  Walk  cycle ", "pictures": [a, b, c, b], "rate": 8},
                    headers=H)
    assert r.status_code == 200, r.get_json()
    fid, doc = r.get_json()["asset"], r.get_json()["doc"]
    flip = doc["assets"][fid]
    assert flip["kind"] == "image" and flip["pictures"] == [a, b, c, b] and flip["rate"] == 8.0
    assert flip["name"] == "Walk cycle" and flip["meta"] == "Flip-book · 4 pictures · 8/s" and len(flip["added"]) == 19
    assert (flip["width"], flip["height"], flip["alpha"]) == (64, 32, True)
    assert flip["prov"]["text"] == "Flip-book · your drawing" and flip["prov"]["provider"] == "Your file"
    assert (p / flip["file"]).read_bytes() == (p / doc["assets"][a]["file"]).read_bytes(), "its own file is a copy of the first picture"
    assert r.get_json()["urls"][fid]["file"].startswith(f"/files/{slug}/editor/media/")
    # The picture at each frame: 8 a second at 30 fps is a new picture every 3.75 frames, from the clip's start
    assert [pl.flip_picture(flip, f) for f in (0, 3, 4, 7, 8, 11, 12, 15, 16)] == [a, a, b, b, c, c, b, a, a]
    assert pl.flip_picture(doc["assets"][a], 5) is None
    # The compositor draws that picture, as the preview does
    doc["clips"].append({"id": "w", "track": "char", "asset": fid, "start": 10, "len": 60})
    doc = pl.validate_document(doc)
    sources = pl.Sources(p, doc)
    try:
        for n, colour in ((10, COLOURS[0]), (14, COLOURS[1]), (18, COLOURS[2]), (22, COLOURS[1]), (25, COLOURS[0])):
            arr = pl.render_frame(doc, n, pl.CANVASES["9:16"], False, sources)
            px = tuple(int(v) for v in arr[arr.shape[0] // 2, arr.shape[1] // 2])
            assert max(abs(px[i] - colour[i]) for i in range(3)) <= 8, (n, px, colour)
    finally:
        sources.close()
    # Its pictures travel with it (an export's credits, a template), each once, after the flip-book
    assert [aid for aid, _ in pl.range_assets(doc, 0, 100)] == [fid, a, b, c]
    # Its signature (the chunk cache's key) changes with the rate
    sig = pl.asset_signature(p, doc, fid)
    assert sig["rate"] == 8.0 and len(sig["pictures"]) == 4
    doc["assets"][fid]["rate"] = 12.0
    assert pl.asset_signature(p, doc, fid) != sig


def test_what_a_flip_book_refuses(client):
    slug, p = animation(client, "Flip-book refusals")
    a, b = pictures_of(client, slug, 2)

    def post(**body):
        return client.post(f"/api/projects/{slug}/editor/flip", json=body, headers=H)

    r = post(name="Walk", pictures=[a, b])
    assert r.status_code == 200, r.get_json()
    fid = r.get_json()["asset"]
    assert r.get_json()["doc"]["assets"][fid]["rate"] == pl.FLIP_RATE == 8.0, "the rate has a default"
    for bad, reason in ((dict(pictures=[a]), "at least two"), (dict(pictures=[a, "nope"]), "Only pictures of this edit"),
                        (dict(pictures=[a, b], rate=0), "above 0"), (dict(pictures=[a, b], rate=31), "at most 30"),
                        (dict(pictures=[a, b], rate="fast"), "a number"), (dict(pictures=[a, fid]), "is a flip-book itself"),
                        (dict(pictures="ab"), "Tick the pictures"), (dict(pictures=[a, b] * 40), "at most 64")):
        r = post(**bad)
        assert r.status_code == 400 and reason in r.get_json()["error"], (bad, r.get_json())
    # A flip-book is one picture to the rig and to the library: not a part, not saved as a character
    r = client.post(f"/api/projects/{slug}/editor/rig", json={"name": "R", "parts": [fid, a]}, headers=H)
    assert r.status_code == 400 and "is a flip-book" in r.get_json()["error"], r.get_json()
    r = client.post("/api/library", json={"project": slug, "asset": fid, "name": "Walk"}, headers=H)
    assert r.status_code == 400 and "flip-book" in r.get_json()["error"], r.get_json()
    # The document itself checks a flip-book's pictures and rate
    doc = pl.load_document(p)
    for change, reason in ((lambda d: d["assets"][fid]["pictures"].append("zz"), "needs a picture of this edit"),
                           (lambda d: d["assets"][fid].update(rate=0), "above 0"),
                           (lambda d: d["assets"][fid].update(pictures=[a]), "at least two"),
                           (lambda d: d["assets"][a].update(rate=4.0), "at least two"),
                           (lambda d: d["assets"][fid].update(pictures=[a, fid]), "needs a picture of this edit")):
        bad = pl.validate_document(doc)
        change(bad)
        with pytest.raises(ValueError, match=reason):
            pl.validate_document(bad)
