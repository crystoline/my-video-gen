"""A scene's visuals: how many Automatic gives (from the scene's length and its clips), how they share the scene,
and fetching, keeping, moving, crediting and rendering the extra shots."""
from __future__ import annotations

import json

import pytest
from PIL import Image

import pipeline as pl
from helpers import H, needs_ffmpeg, new_project, png_bytes, project, run_job

PIC = {"kind": "image", "path": "x.jpg"}


def clip(seconds):
    return {"kind": "video", "path": "x.mp4", "seconds": seconds}


def test_how_many_visuals_automatic_gives(monkeypatch):
    # With no limit on pictures (the default), a picture fills a scene; a clip plays once, so a shorter one needs
    # another visual after it (one still to be found counts as a picture)
    assert pl.shots_wanted(40) == 1 and pl.shots_wanted(40, None, [PIC]) == 1
    assert pl.shots_wanted(20, None, [clip(25)]) == 1
    assert pl.shots_wanted(20, None, [clip(8)]) == 2
    assert pl.shots_wanted(20, None, [clip(8), clip(6)]) == 3
    assert pl.shots_wanted(20, None, [clip(8), clip(15)]) == 2
    assert pl.shots_wanted(200, None, [clip(5)] * 8) == pl.MAX_SHOTS
    # SHOT_SECONDS is the longest one picture stays on screen
    monkeypatch.setattr(pl, "SHOT_SECONDS", 10)
    assert [pl.shots_wanted(d) for d in (6, 10, 12, 21, 29, 35, 90)] == [1, 1, 2, 3, 3, 4, pl.MAX_SHOTS]
    assert pl.shots_wanted(25, None, [clip(20)]) == 2 and pl.shots_wanted(25, None, [PIC, clip(20)]) == 2
    # A scene's own number of visuals wins, whatever its length and clips
    assert pl.shots_wanted(6, 4) == 4 and pl.shots_wanted(90, 1, [clip(2)]) == 1
    assert [pl.shot_setting(s) for s in ({"shots": 2}, {"shots": 9}, {"shots": 0}, {"shots": True}, {"shots": "2"},
                                         {}, None)] == [2, pl.MAX_SHOTS, None, None, None, None, None]


def test_how_a_scene_is_shared_between_its_visuals():
    assert pl.split_frames(300, [PIC, PIC, PIC]) == [100, 100, 100]
    assert pl.split_frames(301, [PIC, PIC]) == [151, 150]
    # A clip shorter than its share plays once, in full, and leaves the rest to the others
    assert pl.split_frames(300, [clip(2), PIC, PIC]) == [60, 120, 120]
    assert pl.split_frames(300, [clip(4), clip(20)]) == [120, 180]
    # Clips too short together, with no picture to take the rest, loop in proportion to their length
    assert pl.split_frames(300, [clip(2), clip(3)]) == [120, 180]
    assert pl.split_frames(90, [clip(1)]) == [90]


@needs_ffmpeg
def test_automatic_adds_visuals_until_no_clip_has_to_loop(tmp_path, monkeypatch):
    """A 10 s scene whose main visual is a 4 s clip: the searches find a 3 s clip, then a picture."""
    files = {}
    for name, seconds in (("main", 4), ("three", 3)):
        path = tmp_path / f"{name}.mp4"
        pl.run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=blue:size=320x180:rate=30:duration={seconds}",
                "-pix_fmt", "yuv420p", path])
        files[name] = path
    (tmp_path / "assets").mkdir()
    main = {"kind": "video", "id": "v:main", "credit": "Main", "url": "", "path": str(files["main"])}
    found = iter([{"kind": "video", "id": "v:3", "credit": "Three", "url": "https://cdn/three.mp4"},
                  {"kind": "image", "id": "p:1", "credit": "Pic", "url": "https://cdn/pic.png"}])
    asked = []

    def find(scene, used, min_seconds):
        asked.append(min_seconds)
        return next(found)

    monkeypatch.setattr(pl, "find_visual", find)
    monkeypatch.setattr(pl, "download", lambda url, dest: dest.write_bytes(
        files["three"].read_bytes() if url.endswith(".mp4") else png_bytes()))
    manifest = [main]
    script = {"scenes": [{"narration": "x", "visual": {"source": "stock_video", "query": "lava"}}]}
    pl.gather_shots(tmp_path, script, [{"duration": 10.0, "frames": 300}], manifest, set())
    shots = manifest[0]["shots"]
    assert [s["id"] for s in shots] == ["v:3", "p:1"]   # then the scene is full, so nothing more is fetched
    assert asked == [pytest.approx(6.0), pytest.approx(3.0)]   # each wanted long enough for the rest of the scene
    assert shots[0]["seconds"] == pytest.approx(3.0) and "seconds" not in shots[1]   # a clip's length is kept
    # Each gets an equal share, but the 3 s clip plays once and leaves the rest to the others: nothing loops
    assert pl.shot_plan(manifest[0], 10.0) == [{"seconds": 3.5, "loops": False}, {"seconds": 3.0, "loops": False},
                                               {"seconds": 3.5, "loops": False}]
    # Set to one visual, the short main clip loops, and the plan says so
    assert pl.shot_plan(manifest[0], 10.0, 1) == [{"seconds": 10.0, "loops": True}]


def test_a_scene_can_set_its_own_number_of_visuals(client, fakes):
    slug, P = new_project(client)   # SHOT_SECONDS is off, so every scene shows one visual
    p = project(client, slug)
    assert [(i["shots_wanted"], i["shots_auto"]) for i in p["scene_info"]] == [(1, 1)] * 4
    script = p["script"]
    for bad in (0, pl.MAX_SHOTS + 1, True, "2"):
        script["scenes"][0]["shots"] = bad
        r = client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script})
        assert r.status_code == 400 and "number of visuals" in r.get_json()["error"], bad
    script["scenes"][0]["shots"] = 4
    script["scenes"][1]["shots"] = None   # automatic
    r = client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script})
    assert r.status_code == 200, r.get_json()
    p = r.get_json()
    assert p["script"]["scenes"][0]["shots"] == 4 and "shots" not in p["script"]["scenes"][1]
    assert (p["scene_info"][0]["shots_wanted"], p["scene_info"][0]["shots_auto"]) == (4, 1)

    run_job(client, slug, action="visuals")
    m = pl.load_json(P / "assets.json")
    assert len(m[0]["shots"]) == 3 and not any(a.get("shots") for a in m[1:])
    plan = project(client, slug)["scene_info"][0]["shot_plan"]   # the card shows how long each one is on screen
    assert len(plan) == 4 and not any(s["loops"] for s in plan)
    assert (P / "assets" / "scene_00_s4.png").exists()
    import webui as wu
    with wu._candidates_lock:
        wu.CANDIDATES["x:four"] = {"kind": "image", "url": "https://cdn/4.png", "id": "x:four", "credit": "Four",
                                   "source": "stock_photo", "provider": "Test"}
    run_job(client, slug, action="pick_visual", scene=0, candidate="x:four", shot=4)
    assert pl.load_json(P / "assets.json")[0]["shots"][2]["id"] == "x:four"


def test_long_scenes_get_extra_shots_that_survive_changes(client, fakes, monkeypatch):
    monkeypatch.setattr(pl, "SHOT_SECONDS", 1.5)   # the fake narration lasts about 4 s per scene: 3 pictures each
    monkeypatch.setattr(pl, "END_PAUSE", 0)   # (the ending would make the last scene longer, so it would get more)
    slug, P = new_project(client)
    run_job(client, slug, action="visuals")
    m = pl.load_json(P / "assets.json")
    assert all(len(a["shots"]) == 2 for a in m)                       # 3 shots per scene
    ids = [a["id"] for a in m] + [s["id"] for a in m for s in a["shots"]]
    assert len(set(ids)) == len(ids) == 12                             # never the same visual twice
    assert (P / "assets" / "scene_00_s2.png").exists() and (P / "assets" / "scene_03_s3.png").exists()
    info = project(client, slug)["scene_info"][0]
    assert info["shots_wanted"] == 3 and len(info["asset"]["shots"]) == 2
    desc = pl.build_description(project(client, slug)["script"], pl.load_manifest(P))
    assert all(f"Fake credit {n}" in desc for n in range(1, 13))       # extra shots are credited too

    # A new main visual keeps the scene's extra shots; a picked shot replaces just that shot
    run_job(client, slug, action="find_visual", scene=0)
    m2 = pl.load_json(P / "assets.json")
    assert m2[0]["id"] != m[0]["id"] and m2[0]["shots"] == m[0]["shots"]
    import webui as wu
    with wu._candidates_lock:
        wu.CANDIDATES["x:shot"] = {"kind": "image", "url": "https://cdn/s.png", "id": "x:shot", "credit": "Shot credit",
                                   "source": "stock_photo", "provider": "Test"}
    run_job(client, slug, action="pick_visual", scene=0, candidate="x:shot", shot=3)
    m3 = pl.load_json(P / "assets.json")
    assert m3[0]["shots"][1]["id"] == "x:shot" and m3[0]["shots"][0] == m[0]["shots"][0]
    assert m3[0]["id"] == m2[0]["id"]   # the main visual is untouched
    assert client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "pick_visual", "scene": 0,
                                                                     "candidate": "x:shot", "shot": 7}).status_code == 400

    # Reordering scenes moves their extra shots with them
    script = project(client, slug)["script"]
    s = script["scenes"]
    r = client.put(f"/api/projects/{slug}/script", headers=H,
                   json={"script": dict(script, scenes=[s[1], s[0], s[2], s[3]]), "origin": [1, 0, 2, 3]})
    assert r.status_code == 200, r.get_json()
    m4 = pl.load_json(P / "assets.json")
    assert m4[1]["shots"][1]["id"] == "x:shot" and m4[1]["shots"][1]["path"].endswith("scene_01_s3.png")
    assert (P / "assets" / "scene_01_s3.png").exists() and (P / "assets" / "scene_00_s2.png").exists()


def solid(path, color):
    Image.new("RGB", (1600, 900), color).save(path)
    return {"kind": "image", "path": str(path)}


def mean_color(video, t):
    raw = pl.subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(video), "-frames:v", "1",
                             "-vf", "scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    return tuple(raw[:3])


@needs_ffmpeg
def test_a_scene_with_three_shots_renders_as_one_exact_segment(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "SHOT_SECONDS", 1)
    monkeypatch.setattr(pl, "CROSSFADE", 0.5)
    (tmp_path / "assets").mkdir()
    red = solid(tmp_path / "assets" / "scene_00.png", (220, 30, 30))
    clip = tmp_path / "assets" / "scene_00_s2.mp4"
    pl.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=0x1e1edc:size=1280x720:rate=30:duration=1",
            "-pix_fmt", "yuv420p", clip])   # 1 s of blue: it plays once and the pictures share the rest
    green = solid(tmp_path / "assets" / "scene_00_s3.png", (30, 200, 30))
    scene0 = dict(red, shots=[{"kind": "video", "path": str(clip)}, green])
    scene1 = solid(tmp_path / "assets" / "scene_01.png", (240, 240, 240))
    timeline = [{"frames": 120, "duration": 4.0}, {"frames": 60, "duration": 2.0}]
    xf = pl.render_segments(tmp_path, timeline, [scene0, scene1])
    seg = tmp_path / "segments" / "seg_00.mp4"
    assert pl.video_frames(seg) == 120 + xf[0]["frames"]
    r, g, b = mean_color(seg, 0.3)
    assert r > 150 and g < 90                                            # shot 1: red
    r, g, b = mean_color(seg, 1.9)
    assert b > 150 and r < 90                                            # shot 2: the blue clip, looped
    r, g, b = mean_color(seg, 3.7)
    assert g > 150 and r < 90                                            # shot 3: green
    out = tmp_path / "joined.mp4"
    pl.join_segments(tmp_path / "segments", timeline, xf, out)
    assert pl.video_frames(out) == 180
    # The render cache notices a changed extra shot
    logs = []
    monkeypatch.setattr(pl, "LOG_HOOKS", [logs.append])
    solid(tmp_path / "assets" / "scene_00_s3.png", (200, 200, 30))
    pl.render_segments(tmp_path, timeline, [scene0, scene1])
    assert any("Scene 1 has a new visual" in line for line in logs)
    probe = json.loads(pl.run(["ffprobe", "-v", "error", "-show_entries", "stream=color_space", "-of", "json", seg]))
    assert probe["streams"][0]["color_space"] == "bt709"


@needs_ffmpeg
def test_a_scenes_own_number_of_visuals_decides_what_it_shows(tmp_path):
    (tmp_path / "assets").mkdir()
    red = solid(tmp_path / "assets" / "scene_00.png", (220, 30, 30))
    blue = solid(tmp_path / "assets" / "scene_00_s2.png", (30, 30, 220))
    green = solid(tmp_path / "assets" / "scene_00_s3.png", (30, 200, 30))
    scene0 = dict(red, shots=[blue, green])
    timeline = [{"frames": 60, "duration": 2.0}]
    seg = tmp_path / "segments" / "seg_00.mp4"
    pl.render_segments(tmp_path, timeline, [scene0], size=(320, 180), scenes=[{"shots": 2}])
    r, g, b = mean_color(seg, 0.4)
    assert r > 150 and b < 90                                            # first half: the main visual
    r, g, b = mean_color(seg, 1.6)
    assert b > 150 and r < 90                                            # second half: shot 2 (shot 3 unused)
    pl.render_segments(tmp_path, timeline, [scene0], size=(320, 180), scenes=[{}])   # back to automatic: one
    r, g, b = mean_color(seg, 1.6)
    assert r > 150 and b < 90


def test_your_own_file_can_be_any_of_a_scenes_visuals(client, fakes):
    import io
    slug, P = new_project(client)
    url = f"/api/projects/{slug}/scenes/0/visual"

    def upload(shot, name="mine.png"):
        return client.post(url, headers=H, content_type="multipart/form-data",
                           data={"file": (io.BytesIO(png_bytes()), name), "credit": "My photo", "shot": str(shot)})

    r = upload(2)   # an extra shot needs the main visual first
    assert r.status_code == 400 and "main visual" in r.get_json()["error"]
    assert upload(1).status_code == 200
    assert upload(pl.MAX_SHOTS + 1).status_code == 400
    r = upload(3, "third.png")   # (a shot further along: the ones before it stay empty until filled)
    assert r.status_code == 200, r.get_json()
    m = pl.load_json(P / "assets.json")
    assert m[0]["chosen"] == "upload" and m[0]["shots"][0] is None
    assert (m[0]["shots"][1]["chosen"], m[0]["shots"][1]["provider"]) == ("upload", "Your file")
    assert (P / "assets" / "scene_00_s3.png").exists()
