"""Importing prepared scenes into the editor (TASK-031): visuals, narration, music, callouts and captions as a
document timed like the next render."""
from __future__ import annotations

import io

import pytest

import pipeline as pl
from helpers import H, needs_ffmpeg, new_project, project, run_job
from test_staleness import save

pytestmark = needs_ffmpeg


def prepared(client):
    """A project with its fake narration (sine tones with timings) and visuals (PNGs) in place."""
    slug, P = new_project(client)
    run_job(client, slug, action="voiceover")
    run_job(client, slug, action="visuals")
    return slug, P


def by_track(doc, track):
    return [c for c in doc["clips"] if c["track"] == track]


def test_scenes_narration_and_captions_come_in_on_their_tracks(client, fakes):
    slug, P = prepared(client)
    script = project(client, slug)["script"]
    timeline = pl.load_json(P / "timeline.json")
    assert client.get(f"/api/projects/{slug}/editor").get_json()["preview"] == \
        {"scenes": 4, "shots": 4, "narration": 4, "captions": "Linked to narration"}
    doc = pl.import_scenes(P)
    assert doc["canvas"] == "16:9" and doc["rev"] == 1
    bgs = by_track(doc, "bg")
    starts = [0]
    for tl in timeline[:-1]:
        starts.append(starts[-1] + round(pl.scene_entry(script["scenes"][len(starts) - 1], tl["speech"], len(starts) - 1, 4)["frames"]))
    assert [c["start"] for c in bgs] == starts and [c["len"] for c in bgs] == \
        [pl.scene_entry(s, t["speech"], i, 4)["frames"] for i, (s, t) in enumerate(zip(script["scenes"], timeline))]
    assert pl.timeline_length(doc) == sum(c["len"] for c in bgs)
    # Stills zoom in, out, in, out as the render does; the first scene has no transition, the rest cross-fade
    assert [(c["kfs"][0]["scale"], c["kfs"][-1]["scale"]) for c in bgs] == [(100, 120), (120, 100), (100, 120), (120, 100)]
    assert "transition" not in bgs[0] and all(c["transition"] == {"effect": "fade", "frames": 15} for c in bgs[1:])
    first = doc["assets"][bgs[0]["asset"]]
    assert first["kind"] == "image" and first["file"] == "assets/scene_00.png" and (first["width"], first["height"]) == (1600, 900)
    assert first["name"] in ("query 0", "Scene 1") and first["meta"] == "Prepared shot · NASA" and "NASA" in first["prov"]["text"]
    nars = by_track(doc, "nar")
    assert [c["start"] for c in nars] == starts and all(c["vol"] == 80 for c in nars)
    for c, tl in zip(nars, timeline):
        a = doc["assets"][c["asset"]]
        assert a["kind"] == "audio" and a["file"].startswith("audio/scene_0") and a["file"].endswith(".mp3")
        assert a["align"].endswith(".json") and c["len"] == pytest.approx(tl["speech"] * 30, abs=2)
        assert a["prov"]["text"] == "ElevenLabs narration · AI voice"
    caps = by_track(doc, "cap")
    cues = pl.build_cues(P, script, pl.current_timeline(P, script))
    assert len(caps) == len(cues) > 4 and [c["text"] for c in caps] == [text for _, _, text in cues]
    assert all(c["link"] == f"nar{max(i for i in range(4) if starts[i] <= c['start']):02d}" for c in caps)
    assert by_track(doc, "mus") == [] and by_track(doc, "title") == []
    # The ending: the last picture fades out over the ending's last 2 seconds
    last = bgs[-1]["kfs"]
    assert last[-1]["op"] == 0 and last[-1]["f"] == bgs[-1]["len"] and last[-2]["f"] == bgs[-1]["len"] - 60 and last[-2]["op"] == 100
    assert last[-2]["scale"] == pytest.approx(100 + 20 * 60 / bgs[-1]["len"], abs=0.01)   # the zoom out goes on underneath
    assert (P / "editor" / "revisions" / "000001.json").exists()
    assert pl.list_revisions(P)[0]["reason"] == "import"


def test_the_import_follows_shots_trims_silence_callouts_and_music(client, fakes, tmp_path, monkeypatch):
    slug, P = prepared(client)
    script = project(client, slug)["script"]
    # A clip on scene 1 (6 s: red then blue), trimmed to its first 2 seconds, in a 3-visual scene
    clip = tmp_path / "mine.mp4"
    pl.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=red:size=320x180:rate=30:duration=3", "-f", "lavfi", "-i",
            "color=c=blue:size=320x180:rate=30:duration=3", "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]",
            "-map", "[v]", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", clip])
    r = client.post(f"/api/projects/{slug}/scenes/0/visual", headers=H, content_type="multipart/form-data",
                    data={"file": (io.BytesIO(clip.read_bytes()), "mine.mp4"), "credit": "Me"})
    assert r.status_code == 200, r.get_json()
    assert client.post(f"/api/projects/{slug}/scenes/0/trim", headers=H, json={"start": 0, "end": 2}).status_code == 200
    # A callout on scene 2, a silent scene after it, and music that stops at scene 4
    lib = tmp_path / "music"
    lib.mkdir()
    pl.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "aevalsrc=0.3*sin(2*PI*220*t):s=44100:d=4", "-ac", "2", lib / "calm.wav"])
    monkeypatch.setattr(pl, "MUSIC_PATH", lib)
    script = project(client, slug)["script"]
    script["scenes"][1]["callout"] = {"text": "4 cm a year", "anchor": "narration"}
    script["scenes"][3]["music"] = "none"
    scenes = script["scenes"][:2] + [{"narration": "", "seconds": 2, "visual": {"source": "nasa", "query": "stars"}}] \
        + script["scenes"][2:]
    p = save(client, slug, dict(script, scenes=scenes), origin=[0, 1, None, 2, 3])
    assert len(p["script"]["scenes"]) == 5
    doc = pl.import_scenes(P, "9:16")
    assert doc["canvas"] == "9:16"
    timeline = pl.current_timeline(P, p["script"])
    starts = [sum(t["frames"] for t in timeline[:i]) for i in range(5)]
    bgs = by_track(doc, "bg")
    # Scene 1: the 2-second part of the clip repeats to fill the scene
    s0 = [c for c in bgs if c["start"] < starts[1]]
    assert all(c["asset"] == s0[0]["asset"] and c["in"] == 0 and not c.get("kfs") for c in s0) and len(s0) >= 2
    assert all(c["len"] == 60 for c in s0[:-1]) and sum(c["len"] for c in s0) == timeline[0]["frames"]
    a0 = doc["assets"][s0[0]["asset"]]
    assert a0["kind"] == "video" and a0["frames"] == 180 and a0["prov"] == {"provider": "Your file", "license": "", "credit": "Me",
                                                                              "chosen": "upload", "text": "Your file"}
    # The new silent scene has no visual fetched yet, so nothing shows there (a gap); no narration or captions either,
    # and the scenes after it keep their timing
    assert not [c for c in bgs if starts[2] <= c["start"] < starts[3]] and timeline[2]["frames"] == 60
    nars = by_track(doc, "nar")
    assert [c["start"] for c in nars] == [starts[0], starts[1], starts[3], starts[4]]
    assert not any(starts[2] <= c["start"] < starts[3] for c in by_track(doc, "cap"))
    # The callout is a title in scene 2
    titles = by_track(doc, "title")
    assert len(titles) == 1 and titles[0]["text"] == "4 cm a year" and starts[1] <= titles[0]["start"] < starts[3]
    assert titles[0]["y"] == 80 and titles[0]["scale"] == 60
    # The music runs over scenes 1 to 4 (the "none" cue moved with its scene to 5th place), repeating the 4-second
    # track, at a level under the narration
    mus = by_track(doc, "mus")
    assert mus and mus[0]["start"] == 0 and sum(c["len"] for c in mus) == starts[4] and all(c["len"] <= 120 for c in mus)
    assert all(1 <= c["vol"] < 80 for c in mus) and mus[-1]["fade_out"] == 0   # it stops before the ending
    assert doc["duck"] == pl.EDITOR_DUCK_DB > 0, "it ducks under the narration, as the scene render does (MUSIC_DUCKING)"
    m = doc["assets"][mus[0]["asset"]]
    assert m["file"] == "editor/media/music_calm.wav" and (P / m["file"]).exists() and m["frames"] == 120
    assert pl.import_preview(P) == {"scenes": 5, "shots": 4, "narration": 4, "captions": "Linked to narration"}


def test_importing_over_the_api_keeps_an_existing_edit_as_a_revision(client, fakes):
    slug, P = prepared(client)
    assert client.post(f"/api/projects/{slug}/editor/import", json={"canvas": "4:3"}, headers=H).status_code == 400
    r = client.post(f"/api/projects/{slug}/editor/import", json={}, headers=H)
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["doc"]["canvas"] == "16:9" and r.get_json()["frames"] > 0 and r.get_json()["state"]["clips"] > 8
    assert r.get_json()["urls"][by_track(r.get_json()["doc"], "nar")[0]["asset"]]["waveform"].endswith("/editor/waveform/n00")
    doc = r.get_json()["doc"]
    doc["clips"].append({"id": "t", "track": "title", "text": "Mine", "start": 0, "len": 30})
    assert client.put(f"/api/projects/{slug}/editor", json={"rev": 1, "doc": doc}, headers=H).status_code == 200
    assert client.post(f"/api/projects/{slug}/editor/import", json={"canvas": "9:16"}, headers=H).status_code == 409
    r = client.post(f"/api/projects/{slug}/editor/import", json={"canvas": "9:16", "replace": True}, headers=H)
    assert r.status_code == 200 and r.get_json()["doc"]["rev"] == 3 and r.get_json()["doc"]["canvas"] == "9:16"
    reasons = [(x["rev"], x["reason"]) for x in client.get(f"/api/projects/{slug}/editor/revisions").get_json()]
    assert reasons[:3] == [(3, "import"), (2, "replace"), (1, "import")]
    with pytest.raises(ValueError, match="no script"):
        pl.import_scenes(pl.PROJECTS_DIR / "nowhere")
