"""Music cues: a scene can change the music (another track, or none) from that scene on."""
from __future__ import annotations

import re

import pytest

import pipeline as pl
from helpers import H, needs_ffmpeg, new_project, project, run_job
from test_staleness import rendered_project, save


@pytest.fixture()
def tracks(tmp_path, monkeypatch):
    """A music folder with three stand-in tracks, used as the default (a different track per video)."""
    lib = tmp_path / "music"
    lib.mkdir()
    for name in ("a-track.mp3", "b-track.mp3", "c-track.wav"):
        (lib / name).write_bytes(b"x")
    monkeypatch.setattr(pl, "MUSIC_PATH", lib)
    return lib


def tone(path, freq, seconds=2, amp=0.5):
    pl.run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"aevalsrc={amp}*sin(2*PI*{freq}*t):s=44100:d={seconds}",
            "-ac", "2", path])
    return path


def summary(sections):
    return [(s["track"].name if s["track"] else None, s["seconds"], s["first"]) for s in sections]


def test_cues_split_the_music_into_sections(tracks):
    base = tracks / "a-track.mp3"
    script = {"scenes": [{}, {}, {"music": "b-track.mp3"}, {}, {"music": "none"}, {"music": "b-track.mp3"},
                         {"music": "deleted.mp3"}, {"music": "a-track.mp3"}]}
    timeline = [{"duration": 10.0}] * 8
    # A track keeps playing until a cue changes it; a cue for a track that is gone changes nothing
    assert summary(pl.music_sections(script, timeline, base)) == [
        ("a-track.mp3", 20.0, 0), ("b-track.mp3", 20.0, 2), (None, 10.0, 4), ("b-track.mp3", 20.0, 5),
        ("a-track.mp3", 10.0, 7)]
    # A Short that starts mid-video hears what is playing there
    assert summary(pl.music_sections(script, timeline, base, scenes=[3, 4])) == [
        ("b-track.mp3", 10.0, 3), (None, 10.0, 4)]
    # A cue on the first scene replaces the video's own track; without cues there is one section
    script["scenes"][0]["music"] = "c-track.wav"
    assert summary(pl.music_sections(script, timeline, base))[0] == ("c-track.wav", 20.0, 0)
    assert summary(pl.music_sections({"scenes": [{}, {}]}, timeline[:2], None)) == [(None, 20.0, 0)]
    assert [pl.music_cue(s) for s in ({"music": "x.mp3"}, {"music": "none"}, {"music": ""}, {"music": 3}, {})] \
        == ["x.mp3", "none", None, None, None]


def band_level(path, start, freq) -> float:
    """RMS level in dB of one frequency band over 0.6 s from `start` (-200 for silence)."""
    out = pl.subprocess.run(["ffmpeg", "-hide_banner", "-ss", str(start), "-t", "0.6", "-i", str(path), "-af",
                             f"bandpass=f={freq}:width_type=q:width=4,bandpass=f={freq}:width_type=q:width=4,astats",
                             "-f", "null", "-"], capture_output=True, text=True).stderr
    value = re.findall(r"RMS level dB: (\S+)", out)[-1]   # the last one is the overall level
    return -200.0 if value == "-inf" else float(value)


@needs_ffmpeg
def test_the_music_bed_changes_track_at_each_cue(tmp_path):
    # Mastered 24 dB apart: each track is levelled on its own
    low, high = tone(tmp_path / "low.wav", 300, amp=0.8), tone(tmp_path / "high.wav", 2000, amp=0.05)
    sections = [{"track": low, "seconds": 3.0, "first": 0}, {"track": None, "seconds": 3.0, "first": 1},
                {"track": high, "seconds": 3.0, "first": 2}, {"track": low, "seconds": 3.0, "first": 3}]
    inputs, graph = pl.music_bed(sections, 0)
    out = tmp_path / "bed.wav"
    pl.run(["ffmpeg", "-y", *inputs, "-filter_complex", f"{graph}[m]", "-map", "[m]", "-t", "12", out])
    assert abs(pl.media_duration(out) - 12) < 0.1
    # Each section's own track plays away from the cross-fades (centred on the changes, 2 s long)
    lo, hi = band_level(out, 0.5, 300), band_level(out, 0.5, 2000)
    assert lo > -60 and lo > hi + 15, (lo, hi)
    assert band_level(out, 4.2, 300) < -70 and band_level(out, 4.2, 2000) < -70      # the silent section
    lo, hi = band_level(out, 7.2, 300), band_level(out, 7.2, 2000)
    assert hi > -60 and hi > lo + 15, (lo, hi)
    lo, hi = band_level(out, 10.4, 300), band_level(out, 10.4, 2000)
    assert lo > -60 and lo > hi + 15, (lo, hi)                                        # the first track again
    # Levelled on its own, the quiet track comes out about as loud as the loud one (loudness weighting counts
    # high tones a few dB louder, so allow for that)
    assert abs(band_level(out, 0.5, 300) - band_level(out, 7.2, 2000)) < 8
    assert pl.music_bed([{"track": None, "seconds": 5.0, "first": 0}] * 2, 0) == ([], None)


@needs_ffmpeg
def test_a_video_with_music_cues_renders_with_them(client, fakes, tracks, monkeypatch):
    tone(tracks / "a-track.mp3", 300, 3)
    tone(tracks / "b-track.mp3", 2000, 3)
    slug, P = new_project(client)
    script = project(client, slug)["script"]
    script["scenes"][2]["music"] = "b-track.mp3"
    script["scenes"][3]["music"] = "none"
    assert client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script}).status_code == 200
    run_job(client, slug, action="voiceover")
    run_job(client, slug, action="visuals")
    j = run_job(client, slug, action="render")
    track = pl.load_meta(P)["music"]   # the video's own track, picked from the folder
    assert any("music cues" in line and "b-track.mp3" in line for line in j["lines"]), j["lines"]
    tl = pl.load_json(P / "timeline.json")
    assert abs(pl.media_duration(P / "final.mp4") - sum(t["frames"] for t in tl) / pl.FPS) < 0.15
    p = project(client, slug)
    assert p["video"] == "ready" and p["video_changes"] == []
    assert p["music"]["cues"] == [{"scene": 2, "music": "b-track.mp3"}, {"scene": 3, "music": "none"}]
    assert track in ("a-track.mp3", "b-track.mp3", "c-track.wav")

    # The Short of the last two scenes starts with the cued track and ends in silence
    client.put(f"/api/projects/{slug}/short", headers=H, json={"first": 2, "last": 3})
    j = run_job(client, slug, action="short")
    assert any("music cues" in line for line in j["lines"]), j["lines"]


def test_music_cues_are_checked_saved_and_named_as_changes(client, fakes, tracks):
    slug, P = rendered_project(client)
    script = project(client, slug)["script"]
    pl.save_meta(P, dict(pl.load_meta(P), music="a-track.mp3", music_auto=False))   # the video's own track
    pl.save_render_record(P, "video", pl.video_inputs(P, script))
    for bad in ("missing.mp3", "../music/a-track.mp3", 5):
        script["scenes"][2]["music"] = bad
        r = client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script})
        assert r.status_code == 400 and "music" in r.get_json()["error"], bad
    script["scenes"][2]["music"] = "b-track.mp3"
    script["scenes"][3]["music"] = "none"
    p = save(client, slug, script)
    assert [s.get("music") for s in p["script"]["scenes"]] == [None, None, "b-track.mp3", "none"]
    assert p["video"] == "outdated" and p["video_changes"] == ["Music cue changed (scenes 3, 4)"]
    assert p["music"]["cues"] == [{"scene": 2, "music": "b-track.mp3"}, {"scene": 3, "music": "none"}]
    # A cue whose track has since left the library can still be saved with the script (and changes nothing)
    (tracks / "b-track.mp3").unlink()
    assert save(client, slug, script)["script"]["scenes"][2]["music"] == "b-track.mp3"
    script["scenes"][2]["music"] = None
    script["scenes"][3]["music"] = None
    p = save(client, slug, script)
    assert p["video"] == "ready", p["video_changes"]
