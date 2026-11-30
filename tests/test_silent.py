"""Silent scenes: a scene without narration that lasts its own few seconds, over its visual and the music (a beat to
let the previous scene sink in). Saving, timing, narration files, captions, the render, Claude's prompts, staleness."""
from __future__ import annotations

import re

import pytest

import pipeline as pl
from helpers import H, needs_ffmpeg, new_project, project, run_job


def test_a_silent_scene_lasts_its_own_seconds(monkeypatch):
    assert pl.silent_seconds({"narration": "Words.", "seconds": 4}) is None   # narrated: its narration decides
    assert pl.silent_seconds({"narration": " ", "seconds": 4}) == 4.0
    assert pl.silent_seconds({"narration": ""}) == pl.SILENT_SECONDS
    assert pl.silent_seconds({"narration": "", "seconds": 99}) == pl.SILENT_MAX
    script = {"scenes": [{"narration": "one two three four five"}, {"narration": "", "seconds": 2.5},
                         {"narration": "one two three four five"}]}
    tl = pl.estimated_timeline(script)
    assert tl[1] == {"speech": 0.0, "pause": 2.5, "duration": 2.5, "frames": 75, "silent": True}
    assert tl[0]["pause"] == pl.SCENE_PAUSE and tl[2]["pause"] == pl.END_PAUSE
    # A Short ending on a silent scene keeps it as it is
    script["scenes"].append({"narration": "", "seconds": 2})
    tl = pl.estimated_timeline(script)
    assert tl[-1]["duration"] == 2.0 and pl.without_ending(tl) == tl


def test_silent_scenes_are_saved_with_their_length(client, fakes):
    slug, P = new_project(client)
    script = project(client, slug)["script"]
    s = script["scenes"]
    url = f"/api/projects/{slug}/script"

    def save(scenes, origin):
        return client.put(url, headers=H, json={"script": dict(script, scenes=scenes), "origin": origin})

    beat = {"narration": "", "seconds": 3, "visual": dict(s[0]["visual"])}
    assert save([s[0], dict(beat, seconds=None), *s[1:]], [0, None, 1, 2, 3]).status_code == 400   # needs its length
    for bad in (0.5, 16, True, "3"):
        r = save([s[0], dict(beat, seconds=bad), *s[1:]], [0, None, 1, 2, 3])
        assert r.status_code == 400 and "silent scene" in r.get_json()["error"], bad
    r = save([s[0], beat, *s[1:]], [0, None, 1, 2, 3])
    assert r.status_code == 200, r.get_json()
    p = r.get_json()
    assert p["script"]["scenes"][1] == {"narration": "", "seconds": 3.0, "visual": s[0]["visual"]}
    assert "seconds" not in p["script"]["scenes"][0]   # (a narrated scene keeps no length of its own)
    assert p["scene_info"][1]["audio"]["state"] == "silent" and 1 not in p["voice_todo"]
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "revoice", "scene": 1})
    assert r.status_code == 400 and "silent" in r.get_json()["error"]


def test_claude_is_told_which_scenes_are_silent_and_never_fills_them():
    script = {"title": "T", "scenes": [{"narration": "Lava meets the sea."}, {"narration": "", "seconds": 3}]}
    assert pl.spoken(script["scenes"][1]) == pl.SILENT_LINE and pl.spoken(script["scenes"][0]) == "Lava meets the sea."
    tr = {"title": "T", "description": "", "tags": [], "thumbnail_text": "", "scenes": ["La lave rencontre la mer.", "(pause)"]}
    assert [s["narration"] for s in pl.translated_script(script, tr)["scenes"]] == ["La lave rencontre la mer.", ""]
    check = {"issues": [{"scene": 1, "fixed_narration": "Words for a silent scene"}]}
    assert pl.apply_fixes(script, check) == 0 and script["scenes"][1]["narration"] == ""


def loudness(path):
    out = pl.subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
                            capture_output=True, text=True).stderr
    value = re.search(r"max_volume: (-?[\d.]+|-inf) dB", out).group(1)
    return -200.0 if value == "-inf" else float(value)


@needs_ffmpeg
def test_a_silent_scene_is_rendered_as_a_pause(client, fakes):
    slug, P = new_project(client)
    script = project(client, slug)["script"]
    s = script["scenes"]
    beat = {"narration": "", "seconds": 2.5, "visual": dict(s[1]["visual"]),
            "callout": {"text": "1969", "anchor": ""}}   # a silent scene can show on-screen text too
    r = client.put(f"/api/projects/{slug}/script", headers=H,
                   json={"script": dict(script, scenes=[s[0], s[1], beat, s[2], s[3]]), "origin": [0, 1, None, 2, 3]})
    assert r.status_code == 200, r.get_json()
    run_job(client, slug, action="voiceover")
    assert len(fakes.tts_calls) == 4   # nothing to narrate for the silent scene
    tl = pl.load_json(P / "timeline.json")
    assert tl[2]["silent"] and tl[2]["duration"] == 2.5 and tl[1]["pause"] == pl.SCENE_PAUSE
    wav = pl.audio_files(P, 2)["wav"]
    assert pl.media_duration(wav) == pytest.approx(2.5, abs=0.01) and loudness(wav) < -80   # silence
    run_job(client, slug, action="visuals")
    run_job(client, slug, action="render")
    assert pl.video_frames(P / "video_only.mp4") == sum(t["frames"] for t in tl)
    # No caption falls inside the silent scene; its on-screen text is timed from its start
    start = tl[0]["duration"] + tl[1]["duration"]
    cues = pl.build_cues(P, project(client, slug)["script"], tl)
    assert cues and not any(start <= c[0] < start + 2.5 for c in cues)
    [callout] = [c for c in pl.scene_callouts(P, project(client, slug)["script"], tl) if c]
    assert callout["text"] == "1969" and 0 <= callout["start"] < 1 and callout["end"] <= 2.5
    p = project(client, slug)
    assert p["video"] == "ready" and p["scene_info"][2]["audio"]["state"] == "silent"

    # A longer pause is a change the video names, and the next render times it again
    script = p["script"]
    script["scenes"][2]["seconds"] = 4
    assert client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script}).status_code == 200
    p = project(client, slug)
    assert p["video"] == "outdated" and p["video_changes"] == ["Silent scene changed (scene 3)"]
    assert p["scene_info"][2]["shot_plan"][0]["seconds"] == 4.0   # (the Visuals tab knows the new length already)
    run_job(client, slug, action="render")
    assert pl.load_json(P / "timeline.json")[2]["duration"] == 4.0
    assert pl.media_duration(wav) == pytest.approx(4.0, abs=0.01)
