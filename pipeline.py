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
import math
import os
import re
import shutil
import sys
import types
from datetime import datetime
from pathlib import Path
from typing import List

from pydantic import BaseModel, ConfigDict, Field

from videogen import config, common, claude, channels, writer, voice, visuals, render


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
    s = render.short_settings(project, script, common.load_json(project / "timeline.json"))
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
        srt = render.write_translated_captions(project, script, timeline, lang)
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
        common.log(f"Sound: voice tone {config.VOICE_TONE}, music: {render.describe_default_music()}{level}")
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
MODULES = (config, common, claude, channels, writer, voice, visuals, render)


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
