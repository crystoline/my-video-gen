#!/usr/bin/env python3
"""
Faceless science / Earth / astronomy video pipeline.

  topic -> script (Claude) -> fact-check (Claude + web search) -> your review
        -> voiceover (ElevenLabs) -> visuals (NASA Image Library + Pexels/Pixabay stock)
        -> render (FFmpeg) -> captions + thumbnail -> YouTube upload (private by default)

Every topic gets its own folder under projects/. Each step saves its output there,
so if anything fails you can simply re-run the same command and it resumes.

The steps are in the videogen package (videogen/): writer, voice, visuals, render and youtube, with
config, common, costs, claude and channels. This file is the command line and runs them in order.

Usage:
  python pipeline.py "Why is Mars red?"
  python pipeline.py "How do auroras form?" --minutes 8 --publish-at 2026-11-05T15:00:00Z
  python pipeline.py --project projects/why-is-mars-red          # resume a project
  python pipeline.py --topics-file topics.txt --yes              # unattended (cron)
"""

from __future__ import annotations

import argparse
import math
import os
import re
import shutil
import sys
import types
from datetime import datetime
from pathlib import Path

from videogen import config, common, costs, claude, channels, writer, voice, visuals, render, youtube, auto, editor, compose, library, instagram, smoke, assistant, drawing, chart, scene3d, series, sized


# ----------------------------------------------------------------------------
# Orchestration
# ----------------------------------------------------------------------------
def settings_problems() -> list[str]:
    """Sound and voice settings that are out of range (shared by the CLI preflight and the web UI)."""
    problems = []
    if config.MUSIC_PATH and not config.MUSIC_PATH.exists():
        problems.append(f"MUSIC_PATH points to {config.MUSIC_PATH}, which does not exist "
                        "(fix the path, or leave MUSIC_PATH empty for narration only)")
    elif config.MUSIC_PATH and config.MUSIC_PATH.is_dir() and not render.music_tracks():
        problems.append(f"MUSIC_PATH is the folder {config.MUSIC_PATH}, which has no music files "
                        f"({', '.join(e[1:] for e in render.MUSIC_EXTS)})")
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
    if not common.SPEECH_PAUSE_MIN <= config.VOICE_PAUSE <= common.SPEECH_PAUSE_MAX:
        problems.append(f"VOICE_PAUSE is {config.VOICE_PAUSE:g}; use {common.SPEECH_PAUSE_MIN:g} to "
                        f"{common.SPEECH_PAUSE_MAX:g} seconds (how long a [pause] in a narration lasts)")
    if config.VOICE_PACE_LIMIT and not 10 <= config.VOICE_PACE_LIMIT <= 100:
        problems.append(f"VOICE_PACE_LIMIT is {config.VOICE_PACE_LIMIT:g}; use 10 to 100 (percent faster than the "
                        "video's usual pace that names a scene as read too fast), or 0 to switch the check off")
    if not 0.7 <= config.KIDS_VOICE_SPEED <= 1.2:
        problems.append(f"KIDS_VOICE_SPEED is {config.KIDS_VOICE_SPEED:g}; use 0.7 to 1.2 (1 reads at the usual pace)")
    for name, values in (("KIDS_VOICE", [config.KIDS_VOICE]), ("CHARACTER_VOICES", config.CHARACTER_VOICES)):
        for value in values:
            try:
                channels.clean_voice(value)
            except ValueError as e:
                problems.append(f"{name} has {value[:40]!r}, which is not a voice ({e})")
    if config.CROSSFADE < 0 or config.CROSSFADE > 2:
        problems.append(f"CROSSFADE is {config.CROSSFADE:g}; use 0 (hard cuts) up to 2 seconds")
    if not 0 <= config.SCENE_PAUSE <= 3:
        problems.append(f"SCENE_PAUSE is {config.SCENE_PAUSE:g}; use 0 to 3 seconds")
    if not 0 <= config.END_PAUSE <= 10:
        problems.append(f"END_PAUSE is {config.END_PAUSE:g}; use 0 (no ending) to 10 seconds")
    if config.TRANSITION not in config.TRANSITIONS:
        problems.append(f"TRANSITION is '{config.TRANSITION}'; use one of: {', '.join(config.TRANSITIONS)}")
    if config.SHOT_SECONDS and not 4 <= config.SHOT_SECONDS <= 60:
        problems.append(f"SHOT_SECONDS is {config.SHOT_SECONDS:g}; use 0 (no limit: one picture can fill a scene) or 4 to 60 seconds")
    if config.AUTO_PICK not in ("off", "rank", "auto"):
        problems.append(f"AUTO_PICK is '{config.AUTO_PICK}'; use off, rank or auto")
    if config.AI_VISUALS not in ("off", "images", "images_and_video"):
        problems.append(f"AI_VISUALS is '{config.AI_VISUALS}'; use off, images or images_and_video")
    if config.AI_IMAGE_SIZE not in visuals.AI_IMAGE_SIZES:
        problems.append(f"AI_IMAGE_SIZE is '{config.AI_IMAGE_SIZE}'; use video (a scene's AI picture as large as the "
                        "video) or usual (the model's usual size and price)")
    if not 0 <= config.AUTO_AI_IMAGES <= 20 or not 0 <= config.AUTO_AI_CLIPS <= 10:
        problems.append("AUTO_AI_IMAGES must be 0 to 20 and AUTO_AI_CLIPS 0 to 10 (what preparing a video may spend on)")
    if not 5 <= config.EDITOR_REVISIONS <= 500:
        problems.append(f"EDITOR_REVISIONS is {config.EDITOR_REVISIONS}; keep 5 to 500 revisions of a timeline")
    if not 240 <= config.EDITOR_PROXY_HEIGHT <= 1080:
        problems.append(f"EDITOR_PROXY_HEIGHT is {config.EDITOR_PROXY_HEIGHT}; use 240 to 1080 pixels")
    if config.ASSISTANT not in ("on", "off"):
        problems.append(f"ASSISTANT is '{config.ASSISTANT}'; use on or off")
    if config.ASSISTANT_EFFORT not in ("low", "medium", "high"):
        problems.append(f"ASSISTANT_EFFORT is '{config.ASSISTANT_EFFORT}'; use low, medium or high")
    if not 1 <= config.ASSISTANT_MAX_STEPS <= 40:
        problems.append(f"ASSISTANT_MAX_STEPS is {config.ASSISTANT_MAX_STEPS}; allow 1 to 40 tool calls per turn")
    if not config.ASSISTANT_MODEL.startswith("claude-"):
        problems.append(f"ASSISTANT_MODEL is '{config.ASSISTANT_MODEL}'; use a Claude model id such as claude-opus-5-5")
    if not 1 <= config.EDITOR_CHUNK_SECONDS <= 30:
        problems.append(f"EDITOR_CHUNK_SECONDS is {config.EDITOR_CHUNK_SECONDS:g}; use 1 to 30 seconds")
    if not 0 <= config.EDITOR_DUCK_DB <= editor.MAX_DUCK:
        problems.append(f"EDITOR_DUCK_DB is {config.EDITOR_DUCK_DB:g}; use 0 (no ducking) to {editor.MAX_DUCK} dB")
    if config.INSTAGRAM_API not in ("instagram", "facebook"):
        problems.append(f"INSTAGRAM_API is '{config.INSTAGRAM_API}'; use instagram (Instagram Login) or facebook (Facebook Login for Business)")
    if config.INSTAGRAM_UPLOAD not in ("auto", "resumable", "link"):
        problems.append(f"INSTAGRAM_UPLOAD is '{config.INSTAGRAM_UPLOAD}'; use auto, resumable (from this computer) or link (through fal.ai's storage)")
    if not re.fullmatch(r"v\d{1,3}\.\d{1,2}", config.INSTAGRAM_API_VERSION):
        problems.append(f"INSTAGRAM_API_VERSION is '{config.INSTAGRAM_API_VERSION}'; use Meta's form, e.g. v27.0")
    if config.LIBRARY_DIR.exists() and not config.LIBRARY_DIR.is_dir():
        problems.append(f"LIBRARY_DIR points to {config.LIBRARY_DIR}, which is a file, not a folder")
    if not 1 <= config.AI_TAKES <= visuals.MAX_AI_TAKES:
        problems.append(f"AI_TAKES is {config.AI_TAKES}; use 1 (one image, no pick) to {visuals.MAX_AI_TAKES} takes per AI scene")
    if min(config.AI_IMAGE_COST, config.AI_VIDEO_COST, config.AI_ANIMATE_COST, config.AI_REMOVE_BG_COST, config.AI_MODEL3D_COST) < 0:
        problems.append("AI_IMAGE_COST, AI_VIDEO_COST, AI_ANIMATE_COST, AI_REMOVE_BG_COST and AI_MODEL3D_COST cannot be negative")
    if not 256 <= config.CHARACTER_SIZE <= 2048:
        problems.append(f"CHARACTER_SIZE is {config.CHARACTER_SIZE}; use 256 to 2048 pixels (the longer side of a drawn character)")
    if config.VOICE_TIMINGS not in ("exact", "even"):
        problems.append(f"VOICE_TIMINGS is '{config.VOICE_TIMINGS}'; use exact (heard by speech-to-text) or even "
                        "(spread over the clip)")
    if not 4 <= config.SCENE3D_SAMPLES <= 64:
        problems.append(f"SCENE3D_SAMPLES is {config.SCENE3D_SAMPLES}; use 4 to 64 passes over each frame of a 3D render")
    if config.SCENE3D_STEP not in (1, 2):
        problems.append(f"SCENE3D_STEP is {config.SCENE3D_STEP}; use 1 (every frame) or 2 (every second frame, shown twice)")
    if config.OUTPUT_SIZE not in config.SIZE_LEVELS:
        problems.append(f"OUTPUT_SIZE is '{config.OUTPUT_SIZE}'; use 1080p, 1440p or 4k (the size a scripted video is made at)")
    if config.SCENE3D_LEVEL not in scene3d.LEVELS:
        problems.append(f"SCENE3D_LEVEL is '{config.SCENE3D_LEVEL}'; use standard or high (a final 3D render's level)")
    if config.SCENE3D_FINISH not in scene3d.FINISHES:
        problems.append(f"SCENE3D_FINISH is '{config.SCENE3D_FINISH}'; use one of {', '.join(scene3d.FINISHES)} (the soft look's finish)")
    if not 1 <= config.SCENE3D_STALL <= 60:
        problems.append(f"SCENE3D_STALL is {config.SCENE3D_STALL:g}; use 1 to 60 minutes without a sign of Blender")
    if not 0 <= config.SCENE3D_CARD_MINUTES <= 120:
        problems.append(f"SCENE3D_CARD_MINUTES is {config.SCENE3D_CARD_MINUTES:g}; use 0 to 120 minutes (0 = every 3D render waits for Confirm)")
    if config.KOKORO_ENGINE not in ("fal", "local"):
        problems.append(f"KOKORO_ENGINE is '{config.KOKORO_ENGINE}'; use fal (through fal.ai) or local (on this computer)")
    elif voice.kokoro_local() and not voice.kokoro_local_status()["ready"]:
        problems.append(f"KOKORO_ENGINE is local, but {voice.kokoro_local_status()['problem']}")
    if config.MINIMAX_COST_PER_1K < 0 or config.KOKORO_COST_PER_1K < 0 or config.FAL_STT_COST_PER_MIN < 0:
        problems.append("MINIMAX_COST_PER_1K, KOKORO_COST_PER_1K and FAL_STT_COST_PER_MIN cannot be negative")
    if not 0 <= config.ELEVENLABS_COST_PER_1K <= 5:
        problems.append(f"ELEVENLABS_COST_PER_1K is {config.ELEVENLABS_COST_PER_1K:g}; use the price of 1,000 characters "
                        "in USD (e.g. 0.22), or 0 to count characters only")
    for name, model in (("AI_IMAGE_MODEL", config.AI_IMAGE_MODEL), ("AI_VIDEO_MODEL", config.AI_VIDEO_MODEL),
                        ("AI_ANIMATE_MODEL", config.AI_ANIMATE_MODEL), ("AI_REMOVE_BG_MODEL", config.AI_REMOVE_BG_MODEL),
                        ("AI_MODEL3D_MODEL", config.AI_MODEL3D_MODEL),
                        ("MINIMAX_MODEL", config.MINIMAX_MODEL), ("FAL_STT_MODEL", config.FAL_STT_MODEL)):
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
    # The default channel's voice says which keys narration needs: fal.ai's for MiniMax and Kokoro
    speaks_in = channels.channel_voice(channels.get_channel())
    provider = channels.parse_voice(speaks_in["id"])[0]
    if voice.speaks_here(provider):   # (TASK-099) Kokoro on this computer needs no voice key, only its files
        keys = ("ANTHROPIC_API_KEY",)
        if not voice.kokoro_local_status()["ready"]:
            problems.append(voice.kokoro_local_status()["problem"])
    else:
        keys = ("ANTHROPIC_API_KEY", "FAL_KEY") if provider in voice.FAL_VOICES else \
            ("ANTHROPIC_API_KEY", "ELEVENLABS_API_KEY") + (() if speaks_in["id"] else ("ELEVENLABS_VOICE_ID",))
    for name in keys:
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
        common.log(f"Sound: voice tone {config.VOICE_TONE}, music: {render.describe_default_music()}{level}")
    if upload_enabled:
        if unattended:
            try:
                youtube.youtube_credentials(interactive=False)  # fail now, before any money is spent on narration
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
    writer.add_direction(script)   # transitions and picture motion (CLAUDE_DIRECTION)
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
    """Make (or finish) one video, charging its paid calls to it, then say what it has cost so far."""
    project.mkdir(parents=True, exist_ok=True)
    try:
        with costs.charged_to(project):
            run_steps(project, topic, args)
    finally:
        spent = costs.describe_costs(costs.cost_summary(costs.load_costs(project)))
        if spent:
            common.log(f"Spent on this video so far: {spent}")


def run_steps(project: Path, topic: str | None, args) -> None:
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
    render.assemble(project, timeline, assets, script)
    render.write_srt(project, script, timeline)
    writer.ensure_chapters(project, script, timeline)
    render.make_thumbnail(project, script, timeline, assets)

    if args.no_upload:
        common.log("Done (upload skipped).")
        return
    uploaded = project / "youtube.json"
    if uploaded.exists():
        common.log(f"Already uploaded: {common.load_json(uploaded)['url']}")
        return
    video_id = youtube.upload(project, script, assets, args)
    common.save_json(uploaded, {"video_id": video_id, "url": f"https://youtu.be/{video_id}",
                         "uploaded_at": datetime.now().isoformat()})
    if config.CAPTION_LANGUAGES:
        try:
            youtube.upload_translations(project, script, assets, config.CAPTION_LANGUAGES, interactive=not args.yes)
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
    p.add_argument("--kids", action=argparse.BooleanOptionalAction, default=None,
                   help="YouTube's \"made for kids\" (default: yes for a video for ages 4 to 12, from its age range)")
    p.add_argument("--login", action="store_true", help="Sign in to YouTube in the browser, save the login, and exit")
    p.add_argument("--smoke", action="store_true",
                   help="Check the services live with one smallest call to each: prints the plan and its price; "
                        "with --yes makes the calls (a fraction of a cent) and exits")
    p.add_argument("--only", help="With --smoke: only these checks, comma-separated "
                                  "(claude, fal, narrate, transcribe, youtube, instagram)")
    args = p.parse_args()

    if args.login:
        youtube.youtube_credentials(interactive=True, force=True)
        common.log(f"YouTube login saved to {config.YT_TOKEN}")
        return
    if args.smoke:
        sys.exit(smoke.smoke_main(args.yes, args.only))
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
MODULES = (config, common, costs, claude, channels, writer, voice, visuals, render, youtube, auto, editor, compose, library, instagram, smoke, assistant, drawing, chart, scene3d, series, sized)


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
