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
    est = client.post(f"/api/projects/{slug}/estimate", json={"action": "editor_export"}, headers=H)
    assert est.status_code == 200 and est.get_json()["items"] == []
    bad = client.post(f"/api/projects/{slug}/jobs", json={"action": "editor_export", "range": "clip:nope"}, headers=H)
    assert bad.status_code == 400 and "no longer" in bad.get_json()["error"]
    assert client.post(f"/api/projects/{slug}/jobs", json={"action": "editor_export", "layout": "4:3"}, headers=H).status_code == 400
    j = run_job(client, slug, action="editor_export", layout="16:9", range="all", captions=True)
    assert j["label"] == f"Export revision {rev} (16:9)" and j["stage"]["name"] == "Rendering the picture"
    exports = client.get(f"/api/projects/{slug}/editor/exports").get_json()
    assert len(exports) == 1
    e = exports[0]
    assert e["status"] == "done" and e["name"] == f"Export r{rev}" and e["layout"] == "16:9" and e["frames"] == 120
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
    # An empty timeline cannot be exported; a project without an edit neither
    doc = client.get(f"/api/projects/{slug}/editor").get_json()["doc"]
    doc["clips"] = []
    client.put(f"/api/projects/{slug}/editor", json={"rev": doc["rev"], "doc": doc}, headers=H)
    r = client.post(f"/api/projects/{slug}/jobs", json={"action": "editor_export"}, headers=H)
    assert r.status_code == 400 and "nothing to export" in r.get_json()["error"]
    other, _ = animation(client, "No edit yet")
    (pl.PROJECTS_DIR / other / "editor" / "timeline.json").unlink()
    assert client.post(f"/api/projects/{other}/jobs", json={"action": "editor_export"}, headers=H).status_code == 409
