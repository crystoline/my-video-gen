"""An encode that fits the size (TASK-143, docs/HIDEF_PLAN.md D5 and D8): a finished video's encoder settings by
its size level and its codec, H.264 as always unless H.265 is asked for; an export's picture kept for each of them;
what every file of both workflows says of itself (High profile and BT.709 for H.264, Main and "hvc1" for H.265); a
scene's clip that keeps the encoder's settings and the frames a second it was written with, so that a change of
them makes it again with the reason said and nothing made before is made again without one; and the Export dialog's
request, over the web and from the Assistant. Everything is made with FFmpeg here; nothing is paid."""
from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path

import pytest
from PIL import Image

import pipeline as pl
import webui as wu
from helpers import H, HAS_FFMPEG, needs_ffmpeg, project, run_job
from test_compose import SMALL, extract, near, project_with
from test_editor import animation, rgba_png, upload
from test_staleness import rendered_project
from videogen import render

GB = 2 ** 30
needs_h265 = pytest.mark.skipif(not (HAS_FFMPEG and pl.ffmpeg_has_encoder("libx265")), reason="This FFmpeg has no libx265 encoder")
BT709 = {"pix_fmt": "yuv420p", "color_range": "tv", "color_space": "bt709", "color_transfer": "bt709", "color_primaries": "bt709"}
H264 = {"codec_name": "h264", "profile": "High", "codec_tag_string": "avc1", **BT709}
H265 = {"codec_name": "hevc", "profile": "Main", "codec_tag_string": "hvc1", **BT709}


def says(path) -> dict:
    """What a video file says of its picture (ffprobe)."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=codec_name,codec_tag_string,profile,pix_fmt,color_range,color_space,color_transfer,"
                          "color_primaries,width,height", "-of", "json", str(path)], capture_output=True, text=True, check=True).stdout
    return json.loads(out)["streams"][0]


def is_a(path, kind: dict) -> dict:
    """The file's picture is of this kind (H264 or H265 above); what it says, for more checks."""
    said = says(path)
    assert {k: said.get(k) for k in kind} == kind, (str(path), said)
    return said


def decoded(path) -> int:
    """How many frames of a file a player gets, read to its end without a complaint from the decoder."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0", "-f", "null", "-"], capture_output=True, text=True)
    assert r.returncode == 0 and not r.stderr.strip(), r.stderr[-600:]
    return pl.video_frames(path)


def key_frames(path) -> list[int]:
    """The numbers of a file's frames a player can start at."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=flags", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return [n for n, flags in enumerate(line for line in out.splitlines() if line.strip()) if "K" in flags]


def setting(encode: list, name: str) -> str:
    return encode[encode.index(name) + 1]


def crf_of(path) -> str:
    """The quality number a file was written with, as its encoder notes it in the picture's own data."""
    found = re.search(rb"crf=([0-9.]+)", Path(path).read_bytes())
    return found.group(1).decode() if found else ""


def two_chunks(tmp_path) -> tuple[Path, dict]:
    """An edit of two seconds: a picture alone for the first (FFmpeg's own path), a character over it for the
    second (the compositor's)."""
    p, doc = project_with(tmp_path, {"blue": ((0, 0, 255), (64, 36)), "red": ((255, 0, 0), (100, 100))})
    doc["clips"] = [{"id": "bg", "track": "bg", "asset": "blue", "start": 0, "len": 60},
                    {"id": "c", "track": "char", "asset": "red", "start": 30, "len": 30, "x": 25, "y": 75}]
    return p, pl.validate_document(doc)


# ---------------------------------------------------------------------------- the settings

def test_a_finished_videos_encoder_settings_follow_its_size_level_and_its_codec():
    assert pl.EXPORT_CODEC == "h264" and list(pl.EXPORT_CODECS) == ["h264", "hevc"], "H.264 stays what is made (D8)"
    # H.264 at 1080p is the app's working encode itself: what was made before a codec could be chosen is kept
    assert pl.export_encode() == pl.export_encode("1080p", "h264") == pl.ENCODE and pl.export_encode() is not pl.ENCODE
    assert pl.EXPORT_QUALITY["h264"]["1080p"] == int(setting(pl.ENCODE, "-crf"))
    for codec, (label, encoder) in pl.EXPORT_CODECS.items():
        for level in pl.EXPORT_SIZES:
            encode = pl.export_encode(level, codec)
            assert setting(encode, "-c:v") == encoder and pl.video_codec(encode) == codec
            assert setting(encode, "-crf") == str(pl.EXPORT_QUALITY[codec][level]), "each size level has its own quality number"
            assert [setting(encode, k) for k in ("-preset", "-pix_fmt", "-r")] == [setting(pl.ENCODE, k) for k in ("-preset", "-pix_fmt", "-r")]
            assert ("-x265-params" in encode) == (codec == "hevc")
    hevc = pl.export_encode("1440p", "hevc")
    assert setting(hevc, "-tag:v") == "hvc1" and "open-gop=0" in setting(hevc, "-x265-params").split(":"), "a closed GOP, named as players need it"
    # A larger size is not written more coarsely than a smaller one, and H.265 has a number of its own
    for codec in pl.EXPORT_CODECS:
        q = pl.EXPORT_QUALITY[codec]
        assert q["1080p"] >= q["1440p"] >= q["2160p"] > 0
    # A codec as a request says it
    assert [pl.export_codec(said) for said in (None, "", "h264", "H.264", "hevc", "HEVC", "h265", "H.265", " h-265 ")] \
        == ["h264", "h264", "h264", "h264", "hevc", "hevc", "hevc", "hevc", "hevc"]
    with pytest.raises(ValueError, match="Unknown format 'vp9': choose H.264 or H.265"):
        pl.export_codec("vp9")
    assert pl.video_codec() == "h264" and pl.video_codec(hevc) == "hevc"


def test_a_chunks_key_holds_its_encoder_settings(tmp_path):
    p, doc = two_chunks(tmp_path)
    size = (640, 360)
    key = pl.chunk_key(p, doc, size, 0, 30, False)
    assert key == pl.chunk_key(p, doc, size, 0, 30, False, list(pl.ENCODE)) == pl.chunk_key(p, doc, size, 0, 30, False, pl.export_encode("1080p", "h264"))
    hevc = pl.chunk_key(p, doc, size, 0, 30, False, pl.export_encode("1080p", "hevc"))
    finer = list(pl.ENCODE)
    finer[finer.index("-crf") + 1] = "17"
    assert len({key, hevc, pl.chunk_key(p, doc, size, 0, 30, False, finer)}) == 3, "another codec or quality number is another chunk"
    plan = pl.chunk_plan(p, doc, size, 0, 60, False, pl.export_encode("1080p", "hevc"))
    assert [(r, path.name) for r, path in plan] == [((a, b), f"{pl.chunk_key(p, doc, size, a, b, False, pl.export_encode('1080p', 'hevc'))}.mp4")
                                                     for a, b in pl.chunk_ranges(0, 60)]
    assert [path for _r, path in plan] != [path for _r, path in pl.chunk_plan(p, doc, size, 0, 60, False)]
    # What an export of a level may be written with, by codec; and the working encode where no codec's is that one
    encodes = pl.export_encodes("1080p")
    assert list(encodes) == ["h264", "hevc"] and encodes["h264"] == pl.ENCODE
    for level in ("1440p", "2160p"):
        encodes = pl.export_encodes(level)
        assert ("" in encodes) == (pl.EXPORT_QUALITY["h264"][level] != pl.EXPORT_QUALITY["h264"]["1080p"])
        assert encodes.get("", pl.ENCODE) == pl.ENCODE


def test_an_h265_encoder_gets_its_share_of_the_threads_and_its_own_memory(monkeypatch):
    import videogen.compose as compose
    monkeypatch.setattr(compose.os, "cpu_count", lambda: 12)
    monkeypatch.setattr(pl, "RENDER_JOBS", 4)
    small, big = (1920, 1080), (3840, 2160)
    assert pl.encoder_threads(small, 2) is None and pl.encoder_threads(small, 2, "h264") is None, "H.264 at the Editor's own size: as always"
    assert pl.encoder_threads(small, 2, "hevc") == 6 and pl.encoder_threads(small, 12, "hevc") == 2
    assert pl.encoder_threads(big, 3) == 4 == pl.encoder_threads(big, 3, "hevc")
    # Its threads reach H.264 as FFmpeg's own, H.265 as the size of the encoder's pool; none given: the settings as they are
    hevc = pl.export_encode("1080p", "hevc")
    assert pl.encode_args() == pl.ENCODE and pl.encode_args(None, hevc) == hevc and pl.encode_args(0, hevc) == hevc
    assert pl.encode_args(6) == [*pl.ENCODE, "-threads", "6"]
    with_pool = pl.encode_args(6, hevc)
    assert setting(with_pool, "-x265-params") == setting(hevc, "-x265-params") + ":pools=6" and "-threads" not in with_pool
    assert [a for a in with_pool if "pools" not in str(a)] == [a for a in hevc if "open-gop" not in str(a)]
    assert setting(hevc, "-x265-params") == setting(pl.export_encode("1080p", "hevc"), "-x265-params"), "(the settings themselves are left as they were)"
    # Its memory is its own, and holds an export's workers back as H.264's does
    assert pl.encoder_memory(big, 4, "hevc") == big[0] * big[1] * compose.HEVC_FRAME_BYTES * (compose.HEVC_FRAMES + compose.HEVC_THREAD_FRAMES * 4)
    assert pl.encoder_memory(big, 4) == big[0] * big[1] * compose.ENCODER_FRAME_BYTES * (compose.ENCODER_FRAMES + compose.ENCODER_THREAD_FRAMES * 4)
    monkeypatch.setattr(compose, "physical_memory", lambda: 1024 * GB)
    assert pl.export_workers(small, 9, "hevc") == 4 == pl.export_workers(small, 9)
    need = pl.encoder_memory(big, pl.encoder_threads(big, 1, "hevc"), "hevc")
    monkeypatch.setattr(compose, "physical_memory", lambda: int(need / compose.ENCODER_MEMORY_SHARE) + 1)   # room for one, not for two
    assert pl.export_workers(big, 9, "hevc") == 1
    monkeypatch.setattr(compose, "physical_memory", lambda: None)   # (where it cannot be asked: as many as the setting says)
    assert pl.export_workers(big, 9, "hevc") == 4


# ---------------------------------------------------------------------------- an export as H.265

@needs_h265
def test_an_exports_picture_is_made_as_h265_and_what_was_made_as_h264_is_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "CANVASES", SMALL)
    monkeypatch.setattr(pl, "EDITOR_CHUNK_SECONDS", 1.0)
    monkeypatch.setattr(pl, "timed_exports", lambda: [])
    p, doc = two_chunks(tmp_path)
    made = {}
    usual = pl.render_picture(p, doc, "16:9", 0, 60, False, tmp_path / "usual.mp4", report=made)
    assert made["rendered"] == 60 and is_a(usual, H264)["width"] == 640 and crf_of(usual) == "20.0"
    chunks = sorted(pl.chunk_cache(p).glob("*.mp4"))
    assert len(chunks) == 2
    # Asked as H.265: said before it starts that the picture made as H.264 is made once more, and why
    est = pl.export_estimate(p, doc, "16:9", 0, 60, False, codec="h265")
    assert (est["codec"], est["codec_label"], est["todo"], est["again"]) == ("hevc", "H.265", 60, 60)
    est = pl.export_estimate(p, doc, "16:9", 0, 60, False)
    assert (est["codec"], est["codec_label"], est["todo"], est["again"]) == ("h264", "H.264", 0, 0)
    lines = []
    pl.LOG_HOOKS.append(lines.append)
    try:
        small = pl.render_picture(p, doc, "16:9", 0, 60, False, tmp_path / "small.mp4", report=made, codec="H.265")
    finally:
        pl.LOG_HOOKS.remove(lines.append)
    assert made["rendered"] == 60 and any("Rendering 2 of 2 chunks (640x360, 60 frames, H.265)" in line for line in lines), lines
    assert any("60 of these frames were made before at this size with other encoder settings (another format or quality number): "
               "they are made again with these" in line for line in lines), "the export's own log says why too"
    said = is_a(small, H265)
    assert (said["width"], said["height"]) == (640, 360) and decoded(small) == 60 == decoded(usual)
    assert crf_of(small) == f"{pl.EXPORT_QUALITY['hevc']['1080p']}.0", "its own quality number is what the encoder was given"
    assert key_frames(small)[:1] == [0] and 30 in key_frames(small), "each chunk starts where a player can"
    # It shows what the H.264 picture shows
    for n, spot, colour in ((10, (160, 270), (0, 0, 255)), (45, (160, 270), (255, 0, 0)), (45, (480, 90), (0, 0, 255))):
        a, b = extract(usual, n, tmp_path / f"u{n}.png"), extract(small, n, tmp_path / f"s{n}.png")
        assert near(a.getpixel(spot), colour, 12) and near(b.getpixel(spot), colour, 12), (n, spot, a.getpixel(spot), b.getpixel(spot))
    # Both are kept: neither is made again, whichever is asked next
    assert len(sorted(pl.chunk_cache(p).glob("*.mp4"))) == 4 and all(c.exists() for c in chunks)
    for codec in ("hevc", "h264", "hevc"):
        est = pl.export_estimate(p, doc, "16:9", 0, 60, False, codec=codec)
        assert (est["todo"], est["again"]) == (0, 0)
        pl.render_picture(p, doc, "16:9", 0, 60, False, tmp_path / "again.mp4", report=made, codec=codec)
        assert made["rendered"] == 0 and says(tmp_path / "again.mp4")["codec_name"] == codec
    assert {says(c)["codec_name"] for c in pl.chunk_cache(p).glob("*.mp4")} == {"h264", "hevc"}
    # The finished file: the picture copied with its name as players need it, the sound, and its thumbnail
    video = pl.export_video(p, doc, "16:9", 0, 60, False, tmp_path / "export", codec="hevc")
    assert is_a(video, H265) and decoded(video) == 60 and (tmp_path / "export" / "thumbnail.jpg").stat().st_size > 0
    sound = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_name", "-of", "csv=p=0", str(video)],
                           capture_output=True, text=True, check=True).stdout.strip()
    assert sound == "aac"
    with Image.open(tmp_path / "export" / "thumbnail.jpg") as thumb:
        assert thumb.size == (640, 360)


@needs_h265
def test_a_larger_h265_export_has_its_levels_quality_number_and_its_encoders_threads(tmp_path, monkeypatch):
    import videogen.compose as compose
    monkeypatch.setattr(pl, "CANVASES", SMALL)
    monkeypatch.setattr(pl, "EDITOR_CHUNK_SECONDS", 1.0)
    monkeypatch.setattr(pl, "RENDER_JOBS", 2)
    monkeypatch.setattr(compose.os, "cpu_count", lambda: 12)
    monkeypatch.setattr(compose, "physical_memory", lambda: 8 * GB)
    seen = []
    encoder, plain = compose.encoder, compose.render_plain

    def spy_encoder(out, size, threads=None, encode=None):
        seen.append(("drawn", tuple(size), threads, pl.video_codec(encode), setting(encode, "-crf")))
        return encoder(out, size, threads, encode)

    def spy_plain(project, doc, clip, first, last, size, out, threads=None, encode=None):
        seen.append(("plain", tuple(size), threads, pl.video_codec(encode), setting(encode, "-crf")))
        return plain(project, doc, clip, first, last, size, out, threads, encode)

    monkeypatch.setattr(compose, "encoder", spy_encoder)
    monkeypatch.setattr(compose, "render_plain", spy_plain)
    p, doc = two_chunks(tmp_path)
    made = {}
    big = pl.render_picture(p, doc, "16:9", 0, 60, False, tmp_path / "big.mp4", size="1440p", report=made, codec="hevc")
    crf = str(pl.EXPORT_QUALITY["hevc"]["1440p"])
    assert sorted(seen) == [("drawn", (854, 480), 6, "hevc", crf), ("plain", (854, 480), 6, "hevc", crf)]
    assert made["rendered"] == 60 and decoded(big) == 60 and is_a(big, H265)["height"] == 480 and crf_of(big) == f"{crf}.0"
    seen.clear()   # at the Editor's own size too an H.265 encoder has its share (H.264's own choice there is left alone)
    pl.render_picture(p, doc, "16:9", 0, 60, False, tmp_path / "own.mp4", report=made, codec="hevc")
    pl.render_picture(p, doc, "16:9", 0, 60, False, tmp_path / "usual.mp4", report=made)
    own = str(pl.EXPORT_QUALITY["hevc"]["1080p"])
    assert len(seen) == 4 and set(seen) == {("drawn", (640, 360), None, "h264", "20"), ("drawn", (640, 360), 6, "hevc", own),
                                            ("plain", (640, 360), None, "h264", "20"), ("plain", (640, 360), 6, "hevc", own)}


@needs_h265
def test_h265_chunks_made_with_other_numbers_of_threads_join_into_a_file_that_plays(tmp_path, monkeypatch):
    """An export joins its chunks without encoding them again, whichever export made each: one made alone with
    every thread and one made beside others with two must still be one stream to a player."""
    import videogen.compose as compose
    monkeypatch.setattr(pl, "CANVASES", SMALL)
    monkeypatch.setattr(pl, "EDITOR_CHUNK_SECONDS", 1.0)
    monkeypatch.setattr(compose, "physical_memory", lambda: 64 * GB)
    seen = []
    encoder = compose.encoder

    def spy_encoder(out, size, threads=None, encode=None):
        seen.append(threads)
        return encoder(out, size, threads, encode)

    monkeypatch.setattr(compose, "encoder", spy_encoder)
    p, doc = project_with(tmp_path, {"blue": ((0, 0, 255), (64, 36)), "red": ((255, 0, 0), (100, 100))})
    doc["clips"] = [{"id": "bg", "track": "bg", "asset": "blue", "start": 0, "len": 90},
                    {"id": "c", "track": "char", "asset": "red", "start": 0, "len": 90, "x": 25, "y": 75,
                     "kfs": [{"f": 0, "x": 20}, {"f": 89, "x": 80}]}]   # (it moves: every chunk is drawn, and has something to encode)
    doc = pl.validate_document(doc)
    made = {}
    monkeypatch.setattr(pl, "RENDER_JOBS", 1)
    monkeypatch.setattr(compose.os, "cpu_count", lambda: 16)
    pl.render_picture(p, doc, "16:9", 0, 30, False, tmp_path / "first.mp4", report=made, codec="hevc")   # the first second alone: 16 threads
    monkeypatch.setattr(pl, "RENDER_JOBS", 2)
    monkeypatch.setattr(compose.os, "cpu_count", lambda: 4)
    whole = pl.render_picture(p, doc, "16:9", 0, 90, False, tmp_path / "whole.mp4", report=made, codec="hevc")   # the other two: 2 each
    assert seen == [16, 2, 2] and made["rendered"] == 60
    assert is_a(whole, H265) and decoded(whole) == 90 and [n for n in key_frames(whole) if n % 30 == 0] == [0, 30, 60]
    for n, x in ((15, 0.3), (45, 0.5), (75, 0.7)):   # the character where the edit has it, in each chunk
        got = extract(whole, n, tmp_path / f"w{n}.png").getpixel((round(640 * x), 270))
        assert near(got, (255, 0, 0), 14), (n, got)


def test_an_export_is_refused_as_h265_where_ffmpeg_cannot_make_it(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "CANVASES", SMALL)
    monkeypatch.setattr(pl, "ffmpeg_has_encoder", lambda name: name != "libx265")
    p, doc = two_chunks(tmp_path)
    with pytest.raises(RuntimeError, match=r"This FFmpeg cannot make H\.265 \(it has no libx265 encoder\)\. Export as H\.264 instead\."):
        pl.render_picture(p, doc, "16:9", 0, 60, False, tmp_path / "no.mp4", codec="hevc")
    assert not (tmp_path / "no.mp4").exists() and not list(pl.chunk_cache(p).glob("*.mp4"))
    assert pl.export_codecs() == [{"id": "h264", "label": "H.264"}], "and the dialog does not offer it"
    monkeypatch.setattr(pl, "ffmpeg_has_encoder", lambda name: True)
    offered = pl.export_codecs()
    assert [c["id"] for c in offered] == ["h264", "hevc"] and offered[1]["label"] == "H.265" and offered[1]["note"] == pl.CODEC_NOTES["hevc"]
    assert "YouTube" in offered[1]["note"] and "@" not in offered[1]["note"]


def test_an_exports_time_is_taken_from_exports_of_its_codec_where_there_are_some():
    size = (1920, 1080)
    timed = [{"width": 1920, "height": 1080, "codec": "h264", "rendered": 100, "render_seconds": 10.0},
             {"width": 1920, "height": 1080, "rendered": 100, "render_seconds": 30.0},   # (one from before records said their codec: H.264)
             {"width": 1920, "height": 1080, "codec": "hevc", "rendered": 100, "render_seconds": 80.0}]
    assert pl.export_rate(size, timed) == (0.2, True) == pl.export_rate(size, timed, "h264")
    assert pl.export_rate(size, timed, "hevc") == (0.8, True)
    assert pl.export_rate(size, timed[:2], "hevc") == (0.2, True), "none of its codec yet: the size's others, a first measure"
    rate, measured = pl.export_rate((2560, 1440), timed, "hevc")
    assert not measured and rate == pytest.approx(120.0 / 300 * (2560 * 1440) / (1920 * 1080))


# ---------------------------------------------------------------------------- what every file says

@needs_ffmpeg
def test_every_file_of_the_scene_workflow_says_the_high_profile_and_bt709(tmp_path, monkeypatch):
    size = (320, 180)
    ff = lambda *a: subprocess.run(["ffmpeg", "-y", "-v", "error", *map(str, a)], check=True)   # noqa: E731
    ff("-f", "lavfi", "-i", "testsrc2=size=600x400:rate=1", "-frames:v", "1", tmp_path / "photo.png")
    ff("-f", "lavfi", "-i", "testsrc2=size=320x240:rate=30:duration=3", "-pix_fmt", "yuv420p", tmp_path / "stock.mp4")
    seg = tmp_path / "segments"
    seg.mkdir()
    pl.render_scene({"kind": "image", "path": str(tmp_path / "photo.png")}, 75, seg / "seg_00.mp4", 0, size, keyframes=[60])
    pl.render_scene({"kind": "video", "path": str(tmp_path / "stock.mp4")}, 60, seg / "seg_01.mp4", 1, size, keyframes=[15])
    timeline = [{"frames": 60, "duration": 2.0}, {"frames": 60, "duration": 2.0}]
    joins = [{"frames": 15, "effect": "fade"}]
    render._join_pieces(seg, timeline, joins, tmp_path / "quick.mp4")
    render._join_chain(seg, timeline, joins, tmp_path / "slow.mp4")
    ff("-f", "lavfi", "-i", "sine=frequency=300:duration=4", "-ar", "48000", tmp_path / "narration.wav")
    pl.mix_final(tmp_path / "quick.mp4", tmp_path / "narration.wav", tmp_path / "final.mp4")
    files = [seg / "seg_00.mp4", seg / "seg_01.mp4", *sorted((seg / "parts").glob("*.ts")), tmp_path / "quick.mp4", tmp_path / "slow.mp4",
             tmp_path / "final.mp4"]
    assert len(files) >= 6, "(the two scenes, the transition between them, the video joined both ways, and the finished file)"
    if pl.ffmpeg_has_filter("subtitles"):   # with on-screen text burned in, as a Short's is: the picture is encoded once more
        pl.write_callout_ass({"text": "Hello", "start": 0.2, "end": 1.5}, tmp_path / "cap.ass", size)
        pl.mix_final(tmp_path / "quick.mp4", tmp_path / "narration.wav", tmp_path / "burned.mp4", subtitles="cap.ass")
        files.append(tmp_path / "burned.mp4")
    for path in files:
        said = says(path)
        assert {k: said.get(k) for k in ("codec_name", "profile", *BT709)} == {"codec_name": "h264", "profile": "High", **BT709}, (path.name, said)
        assert (said["width"], said["height"]) == size
    assert pl.video_frames(tmp_path / "quick.mp4") == 120 == pl.video_frames(tmp_path / "slow.mp4")
    # The finished file starts with its index, as the services ask ("moov atom at the front of the file")
    head = (tmp_path / "final.mp4").read_bytes()
    assert 0 < head.find(b"moov") < head.find(b"mdat")


@needs_ffmpeg
def test_the_editors_chunks_and_its_export_say_the_high_profile_and_bt709(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "CANVASES", SMALL)
    monkeypatch.setattr(pl, "EDITOR_CHUNK_SECONDS", 1.0)
    p, doc = two_chunks(tmp_path)
    video = pl.export_video(p, doc, "16:9", 0, 60, False, tmp_path / "export", size="1440p")
    chunks = sorted(pl.chunk_cache(p).glob("*.mp4"))
    assert len(chunks) == 2
    for path in (*chunks, video):
        assert is_a(path, H264)["height"] == 480, path.name
    head = video.read_bytes()
    assert 0 < head.find(b"moov") < head.find(b"mdat") and decoded(video) == 60


# ---------------------------------------------------------------------------- a scene's clip and its settings

@pytest.fixture
def scenes(tmp_path, monkeypatch):
    """Three small pictures as a video's visuals, hard cuts between its scenes, and what the renderer logs."""
    monkeypatch.setattr(pl, "CROSSFADE", 0)
    (tmp_path / "assets").mkdir()
    for k in range(3):
        Image.new("RGB", (320, 180), (30, 60 + 40 * k, 120)).save(tmp_path / "assets" / f"scene_{k:02d}.png")
    lines = []
    pl.LOG_HOOKS.append(lines.append)

    def run(n: int = 2, **more) -> list[str]:
        """Render the first n scenes; the log lines that say a scene is made."""
        lines.clear()
        assets = [{"kind": "image", "path": str(tmp_path / "assets" / f"scene_{k:02d}.png")} for k in range(n)]
        pl.render_segments(tmp_path, [{"frames": 30, "duration": 1.0}] * n, assets, size=(320, 180), **more)
        return [line.split("] ", 1)[-1] for line in lines if "endering scene" in line or "re-rendering" in line]

    yield tmp_path, run
    pl.LOG_HOOKS.remove(lines.append)


def record_of(folder) -> dict:
    return pl.load_json(folder / "segments" / "render.json")


@needs_ffmpeg
def test_a_scenes_clip_keeps_what_it_was_encoded_with_and_is_made_again_when_that_changes(scenes, monkeypatch):
    folder, run = scenes
    assert run() == ["Rendering scene 1/2 (image, 1.0s)", "Rendering scene 2/2 (image, 1.0s)"]
    index = record_of(folder)
    assert index["seg_00"]["encode"] == [30, *pl.ENCODE] == pl.scene_encode() == index["seg_01"]["encode"]
    assert run() == [], "nothing changed: nothing is made again"
    # A clip from before its record said so is taken as made with the settings of then, and kept
    assert render.ENCODE_BEFORE == [30, "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-r", "30"] == pl.scene_encode()
    for entry in index.values():
        del entry["encode"]
    pl.save_json(folder / "segments" / "render.json", index)
    before = {name: (folder / "segments" / f"{name}.mp4").stat().st_mtime_ns for name in index}
    assert run() == [] and {name: (folder / "segments" / f"{name}.mp4").stat().st_mtime_ns for name in index} == before
    # Other settings: each clip is made again, and the reason is said
    coarser = [*pl.ENCODE]
    coarser[coarser.index("-crf") + 1] = "30"
    monkeypatch.setattr(pl, "ENCODE", coarser)
    assert {crf_of(folder / "segments" / f"{name}.mp4") for name in index} == {"20.0"}
    assert run() == ["Scene 1 was made with other encoder settings, re-rendering", "Scene 2 was made with other encoder settings, re-rendering"]
    index = record_of(folder)
    assert index["seg_00"]["encode"] == [30, *coarser] and run() == []
    assert {crf_of(folder / "segments" / f"{name}.mp4") for name in index} == {"30.0"}, "the clips are written with the new settings"
    # And other frames a second
    monkeypatch.setattr(pl, "FPS", 25)
    assert pl.scene_encode()[0] == 25
    assert run() == ["Scene 1 was made with other encoder settings, re-rendering", "Scene 2 was made with other encoder settings, re-rendering"]


@needs_ffmpeg
def test_a_scenes_clip_is_made_again_when_its_on_screen_text_or_its_fade_to_black_is_gone(scenes):
    if not pl.ffmpeg_has_filter("subtitles"):
        pytest.skip("This FFmpeg cannot draw on-screen text")
    folder, run = scenes
    text = {"text": "4 cm a year", "start": 0.1, "end": 0.9}
    assert len(run(callouts=[text, None], ending=10)) == 2
    index = record_of(folder)
    assert "callout" in index["seg_00"] and index["seg_01"]["fade_out"] == 10 and "fade_out" not in index["seg_00"]
    assert run(callouts=[text, None], ending=10) == []
    # The text taken away: the clip that shows it is made again (it was kept, and went on showing the text)
    assert run(callouts=[None, None], ending=10) == ["Rendering scene 1/2 (image, 1.0s)"]
    assert "callout" not in record_of(folder)["seg_00"] and run(callouts=[None, None], ending=10) == []
    # A scene added after the last: the one that was last no longer fades to black
    assert run(3, callouts=[None, None, None], ending=10) == ["Rendering scene 2/3 (image, 1.0s)", "Rendering scene 3/3 (image, 1.0s)"]
    index = record_of(folder)
    assert "fade_out" not in index["seg_01"] and index["seg_02"]["fade_out"] == 10
    # No ending any more: the last scene is made again without its fade
    assert run(3, callouts=[None, None, None]) == ["Rendering scene 3/3 (image, 1.0s)"]
    assert "fade_out" not in record_of(folder)["seg_02"] and run(3, callouts=[None, None, None]) == []
    mid = extract(folder / "segments" / "seg_02.mp4", 29, folder / "last.png").getpixel((160, 90))
    assert near(mid, (30, 140, 120), 12), f"its last frame shows the picture, not black: {mid}"


def test_a_video_says_when_the_encoders_settings_changed_and_one_from_before_is_not_flagged(client, fakes, monkeypatch):
    slug, P = rendered_project(client)
    record = pl.load_render_record(P)
    assert record["video"]["settings"]["encode"] == [30, *pl.ENCODE]
    assert project(client, slug)["video"] == "ready"
    del record["video"]["settings"]["encode"]   # a video rendered before the record said so
    pl.save_json(P / pl.RENDER_RECORD, record)
    p = project(client, slug)
    assert (p["video"], p["video_changes"]) == ("ready", []), "nothing made before is said to be out of date for this alone"
    finer = [*pl.ENCODE]
    finer[finer.index("-crf") + 1] = "17"
    monkeypatch.setattr(pl, "ENCODE", finer)
    p = project(client, slug)
    assert (p["video"], p["video_changes"]) == ("outdated", ["The video encoder's settings changed"])
    old, new = {"scenes": [], "settings": {}}, {"scenes": [], "settings": {"callouts": None, "encode": [30, *finer]}}
    assert pl.video_changes(old, new) == ["The video encoder's settings changed"]
    assert pl.video_changes(old, {"scenes": [], "settings": {"callouts": None, "encode": render.ENCODE_BEFORE}}) == []


# ---------------------------------------------------------------------------- asked over the web

@needs_h265
def test_an_export_is_asked_as_h265_over_the_web(client, monkeypatch, tmp_path):
    monkeypatch.setattr(pl, "CANVASES", SMALL)
    monkeypatch.setattr(pl, "EDITOR_CHUNK_SECONDS", 1.0)
    slug, p = animation(client, "Smaller file", "16:9")
    r = upload(client, slug, rgba_png((64, 32)), "rover.png", name="Rover")
    doc = r.get_json()["doc"]
    doc["clips"] = [{"id": "c1", "track": "char", "asset": r.get_json()["asset"], "start": 0, "len": 30, "x": 50, "y": 50}]
    r = client.put(f"/api/projects/{slug}/editor", json={"rev": doc["rev"], "doc": doc}, headers=H)
    assert r.status_code == 200, r.get_json()
    rev = r.get_json()["doc"]["rev"]
    shown = client.get(f"/api/projects/{slug}/editor").get_json()
    assert [(c["id"], c["label"]) for c in shown["codecs"]] == [("h264", "H.264"), ("hevc", "H.265")] and shown["export_codec"] == "h264"
    assert "note" not in shown["codecs"][0] and shown["codecs"][1]["note"] == pl.CODEC_NOTES["hevc"]

    def estimate(**asked):
        r = client.post(f"/api/projects/{slug}/estimate", json={"action": "editor_export", **asked}, headers=H)
        assert r.status_code == 200, r.get_json()
        return r.get_json()

    est = estimate(codec="h265")
    assert est["items"] == [] and (est["export"]["codec"], est["export"]["codec_label"], est["export"]["todo"]) == ("hevc", "H.265", 30)
    assert estimate()["export"]["codec"] == "h264" and estimate(codec="vp9").get("export") in (None, {})
    r = client.post(f"/api/projects/{slug}/jobs", json={"action": "editor_export", "codec": "vp9"}, headers=H)
    assert r.status_code == 400 and "choose H.264 or H.265" in r.get_json()["error"]
    j = run_job(client, slug, action="editor_export", layout="16:9", codec="h265")
    assert j["label"] == f"Export revision {rev} (16:9, H.265)"
    assert any(f"Export r{rev}-16x9-h265-" in line and "640×360, as H.265" in line for line in j["lines"]), j["lines"]
    assert any("Rendering 1 of 1 chunks (640x360, 30 frames, H.265)" in line for line in j["lines"])
    [e] = client.get(f"/api/projects/{slug}/editor/exports").get_json()
    assert (e["status"], e["codec"], e["size"], e["frames"], e["rendered"]) == ("done", "hevc", "1080p", 30, 30)
    assert e["id"].startswith(f"r{rev}-16x9-h265-2")
    video = p / "editor" / "exports" / e["id"] / "video.mp4"
    assert is_a(video, H265) and decoded(video) == 30
    history = {h["id"]: h for h in wu.job_history(slug)}
    assert history[j["id"]]["retry"] == {"action": "editor_export", "layout": "16:9", "codec": "h265"}, "tried again, it is H.265 again"
    assert client.get(f"/api/projects/{slug}/editor").get_json()["export_codec"] == "hevc", "the dialog opens on what was asked last"
    # An export at a larger size as H.265 says both (exports are listed by the second they began in, so each of
    # these begins in one of its own)
    time.sleep(1.05)
    j = run_job(client, slug, action="editor_export", layout="16:9", size="1440p", codec="hevc")
    assert j["label"] == f"Export revision {rev} (16:9, 1440p, H.265)"
    newest = client.get(f"/api/projects/{slug}/editor/exports").get_json()[0]
    assert (newest["codec"], newest["size"], newest["width"]) == ("hevc", "1440p", 854) and "-1440p-h265-" in newest["id"]
    # And H.264 is what an export is that names none, as always
    time.sleep(1.05)
    j = run_job(client, slug, action="editor_export", layout="16:9")
    assert j["label"] == f"Export revision {rev} (16:9)"
    newest = client.get(f"/api/projects/{slug}/editor/exports").get_json()[0]
    assert newest["codec"] == "h264" and "h265" not in newest["id"] and is_a(p / "editor" / "exports" / newest["id"] / "video.mp4", H264)
    assert client.get(f"/api/projects/{slug}/editor").get_json()["export_codec"] == "h264"
    # Where FFmpeg cannot make it, the request is refused with what to do, before anything is queued
    monkeypatch.setattr(pl, "ffmpeg_has_encoder", lambda name: name != "libx265")
    r = client.post(f"/api/projects/{slug}/jobs", json={"action": "editor_export", "codec": "h265"}, headers=H)
    assert r.status_code == 400 and r.get_json()["error"] == "This FFmpeg cannot make H.265 (it has no libx265 encoder). Export as H.264 instead."
    assert [c["id"] for c in client.get(f"/api/projects/{slug}/editor").get_json()["codecs"]] == ["h264"]
    assert estimate(codec="h265").get("export") in (None, {})


def test_the_assistant_names_an_h265_export_in_what_it_proposes():
    assert pl.assist_title("editor_export", {"codec": "h265"}) == "Export the edit as H.265"
    assert pl.assist_title("editor_export", {"size": "1440p", "codec": "hevc"}) == "Export the edit at 1440p as H.265"
    assert pl.assist_title("editor_export", {"size": "4K", "codec": "H.265"}) == "Export the edit at 4K as H.265"
    assert pl.assist_title("editor_export", {"size": "1440p"}) == "Export the edit at 1440p"
    assert pl.assist_title("editor_export", {"size": "1440p", "codec": "h264"}) == "Export the edit at 1440p"
    plain = pl.assist_title("editor_export", {})
    assert plain == pl.assist_title("editor_export", {"codec": "h264"}) == pl.assist_title("editor_export", {"codec": "vp9"}) and "H.26" not in plain
    told = pl.export_told({"again": 150, "frames": 600})   # what an export's result tells Claude of frames made a second time
    assert told == {"made_again": "150 of the picture's 600 frames were made before at this size with other encoder settings "
                                  "(another format or quality number), so they were made again with these"}
    assert pl.export_told({"again": 0, "frames": 600}) == {}
    said = pl.ASSIST_ACTIONS["editor_export"][1]
    assert "options.codec" in said and "h265" in said and "@" not in said
