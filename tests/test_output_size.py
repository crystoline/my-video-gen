"""A scripted video at a larger size (docs/HIDEF_PLAN.md, TASK-145): the one table of sizes, the Output size chosen in
Settings, a video made at another size out of date with the reason said, its scenes made again at the new size for
real, a callout that keeps its share of the frame, a still's zoom, and a scene's chart and drawing drawn again at
the video's size."""
from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

import pipeline as pl
import webui as wu
from helpers import H, needs_ffmpeg, new_project, project, run_job
from test_charts import BASE
from test_scene_drawing import LAMP, STILL
from test_staleness import rendered_project
from videogen import render, sized

SIZES = {"1080p": (1920, 1080), "1440p": (2560, 1440), "2160p": (3840, 2160)}


def settings(client, **values) -> None:
    r = client.put("/api/settings", json=values, headers=H)
    assert r.status_code == 200, r.get_json()


def size_of(path) -> tuple[int, int]:
    info = json.loads(pl.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                              "-of", "json", path]))["streams"][0]
    return info["width"], info["height"]


def frame_at(video, seconds: float) -> Image.Image:
    """The frame of a video at a moment, as a picture."""
    w, h = size_of(video)
    raw = pl.subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"select=gte(t\\,{seconds})", "-frames:v", "1",
                             "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    return Image.frombytes("RGB", (w, h), raw)


def dark_box(picture: Image.Image) -> tuple[float, float, float, float]:
    """The box around a frame's dark pixels (a callout's box on a bright picture), each edge as a share of the frame."""
    grey = np.asarray(picture.convert("L"))
    rows, cols = np.where((grey < 66).any(axis=1))[0], np.where((grey < 66).any(axis=0))[0]
    assert len(rows) and len(cols), "nothing dark in the frame: no callout"
    h, w = grey.shape
    return cols[0] / w, rows[0] / h, (cols[-1] + 1) / w, (rows[-1] + 1) / h


def edge(picture: Image.Image) -> float:
    """How sharp a picture's edges are: the mean squared step between neighbours (as the Editor's tests measure it)."""
    grey = np.asarray(picture.convert("L"), dtype=np.float32)
    return float((np.diff(grey, axis=1) ** 2).mean() + (np.diff(grey, axis=0) ** 2).mean())


def small_apart(a, b, width=480) -> float:
    """How far apart two pictures are when they are looked at small: a part that moved or is missing shows, and an
    edge that is only sharper does not."""
    size = (width, round(width * a.height / a.width))
    return sized.apart(a.resize(size, Image.LANCZOS), b.resize(size, Image.LANCZOS))


def drawn_box(img) -> tuple:
    """Where what is drawn on a plain ground sits, as shares of the frame: left, top, right, bottom."""
    a = np.asarray(img.convert("RGB")).astype(int)
    ys, xs = np.nonzero(np.abs(a - a[2, 2]).sum(axis=2) > 60)
    h, w = a.shape[:2]
    return tuple(round(float(v), 4) for v in (xs.min() / w, ys.min() / h, (xs.max() + 1) / w, (ys.max() + 1) / h))


def threads_of(path) -> int:
    """The threads a file's encoder ran with, as it notes them in the picture's own data."""
    return int(re.search(rb"[ :]threads=(\d+)", Path(path).read_bytes()).group(1))


def made(job: dict) -> list[str]:
    """A render job's lines that say a scene is made, or a visual drawn again."""
    return [line.split("] ", 1)[-1] for line in job["lines"] if "endering scene" in line or "re-rendering" in line
            or "drawn again" in line]


# ---------------------------------------------------------------------------- the table and the setting

def test_one_table_of_sizes_gives_a_scripted_video_and_an_export_their_pixels(monkeypatch):
    assert pl.EXPORT_SIZES is pl.SIZE_LEVELS and list(pl.SIZE_LEVELS) == list(SIZES)
    assert {k: pl.level_size(k) for k in SIZES} == SIZES == {k: pl.export_size("16:9", k) for k in SIZES}
    assert pl.export_size("9:16", "1080p") == (1080, 1920) and pl.level_size("1440p", (1080, 1920)) == (1440, 2560)
    assert [pl.size_level(said) for said in (None, "", "1080p", " 1440P ", "4k", "4K", "2160p", "720p", "big")] == [
        "1080p", "1080p", "1080p", "1440p", "2160p", "2160p", "2160p", None, None]
    # A scripted video is 1080p unless the setting says another size, and its pixels are worked out each time the
    # settings are read
    assert (pl.OUTPUT_SIZE, pl.W, pl.H) == ("1080p", 1920, 1080) and not pl.settings_problems()
    for said, level in (("1440p", "1440p"), ("4k", "2160p"), ("2160p", "2160p"), ("", "1080p")):
        monkeypatch.setenv("OUTPUT_SIZE", said)
        pl.configure()
        assert (pl.OUTPUT_SIZE, (pl.W, pl.H)) == (level, SIZES[level]) and not pl.settings_problems()
        assert render.scene_encode() == [30, *pl.ENCODE] == [30, *render.size_encode()]
    # A name that is no size is said as the setting's mistake, and the video is made at 1080p
    monkeypatch.setenv("OUTPUT_SIZE", "720p")
    pl.configure()
    assert (pl.OUTPUT_SIZE, pl.W, pl.H) == ("720p", 1920, 1080)
    assert [p for p in pl.settings_problems() if "OUTPUT_SIZE" in p] == [
        "OUTPUT_SIZE is '720p'; use 1080p, 1440p or 4k (the size a scripted video is made at)"]


def test_a_sizes_encode_is_worked_out_from_its_level(monkeypatch):
    # Today each level has the same quality number: every size is written with ENCODE itself
    assert all(render.size_encode(size) == pl.ENCODE for size in (*SIZES.values(), (1080, 1920), (320, 180)))
    # A level with a number of its own: a video of that size is written with it; a Short and 1080p as before
    monkeypatch.setitem(pl.EXPORT_QUALITY["h264"], "1440p", 18)
    finer = render.size_encode((2560, 1440))
    assert finer[finer.index("-crf") + 1] == "18" and [x for x in finer if x != "18"] == [x for x in pl.ENCODE if x != "20"]
    assert render.size_encode((1920, 1080)) == pl.ENCODE == render.size_encode((1080, 1920)) == render.size_encode((3840, 2160))
    monkeypatch.setenv("OUTPUT_SIZE", "1440p")
    pl.configure()
    assert render.size_encode() == finer and render.scene_encode() == [30, *finer]
    assert render.scene_encode((1080, 1920)) == [30, *pl.ENCODE], "a Short of that video"


def test_a_stills_zoom_is_cut_from_a_frame_no_larger_than_it_needs():
    # Twice the video's size up to 1920×1080, as always (a Short too); 3840×2160 for a 1440p video; one and a half
    # times a 4K video
    assert [render.zoom_frame(*size) for size in ((1920, 1080), (1080, 1920), (320, 180), (2560, 1440), (3840, 2160))] == [
        (3840, 2160), (2160, 3840), (640, 360), (3840, 2160), (5760, 3240)]
    picture = {"kind": "image", "path": "photo.png"}
    for size, working in (((1920, 1080), "3840:2160"), ((2560, 1440), "3840:2160"), ((3840, 2160), "5760:3240")):
        chain = render._shot_chain(picture, 90, *size, 0)
        assert chain.startswith(f"scale={working}:force_original_aspect_ratio=increase,crop={working},zoompan=")
        assert f":d=90:s={size[0]}x{size[1]}:fps=30," in chain
    # (the zoom's fullest is 1.2: the window is never smaller than the video's frame)
    assert all(render.zoom_frame(*size)[0] / 1.2 >= size[0] for size in SIZES.values())


def test_the_output_size_is_chosen_in_settings(client, fakes):
    status = client.get("/api/status").get_json()
    assert status["output_sizes"] == [{"id": "1080p", "label": "1080p", "width": 1920, "height": 1080},
                                      {"id": "1440p", "label": "1440p", "width": 2560, "height": 1440},
                                      {"id": "2160p", "label": "4K", "width": 3840, "height": 2160}]
    assert status["settings"]["OUTPUT_SIZE"] == "1080p"
    settings(client, OUTPUT_SIZE="4k")   # (kept by the name the table has)
    assert (pl.OUTPUT_SIZE, pl.W, pl.H) == ("2160p", 3840, 2160)
    assert "OUTPUT_SIZE=2160p" in wu.ENV_PATH.read_text(encoding="utf-8").splitlines()
    assert client.get("/api/status").get_json()["settings"]["OUTPUT_SIZE"] == "2160p"
    r = client.put("/api/settings", json={"OUTPUT_SIZE": "720p"}, headers=H)
    assert r.status_code == 400 and r.get_json()["error"] == "OUTPUT_SIZE is 1080p, 1440p or 4k"
    assert (pl.OUTPUT_SIZE, pl.W, pl.H) == ("2160p", 3840, 2160)
    settings(client, OUTPUT_SIZE="1440p")
    assert (pl.OUTPUT_SIZE, pl.W, pl.H) == ("1440p", 2560, 1440)
    # The Assistant finds it under Settings → Video, with what it does
    video = next(names for sid, _, names in pl.ASSIST_SETTING_SECTIONS if sid == "video")
    assert "OUTPUT_SIZE" in video and "1440p (2560x1440)" in pl.setting_notes()["OUTPUT_SIZE"]


# ---------------------------------------------------------------------------- out of date, and why

def test_a_video_made_at_another_size_is_out_of_date_and_says_why(client, fakes):
    slug, P = rendered_project(client)
    p = project(client, slug)
    assert (p["video"], p["video_changes"]) == ("ready", [])
    record = pl.load_render_record(P)
    assert record["video"]["settings"]["size"] == [1920, 1080]
    # A video made before its record said its size was made at 1920×1080: it is not out of date for that
    del record["video"]["settings"]["size"]
    pl.save_json(P / pl.RENDER_RECORD, record)
    assert project(client, slug)["video"] == "ready"
    settings(client, OUTPUT_SIZE="1440p")
    p = project(client, slug)
    assert (p["video"], p["video_changes"]) == ("outdated", ["Output size changed (made at 1920×1080, now 2560×1440)"])
    assert p["step"] == "render"
    settings(client, OUTPUT_SIZE="4k")
    assert project(client, slug)["video_changes"] == ["Output size changed (made at 1920×1080, now 3840×2160)"]
    settings(client, OUTPUT_SIZE="1080p")
    p = project(client, slug)
    assert (p["video"], p["video_changes"]) == ("ready", []), "and back at its own size it is the video again"
    old = {"scenes": [], "settings": {"size": [2560, 1440]}}
    new = {"scenes": [], "settings": {"callouts": None, "size": [1920, 1080]}}
    assert "Output size changed (made at 2560×1440, now 1920×1080)" in pl.video_changes(old, new)


# ---------------------------------------------------------------------------- rendered for real

@needs_ffmpeg
def test_a_two_scene_video_is_made_again_at_2560x1440_and_its_callout_keeps_its_share(client, fakes, tmp_path):
    fakes.scene_count = 2
    slug, P = new_project(client)
    script = project(client, slug)["script"]
    script["scenes"][0]["callout"] = {"text": "4 cm a year", "anchor": "narration"}
    assert client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script}).status_code == 200
    run_job(client, slug, action="voiceover")
    run_job(client, slug, action="visuals")
    j = run_job(client, slug, action="render")
    burned = pl.ffmpeg_has_filter("subtitles")
    seg = P / "segments" / "seg_00.mp4"
    assert size_of(P / "final.mp4") == (1920, 1080) == size_of(seg) and len(made(j)) == 2
    assert project(client, slug)["video"] == "ready"
    small = tmp_path / "seg_1080.mp4"
    shutil.copyfile(seg, small)
    ass_1080 = (P / "segments" / "callout_00.ass").read_text(encoding="utf-8") if burned else ""

    # The size is changed in Settings: the 1080p video is out of date, and says why
    settings(client, OUTPUT_SIZE="1440p")
    p = project(client, slug)
    assert (p["video"], p["video_changes"]) == ("outdated", ["Output size changed (made at 1920×1080, now 2560×1440)"])
    # Rendered again: each scene is made again at the new size, and the reason is said
    j = run_job(client, slug, action="render")
    assert made(j) == ["Scene 1 was made at 1920×1080, re-rendering at 2560×1440",
                       "Scene 2 was made at 1920×1080, re-rendering at 2560×1440"]
    final = P / "final.mp4"
    assert size_of(final) == (2560, 1440) == size_of(seg) == size_of(P / "segments" / "seg_01.mp4") == size_of(P / "video_only.mp4")
    frames = sum(t["frames"] for t in pl.load_json(P / "timeline.json"))
    assert pl.video_frames(P / "video_only.mp4") == frames and abs(pl.media_duration(final) - frames / pl.FPS) < 0.15
    p = project(client, slug)
    assert (p["video"], p["video_changes"]) == ("ready", [])
    assert pl.load_render_record(P)["video"]["settings"]["size"] == [2560, 1440]
    index = pl.load_json(P / "segments" / "render.json")
    assert index["seg_00"]["size"] == [2560, 1440] and index["seg_00"]["encode"] == [30, *pl.ENCODE]
    # At a larger size each scene's encoder has its share of the processor's threads (two scenes are made at once)
    assert threads_of(seg) == max(2, (os.cpu_count() or 2) // 2) == threads_of(P / "segments" / "seg_01.mp4")
    with Image.open(P / "thumbnail.jpg") as thumb:
        assert thumb.size == (1280, 720), "the thumbnail is YouTube's size whatever the video's"

    # The callout: its letters, its box and its margins keep their share of the frame
    if burned:
        ass = (P / "segments" / "callout_00.ass").read_text(encoding="utf-8")
        assert ass == ass_1080 and "PlayResX: 1920\nPlayResY: 1080\n" in ass, "one file for every size: the frame it speaks of is 1080 high"
        _, start, _ = index["seg_00"]["callout"]
        at_1080, at_1440 = dark_box(frame_at(small, start + 1.0)), dark_box(frame_at(seg, start + 1.0))
        print(f"the callout's box as shares of the frame: {at_1080} at 1080p, {at_1440} at 1440p")
        assert all(abs(a - b) < 0.004 for a, b in zip(at_1080, at_1440)), (at_1080, at_1440)
        height = at_1440[3] - at_1440[1]
        assert abs(height - (at_1080[3] - at_1080[1])) < 0.004 and 0.06 < height < 0.2, "its height as a share of the frame is the same"
        assert 0.03 < at_1440[0] < 0.07 and 0.05 < at_1440[1] < 0.1, "and it sits at its margins, in the top left corner"

    # Rendered again, nothing is made again
    j = run_job(client, slug, action="render")
    assert made(j) == [] and not any("Joining" in line for line in j["lines"])
    # The Short of this video stays 1080×1920
    client.put(f"/api/projects/{slug}/short", json={"first": 0, "last": 1, "title": "Short title"}, headers=H)
    run_job(client, slug, action="short")
    assert size_of(P / "short" / "short.mp4") == (1080, 1920) == size_of(P / "short" / "segments" / "seg_00.mp4")
    if burned:
        assert "PlayResX: 1080\nPlayResY: 1920\n" in (P / "short" / "segments" / "callout_00.ass").read_text(encoding="utf-8")
    # Back at 1080p the larger video is out of date in its turn
    settings(client, OUTPUT_SIZE="1080p")
    assert project(client, slug)["video_changes"] == ["Output size changed (made at 2560×1440, now 1920×1080)"]


@needs_ffmpeg
def test_a_scenes_chart_and_drawing_are_drawn_again_at_the_videos_size(client, fakes, monkeypatch):
    monkeypatch.setattr(pl, "CHART_HOLD", 3.0)   # (a scene's clip holds for a minute; three seconds tell the same)
    slug, P = new_project(client)
    script = project(client, slug)["script"]
    script["scenes"][0]["chart"] = {**BASE, "animate": False}
    script["scenes"][1]["chart"] = {**BASE, "type": "line", "seconds": 0.5}
    script["scenes"][2]["drawing"] = STILL
    assert client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script}).status_code == 200
    run_job(client, slug, action="voiceover")
    run_job(client, slug, action="use_chart", scene=0)
    run_job(client, slug, action="use_chart", scene=1)
    run_job(client, slug, action="use_drawing", scene=2)
    run_job(client, slug, action="visuals")   # (the fourth scene: a photo)
    before = pl.load_json(P / "assets.json")
    assert [(a["source"], a["kind"]) for a in before[:3]] == [("chart", "image"), ("chart", "video"), ("drawing", "image")]
    folder = P / sized.SCENE_SIZED
    drawn = lambda: sorted(f.name for f in folder.iterdir() if f.suffix in (".png", ".mp4")) if folder.is_dir() else []   # noqa: E731
    scenes = pl.load_json(P / "script.json")["scenes"]
    assert [sized.visual_size(a) for a in before] == [(1920, 1080), (1920, 1080), (1920, 1080), (1600, 900)]

    # At the size they were made at, each is the scene's own file: nothing is drawn
    j = run_job(client, slug, action="render")
    assert len(made(j)) == 4 and drawn() == []
    assert all(sized.scene_visual(P, scenes[k], before[k], (1920, 1080)) is before[k] for k in range(4))
    assert all(sized.scene_visual(P, scenes[k], before[k], (1080, 1920)) is before[k] for k in range(4)), "nor for a Short"

    # A larger video: the charts and the drawing are drawn again at its size, from what the scenes keep; the photo
    # is scaled up as it is
    settings(client, OUTPUT_SIZE="1440p")
    j = run_job(client, slug, action="render")
    assert [line for line in made(j) if "drawn again" in line] == [
        "Scene 1's chart is drawn again at 2560×1440 (it was made at 1920×1080)",
        "Scene 2's chart is drawn again at 2560×1440 (it was made at 1920×1080)",
        "Scene 3's drawing is drawn again at 2560×1440 (it was made at 1920×1080)"]
    assert pl.load_json(P / "assets.json") == before, "the scenes' own visuals are as they were"
    files = drawn()
    assert [(f.split("_")[1], Path(f).suffix) for f in files] == [("00", ".png"), ("01", ".mp4"), ("02", ".png")]
    index = pl.load_json(P / "segments" / "render.json")
    first = lambda a: a[0] if isinstance(a[0], str) else a[0][0]   # noqa: E731  (a scene of two shots keeps a list)
    assert [first(index[f"seg_{k:02d}"]["asset"]) for k in range(4)] == [*files, "scene_03.png"], "the clips are made from them"
    assert size_of(P / "final.mp4") == (2560, 1440) and size_of(folder / files[1]) == (2560, 1440)
    assert abs(pl.media_duration(folder / files[1]) - before[1]["seconds"]) < 0.1, "a chart's clip is as long at any size"
    for k in (0, 2):   # drawn at the size, not scaled up: the lettering and the shapes have sharper edges
        with Image.open(folder / files[k]) as img:
            large = img.convert("RGB")
        with Image.open(before[k]["path"]) as img:
            up = img.convert("RGB").resize((2560, 1440), Image.BICUBIC)
        print(f"scene {k + 1} at 1440p: drawn {edge(large):.1f}, its 1080p picture scaled up {edge(up):.1f}; "
              f"seen small they are {small_apart(large, up):.1f} apart, and {small_apart(large, ImageOps.mirror(up)):.1f} from its mirror picture; "
              f"what is drawn sits at {drawn_box(large)} and {drawn_box(up)}")
        assert large.size == (2560, 1440) and edge(large) > 1.2 * edge(up)
        # The same picture, laid out the same way: what is drawn sits in the same part of the frame (a letter's
        # size is a whole number of pixels, so a line of lettering may be a few pixels off), and seen small the two
        # are the same picture (measured: 26 at most, where the picture's own mirror picture is 190 away)
        assert all(abs(a - b) < 0.004 for a, b in zip(drawn_box(large), drawn_box(up)))
        assert small_apart(large, up) < 40 < small_apart(large, ImageOps.mirror(up))

    # Rendered again: nothing is drawn and nothing is made
    j = run_job(client, slug, action="render")
    assert made(j) == [] and drawn() == files
    # Each size keeps what it made (D5): at 4K the larger files are others, and the 1440p ones stay
    visual = sized.scene_visual(P, scenes[0], before[0], (3840, 2160))
    assert Path(visual["path"]).parent == folder and len(drawn()) == 4 and set(files) < set(drawn())
    with Image.open(visual["path"]) as img:
        assert img.size == (3840, 2160)
    assert sized.scene_visual(P, scenes[0], before[0], (2560, 1440))["path"] == str(folder / files[0])
    # Asked without making: only what is there already is used
    assert sized.scene_visual(P, scenes[2], before[2], (3840, 2160), make=False) is before[2]

    # A chart changed since it was used no longer draws the picture the scene shows: that picture is scaled up as
    # it is (the scene shows the chart it was given until the new one is used), and its larger files are removed
    script = project(client, slug)["script"]
    script["scenes"][0]["chart"] = {**BASE, "animate": False, "items": [{"label": "Venus", "value": 108}, {"label": "Mars", "value": 228}]}
    assert client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script}).status_code == 200
    j = run_job(client, slug, action="render")
    assert made(j) == ["Scene 1 has a new visual, re-rendering"]
    assert pl.load_json(P / "segments" / "render.json")["seg_00"]["asset"][0] == "scene_00.png"
    assert drawn() == files[1:] and pl.load_json(P / "assets.json") == before
    # Used again, it is made at the video's size itself
    run_job(client, slug, action="use_chart", scene=0)
    with Image.open(pl.load_json(P / "assets.json")[0]["path"]) as img:
        assert img.size == (2560, 1440)


@needs_ffmpeg
def test_a_scenes_moving_drawing_is_drawn_again_as_a_clip_of_the_videos_size(client, fakes):
    fakes.scene_count = 2
    slug, P = new_project(client)
    script = project(client, slug)["script"]
    script["scenes"][0]["drawing"] = LAMP
    assert client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script}).status_code == 200
    run_job(client, slug, action="voiceover")
    run_job(client, slug, action="use_drawing", scene=0)
    run_job(client, slug, action="visuals")
    before = pl.load_json(P / "assets.json")
    assert (before[0]["source"], before[0]["kind"], sized.visual_size(before[0])) == ("drawing", "video", (1920, 1080))
    run_job(client, slug, action="render")
    settings(client, OUTPUT_SIZE="1440p")
    j = run_job(client, slug, action="render")
    assert made(j) == ["Scene 1's drawing is drawn again at 2560×1440 (it was made at 1920×1080)",
                       "Scene 1 was made at 1920×1080, re-rendering at 2560×1440",
                       "Scene 2 was made at 1920×1080, re-rendering at 2560×1440"]
    clips = sorted((P / sized.SCENE_SIZED).glob("scene_00_*.mp4"))
    assert len(clips) == 1 and size_of(clips[0]) == (2560, 1440)
    assert abs(pl.media_duration(clips[0]) - pl.media_duration(before[0]["path"])) < 0.05, "it moves for as long"
    first = lambda a: a[0] if isinstance(a[0], str) else a[0][0]   # noqa: E731
    assert first(pl.load_json(P / "segments" / "render.json")["seg_00"]["asset"]) == clips[0].name
    assert pl.load_json(P / "assets.json") == before and size_of(P / "final.mp4") == (2560, 1440)
    # The same moment of both clips is the same picture, the larger one with sharper edges
    large, up = frame_at(clips[0], 0.5), frame_at(before[0]["path"], 0.5).resize((2560, 1440), Image.BICUBIC)
    print(f"the moving drawing at 1440p: drawn {edge(large):.1f}, its 1080p clip scaled up {edge(up):.1f}; "
          f"seen small they are {small_apart(large, up):.1f} apart")
    assert small_apart(large, up) < 40 and edge(large) > 1.1 * edge(up)
    j = run_job(client, slug, action="render")
    assert made(j) == [], "and nothing is made twice"
