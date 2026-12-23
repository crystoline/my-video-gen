"""YouTube: sign-in, uploading the video, its Short, captions and translations, then statistics, audience
retention and topic ideas from them.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import datetime, timedelta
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


# ---------------------------------------------------------------------------------------------------------------
# An upload in pieces (TASK-144, docs/HIDEF_PLAN.md D9). A video goes to YouTube in pieces over one upload that
# YouTube keeps open for a week. The upload's record is kept beside the file: its address at YouTube, the file and
# the details it was begun with and how far it is. So a break costs a piece at most: the same job tries again by
# itself, and a later attempt at the same file with the same details goes on from where it was. Only an upload
# that YouTube no longer knows, whose last piece was on its way when the answer failed to come, is uncertain as
# before.
# ---------------------------------------------------------------------------------------------------------------
UPLOAD_PIECE = 256 * 1024        # YouTube takes a file in pieces that are multiples of this
UPLOAD_PIECE_SECONDS = 15        # about how long one piece should take: progress that often, little sent twice
UPLOAD_FIRST_PIECES = 4          # the first piece where no upload's speed is known here: 1 MB
UPLOAD_MOST_PIECES = 128         # and the largest piece: 32 MB
UPLOAD_WAITS = (5, 15, 30, 60, 120, 300)   # seconds waited before each new try after a break (nine minutes in all)
UPLOAD_FIRST_WAITS = 3           # how many of them before an upload has begun: nothing is lost by saying so sooner
UPLOAD_KEPT_DAYS = 6             # an upload begun longer ago is not gone on with: YouTube forgets one after a week
SESSION_FILE = "upload_session.json"   # an upload's record, beside the file it sends
SPEED_FILE = "youtube_upload.json"     # beside the sign-in: how fast this computer's last upload went


class UploadUncertain(RuntimeError):
    """The upload request was sent but YouTube's answer never came back: the video may or may not be there."""


class UploadInterrupted(RuntimeError):
    """The upload broke off and can be gone on with: YouTube keeps what it was sent, and the upload's record is
    beside the file."""


def megabytes(n: float) -> str:
    """A number of bytes as a creator reads it: "640 KB", "12.4 MB", "1.35 GB"."""
    n = max(float(n or 0), 0)
    if n < 999_500:
        return f"{max(round(n / 1000), 1) if n else 0} KB"
    return f"{n / 1e6:.1f} MB" if n < 999.95e6 else f"{n / 1e9:.2f} GB"


def time_words(seconds: float, about: bool = True) -> str:
    """How long, in words: "under a minute", "about 14 minutes", "about 2 h 05 min" (`about` off: without the
    word)."""
    minutes = round(max(float(seconds or 0), 0) / 60)
    if minutes < 1:
        return "under a minute"
    words = f"{minutes} minute{'' if minutes == 1 else 's'}" if minutes < 60 else f"{minutes // 60} h {minutes % 60:02d} min"
    return f"about {words}" if about else words


def piece_size(speed: float | None) -> int:
    """The size of an upload's next piece for a speed in bytes a second: about UPLOAD_PIECE_SECONDS of it, in
    whole UPLOAD_PIECEs (one at least, UPLOAD_MOST_PIECES at most); with no speed known, UPLOAD_FIRST_PIECES."""
    if not speed or speed <= 0:
        return min(UPLOAD_FIRST_PIECES, UPLOAD_MOST_PIECES) * UPLOAD_PIECE
    return int(min(max(round(speed * UPLOAD_PIECE_SECONDS / UPLOAD_PIECE), 1), UPLOAD_MOST_PIECES)) * UPLOAD_PIECE


def speed_path() -> Path:
    return config.YT_TOKEN.with_name(SPEED_FILE)


def last_upload_speed() -> float | None:
    """The bytes a second of this computer's last upload to YouTube, or None when none was timed here."""
    try:
        speed = float(common.load_json(speed_path()).get("speed") or 0)
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    return speed if speed > 0 else None


def keep_upload_speed(sent: int, seconds: float) -> None:
    """Keep how fast an upload went (a piece of it at least), for the next one's estimate and its first piece."""
    if sent < UPLOAD_PIECE or seconds <= 0:
        return
    try:
        common.save_json(speed_path(), {"speed": round(sent / seconds, 1), "bytes": int(sent), "seconds": round(seconds, 1),
                                        "at": datetime.now().isoformat(timespec="seconds")})
    except OSError as e:   # (an estimate is not worth an upload)
        common.log(f"The upload's speed was not kept ({e})")


def session_path(path: Path) -> Path:
    return Path(path).with_name(SESSION_FILE)


def _body_sig(body: dict) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:20]


def upload_begun(path: Path, body: dict | None = None) -> dict | None:
    """The upload of this file that was begun and can be gone on with (its record beside the file), or None:
    there is none, it is of another file (the video was made again since), it was begun too long ago, or, where
    `body` is given, it was begun with other details than these."""
    path = Path(path)
    try:
        kept = common.load_json(session_path(path))
        if not (isinstance(kept, dict) and kept.get("uri") and kept.get("file") == render._file_sig(path)):
            return None
        if datetime.now() - datetime.fromisoformat(kept["started"]) > timedelta(days=UPLOAD_KEPT_DAYS):
            return None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return None if body is not None and kept.get("body") != _body_sig(body) else kept


def forget_upload(path: Path) -> None:
    session_path(path).unlink(missing_ok=True)


def upload_estimate(path: Path) -> dict:
    """What is said before a file is uploaded: its bytes, this computer's last upload speed in bytes a second and
    about how many seconds the upload takes at it (both None where no upload was timed here), and under "begun"
    the bytes YouTube has of an upload of it that can be gone on with (the seconds are then of the rest)."""
    path = Path(path)
    size = path.stat().st_size if path.is_file() else 0
    speed = last_upload_speed()
    kept = upload_begun(path) if size else None
    sent = min(int(kept.get("sent") or 0), size) if kept else 0
    out = {"bytes": size, "speed": speed, "seconds": round((size - sent) / speed) if speed and size else None}
    if kept:
        out["begun"] = {"sent": sent, "started": kept.get("started")}
    return out


def upload_words(path: Path) -> str:
    """The estimate as the log and the browser say it: "12.4 MB: about 14 minutes at the last upload's speed
    (15 KB a second)", "12.4 MB" where no upload was timed here, and "7.2 MB of 12.4 MB still to send: about 8
    minutes at …" for a file whose upload broke off and can be gone on with."""
    est = upload_estimate(path)
    sent = (est.get("begun") or {}).get("sent") or 0
    what = megabytes(est["bytes"]) if not sent else f"{megabytes(est['bytes'] - sent)} of {megabytes(est['bytes'])} still to send"
    if not est["speed"]:
        return what
    return f"{what}: {time_words(est['seconds'])} at the last upload's speed ({megabytes(est['speed'])} a second)"


def _pieces(path: Path, piece: int, before):
    """The file as the Google library sends it, in pieces whose size may change from one to the next;
    `before()` is called before each piece is read (the upload's address is known by then). A piece is read
    whole into memory: the library sends a request again by itself when a connection had gone stale, and a
    piece read from the open file would be empty the second time."""
    from googleapiclient.http import MediaFileUpload

    class Pieces(MediaFileUpload):
        def chunksize(self):
            return self.piece

        def has_stream(self):
            return False

        def getbytes(self, begin, length):
            before()
            return super().getbytes(begin, length)

    media = Pieces(str(path), chunksize=piece, resumable=True)
    media.piece = piece
    return media


def upload_file(youtube, path: Path, body: dict, progress=None) -> str:
    """Send a video file to YouTube with its details and answer with the video's id. The file goes in pieces of
    about UPLOAD_PIECE_SECONDS each; `progress("Uploading to YouTube", percent, 100, detail)` is told when it
    begins and after every piece (the detail: "5.2 MB of 12.4 MB, about 8 minutes left"). When the connection
    breaks, YouTube is asked how far the upload is and it goes on from there, after each of UPLOAD_WAITS; when it
    stays broken the upload's record stays beside the file and UploadInterrupted is raised: the next call with
    the same file and details goes on. A request YouTube refuses is raised as it is (nothing was stored).
    UploadUncertain is raised only when YouTube no longer knows an upload whose last piece was on its way."""
    from googleapiclient.errors import HttpError
    path = Path(path)
    size = path.stat().st_size
    kept = upload_begun(path, body)
    began = (kept or {}).get("started") or datetime.now().isoformat(timespec="seconds")
    # This call's own count: the bytes it sent and the seconds they took (waits and questions left out), the
    # percent last told, whether the file's last piece was on its way at a break, and the piece being sent
    run = {"sent": 0, "seconds": 0.0, "pct": None, "finishing": bool((kept or {}).get("finishing")), "request": None, "piece": None}
    at = lambda: min(int(getattr(run["request"], "resumable_progress", 0) or 0), size)   # noqa: E731

    def speed() -> float | None:
        return run["sent"] / run["seconds"] if run["sent"] and run["seconds"] > 0 else None

    def keep() -> None:
        """The upload's record as it is now, written at every break and before each piece is read."""
        uri = getattr(run["request"], "resumable_uri", None)
        if uri:
            common.save_json(session_path(path), {
                "uri": uri, "file": render._file_sig(path), "body": _body_sig(body), "size": size, "sent": at(),
                "started": began, "updated": datetime.now().isoformat(timespec="seconds"),
                "finishing": run["finishing"], "speed": speed() or (kept or {}).get("speed")})

    def reading() -> None:   # (the library is about to read a piece: where it begins, and when)
        keep()
        run["piece"] = (at(), time.monotonic())

    def report(sent: int) -> None:
        pct = min(int(100 * sent / size), 100) if size else 100
        left = f", {time_words((size - sent) / speed())} left" if speed() and sent < size else ""
        detail = f"{megabytes(sent)} of {megabytes(size)}{left}"
        if progress:
            progress("Uploading to YouTube", pct, 100, detail)
        elif pct != run["pct"]:
            common.log(f"  {pct}% ({detail})")
        run["pct"] = pct

    media = _pieces(path, piece_size((kept or {}).get("speed") or last_upload_speed()), reading)
    begin = lambda: youtube.videos().insert(part="snippet,status", body=body, media_body=media)   # noqa: E731
    try:
        request = run["request"] = begin()
        if kept:
            request.resumable_uri, request.resumable_progress = kept["uri"], min(int(kept.get("sent") or 0), size)
            request._in_error_state = True   # (the library's own way: it asks YouTube how far the upload is first)
            common.log(f"Going on with the upload begun {began.replace('T', ' at ')}: "
                       f"{megabytes(at())} of {megabytes(size)} was sent")
        else:
            common.log(f"Sending {upload_words(path)}")
        report(at())
        tries, again, refused = 0, False, False
        while True:
            run["piece"] = error = response = None
            try:
                _status, response = request.next_chunk()
            except Exception as e:
                # (judged after the call: the request that begins an upload and its first piece are one call)
                known = bool(getattr(request, "resumable_uri", None))
                code = int(getattr(getattr(e, "resp", None), "status", 0) or 0) if isinstance(e, HttpError) else 0
                uncertain = UploadUncertain("YouTube's answer did not come back when the last piece was sent, and "
                                            f"it no longer takes the upload ({e})")
                if known and code in (404, 410):   # YouTube no longer knows this upload
                    forget_upload(path)
                    # (the library sends a piece once more by itself when no answer came to it: a "not found"
                    # for the file's last piece may be the answer to that second sending, after the first arrived)
                    last = run["piece"] is not None and run["piece"][0] + media.piece >= size
                    if run["finishing"] or last:
                        raise uncertain from e
                    if again:
                        raise
                    common.log("YouTube no longer knows the upload that was begun: starting again")
                    request, again = begin(), True
                    run.update(request=request)
                    continue
                if 400 <= code < 500 and code not in (408, 429):   # refused
                    # The request that begins an upload, a sign-in or a quota: a new try would be refused again
                    # (after a sign-in or a new day the upload may go on, so its record stays). A piece YouTube
                    # would not take as it was sent (one the library sent twice, say) is asked about once: the
                    # upload goes on from where YouTube says it is, and a second refusal ends it
                    if not known or code in (401, 403) or refused:
                        if known and code not in (401, 403):
                            forget_upload(path)
                            if run["finishing"]:
                                raise uncertain from e
                        raise
                    refused = True
                error = e
            done = response is not None
            if run["piece"] and not error:   # a piece was read in this call and YouTube answered: count it
                first, when = run["piece"]
                moved = max((size if done else at()) - first, 0)
                if moved:
                    run["sent"] += moved
                    run["seconds"] += time.monotonic() - when
            if done:
                break
            if not error and run["piece"] and at() > run["piece"][0]:   # further: the next piece, sized by the speed so far
                tries, refused, run["finishing"] = 0, False, False
                media.piece = piece_size(speed()) if speed() else media.piece
                report(at())
                continue
            # A break (nothing came back), or an answer that took the upload no further. The file's last piece may
            # have arrived whole, so that it was on its way is remembered with the upload
            known = bool(getattr(request, "resumable_uri", None))
            run["finishing"] = run["finishing"] or bool(error and known and run["piece"] and at() + media.piece >= size)
            keep()
            answer = int(getattr(getattr(error, "resp", None), "status", 0) or 0) if isinstance(error, HttpError) else 0
            what = ("YouTube took none of the piece" if not error
                    else f"YouTube answered {answer}: {getattr(error, 'reason', None) or error}"[:200] if answer
                    else f"{type(error).__name__}: {error}"[:200])
            pct = int(100 * at() / size) if size else 0
            waits = UPLOAD_WAITS if known else UPLOAD_WAITS[:UPLOAD_FIRST_WAITS]
            if tries >= len(waits):
                keep_upload_speed(run["sent"], run["seconds"])
                if not known:
                    raise RuntimeError(f"YouTube could not be reached ({what}). Nothing was sent: try again.") from error
                raise UploadInterrupted(f"The upload stopped at {pct}% ({megabytes(at())} of {megabytes(size)} sent): "
                                        f"YouTube could not be reached ({what}). Nothing is lost: upload again and it "
                                        "goes on from there.") from error
            wait = waits[tries]
            tries += 1
            common.log(f"The upload broke off at {pct}% ({what}). Asking YouTube how far it is in {wait} s "
                       f"(try {tries} of {len(waits)})" if known else
                       f"YouTube could not be reached ({what}). Trying again in {wait} s (try {tries} of {len(waits)})")
            time.sleep(wait)
    finally:
        fd = getattr(media, "_fd", None)   # (the library keeps the file open)
        if fd is not None:
            fd.close()
    forget_upload(path)
    keep_upload_speed(run["sent"], run["seconds"])
    report(size)
    if run["sent"] and run["seconds"] >= 1:
        common.log(f"Sent {megabytes(run['sent'])} in {time_words(run['seconds'], about=False)} ({megabytes(speed())} a second)")
    return response["id"]


def upload_media(youtube, path: Path, snippet: dict, status: dict, progress=None) -> str:
    """Upload a video file with its snippet and status; shared by the video, the Short and the Editor's exports."""
    return upload_file(youtube, path, {"snippet": snippet, "status": status}, progress)


_VIDEO_ID = r"([A-Za-z0-9_-]{11})"


def video_id_from(text: str) -> str | None:
    """The video id in a YouTube link (youtu.be/ID, watch?v=ID, shorts/ID, live/ID, embed/ID) or a bare id."""
    text = (text or "").strip()
    m = re.search(rf"(?:youtu\.be/|[?&]v=|/shorts/|/live/|/embed/){_VIDEO_ID}(?![A-Za-z0-9_-])", text)
    if m:
        return m.group(1)
    return text if re.fullmatch(_VIDEO_ID, text) else None


def upload(project: Path, script: dict, assets: list[dict], args, progress=None) -> str:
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
    video_id = upload_media(youtube, project / "final.mp4", body["snippet"], body["status"], progress)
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


def upload_short(project: Path, script: dict, assets: list[dict], args, progress=None) -> str:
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
    video_id = upload_media(youtube, project / "short" / "short.mp4", body["snippet"], body["status"], progress)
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
