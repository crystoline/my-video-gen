"""The Editor's export job (TASK-036) and captions file (TASK-035): an export folder with the picture, the sound,
the SRT and a thumbnail; a clip's range; the Video and Videos pages seeing it."""
from __future__ import annotations

import io

import pytest
from PIL import Image

import pipeline as pl
from helpers import H, needs_ffmpeg, run_job, wait
from test_editor import animation, rgba_png, upload

pytestmark = needs_ffmpeg
SMALL = {"16:9": (640, 360), "9:16": (360, 640)}


def test_caption_cues_follow_the_range_and_the_narration():
    doc = pl.new_document("9:16")
    doc["assets"]["s"] = {"kind": "audio", "file": "audio/a.wav", "name": "A", "frames": 300}
    doc["clips"] = [{"id": "n", "track": "nar", "asset": "s", "start": 30, "len": 60},
                    {"id": "k1", "track": "cap", "link": "n", "text": "one", "start": 30, "len": 30},
                    {"id": "k2", "track": "cap", "link": "n", "text": "two", "start": 60, "len": 60},   # cut at the narration's end (90)
                    {"id": "k3", "track": "cap", "text": "three", "start": 200, "len": 30}]
    doc = pl.validate_document(doc)
    assert pl.caption_cues(doc, 0, 300) == [(1.0, 2.0, "one"), (2.0, 3.0, "two"), (200 / 30, 230 / 30, "three")]
    assert pl.caption_cues(doc, 45, 100) == [(0.0, 0.5, "one"), (0.5, 1.5, "two")]   # a range: times from its start
    assert pl.caption_cues(doc, 100, 150) == []


def test_an_export_makes_its_folder_and_the_video_page_lists_it(client, tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "CANVASES", SMALL)
    monkeypatch.setattr(pl, "EDITOR_CHUNK_SECONDS", 2.0)
    slug, p = animation(client, "Export me", "16:9")
    r = upload(client, slug, rgba_png((64, 32)), "rover.png", name="Rover")
    aid = r.get_json()["asset"]
    doc = r.get_json()["doc"]
    doc["clips"] = [{"id": "c1", "track": "char", "asset": aid, "start": 0, "len": 120, "x": 50, "y": 50},
                    {"id": "t1", "track": "title", "text": "Hello", "start": 0, "len": 60},
                    {"id": "k1", "track": "cap", "text": "A caption", "start": 30, "len": 60}]
    r = client.put(f"/api/projects/{slug}/editor", json={"rev": doc["rev"], "doc": doc}, headers=H)
    assert r.status_code == 200, r.get_json()
    rev = r.get_json()["doc"]["rev"]
    # Exporting spends nothing; a bad range is refused before anything is queued
    with monkeypatch.context() as m:   # (as on a computer where no export was timed yet: the tests share a projects folder)
        m.setattr(pl, "timed_exports", lambda: [])
        est = client.post(f"/api/projects/{slug}/estimate", json={"action": "editor_export"}, headers=H)
    assert est.status_code == 200 and est.get_json()["items"] == []
    takes = est.get_json()["export"]   # its time is its price, said first: its pixels, its frames, about how long
    assert (takes["size"], takes["width"], takes["height"], takes["fps"]) == ("1080p", 640, 360, 30)
    assert takes["frames"] == 120 == takes["todo"] and not takes["measured"] and takes["time"] == "under a minute"
    for size, why in (("8k", "choose 1080p, 1440p or 4K"), ("", None)):
        r = client.post(f"/api/projects/{slug}/jobs", json={"action": "editor_export", "size": size, "range": "clip:nope"}, headers=H)
        assert r.status_code == 400 and (why or "no longer") in r.get_json()["error"]
    r = client.post(f"/api/projects/{slug}/jobs", json={"action": "editor_export", "layout": "9:16", "size": "1440p"}, headers=H)
    assert r.status_code == 400 and "1440p is for the 16:9 layout" in r.get_json()["error"]
    shown = client.get(f"/api/projects/{slug}/editor").get_json()   # the one table of sizes goes to the browser with the edit
    assert shown["canvases"] == {"9:16": [360, 640], "16:9": [640, 360]} and shown["export_size"] == {}
    assert [s["id"] for s in shown["sizes"]["16:9"]] == ["1080p", "1440p", "2160p"] and [s["id"] for s in shown["sizes"]["9:16"]] == ["1080p"]
    bad = client.post(f"/api/projects/{slug}/jobs", json={"action": "editor_export", "range": "clip:nope"}, headers=H)
    assert bad.status_code == 400 and "no longer" in bad.get_json()["error"]
    assert client.post(f"/api/projects/{slug}/jobs", json={"action": "editor_export", "layout": "4:3"}, headers=H).status_code == 400
    j = run_job(client, slug, action="editor_export", layout="16:9", range="all", captions=True)
    assert j["label"] == f"Export revision {rev} (16:9)" and j["stage"]["name"] == "Rendering the picture"
    exports = client.get(f"/api/projects/{slug}/editor/exports").get_json()
    assert len(exports) == 1
    e = exports[0]
    assert e["status"] == "done" and e["name"] == f"Export r{rev}" and e["layout"] == "16:9" and e["frames"] == 120
    # The record says what the file is, and how long its picture took (the next export's estimate is made from it)
    assert (e["size"], e["width"], e["height"], e["fps"], e["codec"]) == ("1080p", 640, 360, 30, "h264")
    assert e["rendered"] == 120 and e["render_seconds"] > 0 and e["id"].startswith(f"r{rev}-16x9-2")
    again = client.post(f"/api/projects/{slug}/estimate", json={"action": "editor_export"}, headers=H).get_json()["export"]
    assert again["todo"] == 0 and again["measured"], "the picture is kept, and this size has been timed here now"
    assert e["seconds"] == 4 and e["duration"] == pytest.approx(4, abs=0.15) and e["captions"] and not e["uses_ai"]
    assert e["video_url"] and e["srt_url"] and e["thumbnail_url"] and e["publish"] is None
    folder = p / "editor" / "exports" / e["id"]
    assert {f.name for f in folder.iterdir()} >= {"snapshot.json", "export.json", "video.mp4", "captions.srt", "thumbnail.jpg"}
    assert pl.load_json(folder / "snapshot.json")["rev"] == rev
    assert "A caption" in (folder / "captions.srt").read_text(encoding="utf-8")
    assert "00:00:01,000 --> 00:00:03,000" in (folder / "captions.srt").read_text(encoding="utf-8")
    assert pl.video_frames(folder / "video.mp4") == 120
    with Image.open(folder / "thumbnail.jpg") as thumb:
        assert thumb.size == (640, 360)
    assert e["credits"] == [{"name": "Rover", "provenance": "Your drawing · original", "credit": ""}]
    assert e["post_text"].startswith("Export me")
    assert client.get(e["video_url"]).status_code == 200
    # The export is a kept revision; the project is now "exported"
    assert [x["reason"] for x in pl.list_revisions(p)][0] == "export"
    card = client.get(f"/api/projects/{slug}").get_json()
    assert card["step"] == "exported" and card["editor"]["exports"] == 1
    # A clip's range, in the other layout, without captions
    j = run_job(client, slug, action="editor_export", layout="9:16", range="clip:t1", captions=False)
    exports = client.get(f"/api/projects/{slug}/editor/exports").get_json()
    assert len(exports) == 2 and exports[0]["frames"] == 60 and exports[0]["layout"] == "9:16"
    srt = (p / "editor" / "exports" / exports[0]["id"] / "captions.srt").read_text(encoding="utf-8")
    assert "00:00:01,000 --> 00:00:02,000" in srt   # the caption, cut at the range's end; the file is written even when not burned in
    assert pl.video_frames(p / "editor" / "exports" / exports[0]["id"] / "video.mp4") == 60
    # A larger size: its own pixels, its level in the id and the label; the choice is remembered with the edit
    j = run_job(client, slug, action="editor_export", layout="16:9", size="4K", range="all", captions=True)
    assert j["label"] == f"Export revision {rev} (16:9, 4K)"
    exports = client.get(f"/api/projects/{slug}/editor/exports").get_json()
    big = next(x for x in exports if x["size"] == "2160p")
    assert (big["width"], big["height"], big["status"]) == (1280, 720, "done") and big["id"].startswith(f"r{rev}-16x9-2160p-")
    streams = pl.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name,width,height,r_frame_rate",
                      "-of", "csv=p=0", p / "editor" / "exports" / big["id"] / "video.mp4"]).strip()
    assert streams == "h264,1280,720,30/1"
    with Image.open(p / "editor" / "exports" / big["id"] / "thumbnail.jpg") as thumb:
        assert thumb.size == (1280, 720)
    assert client.get(f"/api/projects/{slug}/editor").get_json()["export_size"] == {"16:9": "2160p", "9:16": "1080p"}
    # An export made before records said their size: the browser is told its layout's, and it is 1080p
    old = p / "editor" / "exports" / e["id"] / "export.json"
    pl.save_json(old, {k: v for k, v in pl.load_json(old).items() if k not in ("size", "width", "height", "fps", "codec")})
    told = client.get(f"/api/projects/{slug}/editor/exports/{e['id']}").get_json()
    assert (told["size"], told["width"], told["height"]) == ("1080p", 640, 360)
    # An empty timeline cannot be exported; a project without an edit neither
    doc = client.get(f"/api/projects/{slug}/editor").get_json()["doc"]
    doc["clips"] = []
    client.put(f"/api/projects/{slug}/editor", json={"rev": doc["rev"], "doc": doc}, headers=H)
    r = client.post(f"/api/projects/{slug}/jobs", json={"action": "editor_export"}, headers=H)
    assert r.status_code == 400 and "nothing to export" in r.get_json()["error"]
    other, _ = animation(client, "No edit yet")
    (pl.PROJECTS_DIR / other / "editor" / "timeline.json").unlink()
    assert client.post(f"/api/projects/{other}/jobs", json={"action": "editor_export"}, headers=H).status_code == 409


def edge(picture, box) -> float:
    """How sharp the edges inside `box` are: the mean squared step between neighbours (an edge spread over more
    pixels has less of it, whatever its height)."""
    import numpy as np
    grey = np.asarray(picture.convert("L").crop(box), dtype=np.float32)
    return float((np.diff(grey, axis=1) ** 2).mean() + (np.diff(grey, axis=0) ** 2).mean())


def frame_of(video, n, out):
    pl.run(["ffmpeg", "-y", "-v", "error", "-i", video, "-vf", f"select=eq(n\\,{n})", "-frames:v", "1", out])
    return Image.open(out).convert("RGB")


def test_a_one_second_edit_is_exported_for_real_at_1440p_and_4k(client, tmp_path):
    """The real sizes (no shrunk canvas): a title, a caption and a picture, at 1080p and at each larger size."""
    slug, p = animation(client, "A larger export", "16:9")
    buf = io.BytesIO()
    Image.new("RGBA", (100, 100), (255, 0, 0, 255)).save(buf, "PNG")
    r = upload(client, slug, buf.getvalue(), "red.png", name="Red")
    aid, doc = r.get_json()["asset"], r.get_json()["doc"]
    doc["clips"] = [{"id": "c1", "track": "char", "asset": aid, "start": 0, "len": 30, "x": 25, "y": 75},
                    {"id": "t1", "track": "title", "text": "Hello", "start": 0, "len": 30},
                    {"id": "k1", "track": "cap", "text": "A caption", "start": 0, "len": 30}]
    r = client.put(f"/api/projects/{slug}/editor", json={"rev": doc["rev"], "doc": doc}, headers=H)
    assert r.status_code == 200, r.get_json()
    frames = {}
    for level, (W, H_) in (("1080p", (1920, 1080)), ("1440p", (2560, 1440)), ("2160p", (3840, 2160))):
        takes = client.post(f"/api/projects/{slug}/estimate", json={"action": "editor_export", "size": level}, headers=H).get_json()["export"]
        assert (takes["width"], takes["height"], takes["todo"]) == (W, H_, 30)
        run_job(client, slug, action="editor_export", layout="16:9", size=level, captions=True)
        e = next(x for x in client.get(f"/api/projects/{slug}/editor/exports").get_json() if x["size"] == level)
        assert (e["width"], e["height"], e["fps"], e["codec"], e["rendered"]) == (W, H_, 30, "h264", 30)
        folder = p / "editor" / "exports" / e["id"]
        streams = pl.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=codec_name,width,height,r_frame_rate,pix_fmt", "-of", "csv=p=0", folder / "video.mp4"]).strip()
        assert streams == f"h264,{W},{H_},yuv420p,30/1", streams
        assert pl.video_frames(folder / "video.mp4") == 30
        with Image.open(folder / "thumbnail.jpg") as thumb:
            assert thumb.size == (1280, 720)
        f = frames[level] = frame_of(folder / "video.mp4", 15, tmp_path / f"{level}.png")
        assert f.size == (W, H_)
        # The picture where its percentages say: 36 % of the width, centred a quarter in and three quarters down
        cx, cy, half = round(0.25 * W), round(0.75 * H_), 0.18 * W
        assert near(f.getpixel((cx, cy)), (255, 0, 0)) and near(f.getpixel((round(cx - half + 0.004 * W), cy)), (255, 0, 0))
        assert near(f.getpixel((round(cx - half - 0.004 * W), cy)), (0, 0, 0)) and near(f.getpixel((round(cx + half + 0.004 * W), cy)), (0, 0, 0))
        assert near(f.getpixel((cx, round(cy - half - 0.004 * W))), (0, 0, 0)) and near(f.getpixel((cx, round(cy - half + 0.004 * W))), (255, 0, 0))
        # The caption's box in the same place on each: its bottom at 93 % of the height
        box = pl.caption_image("A caption", W, H_)
        assert box[2] + box[0].height == round(0.93 * H_) and box[0].width == pytest.approx(pl.caption_image("A caption", 1920, 1080)[0].width * W / 1920, rel=0.03)
    # The title is drawn at the size, not scaled up: its edge is sharper than the 1080p export's scaled to that size
    for level in ("1440p", "2160p"):
        W, H_ = frames[level].size
        title = (round(0.435 * W), round(0.44 * H_), round(0.565 * W), round(0.56 * H_))   # (the title alone: the picture ends at 43 %)
        scaled = frames["1080p"].resize((W, H_), Image.BICUBIC)
        drawn, up = edge(frames[level], title), edge(scaled, title)
        print(f"title edge at {level}: drawn {drawn:.1f}, the 1080p export scaled up {up:.1f}")
        assert drawn > 1.2 * up, (level, drawn, up)


def near(a, b, tol=30):
    return all(abs(x - y) <= tol for x, y in zip(a, b))
