"""Posting a finished export to Instagram as a Reel (the Editor's TASK-045) through Meta's Instagram Platform.

The token in .env decides the login: Instagram Login (graph.instagram.com; a professional account, no Facebook Page
needed) or Facebook Login for Business (graph.facebook.com; the account linked to a Facebook Page). Meta either
fetches the video from a public link (video_url; the Editor puts the export on fal.ai's storage for that) or takes
the bytes through a resumable upload (rupload.facebook.com; Meta documents it for Facebook Login for Business). The
post goes through a media container that Meta processes, then media_publish. instagram.json beside the export
records every step, as publish.json does for YouTube. Nothing here is called in the tests: ig_call is faked.
"""
from __future__ import annotations

import re
import time
from datetime import datetime
from pathlib import Path

import requests

from . import common, config, editor, visuals

GRAPH_HOSTS = {"instagram": "https://graph.instagram.com", "facebook": "https://graph.facebook.com"}
RUPLOAD = "https://rupload.facebook.com/ig-api-upload"
REEL_FILE = "instagram.json"
# Meta's limits for a Reel (the Instagram Platform's media reference)
REEL_MIN_SECONDS, REEL_MAX_SECONDS = 3, 15 * 60
REEL_MAX_BYTES = 300 * 1024 * 1024
REEL_MAX_WIDTH = 1920      # Meta's Reel specifications: "Maximum columns (horizontal pixels): 1920" (read 2026-12-23)
REEL_CAPTION_MAX, REEL_HASHTAGS_MAX = 2200, 30
REEL_POLL_SECONDS, REEL_POLL_LIMIT = 15, 20 * 60   # the container's status asked every 15 s, for up to 20 minutes
REEL_UPLOAD_TIMEOUT = 3600
REEL_BLOCKED = {"uploading": "An upload of this export to Instagram is still running or was interrupted",
                "processing": "Instagram was still processing this export when the job stopped",
                "unknown": "The last post's answer never came"}
IG_RECONCILE = ("Open Instagram: if the Reel is there, enter its link on the Publish screen (Mark as posted); "
                "if it is not, choose Not on Instagram and post again.")
IG_NOT_SET_UP = ("Posting to Instagram is not set up: add INSTAGRAM_ACCESS_TOKEN and INSTAGRAM_USER_ID to .env "
                 "(see the README) and restart the web interface.")


class PostUncertain(RuntimeError):
    """media_publish was sent but Instagram's answer never came back: the Reel may or may not be posted."""


def ig_enabled() -> bool:
    return bool(config.INSTAGRAM_ACCESS_TOKEN and config.INSTAGRAM_USER_ID)


def ig_upload_mode() -> str:
    """How the video reaches Meta: "resumable" (the bytes from this computer) or "link" (a public URL on fal.ai's
    storage). INSTAGRAM_UPLOAD=auto picks resumable for Facebook Login for Business and link for Instagram Login."""
    mode = config.INSTAGRAM_UPLOAD
    if mode not in ("resumable", "link"):
        mode = "resumable" if config.INSTAGRAM_API == "facebook" else "link"
    return mode


def ig_url(path: str) -> str:
    host = GRAPH_HOSTS.get(config.INSTAGRAM_API, GRAPH_HOSTS["instagram"])
    return f"{host}/{config.INSTAGRAM_API_VERSION}/{path.lstrip('/')}"


def ig_call(method: str, url: str, *, params: dict | None = None, data=None, headers: dict | None = None,
            timeout: float = 60) -> dict:
    """One Graph API call, without the shared session's retries (a repeated media_publish would post twice). Meta's
    error (its message, code and subcode) becomes a RuntimeError; a connection that breaks raises requests' own
    exception, so the caller can tell "refused" from "no answer"."""
    headers = {"Authorization": f"Bearer {config.INSTAGRAM_ACCESS_TOKEN}", **(headers or {})}
    r = requests.request(method, url, params=params, data=data, headers=headers, timeout=timeout)
    try:
        body = r.json()
    except ValueError:
        body = {}
    err = body.get("error") if isinstance(body, dict) else None
    if r.status_code >= 400 or err:
        if isinstance(err, dict):
            detail = err.get("error_user_msg") or err.get("message") or str(err)
            codes = ", ".join(str(c) for c in (err.get("code"), err.get("error_subcode")) if c is not None)
            raise RuntimeError(f"Instagram refused the request: {detail}" + (f" (code {codes})" if codes else ""))
        raise RuntimeError(f"Instagram answered {r.status_code}: {(r.text or '')[:200]}")
    return body if isinstance(body, dict) else {"data": body}


def ig_account() -> dict:
    """The account the token belongs to and its posting quota: id, username, name, quota_usage and quota_total (the
    quota answers only with the publish permission, so this check stands for the account's eligibility). Raises with
    Meta's message when the token is invalid or a permission is missing."""
    if not ig_enabled():
        raise RuntimeError(IG_NOT_SET_UP)
    user = config.INSTAGRAM_USER_ID
    me = ig_call("GET", ig_url(user), params={"fields": "id,username,name"})
    limit = ig_call("GET", ig_url(f"{user}/content_publishing_limit"), params={"fields": "quota_usage,config"})
    row = (limit.get("data") or [{}])[0] or {}
    cfg = row.get("config") or {}
    return {"id": str(me.get("id") or user), "username": me.get("username") or "", "name": me.get("name") or "",
            "quota_usage": row.get("quota_usage"), "quota_total": cfg.get("quota_total"),
            "api": config.INSTAGRAM_API, "upload": ig_upload_mode()}


# ---------------------------------------------------------------------------- the record beside the export
def reel_path(project: Path, export_id: str) -> Path:
    return editor.export_dir(project, export_id) / REEL_FILE


def load_reel(project: Path, export_id: str) -> dict | None:
    path = reel_path(project, export_id)
    return common.load_json(path) if path.exists() else None


def save_reel(project: Path, export_id: str, record: dict) -> dict:
    common.save_json(reel_path(project, export_id), record)
    return record


def reel_blocked(record: dict | None) -> str | None:
    """Why no new post of this export may start: it is on Instagram already, or the last attempt is unsettled."""
    if not record:
        return None
    if record.get("status") == "posted":
        return f"This export is on Instagram already: {record.get('url') or record.get('media_id')}"
    if record.get("status") in REEL_BLOCKED:
        return f"{REEL_BLOCKED[record['status']]}. {IG_RECONCILE}"
    return None


def reel_problems(record: dict, video: Path) -> list[str]:
    """Why Meta would refuse this export as a Reel: too short, too long, too wide (an export at 1440p or 4K), or
    too big a file."""
    problems = []
    width, height = editor.export_pixels(record)
    if width > REEL_MAX_WIDTH:
        problems.append(f"Instagram takes a video up to {REEL_MAX_WIDTH} pixels wide; this export is {width}×{height}. "
                        "Export the edit at 1080p for a Reel.")
    seconds = float(record.get("seconds") or 0)
    if seconds < REEL_MIN_SECONDS:
        problems.append(f"A Reel is at least {REEL_MIN_SECONDS} seconds long; this export is {seconds:g} s.")
    if seconds > REEL_MAX_SECONDS:
        problems.append(f"A Reel is at most 15 minutes long; this export is {seconds / 60:.1f} min.")
    try:
        size = video.stat().st_size
    except OSError:
        size = 0
    if size > REEL_MAX_BYTES:
        problems.append(f"Instagram takes files up to 300 MB; this export is {size / 1048576:.0f} MB.")
    return problems


def caption_hashtags(text: str) -> int:
    return len(re.findall(r"(?<!\w)#\w+", text or ""))


def reel_defaults(project: Path, record: dict) -> dict:
    """What the Publish screen starts with for a Reel: the caption (the export's post text), whether the AI label is
    locked on, how the video reaches Meta, the format note and the problems that would make Meta refuse it."""
    project = Path(project)
    folder = editor.export_dir(project, record["id"])
    snapshot = folder / "snapshot.json"
    caption = ""
    if snapshot.exists():
        try:
            doc = common.load_json(snapshot)
            caption = editor.post_text(project, doc, record["first"], record["last"])
        except (OSError, ValueError, KeyError):
            caption = ""
    return {"caption": caption[:REEL_CAPTION_MAX], "ai_locked": bool(record.get("uses_ai")),
            "upload": ig_upload_mode(), "api": config.INSTAGRAM_API,
            "format": "Reel · 9:16" if record.get("layout") == "9:16" else "Reel · 16:9 (shown with bars above and below)",
            "problems": reel_problems(record, folder / "video.mp4")}


# ---------------------------------------------------------------------------- posting
class _Progress:
    """A file read in pieces that reports how far the upload has got (requests streams it and sends its length)."""

    def __init__(self, f, size: int, report):
        self.f, self.size, self.report, self.sent, self.last = f, size, report, 0, -1

    def __len__(self):
        return self.size

    def read(self, n: int = -1) -> bytes:
        chunk = self.f.read(n)
        self.sent += len(chunk)
        pct = int(100 * self.sent / self.size) if self.size else 100
        if pct != self.last and (pct % 5 == 0 or pct == 100):
            self.last = pct
            self.report(pct)
        return chunk


def _wait_processed(container: str, progress) -> None:
    """Ask Meta for the container's status until it is FINISHED (every REEL_POLL_SECONDS, up to REEL_POLL_LIMIT)."""
    waited = 0
    while True:
        status = ig_call("GET", ig_url(container), params={"fields": "status_code,status"})
        code = str(status.get("status_code") or "").upper()
        if code in ("FINISHED", "PUBLISHED"):
            return
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram could not process the video ({status.get('status') or code})")
        if waited >= REEL_POLL_LIMIT:
            raise RuntimeError("Instagram was still processing the video after 20 minutes; try again later")
        progress(f"Instagram is processing the video ({waited // 60} min)", 0, 0)
        time.sleep(REEL_POLL_SECONDS)
        waited += REEL_POLL_SECONDS


def post_reel(project: Path, export_id: str, meta: dict, progress=None) -> dict:
    """Post a finished export to Instagram as a Reel with `meta` (caption, share_to_feed, ai, account), writing
    instagram.json at every step: "uploading" (the container made and the video on its way), "processing" (Meta
    transcoding it), then "posted" with the media id and link, "failed", or "unknown" when media_publish's answer
    never came. Raises when the export is not finished, is posted already or has an unsettled attempt."""
    project = Path(project)
    progress = progress or (lambda name, n, of: None)
    record = editor.load_export(project, export_id)
    if not record or record.get("status") != "done":
        raise ValueError("Only a finished export can be posted")
    blocked = reel_blocked(load_reel(project, export_id))
    if blocked:
        raise ValueError(blocked)
    if not ig_enabled():
        raise RuntimeError(IG_NOT_SET_UP)
    folder = editor.export_dir(project, export_id)
    video = folder / "video.mp4"
    if not video.is_file():
        raise ValueError("The export's video file is missing")
    problems = reel_problems(record, video)
    if problems:
        raise ValueError(" ".join(problems))
    caption = str(meta.get("caption") or "")[:REEL_CAPTION_MAX]
    if caption_hashtags(caption) > REEL_HASHTAGS_MAX:
        raise ValueError(f"A caption may carry at most {REEL_HASHTAGS_MAX} hashtags")
    share = meta.get("share_to_feed", True) is not False
    ai = bool(meta.get("ai")) or bool(record.get("uses_ai"))   # AI media is always labelled
    mode, user = ig_upload_mode(), config.INSTAGRAM_USER_ID
    now = lambda: datetime.now().isoformat(timespec="seconds")   # noqa: E731
    rec = {"status": "uploading", "export": export_id, "rev": record.get("rev"), "caption": caption,
           "share_to_feed": share, "ai": ai, "account": meta.get("account") or None, "api": config.INSTAGRAM_API,
           "upload": mode, "started": now(), "finished": None, "container": None, "media_id": None, "url": None,
           "error": None}
    save_reel(project, export_id, rec)
    size = video.stat().st_size
    try:
        fields = {"media_type": "REELS", "caption": caption, "is_ai_generated": "true" if ai else "false"}
        if mode == "resumable":
            fields["upload_type"] = "resumable"
            if not share:
                fields["share_to_feed"] = "false"
            common.log(f"Posting {record['name']} to Instagram as a Reel: uploading {size / 1048576:.1f} MB from this computer")
            made = ig_call("POST", ig_url(f"{user}/media"), data=fields)
            container = str(made.get("id") or "")
            if not container:
                raise RuntimeError(f"Instagram answered without a container ({str(made)[:200]})")
            rec.update(container=container)
            save_reel(project, export_id, rec)
            uri = made.get("uri") or f"{RUPLOAD}/{config.INSTAGRAM_API_VERSION}/{container}"
            progress("Uploading the video", 0, 100)
            with video.open("rb") as f:
                body = _Progress(f, size, lambda pct: progress("Uploading the video", pct, 100))
                answer = ig_call("POST", uri, data=body, timeout=REEL_UPLOAD_TIMEOUT,
                                 headers={"Authorization": f"OAuth {config.INSTAGRAM_ACCESS_TOKEN}",
                                          "offset": "0", "file_size": str(size)})
            if answer.get("success") is False:
                raise RuntimeError(f"The upload was not accepted ({str(answer)[:200]})")
        else:
            fields["share_to_feed"] = "true" if share else "false"
            common.log(f"Posting {record['name']} to Instagram as a Reel: putting {size / 1048576:.1f} MB on fal.ai's "
                       "storage for Instagram to fetch")
            progress("Uploading the video to fal.ai's storage", 0, 0)
            try:
                link = visuals.fal_upload(video.read_bytes(), "video/mp4", f"{project.name}-{export_id}.mp4")
            except RuntimeError as e:
                raise RuntimeError("The video could not be put on fal.ai's storage, where Instagram fetches it from. "
                                   f"{e}") from e
            fields["video_url"] = link
            made = ig_call("POST", ig_url(f"{user}/media"), data=fields)
            container = str(made.get("id") or "")
            if not container:
                raise RuntimeError(f"Instagram answered without a container ({str(made)[:200]})")
            rec.update(container=container, link=link)
        rec.update(status="processing")
        save_reel(project, export_id, rec)
        _wait_processed(container, progress)
        progress("Publishing the Reel", 0, 0)
        try:
            published = ig_call("POST", ig_url(f"{user}/media_publish"), data={"creation_id": container})
        except requests.RequestException as e:   # the request went out; whether it arrived is unknown
            raise PostUncertain(f"Instagram's answer did not come back ({type(e).__name__}: {e})") from e
        media_id = str(published.get("id") or "")
        if not media_id:
            raise RuntimeError(f"Instagram answered without a media id ({str(published)[:200]})")
    except PostUncertain as e:
        rec.update(status="unknown", finished=now(), error=str(e)[:300])
        save_reel(project, export_id, rec)
        raise RuntimeError(f"{e}. {IG_RECONCILE}") from e
    except Exception as e:
        rec.update(status="failed", finished=now(), error=(str(e) or type(e).__name__)[:300])
        save_reel(project, export_id, rec)
        raise
    url = None
    try:
        url = ig_call("GET", ig_url(media_id), params={"fields": "permalink"}).get("permalink") or None
    except Exception as e:   # the post stands; only its link is missing
        common.log(f"The Reel's link could not be read ({e}); it is on the account as media {media_id}")
    rec.update(status="posted", finished=now(), posted_at=now(), media_id=media_id, url=url)
    save_reel(project, export_id, rec)
    common.log(f"Posted to Instagram: {url or media_id}")
    return rec


def resolve_reel(project: Path, export_id: str, url: str | None) -> dict:
    """Settle a post whose answer never came, after a look at Instagram: with the Reel's link it is posted; without
    one it is marked failed, so a new attempt may start."""
    project = Path(project)
    rec = load_reel(project, export_id)
    if not rec or rec.get("status") not in REEL_BLOCKED:
        raise ValueError("This export has no post waiting to be settled")
    now = datetime.now().isoformat(timespec="seconds")
    if url and url.strip():
        link = url.strip()
        if not re.match(r"https?://(www\.)?instagram\.com/", link):
            raise ValueError("That does not look like an Instagram link (https://www.instagram.com/reel/…)")
        rec.update(status="posted", url=link, finished=now, posted_at=now, resolved=True, error=None)
        common.log(f"Post of {export_id} marked as on Instagram: {link}")
    else:
        rec.update(status="failed", finished=now, resolved=True,
                   error=f"{rec.get('error') or 'The answer never came'} (marked as not on Instagram)")
        common.log(f"Post of {export_id} marked as not on Instagram; it can be tried again")
    return save_reel(project, export_id, rec)
