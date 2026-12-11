"""YouTube: sign-in, uploading the video, its Short, captions and translations, then statistics, audience
retention and topic ideas from them.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import List

from pydantic import BaseModel, ConfigDict, Field

from . import config, common, claude, channels, writer, visuals, render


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


HASHTAG_LINE = re.compile(r"(?:#\w+\s*)+")


def split_hashtags(text: str) -> tuple[str, str]:
    """A description and its closing line of hashtags ('' when it has none). The app puts its own lines (chapters,
    credits, the AI note) between the two, so that the hashtags stay last, where YouTube's descriptions carry them."""
    text = (text or "").strip()
    body, _, last = text.rpartition("\n")
    if HASHTAG_LINE.fullmatch(last.strip()):
        return body.rstrip(), " ".join(last.split())
    return text, ""


def build_description(script: dict, assets: list[dict], timeline: list[dict] | None = None) -> str:
    credits = list(dict.fromkeys(v["credit"] for a in assets if a for v in [a, *(a.get("shots") or [])]
                                 if v and v.get("credit")))
    desc, hashtags = split_hashtags(clean_text(script.get("description", "")))
    chapters = writer.chapter_lines(script, timeline) if timeline else []
    if chapters:
        desc += "\n\nChapters:\n" + "\n".join(clean_text(line) for line in chapters)
    if credits:
        desc += "\n\nVisual credits:\n" + "\n".join(f"- {clean_text(c)}" for c in credits)
    desc += "\n\nNarration uses an AI-generated voice. Script researched and reviewed by the channel."
    if hashtags:   # (they stay whole: what is before them gives way)
        return desc[:4900 - len(hashtags) - 2].rstrip() + "\n\n" + hashtags
    return desc[:4900]


def trim_tags(tags: list[str], limit: int = 450) -> list[str]:
    out, total = [], 0
    for t in tags:
        t = clean_text(t).strip()
        if t and total + len(t) + 2 <= limit:
            out.append(t)
            total += len(t) + 2
    return out


def upload_status(args, assets: list | None = None, kids: bool = False) -> dict:
    synthetic = bool(args.synthetic) or visuals.uses_ai(assets or [])   # AI visuals are always disclosed
    status = {"privacyStatus": args.privacy, "selfDeclaredMadeForKids": bool(kids), "containsSyntheticMedia": synthetic}
    if args.publish_at:
        status["privacyStatus"] = "private"  # required by YouTube for scheduled videos
        status["publishAt"] = args.publish_at
    return status


def kids_flag(project: Path, args) -> bool:
    """YouTube's "made for kids" for an upload: as asked (the upload's box, --kids or --no-kids), else from the video's
    age range (yes under 13)."""
    kids = getattr(args, "kids", None)
    return channels.made_for_kids(project) if kids is None else bool(kids)


class UploadUncertain(RuntimeError):
    """The upload request was sent but YouTube's answer never came back: the video may or may not be there."""


def upload_file(youtube, path: Path, body: dict) -> str:
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
    request = youtube.videos().insert(part="snippet,status", body=body,
                                      media_body=MediaFileUpload(str(path), chunksize=-1, resumable=True))
    response = None
    while response is None:
        try:
            progress, response = request.next_chunk()
        except HttpError as e:
            if 400 <= int(getattr(getattr(e, "resp", None), "status", 0) or 0) < 500:
                raise   # the request was refused (quota, sign-in, a bad field): nothing was stored
            raise UploadUncertain(f"YouTube's answer did not come back ({e})") from e
        except Exception as e:   # the connection broke while the file was on its way
            raise UploadUncertain(f"YouTube's answer did not come back ({type(e).__name__}: {e})") from e
        if progress:
            common.log(f"  {int(progress.progress() * 100)}%")
    return response["id"]


def upload_media(youtube, path: Path, snippet: dict, status: dict) -> str:
    """Upload a video file with its snippet and status; shared by the video, the Short and the Editor's exports."""
    return upload_file(youtube, path, {"snippet": snippet, "status": status})


_VIDEO_ID = r"([A-Za-z0-9_-]{11})"


def video_id_from(text: str) -> str | None:
    """The video id in a YouTube link (youtu.be/ID, watch?v=ID, shorts/ID, live/ID, embed/ID) or a bare id."""
    text = (text or "").strip()
    m = re.search(rf"(?:youtu\.be/|[?&]v=|/shorts/|/live/|/embed/){_VIDEO_ID}(?![A-Za-z0-9_-])", text)
    if m:
        return m.group(1)
    return text if re.fullmatch(_VIDEO_ID, text) else None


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
        "status": upload_status(args, assets, kids_flag(project, args)),
    }
    common.log("Uploading to YouTube...")
    video_id = upload_media(youtube, project / "final.mp4", body["snippet"], body["status"])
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
            "status": upload_status(args, assets[s["first"]:s["last"] + 1], kids_flag(project, args))}
    common.log("Uploading the Short to YouTube...")
    video_id = upload_media(youtube, project / "short" / "short.mp4", body["snippet"], body["status"])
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
                               prompt, TopicIdeas, max_tokens=4000, task="topics").ideas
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
