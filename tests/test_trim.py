"""Using part of a clip: a start and an end time per clip (main visual or extra shot), the cut it is rendered
from, how long it counts for, the web UI's endpoint and what it shows, and staleness."""
from __future__ import annotations

import io

import pytest

import pipeline as pl
from helpers import H, needs_ffmpeg, new_project, project


def test_the_part_of_a_clip_that_is_used():
    clip = {"kind": "video", "path": "x.mp4", "seconds": 10.0}
    assert pl.clip_range(clip) == (0.0, 10.0) and pl.clip_seconds(clip) == 10.0
    assert pl.clip_range(dict(clip, start=2, end=6)) == (2.0, 6.0) and pl.clip_seconds(dict(clip, start=2, end=6)) == 4.0
    assert pl.clip_range(dict(clip, start=7)) == (7.0, 10.0)
    assert pl.clip_range(dict(clip, end=30)) == (0.0, 10.0)                # (never past its end)
    assert pl.clip_range(dict(clip, start=5, end=3)) == (5.0, 10.0)         # (an end before the start: to the end)
    assert pl.clip_range({"kind": "image", "path": "x.jpg"}) is None and pl.clip_length(dict(clip, start=2)) == 10.0
    # Automatic counts a trimmed clip as the part used, so a short part brings in another visual
    assert pl.shots_wanted(8, None, [dict(clip, start=6)]) == 2 and pl.shots_wanted(8, None, [clip]) == 1


def red_then_blue(path, seconds=3):
    pl.run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=red:size=320x180:rate=30:duration={seconds}",
            "-f", "lavfi", "-i", f"color=c=blue:size=320x180:rate=30:duration={seconds}",
            "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0", "-pix_fmt", "yuv420p", path])
    return path


def color(video, t):
    raw = pl.subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(video), "-frames:v", "1",
                             "-vf", "scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    return tuple(raw[:3])


@needs_ffmpeg
def test_a_trimmed_clip_is_rendered_from_its_part(tmp_path, monkeypatch):
    (tmp_path / "assets").mkdir()
    src = red_then_blue(tmp_path / "assets" / "scene_00.mp4")
    clip = {"kind": "video", "path": str(src), "start": 3.2}   # the blue half only
    timeline = [{"frames": 45, "duration": 1.5}]
    pl.render_segments(tmp_path, timeline, [clip], size=(320, 180))
    seg = tmp_path / "segments" / "seg_00.mp4"
    r, g, b = color(seg, 0.3)
    assert b > 150 and r < 90
    cuts = list((tmp_path / "assets" / "trims").glob("scene_00_*.mp4"))
    assert len(cuts) == 1 and pl.media_duration(cuts[0]) == pytest.approx(2.8, abs=0.1)
    # Another part is cut again (the old cut goes) and the scene is rendered again
    logs = []
    monkeypatch.setattr(pl, "LOG_HOOKS", [logs.append])
    clip.update(start=0.5, end=2.0)   # the red half
    pl.render_segments(tmp_path, timeline, [clip], size=(320, 180))
    assert any("has a new visual" in line for line in logs)
    r, g, b = color(seg, 0.3)
    assert r > 150 and b < 90
    assert len(list((tmp_path / "assets" / "trims").glob("scene_00_*.mp4"))) == 1


@needs_ffmpeg
def test_trimming_a_clip_in_the_web_ui(client, fakes, tmp_path):
    slug, P = new_project(client)
    src = red_then_blue(tmp_path / "mine.mp4")
    r = client.post(f"/api/projects/{slug}/scenes/0/visual", headers=H, content_type="multipart/form-data",
                    data={"file": (io.BytesIO(src.read_bytes()), "mine.mp4"), "credit": ""})
    assert r.status_code == 200, r.get_json()
    script = project(client, slug)["script"]
    before = pl.video_inputs(P, script)
    url = f"/api/projects/{slug}/scenes/0/trim"
    r = client.post(url, headers=H, json={"start": 1, "end": 2.5})
    assert r.status_code == 200, r.get_json()
    a = r.get_json()["scene_info"][0]["asset"]
    assert (a["start"], a["end"], a["length"]) == (1.0, 2.5, pytest.approx(6.0, abs=0.1))
    # 1.5 s used: Automatic wants another visual for the rest, and until it is fetched the short part loops
    info = r.get_json()["scene_info"][0]
    assert info["shots_auto"] == 2 and info["shot_plan"] == [{"seconds": pytest.approx(info["shot_plan"][0]["seconds"]),
                                                             "loops": True}]
    m = pl.load_json(P / "assets.json")
    assert (m[0]["start"], m[0]["end"]) == (1.0, 2.5)
    assert pl.video_changes(before, pl.video_inputs(P, script)) == ["Visuals changed (scene 1)"]
    # The clip's own start or end, or none, clears that side
    r = client.post(url, headers=H, json={"start": 0, "end": None})
    assert r.status_code == 200 and "start" not in pl.load_json(P / "assets.json")[0]
    assert pl.video_changes(before, pl.video_inputs(P, script)) == []
    for bad in ({"start": 3, "end": 2}, {"start": 2, "end": 2.2}, {"start": -1}, {"end": 99}, {"start": "1"},
                {"start": 1, "shot": 2}):
        r = client.post(url, headers=H, json=bad)
        assert r.status_code == 400, bad
    r = client.post(f"/api/projects/{slug}/scenes/1/trim", headers=H, json={"start": 1})   # (scene 2 has no clip)
    assert r.status_code == 400 and "Only a clip" in r.get_json()["error"]
