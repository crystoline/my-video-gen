"""The Editor's compositor (TASK-029): the pose maths against the shared vectors (run in Node too), layers drawn
where the layout says, titles, captions, tint, shadow, transitions, chunk keys and the cache, and an FFmpeg
export of a test timeline that is re-rendered only where it changed."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

import pipeline as pl
from helpers import needs_ffmpeg

ROOT = Path(pl.__file__).resolve().parent
VECTORS = json.loads((ROOT / "tests" / "vectors" / "pose.json").read_text(encoding="utf-8"))
SMALL = {"16:9": (640, 360), "9:16": (360, 640)}   # the canvases, shrunk so FFmpeg tests stay quick


def close(got, want, where=""):
    if isinstance(want, (int, float)):
        assert isinstance(got, (int, float)) and abs(got - want) <= 1e-6, f"{where}: {got} != {want}"
    elif isinstance(want, str):
        assert got == want, f"{where}: {got!r} != {want!r}"
    elif isinstance(want, list):
        assert len(got) == len(want), f"{where}: {len(got)} items, want {len(want)}"
        for i, (g, w) in enumerate(zip(got, want)):
            close(g, w, f"{where}[{i}]")
    else:
        assert set(got) == set(want), f"{where}: keys {sorted(got)} != {sorted(want)}"
        for k in want:
            close(got[k], want[k], f"{where}.{k}")


def test_pose_at_matches_the_vectors():
    for c in VECTORS["pose_at"]:
        close(pl.pose_at(c["clip"], c["frame"]), c["want"], c["name"])


def test_layout_matches_the_vectors():
    for c in VECTORS["layout"]:
        close(pl.layout(c["track"], c["pose"], c["W"], c["H"], c.get("w"), c.get("h")), c["want"], c["name"])


def test_presets_match_the_vectors():
    for c in VECTORS["presets"]:
        close(pl.preset_keyframes(c["preset"], c["clip"]), c["want"], c["name"])
        assert pl.validate_document(dict(pl.new_document("9:16"), clips=[
            {"id": "t", "track": "title", "text": "x", "start": c["clip"]["start"], "len": c["clip"]["len"],
             "kfs": c["want"]}]))   # what a preset writes is always a valid clip
    with pytest.raises(ValueError, match="Unknown motion preset"):
        pl.preset_keyframes("spin", {"start": 0, "len": 10})


def test_part_poses_and_rig_layouts_match_the_vectors():
    for c in VECTORS["part_pose_at"]:
        close(pl.part_pose_at(c["rig"], c["clip"], c["frame"]), c["want"], c["name"])
    for c in VECTORS["rig_layouts"]:
        sizes = {k: tuple(v) for k, v in c["sizes"].items()}
        close(pl.rig_layouts(c["rig"], c["clip"], c["frame"], c["W"], c["H"], sizes), c["want"], c["name"])


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is not installed")
def test_the_javascript_twin_passes_the_same_vectors():
    r = subprocess.run(["node", "--test", str(ROOT / "webui" / "tests" / "pose.test.mjs")],
                       capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stdout + r.stderr


# ---------------------------------------------------------------- frames
def picture(path: Path, color, size=(100, 100), alpha=255) -> None:
    Image.new("RGBA", size, (*color, alpha)).save(path)


def project_with(tmp_path, images: dict) -> tuple[Path, dict]:
    """A project folder with one PNG per entry (id -> (colour, size)) and a document that lists them."""
    p = tmp_path / "proj"
    (p / "assets").mkdir(parents=True)
    doc = pl.new_document("16:9")
    for aid, (color, size) in images.items():
        picture(p / "assets" / f"{aid}.png", color, size)
        doc["assets"][aid] = {"kind": "image", "file": f"assets/{aid}.png", "name": aid, "width": size[0],
                              "height": size[1], "alpha": True}
    return p, doc


def frame(p, doc, n, captions=False, canvas="16:9"):
    doc = pl.validate_document(doc)
    sources = pl.Sources(p, doc)
    try:
        return pl.render_frame(doc, n, pl.CANVASES[canvas], captions, sources)
    finally:
        sources.close()


def px(arr, x, y):
    return tuple(int(v) for v in arr[y, x])


def near(a, b, tol=3):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def test_a_character_lands_where_the_layout_says_and_the_canvas_is_black_elsewhere(tmp_path):
    p, doc = project_with(tmp_path, {"red": ((255, 0, 0), (100, 100))})
    doc["clips"] = [{"id": "c", "track": "char", "asset": "red", "start": 0, "len": 10, "x": 25, "y": 75}]
    f = frame(p, doc, 5)
    assert f.shape == (1080, 1920, 3)
    # 36 % of 1920 is 691.2 wide, centred on (480, 810): from x 134.4 to 825.6, y 464.4 to the bottom edge
    assert px(f, 480, 810) == (255, 0, 0) and px(f, 140, 810) == (255, 0, 0) and px(f, 820, 1070) == (255, 0, 0)
    assert px(f, 480, 400) == (0, 0, 0) and px(f, 900, 810) == (0, 0, 0) and px(f, 128, 810) == (0, 0, 0)
    assert frame(p, doc, 20).max() == 0   # not active then


def test_opacity_blends_with_what_is_below(tmp_path):
    p, doc = project_with(tmp_path, {"red": ((255, 0, 0), (100, 100)), "white": ((255, 255, 255), (10, 10))})
    doc["clips"] = [{"id": "bg", "track": "bg", "asset": "white", "start": 0, "len": 10},
                    {"id": "c", "track": "char", "asset": "red", "start": 0, "len": 10, "x": 25, "y": 75, "op": 50}]
    f = frame(p, doc, 0)
    assert near(px(f, 480, 810), (255, 128, 128)) and px(f, 900, 300) == (255, 255, 255)


def test_rotation_turns_the_layer_about_its_centre(tmp_path):
    p, doc = project_with(tmp_path, {"wide": ((255, 0, 0), (200, 100))})
    doc["clips"] = [{"id": "c", "track": "char", "asset": "wide", "start": 0, "len": 10, "rot": 90}]
    f = frame(p, doc, 0)
    # 691.2 x 345.6 before turning: afterwards 345.6 wide and 691.2 tall around (960, 540)
    assert px(f, 960, 840) == (255, 0, 0) and px(f, 1110, 540) == (255, 0, 0)
    assert px(f, 1260, 540) == (0, 0, 0) and px(f, 960, 180) == (0, 0, 0)


def test_a_drop_shadow_darkens_below_the_layer(tmp_path):
    p, doc = project_with(tmp_path, {"red": ((255, 0, 0), (100, 100)), "white": ((255, 255, 255), (10, 10))})
    doc["clips"] = [{"id": "bg", "track": "bg", "asset": "white", "start": 0, "len": 10},
                    {"id": "c", "track": "char", "asset": "red", "start": 0, "len": 10, "shadow": True}]
    with_shadow = frame(p, doc, 0)
    doc["clips"][1]["shadow"] = False
    without = frame(p, doc, 0)
    below = (960, 896)   # 10 px under the square's bottom edge (885.6), inside the 16 px offset and blur
    assert px(without, *below) == (255, 255, 255) and max(px(with_shadow, *below)) < 235
    assert px(with_shadow, 960, 100) == (255, 255, 255)   # nothing well above it (the blur reaches about 50 px)


def test_tint_warms_a_grey_layer(tmp_path):
    p, doc = project_with(tmp_path, {"grey": ((128, 128, 128), (100, 100))})
    doc["clips"] = [{"id": "c", "track": "char", "asset": "grey", "start": 0, "len": 10, "tint": True}]
    r, g, b = px(frame(p, doc, 0), 960, 540)
    assert r > g > b and r - b > 40
    doc["clips"][0]["tint"] = False
    assert px(frame(p, doc, 0), 960, 540) == (128, 128, 128)


def test_a_title_is_drawn_in_the_bundled_font(tmp_path):
    p, doc = project_with(tmp_path, {})
    doc["clips"] = [{"id": "t", "track": "title", "text": "Hi", "start": 0, "len": 10}]
    img = pl.title_image("Hi", pl.layout("title", pl.pose_of({}), 1920, 1080)["font"])
    assert 60 <= img.height <= 160 and img.width < 300
    f = frame(p, doc, 0)
    middle = f[440:640, 860:1060]
    assert middle.max() > 200 and f[:300, :300].max() == 0
    assert pl.FONT_FILE.exists() and (pl.FONT_FILE.parent / "LICENSE-Geist.txt").exists()


def test_the_caption_box_sits_near_the_bottom(tmp_path):
    p, doc = project_with(tmp_path, {})
    doc["clips"] = [{"id": "k", "track": "cap", "text": "I", "start": 0, "len": 10}]
    img, left, top = pl.caption_image("I", 1920, 1080)
    size = pl.CAPTION_SIZE * 1080
    assert img.getpixel((int(0.7 * size), int(0.3 * size))) == pl.CAPTION_BOX
    assert abs((left + img.width / 2) - 960) <= 1 and abs((top + img.height) - 0.93 * 1080) <= 1
    f = frame(p, doc, 3, captions=True)
    assert near(px(f, left + int(0.7 * size), top + int(0.3 * size)), (13, 14, 15))
    assert frame(p, doc, 3, captions=False).max() == 0
    long = pl.caption_image("word " * 40, 1920, 1080)[0]
    assert long.width <= pl.CAPTION_WIDTH * 1920 + 1 and long.height > img.height * 2


def test_a_linked_caption_ends_with_its_narration():
    doc = pl.new_document("9:16")
    doc["assets"]["s"] = {"kind": "audio", "file": "audio/a.wav", "name": "A", "frames": 300}
    doc["clips"] = [{"id": "n", "track": "nar", "asset": "s", "start": 0, "len": 50},
                    {"id": "k", "track": "cap", "link": "n", "text": "linked", "start": 40, "len": 30},
                    {"id": "u", "track": "cap", "text": "free", "start": 60, "len": 10}]
    doc = pl.validate_document(doc)
    assert pl.caption_at(doc, 45)["id"] == "k" and pl.caption_at(doc, 55) is None
    assert pl.caption_at(doc, 65)["id"] == "u" and pl.caption_at(doc, 70) is None


def test_transitions_blend_the_outgoing_and_incoming_backgrounds(tmp_path):
    p, doc = project_with(tmp_path, {"white": ((255, 255, 255), (10, 10)), "blue": ((0, 0, 255), (10, 10))})
    doc["clips"] = [{"id": "a", "track": "bg", "asset": "white", "start": 0, "len": 30},
                    {"id": "b", "track": "bg", "asset": "blue", "start": 30, "len": 30,
                     "transition": {"effect": "fade", "frames": 11}}]
    assert px(frame(p, doc, 30), 960, 540) == (255, 255, 255)   # t = 0: all the old picture
    assert near(px(frame(p, doc, 35), 960, 540), (128, 128, 255))
    assert px(frame(p, doc, 40), 960, 540) == (0, 0, 255) and px(frame(p, doc, 45), 960, 540) == (0, 0, 255)
    assert px(frame(p, doc, 29), 960, 540) == (255, 255, 255)
    for effect in ("wipeleft", "slideleft"):
        doc["clips"][1]["transition"]["effect"] = effect
        f = frame(p, doc, 35)
        assert px(f, 400, 540) == (255, 255, 255) and px(f, 1500, 540) == (0, 0, 255), effect
    for effect in ("wiperight", "slideright"):
        doc["clips"][1]["transition"]["effect"] = effect
        f = frame(p, doc, 35)
        assert px(f, 400, 540) == (0, 0, 255) and px(f, 1500, 540) == (255, 255, 255), effect
    doc["clips"][1]["transition"] = {"effect": "fadeblack", "frames": 11}
    assert near(px(frame(p, doc, 32), 960, 540), (153, 153, 153))   # t = 0.2: the old picture at 60 %
    doc["clips"][1]["transition"] = {"effect": "fadewhite", "frames": 11}
    assert near(px(frame(p, doc, 38), 960, 540), (102, 102, 255))   # t = 0.8: the new picture at 60 % over white
    doc["clips"][0]["len"] = 20   # no longer ending where the next starts: no transition
    assert px(frame(p, doc, 30), 960, 540) == (0, 0, 255)


def test_chunk_keys_change_only_with_what_the_chunk_shows(tmp_path):
    p, doc = project_with(tmp_path, {"white": ((255, 255, 255), (10, 10)), "red": ((255, 0, 0), (100, 100))})
    doc["clips"] = [{"id": "bg", "track": "bg", "asset": "white", "start": 0, "len": 300},
                    {"id": "c", "track": "char", "asset": "red", "start": 100, "len": 100},
                    {"id": "k", "track": "cap", "text": "Hi", "start": 10, "len": 20}]
    doc = pl.validate_document(doc)
    size = (640, 360)
    assert pl.chunk_clip_ids(doc, 0, 90, True) == {"bg", "k"} and pl.chunk_clip_ids(doc, 0, 90, False) == {"bg"}
    assert pl.chunk_clip_ids(doc, 90, 150, False) == {"bg", "c"}
    key = pl.chunk_key(p, doc, size, 0, 90, False)
    assert key == pl.chunk_key(p, doc, size, 0, 90, False) and len(key) == 20
    moved = json.loads(json.dumps(doc))
    moved["clips"][1]["start"] = 160   # the character is outside frames 0..89 either way
    assert pl.chunk_key(p, moved, size, 0, 90, False) == key
    assert pl.chunk_key(p, moved, size, 90, 150, False) != pl.chunk_key(p, doc, size, 90, 150, False)
    posed = json.loads(json.dumps(doc))
    posed["clips"][0]["x"] = 40
    assert pl.chunk_key(p, posed, size, 0, 90, False) != key
    assert pl.chunk_key(p, doc, size, 0, 90, True) != key and pl.chunk_key(p, doc, (360, 640), 0, 90, False) != key
    picture(p / "assets" / "white.png", (250, 250, 250), (10, 10))   # the file changed (later): a new key
    later = (p / "assets" / "white.png").stat().st_mtime + 5
    os.utime(p / "assets" / "white.png", (later, later))
    assert pl.chunk_key(p, doc, size, 0, 90, False) != key
    # Which chunks are FFmpeg's alone
    assert pl.plain_background(doc, 0, 90, False)["id"] == "bg" and pl.plain_background(doc, 0, 90, True) is None
    assert pl.plain_background(doc, 90, 150, False) is None
    assert pl.plain_background(posed, 0, 90, False) is None
    assert pl.chunk_ranges(0, 400) == [(0, 150), (150, 300), (300, 400)] and pl.chunk_ranges(5, 5) == []


# ---------------------------------------------------------------- FFmpeg
def lavfi_clip(path: Path, seconds: float, size="640x360", pattern="testsrc2") -> Path:
    pl.run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"{pattern}=duration={seconds}:size={size}:rate=30", "-pix_fmt", "yuv420p",
            "-c:v", "libx264", "-preset", "ultrafast", path])
    return path


def extract(video: Path, n: int, out: Path) -> Image.Image:
    pl.run(["ffmpeg", "-y", "-v", "error", "-i", video, "-vf", f"select=eq(n\\,{n})", "-vframes", "1", out])
    with Image.open(out) as img:
        return img.convert("RGB")


@needs_ffmpeg
def test_a_frame_source_gives_the_same_frames_as_ffmpeg(tmp_path):
    clip = lavfi_clip(tmp_path / "clip.mp4", 3)
    src = pl.FrameSource(clip, 40, 640, 360)
    try:
        got = src.get(45)
        assert src.get(45) is got   # asked again: the same frame
        last = src.get(500)         # past the end: the last frame holds
    finally:
        src.close()
    ref = extract(clip, 45, tmp_path / "ref.png")
    import numpy as np
    diff = np.abs(np.asarray(got, dtype=np.int16) - np.asarray(ref, dtype=np.int16)).mean()
    assert diff < 3, diff
    assert np.abs(np.asarray(last, dtype=np.int16) - np.asarray(extract(clip, 89, tmp_path / "last.png"), dtype=np.int16)).mean() < 3


@needs_ffmpeg
def test_the_picture_exports_in_chunks_and_re_renders_only_what_changed(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "CANVASES", SMALL)
    monkeypatch.setattr(pl, "EDITOR_CHUNK_SECONDS", 5.0)
    p, doc = project_with(tmp_path, {"red": ((255, 0, 0), (100, 100))})
    lavfi_clip(p / "assets" / "bg.mp4", 15)
    doc["assets"]["bg"] = {"kind": "video", "file": "assets/bg.mp4", "name": "bg", "width": 640, "height": 360, "frames": 450}
    doc["clips"] = [{"id": "bg", "track": "bg", "asset": "bg", "start": 0, "len": 450},
                    {"id": "c", "track": "char", "asset": "red", "start": 150, "len": 150, "x": 25, "y": 75},
                    {"id": "k", "track": "cap", "text": "Hello", "start": 300, "len": 100}]
    doc = pl.validate_document(doc)
    steps = []
    out = pl.render_picture(p, doc, "16:9", 0, 450, True, tmp_path / "picture.mp4", progress=lambda d, t: steps.append((d, t)))
    assert pl.video_frames(out) == 450 and pl.media_duration(out) == pytest.approx(15, abs=0.1)
    assert steps[0] == (0, 3) and steps[-1] == (3, 3)
    cache = p / "editor" / "cache" / "chunks"
    assert len(list(cache.glob("*.mp4"))) == 3 and not list(cache.glob("*.part.mp4"))
    f200 = extract(out, 200, tmp_path / "f200.png")   # the character: 230.4 wide, centred on (160, 270)
    assert near(f200.getpixel((160, 270)), (255, 0, 0), 12) and near(f200.getpixel((160, 100)), extract(out, 100, tmp_path / "f100.png").getpixel((160, 100)), 60)
    f350 = extract(out, 350, tmp_path / "f350.png")   # the caption box near the bottom, 85 % over the pattern
    img, left, top = pl.caption_image("Hello", 640, 360)
    under = px(frame(p, doc, 350, captions=False, canvas="16:9"), left + 8, top + 5)
    want = tuple(round(0.85 * b + 0.15 * u) for b, u in zip(pl.CAPTION_BOX[:3], under))
    assert near(f350.getpixel((left + 8, top + 5)), want, 25), (f350.getpixel((left + 8, top + 5)), want)
    # Shorten the character (frames 150 to 249): only its chunk renders again
    doc["clips"][1]["len"] = 100
    steps.clear()
    pl.render_picture(p, doc, "16:9", 0, 450, True, tmp_path / "picture2.mp4", progress=lambda d, t: steps.append((d, t)))
    assert steps[0] == (2, 3) and steps[-1] == (3, 3) and len(list(cache.glob("*.mp4"))) == 4
    assert pl.video_frames(tmp_path / "picture2.mp4") == 450
    # A range, and the other layout
    part = pl.render_picture(p, doc, "9:16", 100, 160, False, tmp_path / "part.mp4")
    assert pl.video_frames(part) == 60
    tall = extract(part, 0, tmp_path / "p0.png")
    assert tall.size == (360, 640)
    with pytest.raises(ValueError, match="nothing to export"):
        pl.render_picture(p, doc, "16:9", 10, 10, False, tmp_path / "none.mp4")


# ---------------------------------------------------------------- sound
def tone_file(path: Path, seconds: float, freq: int = 440, amp: float = 0.5) -> Path:
    pl.run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"aevalsrc={amp}*sin(2*PI*{freq}*t):s=44100:d={seconds}", "-ac", "2", path])
    return path


def loudness_between(video: Path, start: float, seconds: float, tmp: Path) -> float | None:
    part = tmp / f"part_{start:.1f}.wav"
    pl.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{seconds:.3f}", "-i", video, "-vn", part])
    return pl.integrated_loudness(part)


@needs_ffmpeg
def test_the_mix_places_clips_at_their_volumes_and_fades_and_normalises(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "CANVASES", SMALL)
    p, doc = project_with(tmp_path, {"white": ((255, 255, 255), (10, 10))})
    (p / "audio").mkdir()
    tone_file(p / "audio" / "loud.wav", 6)
    tone_file(p / "audio" / "quiet.wav", 6, freq=660)
    doc["assets"]["loud"] = {"kind": "audio", "file": "audio/loud.wav", "name": "loud", "frames": 180}
    doc["assets"]["quiet"] = {"kind": "audio", "file": "audio/quiet.wav", "name": "quiet", "frames": 180}
    doc["clips"] = [{"id": "bg", "track": "bg", "asset": "white", "start": 0, "len": 300},
                    {"id": "a", "track": "nar", "asset": "loud", "start": 0, "len": 90, "vol": 100},            # 0-3 s
                    {"id": "b", "track": "sfx", "asset": "quiet", "start": 120, "len": 90, "vol": 10, "in": 30},  # 4-7 s
                    {"id": "c", "track": "mus", "asset": "loud", "start": 240, "len": 60, "vol": 100, "fade_in": 60}]  # 8-10 s
    doc = pl.validate_document(doc)
    picture = pl.render_picture(p, doc, "16:9", 0, 300, False, tmp_path / "picture.mp4")
    out = pl.mix_audio(p, doc, picture, tmp_path / "mixed.mp4", 0, 300)
    assert pl.media_duration(out) == pytest.approx(10, abs=0.15) and pl.video_frames(out) == 300
    streams = pl.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,sample_rate", "-of", "csv=p=0", out])
    assert "audio,48000" in streams.replace("audio,48000,", "audio,48000")
    full = loudness_between(out, 0, 3, tmp_path)
    assert full is not None and -17 < full < -11                     # the whole mix sits near -14 LUFS
    assert loudness_between(out, 3.2, 0.7, tmp_path) is None         # silence between the clips
    assert loudness_between(out, 4.2, 2.5, tmp_path) < full - 15     # vol 10 is 20 dB under vol 100
    assert loudness_between(out, 8.1, 0.6, tmp_path) < loudness_between(out, 9.3, 0.6, tmp_path) - 6   # fading in
    # Muting a track and exporting a range
    doc["muted"] = {"sfx": True}
    out2 = pl.mix_audio(p, doc, picture, tmp_path / "muted.mp4", 0, 300)
    assert loudness_between(out2, 4.2, 2.5, tmp_path) is None
    part = pl.render_picture(p, doc, "16:9", 60, 150, False, tmp_path / "part_pic.mp4")
    out3 = pl.mix_audio(p, doc, part, tmp_path / "part.mp4", 60, 150)
    assert pl.media_duration(out3) == pytest.approx(3, abs=0.15)
    assert loudness_between(out3, 0, 1, tmp_path) is not None and loudness_between(out3, 1.2, 1.5, tmp_path) is None


@needs_ffmpeg
def test_a_silent_timeline_still_exports_with_sound_and_a_thumbnail(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "CANVASES", SMALL)
    p, doc = project_with(tmp_path, {"blue": ((0, 0, 255), (10, 10))})
    doc["clips"] = [{"id": "bg", "track": "bg", "asset": "blue", "start": 0, "len": 60}]
    folder = tmp_path / "export"
    video = pl.export_video(p, pl.validate_document(doc), "9:16", 0, 60, False, folder)
    assert video == folder / "video.mp4" and (folder / "thumbnail.jpg").exists() and not (folder / "picture.mp4").exists()
    streams = pl.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", video])
    assert "audio" in streams and "video" in streams and pl.media_duration(video) == pytest.approx(2, abs=0.15)
    with Image.open(folder / "thumbnail.jpg") as thumb:
        assert thumb.size == (360, 640) and near(thumb.convert("RGB").getpixel((180, 320)), (0, 0, 255), 12)


def test_a_rig_turns_a_part_about_its_pivot_and_draws_its_parts_back_to_front(tmp_path):
    p, doc = project_with(tmp_path, {"red": ((255, 0, 0), (100, 100)), "blue": ((0, 0, 255), (50, 50))})
    doc["assets"]["rig"] = {"kind": "rig", "file": "", "name": "R", "width": 100, "height": 100, "parts": [
        {"id": "body", "asset": "red"}, {"id": "arm", "asset": "blue", "x": 75, "w": 50, "px": 0, "parent": "body"}],
        "poses": {"up": {"arm": {"rot": -90}}}}
    doc["clips"] = [{"id": "c", "track": "char", "asset": "rig", "start": 0, "len": 40,
                     "poses": [{"f": 0, "pose": "rest"}, {"f": 20, "pose": "up"}]}]
    # 36 % of 1920 is 691.2: the body is a red square that wide on (960, 540); the arm, half as wide, has its pivot
    # at its left edge, which sits on the body's centre, so it points right at rest and up once the pose is "up"
    rest = frame(p, doc, 0)
    assert px(rest, 1200, 540) == (0, 0, 255) and px(rest, 1000, 540) == (0, 0, 255), "the arm, drawn over the body"
    assert px(rest, 960, 300) == (255, 0, 0) and px(rest, 700, 540) == (255, 0, 0), "the body where the arm is not"
    up = frame(p, doc, 30)
    assert px(up, 960, 300) == (0, 0, 255) and px(up, 1000, 400) == (0, 0, 255), "the arm points up"
    assert px(up, 1200, 540) == (255, 0, 0) and px(up, 960, 700) == (255, 0, 0)
    assert px(up, 960, 150) == (0, 0, 0), "nothing above the body"
    mid = frame(p, doc, 10)   # halfway between the keys: the arm at 45 degrees, up and to the right
    assert px(mid, 1100, 400) == (0, 0, 255) and px(mid, 1250, 600) == (255, 0, 0)
    assert pl.chunk_key(p, doc, (640, 360), 0, 20, False) != pl.chunk_key(p, dict(doc, assets=dict(doc["assets"],
        rig=dict(doc["assets"]["rig"], poses={"up": {"arm": {"rot": -45}}}))), (640, 360), 0, 20, False), "a changed pose re-renders"


def test_the_ducking_matches_the_vectors():
    for c in VECTORS["duck_envelope"]:
        close(pl.duck_envelope(c["clips"], c["peaks"], c["depth"], c["first"], c["last"], c["muted"]), c["want"], c["name"])


def tone_level(video: Path, freq: float, start: float, seconds: float, tmp: Path) -> float:
    """The amplitude of one frequency in a stretch of a file's sound (mono, 8 kHz), from its Fourier coefficient."""
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{seconds:.3f}", "-i", str(video),
                          "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True, check=True).stdout
    x = np.frombuffer(raw, dtype="<i2").astype(float) / 32768
    t = np.arange(len(x)) / 8000
    return float(2 * abs(np.sum(x * np.exp(-2j * np.pi * freq * t))) / len(x))


@needs_ffmpeg
def test_the_music_ducks_under_the_narration_in_the_export(tmp_path, monkeypatch):
    """TASK-048: the Music track dips by the document's depth while the narration speaks, comes back after it,
    stays level with ducking off or the narration muted, and a range export dips from its first frame."""
    import math
    monkeypatch.setattr(pl, "CANVASES", SMALL)
    p, doc = project_with(tmp_path, {"white": ((255, 255, 255), (10, 10))})
    (p / "audio").mkdir()
    tone_file(p / "audio" / "voice.wav", 2, freq=1000, amp=0.25)
    tone_file(p / "audio" / "bed.wav", 6, freq=220, amp=0.3)
    doc["assets"]["voice"] = {"kind": "audio", "file": "audio/voice.wav", "name": "voice", "frames": 60}
    doc["assets"]["bed"] = {"kind": "audio", "file": "audio/bed.wav", "name": "bed", "frames": 180}
    doc["clips"] = [{"id": "bg", "track": "bg", "asset": "white", "start": 0, "len": 180},
                    {"id": "v", "track": "nar", "asset": "voice", "start": 60, "len": 60, "vol": 40},   # 2-4 s
                    {"id": "m", "track": "mus", "asset": "bed", "start": 0, "len": 180, "vol": 100}]
    doc["duck"] = 9
    doc = pl.validate_document(doc)
    picture = pl.render_picture(p, doc, "16:9", 0, 180, False, tmp_path / "picture.mp4")
    out = pl.mix_audio(p, doc, picture, tmp_path / "ducked.mp4", 0, 180)
    assert not list(tmp_path.glob("*_duck.f32")), "the envelope file is removed"
    assert (p / "editor" / "waveforms" / "voice.json").exists(), "the narration's peaks were made for the export"
    music = lambda video, at: tone_level(video, 220, at, 0.5, tmp_path)
    before, during, after = music(out, 0.8), music(out, 2.8), music(out, 5.2)
    assert 20 * math.log10(before / during) == pytest.approx(9, abs=0.6), (before, during)
    assert after == pytest.approx(before, rel=0.06), "the music comes back after the narration"
    voice = tone_level(out, 1000, 2.8, 0.5, tmp_path)
    assert voice / before == pytest.approx((0.25 * 0.4) / 0.3, rel=0.06), "the narration keeps its level"
    # Off, or with the narration muted: the music stays level
    for variant in (dict(doc, duck=0), dict(doc, muted={"nar": True})):
        flat = pl.mix_audio(p, variant, picture, tmp_path / "flat.mp4", 0, 180)
        assert music(flat, 2.8) == pytest.approx(music(flat, 0.8), rel=0.06)
    # A range from 2.5 s: already down at its first frame, with the same balance as the whole export there
    part_pic = pl.render_picture(p, doc, "16:9", 75, 150, False, tmp_path / "part_pic.mp4")
    part = pl.mix_audio(p, doc, part_pic, tmp_path / "part.mp4", 75, 150)
    whole_balance = tone_level(out, 1000, 2.6, 0.5, tmp_path) / music(out, 2.6)
    part_balance = tone_level(part, 1000, 0.1, 0.5, tmp_path) / music(part, 0.1)
    assert part_balance == pytest.approx(whole_balance, rel=0.06)


@needs_ffmpeg
def test_the_mix_is_as_long_as_the_export_and_is_never_padded_without_end(tmp_path, monkeypatch):
    """TASK-130: a narration that starts late over music that ends before the export does. The mix used to end with
    an endless padding that was then trimmed; FFmpeg 9.1 did not stop it after amix and wrote until the disk was
    full. The mix is now made as long as the export from quiet of that length, and told to end there."""
    monkeypatch.setattr(pl, "CANVASES", SMALL)
    p, doc = project_with(tmp_path, {"white": ((255, 255, 255), (10, 10))})
    (p / "audio").mkdir()
    tone_file(p / "audio" / "voice.wav", 2, freq=1000, amp=0.25)
    tone_file(p / "audio" / "bed.wav", 6, freq=220, amp=0.3)
    doc["assets"]["voice"] = {"kind": "audio", "file": "audio/voice.wav", "name": "voice", "frames": 60}
    doc["assets"]["bed"] = {"kind": "audio", "file": "audio/bed.wav", "name": "bed", "frames": 180}
    doc["clips"] = [{"id": "bg", "track": "bg", "asset": "white", "start": 0, "len": 300},
                    {"id": "v", "track": "nar", "asset": "voice", "start": 60, "len": 60, "vol": 40},   # 2-4 s
                    {"id": "m", "track": "mus", "asset": "bed", "start": 0, "len": 180, "vol": 100}]    # 0-6 s
    doc["duck"] = 0
    doc = pl.validate_document(doc)
    commands, real = [], pl.run
    monkeypatch.setattr(pl, "run", lambda cmd, cwd=None: commands.append([str(c) for c in cmd]) or real(cmd, cwd))
    picture = pl.render_picture(p, doc, "16:9", 0, 300, False, tmp_path / "picture.mp4")
    for name, variant in (("plain", doc), ("ducked", dict(doc, duck=9)),
                          ("silent", dict(doc, clips=[c for c in doc["clips"] if c["track"] == "bg"]))):
        commands.clear()
        out = pl.mix_audio(p, variant, picture, tmp_path / f"{name}.mp4", 0, 300)
        assert pl.media_duration(out) == pytest.approx(10, abs=0.15) and pl.video_frames(out) == 300, name
        assert loudness_between(out, 7.0, 2.5, tmp_path) is None, f"{name}: quiet once the music has ended"
        mix = next(c for c in commands if c[-1].endswith("_mix.wav"))
        assert "apad" not in mix[mix.index("-filter_complex") + 1] and mix[-3:-1] == ["-t", "10.000000"], name
    assert tone_level(tmp_path / "plain.mp4", 220, 1.0, 0.5, tmp_path) > 0.01 and not list(tmp_path.glob("*_mix.wav"))


def test_mouth_shapes_match_the_vectors():
    for c in VECTORS["mouth_shape_at"]:
        assert pl.mouth_shape_at(c["clips"], c["clip"], c["frame"], c["tracks"], c["muted"], c.get("speakers")) == c["want"], c["name"]


def test_the_draw_order_is_the_document_order_and_the_chunk_key_follows_it(tmp_path):
    """Layer order (TASK-062): the later clip of a track is drawn in front; moving it in the document moves it in
    the picture, and the chunk key changes with it (it used to sort the clips by id)."""
    p, doc = project_with(tmp_path, {"red": ((255, 0, 0), (100, 100)), "blue": ((0, 0, 255), (100, 100))})
    doc["clips"] = [{"id": "r", "track": "char", "asset": "red", "start": 0, "len": 10},
                    {"id": "b", "track": "char", "asset": "blue", "start": 0, "len": 10}]
    assert px(frame(p, doc, 5), 960, 540) == (0, 0, 255), "the later clip is in front"
    swapped = dict(doc, clips=list(reversed(doc["clips"])))
    assert px(frame(p, swapped, 5), 960, 540) == (255, 0, 0), "brought forward: the other one"
    key = lambda d: pl.chunk_key(p, d, (640, 360), 0, 10, False)   # noqa: E731
    assert key(doc) != key(swapped), "the chunk re-renders when the order changes"


def test_a_flipped_clip_mirrors_the_picture_and_a_rig_s_parts(tmp_path):
    """Flip horizontal (TASK-060): a picture is mirrored about its centre, a rig's parts are mirrored across its box,
    the chunk re-renders, and only pictures (Characters, Background) can be flipped."""
    p, doc = project_with(tmp_path, {"red": ((255, 0, 0), (100, 100)), "blue": ((0, 0, 255), (50, 50))})
    two = Image.new("RGBA", (100, 50), (255, 0, 0, 255))   # the left half red, the right half green
    two.paste((0, 255, 0, 255), (50, 0, 100, 50))
    two.save(p / "assets" / "two.png")
    doc["assets"]["two"] = {"kind": "image", "file": "assets/two.png", "name": "two", "width": 100, "height": 50, "alpha": True}
    doc["clips"] = [{"id": "c", "track": "char", "asset": "two", "start": 0, "len": 10}]
    # a character is 691 px wide, centred on 960: the halves meet there
    assert px(frame(p, doc, 5), 800, 540) == (255, 0, 0) and px(frame(p, doc, 5), 1120, 540) == (0, 255, 0)
    flipped = dict(doc, clips=[dict(doc["clips"][0], flip=True)])
    f = frame(p, flipped, 5)
    assert px(f, 800, 540) == (0, 255, 0) and px(f, 1120, 540) == (255, 0, 0), "flipped: the halves swap"
    assert px(f, 960, 300) == (0, 0, 0) and px(f, 600, 540) == (0, 0, 0), "and it stays where it was"
    tilted = dict(doc, clips=[dict(doc["clips"][0], flip=True, rot=90)])
    f = frame(p, tilted, 5)
    assert px(f, 960, 400) != (0, 0, 0) and px(f, 1200, 540) == (0, 0, 0), "the clip's rotation still applies to the mirrored picture"
    doc["assets"]["rig"] = {"kind": "rig", "file": "", "name": "R", "width": 100, "height": 100, "parts": [
        {"id": "body", "asset": "red"}, {"id": "mark", "asset": "blue", "x": 25, "w": 30}]}
    doc["clips"] = [{"id": "r", "track": "char", "asset": "rig", "start": 0, "len": 10}]
    # the mark sits a quarter of the way in from the left of the box: centred on 787, 207 px wide; the body is behind it
    assert px(frame(p, doc, 5), 787, 540) == (0, 0, 255) and px(frame(p, doc, 5), 1133, 540) == (255, 0, 0)
    flipped = dict(doc, clips=[dict(doc["clips"][0], flip=True)])
    f = frame(p, flipped, 5)
    assert px(f, 1133, 540) == (0, 0, 255) and px(f, 787, 540) == (255, 0, 0), "flipped: the part is mirrored across the box"
    key = lambda d: pl.chunk_key(p, d, (640, 360), 0, 10, False)   # noqa: E731
    assert key(doc) != key(flipped), "flipping re-renders the chunk"
    with pytest.raises(ValueError, match="can be flipped"):
        pl.validate_document(dict(doc, clips=[{"id": "t", "track": "title", "text": "x", "start": 0, "len": 10, "flip": True}]))
    with pytest.raises(ValueError, match="can be flipped"):
        pl.validate_document(dict(doc, clips=[{"id": "k", "track": "cap", "text": "x", "start": 0, "len": 10, "flip": True}]))


def test_a_clip_faces_the_way_it_moves_and_turns_along_its_path(tmp_path):
    """Walk across, Face the way it moves and Turn along the path (TASK-064): the heading and facing maths against
    the vectors; with `face` a picture is mirrored while its keyframes carry it left (a rig's parts with it), with
    `orient` it is turned to its heading; the chunk re-renders; only pictures face."""
    for c in VECTORS["heading_at"]:
        close(pl.heading_at(c["clip"], c["frame"], c["W"], c["H"]), c["want"], c["name"])
    for c in VECTORS["facing_at"]:
        got = pl.facing_at(c["clip"], c["frame"], c["W"], c["H"])
        close(got["rot"], c["want"]["rot"], c["name"])
        assert got["flip"] == c["want"]["flip"], c["name"]
    p, doc = project_with(tmp_path, {"red": ((255, 0, 0), (100, 100)), "blue": ((0, 0, 255), (50, 50))})
    two = Image.new("RGBA", (100, 50), (255, 0, 0, 255))   # the left half red, the right half green
    two.paste((0, 255, 0, 255), (50, 0, 100, 50))
    two.save(p / "assets" / "two.png")
    doc["assets"]["two"] = {"kind": "image", "file": "assets/two.png", "name": "two", "width": 100, "height": 50, "alpha": True}
    k = lambda f, x, y: {"f": f, "x": x, "y": y, "scale": 100, "rot": 0, "op": 100}   # noqa: E731
    left = [k(0, 90, 50), k(10, 10, 50)]   # at frame 5 it is centred on 960, heading left
    doc["clips"] = [{"id": "c", "track": "char", "asset": "two", "start": 0, "len": 10, "kfs": left, "face": True}]
    f = frame(p, doc, 5)
    assert px(f, 800, 540) == (0, 255, 0) and px(f, 1120, 540) == (255, 0, 0), "heading left with face: mirrored"
    right = dict(doc, clips=[dict(doc["clips"][0], kfs=[k(0, 10, 50), k(10, 90, 50)])])
    f = frame(p, right, 5)
    assert px(f, 800, 540) == (255, 0, 0) and px(f, 1120, 540) == (0, 255, 0), "heading right: as drawn"
    down = dict(doc, clips=[dict(doc["clips"][0], face=False, orient=True, kfs=[k(0, 50, 10), k(10, 50, 90)])])
    flat = dict(down, clips=[dict(down["clips"][0], orient=False)])
    f = frame(p, down, 5)
    assert px(f, 960, 840) != (0, 0, 0) and px(f, 1260, 540) == (0, 0, 0), "heading down with orient: the wide picture stands tall"
    f = frame(p, flat, 5)
    assert px(f, 960, 840) == (0, 0, 0) and px(f, 1260, 540) != (0, 0, 0), "without orient it lies wide"
    doc["assets"]["rig"] = {"kind": "rig", "file": "", "name": "R", "width": 100, "height": 100, "parts": [
        {"id": "body", "asset": "red"}, {"id": "mark", "asset": "blue", "x": 25, "w": 30}]}
    rig = dict(doc, clips=[{"id": "r", "track": "char", "asset": "rig", "start": 0, "len": 10, "kfs": left, "face": True}])
    f = frame(p, rig, 5)
    assert px(f, 1133, 540) == (0, 0, 255) and px(f, 787, 540) == (255, 0, 0), "a rig heading left with face: its parts mirrored across the box"
    key = lambda d: pl.chunk_key(p, d, (640, 360), 0, 10, False)   # noqa: E731
    assert key(doc) != key(dict(doc, clips=[dict(doc["clips"][0], face=False)])) and key(down) != key(flat), "the flags re-render the chunk"
    walk = pl.preset_keyframes("walk", {"start": 0, "len": 10, "x": 70, "y": 66})
    assert [(w["f"], w["x"]) for w in walk] == [(0, 125.0), (10, -25.0)], "Walk across from the nearer side"
    assert pl.validate_document(dict(doc, clips=[dict(doc["clips"][0], kfs=walk, preset="walk", orient=True)]))
    with pytest.raises(ValueError, match="face the way"):
        pl.validate_document(dict(doc, clips=[{"id": "t", "track": "title", "text": "x", "start": 0, "len": 10, "face": True}]))
    with pytest.raises(ValueError, match="have a pose"):
        pl.validate_document(dict(doc, clips=[{"id": "k", "track": "cap", "text": "x", "start": 0, "len": 10, "orient": True}]))


def test_a_speaking_rig_shows_the_mouth_the_narration_calls_for(tmp_path):
    p, doc = project_with(tmp_path, {"red": ((255, 0, 0), (100, 100)), "blue": ((0, 0, 255), (50, 20)),
                                     "green": ((0, 255, 0), (50, 20))})
    (p / "audio").mkdir()
    (p / "audio" / "n.mp3").write_bytes(b"")
    pl.save_json(p / "audio" / "n.json", {"characters": list("aaaa"), "start": [0, 0.5, 1.0, 1.5], "end": [0.5, 1.0, 1.5, 2.0]})
    doc["assets"]["nar"] = {"kind": "audio", "file": "audio/n.mp3", "name": "N", "frames": 60, "align": "audio/n.json"}
    doc["assets"]["rig"] = {"kind": "rig", "file": "", "name": "R", "width": 100, "height": 100, "parts": [
        {"id": "body", "asset": "red"}, {"id": "mouth", "asset": "blue", "y": 75, "w": 50, "shapes": {"open": "green"}}]}
    doc["clips"] = [{"id": "c", "track": "char", "asset": "rig", "start": 0, "len": 120, "mouth": {"part": "mouth"}},
                    {"id": "n", "track": "nar", "asset": "nar", "start": 30, "len": 60}]
    # the mouth sits three quarters down the box: on (960, 712.8), 345.6 wide; the body (red) is behind it
    assert px(frame(p, doc, 10), 960, 712) == (0, 0, 255), "before the narration: closed, the part's own picture"
    assert px(frame(p, doc, 45), 960, 712) == (0, 255, 0), "an 'a' is being spoken: the open mouth"
    assert px(frame(p, doc, 45), 960, 540) == (255, 0, 0)
    assert px(frame(p, doc, 100), 960, 712) == (0, 0, 255), "after the narration: closed"
    assert px(frame(p, dict(doc, muted={"nar": True}), 45), 960, 712) == (0, 0, 255), "a muted narration moves no mouth"
    key = lambda d: pl.chunk_key(p, d, (640, 360), 30, 60, False)   # noqa: E731
    assert key(doc) != key(dict(doc, muted={"nar": True})), "muting the narration changes the chunk"
    before = key(doc)
    pl.save_json(p / "audio" / "n.json", {"characters": list("mmmm"), "start": [0, 0.5, 1.0, 1.5], "end": [0.5, 1.0, 1.5, 2.0]})
    assert key(doc) != before, "new word timings re-render the chunk"
    assert px(frame(p, doc, 45), 960, 712) == (0, 0, 255), "an 'm' closes the mouth"
