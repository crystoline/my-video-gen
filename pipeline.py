#!/usr/bin/env python3
"""
Faceless science / Earth / astronomy video pipeline.

  topic -> script (Claude) -> fact-check (Claude + web search) -> your review
        -> voiceover (ElevenLabs) -> visuals (NASA Image Library + Pexels/Pixabay stock)
        -> render (FFmpeg) -> captions + thumbnail -> YouTube upload (private by default)

Every topic gets its own folder under projects/. Each step saves its output there,
so if anything fails you can simply re-run the same command and it resumes.

Settings, helpers and the finished steps are in the videogen package (videogen/); the rest are
moving there one module at a time.

Usage:
  python pipeline.py "Why is Mars red?"
  python pipeline.py "How do auroras form?" --minutes 8 --publish-at 2026-11-05T15:00:00Z
  python pipeline.py --project projects/why-is-mars-red          # resume a project
  python pipeline.py --topics-file topics.txt --yes              # unattended (cron)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import textwrap
import types
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import List

from pydantic import BaseModel, ConfigDict, Field

from videogen import config, common, claude, channels, writer, voice, visuals


# ----------------------------------------------------------------------------
# Step 4: render with FFmpeg
# ----------------------------------------------------------------------------
def render_jobs() -> int:
    """How many scenes render at once: RENDER_JOBS from .env, or a quarter of the CPU cores (1 to 4)."""
    return config.RENDER_JOBS if config.RENDER_JOBS > 0 else max(1, min(4, (os.cpu_count() or 2) // 4))


# Every scene is converted to and tagged as HD colour (BT.709, limited range), so scenes from different
# sources join without colour shifts or mid-stream format changes.
RENDER_VERSION = 2   # bump when render_scene's output changes, so cached scenes are rendered again
TAG_BT709 = "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv"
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
        return (f"scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase,crop={w * 2}:{h * 2},"
                f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                f":d={frames}:s={w}x{h}:fps={config.FPS},setsar=1,"
                f"scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,{TAG_BT709}")
    return (f"scale={w}:{h}:force_original_aspect_ratio=increase:in_color_matrix={source_matrix(src)}"
            f":out_color_matrix=bt709:out_range=tv,crop={w}:{h},fps={config.FPS},setsar=1,format=yuv420p,"
            f"trim=end_frame={frames},setpts=PTS-STARTPTS,{TAG_BT709}")


def render_scene(asset: dict, frames: int, out: Path, index: int, size: tuple[int, int] | None = None,
                 keyframes: tuple[int, ...] | list[int] = (), shots: list[dict] | None = None,
                 overlay: str | None = None) -> None:
    """Render one scene's visual to exactly `frames` frames. `keyframes` are frame numbers where the
    segment will later be cut without re-encoding (where its cross-fades start and end). With `shots`
    (several visuals), the scene shows each in turn, split evenly, as one segment. `overlay` names a subtitle
    file in the segment's folder (the scene's on-screen callout) to burn in."""
    w, h = size or (config.W, config.H)
    out = Path(out).resolve()   # FFmpeg runs in the segment folder when there is an overlay
    burn = f",subtitles={overlay}" if overlay else ""
    if shots and len(shots) > 1:
        n = len(shots)
        counts = [frames // n] * (n - 1) + [frames - frames // n * (n - 1)]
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
        common.run([*cmd, "-frames:v", frames, *config.ENCODE, tmp], cwd=out.parent)
        tmp.replace(out)
        return
    src = str(Path(asset["path"]).resolve())
    if asset["kind"] == "image":
        # Slow "Ken Burns" zoom; alternate zoom-in and zoom-out for variety.
        step = 0.20 / max(frames, 1)
        z = f"1+{step:.7f}*on" if index % 2 == 0 else f"1.20-{step:.7f}*on"
        vf = (f"scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase,crop={w * 2}:{h * 2},"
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
    common.run([*cmd, "-frames:v", frames, *config.ENCODE, tmp], cwd=out.parent)
    tmp.replace(out)


def crossfade_frames() -> int:
    if config.CROSSFADE <= 0:
        return 0
    if not common.ffmpeg_has_filter("xfade"):
        common.log("Note: this FFmpeg has no xfade filter (needs 4.3 or newer), so scenes use hard cuts")
        return 0
    return round(config.CROSSFADE * config.FPS)


def packet_count(path: Path) -> int | None:
    out = common.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets",
               "-show_entries", "stream=nb_read_packets", "-of", "default=nw=1:nk=1", path])
    # MPEG-TS files list the stream twice (once inside its program), so take the first number
    return next((int(line) for line in out.split() if line.isdigit()), None)


def _file_sig(path: Path) -> list[int]:
    st = path.stat()
    return [st.st_mtime_ns, st.st_size]


def fade_cuts(i: int, n: int, frames: int, xf: int) -> list[int]:
    """Frame numbers where scene i's segment is cut: after the fade-in it shares with the scene
    before it (the first xf frames) and where its fade-out into the next scene starts."""
    return ([xf] if i > 0 else []) + ([frames] if i < n - 1 else [])


def _join_chain(seg_dir: Path, timeline: list[dict], xf: int, out: Path) -> None:
    """Cross-fade every segment in one filter graph. Re-encodes the whole video; only used as a fallback."""
    n = len(timeline)
    inputs, chain = [], []
    for i in range(n):
        inputs += ["-i", seg_dir / f"seg_{i:02d}.mp4"]
        chain.append(f"[{i}:v]settb=AVTB,fps={config.FPS}[s{i}]")
    prev, offset = "[s0]", 0
    for i in range(1, n):
        offset += timeline[i - 1]["frames"]
        label = "[v]" if i == n - 1 else f"[x{i}]"
        chain.append(f"{prev}[s{i}]xfade=transition=fade:duration={xf / config.FPS:.6f}:offset={offset / config.FPS:.6f}{label}")
        prev = label
    common.run(["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(chain), "-map", "[v]", *config.ENCODE, out])


def _split_segment(seg: Path, cuts: list[int], dests: list[Path], expect: list[int]) -> None:
    """Cut a segment at its keyframes without re-encoding."""
    parts = dests[0].parent
    pattern = parts / f"split_{seg.stem}_%d.ts"
    common.run(["ffmpeg", "-y", "-i", seg, "-map", "0:v", "-c", "copy", "-f", "segment",
         "-segment_frames", ",".join(map(str, cuts)), "-reset_timestamps", "1", "-segment_format", "mpegts", pattern])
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


def _make_fade(tail: Path, head: Path, xf: int, out: Path) -> None:
    tmp = out.with_name(out.stem + ".part.ts")
    common.run(["ffmpeg", "-y", "-i", tail, "-i", head, "-filter_complex",
         f"[0:v]settb=AVTB,fps={config.FPS}[a];[1:v]settb=AVTB,fps={config.FPS}[b];"
         f"[a][b]xfade=transition=fade:duration={xf / config.FPS:.6f}:offset=0,{TAG_BT709}[v]",
         "-map", "[v]", "-frames:v", xf, *config.ENCODE, "-f", "mpegts", tmp])
    tmp.replace(out)


def _join_pieces(seg_dir: Path, timeline: list[dict], xf: int, out: Path) -> None:
    """Cross-fades without re-encoding the whole video: each segment is cut at its keyframes into
    head / body / tail, only the short fades (tail of one scene + head of the next) are encoded, and
    everything is concatenated as is. Pieces are cached, so after changing one scene only its own
    pieces and its two fades are redone."""
    n = len(timeline)
    parts = seg_dir / "parts"
    parts.mkdir(exist_ok=True)
    index_path = parts / "index.json"
    index = common.load_json(index_path) if index_path.exists() else {}
    keep = {index_path.name}
    body_frames = []
    for i, tl in enumerate(timeline):
        seg = seg_dir / f"seg_{i:02d}.mp4"
        cuts = fade_cuts(i, n, tl["frames"], xf)
        names = (["head"] if i > 0 else []) + ["body"] + (["tail"] if i < n - 1 else [])
        dests = [parts / f"seg_{i:02d}_{name}.ts" for name in names]
        start = xf if i > 0 else 0
        expect = ([xf] if i > 0 else []) + [tl["frames"] - start] + ([xf] if i < n - 1 else [])
        sig = {"seg": _file_sig(seg), "cuts": cuts}
        keep.update(d.name for d in dests)
        body_frames.append(tl["frames"] - start)
        if index.get(seg.stem) != sig or not all(d.exists() for d in dests):
            _split_segment(seg, cuts, dests, expect)
            index[seg.stem] = sig
            common.save_json(index_path, index)
    fades = 0
    for i in range(n - 1):
        tail, head = parts / f"seg_{i:02d}_tail.ts", parts / f"seg_{i + 1:02d}_head.ts"
        fade = parts / f"fade_{i:02d}.ts"
        sig = {"tail": _file_sig(tail), "head": _file_sig(head), "xf": xf}
        keep.add(fade.name)
        if index.get(fade.stem) != sig or not fade.exists():
            _make_fade(tail, head, xf, fade)
            index[fade.stem] = sig
            common.save_json(index_path, index)
            fades += 1
    lines = ["ffconcat version 1.0"]
    for i in range(n):
        lines += [f"file 'seg_{i:02d}_body.ts'", f"duration {body_frames[i] / config.FPS:.6f}"]
        if i < n - 1:
            lines += [f"file 'fade_{i:02d}.ts'", f"duration {xf / config.FPS:.6f}"]
    (parts / "join.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    keep.add("join.txt")
    common.log(f"Joining {n} scenes with {xf / config.FPS:.2f}s cross-fades ({fades} of {n - 1} fades re-made)")
    common.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", parts / "join.txt", "-map", "0:v", "-c", "copy", out])
    for f in parts.iterdir():   # pieces of scenes that no longer exist
        if f.name not in keep:
            f.unlink()


def join_segments(seg_dir: Path, timeline: list[dict], xf: int, out: Path) -> None:
    n = len(timeline)
    if xf == 0:
        # Hard cuts: concatenate without re-encoding (relative paths, resolved from the list file's folder)
        (seg_dir / "list.txt").write_text(
            "".join(f"file 'seg_{i:02d}.mp4'\n" for i in range(n)), encoding="utf-8")
        common.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", seg_dir / "list.txt", "-c", "copy", out])
        return
    # Every segment except the last was rendered xf frames longer, and each cross-fade consumes
    # exactly those frames, so the result is as long as the narration.
    if all(t["frames"] > xf for t in timeline[1:]):
        try:
            _join_pieces(seg_dir, timeline, xf, out)
            if common.video_frames(out) == sum(t["frames"] for t in timeline):
                return
            common.log("Note: the quick join came out the wrong length; joining again the slow way")
        except RuntimeError as e:
            common.log(f"Note: the quick join failed ({str(e).splitlines()[0][:200]}); joining the slow way")
    common.log(f"Joining {n} scenes with {xf / config.FPS:.2f}s cross-fades (one re-encode of the whole video)")
    _join_chain(seg_dir, timeline, xf, out)


def render_segments(project: Path, timeline: list[dict], assets: list[dict], seg_dir: Path | None = None,
                    size: tuple[int, int] | None = None, zoom: list[int] | None = None,
                    callouts: list | None = None) -> int:
    """Render each scene that is missing, has the wrong length, or whose visual was swapped, several at
    a time. Returns the cross-fade length in frames. `zoom` sets each scene's zoom direction (by default
    its position)."""
    seg_dir = seg_dir or project / "segments"
    seg_dir.mkdir(parents=True, exist_ok=True)
    size = tuple(size or (config.W, config.H))
    n = len(assets)
    zoom = zoom or list(range(n))
    xf = crossfade_frames() if n > 1 else 0
    index_path = seg_dir / "render.json"
    index = common.load_json(index_path) if index_path.exists() else {}
    todo = []
    for i, (tl, asset) in enumerate(zip(timeline, assets)):
        out = seg_dir / f"seg_{i:02d}.mp4"
        want = tl["frames"] + (xf if i < n - 1 else 0)
        shots = visuals.scene_shots(asset, tl["duration"])
        sigs = [[Path(s["path"]).name, *_file_sig(Path(s["path"]))] for s in shots]
        key = {"frames": want, "keyframes": fade_cuts(i, n, tl["frames"], xf) if xf else [],
               "asset": sigs[0] if len(sigs) == 1 else sigs, "zoom": zoom[i] % 2, "size": list(size),
               "v": RENDER_VERSION}
        callout = (callouts or [None] * n)[i] if common.ffmpeg_has_filter("subtitles") else None
        if callout:   # (only in the key when there is one, so scenes without callouts keep their cache)
            key["callout"] = [callout["text"], callout["start"], callout["end"]]
        have = index.get(out.stem) or {}
        if out.exists() and have.get("segment") == _file_sig(out) and all(have.get(k) == v for k, v in key.items()):
            continue
        if out.exists() and have.get("asset") and have["asset"] != key["asset"]:
            common.log(f"Scene {i + 1} has a new visual, re-rendering")
        elif out.exists() and have.get("frames") and have["frames"] != want:
            common.log(f"Scene {i + 1} changed length ({have['frames']} -> {want} frames), re-rendering")
        else:
            common.log(f"Rendering scene {i + 1}/{n} ({asset['kind']}, {tl['duration']:.1f}s)")
        todo.append((i, asset, want, out, key))
    if todo:
        workers = min(render_jobs(), len(todo))
        if workers > 1:
            common.log(f"Rendering {len(todo)} scene(s), {workers} at a time")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {}
            for i, asset, want, out, key in todo:
                overlay = None
                if key.get("callout"):
                    text, start, end = key["callout"]
                    overlay = write_callout_ass({"text": text, "start": start, "end": end},
                                                seg_dir / f"callout_{i:02d}.ass", size).name
                futures[pool.submit(render_scene, asset, want, out, zoom[i], size, key["keyframes"],
                                    visuals.scene_shots(asset, timeline[i]["duration"]), overlay)] = (i, out, key)
            try:
                for done, future in enumerate(as_completed(futures), start=1):
                    future.result()
                    i, out, key = futures[future]
                    index[out.stem] = dict(key, segment=_file_sig(out))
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
    return xf


def join_needed(seg_dir: Path, timeline: list[dict], video_only: Path) -> bool:
    """Skip the join when no segment changed since the last one."""
    if not video_only.exists() or common.video_frames(video_only) != sum(t["frames"] for t in timeline):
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


def audio_filter(voice_in: str, music_in: str | None, gain_db: float | None, tone: str | None = None) -> str:
    """Filter graph: narration (tone-shaped, normalised to VOICE_LUFS) + optional music bed, output label [a]."""
    fmt = "aresample=48000,aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"
    voice = ",".join([*voice_filters(tone), f"loudnorm=I={config.VOICE_LUFS:g}:TP=-1.5:LRA=11", fmt])
    if music_in is None or gain_db is None:
        return f"[{voice_in}]{voice}[a]"
    music = f"[{music_in}]{fmt},volume={gain_db:.2f}dB"
    duck = config.MUSIC_DUCKING and common.ffmpeg_has_filter("sidechaincompress")
    if duck:   # the music dips by about 6 dB while the narrator speaks and comes back up in pauses
        graph = [f"[{voice_in}]{voice},asplit=2[v][sc]", f"{music}[m0]",
                 "[m0][sc]sidechaincompress=threshold=0.05:ratio=3:attack=50:release=600[m]"]
    else:
        graph = [f"[{voice_in}]{voice}[v]", f"{music}[m]"]
    limiter = "alimiter=limit=0.89" + (":level=false" if common.ffmpeg_filter_has_option("alimiter", "level") else "")
    graph.append(f"[v][m]amix=inputs=2:duration=first:dropout_transition=0,volume=2,{limiter}[a]")
    return ";".join(graph)


def describe_music(music: Path | None) -> str:
    if not (music and Path(music).is_file()):
        return "no music"
    duck = ", ducked under speech" if config.MUSIC_DUCKING else ""
    return f"music {Path(music).name} {-20 * math.log10(config.MUSIC_VOLUME):.0f} dB below the voice{duck}"


def mix_final(video_only: Path, narration: Path, final: Path, music: Path | None = None,
              subtitles: str | None = None) -> None:
    """Final mix: narration (+ optional music bed), loudness-normalised for YouTube. The video is copied as is,
    unless `subtitles` names an .ass file (relative to the output's folder) to burn in, which re-encodes it."""
    # Absolute paths: FFmpeg runs in the output's folder so the subtitles filter needs no path escaping
    video_only, narration, final = Path(video_only).resolve(), Path(narration).resolve(), Path(final).resolve()
    music = Path(music).resolve() if music else None
    gain = music_gain_db(music)
    inputs = ["-i", video_only, "-i", narration]
    if gain is not None:
        inputs += ["-stream_loop", "-1", "-i", music]
    fc = audio_filter("1:a", "2:a" if gain is not None else None, gain)
    common.log(f"Mixing {'the Short' if subtitles else 'final video'} (voice tone: {config.VOICE_TONE}, "
        f"{describe_music(music if gain is not None else None)})")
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
    gain = music_gain_db(track)
    inputs = ["-i", narration]
    if gain is not None:
        inputs += ["-stream_loop", "-1", "-i", track]
    fc = audio_filter("0:a", "1:a" if gain is not None else None, gain, tone)
    common.run(["ffmpeg", "-y", *inputs, "-filter_complex", fc, "-map", "[a]", "-t", f"{seconds:g}",
         "-c:a", "libmp3lame", "-b:a", "192k", out])
    narration.unlink(missing_ok=True)
    return out


def assemble(project: Path, timeline: list[dict], assets: list[dict], script: dict | None = None) -> Path:
    n = len(assets)
    callouts = scene_callouts(project, script, timeline) if script else None
    xf = render_segments(project, timeline, assets, callouts=callouts)
    video_only = project / "video_only.mp4"
    if join_needed(project / "segments", timeline, video_only):
        join_segments(project / "segments", timeline, xf, video_only)
    narration = concat_narration(project, n, project / "narration.wav")
    final = project / "final.mp4"
    mix_final(video_only, narration, final, project_music(project))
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
            "audio": _version(voice.audio_files(project, i)["mp3"]),
            "visual": [a.get("id"), _version(a.get("path")), [s and s.get("id") for s in a.get("shots") or []]],
            "callout": _digest([callout["text"], callout.get("anchor")]) if callout.get("text") else None,
        })
    music = project_music(project, save=False)
    return {"scenes": scenes, "settings": {
        "crossfade": config.CROSSFADE, "voice_tone": config.VOICE_TONE, "music": [music.name, _version(music)] if music else None,
        "music_volume": config.MUSIC_VOLUME, "music_ducking": config.MUSIC_DUCKING, "callouts": config.CALLOUTS,
        "shot_seconds": config.SHOT_SECONDS, "renderer": RENDER_VERSION}}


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


SETTING_CHANGES = {"crossfade": "Cross-fade length changed", "voice_tone": "Voice tone changed",
                   "music": "Music track changed", "music_volume": "Music level changed",
                   "music_ducking": "Music ducking changed", "shot_seconds": "Extra shots setting changed",
                   "renderer": "MyVideoGen's renderer was updated"}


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
                            ("callout", "On-screen text changed")):
            keys = ("narration", "audio") if part == "narration" else (part,)
            changed = [i + 1 for i, (a, b) in enumerate(zip(o, n)) if any(a.get(k) != b.get(k) for k in keys)]
            if changed:
                reasons.append(f"{label} ({_scene_list(changed)})")
    os_, ns = old.get("settings") or {}, new["settings"]
    if os_.get("callouts") != ns["callouts"]:
        reasons.append(f"On-screen text was switched {'on' if ns['callouts'] else 'off'}")
    reasons += [label for key, label in SETTING_CHANGES.items() if os_.get(key) != ns[key]]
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
    """(word, start, end) for one scene, from the saved ElevenLabs timing or estimated (always for translations)."""
    align_path = project / "audio" / f"scene_{i:02d}.json"
    words = None
    if align_path.exists() and not estimate:
        try:
            words = word_timings(common.load_json(align_path))
        except (ValueError, KeyError, TypeError):
            words = None
    return words or estimated_timings(scene["narration"].strip(), tl["speech"])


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
    """A one-line subtitle file that pops the callout up with a short fade and scale-in."""
    w, h = size
    vertical = h > w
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


def compact_number(v: float) -> str:
    """1,284 / 12.9K / 4.2M: in full below ten thousand, compact above."""
    for start, unit, suffix in ((1e12, 1e12, "T"), (1e9, 1e9, "B"), (1e6, 1e6, "M"), (1e4, 1e3, "K")):
        if abs(v) >= start:
            return f"{v / unit:.1f}".rstrip("0").rstrip(".") + suffix
    return f"{v:,.2f}".rstrip("0").rstrip(".") if v != int(v) else f"{int(v):,}"


def render_chart(chart: dict, out: Path, size: tuple[int, int] = (1920, 1080)) -> Path:
    """A single-series horizontal bar chart as a picture: dark surface, one blue, values at the bar tips."""
    from PIL import Image, ImageDraw
    w, h = size
    surface, ink, ink2, baseline, bar = "#1a1a19", "#f0efec", "#c3c2b7", "#383835", "#3987e5"
    img = Image.new("RGB", size, surface)
    d = ImageDraw.Draw(img)
    s = w / 1920
    title_font, label_font, value_font = load_font(int(64 * s)), load_font(int(40 * s)), load_font(int(40 * s))
    left, top = int(120 * s), int(100 * s)
    d.text((left, top), chart.get("title") or "", font=title_font, fill=ink)
    unit = chart.get("unit") or ""
    if unit:
        d.text((left, top + int(84 * s)), f"in {unit}", font=label_font, fill=ink2)
    items = chart["items"]
    peak = max(it["value"] for it in items) or 1
    label_w = max(d.textlength(it["label"], font=label_font) for it in items)
    x0 = left + int(label_w) + int(40 * s)            # the baseline the bars grow from
    value_room = int(260 * s)
    area_top, area_bottom = top + int(200 * s), h - int(110 * s)
    slot = (area_bottom - area_top) / len(items)
    thick = int(min(72 * s, slot * 0.55))
    radius = max(4, int(12 * s))
    d.line([(x0, area_top - int(10 * s)), (x0, area_bottom)], fill=baseline, width=max(1, int(2 * s)))
    for k, it in enumerate(items):
        cy = area_top + slot * k + slot / 2
        length = max(radius * 2, (w - left - value_room - x0) * it["value"] / peak)
        y1, y2 = int(cy - thick / 2), int(cy + thick / 2)
        d.rounded_rectangle([x0, y1, x0 + length, y2], radius=radius, fill=bar)
        d.rectangle([x0, y1, x0 + radius, y2], fill=bar)   # square at the baseline, rounded at the data end
        d.text((x0 - int(24 * s), cy), it["label"], font=label_font, fill=ink2, anchor="rm")
        value = compact_number(it["value"]) + (f" {unit}" if unit and len(unit) <= 4 else "")
        d.text((x0 + length + int(20 * s), cy), value, font=value_font, fill=ink, anchor="lm")
    img.save(out)
    return out


def use_chart(project: Path, i: int, chart: dict) -> dict:
    """Make scene i's chart its visual (the picture gets the usual slow zoom)."""
    chart = writer.clean_chart(chart)
    if not chart:
        raise ValueError("A chart needs at least two bars with numbers")
    folder = project / "charts"
    folder.mkdir(exist_ok=True)
    png = render_chart(chart, folder / f"chart_{i:02d}_{uuid.uuid4().hex[:6]}.png")
    manifest = common.load_manifest(project)
    asset = {"kind": "image", "url": "", "id": f"chart:{png.stem}", "credit": "", "query": chart["title"],
             "source": "chart", "provider": "MyVideoGen chart", "license": "Made from your numbers", "chosen": "chart"}
    visuals.store_asset(project, manifest, i, asset, copy_from=png)
    common.log(f"Scene {i + 1} now shows the chart “{chart['title']}”")
    return asset


def load_font(size: int):
    from PIL import ImageFont
    candidates = [config.THUMB_FONT,
                  "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                  "C:/Windows/Fonts/arialbd.ttf",
                  "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
                  "/Library/Fonts/Arial Bold.ttf"]
    for path in candidates:
        if path and Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size=size)


def make_thumbnail(project: Path, script: dict, timeline: list[dict], assets: list[dict]) -> Path:
    from PIL import Image, ImageDraw
    idx = thumbnail_scene(script, assets)
    frame = project / "thumb_frame.jpg"
    common.run(["ffmpeg", "-y", "-ss", f"{timeline[idx]['duration'] / 2:.2f}",
         "-i", project / "segments" / f"seg_{idx:02d}.mp4", "-frames:v", "1", "-q:v", "2", frame])

    img = Image.open(frame).convert("RGB").resize((1280, 720))
    # Dark gradient on the left so the text stays readable on any image
    mask = Image.new("L", img.size, 0)
    md = ImageDraw.Draw(mask)
    for x in range(img.width):
        md.line([(x, 0), (x, img.height)], fill=int(210 * max(0.0, 1 - x / 850)))
    img = Image.composite(Image.new("RGB", img.size, "black"), img, mask)

    draw = ImageDraw.Draw(img)
    font = load_font(104)
    lines = textwrap.wrap((script.get("thumbnail_text") or script["title"]).upper(), width=12)[:3]
    y = (720 - len(lines) * 118) // 2
    for line in lines:
        draw.text((60, y), line, font=font, fill=(255, 214, 0), stroke_width=6, stroke_fill="black")
        y += 118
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
    xf = render_segments(project, sub_tl, [assets[i] for i in scenes], seg_dir=seg_dir,
                         size=(SHORT_W, SHORT_H), zoom=scenes, callouts=[all_callouts[i] for i in scenes])
    video_only = d / "video_only.mp4"
    if join_needed(seg_dir, sub_tl, video_only):
        join_segments(seg_dir, sub_tl, xf, video_only)
    (d / "narration.txt").write_text("".join(f"file '../audio/scene_{i:02d}.wav'\n" for i in scenes), encoding="utf-8")
    common.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", d / "narration.txt", "-c", "copy", d / "narration.wav"])
    subtitles = None
    if common.ffmpeg_has_filter("subtitles"):
        write_short_captions(project, script, timeline, scenes, s["title"], d / "captions.ass")
        subtitles = "captions.ass"
    else:
        common.log("Note: this FFmpeg cannot burn in captions (it was built without libass), so the Short has none")
    final = d / "short.mp4"
    mix_final(video_only, d / "narration.wav", final, project_music(project), subtitles=subtitles)
    common.log(f"Short ready: {final} ({common.media_duration(final):.0f} s)")
    return final


# ----------------------------------------------------------------------------
# Step 6: YouTube upload
# ----------------------------------------------------------------------------
ANALYTICS_SCOPE = "https://www.googleapis.com/auth/yt-analytics.readonly"
YT_SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
             "https://www.googleapis.com/auth/youtube.force-ssl",   # needed for captions and reading statistics
             ANALYTICS_SCOPE]                                       # watch time per video


def youtube_credentials(interactive: bool, force: bool = False):
    """Load the saved login, refresh it if needed, or sign in through the browser (interactive runs only).
    force=True always signs in again (python pipeline.py --login)."""
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    creds = None
    if config.YT_TOKEN.exists() and not force:
        try:
            # The permissions the login was granted (a login saved before statistics were added lacks one)
            creds = Credentials.from_authorized_user_file(str(config.YT_TOKEN))
        except ValueError as e:
            common.log(f"Ignoring unreadable {config.YT_TOKEN}: {e}")
    if creds and not creds.valid and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError as e:
            common.log(f"The saved YouTube login could not be refreshed: {e}")
            creds = None
    if not creds or not creds.valid:
        if not interactive:
            raise RuntimeError("YouTube login is missing or expired. Sign in again with: python pipeline.py --login "
                               "(see 'Login expiry' in the README).")
        if not config.YT_CLIENT_SECRETS.exists():
            raise RuntimeError(f"{config.YT_CLIENT_SECRETS} not found (needed to sign in to YouTube)")
        from google_auth_oauthlib.flow import InstalledAppFlow
        flow = InstalledAppFlow.from_client_secrets_file(str(config.YT_CLIENT_SECRETS), YT_SCOPES)
        creds = flow.run_local_server(port=0)  # opens a browser
    config.YT_TOKEN.write_text(creds.to_json(), encoding="utf-8")
    return creds


def get_youtube(interactive: bool):
    from googleapiclient.discovery import build
    return build("youtube", "v3", credentials=youtube_credentials(interactive))


def youtube_channel() -> dict:
    """The channel the saved sign-in uploads to: {"id", "title", "url"}. Never opens a browser; raises when the
    sign-in is missing or expired."""
    items = get_youtube(interactive=False).channels().list(part="snippet", mine=True).execute().get("items") or []
    if not items:
        raise RuntimeError("This Google account has no YouTube channel yet. Create one on youtube.com, "
                           "then sign in again with: python pipeline.py --login")
    c = items[0]
    return {"id": c["id"], "title": c["snippet"]["title"], "url": f"https://www.youtube.com/channel/{c['id']}"}


def clean_text(s: str) -> str:
    return s.replace("<", "").replace(">", "")  # YouTube rejects angle brackets


def build_description(script: dict, assets: list[dict], timeline: list[dict] | None = None) -> str:
    credits = list(dict.fromkeys(v["credit"] for a in assets if a for v in [a, *(a.get("shots") or [])]
                                 if v and v.get("credit")))
    desc = clean_text(script.get("description", "")).strip()
    chapters = writer.chapter_lines(script, timeline) if timeline else []
    if chapters:
        desc += "\n\nChapters:\n" + "\n".join(clean_text(line) for line in chapters)
    if credits:
        desc += "\n\nVisual credits:\n" + "\n".join(f"- {clean_text(c)}" for c in credits)
    desc += "\n\nNarration uses an AI-generated voice. Script researched and reviewed by the channel."
    return desc[:4900]


def trim_tags(tags: list[str], limit: int = 450) -> list[str]:
    out, total = [], 0
    for t in tags:
        t = clean_text(t).strip()
        if t and total + len(t) + 2 <= limit:
            out.append(t)
            total += len(t) + 2
    return out


def upload_status(args, assets: list | None = None) -> dict:
    synthetic = bool(args.synthetic) or visuals.uses_ai(assets or [])   # AI visuals are always disclosed
    status = {"privacyStatus": args.privacy, "selfDeclaredMadeForKids": False, "containsSyntheticMedia": synthetic}
    if args.publish_at:
        status["privacyStatus"] = "private"  # required by YouTube for scheduled videos
        status["publishAt"] = args.publish_at
    return status


def upload_file(youtube, path: Path, body: dict) -> str:
    from googleapiclient.http import MediaFileUpload
    request = youtube.videos().insert(part="snippet,status", body=body,
                                      media_body=MediaFileUpload(str(path), chunksize=-1, resumable=True))
    response = None
    while response is None:
        progress, response = request.next_chunk()
        if progress:
            common.log(f"  {int(progress.progress() * 100)}%")
    return response["id"]


def upload(project: Path, script: dict, assets: list[dict], args) -> str:
    from googleapiclient.http import MediaFileUpload
    youtube = get_youtube(interactive=not args.yes)
    language = channels.video_language(project)
    body = {
        "snippet": {
            "title": clean_text(script["title"])[:100],
            "description": build_description(script, assets, common.load_json(project / "timeline.json")
                                             if (project / "timeline.json").exists() else None),
            "tags": trim_tags(script.get("tags", [])),
            "categoryId": channels.project_channel(project).get("category") or "28",
            "defaultLanguage": language,
            "defaultAudioLanguage": language,
        },
        "status": upload_status(args, assets),
    }
    common.log("Uploading to YouTube...")
    video_id = upload_file(youtube, project / "final.mp4", body)
    common.log(f"Uploaded: https://youtu.be/{video_id}")

    try:
        youtube.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(
            str(project / "thumbnail.jpg"), mimetype="image/jpeg")).execute()
        common.log("Thumbnail set")
    except Exception as e:  # custom thumbnails need a verified channel
        common.log(f"Thumbnail not set ({e}). Verify your channel at youtube.com/verify")

    try:
        youtube.captions().insert(
            part="snippet",
            body={"snippet": {"videoId": video_id, "language": language, "name": channels.LANGUAGES.get(language, language),
                              "isDraft": False}},
            media_body=MediaFileUpload(str(project / "captions.srt"), mimetype="application/octet-stream"),
        ).execute()
        common.log("Captions uploaded")
    except Exception as e:
        common.log(f"Captions not uploaded ({e})")
    return video_id


def upload_short(project: Path, script: dict, assets: list[dict], args) -> str:
    """Upload short/short.mp4. Its description links to the full video when that is uploaded already."""
    s = short_settings(project, script, common.load_json(project / "timeline.json"))
    youtube = get_youtube(interactive=not args.yes)
    tag = " #Shorts"
    title = clean_text(s["title"] or script["title"]).strip()[:100 - len(tag)] + tag
    desc = clean_text(script.get("description", "")).strip().split("\n\n")[0]
    if (project / "youtube.json").exists():
        desc += f"\n\nFull video: {common.load_json(project / 'youtube.json')['url']}"
    credits = list(dict.fromkeys(v["credit"] for a in assets[s["first"]:s["last"] + 1] if a
                                 for v in [a, *(a.get("shots") or [])] if v and v.get("credit")))
    if credits:
        desc += "\n\nVisual credits:\n" + "\n".join(f"- {clean_text(c)}" for c in credits)
    desc += "\n\nNarration uses an AI-generated voice."
    language = channels.video_language(project)
    body = {"snippet": {"title": title, "description": desc[:4900],
                        "tags": trim_tags(list(script.get("tags", [])) + ["Shorts"]),
                        "categoryId": channels.project_channel(project).get("category") or "28",
                        "defaultLanguage": language, "defaultAudioLanguage": language},
            "status": upload_status(args, assets[s["first"]:s["last"] + 1])}
    common.log("Uploading the Short to YouTube...")
    video_id = upload_file(youtube, project / "short" / "short.mp4", body)
    common.log(f"Uploaded: https://youtube.com/shorts/{video_id}")
    return video_id


def upload_translations(project: Path, script: dict, assets: list[dict], languages: list[str], interactive=False) -> dict:
    """Add translated captions and a translated title and description to the uploaded video."""
    from googleapiclient.http import MediaFileUpload
    video_id = common.load_json(project / "youtube.json")["video_id"]
    timeline = common.load_json(project / "timeline.json")
    youtube = get_youtube(interactive=interactive)
    own = channels.video_language(project)
    localizations, done = {}, {}
    for lang in languages:
        if lang == own:
            continue
        srt = write_translated_captions(project, script, timeline, lang)
        tr = writer.translate_script(project, script, lang)
        try:
            youtube.captions().insert(
                part="snippet", body={"snippet": {"videoId": video_id, "language": lang, "name": channels.LANGUAGES[lang],
                                                  "isDraft": False}},
                media_body=MediaFileUpload(str(srt), mimetype="application/octet-stream")).execute()
            done[lang] = "captions"
            common.log(f"{channels.LANGUAGES[lang]} captions uploaded")
        except Exception as e:
            common.log(f"{channels.LANGUAGES[lang]} captions not uploaded ({str(e)[:200]})")
        localizations[lang] = {"title": clean_text(tr["title"])[:100],
                               "description": build_description(dict(script, description=tr["description"],
                                                                     chapters=None), assets)}
    if localizations:
        try:
            youtube.videos().update(part="localizations",
                                    body={"id": video_id, "localizations": localizations}).execute()
            common.log(f"Translated title and description added: {', '.join(channels.LANGUAGES[l] for l in localizations)}")
            done.update({lang: done.get(lang, "") + "+title" for lang in localizations})
        except Exception as e:
            common.log(f"Translated titles not added ({str(e)[:200]})")
    record = common.load_json(project / "youtube.json")
    record["translations"] = dict(record.get("translations") or {}, **done)
    common.save_json(project / "youtube.json", record)
    return done


def iso_seconds(value) -> int | None:
    """Seconds in an ISO 8601 duration such as PT6M5S."""
    m = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", value or "")
    if not m or not value:
        return None
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return ((d * 24 + h) * 60 + mi) * 60 + s


def retention_curve(analytics, video_id: str) -> list[list[float]]:
    """Audience retention: [[share of the video elapsed (0-1), share of viewers still watching], ...]."""
    resp = analytics.reports().query(
        ids="channel==MINE", startDate="2005-02-14", endDate=datetime.now().strftime("%Y-%m-%d"),
        metrics="audienceWatchRatio", dimensions="elapsedVideoTimeRatio", filters=f"video=={video_id}",
        sort="elapsedVideoTimeRatio").execute()
    cols = [c["name"] for c in resp.get("columnHeaders", [])]
    rows = [dict(zip(cols, row)) for row in resp.get("rows") or []]
    return [[float(r["elapsedVideoTimeRatio"]), float(r["audienceWatchRatio"])] for r in rows]


def scene_retention(timeline: list[dict], curve: list) -> list[dict]:
    """For each scene, the share of viewers still watching when it starts and when it ends (percent)."""
    points = sorted((float(p[0]), float(p[1])) for p in curve or [])
    total = sum(t["duration"] for t in timeline)
    if not points or not total:
        return []

    def at(x: float) -> float:
        if x <= points[0][0]:
            return points[0][1]
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            if x0 <= x <= x1:
                return y0 + (y1 - y0) * ((x - x0) / (x1 - x0) if x1 > x0 else 0)
        return points[-1][1]

    out, t = [], 0.0
    for tl in timeline:
        start, end = at(t / total) * 100, at((t + tl["duration"]) / total) * 100
        out.append({"start": round(start, 1), "end": round(end, 1), "drop": round(start - end, 1)})
        t += tl["duration"]
    return out


class TopicIdea(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic: str = Field(description="The video topic, phrased like the channel's existing topics")
    why: str = Field(description="One short sentence: why it is likely to do well")


class TopicIdeas(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ideas: List[TopicIdea]


def suggest_topics(channel: dict, videos: list[dict], queued: list[str], count: int = 10) -> list[dict]:
    """New topic ideas, based on what the channel covers, how its videos performed and what is queued."""
    lines = []
    for v in videos:
        st = v.get("stats") or {}
        perf = (f"{st['views']:,} views" if st.get("views") is not None else "not uploaded yet")
        if st.get("avg_view_percent") is not None:
            perf += f", viewers watch {st['avg_view_percent']:.0f}% on average"
        lines.append(f"- {v['title']} ({perf})")
    prompt = f"""Our YouTube channel is about {channel['about']}.

Our videos so far, best performing first:
{chr(10).join(lines) or '- none yet'}

Topics already waiting in our queue:
{chr(10).join(f'- {t}' for t in queued) or '- none'}

Suggest {count} new video topics most likely to do well for this channel. Lean towards the themes and question styles of our best performers, mixed with a few fresh angles. Phrase each like our existing topics (often a curious question). Do not repeat our videos or queued topics. Accuracy matters: no topics built on myths or clickbait."""
    ideas = claude.claude_json(config.ANTHROPIC_MODEL, f"You plan content for a YouTube channel about {channel['about']}.",
                        prompt, TopicIdeas, max_tokens=4000).ideas
    seen = {t.lower() for t in queued} | {v["title"].lower() for v in videos}
    return [i.model_dump() for i in ideas if i.topic.strip() and i.topic.lower() not in seen][:count]


def youtube_stats(video_ids: list[str], retention_for: list[str] | tuple = ()) -> tuple[dict, list[str]]:
    """Views, likes and comments (YouTube Data API) plus watch time and average view duration (YouTube
    Analytics API, which lags a day or two) for your uploads, and the audience-retention curve for the videos
    in `retention_for`. Returns ({video id: stats}, notes)."""
    from googleapiclient.discovery import build
    creds = youtube_credentials(interactive=False)
    youtube = build("youtube", "v3", credentials=creds)
    out: dict[str, dict] = {}
    notes: list[str] = []
    for k in range(0, len(video_ids), 50):
        resp = youtube.videos().list(part="statistics,contentDetails,snippet",
                                     id=",".join(video_ids[k:k + 50])).execute()
        for item in resp.get("items", []):
            st = item.get("statistics") or {}
            out[item["id"]] = {"views": int(st.get("viewCount", 0)), "likes": int(st.get("likeCount", 0)),
                               "comments": int(st.get("commentCount", 0)),
                               "seconds": iso_seconds((item.get("contentDetails") or {}).get("duration")),
                               "published": (item.get("snippet") or {}).get("publishedAt")}
    missing = [v for v in video_ids if v not in out]
    if missing:
        notes.append(f"{len(missing)} upload(s) were not found on YouTube (deleted?): {', '.join(missing)}")
    if ANALYTICS_SCOPE not in (getattr(creds, "scopes", None) or [ANALYTICS_SCOPE]):
        notes.append("Watch time needs one more permission than your saved login has. "
                     "Sign in again with: python pipeline.py --login")
        return out, notes
    try:
        analytics = build("youtubeAnalytics", "v2", credentials=creds)
        for k in range(0, len(video_ids), 200):
            resp = analytics.reports().query(
                ids="channel==MINE", startDate="2005-02-14", endDate=datetime.now().strftime("%Y-%m-%d"),
                metrics="views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage",
                dimensions="video", filters="video==" + ",".join(video_ids[k:k + 200]),
                sort="-views", maxResults=200).execute()
            cols = [c["name"] for c in resp.get("columnHeaders", [])]
            for row in resp.get("rows") or []:
                r = dict(zip(cols, row))
                out.setdefault(r["video"], {}).update(minutes_watched=r.get("estimatedMinutesWatched"),
                                                      avg_view_seconds=r.get("averageViewDuration"),
                                                      avg_view_percent=r.get("averageViewPercentage"))
    except Exception as e:   # usually: the YouTube Analytics API is not enabled in the Google Cloud project
        notes.append(f"Watch time is unavailable ({str(e)[:200]}). Enable the YouTube Analytics API in your "
                     "Google Cloud project (next to the YouTube Data API v3).")
        return out, notes
    for vid in retention_for:
        try:
            curve = retention_curve(analytics, vid)
            if curve:
                out.setdefault(vid, {})["retention"] = curve
        except Exception as e:   # new or little-watched videos have no retention data yet
            notes.append(f"No audience retention for {vid} yet ({str(e)[:120]})")
    return out, notes


# ----------------------------------------------------------------------------
# Orchestration
# ----------------------------------------------------------------------------
def settings_problems() -> list[str]:
    """Sound and voice settings that are out of range (shared by the CLI preflight and the web UI)."""
    problems = []
    if config.MUSIC_PATH and not config.MUSIC_PATH.exists():
        problems.append(f"MUSIC_PATH points to {config.MUSIC_PATH}, which does not exist "
                        "(fix the path, or leave MUSIC_PATH empty for narration only)")
    elif config.MUSIC_PATH and config.MUSIC_PATH.is_dir() and not music_tracks():
        problems.append(f"MUSIC_PATH is the folder {config.MUSIC_PATH}, which has no music files "
                        f"({', '.join(e[1:] for e in MUSIC_EXTS)})")
    if not 0 < config.MUSIC_VOLUME <= 0.5:
        problems.append(f"MUSIC_VOLUME is {config.MUSIC_VOLUME:g}; use a value above 0 and up to 0.5, e.g. 0.10")
    if config.VOICE_TONE not in config.VOICE_TONES:
        problems.append(f"VOICE_TONE is '{config.VOICE_TONE}'; use one of: {', '.join(config.VOICE_TONES)}")
    for name, value in (("VOICE_STABILITY", config.VOICE_STABILITY), ("VOICE_SIMILARITY", config.VOICE_SIMILARITY),
                        ("VOICE_STYLE", config.VOICE_STYLE)):
        if not 0 <= value <= 1:
            problems.append(f"{name} is {value:g}; use a value from 0 to 1")
    if not 0.7 <= config.VOICE_SPEED <= 1.2:
        problems.append(f"VOICE_SPEED is {config.VOICE_SPEED:g}; ElevenLabs accepts 0.7 to 1.2")
    if config.CROSSFADE < 0 or config.CROSSFADE > 2:
        problems.append(f"CROSSFADE is {config.CROSSFADE:g}; use 0 (hard cuts) up to 2 seconds")
    if config.SHOT_SECONDS and not 4 <= config.SHOT_SECONDS <= 60:
        problems.append(f"SHOT_SECONDS is {config.SHOT_SECONDS:g}; use 0 (one shot per scene) or 4 to 60 seconds")
    if config.AUTO_PICK not in ("off", "rank", "auto"):
        problems.append(f"AUTO_PICK is '{config.AUTO_PICK}'; use off, rank or auto")
    if config.AI_VISUALS not in ("off", "images", "images_and_video"):
        problems.append(f"AI_VISUALS is '{config.AI_VISUALS}'; use off, images or images_and_video")
    if config.AI_IMAGE_COST < 0 or config.AI_VIDEO_COST < 0:
        problems.append("AI_IMAGE_COST and AI_VIDEO_COST cannot be negative")
    for name, model in (("AI_IMAGE_MODEL", config.AI_IMAGE_MODEL), ("AI_VIDEO_MODEL", config.AI_VIDEO_MODEL)):
        if not re.fullmatch(r"[a-z0-9][a-z0-9._/-]{2,120}", model):
            problems.append(f"{name} '{model}' does not look like a fal.ai model id (e.g. fal-ai/flux/dev)")
    bad_langs = [c for c in config.CAPTION_LANGUAGES if c not in channels.LANGUAGES]
    if bad_langs:
        problems.append(f"CAPTION_LANGUAGES has unknown codes ({', '.join(bad_langs)}); use: {', '.join(channels.LANGUAGES)}")
    unknown = [p for p in config.VISUAL_PROVIDERS if p not in visuals.PROVIDERS]
    if unknown:
        problems.append(f"VISUAL_PROVIDERS has unknown names ({', '.join(unknown)}); use: {', '.join(visuals.PROVIDERS)}")
    return problems


def preflight(upload_enabled: bool, unattended: bool) -> None:
    problems = []
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            problems.append(f"{tool} is not installed or not on PATH")
    for name in ("ANTHROPIC_API_KEY", "ELEVENLABS_API_KEY", "ELEVENLABS_VOICE_ID"):
        if not os.getenv(name):
            problems.append(f"{name} is missing from .env")
    providers = visuals.stock_providers()
    if providers:
        common.log(f"Stock footage: {' and '.join(providers)}")
    else:
        common.log("Note: neither PEXELS_API_KEY nor PIXABAY_API_KEY is set, so only NASA images will be used")
    problems += settings_problems()
    if not problems:
        duck = ", ducked under speech" if config.MUSIC_DUCKING else ""
        level = f" {-20 * math.log10(config.MUSIC_VOLUME):.0f} dB below the voice{duck}" if config.MUSIC_PATH else ""
        common.log(f"Sound: voice tone {config.VOICE_TONE}, music: {describe_default_music()}{level}")
    if upload_enabled:
        if unattended:
            try:
                youtube_credentials(interactive=False)  # fail now, before any money is spent on narration
            except Exception as e:
                problems.append(str(e))
        elif not config.YT_CLIENT_SECRETS.exists() and not config.YT_TOKEN.exists():
            problems.append(f"{config.YT_CLIENT_SECRETS} not found (needed for YouTube upload)")
    if problems:
        sys.exit("Setup problems:\n- " + "\n- ".join(problems))


def create_script(project: Path, topic: str | None, args) -> dict:
    """Write the script (or take yours from --script-file), fact-check it and save it with review notes."""
    script_file = getattr(args, "script_file", None)
    channel = channels.get_channel(getattr(args, "channel", None) or common.load_meta(project).get("channel"))
    meta = dict(common.load_meta(project), channel=channel["id"])
    if script_file:
        if not topic:
            sys.exit("--script-file needs a title: add --title \"Your video title\"")
        common.log(f"Using your script from {script_file} (channel: {channel['name']})")
        script = writer.script_from_text(topic, Path(script_file).read_text(encoding="utf-8"), suggest=True, channel=channel)
        common.save_meta(project, dict(meta, topic=topic, source="manual", created=datetime.now().isoformat()))
    else:
        if not topic:
            sys.exit("No script.json in this project and no topic given.")
        common.log(f"Writing script: {topic} (channel: {channel['name']})")
        common.save_meta(project, dict(meta, topic=meta.get("topic") or topic))
        script = writer.write_script(topic, args.minutes, writer.previous_titles(project, channel_id=channel["id"]), channel=channel)
    common.log("Fact-checking")
    check = writer.fact_check(script, project, channel=channel)
    common.save_json(project / "factcheck.json", check)
    if args.yes:
        n = writer.apply_fixes(script, check)
        common.log(f"Applied {n} fact-check fix(es) automatically")
    common.save_json(project / "script.json", script)
    review = writer.write_review(project, script, check)
    words, chars = writer.narration_stats(script)
    common.log(f"Narration: {words} words, {chars} characters. Review notes: {review}")
    return script


def process(project: Path, topic: str | None, args) -> None:
    project.mkdir(parents=True, exist_ok=True)
    script_path = project / "script.json"
    common.log(f"Project: {project}")

    if script_path.exists():
        script = common.load_json(script_path)
        common.log("Using existing script.json")
    else:
        script = create_script(project, topic, args)

    approved = project / ".approved"
    if not approved.exists():
        if not args.yes:
            check = common.load_json(project / "factcheck.json") if (project / "factcheck.json").exists() else {}
            if check.get("issues"):
                answer = input(f"\nThe fact-checker flagged {len(check['issues'])} issue(s) (see review.md). "
                               "Apply its suggested fixes? [y/N] ").strip().lower()
                if answer == "y":
                    common.log(f"Applied {writer.apply_fixes(script, check)} fix(es)")
                    common.save_json(script_path, script)
            input(f"\nReview {project / 'review.md'} and edit {script_path} if needed.\n"
                  "Press Enter to continue, or Ctrl+C to stop... ")
            script = common.load_json(script_path)  # pick up your edits
        approved.touch()

    timeline = voice.make_voiceover(project, script)
    assets = visuals.gather_visuals(project, script, timeline)
    assemble(project, timeline, assets, script)
    write_srt(project, script, timeline)
    writer.ensure_chapters(project, script, timeline)
    make_thumbnail(project, script, timeline, assets)

    if args.no_upload:
        common.log("Done (upload skipped).")
        return
    uploaded = project / "youtube.json"
    if uploaded.exists():
        common.log(f"Already uploaded: {common.load_json(uploaded)['url']}")
        return
    video_id = upload(project, script, assets, args)
    common.save_json(uploaded, {"video_id": video_id, "url": f"https://youtu.be/{video_id}",
                         "uploaded_at": datetime.now().isoformat()})
    if config.CAPTION_LANGUAGES:
        try:
            upload_translations(project, script, assets, config.CAPTION_LANGUAGES, interactive=not args.yes)
        except Exception as e:   # the video itself is uploaded; translations can be added later
            common.log(f"Translations not added ({type(e).__name__}: {str(e)[:200]})")
    common.log("All done. The video is private/scheduled: watch it in YouTube Studio before it goes public.")


# ----------------------------------------------------------------------------
# Topic queue (unattended runs)
# ----------------------------------------------------------------------------
def next_topic(path: Path) -> str | None:
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.strip().startswith("#"):
            return line.strip()
    return None


def move_topic(path: Path, topic: str, suffix: str, note: str = "") -> None:
    """Remove a topic from the queue file and append it to <queue>_<suffix>.txt with today's date."""
    lines = path.read_text(encoding="utf-8").splitlines()
    lines = [l for l in lines if l.strip() != topic]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with open(path.with_name(f"{path.stem}_{suffix}.txt"), "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d}\t{topic}" + (f"\t{note}" if note else "") + "\n")


def record_failure(project: Path, error: BaseException) -> int:
    project.mkdir(parents=True, exist_ok=True)
    path = project / "attempts.json"
    data = common.load_json(path) if path.exists() else {"count": 0, "errors": []}
    data["count"] += 1
    data["errors"].append(f"{datetime.now():%Y-%m-%d %H:%M} {type(error).__name__}: {str(error)[:300]}")
    common.save_json(path, data)
    return data["count"]


def run_from_topics_file(args) -> None:
    topic = next_topic(args.topics_file)
    if not topic:
        common.log("No topics left in the file.")
        return
    project = config.PROJECTS_DIR / common.slugify(topic)
    try:
        process(project, topic, args)
    except Exception as e:
        n = record_failure(project, e)
        if n >= config.MAX_ATTEMPTS:
            note = f"{type(e).__name__}: {str(e)[:200]}".replace("\n", " ")
            move_topic(args.topics_file, topic, "failed", note)
            common.log(f"'{topic}' failed {n} times and was moved to {args.topics_file.stem}_failed.txt")
        else:
            common.log(f"'{topic}' failed (attempt {n} of {config.MAX_ATTEMPTS}). It stays in the queue and resumes next run.")
        raise
    (project / "attempts.json").unlink(missing_ok=True)
    move_topic(args.topics_file, topic, "done")


def main() -> None:
    p = argparse.ArgumentParser(description="Faceless science video pipeline")
    p.add_argument("topic", nargs="?", help="Video topic, e.g. 'Why is Mars red?'")
    p.add_argument("--project", type=Path, help="Resume an existing project folder")
    p.add_argument("--topics-file", type=Path, help="Take the next topic from this file (for scheduling)")
    p.add_argument("--minutes", type=float, default=6, help="Target video length (default 6)")
    p.add_argument("--script-file", type=Path,
                   help="Use your own narration from a text file (blank lines separate scenes) instead of writing one")
    p.add_argument("--title", help="Video title, used with --script-file")
    p.add_argument("--channel", help="Channel id from channels.json (default: the default channel)")
    p.add_argument("--yes", action="store_true", help="Unattended: auto-apply fact-check fixes, skip review pause")
    p.add_argument("--no-upload", action="store_true", help="Build the video but don't upload")
    p.add_argument("--privacy", choices=["private", "unlisted", "public"], default="private")
    p.add_argument("--publish-at", help="Schedule publish time, ISO 8601 UTC, e.g. 2026-11-05T15:00:00Z")
    p.add_argument("--synthetic", action="store_true",
                   help="Tick YouTube's altered/synthetic content disclosure (use if you add realistic AI visuals)")
    p.add_argument("--login", action="store_true", help="Sign in to YouTube in the browser, save the login, and exit")
    args = p.parse_args()

    if args.login:
        youtube_credentials(interactive=True, force=True)
        common.log(f"YouTube login saved to {config.YT_TOKEN}")
        return
    if args.channel and args.channel not in {c["id"] for c in channels.load_channels()["channels"]}:
        p.error(f"Unknown channel '{args.channel}'; channels: "
                f"{', '.join(c['id'] for c in channels.load_channels()['channels'])}")
    preflight(upload_enabled=not args.no_upload, unattended=args.yes)

    if args.topics_file:
        run_from_topics_file(args)
    elif args.script_file:
        title = args.title or args.topic
        if not title:
            p.error('--script-file needs --title "Your video title"')
        process(args.project or config.PROJECTS_DIR / common.slugify(title), title, args)
    elif args.project:
        process(args.project, args.topic, args)
    elif args.topic:
        process(config.PROJECTS_DIR / common.slugify(args.topic), args.topic, args)
    else:
        p.error("Give a topic, --project or --topics-file")


# ----------------------------------------------------------------------------
# The steps live in the videogen package. Their names still work as pipeline.<name>, as webui.py and the
# tests use them: reading one gives its module's current value, and setting one (a test's fake, say) sets
# it on the module that defines it, so every caller sees the change.
# ----------------------------------------------------------------------------
MODULES = (config, common, claude, channels, writer, voice, visuals)


class _Pipeline(types.ModuleType):
    """This module's type: a property for each name of the videogen modules, reading and setting it there."""


def _forward(module: types.ModuleType, name: str) -> property:
    return property(lambda self: getattr(module, name), lambda self, value: setattr(module, name, value))


for _module in MODULES:
    for _name in vars(_module):
        if not _name.startswith("__") and _name not in globals() and not hasattr(_Pipeline, _name):
            setattr(_Pipeline, _name, _forward(_module, _name))
del _module, _name
sys.modules[__name__].__class__ = _Pipeline


if __name__ == "__main__":
    main()
