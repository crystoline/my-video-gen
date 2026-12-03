"""The pause after each scene's narration (SCENE_PAUSE) and the ending (END_PAUSE): scene timing, the narration
files, the picture and sound fading out at the end, the Short, settings and staleness."""
from __future__ import annotations

import re

import pytest

import pipeline as pl
from helpers import H, needs_ffmpeg, new_project, project, run_job


def test_each_scene_pauses_after_its_narration_and_the_last_one_holds(monkeypatch):
    monkeypatch.setattr(pl, "SCENE_PAUSE", 0.75)
    monkeypatch.setattr(pl, "END_PAUSE", 2.5)
    script = {"scenes": [{"narration": "one two three four five"}] * 3}   # 2 s of speech each at 150 words a minute
    tl = pl.estimated_timeline(script)
    assert [t["pause"] for t in tl] == [0.75, 0.75, 2.5]
    assert [t["duration"] for t in tl] == [pytest.approx(2.75, abs=1 / 30), pytest.approx(2.75, abs=1 / 30), pytest.approx(4.5)]
    assert all(t["frames"] == round(t["duration"] * pl.FPS) for t in tl)
    # The Short never ends on the video's ending: its last scene pauses like the others
    short = pl.without_ending(tl)
    assert short[:2] == tl[:2] and short[2]["duration"] == pytest.approx(2.75, abs=1 / 30) and tl[2]["pause"] == 2.5
    # With no ending, the last scene pauses like the others too
    monkeypatch.setattr(pl, "END_PAUSE", 0)
    assert pl.estimated_timeline(script)[-1]["pause"] == 0.75
    assert pl.ending_fade() == 0


def test_a_scene_can_set_its_own_pause(monkeypatch):
    """TASK-051: a scene's own "pause" (0 to 3 s) replaces SCENE_PAUSE after its narration; the ending still holds
    on the last scene, and the Short's last scene pauses as it would without the ending."""
    monkeypatch.setattr(pl, "SCENE_PAUSE", 0.5)
    monkeypatch.setattr(pl, "END_PAUSE", 2.5)
    words = "one two three four five"   # 2 s of speech at 150 words a minute
    script = {"scenes": [{"narration": words, "pause": 1.5}, {"narration": words, "pause": 0},
                         {"narration": words, "pause": 9}, {"narration": words, "pause": "x"}, {"narration": words, "pause": 1}]}
    tl = pl.estimated_timeline(script)
    assert [t["pause"] for t in tl] == [1.5, 0, 3.0, 0.5, 2.5]
    assert tl[0]["frames"] == round(3.5 * pl.FPS) and tl[1]["frames"] == round(2 * pl.FPS)
    short = pl.without_ending(tl)
    assert short[:4] == tl[:4] and short[-1]["pause"] == 1 and short[-1]["frames"] == round(3 * pl.FPS)
    monkeypatch.setattr(pl, "END_PAUSE", 0)
    assert pl.estimated_timeline(script)[-1]["pause"] == 1 and "plain" not in pl.estimated_timeline(script)[-1]
    # A timeline saved before the pause without the ending was kept: the other scenes' pause, as before
    old = [dict(t) for t in tl]
    del old[-1]["plain"]
    assert pl.without_ending(old)[-1]["pause"] == 0.5
    assert [pl.own_pause(x) for x in ({}, {"pause": True}, {"pause": None}, {"pause": -1}, {"pause": 2})] == [None, None, None, 0.0, 2.0]


def test_a_scenes_own_pause_is_saved_checked_and_part_of_the_video(client, fakes):
    slug, P = new_project(client)
    script = project(client, slug)["script"]
    url = f"/api/projects/{slug}/script"
    for bad in (3.5, -1, "1", True):
        script["scenes"][1]["pause"] = bad
        r = client.put(url, json={"script": script}, headers=H)
        assert r.status_code == 400 and "Scene 2: the pause after the narration is 0 to 3 seconds" in r.get_json()["error"], bad
    script["scenes"][1]["pause"] = 1.25
    script["scenes"][2]["pause"] = None
    assert client.put(url, json={"script": script}, headers=H).status_code == 200
    saved = project(client, slug)["script"]["scenes"]
    assert saved[1]["pause"] == 1.25 and "pause" not in saved[2] and "pause" not in saved[0]
    inputs = pl.video_inputs(P, pl.load_json(P / "script.json"))
    assert inputs["scenes"][1]["pause"] == 1.25 and "pause" not in inputs["scenes"][0], "left out when unset, as in older renders"
    new = dict(inputs, scenes=[dict(s) for s in inputs["scenes"]])
    new["scenes"][1]["pause"] = 2.0
    assert pl.video_changes(inputs, new) == ["Pause after the narration changed (scene 2)"]
    del new["scenes"][1]["pause"]
    assert pl.video_changes(inputs, new) == ["Pause after the narration changed (scene 2)"]
    assert pl.video_changes(inputs, inputs) == []
    # A silent scene keeps only its length
    script = project(client, slug)["script"]
    script["scenes"][3] = {"narration": "", "seconds": 4, "pause": 2, "visual": script["scenes"][3]["visual"]}
    assert client.put(url, json={"script": script}, headers=H).status_code == 200
    assert "pause" not in project(client, slug)["script"]["scenes"][3]


def mean_color(video, t):
    raw = pl.subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1",
                             "-vf", "scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    return sum(raw[:3])


def loudness(video, start, seconds=0.3):
    out = pl.subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-ss", f"{start:.3f}", "-t", str(seconds),
                             "-i", str(video), "-af", "volumedetect", "-vn", "-f", "null", "-"],
                            capture_output=True, text=True).stderr
    return float(re.search(r"mean_volume: (-?[\d.]+|-inf) dB", out).group(1).replace("-inf", "-200"))


@needs_ffmpeg
def test_the_video_ends_by_holding_and_fading_out(client, fakes, monkeypatch, tmp_path):
    assert (pl.SCENE_PAUSE, pl.END_PAUSE) == (0.75, 2.5)   # the defaults
    music = tmp_path / "bed.mp3"   # music that keeps going, so the fade can be heard
    pl.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "anoisesrc=color=pink:duration=30:amplitude=0.5", "-ac", "2", music])
    monkeypatch.setenv("MUSIC_PATH", str(music))   # (kept when saving Settings reloads them)
    pl.configure()
    slug, P = new_project(client)
    run_job(client, slug, action="voiceover")
    run_job(client, slug, action="visuals")
    run_job(client, slug, action="render")
    tl = pl.load_json(P / "timeline.json")
    assert [t["pause"] for t in tl] == [0.75, 0.75, 0.75, 2.5]
    for t in tl:   # each narration file is padded to its scene's length
        assert t["frames"] == round((t["speech"] + t["pause"]) * pl.FPS)
    assert [pl.media_duration(pl.audio_files(P, k)["wav"]) for k in range(4)] == \
        [pytest.approx(t["duration"], abs=0.01) for t in tl]
    total = sum(t["frames"] for t in tl) / pl.FPS
    final = P / "final.mp4"
    assert abs(pl.media_duration(final) - total) < 0.15
    # The picture holds after the last words, then fades to black; the music fades out with it
    assert mean_color(final, total - 2.4) > 60 and mean_color(final, total - 0.05) < 30
    assert loudness(final, total - 0.25, 0.2) < loudness(final, total - 2.3) - 10

    # The Short made from the last scenes ends where the narration's pause does: no long hold, no fade
    client.put(f"/api/projects/{slug}/short", headers=H, json={"first": 2, "last": 3})
    run_job(client, slug, action="short")
    short = P / "short" / "short.mp4"
    expect = (tl[2]["frames"] + round((tl[3]["speech"] + 0.75) * pl.FPS)) / pl.FPS
    assert abs(pl.media_duration(short) - expect) < 0.15
    assert mean_color(short, expect - 0.05) > 60

    # A longer pause after each scene re-times the scenes (and their narration files) at the next render
    r = client.put("/api/settings", headers=H, json={"SCENE_PAUSE": 1.0})
    assert r.status_code == 200, r.get_json()
    p = project(client, slug)
    assert p["video"] == "outdated" and p["video_changes"] == ["Pause after each scene changed"]
    run_job(client, slug, action="render")
    tl2 = pl.load_json(P / "timeline.json")
    assert [t["pause"] for t in tl2] == [1.0, 1.0, 1.0, 2.5]
    assert pl.media_duration(pl.audio_files(P, 0)["wav"]) == pytest.approx(tl2[0]["duration"], abs=0.01)
    assert pl.video_frames(P / "video_only.mp4") == sum(t["frames"] for t in tl2)
    assert project(client, slug)["video"] == "ready"


def test_pause_settings_are_validated_and_named(client):
    for bad in ({"SCENE_PAUSE": -1}, {"SCENE_PAUSE": 4}, {"END_PAUSE": -0.5}, {"END_PAUSE": 11}):
        assert client.put("/api/settings", headers=H, json=bad).status_code == 400, bad
    assert client.put("/api/settings", headers=H, json={"SCENE_PAUSE": 0.5, "END_PAUSE": 0}).status_code == 200
    assert (pl.SCENE_PAUSE, pl.END_PAUSE) == (0.5, 0)
    settings = {"crossfade": 0.5, "callouts": True}
    old = {"scenes": [], "settings": settings}   # rendered before the pauses could be set: 0.35 s and no ending
    now = {"scenes": [], "settings": dict(settings, scene_pause=0.35, end_pause=0)}
    assert pl.video_changes(old, now) == []
    assert pl.video_changes(old, dict(now, settings=dict(now["settings"], end_pause=2.5))) == ["Ending changed"]
