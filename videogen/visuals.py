"""The visuals: searches the stock and archive providers, lets Claude pick from the previews, generates
AI visuals with fal.ai, and records each choice in assets.json with its provider and licence.
"""

from __future__ import annotations

import base64
import hashlib
import html
import io
import math
import itertools
import os
import re
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import List
from urllib.parse import urlparse

import requests
from pydantic import BaseModel, ConfigDict, Field

from . import config, common, costs, claude, channels, writer


# Each provider has a *_candidates function that lists its usable results with preview images (the web UI's
# visual picker shows these), and a *_search function that takes the first one not used yet (automatic picks).
ASSET_FIELDS = ("kind", "url", "id", "credit", "provider", "license")   # what assets.json keeps of a search result
# Licences of providers whose results do not name one (each provider has a single licence for everything)
PROVIDER_LICENSES = {"Pexels": "Pexels License", "Pixabay": "Pixabay Content License", "Unsplash": "Unsplash License",
                     "NASA": "NASA media guidelines (check partner credits)", "AI (fal.ai)": "AI-generated (fal.ai terms)"}
# How a visual was chosen, kept in assets.json as "chosen": auto (first search result), fallback (a broader or
# other search after the planned one found nothing), claude (Claude's pick), you (picked in the web UI),
# upload (your own file, uploaded or picked from My own), ai (generated for a scene set to AI-generated), chart,
# drawing (the scene's drawing, Claude's or the creator's own, rendered by the app)
PER_PAGE = 15
PICTURE_WIDTH = 1920   # how wide a picture was always asked for, and the least it is asked for


def picture_width() -> int:
    """How wide a picture is asked for where its source lets the width be chosen: as wide as the video (Settings,
    Output size), and 1920 pixels at the least, as it always was (docs/HIDEF_PLAN.md, TASK-146)."""
    return max(PICTURE_WIDTH, int(config.W))


def file_for_video(files: list[dict]) -> dict:
    """Of the files a source has of one clip, the one to fetch: the narrowest that is at least as wide as the
    video, else the widest there is."""
    width = lambda f: f.get("width") or 0   # noqa: E731
    enough = [f for f in files if width(f) >= config.W]
    return min(enough, key=width) if enough else max(files, key=width)


def _https(url):
    return url.replace("http://", "https://", 1) if isinstance(url, str) else url


def _first_unused(candidates: list[dict], used: set, min_seconds: float = 0):
    """The first result not used yet, preferring clips at least min_seconds long (the order is otherwise kept)."""
    fresh = [c for c in candidates if c["id"] not in used]
    fresh.sort(key=lambda c: c["kind"] == "video" and (c.get("duration") or 0) < min_seconds)
    if not fresh:
        return None
    # "track" is a URL some providers (Unsplash) ask to be called when a result is actually used
    return {k: fresh[0][k] for k in (*ASSET_FIELDS, "track") if k in fresh[0]}


def nasa_candidates(query: str, per_page: int = PER_PAGE, page: int = 1) -> list[dict]:
    """NASA results carry a preview image; the full-size image URL is looked up only when one is used."""
    r = common.HTTP.get("https://images-api.nasa.gov/search",
                 params={"q": query, "media_type": "image", "page": page, "page_size": per_page},
                 timeout=config.HTTP_TIMEOUT)
    r.raise_for_status()
    out = []
    for item in r.json().get("collection", {}).get("items", [])[:per_page]:
        data = (item.get("data") or [{}])[0]
        if not data.get("nasa_id") or not item.get("href"):
            continue
        who = data.get("photographer") or data.get("secondary_creator") or data.get("center") or "NASA"
        thumb = next((link.get("href") for link in item.get("links") or [] if link.get("render") == "image"), None)
        out.append({"kind": "image", "url": None, "collection": _https(item["href"]), "id": f"nasa:{data['nasa_id']}",
                    "credit": f"{data.get('title', 'NASA image')} ({who}; NASA image {data['nasa_id']})",
                    "thumb": _https(thumb), "title": data.get("title", ""), "provider": "NASA", "source": "nasa"})
    return out


NASA_ORIGINAL_BYTES = 25 * 1024 ** 2   # a NASA original larger than this is left for its 1920-pixel copy (some are whole mosaics)


def _nasa_fits(url: str) -> bool:
    """Whether a NASA original is small enough to fetch whole: its size is asked for, not its bytes. One whose
    size cannot be asked counts as too large."""
    try:
        r = common.HTTP.head(url, timeout=config.HTTP_TIMEOUT, allow_redirects=True)
        return r.status_code < 400 and 0 < int(r.headers.get("Content-Length") or 0) <= NASA_ORIGINAL_BYTES
    except (requests.RequestException, ValueError, TypeError):
        return False


def nasa_image_url(collection_url: str) -> str | None:
    """The picture of a NASA item to fetch, from its file list: its copy of 1920 pixels ("large"), else its
    original, else a smaller copy. For a video wider than 1920 pixels the original comes first, where it is a
    JPEG or PNG of at most NASA_ORIGINAL_BYTES: the library keeps no size between the two (TASK-146)."""
    files = common.HTTP.get(collection_url, timeout=config.HTTP_TIMEOUT).json()

    def named(suffix):
        return next((_https(u) for u in files if isinstance(u, str) and u.lower().endswith(suffix)), None)

    if picture_width() > PICTURE_WIDTH:
        for suffix in ("~orig.jpg", "~orig.png"):
            url = named(suffix)
            if url and _nasa_fits(url):
                return url
    for suffix in ("~large.jpg", "~orig.jpg", "~medium.jpg", "~large.png", "~orig.png"):
        url = named(suffix)
        if url:
            return url
    return None


def nasa_search(query: str, used: set, min_seconds: float = 0):
    for c in nasa_candidates(query, per_page=20):
        if c["id"] in used:
            continue
        try:
            url = nasa_image_url(c["collection"])
        except (requests.RequestException, ValueError, KeyError, TypeError):
            continue
        if url:
            return {"kind": "image", "url": url, "id": c["id"], "credit": c["credit"], "provider": "NASA"}
    return None


def pexels_video_candidates(query: str, per_page: int = PER_PAGE, page: int = 1) -> list[dict]:
    if not config.PEXELS_API_KEY:
        return []
    r = common.HTTP.get("https://api.pexels.com/videos/search",
                 headers={"Authorization": config.PEXELS_API_KEY},
                 params={"query": query, "orientation": "landscape", "per_page": per_page, "page": page},
                 timeout=config.HTTP_TIMEOUT)
    r.raise_for_status()
    out = []
    for v in r.json().get("videos", []):
        mp4 = [f for f in v.get("video_files", []) if f.get("file_type") == "video/mp4" and f.get("link")]
        files = [f for f in mp4 if (f.get("width") or 0) >= 1280 and (f.get("width") or 0) > (f.get("height") or 0)]
        if not files:
            continue
        best = file_for_video(files)
        small = min(mp4, key=lambda f: f.get("width") or 10 ** 6)
        who = (v.get("user") or {}).get("name") or "a Pexels contributor"
        out.append({"kind": "video", "url": best["link"], "id": f"pexels-video:{v['id']}",
                    "credit": f"Video by {who} on Pexels", "thumb": v.get("image"), "preview": small["link"],
                    "duration": v.get("duration"), "width": best.get("width"), "height": best.get("height"),
                    "wide": best.get("width"), "provider": "Pexels", "source": "stock_video"})
    return out


def pexels_video_search(query: str, used: set, min_seconds: float = 0):
    return _first_unused(pexels_video_candidates(query), used, min_seconds)


def pexels_photo_candidates(query: str, per_page: int = PER_PAGE, page: int = 1) -> list[dict]:
    if not config.PEXELS_API_KEY:
        return []
    r = common.HTTP.get("https://api.pexels.com/v1/search",
                 headers={"Authorization": config.PEXELS_API_KEY},
                 params={"query": query, "orientation": "landscape", "per_page": per_page, "page": page},
                 timeout=config.HTTP_TIMEOUT)
    r.raise_for_status()
    out = []
    for p in r.json().get("photos", []):
        src = p.get("src") or {}
        if not src.get("original"):
            continue
        out.append({"kind": "image", "url": src["original"], "id": f"pexels-photo:{p['id']}",
                    "credit": f"Photo by {p.get('photographer') or 'a Pexels contributor'} on Pexels",
                    "thumb": src.get("medium") or src.get("small"), "width": p.get("width"), "height": p.get("height"),
                    "wide": p.get("width"), "provider": "Pexels", "source": "stock_photo"})
    return out


def pexels_photo_search(query: str, used: set, min_seconds: float = 0):
    return _first_unused(pexels_photo_candidates(query), used)


def pixabay_video_candidates(query: str, per_page: int = PER_PAGE, page: int = 1) -> list[dict]:
    if not config.PIXABAY_API_KEY:
        return []
    r = common.HTTP.get("https://pixabay.com/api/videos/",
                 params={"key": config.PIXABAY_API_KEY, "q": query[:100], "video_type": "film",
                         "safesearch": "true", "min_width": 1280, "per_page": per_page, "page": page},
                 timeout=config.HTTP_TIMEOUT)
    if page > 1 and getattr(r, "status_code", 200) == 400:   # Pixabay's answer to a page past the last result
        return []
    r.raise_for_status()
    return _pixabay_clips(r.json().get("hits", []), "stock_video")


def _pixabay_clips(hits: list, source: str) -> list[dict]:
    """Pixabay's video results: each one's landscape file for the video's size (file_for_video; at least 1280
    wide), and a small preview."""
    out = []
    for v in hits:
        sizes = v.get("videos") or {}
        files = [f for f in sizes.values() if f.get("url") and (f.get("width") or 0) >= 1280
                 and (f.get("width") or 0) > (f.get("height") or 0)]
        if not files:
            continue
        best = file_for_video(files)
        small = next((sizes[k] for k in ("tiny", "small", "medium") if (sizes.get(k) or {}).get("url")), best)
        thumb = next((sizes[k]["thumbnail"] for k in ("medium", "small", "large", "tiny")
                      if (sizes.get(k) or {}).get("thumbnail")), None)
        if not thumb and v.get("picture_id"):   # older API responses
            thumb = f"https://i.vimeocdn.com/video/{v['picture_id']}_640x360.jpg"
        what = "Animation" if source == "cartoon" else "Video"
        out.append({"kind": "video", "url": best["url"], "id": f"pixabay-video:{v['id']}",
                    "credit": f"{what} by {v.get('user') or 'a Pixabay contributor'} on Pixabay",
                    "thumb": thumb, "preview": small["url"], "duration": v.get("duration"),
                    "width": best.get("width"), "height": best.get("height"), "wide": best.get("width"),
                    "provider": "Pixabay", "source": source})
    return out


def pixabay_video_search(query: str, used: set, min_seconds: float = 0):
    return _first_unused(pixabay_video_candidates(query), used, min_seconds)


PIXABAY_LARGE, PIXABAY_FULL_HD = 1280, 1920   # the longer side of Pixabay's largeImageURL and fullHDURL, at most


def _pixabay_picture(p: dict) -> tuple[str | None, int | None]:
    """The file of a Pixabay picture to fetch, and how wide it is. Every key is given a copy of at most 1280
    pixels (largeImageURL). A key Pixabay has approved for full access is also given one of at most 1920
    (fullHDURL) and the original (imageURL): of those, the narrowest that is as wide as a picture is asked for
    (picture_width), else the widest there is."""
    own_w, own_h = p.get("imageWidth") or 0, p.get("imageHeight") or 0
    longest = max(own_w, own_h)

    def wide(cap: int):   # (a copy's width: the original scaled so that its longer side is the cap at most)
        if not longest:
            return cap or None
        return own_w if not cap or longest <= cap else round(own_w * cap / longest)

    files = [(p.get(key), wide(cap)) for key, cap in (("largeImageURL", PIXABAY_LARGE), ("fullHDURL", PIXABAY_FULL_HD),
                                                      ("imageURL", 0)) if p.get(key)]
    if not files:
        return None, None
    return next((x for x in files if (x[1] or 0) >= picture_width()), files[-1])


def pixabay_photo_candidates(query: str, per_page: int = PER_PAGE, page: int = 1) -> list[dict]:
    """Pixabay's photos. A standard key is given pictures of at most 1280 pixels, which a video scales up; the
    picker says so on each (its "wide")."""
    if not config.PIXABAY_API_KEY:
        return []
    r = common.HTTP.get("https://pixabay.com/api/",
                 params={"key": config.PIXABAY_API_KEY, "q": query[:100], "image_type": "photo",
                         "orientation": "horizontal", "safesearch": "true", "min_width": 1280,
                         "per_page": per_page, "page": page},
                 timeout=config.HTTP_TIMEOUT)
    if page > 1 and getattr(r, "status_code", 200) == 400:
        return []
    r.raise_for_status()
    out = []
    for p in r.json().get("hits", []):
        url, wide = _pixabay_picture(p)
        if not url:
            continue
        out.append({"kind": "image", "url": url, "id": f"pixabay-photo:{p['id']}",
                    "credit": f"Photo by {p.get('user') or 'a Pixabay contributor'} on Pixabay",
                    "thumb": p.get("webformatURL") or p.get("previewURL"),
                    "width": p.get("imageWidth"), "height": p.get("imageHeight"), "wide": wide,
                    "provider": "Pixabay", "source": "stock_photo"})
    return out


def pixabay_photo_search(query: str, used: set, min_seconds: float = 0):
    return _first_unused(pixabay_photo_candidates(query), used)


# --- Cartoons and animation (TASK-076): drawn and animated pictures, for children's videos and simple, playful
# explanations. Searched only when a scene asks for them (never another source's fallback). -----------------------
def _pixabay_get(url: str, page: int, **params):
    r = common.HTTP.get(url, timeout=config.HTTP_TIMEOUT, params={
        "key": config.PIXABAY_API_KEY, "safesearch": "true", "page": page, **params})
    if page > 1 and getattr(r, "status_code", 200) == 400:   # past the last result
        return []
    r.raise_for_status()
    return r.json().get("hits", [])


def pixabay_cartoon_candidates(query: str, per_page: int = PER_PAGE, page: int = 1) -> list[dict]:
    """Pixabay's animated clips (its "animation" videos) with its illustrations and vector drawings, interleaved:
    a clip, a drawing, a vector drawing, and so on."""
    if not config.PIXABAY_API_KEY:
        return []
    clips = _pixabay_clips(_pixabay_get("https://pixabay.com/api/videos/", page, q=query[:100], video_type="animation",
                                        min_width=1280, per_page=per_page), "cartoon")
    drawings = []
    for image_type in ("illustration", "vector"):
        group = []
        for p in _pixabay_get("https://pixabay.com/api/", page, q=query[:100], image_type=image_type,
                              orientation="horizontal", min_width=1280, per_page=per_page):
            url, wide = _pixabay_picture(p)
            if not url:
                continue
            group.append({"kind": "image", "url": url, "id": f"pixabay-photo:{p['id']}",
                          "credit": f"Illustration by {p.get('user') or 'a Pixabay contributor'} on Pixabay",
                          "thumb": p.get("webformatURL") or p.get("previewURL"),
                          "width": p.get("imageWidth"), "height": p.get("imageHeight"), "wide": wide,
                          "provider": "Pixabay", "source": "cartoon"})
        drawings.append(group)
    seen, out = set(), []
    for c in (c for group in itertools.zip_longest(clips, *drawings) for c in group if c):
        if c["id"] not in seen:   # (a drawing can be both an illustration and a vector)
            seen.add(c["id"])
            out.append(c)
    return out


# --- Open archives: free to use, licence checked per file -------------------------------------------
_OPEN_LICENSE = re.compile(r"^(public domain|pd([- ].*)?|no restrictions|cc0( 1\.0)?|cc[ -]by( \d\.\d)?)$", re.I)
_SHARE_ALIKE = re.compile(r"^cc[ -]by[ -]sa( \d\.\d)?$", re.I)


def license_ok(name: str) -> bool:
    """Public domain, CC0 and CC BY are fine for a monetised video. CC BY-SA only when ALLOW_SHARE_ALIKE is on,
    because share-alike can require the video itself to carry the same licence."""
    name = " ".join((name or "").split())
    return bool(_OPEN_LICENSE.match(name) or (config.ALLOW_SHARE_ALIKE and _SHARE_ALIKE.match(name)))


def _strip_html(s) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html.unescape(s or "")).split())


COMMONS_PREVIEW = 500   # a preview's width. Wikimedia's file server makes only its own widths (500, 960, 1280, 1920
#                         and 3840 among them) and answers 400 to any other, the 640 this app used to ask for too


def _commons_preview(url: str) -> str | None:
    """A small preview of a Commons file, from the file's own address:
    …/commons/a/ab/Name.jpg → …/commons/thumb/a/ab/Name.jpg/500px-Name.jpg. None for an address of another form."""
    m = re.match(r"(https://upload\.wikimedia\.org/wikipedia/commons)/(\w/\w\w/([^/?#]+))", url or "")
    return f"{m.group(1)}/thumb/{m.group(2)}/{COMMONS_PREVIEW}px-{m.group(3)}" if m else None


def _commons_files(query: str, filetype: str, per_page: int, page: int, width: int = COMMONS_PREVIEW) -> list[dict]:
    """Commons' files for a search, each with its "thumburl": a copy `width` pixels wide, or the next of the
    file server's own widths above it, or the file itself where it is narrower than that."""
    r = common.HTTP.get("https://commons.wikimedia.org/w/api.php", timeout=config.HTTP_TIMEOUT, params={
        "action": "query", "format": "json", "formatversion": 2, "generator": "search", "gsrnamespace": 6,
        "gsrsearch": f"{query[:200]} filetype:{filetype}", "gsrlimit": per_page, "gsroffset": (page - 1) * per_page,
        "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": width,
        "iiextmetadatafilter": "LicenseShortName|Artist|ObjectName"})
    r.raise_for_status()
    answer = r.json()
    # (Commons answers 200 with an error inside, as when its search is too busy: that is a search that failed, not
    # one that found nothing, and it was read as the second until TASK-146)
    if isinstance(answer.get("error"), dict):
        problem = answer["error"]
        raise requests.RequestException(str(problem.get("info") or problem.get("code") or "an error")[:200])
    pages = answer.get("query", {}).get("pages", [])
    out = []
    for p in sorted(pages, key=lambda p: p.get("index", 0)):
        info = (p.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata") or {}
        lic = (meta.get("LicenseShortName") or {}).get("value", "")
        if not info.get("url") or not license_ok(lic):
            continue
        title = _strip_html((meta.get("ObjectName") or {}).get("value")) or Path(p.get("title", "")).stem.removeprefix("File:")
        artist = _strip_html((meta.get("Artist") or {}).get("value")) or "unknown author"
        credit = f"{title} by {artist} ({lic}), via Wikimedia Commons: {info.get('descriptionurl', '')}"
        out.append({"info": info, "pageid": p.get("pageid"), "title": title, "credit": credit[:400], "license": lic})
    return out


def commons_image_candidates(query: str, per_page: int = PER_PAGE, page: int = 1) -> list[dict]:
    out = []
    for f in _commons_files(query, "bitmap", per_page, page, picture_width()):
        info = f["info"]
        w, h = info.get("width") or 0, info.get("height") or 0
        if info.get("mime") not in ("image/jpeg", "image/png", "image/webp") or w < 1000 or w < h:
            continue
        # (as wide as a picture is asked for where the file is: a copy of one of the file server's widths, which
        # its address names, or the file itself)
        full = info.get("thumburl") or info["url"]
        scaled = re.search(r"/(\d+)px-[^/]*$", full.split("?")[0])
        out.append({"kind": "image", "url": full, "id": f"commons:{f['pageid']}", "credit": f["credit"],
                    "thumb": _commons_preview(info["url"]) or full, "width": w, "height": h,
                    "wide": min(w, int(scaled.group(1))) if scaled else w, "title": f["title"],
                    "provider": "Wikimedia Commons", "source": "archive", "license": f["license"]})
    return out


def commons_video_candidates(query: str, per_page: int = PER_PAGE, page: int = 1) -> list[dict]:
    out = []
    for f in _commons_files(query, "video", per_page, page):
        info = f["info"]
        w, h = info.get("width") or 0, info.get("height") or 0
        if (info.get("mime") not in ("video/webm", "video/ogg", "video/mp4") or w < 1280 or w < h
                or (info.get("size") or 0) > 300 * 1024 ** 2):
            continue
        out.append({"kind": "video", "url": info["url"], "id": f"commons:{f['pageid']}", "credit": f["credit"],
                    "thumb": info.get("thumburl"), "duration": round(info.get("duration") or 0) or None,
                    "width": w, "height": h, "wide": w, "title": f["title"], "provider": "Wikimedia Commons",
                    "source": "stock_video", "license": f["license"]})
    return out


def openverse_candidates(query: str, per_page: int = PER_PAGE, page: int = 1) -> list[dict]:
    """Openly licensed images from Flickr, museums and others. Anonymous use allows 20 searches a minute."""
    return _openverse(query, per_page, page)


def openverse_illustration_candidates(query: str, per_page: int = PER_PAGE, page: int = 1) -> list[dict]:
    """Openly licensed drawings and illustrations (Openverse's illustration category), for Cartoons & animation."""
    return _openverse(query, per_page, page, category="illustration", source="cartoon")


def _openverse(query: str, per_page: int, page: int, category: str = "", source: str = "archive") -> list[dict]:
    r = common.HTTP.get("https://api.openverse.org/v1/images/", timeout=config.HTTP_TIMEOUT,
                 params={"q": query[:200], "license_type": "commercial,modification", "page_size": per_page,
                         "page": page, "mature": "false", **({"category": category} if category else {})})
    if page > 1 and getattr(r, "status_code", 200) in (400, 404):   # past the last page
        return []
    r.raise_for_status()
    out = []
    for x in r.json().get("results", []):
        code = (x.get("license") or "").lower()
        lic = {"cc0": "CC0", "pdm": "Public domain"}.get(code, f"CC {code.upper()} {x.get('license_version') or ''}".strip())
        w, h = x.get("width") or 0, x.get("height") or 0
        if (x.get("mature") or not x.get("url") or not license_ok(lic) or (w and w < 1000) or (w and h and w < h)
                or str(x.get("filetype") or "").lower() == "svg"   # (a drawing as SVG cannot be shown)
                or (category and not w)):   # (a drawing of unknown size is most often a small icon)
            continue
        credit = x.get("attribution") or f"{x.get('title') or 'Image'} by {x.get('creator') or 'unknown'} ({lic})"
        out.append({"kind": "image", "url": x["url"], "id": f"openverse:{x['id']}", "credit": credit[:400],
                    "thumb": x.get("thumbnail") or x["url"], "width": w or None, "height": h or None, "wide": w or None,
                    "title": x.get("title") or "", "provider": f"Openverse ({x.get('source') or x.get('provider')})",
                    "source": source, "license": lic})
    return out


def _si_sized(media: dict, size: int) -> str:
    """A Smithsonian image URL at most `size` px, following the pattern of its own thumbnail URL."""
    content, thumb = media.get("content") or "", media.get("thumbnail") or ""
    if content and thumb.startswith(content):
        tail = thumb[len(content):]
        sized = re.sub(r"\d+$", str(size), tail)
        if sized != tail:
            return content + sized
    return content


def smithsonian_candidates(query: str, per_page: int = PER_PAGE, page: int = 1) -> list[dict]:
    """CC0 (public domain) images from the Smithsonian's museums. Needs a free key from api.data.gov."""
    if not config.SMITHSONIAN_API_KEY:
        return []
    r = common.HTTP.get("https://api.si.edu/openaccess/api/v1.0/search", timeout=config.HTTP_TIMEOUT,
                 params={"q": f'{query[:200]} AND online_media_type:"Images" AND media_usage:"CC0"',
                         "rows": per_page, "start": (page - 1) * per_page, "api_key": config.SMITHSONIAN_API_KEY})
    r.raise_for_status()
    out = []
    for row in r.json().get("response", {}).get("rows", []):
        dnr = (row.get("content") or {}).get("descriptiveNonRepeating") or {}
        media = ((dnr.get("online_media") or {}).get("media")) or []
        m = next((m for m in media if m.get("type") == "Images" and (m.get("usage") or {}).get("access") == "CC0"
                  and m.get("content")), None)
        if not m:
            continue
        w, h = m.get("width") or 0, m.get("height") or 0
        if w and h and w < h:
            continue
        title = _strip_html(row.get("title")) or "Smithsonian collection object"
        museum = dnr.get("data_source") or "Smithsonian Institution"
        asked = picture_width()
        out.append({"kind": "image", "url": _si_sized(m, asked), "id": f"si:{m.get('id') or row.get('id')}",
                    "credit": f"{title} ({museum}, Smithsonian Open Access, CC0)"[:400],
                    "thumb": _si_sized(m, 640), "width": w or None, "height": h or None,
                    "wide": min(w, asked) if w else None, "title": title,
                    "provider": "Smithsonian", "source": "archive", "license": "CC0"})
    return out


def unsplash_candidates(query: str, per_page: int = PER_PAGE, page: int = 1) -> list[dict]:
    """Unsplash photos. Its API rules: credit the photographer and report each photo you actually use."""
    if not config.UNSPLASH_ACCESS_KEY:
        return []
    r = common.HTTP.get("https://api.unsplash.com/search/photos", timeout=config.HTTP_TIMEOUT,
                 headers={"Authorization": f"Client-ID {config.UNSPLASH_ACCESS_KEY}", "Accept-Version": "v1"},
                 params={"query": query[:200], "orientation": "landscape", "per_page": per_page, "page": page,
                         "content_filter": "high"})
    r.raise_for_status()
    out = []
    for p in r.json().get("results", []):
        urls = p.get("urls") or {}
        if not urls.get("raw"):
            continue
        name = (p.get("user") or {}).get("name") or "an Unsplash photographer"
        sep = "&" if "?" in urls["raw"] else "?"
        asked = picture_width()
        out.append({"kind": "image", "url": f"{urls['raw']}{sep}w={asked}&fm=jpg&q=85", "id": f"unsplash:{p['id']}",
                    "credit": f"Photo by {name} on Unsplash", "thumb": urls.get("small") or urls.get("thumb"),
                    "width": p.get("width"), "height": p.get("height"),
                    "wide": min(p.get("width") or asked, asked), "title": p.get("alt_description") or "",
                    "provider": "Unsplash", "source": "stock_photo",
                    "track": (p.get("links") or {}).get("download_location")})
    return out


def report_use(asset: dict) -> None:
    """Tell a provider its result was used, where its API rules ask for that (Unsplash)."""
    url = asset.pop("track", None)
    if url and config.UNSPLASH_ACCESS_KEY and url.startswith("https://api.unsplash.com/"):
        try:
            common.HTTP.get(url, headers={"Authorization": f"Client-ID {config.UNSPLASH_ACCESS_KEY}"}, timeout=20)
        except requests.RequestException:
            pass


# --- Provider registry: which providers are on, in which order, and what each one can search -------
PROVIDERS = {
    "pexels": {"name": "Pexels", "key": "PEXELS_API_KEY", "about": "Stock video and photos",
               "kinds": {"stock_video": "pexels_video_candidates", "stock_photo": "pexels_photo_candidates"}},
    "pixabay": {"name": "Pixabay", "key": "PIXABAY_API_KEY", "about": "Stock video and photos, animations and illustrations",
                "kinds": {"stock_video": "pixabay_video_candidates", "stock_photo": "pixabay_photo_candidates",
                          "cartoon": "pixabay_cartoon_candidates"}},
    "unsplash": {"name": "Unsplash", "key": "UNSPLASH_ACCESS_KEY", "about": "High-quality photos",
                 "kinds": {"stock_photo": "unsplash_candidates"}},
    "wikimedia": {"name": "Wikimedia Commons", "key": None,
                  "about": "History, people, places and documentary footage (free licences, credited)",
                  "kinds": {"archive": "commons_image_candidates", "stock_video": "commons_video_candidates"}},
    "openverse": {"name": "Openverse", "key": None, "about": "Openly licensed images and illustrations from Flickr and museums",
                  "kinds": {"archive": "openverse_candidates", "cartoon": "openverse_illustration_candidates"}},
    "smithsonian": {"name": "Smithsonian", "key": "SMITHSONIAN_API_KEY", "about": "Museum objects and art (CC0)",
                    "kinds": {"archive": "smithsonian_candidates"}},
    "nasa": {"name": "NASA", "key": None, "about": "Space, planets, missions",
             "kinds": {"nasa": "nasa_candidates"}},
}


def provider_ready(pid: str) -> bool:
    p = PROVIDERS.get(pid)
    return bool(p) and pid in config.VISUAL_PROVIDERS and (not p["key"] or bool(getattr(config, p["key"], "")))


def providers_for(source: str) -> list[tuple[str, str]]:
    """(name, function name) of the providers that are on and can search this source, in the configured order."""
    return [(PROVIDERS[pid]["name"], PROVIDERS[pid]["kinds"][source]) for pid in config.VISUAL_PROVIDERS
            if pid in PROVIDERS and source in PROVIDERS[pid]["kinds"] and provider_ready(pid)]


def search_source(source: str, query: str, used: set, min_seconds: float = 0):
    """The first unused result for one kind of source, trying each provider in turn so one failing never hides
    the others."""
    for name, fn in providers_for(source):
        try:
            found = nasa_search(query, used, min_seconds) if fn == "nasa_candidates" else \
                _first_unused(globals()[fn](query), used, min_seconds)
        except (requests.RequestException, ValueError, KeyError, TypeError) as e:
            common.log(f"  {name} search failed for '{query}': {e}")
            continue
        if found:
            return found
    return None


def stock_video_search(query: str, used: set, min_seconds: float = 0):
    return search_source("stock_video", query, used, min_seconds)


def stock_photo_search(query: str, used: set, min_seconds: float = 0):
    return search_source("stock_photo", query, used, min_seconds)


def archive_search(query: str, used: set, min_seconds: float = 0):
    return search_source("archive", query, used, min_seconds)


def nasa_source_search(query: str, used: set, min_seconds: float = 0):
    return search_source("nasa", query, used, min_seconds)


def cartoon_search(query: str, used: set, min_seconds: float = 0):
    return search_source("cartoon", query, used, min_seconds)


def stock_providers() -> list[str]:
    """Names of the stock-footage providers that are on and have an API key."""
    return [PROVIDERS[p]["name"] for p in config.VISUAL_PROVIDERS if p in ("pexels", "pixabay", "unsplash") and provider_ready(p)]


def search_candidates(source: str, query: str, page: int = 1) -> tuple[list[dict], list[str]]:
    """Every provider's results for one kind of source, interleaved, for the visual picker. Returns (results, errors)."""
    providers = [(name, globals()[fn]) for name, fn in providers_for(source)]
    if not providers:
        return [], []
    with ThreadPoolExecutor(max_workers=len(providers)) as pool:
        futures = [(name, pool.submit(fn, query, PER_PAGE, page)) for name, fn in providers]
    lists, errors = [], []
    for name, future in futures:
        try:
            lists.append(future.result())
        except (requests.RequestException, ValueError, KeyError, TypeError) as e:
            errors.append(f"{name} search failed: {e}")
    results = [c for group in itertools.zip_longest(*lists) for c in group if c]
    return results, errors


SEARCHERS = {"nasa": nasa_source_search, "stock_video": stock_video_search, "stock_photo": stock_photo_search,
             "archive": archive_search, "cartoon": cartoon_search}
# Sources with a look of their own: searched only when a scene asks for them, never as another source's fallback
LOOK_SOURCES = {"cartoon"}
# Source names used by older script.json files
SOURCE_ALIASES = {"pexels_video": "stock_video", "pexels_photo": "stock_photo",
                  "pixabay_video": "stock_video", "pixabay_photo": "stock_photo"}
FALLBACK_QUERIES = ["earth from space", "milky way", "planet earth", "stars night sky"]


# --- Claude as picture editor: it looks at the results' previews and ranks the ones that fit -----------
class VisualChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ranking: List[int] = Field(description="Numbers of the images that suit this moment of the narration, best first. "
                                           "Leave out any that do not fit, are misleading, or show watermarks, "
                                           "captions or logos.")
    reason: str = Field(description="One short sentence: why the first one fits best, or why none fits")


VISION_SYSTEM = """You are the picture editor of a faceless YouTube channel. For each moment of narration you choose the image that best shows what the narrator is talking about. Prefer images that are accurate for the subject (the right planet, animal, place, person or era), clear at a glance and uncluttered. Reject images with watermarks, burned-in captions or logos, and anything that would mislead viewers."""


def preview_data(url: str, size: int = 512) -> str | None:
    """A small JPEG of a result's preview image, base64-encoded for Claude, or None if it cannot be loaded."""
    try:
        r = common.HTTP.get(url, timeout=20)
        r.raise_for_status()
        from PIL import Image
        with Image.open(io.BytesIO(r.content)) as img:
            img = img.convert("RGB")
            img.thumbnail((size, size))
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=80)
        return base64.b64encode(buf.getvalue()).decode()
    except Exception:   # any broken or blocked preview is simply left out
        return None


def rank_visuals(narration: str, query: str, candidates: list[dict], limit: int = 12) -> tuple[list[int], str]:
    """Claude ranks the results whose previews fit the narration. Returns (indices into candidates, reason)."""
    pairs = [(k, c) for k, c in enumerate(candidates) if c.get("thumb")][:limit]
    if not pairs:
        return [], "None of the results has a preview image"
    with ThreadPoolExecutor(max_workers=8) as pool:
        datas = list(pool.map(lambda c: preview_data(c["thumb"]), [c for _, c in pairs]))
    shown = [(k, c, data) for (k, c), data in zip(pairs, datas) if data]
    if not shown:
        return [], "None of the preview images could be loaded"
    narration = common.without_pauses(narration)   # (what is said: its pause marks are not)
    content = [{"type": "text", "text": f"Narration at this moment:\n{narration}\n\nSearch words: {query}\n\n"
                                        f"{len(shown)} candidate images follow, numbered from 1. A video is shown "
                                        "as one still frame."}]
    for n, (k, c, data) in enumerate(shown, start=1):
        label = f"Image {n}" + (f" (video, {c['duration']} s)" if c["kind"] == "video" and c.get("duration") else "")
        if c.get("title"):
            label += f": {str(c['title'])[:120]}"
        content += [{"type": "text", "text": label},
                    {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}]
    content.append({"type": "text", "text": "Rank the images that suit this moment of the narration, best first."})
    choice = claude.claude_json(config.VISION_MODEL, VISION_SYSTEM, content, VisualChoice, max_tokens=1000, task="pick")
    order = list(dict.fromkeys(shown[n - 1][0] for n in choice.ranking if 1 <= n <= len(shown)))
    return order, choice.reason


def claude_pick(scene: dict, used: set, min_seconds: float) -> dict | None:
    """Claude's choice among the unused results for this scene's own search (AUTO_PICK=auto), or None."""
    visual = scene.get("visual") or {}
    source = SOURCE_ALIASES.get(visual.get("source"), visual.get("source"))
    query = (visual.get("query") or "").strip()
    if source not in SEARCHERS or not query:
        return None
    results, _ = search_candidates(source, query)
    fresh = [c for c in results if c["id"] not in used]
    if not fresh:
        return None
    order, reason = rank_visuals(scene.get("narration", ""), query, fresh)
    for k in order:
        c = fresh[k]
        url = c.get("url") or (nasa_image_url(c["collection"]) if c.get("collection") else None)
        if url:
            common.log(f"  Claude chose: {c['credit'][:90]} ({reason})")
            picked = {key: c[key] for key in (*ASSET_FIELDS, "track") if key in c}
            return dict(picked, url=url, query=query, source=source)
    common.log(f"  Claude found none of the results suitable ({reason}); using the first result instead")
    return None


def find_visual(scene: dict, used: set, min_seconds: float) -> dict:
    if config.AUTO_PICK == "auto" and os.getenv("ANTHROPIC_API_KEY"):
        try:
            picked = claude_pick(scene, used, min_seconds)
            if picked:
                return dict(picked, chosen="claude")
        except Exception as e:   # Claude unavailable: fall back to the usual order rather than stopping the render
            common.log(f"  Claude could not choose a visual ({type(e).__name__}: {str(e)[:150]}); using the first result")
    visual = scene.get("visual") or {}
    preferred = SOURCE_ALIASES.get(visual.get("source"), visual.get("source"))
    if preferred not in SEARCHERS:   # script.json may have been edited by hand
        if preferred:
            common.log(f"  Unknown visual source '{preferred}', trying nasa first")
        preferred = "nasa"
    order = [preferred] + [s for s in SEARCHERS if s != preferred and s not in LOOK_SOURCES]
    query = (visual.get("query") or "").strip() or "earth from space"
    short_query = " ".join(query.split()[:2])
    queries = [query] + ([short_query] if short_query != query else [])
    if preferred in LOOK_SOURCES:   # (a drawn look is kept as long as it can be: its shorter search comes first)
        attempts = [(preferred, q) for q in queries] + [(src, q) for q in queries for src in order[1:]]
    else:
        attempts = [(src, q) for q in queries for src in order]
    attempts += [("nasa", q) for q in FALLBACK_QUERIES]
    for k, (source, q) in enumerate(attempts):
        try:
            result = SEARCHERS[source](q, used, min_seconds)
        except requests.RequestException as e:
            common.log(f"  {source} search failed for '{q}': {e}")
            continue
        if result:
            # Anything but the planned search (another source, a shorter query, a generic space picture) is a
            # fallback the creator may want to replace
            result.update(query=q, source=source, chosen="auto" if k == 0 else "fallback")
            return result
    raise RuntimeError(f"No visual found for scene: {query}")


MAX_SHOTS = 6   # the most visuals one scene can show


def shot_setting(scene: dict | None) -> int | None:
    """A scene's own number of visuals (script.json "shots"), or None when the scene leaves it automatic."""
    value = (scene or {}).get("shots")
    return min(MAX_SHOTS, value) if isinstance(value, int) and not isinstance(value, bool) and value >= 1 else None


_CLIP_SECONDS: dict = {}


def clip_length(visual: dict | None) -> float | None:
    """How long a clip's file is (None for a picture, or a clip whose length cannot be read): as measured when it was
    stored ("seconds"), else measured from the file (once per version of it)."""
    if not visual or visual.get("kind") != "video":
        return None
    if visual.get("seconds"):
        return float(visual["seconds"])
    path = Path(visual.get("path") or "")
    try:
        st = path.stat()
    except OSError:
        return visual.get("duration") or None   # (what the search result said)
    key = (str(path), st.st_size, st.st_mtime_ns)
    if key not in _CLIP_SECONDS:
        try:
            _CLIP_SECONDS[key] = common.media_duration(path) or None
        except (RuntimeError, ValueError):
            _CLIP_SECONDS[key] = None
    return _CLIP_SECONDS[key]


def clip_range(visual: dict | None) -> tuple[float, float] | None:
    """The part of a clip that is used, as (start, end) in seconds of its file: from its "start" and "end" (either
    may be missing: the file's start or end). None for a picture, or a clip whose length cannot be read."""
    length = clip_length(visual)
    if not length:
        return None
    start = min(max(float(visual.get("start") or 0), 0.0), length)
    end = float(visual.get("end") or length)
    end = length if end <= start else min(end, length)
    return start, end


def clip_seconds(visual: dict | None) -> float | None:
    """How long a clip plays: the part of it that is used (see clip_range). None for a picture, or a clip whose
    length cannot be read."""
    used = clip_range(visual)
    return used[1] - used[0] if used else None


def scaled_note(asset: dict, i: int, shot: int = 1) -> None:
    """Say in the log that a visual just stored is smaller than the video, so the render scales it up and it looks
    softer than the rest: said where it is picked, and not only when the video is watched (TASK-146). A picture
    fills the frame, so it is scaled up where it is narrower or lower than the frame by more than a twentieth."""
    from . import sized   # (it imports this module's neighbours)
    # (a chart or a drawing is not scaled: the render draws it again at the video's size, TASK-145)
    own = None if asset.get("source") in sized.SCENE_MADE else sized.visual_size(asset)
    if not own or not own[0] or not own[1]:
        return
    times = max(config.W / own[0], config.H / own[1])
    if times > sized.SCALED_FROM:
        what = "clip" if asset.get("kind") == "video" else "picture"
        common.log(f"  Note: scene {i + 1}'s {what}{f' (shot {shot})' if shot > 1 else ''} is {own[0]}×{own[1]}, smaller than "
                   f"the video ({config.W}×{config.H}): it is shown at {times:.1f} times its size and looks softer")


def note_length(asset: dict) -> None:
    """Keep a stored clip's length with it (assets.json "seconds"), so Automatic knows it without measuring."""
    asset.pop("seconds", None)
    seconds = clip_length(asset)
    if seconds:
        asset["seconds"] = round(seconds, 2)


def scene_visuals(asset: dict | None) -> list[dict]:
    """A scene's main visual and the extra shots it has, in order."""
    if not asset:
        return []
    return [asset] + [s for s in (asset.get("shots") or []) if s and Path(s.get("path", "")).exists()]


def _covers(visual: dict | None, rest: float) -> float:
    """Seconds of a scene one visual can fill in Automatic: a clip its own length (it plays once), a picture up to
    SHOT_SECONDS (or the rest of the scene when that is 0). A visual still to be found counts as a picture."""
    seconds = clip_seconds(visual)
    if seconds:
        return seconds
    if visual and visual.get("kind") == "video":
        return rest   # (a clip of unknown length: assume it is long enough)
    return config.SHOT_SECONDS if config.SHOT_SECONDS > 0 else rest


def shots_wanted(duration: float, setting: int | None = None, visuals: list[dict] | None = None) -> int:
    """How many different visuals a scene shows: its own setting (see shot_setting) when it has one. Otherwise
    (Automatic) as many as fill the scene, in order, with no clip played twice and no picture on screen for longer
    than SHOT_SECONDS: `visuals` are the ones the scene has (scene_visuals); those still to be found count as
    pictures. At most MAX_SHOTS."""
    if setting:
        return setting
    visuals = visuals or []
    filled, n = 0.0, 0
    while n < MAX_SHOTS and filled < duration - 0.05:
        filled += _covers(visuals[n] if n < len(visuals) else None, duration - filled)
        n += 1
    return max(n, 1)


def scene_shots(asset: dict, duration: float, setting: int | None = None) -> list[dict]:
    """The visuals a scene shows, in order: its main visual plus the extra shots it needs and has."""
    visuals = scene_visuals(asset)
    return visuals[:shots_wanted(duration, setting, visuals)]


def split_frames(frames: int, shots: list[dict]) -> list[int]:
    """How many of a scene's frames each of its visuals is on screen. Each gets an equal share, except that a clip
    shorter than its share plays once, in full, and leaves the rest to the others; only when the clips together are
    too short and there is no picture to take the rest do they loop (each in proportion to its length)."""
    n = len(shots)
    caps = []
    for shot in shots:
        seconds = clip_seconds(shot)
        caps.append(max(1, int(seconds * config.FPS)) if seconds else None)
    if n == 1:
        return [frames]
    if all(caps) and sum(caps) < frames:
        counts = [frames * c // sum(caps) for c in caps]
        counts[-1] += frames - sum(counts)
        return counts
    counts, left, open_ = [0] * n, frames, list(range(n))
    while True:
        short = [k for k in open_ if caps[k] is not None and caps[k] * len(open_) < left]
        if not short:
            break
        for k in short:
            counts[k] = caps[k]
            left -= caps[k]
            open_.remove(k)
    base, extra = divmod(left, len(open_))
    for j, k in enumerate(open_):
        counts[k] = base + (1 if j < extra else 0)
    return counts


def shot_plan(asset: dict | None, duration: float, setting: int | None = None) -> list[dict]:
    """What a scene shows, for the web UI: per visual, the seconds it is on screen and whether a clip loops."""
    if not asset:
        return []
    shots = scene_shots(asset, duration, setting)
    frames = round(duration * config.FPS)
    out = []
    for shot, count in zip(shots, split_frames(frames, shots)):
        seconds = clip_seconds(shot)
        out.append({"seconds": round(count / config.FPS, 1),
                    "loops": bool(seconds and count / config.FPS > seconds + 0.05)})
    return out


def store_shot(project: Path, manifest: list, i: int, shot: int, asset: dict, download_from: str | None = None,
               copy_from: Path | None = None) -> None:
    """Save extra shot number `shot` (2 to MAX_SHOTS) of scene i as assets/scene_XX_sN.<ext>."""
    asset_dir = project / "assets"
    asset_dir.mkdir(exist_ok=True)
    source = download_from or str(copy_from)
    suffix = Path(urlparse(source).path if download_from else source).suffix.lower()
    if suffix not in (".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov", ".webm", ".mkv", ".ogv"):
        suffix = ".mp4" if asset["kind"] == "video" else ".jpg"
    dest = asset_dir / f"scene_{i:02d}_s{shot}{suffix}"
    if download_from:
        common.download(download_from, dest)
        if asset["kind"] == "image":
            try:
                from PIL import Image
                with Image.open(dest) as img:
                    img.verify()
            except Exception:
                dest.unlink(missing_ok=True)
                raise RuntimeError(f"The picture downloaded for scene {i + 1}, shot {shot} could not be read")
        report_use(asset)
    else:
        shutil.copyfile(copy_from, dest)
    fill_license(asset)
    for old in asset_dir.glob(f"scene_{i:02d}_s{shot}.*"):
        if old != dest and not old.name.endswith(".part"):
            old.unlink()
    asset["path"] = str(dest)
    note_length(asset)
    scaled_note(asset, i, shot)
    shots = manifest[i].setdefault("shots", [])
    while len(shots) < shot - 1:
        shots.append(None)
    shots[shot - 2] = asset
    common.save_json(project / "assets.json", manifest)


def gather_shots(project: Path, script: dict, timeline: list[dict], manifest: list, used: set) -> None:
    """Fetch the extra shots scenes need (their own number of visuals, or in Automatic as many as fill the scene;
    see shots_wanted), from the same search as their main visual. In Automatic, each new one is looked for as a
    clip long enough for the rest of the scene, and the count is worked out again once it is in."""
    for i, scene in enumerate(script["scenes"]):
        if i >= len(manifest) or not manifest[i]:
            continue
        if (scene.get("visual") or {}).get("source") == "ai":
            continue   # AI scenes only get extra shots you generate and pick yourself
        duration, setting = timeline[i]["duration"], shot_setting(scene)
        for shot in range(2, MAX_SHOTS + 1):
            slots = manifest[i].get("shots") or []
            before = scene_visuals(dict(manifest[i], shots=slots[:shot - 2]))
            want = shots_wanted(duration, setting, before)
            if shot > want:
                break
            have = slots[shot - 2:shot - 1]
            if have and have[0] and Path(have[0].get("path", "")).exists():
                continue
            filled = sum(_covers(v, duration) for v in before)
            min_seconds = duration / want if setting else max(duration - filled, 1.0)
            common.log(f"Scene {i + 1}: extra shot {shot}" + (f" of {want}" if setting else " (Automatic)"))
            for attempt in range(3):
                asset = find_visual(scene, used, min_seconds)
                used.add(asset["id"])
                try:
                    store_shot(project, manifest, i, shot, asset, download_from=asset["url"])
                    break
                except (RuntimeError, requests.RequestException) as e:
                    if attempt == 2:
                        raise
                    common.log(f"  {str(e)[:200]}; trying the next result")


def rejected_assets(project: Path) -> set:
    path = project / "rejected_assets.json"
    return set(common.load_json(path)) if path.exists() else set()


def reject_asset(project: Path, asset_id: str, rejected: bool = True) -> None:
    """Remember a visual you swapped out so 'find another' never offers it again (rejected=False forgets that)."""
    before = rejected_assets(project)
    ids = before | {asset_id} if rejected else before - {asset_id}
    if ids != before:
        common.save_json(project / "rejected_assets.json", sorted(ids))


def gather_visuals(project: Path, script: dict, timeline: list[dict]) -> list[dict]:
    manifest = common.load_manifest(project)
    used = {a["id"] for a in manifest if a} | {s["id"] for a in manifest if a for s in a.get("shots") or [] if s} \
        | rejected_assets(project)
    missing = [i for i in range(len(script["scenes"]))
               if not (i < len(manifest) and manifest[i] and Path(manifest[i]["path"]).exists())]
    if ai_enabled():
        ensure_ai_prompts(project, script, missing)   # (one Claude call for all the AI scenes still to make)
    for i in missing:
        scene = script["scenes"][i]
        common.log(f"Visual {i + 1}/{len(script['scenes'])}: {scene.get('visual', {}).get('query')}")
        fetch_into(project, manifest, i, scene, used, timeline[i]["duration"], style=video_image_style(project, script))
    gather_shots(project, script, timeline, manifest, used)
    return manifest[:len(script["scenes"])]


def fetch_into(project: Path, manifest: list, i: int, scene: dict, used: set, min_seconds: float,
               style: str | None = None) -> dict:
    """Find and download a visual for scene i, moving on to the next result if a download is broken.
    Scenes set to "ai" get a newly generated image (in the video's image `style`) when AI visuals are on, and a
    stock photo otherwise."""
    if (scene.get("visual") or {}).get("source") == "ai":
        if ai_enabled():
            takes = ai_takes()
            items = generate_ai_visual(project, ai_prompt(scene, style), "image", takes, size=ai_scene_size())
            item = pick_take(project, scene, items) if takes > 1 else items[0]
            return use_visual(project, i, item, manifest=manifest, chosen="ai")
        common.log(f"  Scene {i + 1} is set to an AI image, but AI visuals are off in Settings; using a stock photo")
        scene = dict(scene, visual=dict(scene["visual"], source="stock_photo"))
    for attempt in range(3):
        asset = find_visual(scene, used, min_seconds)
        used.add(asset["id"])
        try:
            store_asset(project, manifest, i, asset, download_from=asset["url"])
            return asset
        except (RuntimeError, requests.RequestException) as e:
            if attempt == 2:
                raise
            common.log(f"  {str(e)[:200]}; trying the next result")
    raise RuntimeError("unreachable")


def fill_license(asset: dict) -> None:
    """Name the licence of a result from a provider with one licence for everything (Pexels, Pixabay, ...)."""
    if not asset.get("license") and asset.get("provider") in PROVIDER_LICENSES:
        asset["license"] = PROVIDER_LICENSES[asset["provider"]]


def store_asset(project: Path, manifest: list, i: int, asset: dict, download_from: str | None = None,
                copy_from: Path | None = None) -> None:
    """Save a scene's visual as assets/scene_XX.<ext> and record it in assets.json."""
    asset_dir = project / "assets"
    asset_dir.mkdir(exist_ok=True)
    source = download_from or str(copy_from)
    suffix = Path(urlparse(source).path if download_from else source).suffix.lower()
    if suffix not in (".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov", ".webm", ".mkv", ".ogv"):
        suffix = ".mp4" if asset["kind"] == "video" else ".jpg"
    dest = asset_dir / f"scene_{i:02d}{suffix}"
    if download_from:
        common.download(download_from, dest)
        if asset["kind"] == "image":   # some archives answer with an error page instead of the picture
            try:
                from PIL import Image
                with Image.open(dest) as img:
                    img.verify()
            except Exception:
                dest.unlink(missing_ok=True)
                raise RuntimeError(f"The picture downloaded for scene {i + 1} could not be read ({download_from[:120]})")
            if asset.get("source") == "cartoon":   # (a drawing cut out on transparency would render on black)
                _flatten_on_white(dest)
        report_use(asset)
    else:
        shutil.copyfile(copy_from, dest)
    fill_license(asset)
    for old in asset_dir.glob(f"scene_{i:02d}.*"):   # a swapped visual may have had another file type
        if old != dest and not old.name.endswith(".part"):
            old.unlink()
    asset["path"] = str(dest)
    note_length(asset)
    scaled_note(asset, i)
    while len(manifest) <= i:
        manifest.append(None)
    if manifest[i] and manifest[i].get("shots"):   # a new main visual keeps the scene's extra shots
        asset["shots"] = manifest[i]["shots"]
    manifest[i] = asset
    common.save_json(project / "assets.json", manifest)   # saved after each scene so a crash loses nothing


def refetch_visual(project: Path, script: dict, timeline: list[dict], i: int) -> dict:
    """Replace one scene's visual with the next-best search result, never offering a swapped-out one again."""
    manifest = common.load_manifest(project)
    old = manifest[i] if i < len(manifest) else None
    used = {a["id"] for a in manifest if a} | rejected_assets(project)
    common.log(f"Searching for another visual for scene {i + 1}: {script['scenes'][i]['visual']['query']}")
    if ai_enabled():
        ensure_ai_prompts(project, script, [i])
    asset = fetch_into(project, manifest, i, script["scenes"][i], used, timeline[i]["duration"],
                       style=video_image_style(project, script))
    if old:
        reject_asset(project, old["id"])
    common.log(f"Scene {i + 1} now uses: {asset['credit']}")
    return asset


def use_visual(project: Path, i: int, picked: dict, manifest: list | None = None, shot: int = 1,
               chosen: str = "you") -> dict:
    """Use a picked result for scene i (shot 1 = its main visual, 2 to MAX_SHOTS = an extra shot): a search result
    (downloaded; NASA results get their full-size image looked up first) or a file of the video's own: an
    AI-generated one in ai/, or one of the creator's in mine/ (picked["folder"]).
    `chosen` records who picked it (see ASSET_FIELDS): the creator unless said otherwise."""
    local = project / picked.get("folder", "ai") / picked["file"] if picked.get("file") else None
    url = None if local else picked.get("url") or (
        nasa_image_url(picked["collection"]) if picked.get("collection") else None)
    if not url and not (local and local.is_file()):
        raise RuntimeError("That result has no downloadable file; pick another one")
    manifest = common.load_manifest(project) if manifest is None else manifest
    if shot > 1 and (i >= len(manifest) or not manifest[i]):
        raise RuntimeError(f"Scene {i + 1} needs its main visual before extra shots")
    current = manifest[i] if i < len(manifest) else None
    old = current if shot == 1 else ((current.get("shots") or [])[shot - 2:shot - 1] or [None])[0]
    asset = {"kind": picked["kind"], "url": url or "", "id": picked["id"], "credit": picked.get("credit", ""),
             "query": picked.get("query", ""), "source": picked.get("source", ""), "chosen": chosen}
    for key in ("provider", "license"):
        if picked.get(key):
            asset[key] = picked[key]
    if picked.get("track"):
        asset["track"] = picked["track"]
    store = store_asset if shot == 1 else (lambda *a, **kw: store_shot(a[0], a[1], a[2], shot, *a[3:], **kw))
    if local:
        store(project, manifest, i, asset, copy_from=local)
    else:
        common.log(f"Downloading the {asset['kind']} you picked for scene {i + 1}{f', shot {shot}' if shot > 1 else ''} "
            f"({picked.get('provider', asset['source'])})")
        store(project, manifest, i, asset, download_from=url)
    if old and old.get("id") != asset["id"]:
        reject_asset(project, old["id"])
    reject_asset(project, asset["id"], rejected=False)
    common.log(f"Scene {i + 1}{f' (shot {shot})' if shot > 1 else ''} now uses: {asset['credit']}")
    return asset


# ----------------------------------------------------------------------------
# AI-generated visuals (fal.ai). Generated files are kept in the project's ai/ folder, so each one is paid once
# and can be picked (again) later.
# ----------------------------------------------------------------------------
AI_STYLE = "Photorealistic, cinematic documentary style, natural lighting."   # when the video has no style of its own
AI_CLEAN = "No text, no watermark."


def ai_enabled(kind: str = "image") -> bool:
    if not config.FAL_KEY or config.AI_VISUALS == "off":
        return False
    return kind == "image" or config.AI_VISUALS == "images_and_video"


def ai_prompt(scene: dict, style: str | None = None) -> str:
    """The prompt for a scene's AI image: the description written for it (its visual "prompt", usually Claude's),
    else its visual search words (or the start of its narration), then the video's image style (or AI_STYLE)."""
    visual = scene.get("visual") or {}
    what = ((visual.get("prompt") or "").strip() or (visual.get("query") or "").strip()
            or common.without_pauses(scene.get("narration"))[:200].strip())
    return " ".join(f"{what.rstrip('.')}. {(style or '').strip() or AI_STYLE} {AI_CLEAN}".split())


def video_image_style(project: Path, script: dict) -> str | None:
    """The look of a video's AI images: its own, else the cartoon style for a children's video (None: AI_STYLE)."""
    return ((script.get("image_style") or "").strip()
            or (config.AI_STYLE_CARTOON if channels.project_channel(project)["age"] in channels.KID_AGES else None))


# --- Several takes: Claude keeps the best one --------------------------------------------------------------
MAX_AI_TAKES = 4
AI_TAKE_SYSTEM = """You are the picture editor of a faceless YouTube channel. An image generator made several takes of the same picture for one moment of narration, and you keep the best. Prefer the take that shows what the prompt and the narration describe, accurately, clearly and with a pleasing composition. Leave out takes with garbled or invented lettering, extra or missing fingers or limbs, warped faces or bodies, melted or impossible objects, watermarks, or anything that would mislead viewers."""


def ai_takes() -> int:
    """How many images a scene set to AI-generated gets: AI_TAKES (1 to MAX_AI_TAKES) when Claude can choose among
    them, else 1."""
    if not os.getenv("ANTHROPIC_API_KEY"):
        return 1
    return max(1, min(MAX_AI_TAKES, int(config.AI_TAKES)))


def local_preview(path: Path, size: int = 512) -> str | None:
    """A small JPEG of a picture on disk, base64-encoded for Claude, or None if it cannot be read."""
    try:
        from PIL import Image
        with Image.open(path) as img:
            img = img.convert("RGB")
            img.thumbnail((size, size))
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=80)
        return base64.b64encode(buf.getvalue()).decode()
    except Exception:   # an unreadable take is simply not shown
        return None


def rank_ai_takes(project: Path, scene: dict, items: list[dict]) -> tuple[list[int], str]:
    """Claude ranks the takes worth using, best first. Returns (indices into items, reason)."""
    shown = [(k, data) for k, data in ((k, local_preview(project / "ai" / it["file"])) for k, it in enumerate(items)) if data]
    if not shown:
        return [], "None of the takes could be loaded"
    content = [{"type": "text", "text": f"Narration at this moment:\n{common.without_pauses(scene.get('narration'))}\n\n"
                                        f"Image prompt: {items[0].get('prompt', '')}\n\n"
                                        f"{len(shown)} takes follow, numbered from 1."}]
    for n, (k, data) in enumerate(shown, start=1):
        content += [{"type": "text", "text": f"Take {n}"},
                    {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}]
    content.append({"type": "text", "text": "Rank the takes worth using, best first."})
    choice = claude.claude_json(config.VISION_MODEL, AI_TAKE_SYSTEM, content, VisualChoice, max_tokens=1000, task="pick")
    order = list(dict.fromkeys(shown[n - 1][0] for n in choice.ranking if 1 <= n <= len(shown)))
    return order, choice.reason


def pick_take(project: Path, scene: dict, items: list[dict]) -> dict:
    """Claude's choice among several takes of a scene's AI image; the first take when Claude cannot be reached or
    finds none of them good (every take stays in the picker's AI-generated results either way)."""
    if len(items) < 2:
        return items[0]
    try:
        order, reason = rank_ai_takes(project, scene, items)
    except Exception as e:   # Claude unavailable: the first take still makes a picture
        common.log(f"  Claude could not compare the takes ({type(e).__name__}: {str(e)[:150]}); using the first")
        return items[0]
    if not order:
        common.log(f"  Claude found none of the {len(items)} takes good ({reason}); using the first")
        return items[0]
    common.log(f"  Claude chose take {order[0] + 1} of {len(items)} ({reason})")
    return items[order[0]]


def ensure_ai_prompts(project: Path, script: dict, scenes: list[int]) -> int:
    """With CLAUDE_IMAGE_PROMPTS on and a Claude key set, Claude writes the image prompts that these scenes, if set
    to AI-generated, still lack, and they are saved in script.json. Returns how many it wrote. If Claude is
    unavailable the scenes keep their search words as the prompt, so the visuals still come."""
    todo = [i for i in scenes if (script["scenes"][i].get("visual") or {}).get("source") == "ai"
            and not (script["scenes"][i]["visual"].get("prompt") or "").strip()]
    if not todo or not config.CLAUDE_IMAGE_PROMPTS or not os.getenv("ANTHROPIC_API_KEY"):
        return 0
    common.log(f"Claude is writing the image prompt{'s' if len(todo) > 1 else ''} for scene"
               f"{'s' if len(todo) > 1 else ''} {', '.join(str(i + 1) for i in todo)}")
    try:
        written = writer.write_image_prompts(script, todo, channels.project_channel(project))
    except Exception as e:   # Claude unavailable: the search words still make a picture
        common.log(f"  Claude could not write the image prompts ({type(e).__name__}: {str(e)[:150]}); "
                   "using the visual search words instead")
        return 0
    common.save_json(project / "script.json", script)
    return written


class FalInputRefused(RuntimeError):
    """fal.ai would not take what a request asked for (HTTP 422, its answer to an input a model does not accept),
    so nothing was made of it."""


def fal_run(model: str, arguments: dict, timeout: float = 900) -> dict:
    """Run a fal.ai model through its queue and return its result."""
    if not config.FAL_KEY:
        raise RuntimeError("FAL_KEY is not set in .env (get a key at fal.ai)")
    headers = {"Authorization": f"Key {config.FAL_KEY}", "Content-Type": "application/json"}
    # A plain POST, not the retrying session: a retried submission could be generated (and billed) twice
    try:
        r = requests.post(f"https://queue.fal.run/{model}", headers=headers, json=arguments, timeout=60)
    except requests.ReadTimeout as e:
        raise RuntimeError("fal.ai did not answer in time. The request may still have been accepted: check your "
                           "requests on fal.ai before trying again, so it is not made (and paid for) twice") from e
    except requests.RequestException as e:   # (the request did not get through, so nothing was made)
        raise RuntimeError(f"The request could not be sent to fal.ai ({type(e).__name__}: {str(e)[:160]}). Nothing "
                           "was generated; check the internet connection and try again") from e
    if r.status_code >= 400:
        raise (FalInputRefused if r.status_code == 422 else RuntimeError)(
            f"fal.ai refused the request ({r.status_code}): {r.text[:300]}")
    submitted = r.json()
    status_url, response_url = submitted["status_url"], submitted["response_url"]
    end, last = time.time() + timeout, None
    while True:
        s = common.HTTP.get(status_url, headers=headers, timeout=30).json()
        state = s.get("status")
        if state == "COMPLETED":
            if s.get("error"):
                raise RuntimeError(f"fal.ai could not generate it: {s['error']}")
            break
        if state != last:
            pos = f" (position {s['queue_position']})" if s.get("queue_position") is not None else ""
            common.log(f"  fal.ai: {str(state).lower().replace('_', ' ')}{pos}")
            last = state
        if time.time() > end:
            raise RuntimeError(f"fal.ai did not finish within {timeout / 60:.0f} minutes")
        time.sleep(2)
    res = common.HTTP.get(response_url, headers=headers, timeout=60)
    if res.status_code >= 400:
        raise (FalInputRefused if res.status_code == 422 else RuntimeError)(
            f"fal.ai result error {res.status_code}: {res.text[:300]}")
    return res.json()


def ai_items(project: Path) -> list[dict]:
    path = project / "ai" / "index.json"
    return common.load_json(path) if path.exists() else []


# fal.ai's models differ in how they take a picture's shape and how many pictures they make per request, so each
# family gets its own input, matched on the model id; others get the original FLUX input. Stills come out 16:9 and
# at least 1080p where the model allows it, and clips silent: the render drops their sound, which costs extra.
AI_STANDARD = (1920, 1080)   # the size an AI picture is asked for where no larger one is wanted
FLUX2_MOST = 4 * 1000 * 1000   # FLUX.2 makes pictures of four megapixels at the most: 2560×1440 is the largest 16:9 asked of it


AI_IMAGE_SIZES = ("video", "usual")   # Settings, AI_IMAGE_SIZE: a scene's AI picture as large as the video, or the model's usual


def ai_scene_size() -> tuple[int, int] | None:
    """The size a scene's own AI picture is made for: the video's (Settings, Output size), or None where the
    creator keeps AI pictures at the model's usual size and price (AI_IMAGE_SIZE "usual", TASK-150). The requests,
    the estimates and the price shown all ask here, so they cannot differ."""
    return None if config.AI_IMAGE_SIZE == "usual" else (config.W, config.H)


def ai_image_size(model: str, size: tuple[int, int] | None = None) -> tuple[int, int] | None:
    """The pixels an AI picture is asked for with this model, for a video of `size` (none: 1920×1080, as it always
    was): the video's size where the model takes one (Seedream from 2560×1440 up, FLUX.2 up to four megapixels),
    or None where the model takes a named size and not pixels (TASK-146)."""
    m = model.lower()
    w, h = size or AI_STANDARD
    if "nano-banana" in m or "gemini" in m:
        return None
    if "seedream" in m:   # (its sizes start at 2560 x 1440, and go up to 4096 a side)
        return (max(2560, min(w, 4096)), max(1440, min(h, 4096)))
    if "flux-2" in m:
        return (w, h) if w * h <= FLUX2_MOST else (2560, 1440)
    return None


def ai_image_factor(model: str, size: tuple[int, int] | None = None) -> float:
    """How many times its usual price (AI_IMAGE_COST, the price of a picture at 1920×1080) an AI picture for a
    video of `size` costs with this model, by fal.ai's own pages as read on 2026-12-23. FLUX.2: $0.03 for the first
    megapixel and $0.015 for each further one, a megapixel being 1024 × 1024 and rounded up. Nano Banana: "4K
    outputs will be charged at double the standard rate". Seedream and the others: one price for every size."""
    m = model.lower()
    if not size or tuple(size) == AI_STANDARD:
        return 1.0
    if "flux-2" in m:
        price = lambda w, h: 0.03 + 0.015 * (max(1, math.ceil(w * h / 1024 ** 2)) - 1)   # noqa: E731
        return price(*ai_image_size(model, size)) / price(*AI_STANDARD)
    if "nano-banana" in m or "gemini" in m:
        return 2.0 if size[0] > 2560 else 1.0
    return 1.0


def ai_image_price(size: tuple[int, int] | None = None, model: str | None = None) -> float:
    """What one AI picture for a video of `size` costs with the model set (or `model`), in USD: the price in
    Settings times what the model charges for the larger size (ai_image_factor). None for the size: the usual
    price."""
    return round(config.AI_IMAGE_COST * ai_image_factor(model or config.AI_IMAGE_MODEL, size), 4)


def fal_image_request(model: str, prompt: str, count: int, size: tuple[int, int] | None = None) -> tuple[dict, int]:
    """The input that makes `count` 16:9 images with this model, and how many requests that takes (some models
    make one image per request). `size` is the video's, where a picture as large as the video is wanted (a
    scene's own picture): each model is asked for its size nearest above it (ai_image_size)."""
    m = model.lower()
    pixels = ai_image_size(model, size)
    if "nano-banana" in m or "gemini" in m:   # (named sizes: 2K is wider than a 1440p video, 4K than a 4K one)
        resolution = "4K" if size and size[0] > 2560 else "2K"
        return {"prompt": prompt, "aspect_ratio": "16:9", "resolution": resolution, "num_images": count}, 1
    if "seedream" in m:
        return {"prompt": prompt, "image_size": {"width": pixels[0], "height": pixels[1]}, "num_images": count}, 1
    if "flux-2" in m:
        return {"prompt": prompt, "image_size": {"width": pixels[0], "height": pixels[1]}}, count
    return {"prompt": prompt, "image_size": "landscape_16_9", "num_images": count}, 1


def ai_image_asked(model: str, size: tuple[int, int] | None = None) -> str | None:
    """In words, the size an AI picture for a video of `size` is asked for with this model where that is larger
    than the model's usual one ("2560×1440", or "4K" for a model with named sizes). None where it is the usual."""
    args, usual = fal_image_request(model, "", 1, size)[0], fal_image_request(model, "", 1)[0]
    if args == usual:
        return None
    pixels = args.get("image_size")
    return args.get("resolution") or (f"{pixels['width']}×{pixels['height']}" if isinstance(pixels, dict) else None)


def fal_video_request(model: str, prompt: str, image: str | None = None) -> dict:
    """The input for a silent 5-second clip with this model: from the prompt alone, or animating `image` (a URL)."""
    m = model.lower()
    args = {"prompt": prompt, "duration": "5"}
    if image:   # (the clip takes the picture's shape)
        args["start_image_url" if re.search(r"kling-video/(v2\.6|v3|o1)", m) else "image_url"] = image
    else:
        args["aspect_ratio"] = "16:9"
    if re.search(r"kling-video/(v2\.6|v3)", m):   # these make sound unless told not to
        args["generate_audio"] = False
    return args


def _may_have_alpha(img) -> bool:
    return img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info)


def _on_white(img):
    """A Pillow image as RGB, any transparency laid on white."""
    from PIL import Image
    if not _may_have_alpha(img):
        return img.convert("RGB")
    rgba = img.convert("RGBA")
    flat = Image.new("RGB", rgba.size, (255, 255, 255))
    flat.paste(rgba, mask=rgba.getchannel("A"))
    return flat


def _flatten_on_white(path: Path) -> None:
    """A downloaded picture with transparency saved again laid on white (in its own format)."""
    from PIL import Image
    with Image.open(path) as img:
        if not _may_have_alpha(img):
            return
        flat = _on_white(img)
    flat.save(path, format="PNG" if path.suffix.lower() == ".png" else None)


FAL_MIN_SIDE = 300    # fal.ai's image-to-video models refuse a picture under 300 × 300 px (error image_too_small)
FAL_MAX_RATIO = 2.5   # ... and one more than 2.5 times as wide as tall, or as tall as wide (Kling's limit)


def fit_for_video(img, max_width: int = 1920):
    """A Pillow image fitted to what fal.ai's video models take: RGB with any transparency laid on white (a cut-out
    character on a plain background, not on black), at most max_width wide (smaller to upload, still sharp enough
    to animate), at least FAL_MIN_SIDE on each side (a small cut-out is enlarged; this outranks the width cap),
    and no more than FAL_MAX_RATIO as wide as tall or as tall as wide (a narrow one gets white margins)."""
    from PIL import Image
    img = _on_white(img)
    w, h = img.size
    if w > max_width:
        w, h = max_width, max(1, round(h * max_width / w))
    if min(w, h) < FAL_MIN_SIDE:
        f = FAL_MIN_SIDE / min(w, h)
        w, h = math.ceil(w * f), math.ceil(h * f)
    if (w, h) != img.size:
        img = img.resize((w, h), Image.LANCZOS)
    if w > FAL_MAX_RATIO * h or h > FAL_MAX_RATIO * w:
        bw, bh = (w, math.ceil(w / FAL_MAX_RATIO)) if w > FAL_MAX_RATIO * h else (math.ceil(h / FAL_MAX_RATIO), h)
        board = Image.new("RGB", (bw, bh), (255, 255, 255))
        board.paste(img, ((bw - w) // 2, (bh - h) // 2))
        img = board
    return img


def image_jpeg(path: Path, max_width: int = 1920, quality: int = 85) -> bytes:
    """A picture as JPEG bytes fitted for fal.ai's video models (fit_for_video)."""
    from PIL import Image
    with Image.open(path) as img:
        fitted = fit_for_video(img, max_width)
        buf = io.BytesIO()
        fitted.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


FAL_REST, FAL_CDN = "https://rest.fal.ai", "https://v3.fal.media"
# One number, not (connect, read): requests also uses the connect value as the time allowed to send the body, and a
# slow connection needs minutes for a picture
UPLOAD_TIMEOUT = 300


def _upload_problem(where: str, e: Exception) -> str:
    resp = getattr(e, "response", None)
    said = (getattr(resp, "text", "") or "").strip()[:200] if resp is not None else ""
    return f"{where}: {type(e).__name__}: {str(e)[:120]}" + (f" ({said})" if said else "")


def fal_upload(data: bytes, content_type: str, file_name: str) -> str:
    """Put a file on fal.ai's storage and return its URL, which models accept as input, as fal.ai's own client
    (fal_client) does: its CDN first, its older storage if the CDN fails. Uploading is free, so a slow upload is
    simply waited for."""
    rest = {"Authorization": f"Key {config.FAL_KEY}", "Accept": "application/json"}
    problems = []
    try:
        t = requests.post(f"{FAL_REST}/storage/auth/token?storage_type=fal-cdn-v3", json={}, headers=rest, timeout=60)
        t.raise_for_status()
        token = t.json()
        r = requests.post(f"{FAL_CDN}/files/upload", data=data, timeout=UPLOAD_TIMEOUT,
                          headers={"Authorization": f"{token['token_type']} {token['token']}",
                                   "Content-Type": content_type, "X-Fal-File-Name": file_name})
        r.raise_for_status()
        return r.json()["access_url"]
    except (requests.RequestException, KeyError, ValueError) as e:
        problems.append(_upload_problem("CDN", e))
    try:
        r = requests.post(f"{FAL_REST}/storage/upload/initiate?storage_type=gcs", headers=rest, timeout=60,
                          json={"file_name": file_name, "content_type": content_type})
        r.raise_for_status()
        target = r.json()
        requests.put(target["upload_url"], data=data, headers={"Content-Type": content_type},
                     timeout=UPLOAD_TIMEOUT).raise_for_status()
        return target["file_url"]
    except (requests.RequestException, KeyError, ValueError) as e:
        problems.append(_upload_problem("storage", e))
    raise RuntimeError(f"The picture could not be uploaded to fal.ai ({'; '.join(problems)}). Nothing was generated; "
                       "check the internet connection and try again")


def fal_picture_url(path: Path, known: str | None, name: str) -> str:
    """A URL fal.ai can read a picture from: `known` (where fal.ai has it) while that still answers, else the
    picture at `path` uploaded to fal.ai's storage (as a JPEG of at most 1920 px) under the file name `name`."""
    if known:
        try:
            r = common.HTTP.get(known, stream=True, timeout=30)
            alive = r.status_code == 200
            r.close()
            if alive:
                return known
        except requests.RequestException:
            pass
        common.log("  fal.ai no longer has this picture, so it is uploaded again")
    data = image_jpeg(path)
    common.log(f"  Uploading the picture to fal.ai ({len(data) // 1024} KB; a slow connection can take a minute or two)")
    return fal_upload(data, "image/jpeg", name)


def fal_image_url(project: Path, item: dict) -> str:
    """A URL fal.ai can read one of the project's AI images from: where fal.ai put it when it was made, while that
    still answers, else the picture uploaded from the project (and remembered, so it is uploaded once)."""
    url = fal_picture_url(project / "ai" / item["file"], item.get("fal_url"), f"{item['id'].split(':')[-1]}.jpg")
    if url == item.get("fal_url"):
        return url
    items = ai_items(project)
    for it in items:
        if it["id"] == item["id"]:
            it["fal_url"] = url
    common.save_json(project / "ai" / "index.json", items)
    return url


ANIMATE_MOTION = "Slow, steady camera push-in with gentle natural motion, no cuts"


def animation_prompt(motion: str, picture: str) -> str:
    """The prompt for animating a still: how it should move (or a slow push-in), then what the picture shows (when
    that is known: a generated image's prompt)."""
    move = (motion or ANIMATE_MOTION).strip().rstrip(".")
    return " ".join((f"{move}. The picture: {picture}" if picture.strip() else move).split())[:1500]


# --- Before a clip is paid for, Claude looks at the picture it starts from (TASK-098) ----------------------
MOTION_PREVIEW = 768   # the longest side of the picture as Claude is shown it


class MotionPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fits: bool = Field(description="Whether this picture can show the move as the narration means it")
    motion: str = Field(description="When it fits: the move written for this picture, in at most 50 words: what in "
                                    "the picture moves and how, what stays still, then the camera. Otherwise empty")
    problem: str = Field(description="When it does not fit: one sentence on what the picture lacks or shows wrongly "
                                     "for this move. Otherwise empty")
    picture: str = Field(description="When it does not fit: the picture that would work as the move's first frame, "
                                     "in 40 to 80 words of what the camera sees, without style words. Otherwise empty")


MOTION_SYSTEM = """You direct how one still picture becomes a 5-second clip. An image-to-video model animates the picture you are shown: the picture is the clip's first frame, and the model keeps what is in it. It moves what is there well (a hand, a beam of light, water, smoke, clouds, a slow camera move), and a simple thing can come into the frame, but it does not rearrange the scene, swap one object for another, or make a thing move in a way nothing in the picture would cause.

You get the narration the clip is shown under, the move that was asked for, and the picture. Decide whether this picture can show that move as the narration means it.

If it can, write the move for this picture: name the things in it that move, how and how far, in the order it happens, what stays still, and what the camera does (one move, or a still camera). Things move for a reason a viewer can see: an object that is tilted, lifted or turned is moved by the hand that holds it. Keep to what the narration says happens, slow enough for five seconds, with no cuts.

If it cannot (what should move is missing, lies where it could not do that, points the wrong way, or nothing in the picture could move it), say what is wrong in one sentence, and describe the picture that would work as the move's first frame: what the camera sees at the first moment, with everything that moves and whatever moves it in the frame, and where its result shows. No style words, no text in the picture, no identifiable faces."""


class PictureCannotMove(RuntimeError):
    """The picture a clip would start from cannot show the move asked for (Claude looked at it): nothing was sent to
    fal.ai. `problem` says why, and `picture` describes the picture that would work."""

    def __init__(self, message: str, problem: str = "", picture: str = ""):
        super().__init__(message)
        self.problem, self.picture = problem, picture


def plan_motion(scene: dict, path: Path, motion: str) -> MotionPlan | None:
    """Claude looks at the picture (a small copy) with the scene's narration and the move asked for, and says whether
    the picture can show it: the move written for this picture, or what is wrong and the picture that would work.
    None when the picture cannot be read."""
    data = local_preview(path, MOTION_PREVIEW)
    if not data:
        return None
    asked = " ".join((motion or ANIMATE_MOTION).split())
    content = [{"type": "text", "text": f"Narration over the clip:\n{common.without_pauses(scene.get('narration'))}\n\n"
                                        f"The move asked for: {asked}\n\nThe picture:"},
               {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}},
               {"type": "text", "text": "Can this picture show that move? Write the move for it, or say what is wrong "
                                        "and describe the picture that would work."}]
    return claude.claude_json(config.VISION_MODEL, MOTION_SYSTEM, content, MotionPlan, max_tokens=1500, task="motion")


def motion_checked(check: bool | None = None) -> bool:
    """Whether Claude looks at a picture before it is animated: as asked (`check`), else CLAUDE_MOTION_CHECK, and
    never without a Claude key."""
    return bool(os.getenv("ANTHROPIC_API_KEY")) and bool(config.CLAUDE_MOTION_CHECK if check is None else check)


def motion_for(project: Path, i: int, path: Path, motion: str, check: bool | None = None, rewrite: bool = True) -> str:
    """The move to animate scene i's picture (the file at `path`) with. When Claude looks first (motion_checked): the
    move it wrote for this picture; or, when the picture cannot show the move, PictureCannotMove, before anything is
    uploaded or paid for, with the picture that would work kept as the scene's image prompt (`rewrite`; an
    unattended run leaves the script alone). When Claude cannot be asked, the move as given."""
    if not motion_checked(check):
        return motion
    script_path = project / "script.json"
    script = common.load_json(script_path) if script_path.exists() else {}
    scenes = script.get("scenes") or []
    scene = scenes[i] if 0 <= i < len(scenes) else {}
    common.log("Claude is looking at the picture before it is animated")
    try:
        plan = plan_motion(scene, path, motion)
    except Exception as e:   # Claude unavailable: the picture is animated as asked
        common.log(f"  Claude could not look at it ({type(e).__name__}: {str(e)[:150]}); animating it as asked")
        return motion
    if plan is None:
        common.log("  The picture could not be read for Claude; animating it as asked")
        return motion
    move = " ".join(plan.motion.split())[:500]
    if plan.fits:
        if move:
            common.log(f"  The move, written for this picture: {move}")
        return move or motion
    problem = (" ".join(plan.problem.split())[:300] or "The picture cannot show this move").rstrip(".")
    better = " ".join(plan.picture.split())[:1500]
    advice = ""
    if better and rewrite and scene:
        visual = scene.setdefault("visual", {})
        if (visual.get("prompt") or "").strip():
            common.log(f"  Scene {i + 1}'s image prompt was: {visual['prompt']}")
        visual["prompt"] = better
        common.save_json(script_path, script)
        advice = (f" A picture that could show it is now scene {i + 1}'s image prompt (the picker's AI-generated "
                  f"source): “{better}” Generate it, then animate that one.")
    elif better:
        advice = f" A picture that could show it: “{better}”"
    raise PictureCannotMove("Claude looked at the picture before animating it, and nothing was sent to fal.ai: "
                            f"{problem}.{advice} To animate this picture as it is, untick “Claude looks at the "
                            "picture first”.", problem, better)


AI_MAX_CLIPS = 3     # clips made in one go (each one a request of its own)
AI_CLIP_SECONDS = 5  # how long a generated clip is


def generate_ai_visual(project: Path, prompt: str, kind: str = "image", count: int = 1,
                       source: str | None = None, picture: dict | None = None,
                       size: tuple[int, int] | None = None) -> list[dict]:
    """Generate images (or one video clip) for a project and keep them in ai/. Returns the new items. `source` is
    the id of one of the project's AI images to animate into the clip (with AI_ANIMATE_MODEL); `picture` is any
    other picture to animate: a scene's visual with the URL fal.ai reads it from (`fal_url`), whose credit and
    licence the clip carries on. `size` is the video's, for an image that should be as large as the video (a
    scene's own picture): the model's larger size is asked for, at that size's price (ai_image_price)."""
    if not ai_enabled(kind):
        raise RuntimeError("AI video clips are switched off in Settings" if kind == "video" and ai_enabled()
                           else "AI visuals are switched off in Settings, or FAL_KEY is not set in .env")
    prompt = " ".join(prompt.split())[:1500]
    still = larger = None
    if source:
        still = next((x for x in ai_items(project) if x["id"] == source and x["kind"] == "image"), None)
        if kind != "video" or not still or not (project / "ai" / still["file"]).is_file():
            raise RuntimeError("Only an image generated for this video can be animated")
    if picture and kind != "video":
        raise RuntimeError("Only a video clip can be made from a picture")
    if kind == "image":
        model, price = config.AI_IMAGE_MODEL, ai_image_price(size)
        args, rounds = fal_image_request(model, prompt, count, size)
        larger = ai_image_asked(model, size)
        common.log(f"Generating {count} AI image(s) with {model}" + (f" at {larger}" if larger else "")
                   + f" (about ${price * count + 1e-9:.2f})")
    elif still or picture:
        model, price = config.AI_ANIMATE_MODEL, config.AI_ANIMATE_COST
        common.log(f"Animating {'an AI image' if still else 'a picture'} into a 5-second clip with {model} "
                   f"(about ${price:.2f}); this can take minutes")
        url = fal_image_url(project, still) if still else picture["fal_url"]
        args, rounds = fal_video_request(model, prompt, url), 1
    else:   # (a clip per request: several clips are as many requests, each kept before the next)
        model, price = config.AI_VIDEO_MODEL, config.AI_VIDEO_COST
        rounds = min(max(int(count or 1), 1), AI_MAX_CLIPS)
        args = fal_video_request(model, prompt)
        common.log(f"Generating {rounds} 5-second AI video clip{'s' if rounds > 1 else ''} with {model} "
                   f"(about ${price * rounds:.2f}); this can take minutes")
    folder = project / "ai"
    folder.mkdir(parents=True, exist_ok=True)
    new = []
    for _ in range(rounds):   # each request's files are kept before the next one, so a failure loses nothing paid for
        try:
            result = fal_run(model, args)
        except FalInputRefused:
            if not larger:
                raise
            # (the model would not make a picture that large: its usual size, at its usual price)
            common.log(f"  {model} did not take a picture of {larger}; asking for its usual size instead "
                       f"(about ${config.AI_IMAGE_COST * count + 1e-9:.2f})")
            args, price, larger = fal_image_request(model, prompt, count)[0], config.AI_IMAGE_COST, None
            result = fal_run(model, args)
        urls = [im["url"] for im in result.get("images") or [] if im.get("url")] if kind == "image" else \
            [u for u in [(result.get("video") or {}).get("url")] if u]
        if urls:   # billed once generated, even if a download below fails
            what = f"{len(urls)} AI {kind}{'s' if len(urls) != 1 else ''} with {model}" + (" from an image" if still or picture else "")
            costs.record_cost("fal.ai", kind, what, usd=len(urls) * price, project=project, model=model, count=len(urls))
        items = ai_items(project)
        for url in urls:
            gid = uuid.uuid4().hex[:10]
            suffix = Path(urlparse(url).path).suffix.lower()
            suffix = suffix if suffix in ((".jpg", ".jpeg", ".png", ".webp") if kind == "image" else (".mp4", ".webm", ".mov")) \
                else (".jpg" if kind == "image" else ".mp4")
            dest = folder / f"{gid}{suffix}"
            common.download(url, dest)
            thumb = dest.name
            if kind == "video":
                try:
                    common.run(["ffmpeg", "-y", "-ss", "1", "-i", dest, "-frames:v", "1", "-vf", "scale=640:-2", folder / f"{gid}.jpg"])
                    thumb = f"{gid}.jpg"
                except RuntimeError:
                    thumb = None
            item = {"id": f"ai:{gid}", "kind": kind, "file": dest.name, "thumb": thumb, "prompt": prompt, "model": model,
                    "created": datetime.now().isoformat(timespec="seconds"), "source": "ai", "provider": "AI (fal.ai)",
                    "credit": f"AI-generated {kind} ({model} via fal.ai)", **({"duration": AI_CLIP_SECONDS} if kind == "video" else {}),
                    **({"from": still["id"]} if still else {}), **(animated_from(picture, model) if picture else {}),
                    "fal_url": url}   # (where fal.ai keeps it: animating it later needs no upload)
            items.append(item)
            new.append(item)
        common.save_json(folder / "index.json", items)
    if not new:
        raise RuntimeError("fal.ai returned no file")
    common.log(f"Generated {len(new)} AI {kind}(s); they are kept in the project's ai folder")
    return new


def animated_from(picture: dict, model: str) -> dict:
    """What a clip animated from someone's picture keeps of it: where it came from, its credit (with the
    animation named) and its licence."""
    credit = (picture.get("credit") or "").strip()
    return {"from": picture.get("id"),
            "credit": f"{credit} (animated with AI: {model} via fal.ai)" if credit else f"AI-animated clip ({model} via fal.ai)",
            **({"license": picture["license"]} if picture.get("license") else {})}


NO_DERIVATIVES = re.compile(r"\bND\b|no[ -]?deriv", re.IGNORECASE)   # licences that forbid changed versions


def animate_problem(visual: dict | None) -> str | None:
    """Why a scene's visual cannot be animated into a clip (None when it can)."""
    if not visual or not Path(visual.get("path") or "").is_file():
        return "That scene has no visual there yet"
    if visual.get("kind") != "image":
        return "Only a picture can be animated; this visual is already a clip"
    if visual.get("source") == "chart":
        return ("A chart cannot be animated with AI: it would redraw its numbers and words. A chart builds up by "
                "itself when “Builds up” is ticked in it")
    if NO_DERIVATIVES.search(visual.get("license") or ""):
        return f"Its licence ({visual['license']}) does not allow changed versions, so it cannot be animated"
    return None


def scene_slot(manifest: list, i: int, shot: int = 1) -> dict | None:
    """Scene i's main visual (shot 1) or its extra shot number `shot`, if it has one."""
    asset = manifest[i] if 0 <= i < len(manifest) else None
    if shot == 1 or not asset:
        return asset if shot == 1 else None
    found = (asset.get("shots") or [])[shot - 2:shot - 1]
    return found[0] if found else None


def animate_visual(project: Path, i: int, shot: int = 1, motion: str = "", check: bool | None = None,
                   rewrite: bool = True) -> dict:
    """Animate the picture scene i shows (its main visual, or extra shot `shot`) into a 5-second clip, from any
    source: a generated image, a stock or archive picture, or your own. The clip is kept in ai/ and takes the
    picture's place. A picture fal.ai does not have is uploaded first, and where fal.ai keeps it is remembered,
    so trying again does not upload it again. Claude looks at the picture first (motion_for, TASK-098): `check`
    says whether (None: as Settings say), `rewrite` whether a picture that would work becomes the scene's prompt."""
    manifest = common.load_manifest(project)
    picture = scene_slot(manifest, i, shot)
    problem = animate_problem(picture)
    if problem:
        raise RuntimeError(problem)
    still = next((x for x in ai_items(project) if x["id"] == picture.get("id") and x["kind"] == "image"), None)
    motion = motion_for(project, i, project / "ai" / still["file"] if still else Path(picture["path"]), motion,
                        check, rewrite)
    if still:   # (an AI image: animated from its own file, with its prompt to say what it shows)
        clip = generate_ai_visual(project, animation_prompt(motion, still.get("prompt") or ""), "video",
                                  source=still["id"])[0]
    else:
        url = fal_picture_url(Path(picture["path"]), picture.get("fal_url"), f"scene_{i + 1:02d}_{shot}.jpg")
        if url != picture.get("fal_url"):
            picture["fal_url"] = url
            common.save_json(project / "assets.json", manifest)
        clip = generate_ai_visual(project, animation_prompt(motion, ""), "video", picture=picture)[0]
    use_visual(project, i, clip, shot=shot)
    return clip


def uses_ai(assets: list) -> bool:
    """Whether any scene shows an AI-generated visual (YouTube's synthetic-content box must be ticked then)."""
    # (a scene's shots can have gaps: a later shot picked before an earlier one)
    # (a 3D shot that casts an AI-made character says so itself: "ai", TASK-128)
    made = lambda v: bool(v) and (v.get("source") == "ai" or bool(v.get("ai")))   # noqa: E731
    return any(made(a) or any(made(s) for s in (a or {}).get("shots") or []) for a in assets)


def upload_kind(path: Path) -> str:
    return "video" if Path(path).suffix.lower() in (".mp4", ".mov", ".webm", ".mkv") else "image"


def set_custom_visual(project: Path, i: int, path: Path, credit: str = "", shot: int = 1, via: str = "",
                      name: str = "") -> dict:
    """Use your own image or video for a scene: as its main visual (shot 1), or as extra shot `shot`. `via`: how
    the file came in ("the Assistant"), for its provenance. With KEEP_UPLOADS on, the file is also kept in the
    video's mine/ folder (as `name`, the file's name on the creator's computer), so My own offers it again."""
    kind = upload_kind(path)
    if kind == "image":
        from PIL import Image
        with Image.open(path) as img:   # fail early on a broken or unsupported file
            img.verify()
    else:
        common.media_duration(path)
    kept = None
    if config.KEEP_UPLOADS:
        try:
            kept = keep_upload(project, path, name or path.name, credit)
        except OSError as e:   # (the scene still gets the file)
            common.log(f"Your file could not be kept in My own ({type(e).__name__}: {e})")
    manifest = common.load_manifest(project)
    asset = {"kind": kind, "url": "", "id": kept["id"] if kept else f"custom:{path.name}", "credit": credit,
             "query": "", "source": "custom", "provider": f"Your file via {via}" if via else "Your file",
             "chosen": "upload"}
    if shot > 1:
        if i >= len(manifest) or not manifest[i]:
            raise RuntimeError(f"Scene {i + 1} needs its main visual before extra shots")
        store_shot(project, manifest, i, shot, asset, copy_from=path)
    else:
        store_asset(project, manifest, i, asset, copy_from=path)
    return asset


# ----------------------------------------------------------------------------
# AI visuals made for other videos: listed in the picker, and copied into a video's own ai/ when it uses one, so
# every video keeps working on its own (and nothing generated is paid for twice).
# ----------------------------------------------------------------------------
def _ai_file(folder: Path, name) -> Path | None:
    """The file an ai/index.json entry names, if it is a plain file name inside that folder and is there."""
    if not isinstance(name, str) or not name or Path(name).name != name or name in (".", ".."):
        return None
    path = folder / name
    return path if path.is_file() else None


def other_ai_items(project: Path) -> list[tuple[Path, dict]]:
    """AI visuals made for the other videos, as (their project folder, entry), newest first. Each appears once (where it
    was first made, when it has been copied around), and none this video already has."""
    have = {x.get("id") for x in ai_items(project)}
    found: dict[str, tuple[Path, dict]] = {}
    root = config.PROJECTS_DIR
    for d in sorted(root.iterdir()) if root.is_dir() else []:
        if not d.is_dir() or d.resolve() == Path(project).resolve():
            continue
        try:
            items = ai_items(d)
        except (OSError, ValueError):
            continue   # (a broken index in another video does not stop the picker)
        for x in items if isinstance(items, list) else []:
            if not (isinstance(x, dict) and str(x.get("id", "")).startswith("ai:") and x.get("kind") in ("image", "video")):
                continue
            if x["id"] in have or not _ai_file(d / "ai", x.get("file")):
                continue
            if x["id"] not in found or (found[x["id"]][1].get("copied_from") and not x.get("copied_from")):
                found[x["id"]] = (d, x)
    return sorted(found.values(), key=lambda dx: str(dx[1].get("created") or ""), reverse=True)


def import_ai_item(project: Path, item_id: str) -> dict | None:
    """This video's AI visual with this id: its own, or one made for another video, copied in (file and thumbnail)
    and recorded with the video it came from. None when no video has it."""
    own = next((x for x in ai_items(project) if x.get("id") == item_id), None)
    if own:
        return own
    match = next(((d, x) for d, x in other_ai_items(project) if x["id"] == item_id), None)
    if not match:
        return None
    d, x = match
    folder = project / "ai"
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(_ai_file(d / "ai", x["file"]), folder / x["file"])
    thumb = _ai_file(d / "ai", x.get("thumb"))
    if thumb and thumb.name != x["file"]:
        shutil.copyfile(thumb, folder / thumb.name)
    item = dict(x, thumb=thumb.name if thumb else None, copied_from=d.name)
    common.save_json(folder / "index.json", ai_items(project) + [item])
    common.log(f"Copied an AI {item['kind']} made for {d.name} into this video")
    return item


# ----------------------------------------------------------------------------
# My own (TASK-075): the pictures and clips the creator uploads for scenes are kept in the video's mine/ folder
# (mine/index.json), so the picker offers them again, in this video or another one (copied in when used there,
# like AI visuals, so every video keeps working on its own). A file is kept once: its id comes from its content.
# A scene's own copy in assets/ is separate, so a scene's visual can change without losing the upload.
# ----------------------------------------------------------------------------
MINE = "mine"
_mine_lock = threading.RLock()


def _content_id(path: Path) -> str:
    digest = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()[:16]


def _upload_thumb(src: Path, kind: str, dest: Path) -> str | None:
    """A small JPEG preview of a picture (at most 640 px, transparency laid on white) or of a clip (its frame at
    1 s, or its first when it is shorter); its file name, or None when none could be made."""
    try:
        if kind == "image":
            from PIL import Image, ImageOps
            with Image.open(src) as img:
                img = ImageOps.exif_transpose(img)
                img.thumbnail((640, 640))
                _on_white(img).save(dest, "JPEG", quality=85)
        else:
            try:
                at = "1" if common.media_duration(src) > 1.5 else "0"
            except (RuntimeError, ValueError):
                at = "0"
            common.run(["ffmpeg", "-y", "-ss", at, "-i", src, "-frames:v", "1", "-vf", "scale=640:-2", dest])
        return dest.name if dest.is_file() else None
    except Exception:   # (a preview is optional: Pillow, FFmpeg and disk errors alike leave it out)
        dest.unlink(missing_ok=True)
        return None


def _upload_index(project: Path) -> list[dict]:
    path = Path(project) / MINE / "index.json"
    try:
        items = common.load_json(path) if path.exists() else []
    except (OSError, ValueError):
        return []   # (a broken index in one video does not stop the picker)
    return [x for x in items if isinstance(x, dict)] if isinstance(items, list) else []


def _add_upload(project: Path, items: list[dict], src: Path, revive: bool = True, **fields) -> tuple[dict, bool]:
    """Keep a file in mine/ and record it in `items` (saved), unless the same content is there already; the entry
    and whether it is new. A removed one comes back only with `revive` (a new upload of it). Under _mine_lock."""
    folder = Path(project) / MINE
    item_id = f"mine:{_content_id(src)}"
    old = next((x for x in items if x.get("id") == item_id), None)
    if old and (old.get("removed") and not revive or not old.get("removed") and _ai_file(folder, old.get("file"))):
        return old, False
    kind = upload_kind(src)
    folder.mkdir(parents=True, exist_ok=True)
    gid = item_id.split(":", 1)[1]
    dest = folder / f"{gid}{src.suffix.lower()}"
    shutil.copyfile(src, dest)
    item = {"id": item_id, "kind": kind, "file": dest.name, "thumb": _upload_thumb(dest, kind, folder / f"{gid}_thumb.jpg"),
            "created": datetime.now().isoformat(timespec="seconds"), **fields}
    if kind == "video":
        try:
            item["duration"] = round(common.media_duration(dest))   # (whole seconds, as search results have)
        except (RuntimeError, ValueError):
            pass
    if old and old.get("was"):   # (the earlier uploads it stands for stay known, so they are not kept again)
        item["was"] = sorted(set(old["was"]) | set(item.get("was") or []))
    items[:] = [x for x in items if x.get("id") != item_id] + [item]
    common.save_json(folder / "index.json", items)
    return item, True


def _backfill_uploads(project: Path, items: list[dict]) -> None:
    """Scene uploads made before My own existed (ids "custom:..."), still in assets/, are kept in mine/ the first
    time this video's uploads are listed or added to, so they outlive the scene's visual. Under _mine_lock."""
    seen = {w for x in items for w in x.get("was") or []}
    try:
        manifest = common.load_manifest(project)
    except (OSError, ValueError):
        return
    changed = False
    for k, a in enumerate(manifest if isinstance(manifest, list) else []):
        for n, slot in enumerate([a, *(a.get("shots") or [])] if isinstance(a, dict) else [], 1):
            sid = str((slot or {}).get("id") or "")
            if not sid.startswith("custom:") or sid in seen or slot.get("kind") not in ("image", "video"):
                continue
            path = Path(slot.get("path") or "")
            if not path.is_file():
                continue
            # Named by where it was used; dated when it was uploaded (the upload's file name has the time)
            stamp = re.search(r"_(\d{9,11})\.\w+$", sid)
            when = {"created": datetime.fromtimestamp(int(stamp.group(1))).isoformat(timespec="seconds")} if stamp else {}
            try:
                item, _ = _add_upload(project, items, path, revive=False, credit=slot.get("credit") or "",
                                      name=f"Uploaded for scene {k + 1}" + (f", shot {n}" if n > 1 else ""), **when)
            except OSError:
                continue
            item["was"] = sorted(set(item.get("was") or []) | {sid})
            seen.add(sid)
            changed = True
    if changed:
        common.save_json(Path(project) / MINE / "index.json", items)


def upload_items(project: Path) -> list[dict]:
    """The pictures and clips kept in this video's mine/ folder, oldest first (none removed, each file there).
    With KEEP_UPLOADS on, the video's scene uploads from before My own are kept there first."""
    project = Path(project)
    with _mine_lock:
        items = _upload_index(project)
        if config.KEEP_UPLOADS:
            _backfill_uploads(project, items)
    return [x for x in items if not x.get("removed") and str(x.get("id", "")).startswith("mine:")
            and x.get("kind") in ("image", "video") and _ai_file(project / MINE, x.get("file"))]


def keep_upload(project: Path, src: Path, name: str = "", credit: str = "") -> dict:
    """Keep a file the creator uploaded for a scene in this video's mine/ folder (once: the same file again only
    takes the new name, and the new credit when one is given); its entry."""
    project = Path(project)
    name = " ".join(str(name or "").split())[:120]
    with _mine_lock:
        items = _upload_index(project)
        _backfill_uploads(project, items)
        item, new = _add_upload(project, items, Path(src), name=name, credit=credit)
        if not new and (name or item.get("name", ""), credit or item.get("credit", "")) != (item.get("name"), item.get("credit")):
            item.update(name=name or item.get("name", ""), credit=credit or item.get("credit", ""))
            common.save_json(project / MINE / "index.json", items)
    if new:
        common.log(f"Kept your {item['kind']} in My own, to use again")
    return item


def other_uploads(project: Path) -> list[tuple[Path, dict]]:
    """The pictures and clips kept for the other videos, as (their project folder, entry), newest first. Each
    appears once (where it was first kept, when it has been copied around), and none this video has."""
    have = {x["id"] for x in upload_items(project)}
    found: dict[str, tuple[Path, dict]] = {}
    root = config.PROJECTS_DIR
    for d in sorted(root.iterdir()) if root.is_dir() else []:
        if not d.is_dir() or d.resolve() == Path(project).resolve():
            continue
        for x in reversed(upload_items(d)):   # (newest first, also among those kept in the same second)
            if x["id"] in have:
                continue
            if x["id"] not in found or (found[x["id"]][1].get("copied_from") and not x.get("copied_from")):
                found[x["id"]] = (d, x)
    return sorted(found.values(), key=lambda dx: str(dx[1].get("created") or ""), reverse=True)


def import_upload(project: Path, item_id: str) -> dict | None:
    """This video's own picture or clip with this id: its own, or one kept for another video, copied in (file and
    preview) and recorded with the video it came from. None when no video has it."""
    project = Path(project)
    own = next((x for x in upload_items(project) if x["id"] == item_id), None)
    if own:
        return own
    match = next(((d, x) for d, x in other_uploads(project) if x["id"] == item_id), None)
    if not match:
        return None
    d, x = match
    folder = project / MINE
    with _mine_lock:
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(_ai_file(d / MINE, x["file"]), folder / x["file"])
        thumb = _ai_file(d / MINE, x.get("thumb"))
        if thumb:
            shutil.copyfile(thumb, folder / thumb.name)
        item = {k: v for k, v in x.items() if k != "was"}
        item.update(thumb=thumb.name if thumb else None, copied_from=d.name)
        items = [y for y in _upload_index(project) if y.get("id") != item_id] + [item]
        common.save_json(folder / "index.json", items)
    common.log(f"Copied your {item['kind']} kept for {d.name} into this video")
    return item


def upload_candidate(item: dict) -> dict:
    """What use_visual takes for an entry of My own: the video's file in mine/, credited as the creator's."""
    return dict(item, folder=MINE, source="custom", provider="Your file", credit=item.get("credit") or "",
                query="")


def remove_upload(project: Path, item_id: str) -> None:
    """Take a picture or clip out of this video's My own (its files in mine/ are deleted). Scenes that show it keep
    their own copy; a copy kept for another video stays there."""
    project = Path(project)
    with _mine_lock:
        items = _upload_index(project)
        x = next((y for y in items if y.get("id") == item_id and not y.get("removed")), None)
        if not x:
            raise ValueError("That file is not in this video's My own")
        for name in {x.get("file"), x.get("thumb")}:
            f = _ai_file(project / MINE, name)
            if f:
                f.unlink()
        was = x.get("was")
        x.clear()   # (kept as removed, so an earlier scene upload it stood for is not kept again)
        x.update(id=item_id, removed=True, **({"was": was} if was else {}))
        common.save_json(project / MINE / "index.json", items)
