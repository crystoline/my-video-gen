"""Channels: what a channel is about and how it sounds. Every video belongs to one; the writer, fact-checker,
visual planner, voice, music and YouTube upload follow it. Kept in channels.json (edited in Settings).
"""

from __future__ import annotations

import re
from pathlib import Path

from . import config, common


DEFAULT_CHANNEL = {
    "id": "science", "name": "Science & space",
    "about": "science, planet Earth and astronomy",
    "voice": "Curious, warm and clear, like a great science teacher who loves the subject. Explain with concrete "
             "comparisons and real numbers with units. Open with a hook in the first two sentences (a question or a "
             "surprising fact), then pay it off by the end.",
    "accuracy": "Prefer figures from NASA, ESA, USGS, NOAA and peer-reviewed consensus. Round numbers sensibly.",
    "visuals": "", "category": "28", "language": "en", "voice_id": "", "voice_name": "", "music": "", "minutes": 6,
    "age": "18+",
}
# The voices a video can be narrated in (FR-7a, FR-7b): a voice is kept as an ElevenLabs voice ID alone, or as
# "provider:id" for another provider's. MiniMax and Kokoro speak through fal.ai.
VOICE_PROVIDERS = {"elevenlabs": "ElevenLabs", "minimax": "MiniMax (fal.ai)", "kokoro": "Kokoro (fal.ai)"}
# Who a video is for (FR-1a): an age range per video, its channel's by default (adults unless the channel says
# otherwise). It guides the writer, the fact-checker, the visual plans and the AI images, and YouTube's "made for
# kids" starts ticked for a video under 13.
AGES = {"4-7": "Ages 4 to 7", "8-12": "Ages 8 to 12", "13-17": "Teens, 13 to 17", "18+": "Adults, 18+",
        "all": "All ages (family)"}
KID_AGES = ("4-7", "8-12")
DEFAULT_AGE = "18+"
YT_CATEGORIES = {"1": "Film & Animation", "2": "Autos & Vehicles", "10": "Music", "15": "Pets & Animals",
                 "17": "Sports", "19": "Travel & Events", "20": "Gaming", "22": "People & Blogs", "23": "Comedy",
                 "24": "Entertainment", "25": "News & Politics", "26": "Howto & Style", "27": "Education",
                 "28": "Science & Technology", "29": "Nonprofits & Activism"}
LANGUAGES = {"en": "English", "es": "Spanish", "pt": "Portuguese", "fr": "French", "de": "German", "it": "Italian",
             "nl": "Dutch", "pl": "Polish", "tr": "Turkish", "ru": "Russian", "uk": "Ukrainian", "ar": "Arabic",
             "hi": "Hindi", "bn": "Bengali", "id": "Indonesian", "vi": "Vietnamese", "th": "Thai", "ja": "Japanese",
             "ko": "Korean", "zh-Hans": "Chinese (Simplified)", "sw": "Swahili", "yo": "Yoruba", "fil": "Filipino"}


def channels_path() -> Path:
    return config._path("CHANNELS_FILE", "channels.json")


def load_channels() -> dict:
    """{"default": id, "channels": [...]}, with the built-in science channel when nothing is saved yet."""
    path = channels_path()
    try:
        data = common.load_json(path) if path.exists() else {}
    except ValueError:
        data = {}
    channels = [dict(DEFAULT_CHANNEL, **c) for c in data.get("channels") or [] if isinstance(c, dict) and c.get("id")]
    if not channels:
        channels = [dict(DEFAULT_CHANNEL)]
    default = data.get("default") if any(c["id"] == data.get("default") for c in channels) else channels[0]["id"]
    return {"default": default, "channels": channels}


def save_channels(data: dict) -> None:
    common.save_json(channels_path(), data)


def get_channel(channel_id: str | None = None) -> dict:
    data = load_channels()
    return next((c for c in data["channels"] if c["id"] == channel_id), None) or \
        next(c for c in data["channels"] if c["id"] == data["default"])


def project_channel(project: Path) -> dict:
    """The video's channel, with the video's age range, and its brief (audience, tone, style) when it has one."""
    meta = common.load_meta(project)
    channel = get_channel(meta.get("channel"))
    channel = dict(channel, age=video_age(meta, channel))
    return dict(channel, brief=meta["brief"]) if isinstance(meta.get("brief"), dict) and meta["brief"] else channel


def parse_voice(value) -> tuple[str, str]:
    """(provider, the provider's own voice ID) of a voice as kept: "provider:id", or an ElevenLabs ID alone."""
    v = str(value or "").strip()
    provider, sep, vid = v.partition(":")
    return (provider, vid) if sep else ("elevenlabs" if v else "", v)


def clean_voice(value) -> str:
    """A voice as it is kept in channels.json and project.json ("" for none), checked."""
    provider, vid = parse_voice(value)
    if not vid:
        return ""
    if provider not in VOICE_PROVIDERS:
        raise ValueError(f"Unknown voice provider {provider[:30]!r}")
    if provider == "elevenlabs":
        if not re.fullmatch(r"[A-Za-z0-9]{8,64}", vid):
            raise ValueError("An ElevenLabs voice ID is letters and digits only")
        return vid
    if provider == "minimax":   # (MiniMax's own IDs can have spaces and brackets: "Chinese (Mandarin)_Gentleman")
        if not re.fullmatch(r"[A-Za-z0-9_.() -]{1,80}", vid):
            raise ValueError("A MiniMax voice ID is letters, digits, spaces, brackets, dots, dashes and underscores only")
    elif provider == "kokoro":
        if not re.fullmatch(r"[ab][fm]_[a-z]{2,20}", vid):
            raise ValueError("A Kokoro voice is af_, am_ (American English) or bf_, bm_ (British English) and a name, "
                             "such as af_heart")
    elif not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", vid):
        raise ValueError("A voice ID is letters, digits, dots, dashes and underscores only")
    return f"{provider}:{vid}"


def channel_voice(channel: dict) -> dict:
    """The voice a channel's videos start with: its own, else ELEVENLABS_VOICE_ID ({"id", "name", "from"})."""
    if channel.get("voice_id"):
        return {"id": str(channel["voice_id"]), "name": str(channel.get("voice_name") or ""), "from": "channel"}
    return {"id": config.ELEVENLABS_VOICE_ID, "name": "", "from": "settings" if config.ELEVENLABS_VOICE_ID else ""}


def video_age(meta: dict, channel: dict) -> str:
    """Who a video is for: its own age range, else its channel's (adults when neither says)."""
    return next((a for a in (meta.get("age"), channel.get("age")) if a in AGES), DEFAULT_AGE)


def made_for_kids(project: Path) -> bool:
    """What YouTube's "made for kids" starts as: yes for a video under 13 (the creator confirms it at upload)."""
    return project_channel(project)["age"] in KID_AGES


def clean_channel(c: dict) -> dict:
    """Check a channel edited in the web UI."""
    def text(key, limit, required=False):
        value = " ".join(str(c.get(key) or "").split()) if key != "voice" else str(c.get(key) or "").strip()
        if required and not value:
            raise ValueError(f"Channel {key} cannot be empty")
        if len(value) > limit:
            raise ValueError(f"Channel {key} is longer than {limit} characters")
        return value
    cid = common.slugify(str(c.get("id") or c.get("name") or ""), 40)
    out = {"id": cid, "name": text("name", 60, True), "about": text("about", 300, True), "voice": text("voice", 1500),
           "accuracy": text("accuracy", 800), "visuals": text("visuals", 800), "voice_id": text("voice_id", 90),
           "music": text("music", 200)}
    out["category"] = str(c.get("category") or "28")
    out["language"] = str(c.get("language") or "en")
    out["age"] = str(c.get("age") or DEFAULT_AGE)
    if out["age"] not in AGES:
        raise ValueError("Unknown age range")
    if out["category"] not in YT_CATEGORIES:
        raise ValueError("Unknown YouTube category")
    if out["language"] not in LANGUAGES:
        raise ValueError("Unknown language")
    out["voice_id"] = clean_voice(out["voice_id"])
    out["voice_name"] = text("voice_name", 80) if out["voice_id"] else ""
    try:
        out["minutes"] = float(c.get("minutes") or 6)
    except (TypeError, ValueError):
        raise ValueError("Default length must be a number of minutes")
    if not 1 <= out["minutes"] <= 30:
        raise ValueError("Default length must be between 1 and 30 minutes")
    return out


def video_language(project: Path) -> str:
    """The language a video is narrated in: its own (a translated version) or its channel's."""
    return common.load_meta(project).get("language") or project_channel(project).get("language") or "en"
