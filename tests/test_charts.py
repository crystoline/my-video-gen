"""Charts (TASK-107): five kinds in two looks, a colour or a picture behind them, the build-up as a clip, the
dialog's preview and background, a chart as a scene's visual or extra shot, and the settings."""
from __future__ import annotations

import io
import re
import subprocess
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

import pipeline as pl
from helpers import H, needs_ffmpeg, new_project, png_bytes, project, run_job

ITEMS = [{"label": "Mercury", "value": 58}, {"label": "Earth", "value": 150}, {"label": "Mars", "value": 228}]
BASE = {"title": "Distance from the Sun", "unit": "million km", "items": ITEMS}
DARK, LIGHT = pl.CHART_LOOKS["dark"], pl.CHART_LOOKS["light"]


def rgb(colour: str) -> tuple:
    return tuple(int(colour[k:k + 2], 16) for k in (1, 3, 5))


def count(img: Image.Image, colour: str, step: int = 4) -> int:
    """How many of a picture's pixels (every `step`-th each way) are exactly this colour."""
    want, px = rgb(colour), img.load()
    return sum(1 for x in range(0, img.width, step) for y in range(0, img.height, step) if px[x, y] == want)


def marks(img: Image.Image, step: int = 4) -> int:
    """The pixels in the dark look's first three series colours: what a chart draws of its values."""
    return sum(count(img, c, step) for c in DARK["series"][:3])


def marked_box(img: Image.Image, step: int = 4) -> tuple:
    """The box around what a chart draws of its values (the dark look's first three series colours)."""
    want, px = {rgb(c) for c in DARK["series"][:3]}, img.load()
    at = [(x, y) for x in range(0, img.width, step) for y in range(0, img.height, step) if px[x, y] in want]
    return min(x for x, _ in at), min(y for _, y in at), max(x for x, _ in at), max(y for _, y in at)


def painted(chart: dict, size=(1920, 1080), project=None, t: float = 1.0) -> Image.Image:
    return pl.chart_painter(pl.clean_chart(chart), size, project)(t)


def test_a_chart_keeps_only_what_was_chosen():
    plain = pl.clean_chart(BASE)
    assert plain == {"title": "Distance from the Sun", "unit": "million km",
                     "items": [{"label": "Mercury", "value": 58.0}, {"label": "Earth", "value": 150.0},
                               {"label": "Mars", "value": 228.0}]}
    full = pl.clean_chart({**BASE, "type": "donut", "theme": "light", "animate": False, "seconds": 9,
                           "background": " #0B1F3A ", "colour": "red"})
    assert (full["type"], full["theme"], full["animate"], full["seconds"], full["background"]) == (
        "donut", "light", False, 6.0, "#0b1f3a")
    assert "colour" not in full
    # What is not a choice is left out, so that Settings decide it
    odd = pl.clean_chart({**BASE, "type": "bar", "theme": "neon", "animate": "yes", "seconds": "2", "background": "../.env"})
    assert odd == plain
    assert "type" not in pl.clean_chart({**BASE, "type": "radar"}) and pl.clean_chart({**BASE, "type": "line"})["type"] == "line"
    assert pl.clean_chart({**BASE, "seconds": 0.1})["seconds"] == 0.5 and "seconds" not in pl.clean_chart({**BASE, "seconds": True})
    assert pl.clean_chart({**BASE, "background": "bg_0123456789ab.jpg"})["background"] == "bg_0123456789ab.jpg"
    for bad in ("bg_0123456789ab.png", "charts/bg_0123456789ab.jpg", "#12345", "red", 7):
        assert "background" not in pl.clean_chart({**BASE, "background": bad}), bad
    many = pl.clean_chart({"title": "T", "items": [{"label": f"n{k}", "value": k} for k in range(12)]})
    assert len(many["items"]) == 8 and many["unit"] == ""
    assert pl.clean_chart({"title": "T", "items": ITEMS[:1]}) is None and pl.clean_chart("chart") is None


def test_a_chart_in_words_and_what_settings_decide(monkeypatch):
    assert pl.chart_words(pl.clean_chart(BASE)) == "3 bars, building up in 2 s"
    assert pl.chart_words({**BASE, "type": "donut", "background": "bg_0123456789ab.jpg", "animate": False}) == (
        "a ring of 3 parts, over a picture, still")
    assert pl.chart_words({**BASE, "type": "line", "background": "#0b1f3a", "seconds": 3.5}) == (
        "a line through 3 points, on #0b1f3a, building up in 3.5 s")
    assert pl.chart_words({**BASE, "type": "column"}).startswith("3 columns") and pl.chart_words({**BASE, "type": "pie"}).startswith("a pie of 3 parts")
    assert (pl.chart_kind(BASE), pl.chart_kind({**BASE, "type": "pie"}), pl.chart_kind({**BASE, "type": "radar"})) == ("bar", "pie", "bar")
    monkeypatch.setenv("CHART_ANIMATE", "false")
    monkeypatch.setenv("CHART_SECONDS", "4")
    monkeypatch.setenv("CHART_THEME", "light")
    pl.configure()
    assert (pl.CHART_ANIMATE, pl.CHART_SECONDS, pl.CHART_THEME) == (False, 4.0, "light")
    assert not pl.chart_moves(BASE) and pl.chart_moves({**BASE, "animate": True})
    assert pl.chart_seconds(BASE) == 4.0 and pl.chart_seconds({**BASE, "seconds": 1.5}) == 1.5
    assert pl.chart_theme(BASE) == "light" and pl.chart_theme({**BASE, "theme": "dark"}) == "dark"
    monkeypatch.setenv("CHART_SECONDS", "99")
    monkeypatch.setenv("CHART_THEME", "neon")
    pl.configure()
    assert pl.CHART_SECONDS == 6.0 and pl.CHART_THEME == "dark"
    monkeypatch.setenv("CHART_SECONDS", "soon")
    pl.configure()
    assert pl.CHART_SECONDS == 2.0


def test_axis_numbers_are_round():
    assert pl.chart_ticks(0, 228) == [0, 50, 100, 150, 200, 250]
    assert pl.chart_ticks(0, 1) == pytest.approx([0, 0.2, 0.4, 0.6, 0.8, 1.0])
    assert pl.chart_ticks(412, 478) == [400, 420, 440, 460, 480]
    same = pl.chart_ticks(5, 5)                                       # (one value: the axis still has a span)
    assert same[0] <= 5 < same[-1] and len(same) >= 2
    assert pl.compact_number(150) == "150" and pl.compact_number(12900) == "12.9K" and pl.compact_number(4_200_000) == "4.2M"


def test_each_kind_of_chart_is_drawn():
    seen = {}
    for kind in pl.CHART_KINDS:
        img = painted({**BASE, "type": kind})
        assert img.size == (1920, 1080) and img.mode == "RGB" and img.getpixel((5, 5)) == rgb(DARK["surface"])
        seen[kind] = [count(img, c) for c in DARK["series"][:3]]
    # One series, one colour: bars, columns and the line are in the first; a pie's parts take the colours in order
    for kind in ("bar", "column", "line"):
        assert seen[kind][0] > 100 and seen[kind][1:] == [0, 0], (kind, seen[kind])
    for kind in ("pie", "donut"):
        assert min(seen[kind]) > 100 and seen[kind][0] < seen[kind][1] < seen[kind][2], (kind, seen[kind])   # 58 < 150 < 228
    assert sum(seen["donut"]) < 0.8 * sum(seen["pie"])                # the ring's middle is open
    assert len({tuple(v) for v in seen.values()}) == 5                # five different pictures


def test_the_light_look_an_upright_frame_and_nothing_to_share():
    light = painted({**BASE, "theme": "light", "type": "column"})
    assert light.getpixel((5, 5)) == (255, 255, 255)
    assert count(light, LIGHT["series"][0]) > 100 and count(light, DARK["series"][0]) == 0
    tall = painted({**BASE, "type": "pie"}, (1080, 1920))
    assert tall.size == (1080, 1920) and min(count(tall, c) for c in DARK["series"][:3]) > 100
    left, top, right, bottom = marked_box(tall)                       # the circle is above its legend there,
    assert right - left > 0.6 * 1080                                  # wide, and with it in the middle of the frame
    assert 0.45 * 1920 < (top + bottom) / 2 < 0.6 * 1920
    # Bars get an upright frame's width, each label over its bar
    left, top, right, bottom = marked_box(painted(BASE, (1080, 1920)))
    assert right - left > 0.55 * 1080 and left < 140
    # A line's first number stays clear of the axis's numbers, in an upright frame and in a wide one
    days = {"title": "Days in a year", "unit": "days", "type": "line",
            "items": [{"label": "Mercury", "value": 88}, {"label": "Venus", "value": 225}, {"label": "Earth", "value": 365}]}
    for size in ((1080, 1920), (1920, 1080)):
        img = painted(days, size)
        px, low = img.load(), int(size[1] * 0.3)
        axis = min(x for x in range(size[0]) for y in range(low, size[1], 2) if px[x, y] == rgb(DARK["axis"]))
        assert not any(px[x, y] == rgb(DARK["ink"]) for x in range(axis) for y in range(low, size[1])), size
    # The labels along one axis are in one size: the one the longest needs
    fits = pl._chart_fit_row(ImageDraw.Draw(Image.new("RGB", (8, 8))), ["Mercury", "Mars", "Io"], 40, 70, 12)
    assert [t for _, t in fits] == ["Mercury", "Mars", "Io"] and len({f.size for f, _ in fits}) == 1 and fits[0][0].size < 40
    small = painted({**BASE, "type": "line"}, (540, 960))             # (an upright preview)
    assert small.size == (540, 960) and count(small, DARK["series"][0], 2) > 20
    zero = painted({"title": "None yet", "type": "pie", "items": [{"label": "a", "value": 0}, {"label": "b", "value": 0}]})
    assert count(zero, DARK["series"][1]) == 0                        # drawn as bars: a pie of nothing has no parts


def test_a_chart_builds_up_from_its_title_and_labels():
    for kind in pl.CHART_KINDS:
        paint = pl.chart_painter(pl.clean_chart({**BASE, "type": kind}), (960, 540))
        first, half, whole = paint(0.0), paint(0.5), paint(1.0)
        assert marks(first, 1) == 0 and count(first, DARK["ink"], 1) > 20, kind   # nothing of the values yet
        assert 0 < marks(half, 2) < marks(whole, 2), kind
        assert paint(7).tobytes() == whole.tobytes() and paint(-1).tobytes() == first.tobytes(), kind
        assert paint(1.0).tobytes() == whole.tobytes(), kind               # (a moment never draws over another)
    # The numbers count up with their marks: whole numbers stay whole, decimals keep theirs
    assert pl._chart_count(150, 0.5) == 75.0 and pl._chart_count(93.6, 0.5) == 46.8 and pl._chart_count(93.6, 1) == 93.6
    # One mark after another, the last one done at the end
    assert pl._chart_turn(0.3, 0, 3) > pl._chart_turn(0.3, 1, 3) > pl._chart_turn(0.3, 2, 3) == 0 and pl._chart_turn(1, 2, 3) == 1


def test_a_colour_or_a_picture_behind_a_chart(tmp_path):
    surface = rgb(DARK["surface"])
    img = painted({**BASE, "background": "#0b1f3a"})
    assert img.getpixel((5, 5)) == (0x0b, 0x1f, 0x3a) == img.getpixel((960, 1000))   # around the card; captions go below it
    assert img.getpixel((960, 80)) == surface and count(img, DARK["series"][0]) > 300   # the chart is on a card in its look
    # A picture is kept once, named by its content, no larger than it needs to be
    src = tmp_path / "wide.png"
    Image.new("RGB", (2400, 1200), (200, 40, 40)).save(src)
    name = pl.keep_chart_picture(tmp_path, src)
    assert re.fullmatch(r"bg_[0-9a-f]{12}\.jpg", name) and pl.keep_chart_picture(tmp_path, src) == name
    assert [f.name for f in (tmp_path / "charts").iterdir()] == [name]
    with Image.open(tmp_path / "charts" / name) as kept:
        assert kept.size == (1920, 960)
    assert pl.clean_chart({**BASE, "background": name})["background"] == name
    over = painted({**BASE, "background": name}, project=tmp_path)
    r, g, b = over.getpixel((5, 5))
    assert 90 < r < 125 and g < 40 and b < 40                         # the picture, dimmed so that the card reads
    card = over.getpixel((960, 80))
    assert all(abs(x - y) < 24 for x, y in zip(card, surface)) and card != surface   # the card lets a little through
    assert count(over, DARK["series"][0]) > 300
    # A picture that is not there (another video's, or deleted): the chart is drawn on its plain surface
    for where in (None, tmp_path / "elsewhere"):
        assert painted({**BASE, "background": name}, project=where).getpixel((5, 5)) == surface
    # See-through parts are laid on white; what is not a picture is refused
    clear = tmp_path / "clear.png"
    Image.new("RGBA", (300, 200), (0, 0, 0, 0)).save(clear)
    with Image.open(tmp_path / "charts" / pl.keep_chart_picture(tmp_path, clear)) as kept:
        assert kept.size == (300, 200) and min(kept.convert("RGB").getpixel((150, 100))) > 245
    (tmp_path / "bad.png").write_bytes(b"not a picture")
    with pytest.raises(ValueError, match="cannot be read as a picture"):
        pl.keep_chart_picture(tmp_path, tmp_path / "bad.png")


def frame_at(clip: Path, seconds: float, out: Path) -> Image.Image:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(seconds), "-i", str(clip), "-frames:v", "1", str(out)],
                   check=True)
    return Image.open(out).convert("RGB")


def blueish(img: Image.Image) -> int:
    """The bars' blue as a clip keeps it (encoding shifts colours a little)."""
    px = img.load()
    return sum(1 for x in range(0, img.width, 2) for y in range(0, img.height, 2) if px[x, y][2] > 170 and px[x, y][0] < 120)


@needs_ffmpeg
def test_a_chart_clip_rests_builds_and_holds(tmp_path):
    clip = pl.chart_clip(pl.clean_chart({**BASE, "seconds": 1}), tmp_path / "chart.mp4", (640, 360), fps=12, hold=4)
    info = pl.probe_media(clip)
    assert (info["width"], info["height"]) == (640, 360) and not info["audio"] and abs(info["duration"] - 4.0) < 0.2
    start, middle, end = (frame_at(clip, t, tmp_path / f"f{k}.png") for k, t in enumerate((0.1, 0.9, 3.5)))
    assert blueish(start) == 0 and 0 < blueish(middle) < blueish(end)   # it waits, grows, then stays whole
    # A clip is never shorter than its build
    short = pl.chart_clip(pl.clean_chart({**BASE, "seconds": 2}), tmp_path / "short.mp4", (320, 180), fps=12, hold=0.5)
    assert pl.probe_media(short)["duration"] > 2.7
    # And a clip's first moment can go behind a chart
    with Image.open(tmp_path / "charts" / pl.keep_chart_picture(tmp_path, clip)) as kept:
        assert kept.size == (640, 360)


@needs_ffmpeg
def test_a_rendered_scene_shows_the_chart_building_up(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "CROSSFADE", 0)
    (tmp_path / "assets").mkdir()
    Image.new("RGB", (1600, 900), (30, 60, 120)).save(tmp_path / "assets" / "scene_01.png")
    clip = pl.chart_clip(pl.clean_chart({**BASE, "seconds": 1}), tmp_path / "assets" / "scene_00.mp4", hold=8)
    chart = {"kind": "video", "source": "chart", "path": str(clip)}
    picture = {"kind": "image", "path": str(tmp_path / "assets" / "scene_01.png"), "shots": [dict(chart)]}
    pl.render_segments(tmp_path, [{"frames": 120, "duration": 4.0}, {"frames": 180, "duration": 6.0}], [chart, picture],
                       scenes=[{"narration": "One."}, {"narration": "Two.", "shots": 2}])
    alone, beside = (tmp_path / "segments" / f"seg_{k:02d}.mp4" for k in (0, 1))
    assert pl.video_frames(alone) == 120 and pl.video_frames(beside) == 180
    grab = iter(range(99))

    def at(seg, t):
        return frame_at(seg, t, tmp_path / f"frame{next(grab)}.png")

    # The scene's only visual: nothing of the values at first, then they grow, then the chart stays whole
    assert blueish(at(alone, 0.1)) == 0 < blueish(at(alone, 0.9)) < blueish(at(alone, 3.5))
    # Beside a picture: the picture for the scene's first half, then the chart, building up from its start
    surface = rgb(DARK["surface"])
    first, starts, whole = at(beside, 1.5), at(beside, 3.2), at(beside, 5.5)
    assert first.getpixel((8, 8))[2] > 90 and blueish(first) == 0             # the blue-grey picture
    assert all(abs(x - y) < 12 for x, y in zip(starts.getpixel((8, 8)), surface)) and blueish(starts) == 0
    assert abs(blueish(whole) - blueish(at(alone, 3.5))) < 200                # the same whole chart in both scenes


def upload(client, slug: str, scene: int, colour=(40, 80, 160)) -> None:
    r = client.post(f"/api/projects/{slug}/scenes/{scene}/visual", headers=H, content_type="multipart/form-data",
                    data={"file": (io.BytesIO(png_bytes(colour)), "own.png"), "credit": "", "shot": "1"})
    assert r.status_code == 200, r.get_json()


def save_charts(client, slug: str, charts: dict) -> list:
    script = project(client, slug)["script"]
    for i, chart in charts.items():
        script["scenes"][i]["chart"] = chart
    r = client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script})
    assert r.status_code == 200, r.get_json()
    return r.get_json()["script"]["scenes"]


@needs_ffmpeg
def test_a_chart_is_placed_as_a_clip_or_a_picture_beside_other_visuals(client, fakes, monkeypatch):
    monkeypatch.setattr(pl, "CHART_HOLD", 3.0)   # (a scene's clip holds for a minute; three seconds tell the same)
    slug, P = new_project(client)
    saved = save_charts(client, slug, {1: {**BASE, "type": "donut", "seconds": 0.5, "theme": "light"},
                                       2: {**BASE, "animate": False}, 3: {**BASE, "type": "line", "seconds": 0.5}})
    assert saved[1]["chart"] == {**pl.clean_chart(BASE), "type": "donut", "seconds": 0.5, "theme": "light"}
    assert saved[2]["chart"]["animate"] is False
    # It builds up unless it says otherwise (Settings): a clip; a still one is a picture
    run_job(client, slug, action="use_chart", scene=1)
    a = pl.load_json(P / "assets.json")[1]
    assert (a["source"], a["kind"], a["chosen"], a["credit"]) == ("chart", "video", "chart", "")
    assert a["path"].endswith("scene_01.mp4") and abs(a["seconds"] - 3.0) < 0.2
    run_job(client, slug, action="use_chart", scene=2)
    b = pl.load_json(P / "assets.json")[2]
    assert b["kind"] == "image" and b["path"].endswith("scene_02.png") and "seconds" not in b
    with Image.open(b["path"]) as still:
        assert still.size == (pl.W, pl.H)
    # Beside the scene's own picture: the chart is its second shot, and the scene shows both
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "use_chart", "scene": 3, "shot": 2})
    assert r.status_code == 400 and "needs its main visual" in r.get_json()["error"]
    upload(client, slug, 3)
    run_job(client, slug, action="use_chart", scene=3, shot=2)
    c = pl.load_json(P / "assets.json")[3]
    assert c["source"] != "chart" and c["kind"] == "image"
    assert (c["shots"][0]["source"], c["shots"][0]["kind"]) == ("chart", "video") and Path(c["shots"][0]["path"]).name == "scene_03_s2.mp4"
    assert pl.load_json(P / "script.json")["scenes"][3]["shots"] == 2
    # Made the main visual instead, the chart keeps the scene's extra shot
    run_job(client, slug, action="use_chart", scene=3)
    c = pl.load_json(P / "assets.json")[3]
    assert c["source"] == "chart" and c["kind"] == "video" and c["shots"][0]["source"] == "chart" and c["shots"][0]["id"] != c["id"]
    # Only the scenes keep what was drawn: nothing is left behind in the charts folder
    assert not list((P / "charts").glob("chart_*")) if (P / "charts").exists() else True
    # A clip cannot be animated with AI, and a still chart is told how it moves
    assert "already a clip" in pl.animate_problem(a) and "Builds up" in pl.animate_problem(b)


def test_the_dialogs_preview_and_background(client, fakes):
    slug, P = new_project(client)
    url = f"/api/projects/{slug}/chart"
    r = client.post(f"{url}/preview", headers=H, json={"chart": {**BASE, "type": "pie"}})
    assert r.status_code == 200 and r.mimetype == "image/png"
    img = Image.open(io.BytesIO(r.data)).convert("RGB")
    assert img.size == (960, 540) and min(count(img, c, 2) for c in DARK["series"][:3]) > 50
    r = client.post(f"{url}/preview", headers=H, json={"chart": BASE, "canvas": "9:16"})
    assert Image.open(io.BytesIO(r.data)).size == (540, 960)
    r = client.post(f"{url}/preview", headers=H, json={"chart": {"title": "One", "items": ITEMS[:1]}})
    assert r.status_code == 400 and "at least two values" in r.get_json()["error"]
    assert client.post("/api/projects/no-such-video/chart/preview", headers=H, json={"chart": BASE}).status_code == 404
    # A picture of your own behind the chart: kept in the video's charts folder, and drawn in the preview
    r = client.post(f"{url}/background", headers=H, content_type="multipart/form-data",
                    data={"file": (io.BytesIO(png_bytes((200, 40, 40))), "Sky.PNG")})
    assert r.status_code == 200, r.get_json()
    name = r.get_json()["background"]
    assert re.fullmatch(r"bg_[0-9a-f]{12}\.jpg", name) and (P / "charts" / name).is_file()
    assert client.get(r.get_json()["url"]).status_code == 200
    r = client.post(f"{url}/preview", headers=H, json={"chart": {**BASE, "background": name}})
    corner = Image.open(io.BytesIO(r.data)).convert("RGB").getpixel((3, 3))
    assert corner[0] > 80 and corner[1] < 40
    r = client.post(f"{url}/background", headers=H, content_type="multipart/form-data",
                    data={"file": (io.BytesIO(b"hello"), "notes.txt")})
    assert r.status_code == 400 and "JPG, PNG or WebP" in r.get_json()["error"]
    # Or the picture the scene shows now
    r = client.post(f"{url}/background", headers=H, json={"scene": 0})
    assert r.status_code == 400 and "Scene 1 has no visual there yet" in r.get_json()["error"]
    upload(client, slug, 0)
    r = client.post(f"{url}/background", headers=H, json={"scene": 0})
    assert r.status_code == 200 and r.get_json()["background"] != name and (P / "charts" / r.get_json()["background"]).is_file()
    for wrong in ({"scene": 0, "shot": 2}, {"scene": "0"}, {"scene": -1}, {"scene": True}, {}):
        assert client.post(f"{url}/background", headers=H, json=wrong).status_code == 400, wrong
    # A chart is not a background for a chart
    save_charts(client, slug, {1: {**BASE, "animate": False}})
    run_job(client, slug, action="use_chart", scene=1)
    r = client.post(f"{url}/background", headers=H, json={"scene": 1})
    assert r.status_code == 400 and "is a chart itself" in r.get_json()["error"]


@needs_ffmpeg
def test_the_dialog_plays_the_build(client, fakes, tmp_path):
    slug, _ = new_project(client)
    r = client.post(f"/api/projects/{slug}/chart/preview", headers=H,
                    json={"chart": {**BASE, "type": "column", "seconds": 0.5}, "clip": True})
    assert r.status_code == 200 and r.mimetype == "video/mp4" and r.data[4:8] == b"ftyp"
    clip = tmp_path / "play.mp4"
    clip.write_bytes(r.data)
    info = pl.probe_media(clip)
    assert (info["width"], info["height"]) == (960, 540) and abs(info["duration"] - 3.0) < 0.25   # the build, then whole


def test_charts_have_settings(client):
    s = client.get("/api/status").get_json()["settings"]
    assert (s["CHART_ANIMATE"], s["CHART_SECONDS"], s["CHART_THEME"]) == (True, 2.0, "dark")
    r = client.put("/api/settings", headers=H, json={"CHART_ANIMATE": False, "CHART_SECONDS": 3.5, "CHART_THEME": "Light"})
    assert r.status_code == 200, r.get_json()
    assert (pl.CHART_ANIMATE, pl.CHART_SECONDS, pl.CHART_THEME) == (False, 3.5, "light")
    chart = pl.clean_chart(BASE)
    assert not pl.chart_moves(chart) and pl.chart_seconds(chart) == 3.5 and pl.chart_theme(chart) == "light"
    assert pl.chart_painter(chart)(1.0).getpixel((5, 5)) == (255, 255, 255) and pl.chart_words(chart) == "3 bars, still"
    s = client.get("/api/status").get_json()["settings"]
    assert (s["CHART_ANIMATE"], s["CHART_SECONDS"], s["CHART_THEME"]) == (False, 3.5, "light")
    r = client.put("/api/settings", headers=H, json={"CHART_THEME": "neon"})
    assert r.status_code == 400 and r.get_json()["error"] == "CHART_THEME is dark or light"
    assert client.put("/api/settings", headers=H, json={"CHART_SECONDS": 99}).status_code == 200 and pl.CHART_SECONDS == 6.0
    names = [k for _, _, keys in pl.ASSIST_SETTING_SECTIONS for k in keys]
    assert {"CHART_ANIMATE", "CHART_SECONDS", "CHART_THEME"} <= set(names)
    example = (Path(pl.__file__).parent / ".env.example").read_text(encoding="utf-8")
    assert all(line in example.splitlines() for line in ("CHART_ANIMATE=true", "CHART_SECONDS=2", "CHART_THEME=dark"))
