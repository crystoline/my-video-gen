"""The render with FFmpeg: scenes and cross-fades, the narration and music mix, captions, on-screen text
and charts, the thumbnail and the Short, and render.json, which records what the video and thumbnail were
made from.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import subprocess
import textwrap
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import config, common, channels, writer, voice, visuals


def render_jobs() -> int:
    """How many scenes render at once: RENDER_JOBS from .env, or a quarter of the CPU cores (1 to 4)."""
    return config.RENDER_JOBS if config.RENDER_JOBS > 0 else max(1, min(4, (os.cpu_count() or 2) // 4))


# Every scene is converted to and tagged as HD colour (BT.709, limited range), so scenes from different
# sources join without colour shifts or mid-stream format changes.
RENDER_VERSION = 2   # bump when render_scene's output changes, so cached scenes are rendered again
AUTOMATIC_VISUALS = 2   # how Automatic picks a scene's number of visuals (1: one, or one per SHOT_SECONDS, max 3)
TAG_BT709 = "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv"
# What a scene's clip was written with before its record said so (TASK-143, docs/HIDEF_PLAN.md D5): thirty frames a
# second and the encoder's settings of then. A clip or a video whose record lacks them is taken as made with these,
# so nothing made before is made again, or said to be out of date, for this alone.
ENCODE_BEFORE = [30, "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-r", "30"]
KEY_EXTRAS = ("split", "fade_out", "callout")   # what a scene's clip key holds only when the scene has it


def size_encode(size: tuple[int, int] | None = None) -> list:
    """The encoder's settings a scripted video of `size` pixels is written with (none: the video's own size, W and
    H): those of its size level (config.export_encode), worked out now from the settings as they are. A size that
    is no level's (a Short) is written as a 1080p video is. Today each level has the same quality number, so every
    list is ENCODE itself and nothing made before is made again."""
    size = tuple(size or (config.W, config.H))
    level = next((k for k in config.SIZE_LEVELS if config.level_size(k) == size), config.SIZE_LEVEL)
    return config.export_encode(level)


def scene_encode(size: tuple[int, int] | None = None) -> list:
    """What a scene's clip is written with, as its record keeps it: the frames a second, then the encoder's
    settings (size_encode)."""
    return [config.FPS, *size_encode(size)]


# A still's slow zoom (docs/HIDEF_PLAN.md, TASK-145). The picture is first scaled to a working frame, and each frame
# of the zoom is a window cut out of it and scaled to the video's size. The working frame decides two things: how
# sharp the picture stays (the window at the zoom's fullest, 1.2, must not be smaller than the video's frame), and
# how steadily it moves (the window's corner sits on whole pixels of the working frame, so a finer one moves in
# finer steps). It was always twice the video's size, 3840×2160 for a 1080p video. That stays the least, so a
# larger video moves as steadily as a 1080p one does, by its share of the frame; and it is ZOOM_ROOM times the
# video's size where that is more, so no picture loses sharpness as the zoom grows. Measured for TASK-145
# (docs/BACKLOG.md) on a detailed picture of 6000 pixels. At 3840×2160, 1.5 times is as sharp as twice (within 2
# percent by the measure used) in 5 to 8 percent less time, and 1.25 times is about 4.5 percent less sharp. At
# 2560×1440 the least frame is 2 to 7 percent less sharp than twice with that picture, and exactly as sharp and 12
# percent faster with one of 1920 pixels. The encoder's memory is the same whatever the working frame.
ZOOM_FRAME = 3840 * 2160     # the working frame's pixels at least
ZOOM_ROOM = 1.5              # and its sides as a multiple of the video's at least (the zoom's fullest is 1.2)


def zoom_frame(w: int, h: int) -> tuple[int, int]:
    """The working frame a still's zoom is cut out of, for a video of w×h pixels: in the video's proportion, each
    side even, twice the video's size up to 1920×1080 (as it always was)."""
    k = max(ZOOM_ROOM, min(2.0, math.sqrt(ZOOM_FRAME / (w * h))))
    return int(round(w * k / 2)) * 2, int(round(h * k / 2)) * 2


_SCALE_MATRIX = {"bt709": "bt709", "bt470bg": "bt601", "smpte170m": "smpte170m", "bt601": "bt601",
                 "smpte240m": "smpte240m", "fcc": "fcc", "bt2020nc": "bt2020", "bt2020c": "bt2020"}


def source_matrix(path) -> str:
    """The colour matrix of a video file, for converting it correctly. Untagged files are assumed to be
    BT.709 when they are HD and BT.601 when smaller, which is what players assume too."""
    try:
        out = common.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=color_space,height",
                   "-of", "default=nw=1", path])
    except RuntimeError:
        return "bt709"
    info = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    if info.get("color_space") in _SCALE_MATRIX:
        return _SCALE_MATRIX[info["color_space"]]
    return "bt709" if int(info.get("height") or 1080) >= 720 else "bt601"


def _shot_chain(asset: dict, frames: int, w: int, h: int, index: int) -> str:
    """Filters that turn one visual into exactly `frames` frames of w x h video (an input's chain in a graph)."""
    src = asset["path"]
    if asset["kind"] == "image":
        step = 0.20 / max(frames, 1)
        z = f"1+{step:.7f}*on" if index % 2 == 0 else f"1.20-{step:.7f}*on"
        zw, zh = zoom_frame(w, h)
        return (f"scale={zw}:{zh}:force_original_aspect_ratio=increase,crop={zw}:{zh},"
                f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                f":d={frames}:s={w}x{h}:fps={config.FPS},setsar=1,"
                f"scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,{TAG_BT709}")
    return (f"scale={w}:{h}:force_original_aspect_ratio=increase:in_color_matrix={source_matrix(src)}"
            f":out_color_matrix=bt709:out_range=tv,crop={w}:{h},fps={config.FPS},setsar=1,format=yuv420p,"
            f"trim=end_frame={frames},setpts=PTS-STARTPTS,{TAG_BT709}")


def render_scene(asset: dict, frames: int, out: Path, index: int, size: tuple[int, int] | None = None,
                 keyframes: tuple[int, ...] | list[int] = (), shots: list[dict] | None = None,
                 overlay: str | None = None, counts: list[int] | None = None, fade_out: int = 0,
                 encode: list | None = None) -> None:
    """Render one scene's visual to exactly `frames` frames. `keyframes` are frame numbers where the
    segment will later be cut without re-encoding (where its cross-fades start and end). With `shots`
    (several visuals), the scene shows each in turn as one segment, for `counts` frames each (by default
    visuals.split_frames). `overlay` names a subtitle file in the segment's folder (the scene's on-screen
    callout) to burn in. With `fade_out`, the last that many frames fade to black (the video's ending).
    `encode` is the encoder's settings (none: those of the size, size_encode)."""
    w, h = size or (config.W, config.H)
    encode = size_encode((w, h)) if encode is None else encode
    out = Path(out).resolve()   # FFmpeg runs in the segment folder when there is an overlay
    burn = f",subtitles={overlay}" if overlay else ""
    if fade_out:   # (after the callout, so its text fades with the picture)
        burn += f",fade=t=out:s={frames - fade_out}:n={fade_out}"
    if shots and len(shots) > 1:
        n = len(shots)
        counts = counts or visuals.split_frames(frames, shots)
        inputs, chains = [], []
        for k, (shot, count) in enumerate(zip(shots, counts)):
            path = str(Path(shot["path"]).resolve())
            inputs += (["-i", path] if shot["kind"] == "image" else ["-stream_loop", "-1", "-i", path])
            chains.append(f"[{k}:v]{_shot_chain(dict(shot, path=path), count, w, h, index + k)}[s{k}]")
        graph = ";".join(chains) + ";" + "".join(f"[s{k}]" for k in range(n)) + f"concat=n={n}:v=1:a=0{burn}[v]"
        cmd = ["ffmpeg", "-y", *inputs, "-filter_complex", graph, "-map", "[v]", "-an"]
        if keyframes:
            cmd += ["-force_key_frames", "expr:" + "+".join(f"eq(n,{k})" for k in keyframes), "-forced-idr", "1"]
        tmp = out.with_name(out.stem + ".part.mp4")
        common.run([*cmd, "-frames:v", frames, *encode, tmp], cwd=out.parent)
        tmp.replace(out)
        return
    src = str(Path(asset["path"]).resolve())
    if asset["kind"] == "image":
        # Slow "Ken Burns" zoom; alternate zoom-in and zoom-out for variety.
        step = 0.20 / max(frames, 1)
        z = f"1+{step:.7f}*on" if index % 2 == 0 else f"1.20-{step:.7f}*on"
        zw, zh = zoom_frame(w, h)
        vf = (f"scale={zw}:{zh}:force_original_aspect_ratio=increase,crop={zw}:{zh},"
              f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
              f":d={frames}:s={w}x{h}:fps={config.FPS},setsar=1,"
              f"scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,{TAG_BT709}{burn}")
        cmd = ["ffmpeg", "-y", "-i", src, "-vf", vf]
    else:
        vf = (f"scale={w}:{h}:force_original_aspect_ratio=increase:in_color_matrix={source_matrix(src)}"
              f":out_color_matrix=bt709:out_range=tv,crop={w}:{h},fps={config.FPS},setsar=1,format=yuv420p,{TAG_BT709}{burn}")
        cmd = ["ffmpeg", "-y", "-stream_loop", "-1", "-i", src, "-vf", vf, "-an"]
    if keyframes:
        cmd += ["-force_key_frames", "expr:" + "+".join(f"eq(n,{k})" for k in keyframes), "-forced-idr", "1"]
    tmp = out.with_name(out.stem + ".part.mp4")   # a half-written file must never look like a finished scene
    common.run([*cmd, "-frames:v", frames, *encode, tmp], cwd=out.parent)
    tmp.replace(out)


def trimmed(shot: dict) -> dict:
    """A clip with a start or end time, as a file of just that part (cut once, kept in assets/trims/), so it plays and
    loops like any clip; anything else as it is."""
    if shot.get("kind") != "video" or not (shot.get("start") or shot.get("end")):
        return shot
    used, src = visuals.clip_range(shot), Path(shot["path"])
    if not used or not src.is_file():
        return shot
    start, end = used
    st = src.stat()
    tag = hashlib.sha1(f"{src.name}:{st.st_size}:{st.st_mtime_ns}:{start:.3f}:{end:.3f}".encode()).hexdigest()[:10]
    folder = src.parent / "trims"
    out = folder / f"{src.stem}_{tag}.mp4"
    if not out.exists():
        folder.mkdir(exist_ok=True)
        common.log(f"Cutting {src.name} to its part from {start:.1f} s to {end:.1f} s")
        tmp = out.with_name(out.stem + ".part.mp4")
        common.run(["ffmpeg", "-y", "-ss", f"{start:.3f}", "-i", src, "-t", f"{end - start:.3f}", "-map", "0:v:0", "-an",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", tmp])
        tmp.replace(out)
        for old in folder.iterdir():   # (an earlier cut of the same file is no longer needed)
            if old != out and re.fullmatch(rf"{re.escape(src.stem)}_[0-9a-f]{{10}}\.mp4", old.name):
                old.unlink()
    return {k: v for k, v in shot.items() if k not in ("start", "end")} | {"path": str(out), "seconds": end - start}


def crossfade_frames() -> int:
    if config.CROSSFADE <= 0:
        return 0
    if not common.ffmpeg_has_filter("xfade"):
        common.log("Note: this FFmpeg has no xfade filter (needs 4.3 or newer), so scenes use hard cuts")
        return 0
    return round(config.CROSSFADE * config.FPS)


def transition_setting(scene: dict | None) -> str | None:
    """A scene's own transition (script.json "transition", how it appears after the scene before it), or None
    when it uses the default."""
    value = (scene or {}).get("transition")
    return value if value in config.TRANSITIONS else None


def scene_joins(scenes: list[dict] | None, n: int) -> list[dict]:
    """How each of n scenes gives way to the next: one {"effect", "frames"} per boundary (n - 1). The effect is
    the next scene's own transition or TRANSITION; cuts, and every boundary when CROSSFADE is 0, have no frames."""
    length = crossfade_frames() if n > 1 else 0
    default = config.TRANSITION if config.TRANSITION in config.TRANSITIONS else "fade"
    joins = []
    for i in range(1, n):
        effect = transition_setting(scenes[i] if scenes and i < len(scenes) else None) or default
        # (xfade lists its transitions like options; some arrived after FFmpeg 4.3)
        if effect not in ("fade", "cut") and length and not common.ffmpeg_filter_has_option("xfade", effect):
            common.log(f"Note: this FFmpeg has no '{effect}' transition, so scene {i + 1} cross-fades instead")
            effect = "fade"
        joins.append({"effect": effect, "frames": length} if length and effect != "cut" else {"effect": "cut", "frames": 0})
    return joins


def describe_joins(joins: list[dict]) -> str:
    moving = [j for j in joins if j["frames"]]
    if not moving:
        return "hard cuts"
    names = sorted({config.TRANSITIONS.get(j["effect"], j["effect"]).lower() for j in moving})
    cuts = len(joins) - len(moving)
    return (f"{moving[0]['frames'] / config.FPS:.2f}s transitions ({', '.join(names)})"
            + (f" and {cuts} cut{'s' if cuts > 1 else ''}" if cuts else ""))


def packet_count(path: Path) -> int | None:
    out = common.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets",
               "-show_entries", "stream=nb_read_packets", "-of", "default=nw=1:nk=1", path])
    # MPEG-TS files list the stream twice (once inside its program), so take the first number
    return next((int(line) for line in out.split() if line.isdigit()), None)


def _file_sig(path: Path) -> list[int]:
    st = path.stat()
    return [st.st_mtime_ns, st.st_size]


def edge_frames(joins: list[dict], i: int) -> tuple[int, int]:
    """Frames scene i shares with the scene before it (its head) and with the one after it (its tail)."""
    return (joins[i - 1]["frames"] if i > 0 else 0), (joins[i]["frames"] if i < len(joins) else 0)


def fade_cuts(frames: int, xf_in: int, xf_out: int) -> list[int]:
    """Frame numbers where a scene's segment is cut: after the transition it shares with the scene before it
    (the first xf_in frames) and where its transition into the next scene starts (none at cuts)."""
    return ([xf_in] if xf_in else []) + ([frames] if xf_out else [])


def _join_chain(seg_dir: Path, timeline: list[dict], joins: list[dict], out: Path, encode: list | None = None) -> None:
    """Join every segment in one filter graph. Re-encodes the whole video; only used as a fallback."""
    n = len(timeline)
    inputs, chain = [], []
    for i in range(n):
        inputs += ["-i", seg_dir / f"seg_{i:02d}.mp4"]
        chain.append(f"[{i}:v]settb=AVTB,fps={config.FPS}[s{i}]")
    prev, offset = "[s0]", 0
    for i in range(1, n):
        offset += timeline[i - 1]["frames"]
        label = "[v]" if i == n - 1 else f"[x{i}]"
        j = joins[i - 1]
        if j["frames"]:
            chain.append(f"{prev}[s{i}]xfade=transition={j['effect']}:duration={j['frames'] / config.FPS:.6f}"
                         f":offset={offset / config.FPS:.6f}{label}")
        else:
            # (concat outputs a microsecond time base; xfade needs both of its inputs on the same one)
            chain.append(f"{prev}[s{i}]concat=n=2:v=1:a=0,settb=1/{config.FPS}{label}")
        prev = label
    common.run(["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(chain), "-map", "[v]", *(encode or config.ENCODE), out])


def _split_segment(seg: Path, cuts: list[int], dests: list[Path], expect: list[int]) -> None:
    """Cut a segment at its keyframes without re-encoding (with no cuts, it is just repackaged as one piece)."""
    parts = dests[0].parent
    pattern = parts / f"split_{seg.stem}_%d.ts"
    where = ["-segment_frames", ",".join(map(str, cuts))] if cuts else ["-segment_time", "100000"]
    common.run(["ffmpeg", "-y", "-i", seg, "-map", "0:v", "-c", "copy", "-f", "segment", *where,
                "-reset_timestamps", "1", "-segment_format", "mpegts", pattern])
    pieces = [parts / f"split_{seg.stem}_{k}.ts" for k in range(len(dests))]
    try:
        counts = [packet_count(p) if p.exists() else None for p in pieces]
        if counts != expect or (parts / f"split_{seg.stem}_{len(dests)}.ts").exists():
            raise RuntimeError(f"{seg.name} did not split into {expect} frames (got {counts})")
        for piece, dest in zip(pieces, dests):
            piece.replace(dest)
    finally:
        for leftover in parts.glob(f"split_{seg.stem}_*.ts"):
            leftover.unlink()


def _make_fade(tail: Path, head: Path, xf: int, out: Path, effect: str = "fade", encode: list | None = None) -> None:
    tmp = out.with_name(out.stem + ".part.ts")
    common.run(["ffmpeg", "-y", "-i", tail, "-i", head, "-filter_complex",
         f"[0:v]settb=AVTB,fps={config.FPS}[a];[1:v]settb=AVTB,fps={config.FPS}[b];"
         f"[a][b]xfade=transition={effect}:duration={xf / config.FPS:.6f}:offset=0,{TAG_BT709}[v]",
         "-map", "[v]", "-frames:v", xf, *(encode or config.ENCODE), "-f", "mpegts", tmp])
    tmp.replace(out)


def _join_pieces(seg_dir: Path, timeline: list[dict], joins: list[dict], out: Path, encode: list | None = None) -> None:
    """Transitions without re-encoding the whole video: each segment is cut at its keyframes into
    head / body / tail, only the short transitions (tail of one scene + head of the next) are encoded, and
    everything is concatenated as is. Pieces are cached, so after changing one scene only its own
    pieces and its two transitions are redone. At a cut, one body simply follows the other."""
    n = len(timeline)
    parts = seg_dir / "parts"
    parts.mkdir(exist_ok=True)
    index_path = parts / "index.json"
    index = common.load_json(index_path) if index_path.exists() else {}
    keep = {index_path.name}
    body_frames = []
    for i, tl in enumerate(timeline):
        seg = seg_dir / f"seg_{i:02d}.mp4"
        xf_in, xf_out = edge_frames(joins, i)
        cuts = fade_cuts(tl["frames"], xf_in, xf_out)
        names = (["head"] if xf_in else []) + ["body"] + (["tail"] if xf_out else [])
        dests = [parts / f"seg_{i:02d}_{name}.ts" for name in names]
        expect = ([xf_in] if xf_in else []) + [tl["frames"] - xf_in] + ([xf_out] if xf_out else [])
        sig = {"seg": _file_sig(seg), "cuts": cuts}
        keep.update(d.name for d in dests)
        body_frames.append(tl["frames"] - xf_in)
        if index.get(seg.stem) != sig or not all(d.exists() for d in dests):
            _split_segment(seg, cuts, dests, expect)
            index[seg.stem] = sig
            common.save_json(index_path, index)
    made = 0
    for i, j in enumerate(joins):
        if not j["frames"]:
            continue
        tail, head = parts / f"seg_{i:02d}_tail.ts", parts / f"seg_{i + 1:02d}_head.ts"
        fade = parts / f"fade_{i:02d}.ts"
        sig = {"tail": _file_sig(tail), "head": _file_sig(head), "xf": j["frames"]}
        if j["effect"] != "fade":   # (only then, so fades made before transitions could vary stay cached)
            sig["effect"] = j["effect"]
        keep.add(fade.name)
        if index.get(fade.stem) != sig or not fade.exists():
            _make_fade(tail, head, j["frames"], fade, j["effect"], encode)
            index[fade.stem] = sig
            common.save_json(index_path, index)
            made += 1
    lines = ["ffconcat version 1.0"]
    for i in range(n):
        lines += [f"file 'seg_{i:02d}_body.ts'", f"duration {body_frames[i] / config.FPS:.6f}"]
        if i < n - 1 and joins[i]["frames"]:
            lines += [f"file 'fade_{i:02d}.ts'", f"duration {joins[i]['frames'] / config.FPS:.6f}"]
    (parts / "join.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    keep.add("join.txt")
    common.log(f"Joining {n} scenes with {describe_joins(joins)} "
               f"({made} of {sum(1 for j in joins if j['frames'])} transitions re-made)")
    common.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", parts / "join.txt", "-map", "0:v", "-c", "copy", out])
    for f in parts.iterdir():   # pieces of scenes that no longer exist
        if f.name not in keep:
            f.unlink()


JOIN_RECORD = "join.json"   # in the segments folder: the transitions the joined video was made with


def join_segments(seg_dir: Path, timeline: list[dict], joins: list[dict], out: Path, encode: list | None = None) -> None:
    """Join the scenes' segments into one video with the transitions from scene_joins. `encode` is what a
    transition is written with (none: ENCODE): the settings of the scenes it joins."""
    n = len(timeline)
    common.save_json(seg_dir / JOIN_RECORD, None)   # until this join succeeds, the next render joins again
    if not any(j["frames"] for j in joins):
        # Hard cuts: concatenate without re-encoding (relative paths, resolved from the list file's folder)
        (seg_dir / "list.txt").write_text(
            "".join(f"file 'seg_{i:02d}.mp4'\n" for i in range(n)), encoding="utf-8")
        common.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", seg_dir / "list.txt", "-c", "copy", out])
        common.save_json(seg_dir / JOIN_RECORD, joins)
        return
    # Every segment was rendered longer by its transition into the next scene, and each transition consumes
    # exactly those frames, so the result is as long as the narration.
    if all(t["frames"] > edge_frames(joins, i)[0] for i, t in enumerate(timeline)):
        try:
            _join_pieces(seg_dir, timeline, joins, out, encode)
            if common.video_frames(out) == sum(t["frames"] for t in timeline):
                common.save_json(seg_dir / JOIN_RECORD, joins)
                return
            common.log("Note: the quick join came out the wrong length; joining again the slow way")
        except RuntimeError as e:
            common.log(f"Note: the quick join failed ({str(e).splitlines()[0][:200]}); joining the slow way")
    common.log(f"Joining {n} scenes with {describe_joins(joins)} (one re-encode of the whole video)")
    _join_chain(seg_dir, timeline, joins, out, encode)
    common.save_json(seg_dir / JOIN_RECORD, joins)


def render_segments(project: Path, timeline: list[dict], assets: list[dict], seg_dir: Path | None = None,
                    size: tuple[int, int] | None = None, zoom: list[int] | None = None,
                    callouts: list | None = None, scenes: list[dict] | None = None, ending: int = 0) -> list[dict]:
    """Render each scene that is missing, has the wrong length, or whose visual was swapped, several at
    a time. Returns how the scenes join (scene_joins), for join_segments. `zoom` sets each scene's zoom direction
    (by default its position). `scenes` are the script's scenes for these visuals (their shots and transitions).
    `ending` is how many frames at the end of the last scene fade to black."""
    seg_dir = seg_dir or project / "segments"
    seg_dir.mkdir(parents=True, exist_ok=True)
    size = tuple(size or (config.W, config.H))
    n = len(assets)
    zoom = zoom or list(range(n))
    settings = [visuals.shot_setting(s) for s in scenes] if scenes else [None] * n
    joins = scene_joins(scenes, n)
    index_path = seg_dir / "render.json"
    index = common.load_json(index_path) if index_path.exists() else {}
    encode = scene_encode(size)
    from . import compose, sized   # (they import this module)
    todo, scaled = [], []
    for i, (tl, asset) in enumerate(zip(timeline, assets)):
        out = seg_dir / f"seg_{i:02d}.mp4"
        xf_in, xf_out = edge_frames(joins, i)
        want = tl["frames"] + xf_out   # the transition into the next scene shows this one's extra frames
        # (a chart or drawing the scene keeps the data of, made when the video was smaller, is drawn at its size:
        # TASK-145; it never is for a Short)
        shots = [trimmed(sized.scene_visual(project, scenes[i] if scenes else None, s, size,
                                            what=f"Scene {i + 1}'s {s.get('source')}" + (f" (shot {k + 1})" if k else "")))
                 for k, s in enumerate(visuals.scene_shots(asset, tl["duration"], settings[i]))]
        sigs = [[Path(s["path"]).name, *_file_sig(Path(s["path"]))] for s in shots]
        key = {"frames": want, "keyframes": fade_cuts(tl["frames"], xf_in, xf_out),
               "asset": sigs[0] if len(sigs) == 1 else sigs, "zoom": zoom[i] % 2, "size": list(size),
               "v": RENDER_VERSION}
        if len(shots) > 1:   # how long each visual is on screen (only scenes with several have this in their key)
            key["split"] = visuals.split_frames(want, shots)
        if ending and i == n - 1:
            key["fade_out"] = min(ending, want)
        callout = (callouts or [None] * n)[i] if common.ffmpeg_has_filter("subtitles") else None
        if callout:   # (only in the key when there is one, so scenes without callouts keep their cache)
            key["callout"] = [callout["text"], callout["start"], callout["end"]]
        have = index.get(out.stem) or {}
        # (and nothing the clip was made with is gone: its on-screen text, its fade to black or its visuals' share
        # are in a key only when the scene has them, so a clip that had one must not pass for a scene without)
        same = (out.exists() and have.get("segment") == _file_sig(out) and all(have.get(k) == v for k, v in key.items())
                and not any(k in have and k not in key for k in KEY_EXTRAS))
        if same and have.get("encode", ENCODE_BEFORE) == encode:   # (kept apart from the key: a record from before has none)
            continue
        if same:
            common.log(f"Scene {i + 1} was made with other encoder settings, re-rendering")
        elif out.exists() and have.get("size") and have["size"] != key["size"]:
            common.log(f"Scene {i + 1} was made at {size_words(have['size'])}, re-rendering at {size_words(size)}")
        elif out.exists() and have.get("asset") and have["asset"] != key["asset"]:
            common.log(f"Scene {i + 1} has a new visual, re-rendering")
        elif out.exists() and have.get("frames") and have["frames"] != want:
            common.log(f"Scene {i + 1} changed length ({have['frames']} -> {want} frames), re-rendering")
        else:
            common.log(f"Rendering scene {i + 1}/{n} ({asset['kind']}, {tl['duration']:.1f}s)")
        todo.append((i, shots[0], want, out, key, shots))   # (a trimmed main clip is rendered from its cut)
        # (a 3D shot rendered when the video was smaller takes Blender's time to make larger, so it is not made
        # again here: the clip is scaled up, and the log says how to render it at the video's size)
        if any(s.get("source") == "scene3d" and (own := sized.visual_size(s)) and own[0] < size[0]
               and own[0] * size[1] == own[1] * size[0] for s in shots):
            scaled.append(i + 1)
    if scaled:
        one = len(scaled) == 1
        common.log(f"Note: the 3D shot{'' if one else 's'} of {_scene_list(scaled)} {'was' if one else 'were'} rendered "
                   f"smaller than the video and {'is' if one else 'are'} scaled up to {size_words(size)}. "
                   f"\"Render 3D shot again\" on a scene's card renders its shot at this size.")
    if todo:
        # (at a size larger than 1080p each scene's encoder gets its share of the processor's threads, and fewer
        # scenes are made at once where their encoders would not fit the computer's memory, as an export's chunks
        # are: compose.export_workers. At 1080p nothing changes.)
        workers = compose.export_workers(size, len(todo))
        written = compose.encode_args(compose.encoder_threads(size, workers), encode[1:])
        if workers > 1:
            common.log(f"Rendering {len(todo)} scene(s), {workers} at a time")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {}
            for i, asset, want, out, key, shots in todo:
                overlay = None
                if key.get("callout"):
                    text, start, end = key["callout"]
                    overlay = write_callout_ass({"text": text, "start": start, "end": end},
                                                seg_dir / f"callout_{i:02d}.ass", size).name
                futures[pool.submit(render_scene, asset, want, out, zoom[i], size, key["keyframes"],
                                    shots, overlay, key.get("split"), key.get("fade_out", 0), written)] = (i, out, key)
            try:
                for done, future in enumerate(as_completed(futures), start=1):
                    future.result()
                    i, out, key = futures[future]
                    index[out.stem] = dict(key, segment=_file_sig(out), encode=encode)
                    common.save_json(index_path, index)   # saved after each scene so a crash loses nothing
                    if len(todo) > 1:
                        common.log(f"  {done}/{len(todo)} scenes rendered")
            except BaseException:
                for future in futures:
                    future.cancel()
                raise
    for extra in seg_dir.glob("seg_*.mp4"):   # left over from scenes that were deleted
        m = re.fullmatch(r"seg_(\d+)\.mp4", extra.name)
        if m and int(m.group(1)) >= n:
            extra.unlink()
            index.pop(extra.stem, None)
            common.save_json(index_path, index)
    return joins


def join_needed(seg_dir: Path, timeline: list[dict], video_only: Path, joins: list[dict]) -> bool:
    """Skip the join when no segment and no transition changed since the last one."""
    if not video_only.exists() or common.video_frames(video_only) != sum(t["frames"] for t in timeline):
        return True
    record = seg_dir / JOIN_RECORD
    if record.exists():
        if common.load_json(record) != joins:
            return True
    elif any(j["effect"] not in ("fade", "cut") for j in joins):   # joined before transitions could vary
        return True
    joined = video_only.stat().st_mtime
    return any((seg_dir / f"seg_{i:02d}.mp4").stat().st_mtime > joined for i in range(len(timeline)))


def concat_narration(project: Path, n: int, out: Path, name: str = "list.txt") -> Path:
    audio_dir = project / "audio"
    (audio_dir / name).write_text("".join(f"file 'scene_{i:02d}.wav'\n" for i in range(n)), encoding="utf-8")
    common.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", audio_dir / name, "-c", "copy", out])
    return out


_LOUDNESS: dict = {}


def integrated_loudness(path: Path) -> float | None:
    """Integrated loudness of an audio file in LUFS (None if silent or unreadable), measured once per file version."""
    st = path.stat()
    key = (str(path), st.st_size, st.st_mtime)
    if key not in _LOUDNESS:
        result = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn",
                                 "-af", "loudnorm=print_format=json", "-f", "null", "-"],
                                capture_output=True, text=True)
        err = result.stderr
        try:
            value = float(json.loads(err[err.rindex("{"):err.rindex("}") + 1])["input_i"])
        except (ValueError, KeyError):
            value = None
        _LOUDNESS[key] = value if value is not None and value > -70 else None
    return _LOUDNESS[key]


def voice_filters(tone: str | None = None) -> list[str]:
    chain = config.VOICE_TONES.get(tone or config.VOICE_TONE, config.VOICE_TONES["soft"])
    return [f for f in chain if common.ffmpeg_has_filter(f.split("=", 1)[0])]


# ----------------------------------------------------------------------------
# Music: MUSIC_PATH is one track for every video, or a folder of tracks (each video then gets the
# track used least so far, and keeps it). A video can also choose its own track in the web UI.
# ----------------------------------------------------------------------------
MUSIC_EXTS = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac")


def music_library() -> Path:
    """The folder of tracks: MUSIC_PATH if it is a folder, the folder of the MUSIC_PATH track, or music/."""
    if config.MUSIC_PATH and config.MUSIC_PATH.is_dir():
        return config.MUSIC_PATH
    if config.MUSIC_PATH and config.MUSIC_PATH.is_file():
        return config.MUSIC_PATH.parent
    return config.SCRIPT_DIR / "music"


def music_tracks() -> list[Path]:
    lib = music_library()
    if not lib.is_dir():
        return []
    return sorted((f for f in lib.iterdir() if f.is_file() and f.suffix.lower() in MUSIC_EXTS
                   and not f.name.startswith(".")), key=lambda f: f.name.lower())


def describe_default_music() -> str:
    if config.MUSIC_PATH and config.MUSIC_PATH.is_dir():
        return f"a different track for each video from {config.MUSIC_PATH.name}/"
    if config.MUSIC_PATH and config.MUSIC_PATH.is_file():
        return config.MUSIC_PATH.name
    return "no music"


def project_music(project: Path, save: bool = True) -> Path | None:
    """The track for this video. save=False only predicts an automatic pick without recording it."""
    project = Path(project)
    meta = common.load_meta(project)
    choice = meta.get("music")
    rotating = bool(config.MUSIC_PATH and config.MUSIC_PATH.is_dir())
    if choice == "none":
        return None
    if choice and (rotating or not meta.get("music_auto")):   # automatic picks only count while rotating
        track = music_library() / choice
        if track.is_file():
            return track
        if save:
            common.log(f"Note: this video's music track {choice} is no longer in {music_library()}; using the default")
    channel_music = channels.get_channel(meta.get("channel")).get("music")   # a channel can set its own track (or none)
    if channel_music == "none":
        return None
    if channel_music and (music_library() / channel_music).is_file():
        return music_library() / channel_music
    if config.MUSIC_PATH and config.MUSIC_PATH.is_file():
        return config.MUSIC_PATH
    if not rotating:
        return None
    tracks = music_tracks()
    if not tracks:
        return None
    used: dict[str, int] = {}
    if config.PROJECTS_DIR.is_dir():
        for d in config.PROJECTS_DIR.iterdir():
            other = common.load_meta(d).get("music") if d.is_dir() and d.resolve() != project.resolve() else None
            if other:
                used[other] = used.get(other, 0) + 1
    # The least-used track; ties are broken by a hash of the video's name so the pick is stable
    track = min(tracks, key=lambda t: (used.get(t.name, 0),
                                       hashlib.sha1(f"{project.name}/{t.name}".encode()).hexdigest()))
    if save:
        meta.update(music=track.name, music_auto=True)
        common.save_meta(project, meta)
        common.log(f"Music for this video: {track.name} (picked automatically; change it on the Video tab)")
    return track


def music_gain_db(music: Path | None) -> float | None:
    """Gain that puts the music MUSIC_VOLUME below the narration, whatever loudness the track was mastered at."""
    if not (music and Path(music).is_file()):
        return None
    lufs = integrated_loudness(Path(music))
    if lufs is None:
        common.log(f"Note: {Path(music).name} seems silent or unreadable, so the music is left out")
        return None
    return config.VOICE_LUFS + 20 * math.log10(config.MUSIC_VOLUME) - lufs


AUDIO_FORMAT = "aresample=48000,aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"


def audio_filter(voice_in: str, music_in: str | None = None, gain_db: float | None = None, tone: str | None = None,
                 bed: str | None = None, fade: tuple[float, float] | None = None) -> str:
    """Filter graph: narration (tone-shaped, normalised to VOICE_LUFS) + optional music bed, output label [a].
    The music is one input at `gain_db`, or `bed`: a ready graph (music_bed) whose last output is unlabelled.
    `fade` (start, seconds) fades the whole mix out (the video's ending)."""
    fmt = AUDIO_FORMAT
    voice = ",".join([*voice_filters(tone), f"loudnorm=I={config.VOICE_LUFS:g}:TP=-1.5:LRA=11", fmt])
    tail = f",afade=t=out:st={fade[0]:.3f}:d={fade[1]:.3f}" if fade else ""
    if bed is None and (music_in is None or gain_db is None):
        return f"[{voice_in}]{voice}{tail}[a]"
    music = bed or f"[{music_in}]{fmt},volume={gain_db:.2f}dB"
    duck = config.MUSIC_DUCKING and common.ffmpeg_has_filter("sidechaincompress")
    if duck:   # the music dips by about 6 dB while the narrator speaks and comes back up in pauses
        graph = [f"[{voice_in}]{voice},asplit=2[v][sc]", f"{music}[m0]",
                 "[m0][sc]sidechaincompress=threshold=0.05:ratio=3:attack=50:release=600[m]"]
    else:
        graph = [f"[{voice_in}]{voice}[v]", f"{music}[m]"]
    limiter = "alimiter=limit=0.89" + (":level=false" if common.ffmpeg_filter_has_option("alimiter", "level") else "")
    graph.append(f"[v][m]amix=inputs=2:duration=first:dropout_transition=0,volume=2,{limiter}{tail}[a]")
    return ";".join(graph)


def describe_music(music: Path | None) -> str:
    if not (music and Path(music).is_file()):
        return "no music"
    duck = ", ducked under speech" if config.MUSIC_DUCKING else ""
    return f"music {Path(music).name} {-20 * math.log10(config.MUSIC_VOLUME):.0f} dB below the voice{duck}"


# ----------------------------------------------------------------------------
# Music cues: a scene can change the music from that scene on (script.json "music": a track in the music library,
# or "none" for silence). The video's own track (project_music) plays until the first cue, and each track keeps
# playing over the following scenes until another cue changes it.
# ----------------------------------------------------------------------------
MUSIC_FADE = 2.0   # seconds over which the music changes at a cue, centred on the cue


def music_cue(scene: dict | None) -> str | None:
    """A scene's music cue: a track name, "none" (silence), or "music" (the video's own track again); None when
    the music carries on."""
    value = (scene or {}).get("music")
    return value if isinstance(value, str) and value else None


def music_sections(script: dict, timeline: list[dict], base: Path | None, scenes: list[int] | None = None,
                   warn: bool = False) -> list[dict]:
    """The music under these scenes (all by default) as runs of one track: {"track": Path or None for silence,
    "seconds", "first": the run's first scene}. `base` is the video's own track; cues on earlier scenes count too,
    so a Short that starts mid-video hears what plays there. A cue for a track no longer in the library changes
    nothing (with warn=True, it is logged)."""
    lib = {t.name: t for t in music_tracks()}
    order = list(range(len(script["scenes"]))) if scenes is None else list(scenes)

    def after(k: int, current: Path | None) -> Path | None:
        cue = music_cue(script["scenes"][k])
        if cue == "none":
            return None
        if cue == "music":
            return base
        if cue and cue not in lib and warn:
            common.log(f"Note: scene {k + 1}'s music {cue} is no longer in {music_library()}; the music carries on")
        return lib.get(cue, current) if cue else current

    current, sections = base, []
    for k in range(order[0] if order else 0):
        current = after(k, current)
    for k in order:
        current = after(k, current)
        if sections and sections[-1]["track"] == current:
            sections[-1]["seconds"] += timeline[k]["duration"]
        else:
            sections.append({"track": current, "seconds": timeline[k]["duration"], "first": k})
    return sections


def music_bed(sections: list[dict], first_input: int) -> tuple[list, str | None]:
    """FFmpeg inputs (numbered from first_input) and a filter graph for music that changes between sections
    (music_sections): each track looped at its own level (music_gain_db), silence where there is none, and a
    cross-fade of MUSIC_FADE seconds (less for very short sections) centred on each change. The graph's last
    output is unlabelled; it lasts a second longer than the sections. ([], None) when no section has music."""
    gains = [music_gain_db(s["track"]) if s["track"] else None for s in sections]
    if all(g is None for g in gains):
        return [], None
    n = len(sections)
    fade = min([MUSIC_FADE] + [s["seconds"] for s in sections]) if n > 1 else 0
    inputs, chains = [], []
    for k, (s, gain) in enumerate(zip(sections, gains)):
        # Each section overlaps its neighbours by half a fade on each side
        length = s["seconds"] + (fade / 2 if k > 0 else 0) + (fade / 2 if k < n - 1 else 1)
        if gain is None:   # silence (or a track that cannot be read)
            chains.append(f"anullsrc=r=48000:cl=stereo,{AUDIO_FORMAT},atrim=duration={length:.3f}[c{k}]")
        else:
            index = first_input + len(inputs) // 4   # (each track adds 4 arguments)
            inputs += ["-stream_loop", "-1", "-i", Path(s["track"]).resolve()]
            chains.append(f"[{index}:a]{AUDIO_FORMAT},volume={gain:.2f}dB,"
                          f"atrim=duration={length:.3f},asetpts=PTS-STARTPTS[c{k}]")
    prev = "[c0]"
    for k in range(1, n):
        label = "" if k == n - 1 else f"[d{k}]"
        chains.append(f"{prev}[c{k}]acrossfade=d={fade:.3f}:c1=tri:c2=tri{label}")
        prev = label
    if n == 1:
        chains[0] = chains[0][:-len("[c0]")]
    return inputs, ";".join(chains)


def describe_sections(sections: list[dict]) -> str:
    names = " then ".join(Path(s["track"]).name if s["track"] else "silence" for s in sections)
    duck = ", ducked under speech" if config.MUSIC_DUCKING else ""
    return f"music cues: {names}, {-20 * math.log10(config.MUSIC_VOLUME):.0f} dB below the voice{duck}"


def music_mix(music: Path | None, sections: list[dict] | None, first_input: int) -> tuple[list, dict, str]:
    """The music for a mix: FFmpeg inputs (numbered from first_input), audio_filter's music arguments, and a
    description for the log. `sections` (music_sections) replace `music` when cues change the music."""
    if sections and len(sections) > 1:
        inputs, bed = music_bed(sections, first_input)
        return inputs, {"bed": bed}, describe_sections(sections) if bed else "no music"
    if sections:
        music = sections[0]["track"]
    music = Path(music).resolve() if music else None
    gain = music_gain_db(music)
    if gain is None:
        return [], {}, "no music"
    return ["-stream_loop", "-1", "-i", music], {"music_in": f"{first_input}:a", "gain_db": gain}, describe_music(music)


def mix_final(video_only: Path, narration: Path, final: Path, music: Path | None = None,
              subtitles: str | None = None, sections: list[dict] | None = None,
              fade: tuple[float, float] | None = None) -> None:
    """Final mix: narration (+ optional music bed), loudness-normalised for YouTube. The video is copied as is,
    unless `subtitles` names an .ass file (relative to the output's folder) to burn in, which re-encodes it.
    `sections` (music_sections) replace `music` when cues change the music during the video. `fade` (start,
    seconds) fades the sound out at the end."""
    # Absolute paths: FFmpeg runs in the output's folder so the subtitles filter needs no path escaping
    video_only, narration, final = Path(video_only).resolve(), Path(narration).resolve(), Path(final).resolve()
    extra, music_args, about = music_mix(music, sections, 2)
    inputs = ["-i", video_only, "-i", narration, *extra]
    fc = audio_filter("1:a", fade=fade, **music_args)
    common.log(f"Mixing {'the Short' if subtitles else 'final video'} (voice tone: {config.VOICE_TONE}, {about})")
    if subtitles:   # (the audio graph uses the labels [v] and [m] itself)
        video = ["-filter_complex", f"[0:v]subtitles={subtitles}[burned];{fc}", "-map", "[burned]", *config.ENCODE]
    else:
        video = ["-filter_complex", fc, "-map", "0:v", "-c:v", "copy"]
    common.run(["ffmpeg", "-y", *inputs, *video, "-map", "[a]", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
         "-movflags", "+faststart", "-shortest", final], cwd=Path(final).parent)


def preview_mix(project: Path, out: Path, seconds: float = 45, tone: str | None = None,
                music: bool = True) -> Path:
    """A short MP3 of the narration with the current tone and music settings, for tuning the sound quickly."""
    wavs = []
    for i in range(10_000):
        if not voice.audio_files(project, i)["wav"].exists():
            break
        wavs.append(i)
    if not wavs:
        raise RuntimeError("This project has no voiceover yet, so there is nothing to preview")
    narration = concat_narration(project, len(wavs), project / "audio" / "preview_narration.wav", "preview_list.txt")
    track = project_music(project) if music else None
    sections = None
    if music and (project / "script.json").exists() and (project / "timeline.json").exists():
        script, timeline = common.load_json(project / "script.json"), common.load_json(project / "timeline.json")
        if len(script["scenes"]) == len(timeline) == len(wavs):   # (the music cues line up with the narration)
            sections = music_sections(script, timeline, track)
    extra, music_args, _ = music_mix(track, sections, 1)
    inputs = ["-i", narration, *extra]
    fc = audio_filter("0:a", tone=tone, **music_args)
    common.run(["ffmpeg", "-y", *inputs, "-filter_complex", fc, "-map", "[a]", "-t", f"{seconds:g}",
         "-c:a", "libmp3lame", "-b:a", "192k", out])
    narration.unlink(missing_ok=True)
    return out


ENDING_FADE = 2.0   # seconds over which the picture and sound fade out at the end of the video (at most the ending)


def ending_fade() -> float:
    """Seconds the video's picture and sound fade out over at its end: the last ENDING_FADE of the ending
    (END_PAUSE), or 0 when there is no ending."""
    return min(ENDING_FADE, config.END_PAUSE) if config.END_PAUSE > 0 else 0.0


def assemble(project: Path, timeline: list[dict], assets: list[dict], script: dict | None = None) -> Path:
    n = len(assets)
    callouts = scene_callouts(project, script, timeline) if script else None
    fade = ending_fade()
    joins = render_segments(project, timeline, assets, callouts=callouts, scenes=script["scenes"] if script else None,
                            ending=round(fade * config.FPS))
    video_only = project / "video_only.mp4"
    if join_needed(project / "segments", timeline, video_only, joins):
        join_segments(project / "segments", timeline, joins, video_only, size_encode())
    narration = concat_narration(project, n, project / "narration.wav")
    final = project / "final.mp4"
    music = project_music(project)
    total = sum(t["frames"] for t in timeline) / config.FPS
    mix_final(video_only, narration, final, music,
              sections=music_sections(script, timeline, music, warn=True) if script else None,
              fade=(max(total - fade, 0), fade) if fade else None)
    if script:
        save_render_record(project, "video", video_inputs(project, script))
    common.log(f"Video ready: {final} ({common.media_duration(final) / 60:.1f} min)")
    return final


# ----------------------------------------------------------------------------
# render.json: what the video and thumbnail were made from, so a later change can be named
# ("Narration changed (scene 2)", "Music track changed") instead of just marking the video old.
# ----------------------------------------------------------------------------
RENDER_RECORD = "render.json"


def _digest(value) -> str:
    return hashlib.sha1(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


def _version(path: Path | None) -> list[int] | None:
    try:
        return _file_sig(Path(path)) if path else None
    except OSError:
        return None


def video_inputs(project: Path, script: dict) -> dict:
    """Everything the final video depends on, per scene and overall."""
    manifest = common.load_manifest(project)
    scenes = []
    for i, scene in enumerate(script["scenes"]):
        a = manifest[i] if i < len(manifest) and manifest[i] else {}
        callout = scene.get("callout") or {}
        scenes.append({
            "narration": _digest(scene["narration"].strip()),
            "audio": None if voice.silent_seconds(scene) is not None else _version(voice.audio_files(project, i)["mp3"]),
            "silent": voice.silent_seconds(scene),   # (a silent scene's length; None when narrated)
            "visual": [a.get("id"), _version(a.get("path")), [s and s.get("id") for s in a.get("shots") or []]],
            "callout": _digest([callout["text"], callout.get("anchor")]) if callout.get("text") else None,
            "shots": visuals.shot_setting(scene),
            "trim": [[v.get("start"), v.get("end")] if v else None for v in [a, *(a.get("shots") or [])]]
                    if any(v and (v.get("start") or v.get("end")) for v in [a, *(a.get("shots") or [])]) else None,
            "transition": transition_setting(scene) if i > 0 else None,   # (nothing comes before the first scene)
            "music": cue if (cue := music_cue(scene)) in (None, "none", "music") else [cue, _version(music_library() / cue)],
            # (a pause of its own after the narration; left out when it has none, as in renders from before)
            **({"pause": own} if (own := voice.own_pause(scene)) is not None and voice.silent_seconds(scene) is None else {}),
        })
    music = project_music(project, save=False)
    return {"scenes": scenes, "settings": {
        "crossfade": config.CROSSFADE, "transition": config.TRANSITION,
        "scene_pause": config.SCENE_PAUSE, "end_pause": config.END_PAUSE,
        "voice_tone": config.VOICE_TONE, "music": [music.name, _version(music)] if music else None,
        "music_volume": config.MUSIC_VOLUME, "music_ducking": config.MUSIC_DUCKING, "callouts": config.CALLOUTS,
        "shot_seconds": config.SHOT_SECONDS, "automatic_visuals": AUTOMATIC_VISUALS, "renderer": RENDER_VERSION,
        "encode": scene_encode(), "size": [config.W, config.H]}}


def thumbnail_scene(script: dict, assets: list) -> int:
    """The scene the thumbnail is taken from: the one chosen in the web UI, else the first still image."""
    idx = script.get("thumbnail_scene")
    if isinstance(idx, int) and 0 <= idx < len(assets):
        return idx
    return next((i for i, a in enumerate(assets) if a and a.get("kind") == "image"), 0)


def thumbnail_inputs(project: Path, script: dict) -> dict:
    manifest = common.load_manifest(project)[:len(script["scenes"])]
    idx = thumbnail_scene(script, manifest)
    a = manifest[idx] if idx < len(manifest) and manifest[idx] else {}
    return {"text": _digest(script.get("thumbnail_text") or script["title"]), "scene": idx,
            "visual": [a.get("id"), _version(a.get("path"))], "font": config.THUMB_FONT}


def load_render_record(project: Path) -> dict:
    path = Path(project) / RENDER_RECORD
    try:
        data = common.load_json(path) if path.exists() else {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def save_render_record(project: Path, key: str, inputs: dict) -> None:
    common.save_json(Path(project) / RENDER_RECORD, dict(load_render_record(project), **{key: inputs}))


def _scene_list(numbers: list[int]) -> str:
    shown = ", ".join(str(k) for k in numbers[:6]) + (f" and {len(numbers) - 6} more" if len(numbers) > 6 else "")
    return f"scene{'s' if len(numbers) > 1 else ''} {shown}"


SETTING_CHANGES = {"crossfade": "Transition length changed", "transition": "Default transition changed",
                   "scene_pause": "Pause after each scene changed", "end_pause": "Ending changed",
                   "voice_tone": "Voice tone changed",
                   "music": "Music track changed", "music_volume": "Music level changed",
                   "music_ducking": "Music ducking changed",
                   "shot_seconds": "Longest time a picture stays on screen changed",
                   "automatic_visuals": "Automatic now gives each scene as many visuals as fill it, without looping clips",
                   "renderer": "MyVideoGen's renderer was updated",
                   "encode": "The video encoder's settings changed"}
# What a setting recorded before it existed was in effect, so older renders are not flagged for it
SETTINGS_BEFORE = {"transition": "fade", "automatic_visuals": 1, "scene_pause": 0.35, "end_pause": 0,
                   "encode": ENCODE_BEFORE, "size": [1920, 1080]}


def size_words(size) -> str:
    """A size as the creator reads it: 2560×1440."""
    return f"{int(size[0])}×{int(size[1])}"


def video_changes(old: dict, new: dict) -> list[str]:
    """Why a video rendered from `old` inputs no longer matches `new` ones (empty when it still does)."""
    reasons = []
    o, n = old.get("scenes") or [], new["scenes"]
    if len(o) != len(n):
        reasons.append(f"Scenes were added or removed ({len(o)} then, {len(n)} now)")
    elif [s["narration"] for s in o] != [s["narration"] for s in n] \
            and sorted(s["narration"] for s in o) == sorted(s["narration"] for s in n):
        reasons.append("Scenes were reordered")
    else:
        for part, label in (("narration", "Narration changed"), ("visual", "Visuals changed"),
                            ("callout", "On-screen text changed"), ("transition", "Transition changed"),
                            ("music", "Music cue changed"), ("silent", "Silent scene changed"),
                            ("pause", "Pause after the narration changed")):
            keys = {"narration": ("narration", "audio"), "visual": ("visual", "shots", "trim")}.get(part, (part,))
            changed = [i + 1 for i, (a, b) in enumerate(zip(o, n)) if any(a.get(k) != b.get(k) for k in keys)]
            if changed:
                reasons.append(f"{label} ({_scene_list(changed)})")
    os_, ns = old.get("settings") or {}, new["settings"]
    if os_.get("callouts") != ns["callouts"]:
        reasons.append(f"On-screen text was switched {'on' if ns['callouts'] else 'off'}")
    reasons += [label for key, label in SETTING_CHANGES.items()
                if os_.get(key, SETTINGS_BEFORE.get(key)) != ns.get(key, SETTINGS_BEFORE.get(key))]
    was, now = (list(s.get("size") or SETTINGS_BEFORE["size"]) for s in (os_, ns))
    if was != now:   # (TASK-145: Settings → Video, Output size)
        reasons.append(f"Output size changed (made at {size_words(was)}, now {size_words(now)})")
    return reasons


def thumbnail_changes(old: dict, new: dict) -> list[str]:
    labels = {"text": "Thumbnail text changed", "scene": "Background scene changed",
              "visual": "Background scene's visual changed", "font": "Thumbnail font changed"}
    return [label for key, label in labels.items() if old.get(key) != new[key]
            and not (key == "visual" and old.get("scene") != new["scene"])]


# ----------------------------------------------------------------------------
# Step 5: captions + thumbnail
# ----------------------------------------------------------------------------
def srt_time(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def word_timings(align: dict) -> list[tuple[str, float, float]]:
    """(word, start, end) built from ElevenLabs per-character timing."""
    words, current, start, end = [], [], None, 0.0
    for ch, s, e in zip(align["characters"], align["start"], align["end"]):
        if ch.isspace():
            if current:
                words.append(("".join(current), start, end))
                current, start = [], None
            continue
        if start is None:
            start = s
        current.append(ch)
        end = e
    if current:
        words.append(("".join(current), start, end))
    return words


def estimated_timings(text: str, speech: float) -> list[tuple[str, float, float]]:
    """Fallback when no timing was saved: spread the words over the speech by character count."""
    words = text.split()
    total = sum(len(w) for w in words) or 1
    out, t = [], 0.0
    for w in words:
        d = speech * len(w) / total
        out.append((w, t, t + d))
        t += d
    return out


def scene_words(project: Path, i: int, scene: dict, tl: dict, estimate: bool = False) -> list[tuple[str, float, float]]:
    """(word, start, end) for one scene, from the saved ElevenLabs timing or estimated (always for translations).
    A silent scene has none (even if a clip from when it was narrated is still in audio/)."""
    if voice.silent_seconds(scene) is not None:
        return []
    align_path = project / "audio" / f"scene_{i:02d}.json"
    words = None
    if align_path.exists() and not estimate:
        try:
            words = word_timings(common.load_json(align_path))
        except (ValueError, KeyError, TypeError):
            words = None
    return words or estimated_timings(common.without_pauses(scene["narration"]).strip(), tl["speech"])


def build_cues(project: Path, script: dict, timeline: list[dict], scenes: list[int] | None = None,
               max_words: int = config.MAX_CUE_WORDS, max_chars: int = config.MAX_CUE_CHARS,
               estimate: bool = False) -> list[tuple[float, float, str]]:
    """Caption cues for the given scenes (all by default), timed from the start of the first one."""
    cues, offset = [], 0.0
    for i in scenes if scenes is not None else range(len(script["scenes"])):
        tl = timeline[i]
        group: list[tuple[str, float, float]] = []
        for w, s, e in scene_words(project, i, script["scenes"][i], tl, estimate):
            if group and (len(group) >= max_words or sum(len(g[0]) for g in group) + len(group) + len(w) > max_chars):
                cues.append((offset + group[0][1], offset + group[-1][2] + 0.15, " ".join(g[0] for g in group)))
                group = []
            group.append((w, s, e))
        if group:
            cues.append((offset + group[0][1], offset + group[-1][2] + 0.15, " ".join(g[0] for g in group)))
        offset += tl["duration"]
    # A cue must not run into the next one
    for k in range(len(cues) - 1):
        start, end, text = cues[k]
        cues[k] = (start, max(min(end, cues[k + 1][0]), start + 0.3), text)
    return cues


def write_srt(project: Path, script: dict, timeline: list[dict], path: Path | None = None,
              estimate: bool = False) -> Path:
    entries = [f"{n}\n{srt_time(s)} --> {srt_time(e)}\n{text}\n"
               for n, (s, e, text) in enumerate(build_cues(project, script, timeline, estimate=estimate), start=1)]
    path = path or project / "captions.srt"
    path.write_text("\n".join(entries), encoding="utf-8")
    return path


def write_translated_captions(project: Path, script: dict, timeline: list[dict], language: str) -> Path:
    """captions_<language>.srt: each scene's translation spread over the time its narration is spoken."""
    tr = writer.translate_script(project, script, language)
    return write_srt(project, writer.translated_script(script, tr), timeline, project / f"captions_{language}.srt",
                     estimate=True)


def callout_timing(project: Path, i: int, scene: dict, tl: dict) -> tuple[float, float] | None:
    """When scene i's callout shows, in seconds from the scene's start: from its anchor word for about 3 s."""
    callout = scene.get("callout") or {}
    if not callout.get("text"):
        return None
    words = scene_words(project, i, scene, tl)
    norm = lambda w: re.sub(r"[^\w]", "", w.lower())
    anchor = norm(callout.get("anchor") or "")
    start = next((s for w, s, e in words if anchor and anchor in norm(w)), None)
    if start is None:
        start = 0.25 * tl.get("speech", tl["duration"])
    end = min(start + 3.2, tl["duration"] - 0.15)
    if end - start < 1.0:
        start = max(0.0, end - 1.0)
    return round(start, 2), round(end, 2)


def scene_callouts(project: Path, script: dict, timeline: list[dict]) -> list[dict | None]:
    """Per scene: {"text", "start", "end"} for its callout, or None (all None when CALLOUTS is off)."""
    out = []
    for i, (scene, tl) in enumerate(zip(script["scenes"], timeline)):
        timing = callout_timing(project, i, scene, tl) if config.CALLOUTS else None
        out.append({"text": scene["callout"]["text"], "start": timing[0], "end": timing[1]} if timing else None)
    return out


def write_callout_ass(callout: dict, out: Path, size: tuple[int, int]) -> Path:
    """A one-line subtitle file that pops the callout up with a short fade and scale-in. Its letters, its box and
    its margins are given for a frame of 1080 pixels on its shorter side, and the file says the frame is that
    (PlayResX, PlayResY), so they keep their share of a frame of any size (TASK-145): the renderer scales them."""
    w, h = size
    vertical = h > w
    k = min(w, h) / 1080
    w, h = (w, h) if k == 1 else (round(w / k), round(h / k))
    # BorderStyle 3 draws a box in the outline colour behind the text: near-black, slightly see-through
    style = ("Style: Callout,DejaVu Sans,{fs},&H00FFFFFF,&H00FFFFFF,&H40141414,&H64000000,-1,0,0,0,100,100,0,0,3,"
             "18,0,{align},{ml},{mr},{mv},1").format(fs=84 if vertical else 76, align=8 if vertical else 7,
                                                     ml=80 if vertical else 110, mr=80 if vertical else 110,
                                                     mv=760 if vertical else 96)
    lines = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 0",
             "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
             "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
             "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
             "MarginL, MarginR, MarginV, Encoding", style, "", "[Events]",
             "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
             f"Dialogue: 0,{ass_time(callout['start'])},{ass_time(callout['end'])},Callout,,0,0,0,,"
             f"{{\\fad(250,300)\\fscx85\\fscy85\\t(0,250,\\fscx100\\fscy100)}}{ass_text(callout['text'])}"]
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def load_font(size: int):
    from PIL import ImageFont
    candidates = [config.THUMB_FONT,
                  str(config.SCRIPT_DIR / "webui" / "fonts" / "Geist-Bold.ttf"),   # bundled for the Editor (OFL)
                  "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                  "C:/Windows/Fonts/arialbd.ttf",
                  "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
                  "/Library/Fonts/Arial Bold.ttf"]
    for path in candidates:
        if path and Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size=size)


def thumbnail_words(img, text: str):
    """A thumbnail's words on its picture, as every thumbnail of the app carries them (a scripted video's, and an
    Editor export's since TASK-149): a dark fade under them so they stay readable on any picture (from the left on
    a wide one, from the bottom on a tall one), then the words in yellow capitals with a black outline, three lines
    at most. The picture comes at its final size, 1280 px on its longer side; a new picture is returned."""
    from PIL import Image, ImageDraw
    wide = img.width >= img.height
    mask = Image.new("L", img.size, 0)
    md = ImageDraw.Draw(mask)
    if wide:
        for x in range(img.width):
            md.line([(x, 0), (x, img.height)], fill=int(210 * max(0.0, 1 - x / 850)))
    else:
        for y in range(img.height):
            md.line([(0, y), (img.width, y)], fill=int(210 * max(0.0, 1 - (img.height - y) / 850)))
    img = Image.composite(Image.new("RGB", img.size, "black"), img, mask)

    draw = ImageDraw.Draw(img)
    size, step, width = (104, 118, 12) if wide else (88, 100, 11)
    font = load_font(size)
    lines = textwrap.wrap(text.upper(), width=width)[:3]
    room = img.width - 120
    widest = max((draw.textlength(line, font=font) for line in lines), default=0)
    if not wide and widest > room:   # (a tall picture is narrow: wide letters get a smaller size, so no line is cut)
        size = max(40, int(size * room / widest))
        font, step = load_font(size), round(size * 1.14)
    y = (img.height - len(lines) * step) // 2 if wide else img.height - 150 - len(lines) * step
    for line in lines:
        draw.text((60, y), line, font=font, fill=(255, 214, 0), stroke_width=6, stroke_fill="black")
        y += step
    return img


def make_thumbnail(project: Path, script: dict, timeline: list[dict], assets: list[dict]) -> Path:
    from PIL import Image
    idx = thumbnail_scene(script, assets)
    frame = project / "thumb_frame.jpg"
    common.run(["ffmpeg", "-y", "-ss", f"{timeline[idx]['duration'] / 2:.2f}",
         "-i", project / "segments" / f"seg_{idx:02d}.mp4", "-frames:v", "1", "-q:v", "2", frame])

    img = thumbnail_words(Image.open(frame).convert("RGB").resize((1280, 720)), script.get("thumbnail_text") or script["title"])
    path = project / "thumbnail.jpg"
    img.save(path, "JPEG", quality=90)
    save_render_record(project, "thumbnail", thumbnail_inputs(project, script))
    return path


# ----------------------------------------------------------------------------
# Shorts: a vertical cut of a run of scenes with large burned-in captions. It reuses the narration
# and visuals, so it costs nothing extra.
# ----------------------------------------------------------------------------
SHORT_W, SHORT_H = 1080, 1920
SHORT_TARGET_SECONDS = 58    # the default Short: the opening scenes, up to about a minute
SHORT_MAX_SECONDS = 180      # YouTube's limit for a Short
SHORT_CUE_WORDS, SHORT_CUE_CHARS = 3, 18


def short_settings(project: Path, script: dict, timeline: list[dict]) -> dict:
    """The Short's scenes (a continuous range) and title: chosen in the web UI, or the opening scenes."""
    timeline = voice.without_ending(timeline)   # (a Short does not hold for the video's ending)
    n = len(script["scenes"])
    saved = common.load_meta(project).get("short") or {}
    first = saved.get("first")
    first = first if isinstance(first, int) and 0 <= first < n else 0
    last = saved.get("last")
    if isinstance(last, int) and last >= first:
        last = min(last, n - 1)
    else:
        last, total = first, timeline[first]["duration"]
        for k in range(first + 1, n):
            if total + timeline[k]["duration"] > SHORT_TARGET_SECONDS:
                break
            total += timeline[k]["duration"]
            last = k
    title = " ".join(str(saved.get("title") or script.get("title") or "").split())
    seconds = round(sum(timeline[k]["duration"] for k in range(first, last + 1)), 2)
    return {"first": first, "last": last, "title": title, "seconds": seconds}


def ass_time(t: float) -> str:
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360_000)
    m, cs = divmod(cs, 6_000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def ass_text(s: str) -> str:
    return re.sub(r"[{}\\]", "", s).replace("\n", " ")


def write_short_captions(project: Path, script: dict, timeline: list[dict], scenes: list[int], title: str,
                         out: Path) -> Path:
    """Subtitles for the Short: the title near the top for the whole Short, and 1-3 word captions below the middle."""
    total = sum(timeline[i]["duration"] for i in scenes)
    font = "DejaVu Sans"   # libass falls back to another bold sans font if this one is missing
    style = ("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
             "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
             "MarginL, MarginR, MarginV, Encoding")
    lines = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {SHORT_W}", f"PlayResY: {SHORT_H}", "WrapStyle: 0",
             "ScaledBorderAndShadow: yes", "", "[V4+ Styles]", style,
             f"Style: Caption,{font},84,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,7,3,2,90,90,640,1",
             f"Style: Title,{font},66,&H0000D6FF,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,6,3,8,80,80,260,1",
             "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    if title:
        lines.append(f"Dialogue: 0,{ass_time(0)},{ass_time(total)},Title,,0,0,0,,{ass_text(title)}")
    for start, end, text in build_cues(project, script, timeline, scenes, SHORT_CUE_WORDS, SHORT_CUE_CHARS):
        lines.append(f"Dialogue: 1,{ass_time(start)},{ass_time(end)},Caption,,0,0,0,,{ass_text(text)}")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def make_short(project: Path, script: dict, timeline: list[dict], assets: list[dict]) -> Path:
    timeline = voice.without_ending(timeline)   # it ends with a normal pause, without the video's ending
    s = short_settings(project, script, timeline)
    if s["seconds"] > SHORT_MAX_SECONDS:
        raise RuntimeError(f"The Short would be {s['seconds']:.0f} s long; YouTube allows at most "
                           f"{SHORT_MAX_SECONDS} s. Pick fewer scenes.")
    scenes = list(range(s["first"], s["last"] + 1))
    d = project / "short"
    d.mkdir(exist_ok=True)
    common.log(f"Making the Short: scenes {s['first'] + 1} to {s['last'] + 1} ({s['seconds']:.0f} s)")
    sub_tl = [timeline[i] for i in scenes]
    seg_dir = d / "segments"
    all_callouts = scene_callouts(project, script, timeline)
    joins = render_segments(project, sub_tl, [assets[i] for i in scenes], seg_dir=seg_dir,
                            size=(SHORT_W, SHORT_H), zoom=scenes, callouts=[all_callouts[i] for i in scenes],
                            scenes=[script["scenes"][i] for i in scenes])
    video_only = d / "video_only.mp4"
    if join_needed(seg_dir, sub_tl, video_only, joins):
        join_segments(seg_dir, sub_tl, joins, video_only)
    (d / "narration.txt").write_text("".join(f"file '../audio/scene_{i:02d}.wav'\n" for i in scenes), encoding="utf-8")
    common.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", d / "narration.txt", "-c", "copy", d / "narration.wav"])
    subtitles = None
    if common.ffmpeg_has_filter("subtitles"):
        write_short_captions(project, script, timeline, scenes, s["title"], d / "captions.ass")
        subtitles = "captions.ass"
    else:
        common.log("Note: this FFmpeg cannot burn in captions (it was built without libass), so the Short has none")
    final = d / "short.mp4"
    music = project_music(project)
    mix_final(video_only, d / "narration.wav", final, music, subtitles=subtitles,
              sections=music_sections(script, timeline, music, scenes=scenes, warn=True))
    common.log(f"Short ready: {final} ({common.media_duration(final):.0f} s)")
    return final
