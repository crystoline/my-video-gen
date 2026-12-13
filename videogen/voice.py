"""The voiceover: ElevenLabs narrates each scene into its own file, so visuals line up exactly, and only
changed scenes are narrated again.
"""

from __future__ import annotations

import base64
import difflib
import hashlib
import importlib
import importlib.util
import re
import sys
import threading
import time
import wave
from array import array
from pathlib import Path
from urllib.parse import urlparse

import requests

from . import config, common, costs, channels


def tts(text: str, mp3: Path, align_path: Path, prev_text: str = "", next_text: str = "",
        voice_id: str | None = None, speed: float | None = None) -> None:
    body = {
        "text": text,
        "model_id": config.ELEVENLABS_MODEL,
        "voice_settings": {"stability": config.VOICE_STABILITY, "similarity_boost": config.VOICE_SIMILARITY,
                           "style": config.VOICE_STYLE, "use_speaker_boost": config.VOICE_SPEAKER_BOOST,
                           "speed": config.VOICE_SPEED if speed is None else speed},
    }
    # Neighbouring text helps the voice keep a natural flow between separate clips.
    if prev_text:
        body["previous_text"] = prev_text
    if next_text:
        body["next_text"] = next_text
    # The with-timestamps variant costs the same and returns per-character timing for exact captions.
    r = common.HTTP.post(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id or config.ELEVENLABS_VOICE_ID}/with-timestamps",
        params={"output_format": "mp3_44100_128"},
        headers={"xi-api-key": config.ELEVENLABS_API_KEY, "Content-Type": "application/json"},
        json=body,
        timeout=180,
    )
    if r.status_code != 200:
        raise RuntimeError(f"ElevenLabs error {r.status_code}: {r.text[:500]}")
    data = r.json()
    mp3.write_bytes(base64.b64decode(data["audio_base64"]))
    align = data.get("alignment") or data.get("normalized_alignment")
    align_path.unlink(missing_ok=True)
    if align:
        common.save_json(align_path, {"characters": align["characters"],
                               "start": align["character_start_times_seconds"],
                               "end": align["character_end_times_seconds"]})


def as_voice(value, name: str = "", source: str = "") -> dict:
    """A voice as kept ("provider:id", or an ElevenLabs ID alone) as narration takes it: {"id", "name", "from",
    "provider", "voice_id" (the provider's own ID)}."""
    provider, vid = channels.parse_voice(value)
    return {"id": str(value or "").strip(), "name": str(name or ""), "from": source, "provider": provider,
            "voice_id": vid}


def voice_ready(value) -> bool:
    """Whether a voice can speak now: its provider's key is set (fal.ai's for MiniMax and Kokoro), or, for Kokoro
    read on this computer (KOKORO_ENGINE local), its package and model files are there."""
    provider, vid = channels.parse_voice(value)
    if not vid or provider not in channels.VOICE_PROVIDERS:
        return False
    if speaks_here(provider):
        return kokoro_local_status()["ready"]
    return bool(config.FAL_KEY if provider in FAL_VOICES else config.ELEVENLABS_API_KEY)


def voice_name(value) -> str:
    """A voice's name as the picker shows it, for MiniMax's and Kokoro's own voices ("Calm Woman", "Heart"); ""
    for another (an ElevenLabs ID says nothing by itself)."""
    provider, vid = channels.parse_voice(value)
    if provider == "minimax" and vid in dict(MINIMAX_VOICES):
        return vid.replace("_", " ")
    if provider == "kokoro" and vid in KOKORO_VOICES:
        return vid[3:].capitalize()
    return ""


def voice_label(v: dict) -> str:
    """A voice for a sentence: "Calm Woman (MiniMax)", or by its ID when it has no name ("ElevenLabs voice
    tLUy1Fku4wyL")."""
    provider = channels.VOICE_PROVIDERS.get(v.get("provider") or "", "").replace(" (fal.ai)", "")
    who = v.get("name") or voice_name(v.get("id"))
    if who:
        return f"{who} ({provider})" if provider else who
    vid = v.get("voice_id") or channels.parse_voice(v.get("id"))[1]
    return f"{provider or 'the'} voice {vid[:12]}" if vid else "the default voice"


def kids_voice() -> str:
    """The children's narrator (KIDS_VOICE) as kept, when it is a voice that can speak now; else ""."""
    try:
        value = channels.clean_voice(config.KIDS_VOICE)
    except ValueError:
        return ""
    return value if voice_ready(value) else ""


def video_voice(project: Path) -> dict:
    """The voice a video's narrator speaks in: its own (chosen on the Video tab, or kept from its first
    narration); for a video for children (KID_AGES), the children's narrator (KIDS_VOICE) unless its channel is a
    children's channel with a voice of its own; else its channel's, else ELEVENLABS_VOICE_ID. {"id" (as kept),
    "name", "from" ("video", "kids", "channel", "settings" or "" for none), "provider", "voice_id" (the provider's
    own ID), "speed" (KIDS_VOICE_SPEED for a video for children, else VOICE_SPEED)}."""
    meta = common.load_meta(project)
    channel = channels.get_channel(meta.get("channel"))
    kids = channels.video_age(meta, channel) in channels.KID_AGES
    own, soft = meta.get("voice"), kids_voice() if kids else ""
    if isinstance(own, dict) and own.get("id"):
        v = {"id": str(own["id"]), "name": str(own.get("name") or ""), "from": "video"}
    elif soft and not (channel.get("voice_id") and channel.get("age") in channels.KID_AGES):
        v = {"id": soft, "name": voice_name(soft), "from": "kids"}
    else:
        v = channels.channel_voice(channel)
    provider, vid = channels.parse_voice(v["id"])
    return dict(v, provider=provider, voice_id=vid, speed=config.KIDS_VOICE_SPEED if kids else config.VOICE_SPEED)


def character_voice_list() -> list[str]:
    """CHARACTER_VOICES as kept, each checked (one that is not a voice is skipped), without repeats."""
    out = []
    for value in config.CHARACTER_VOICES:
        try:
            out.append(channels.clean_voice(value))
        except ValueError:
            continue
    return [v for v in dict.fromkeys(out) if v]


def pick_character_voice(narrator: str, taken: list[str]) -> dict | None:
    """A voice for a character that has none of its own: of CHARACTER_VOICES that can speak now, other than the
    narrator's, the first that no other character speaks in (`taken`), else the one fewest of them speak in. None
    when there is none to give."""
    ready = [v for v in character_voice_list() if voice_ready(v) and v != narrator]
    if not ready:
        return None
    best = min(ready, key=lambda v: (taken.count(v), ready.index(v)))
    return as_voice(best, voice_name(best), "character")


def speak(text: str, mp3: Path, align_path: Path, prev_text: str = "", next_text: str = "", voice: dict | None = None,
          what: str = "Narration", project: Path | None = None, language: str = "en",
          keep: Path | None = None) -> None:
    """Narrate `text` into `mp3`, with its per-character timings in `align_path`, in `voice` (as video_voice gives
    it, or a character's; the default voice when none) at its speed, and record what it cost (to `project`, else
    the one being charged). A text with pause marks (TASK-113: "[pause]", "[pause 0.8]") is read in the parts
    between them and joined with the quiet asked for (speak_parts); with `keep`, a folder, its parts are kept there
    and used again while their words and the voice stay the same."""
    prev_text, next_text = common.without_pauses(prev_text), common.without_pauses(next_text)
    if common.has_pauses(text):
        speak_parts(common.pause_parts(text), mp3, align_path, prev_text, next_text, voice, what, project, language, keep)
    else:
        speak_whole(text, mp3, align_path, prev_text, next_text, voice, what, project, language)


def speak_whole(text: str, mp3: Path, align_path: Path, prev_text: str = "", next_text: str = "",
                voice: dict | None = None, what: str = "Narration", project: Path | None = None,
                language: str = "en") -> None:
    """One reading of `text` (no pause marks in it) by the voice's provider, as speak describes."""
    voice = voice or {}
    speed = voice.get("speed") or config.VOICE_SPEED
    if speaks_here(voice.get("provider")):   # (TASK-099) Kokoro on this computer: free, and nothing is sent
        kokoro_local_speak(text, mp3, align_path, voice["voice_id"], what, project, speed=speed)
        return
    if voice.get("provider") in FAL_VOICES:
        fal_speak(text, mp3, align_path, voice["provider"], voice["voice_id"], language, what, project, speed=speed)
        return
    if voice.get("from") in ("video", "kids", "channel", "character") and voice.get("voice_id"):
        tts(text, mp3, align_path, prev_text, next_text, voice_id=voice["voice_id"], speed=speed)
    else:
        tts(text, mp3, align_path, prev_text, next_text, speed=speed)
    costs.record_cost("ElevenLabs", "narrate", what, project=project, characters=len(text),
                      model=config.ELEVENLABS_MODEL)   # (only `text` is billed, not its neighbours)


# ---------------------------------------------------------------------------- a pause inside a narration (TASK-113)
# A narration with pause marks is read part by part, each part a reading of its own with the words around it as
# its context, and the parts are joined here with the quiet asked for: a pause is as long as it says in every voice,
# and no voice has to understand a mark. A scene's parts are kept (audio/parts/), so changing only a pause's length,
# or adding one elsewhere, costs nothing and keeps the readings the creator has heard.
PART_RATE = 44100          # the joined clip's sample rate (the narration files' own)
PART_QUIET = 0.02          # a sample under this share of a part's loudest counts as quiet at its ends


def voice_print(voice: dict | None) -> str:
    """What a reading depends on besides its words: the voice, its speed, and the model and settings behind it. A
    kept part of a narration is used again only while these are the same."""
    voice = voice or {}
    provider = voice.get("provider") or "elevenlabs"
    speed = voice.get("speed") or config.VOICE_SPEED
    if provider == "elevenlabs":
        own = voice.get("from") in ("video", "kids", "channel", "character") and voice.get("voice_id")
        return repr((provider, own or config.ELEVENLABS_VOICE_ID, speed, config.ELEVENLABS_MODEL, config.VOICE_STABILITY,
                     config.VOICE_SIMILARITY, config.VOICE_STYLE, config.VOICE_SPEAKER_BOOST))
    vid = voice.get("voice_id") or ""
    try:
        model = voice_model(provider, vid)
    except ValueError:
        model = ""
    return repr((provider, vid, speed, model, config.VOICE_TIMINGS))


def part_key(printed: str, words: str) -> str:
    """The name a part of a narration is kept under: its words in this voice."""
    return hashlib.sha1(f"{printed}\n{words}".encode("utf-8")).hexdigest()[:20]


def kept_parts(project: Path) -> Path:
    """Where a video keeps the parts of its narrations that have pauses."""
    return project / "audio" / "parts"


def unread_chars(text: str, keep: Path | None = None, voice: dict | None = None) -> int:
    """The characters a narration of `text` sends to the voice now: all of them, or, for a text with pauses whose
    parts are kept in `keep`, those of the parts not read yet in this voice."""
    if not common.has_pauses(text):
        return len(text.strip())
    printed = voice_print(voice)
    return sum(len(words) for words, _ in common.pause_parts(text)
               if words and not (keep is not None and (keep / f"{part_key(printed, words)}.mp3").exists()))


def forget_parts(text: str, keep: Path, voice: dict | None = None) -> None:
    """Drop the kept parts of this narration, so its next reading is a new one throughout ("Regenerate voice")."""
    printed = voice_print(voice)
    for words, _ in common.pause_parts(text):
        for ext in ("mp3", "json"):
            (keep / f"{part_key(printed, words)}.{ext}").unlink(missing_ok=True)


def prune_parts(keep: Path, texts: list[str], voice: dict | None = None) -> None:
    """Drop the kept parts that no narration in `texts` uses in this voice."""
    if not keep.is_dir():
        return
    printed = voice_print(voice)
    used = {part_key(printed, words) for text in texts if common.has_pauses(text)
            for words, _ in common.pause_parts(text) if words}
    for f in keep.iterdir():
        if f.is_file() and f.name.split(".")[0] not in used:
            f.unlink(missing_ok=True)
    if not any(keep.iterdir()):
        keep.rmdir()


def speak_parts(parts: list[tuple[str, float]], mp3: Path, align_path: Path | None, prev_text: str = "",
                next_text: str = "", voice: dict | None = None, what: str = "Narration", project: Path | None = None,
                language: str = "en", keep: Path | None = None) -> None:
    """A narration with pauses (`parts`, as common.pause_parts gives them): each part's words are read by
    speak_whole with what is said before and after as their context, and join_spoken puts them in `mp3` with the
    quiet between them, their timings in `align_path` at their places in the joined clip. A part kept in `keep`
    from an earlier reading in this voice is not read again."""
    said = [k for k, (words, _) in enumerate(parts) if words]
    if not said:
        raise ValueError("There are no words to read: the text holds only pauses")
    printed = voice_print(voice)
    made, temp = [], []
    try:
        for n, k in enumerate(said):
            words = parts[k][0]
            if keep is not None:
                keep.mkdir(parents=True, exist_ok=True)
                stem = keep / part_key(printed, words)
            else:
                stem = mp3.with_name(f"{mp3.stem}.part{n}")
            part_mp3, part_json = Path(f"{stem}.mp3"), Path(f"{stem}.json")
            if keep is None:
                temp += [part_mp3, part_json]
            if keep is None or not part_mp3.exists():
                new_mp3, new_json = Path(f"{stem}.new.mp3"), Path(f"{stem}.new.json")
                temp += [new_mp3, new_json]
                before = " ".join(t for t in (prev_text, *(parts[j][0] for j in said[:n])) if t)
                after = " ".join(t for t in (*(parts[j][0] for j in said[n + 1:]), next_text) if t)
                speak_whole(words, new_mp3, new_json, before, after, voice, f"{what} (part {n + 1} of {len(said)})",
                            project, language)
                part_json.unlink(missing_ok=True)
                if new_json.exists():
                    new_json.replace(part_json)
                new_mp3.replace(part_mp3)
            made.append((part_mp3, part_json, words, parts[k][1]))
        join_spoken(made, mp3, align_path, lead=0.0 if parts[0][0] else parts[0][1])
    finally:
        for f in temp:
            f.unlink(missing_ok=True)


def quiet_ends(pcm) -> tuple[int, int]:
    """The samples of quiet at the start and at the end of a reading (16-bit samples): those under PART_QUIET of
    its loudest. Only counted, never cut."""
    n = len(pcm)
    if not n:
        return 0, 0
    limit = max(abs(min(pcm)), abs(max(pcm))) * PART_QUIET
    head = 0
    while head < n and abs(pcm[head]) <= limit:
        head += 1
    if head == n:   # (nothing but quiet)
        return n, 0
    tail = 0
    while abs(pcm[n - 1 - tail]) <= limit:
        tail += 1
    return head, tail


def join_spoken(made: list[tuple[Path, Path | None, str, float]], mp3: Path, align_path: Path | None,
                lead: float = 0.0) -> None:
    """One clip from the read parts of a narration ([(its MP3, its timings file, its words, seconds of quiet after
    it)], after `lead` seconds of quiet): the quiet between two parts is what was asked, counting the quiet the
    readings already carry at their ends, so a pause is as long in one voice as in another. The timings of each
    part move to its place in the joined clip (a part without timings has its words spread over its length)."""
    joined, frames, at = array("h"), [], 0
    chars, starts, ends = [], [], []
    owed, carried = lead, 0
    work = mp3.with_name(f"{mp3.stem}.joining.wav")
    try:
        for part_mp3, part_json, words, after in made:
            common.run(["ffmpeg", "-y", "-i", part_mp3, "-ar", PART_RATE, "-ac", "1", "-c:a", "pcm_s16le", work])
            with wave.open(str(work), "rb") as f:
                pcm = array("h")
                pcm.frombytes(f.readframes(f.getnframes()))
            if sys.byteorder == "big":
                pcm.byteswap()
            head, tail = quiet_ends(pcm)
            gap = max(0, round(owed * PART_RATE) - carried - head)
            frames.append(array("h", bytes(2 * gap)))
            at += gap
            offset = at / PART_RATE
            frames.append(pcm)
            at += len(pcm)
            timed = None
            if part_json is not None and part_json.exists():
                try:
                    timed = common.load_json(part_json)
                    timed = timed if len(timed["characters"]) == len(timed["start"]) == len(timed["end"]) > 0 else None
                except (ValueError, KeyError, TypeError):
                    timed = None
            timed = timed or even_alignment(words, len(pcm) / PART_RATE)
            if chars:
                chars.append(" ")
                starts.append(ends[-1])
                ends.append(max(ends[-1], offset + timed["start"][0]))
            chars += timed["characters"]
            starts += [offset + t for t in timed["start"]]
            ends += [offset + t for t in timed["end"]]
            owed, carried = after, tail
        frames.append(array("h", bytes(2 * max(0, round(owed * PART_RATE) - carried))))   # (a pause after the last words)
        for part in frames:
            joined.extend(part)
        if sys.byteorder == "big":
            joined.byteswap()
        with wave.open(str(work), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(PART_RATE)
            f.writeframes(joined.tobytes())
        common.run(["ffmpeg", "-y", "-i", work, "-ar", PART_RATE, "-ac", "1", "-b:a", "128k", mp3])
    finally:
        work.unlink(missing_ok=True)
    if align_path is not None:
        align_path.unlink(missing_ok=True)
        common.save_json(align_path, {"characters": chars, "start": starts, "end": ends})


# ---------------------------------------------------------------------------- voices through fal.ai (FR-7b)
FAL_VOICES = ("minimax", "kokoro")   # the providers that speak through fal.ai (FAL_KEY)
KOKORO_MODELS = {"a": "fal-ai/kokoro/american-english", "b": "fal-ai/kokoro/british-english"}
# MiniMax reads a language better when told it (language_boost); the others are left to it ("auto")
MINIMAX_LANGUAGES = {"en": "English", "es": "Spanish", "pt": "Portuguese", "fr": "French", "de": "German",
                     "it": "Italian", "nl": "Dutch", "pl": "Polish", "tr": "Turkish", "ru": "Russian",
                     "uk": "Ukrainian", "ar": "Arabic", "hi": "Hindi", "id": "Indonesian", "vi": "Vietnamese",
                     "th": "Thai", "ja": "Japanese", "ko": "Korean", "zh-Hans": "Chinese"}
# The voices fal.ai documents (there is no list to ask for): MiniMax's system voices, and Kokoro's English ones
MINIMAX_VOICES = (("Wise_Woman", "female"), ("Friendly_Person", "friendly"), ("Inspirational_girl", "female · young"),
                  ("Deep_Voice_Man", "male · deep"), ("Calm_Woman", "female · calm"), ("Casual_Guy", "male · casual"),
                  ("Lively_Girl", "female · young · lively"), ("Patient_Man", "male · patient"),
                  ("Young_Knight", "male · young"), ("Determined_Man", "male · determined"),
                  ("Lovely_Girl", "female · young"), ("Decent_Boy", "male · young"), ("Imposing_Manner", "imposing"),
                  ("Elegant_Man", "male · elegant"), ("Abbess", "female"), ("Sweet_Girl_2", "female · young · sweet"),
                  ("Exuberant_Girl", "female · young · exuberant"))
KOKORO_VOICES = ("af_heart", "af_alloy", "af_aoede", "af_bella", "af_jessica", "af_kore", "af_nicole", "af_nova",
                 "af_river", "af_sarah", "af_sky", "am_adam", "am_echo", "am_eric", "am_fenrir", "am_liam", "am_michael",
                 "am_onyx", "am_puck", "am_santa", "bf_alice", "bf_emma", "bf_isabella", "bf_lily", "bm_daniel",
                 "bm_fable", "bm_george", "bm_lewis")
SAMPLE_TEXT = "Hello! This is how I sound reading the narration of your video."
CHARS_PER_SECOND = 15   # about how fast a narrator reads (estimates of the sound to time)


def fal_voice_model(provider: str, vid: str) -> str:
    """The fal.ai model a MiniMax or Kokoro voice speaks through."""
    if provider == "minimax":
        return config.MINIMAX_MODEL
    model = KOKORO_MODELS.get(vid[:1])
    if provider != "kokoro" or not model:
        raise ValueError(f"No fal.ai voice {provider}:{vid}")
    return model


def fal_voice_usd(provider: str, chars: int, seconds: float | None = None, timings: bool = True) -> float:
    """What fal.ai charges to read `chars` characters (Settings' prices), with the word timings of the sound
    (`seconds` of it; guessed from the characters when None) when they are heard (VOICE_TIMINGS exact). Nothing
    for Kokoro read on this computer (KOKORO_ENGINE local)."""
    if speaks_here(provider):
        return 0.0
    usd = chars / 1000 * (config.MINIMAX_COST_PER_1K if provider == "minimax" else config.KOKORO_COST_PER_1K)
    if timings and config.VOICE_TIMINGS == "exact":
        usd += (chars / CHARS_PER_SECOND if seconds is None else seconds) / 60 * config.FAL_STT_COST_PER_MIN
    return usd


def fal_speak(text: str, mp3: Path, align_path: Path | None, provider: str, vid: str, language: str = "en",
              what: str = "Narration", project: Path | None = None, task: str = "narrate",
              speed: float | None = None) -> None:
    """Narrate `text` with a MiniMax or Kokoro voice through fal.ai into `mp3` (at `speed`; VOICE_SPEED when None),
    and its timings into `align_path` (none when None): heard by speech-to-text and put on the narration's own
    words (VOICE_TIMINGS exact; the sound is passed by its fal.ai link, nothing is uploaded), else spread evenly
    over the clip. Each paid call is recorded."""
    from . import visuals   # (fal.ai's queue)
    model = fal_voice_model(provider, vid)
    speed = config.VOICE_SPEED if speed is None else speed
    if provider == "minimax":
        args = {"prompt": text, "voice_setting": {"voice_id": vid, "speed": speed,
                                                  "english_normalization": language == "en"},
                "language_boost": MINIMAX_LANGUAGES.get(language, "auto"), "output_format": "url"}
    else:
        args = {"prompt": text, "voice": vid, "speed": speed}
    answer = visuals.fal_run(model, args, timeout=600)
    costs.record_cost("fal.ai", task, what, fal_voice_usd(provider, len(text), timings=False), project=project,
                      characters=len(text), model=model, voice=vid)
    url = str(((answer or {}).get("audio") or {}).get("url") or "")
    if not url:
        raise RuntimeError(f"fal.ai answered without the sound ({model}: {str(answer)[:160]})")
    fetch_sound(url, mp3)
    if align_path is None:
        return
    align_path.unlink(missing_ok=True)
    seconds = common.media_duration(mp3)
    if config.VOICE_TIMINGS == "exact":
        try:
            heard = visuals.fal_run(config.FAL_STT_MODEL, {"audio_url": url, "diarize": False, "tag_audio_events": False},
                                    timeout=300)
        except RuntimeError as e:
            common.log(f"Note: the word timings could not be heard ({str(e)[:160]}); they are spread over the clip")
        else:
            costs.record_cost("fal.ai", task, f"{what}: word timings", seconds / 60 * config.FAL_STT_COST_PER_MIN,
                              project=project, seconds=round(seconds, 1), model=config.FAL_STT_MODEL)
            try:
                common.save_json(align_path, text_alignment(text, heard))
                return
            except ValueError as e:
                common.log(f"Note: {e}; the word timings are spread over the clip")
    common.save_json(align_path, even_alignment(text, seconds))


def fetch_sound(url: str, mp3: Path) -> None:
    """Download a sound fal.ai made into `mp3` (converted by FFmpeg when it is another format, as Kokoro's WAV)."""
    r = common.HTTP.get(url, timeout=120)
    if r.status_code != 200:
        raise RuntimeError(f"The sound could not be downloaded from fal.ai ({r.status_code})")
    suffix = Path(urlparse(url).path).suffix.lower()
    if suffix == ".mp3":
        mp3.write_bytes(r.content)
        return
    part = mp3.with_name(f"{mp3.stem}.download{suffix or '.audio'}")
    part.write_bytes(r.content)
    try:
        common.run(["ffmpeg", "-y", "-i", part, "-ar", "44100", "-ac", "1", "-b:a", "128k", mp3])
    finally:
        part.unlink(missing_ok=True)


def _word_key(word: str) -> str:
    return "".join(ch for ch in word.lower() if ch.isalnum())


def spread_alignment(words: list[tuple[str, float, float]]) -> dict:
    """The per-character timings file ({characters, start, end}) from (word, start, end): each word's characters
    spread over its time, and one space between words."""
    chars, starts, ends = [], [], []
    for word, start, end in words:
        if chars:
            chars.append(" ")
            starts.append(ends[-1])
            ends.append(max(ends[-1], start))
        step = max(0.0, end - start) / len(word)
        for i, ch in enumerate(word):
            chars.append(ch)
            starts.append(start + i * step)
            ends.append(start + (i + 1) * step)
    return {"characters": chars, "start": starts, "end": ends}


def _spread(words: list[str], start: float, end: float) -> list[tuple[float, float]]:
    """Times for `words` read one after another from `start` to `end`, each as long as its letters."""
    total, t, out = sum(len(w) for w in words) or 1, start, []
    for w in words:
        d = max(0.0, end - start) * len(w) / total
        out.append((t, t + d))
        t += d
    return out


def even_alignment(text: str, seconds: float) -> dict:
    """Timings for `text` read evenly over `seconds` (a fal.ai voice's, when they are not heard: VOICE_TIMINGS even)."""
    words = text.split()
    if not words:
        raise ValueError("No words to time")
    return spread_alignment([(w, s, e) for w, (s, e) in zip(words, _spread(words, 0.0, seconds))])


def text_alignment(text: str, answer: dict) -> dict:
    """The timings of the narration's own words, so the captions show them as written, from what speech-to-text
    heard: a word heard as written takes its time; words heard otherwise ("1969" as "nineteen sixty-nine") share
    the time of what was heard in their place; a word not heard at all is fitted between its neighbours."""
    words = text.split()
    heard = [(_word_key(str(w.get("text") or "")), float(w.get("start") or 0), float(w.get("end") or 0))
             for w in answer.get("words") or [] if w.get("type", "word") == "word"]
    heard = [h for h in heard if h[0]]
    if not words:
        raise ValueError("No words to time")
    if not heard:
        raise ValueError("No speech was found in the sound")
    times: list = [None] * len(words)
    matcher = difflib.SequenceMatcher(None, [_word_key(w) for w in words], [h[0] for h in heard], autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                times[i1 + k] = heard[j1 + k][1:]
        elif tag == "replace":
            times[i1:i2] = _spread(words[i1:i2], heard[j1][1], heard[j2 - 1][2])
    k = 0
    while k < len(words):   # the words not heard: fitted between their neighbours
        if times[k] is not None:
            k += 1
            continue
        j = k
        while j < len(words) and times[j] is None:
            j += 1
        start = times[k - 1][1] if k else 0.0
        end = times[j][0] if j < len(words) else max(start, heard[-1][2])
        times[k:j] = _spread(words[k:j], start, max(start, end))
        k = j
    return spread_alignment([(w, s, e) for w, (s, e) in zip(words, times)])


# ---------------------------------------------------------------------------- Kokoro on this computer (TASK-099)
# Kokoro's model is small enough for a processor: with the kokoro-onnx package and its model files in
# KOKORO_LOCAL_DIR, KOKORO_ENGINE=local reads Kokoro's voices here, free, and nothing is sent anywhere. The package
# is imported only when a voice is read, so the app runs without it.
KOKORO_LOCAL_PACKAGE = "kokoro_onnx"   # the module that `pip install kokoro-onnx` adds
KOKORO_LOCAL_MODELS = ("kokoro-v1.0.onnx", "kokoro-v1.0.fp16.onnx", "kokoro-v1.0.int8.onnx")   # the first one found
KOKORO_LOCAL_VOICES = "voices-v1.0.bin"
KOKORO_LOCAL_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/"
KOKORO_LOCAL_SIZES = {"kokoro-v1.0.onnx": "326 MB", "voices-v1.0.bin": "28 MB"}
KOKORO_LOCAL_MODEL = "kokoro-onnx"   # what the ledger and a narration's provenance name as the model
KOKORO_LOCAL_PAUSE = 0.3             # seconds of silence between two sentences
# A full stop after one of these does not end a sentence (nor does one after a single letter: an initial)
SENTENCE_ABBREVIATIONS = frozenset(("mr", "mrs", "ms", "dr", "prof", "st", "mt", "vs", "no", "fig", "e.g", "i.e", "u.s"))
_kokoro_lock = threading.Lock()   # one reading at a time: the model uses every core by itself
_kokoro_loaded: dict = {}         # {"key": (the model file and the voices file, and when each changed), "engine"}


def kokoro_local() -> bool:
    """Whether Kokoro's voices are read on this computer (KOKORO_ENGINE local) and not through fal.ai."""
    return config.KOKORO_ENGINE == "local"


def speaks_here(provider) -> bool:
    """Whether a provider's voices are read on this computer: Kokoro's, while KOKORO_ENGINE is local."""
    return provider == "kokoro" and kokoro_local()


def provider_label(provider) -> str:
    """A voice provider as the app names it: "Kokoro (this computer)" while Kokoro is read here."""
    if speaks_here(provider):
        return "Kokoro (this computer)"
    return channels.VOICE_PROVIDERS.get(provider or "", "ElevenLabs")


def voice_model(provider: str, vid: str) -> str:
    """The model a MiniMax or Kokoro voice speaks through: fal.ai's, or kokoro-onnx on this computer."""
    return KOKORO_LOCAL_MODEL if speaks_here(provider) else fal_voice_model(provider, vid)


def kokoro_local_status() -> dict:
    """What reading Kokoro's voices on this computer needs, and what is still missing: {"engine" (KOKORO_ENGINE),
    "ready", "package" (kokoro-onnx is installed), "model" (the model file found, "" for none), "voices" (the voices
    file is there), "folder", "missing" (in words), "steps" (the commands that add what is missing), "problem" (one
    sentence, "" when ready)}. Nothing is loaded."""
    folder = Path(config.KOKORO_LOCAL_DIR)
    try:
        package = KOKORO_LOCAL_PACKAGE in sys.modules or importlib.util.find_spec(KOKORO_LOCAL_PACKAGE) is not None
    except (ImportError, ValueError):
        package = False
    model = next((name for name in KOKORO_LOCAL_MODELS if (folder / name).is_file()), "")
    voices = (folder / KOKORO_LOCAL_VOICES).is_file()
    missing, steps = [], []
    if not package:
        missing.append("the kokoro-onnx package")
        steps.append(f'"{sys.executable}" -m pip install -U kokoro-onnx')
    for name, there in ((KOKORO_LOCAL_MODELS[0], bool(model)), (KOKORO_LOCAL_VOICES, voices)):
        if not there:
            missing.append(f"{name} ({KOKORO_LOCAL_SIZES[name]})")
            steps.append(f'curl -L --create-dirs -o "{folder / name}" {KOKORO_LOCAL_URL}{name}')
    problem = ""
    if missing:
        listed = missing[0] if len(missing) == 1 else f"{', '.join(missing[:-1])} and {missing[-1]}"
        problem = (f"Kokoro cannot be read on this computer yet: {listed} {'is' if len(missing) == 1 else 'are'} "
                   "missing (Settings, Voice generation, gives the commands that install them)")
    return {"engine": config.KOKORO_ENGINE, "ready": not missing, "package": package, "model": model, "voices": voices,
            "folder": str(folder), "missing": missing, "steps": steps, "problem": problem}


def kokoro_local_engine():
    """Kokoro's model on this computer, loaded the first time a voice is read and kept (a changed model file is
    loaded again). Raises RuntimeError saying what is missing, or why it could not start."""
    status = kokoro_local_status()
    if not status["ready"]:
        raise RuntimeError(status["problem"])
    folder = Path(config.KOKORO_LOCAL_DIR)
    model, voices = folder / status["model"], folder / KOKORO_LOCAL_VOICES
    key = (str(model), model.stat().st_mtime_ns, str(voices), voices.stat().st_mtime_ns)
    if _kokoro_loaded.get("key") != key:
        try:
            engine = importlib.import_module(KOKORO_LOCAL_PACKAGE).Kokoro(str(model), str(voices))
        except Exception as e:   # (the package's and onnxruntime's own errors: said as they are)
            raise RuntimeError(f"Kokoro could not start on this computer ({type(e).__name__}: {str(e)[:200]})") from None
        _kokoro_loaded.clear()
        _kokoro_loaded.update(key=key, engine=engine)
    return _kokoro_loaded["engine"]


def spoken_sentences(text: str) -> list[list[str]]:
    """The words of `text`, sentence by sentence. A sentence ends at a word closed by . ! ? or … (quotes and brackets
    after it allowed), but not at a title or an abbreviation (Dr., U.S.), an initial (J.) or before a word in lower
    case: where it is not sure, it does not split."""
    words, out, now = text.split(), [], []
    for k, word in enumerate(words):
        now.append(word)
        bare = word.rstrip("\"'”’)]»")
        after = words[k + 1].lstrip("\"'“‘([«") if k + 1 < len(words) else ""
        if not after or bare[-1:] not in ".!?…":
            continue
        if bare.endswith(".") and not bare.endswith(".."):
            stem = bare[:-1].lstrip("\"'“‘([«").lower()
            if stem in SENTENCE_ABBREVIATIONS or len(stem) == 1:
                continue
        if after[:1].islower():
            continue
        out.append(now)
        now = []
    if now:
        out.append(now)
    return out


def kokoro_local_speak(text: str, mp3: Path, align_path: Path | None, vid: str, what: str = "Narration",
                       project: Path | None = None, task: str = "narrate", speed: float | None = None) -> None:
    """Narrate `text` in a Kokoro voice on this computer into `mp3` (free: nothing leaves the computer), and its
    timings into `align_path` (none when None). It is read sentence by sentence with KOKORO_LOCAL_PAUSE between
    them, so every sentence starts and ends at its true time; inside a sentence the words share its time by their
    length. The ledger keeps it at no cost, with its characters."""
    import numpy as np   # (beside the engine: only a reading needs it)
    sentences = spoken_sentences(text)
    if not sentences:
        raise ValueError("No words to read")
    speed = min(2.0, max(0.5, float(config.VOICE_SPEED if speed is None else speed)))
    lang = "en-gb" if vid[:1] == "b" else "en-us"
    parts, spans, rate, at = [], [], 0, 0
    with _kokoro_lock:
        engine = kokoro_local_engine()
        try:
            known = list(engine.get_voices())
        except Exception:   # (an engine that cannot list its voices is asked for this one all the same)
            known = []
        if known and vid not in known:
            raise RuntimeError(f"Kokoro has no voice {vid} on this computer: {KOKORO_LOCAL_VOICES} has {len(known)} "
                               f"voices, such as {', '.join(known[:3])}")
        for words in sentences:
            try:
                samples, heard_at = engine.create(" ".join(words), voice=vid, speed=speed, lang=lang)
            except Exception as e:
                raise RuntimeError(f"Kokoro could not read this on this computer ({type(e).__name__}: "
                                   f"{str(e)[:200]})") from None
            samples = np.asarray(samples, dtype=np.float32).reshape(-1)
            if not len(samples) or int(heard_at) <= 0 or (rate and int(heard_at) != rate):
                raise RuntimeError("Kokoro answered without a sound on this computer")
            rate = int(heard_at)
            if parts:
                gap = np.zeros(round(KOKORO_LOCAL_PAUSE * rate), dtype=np.float32)
                parts.append(gap)
                at += len(gap)
            spans.append((words, at / rate, (at + len(samples)) / rate))
            parts.append(samples)
            at += len(samples)
    pcm = (np.clip(np.concatenate(parts), -1.0, 1.0) * 32767).astype("<i2")
    part = mp3.with_name(f"{mp3.stem}.local.wav")
    try:
        with wave.open(str(part), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(rate)
            f.writeframes(pcm.tobytes())
        common.run(["ffmpeg", "-y", "-i", part, "-ar", "44100", "-ac", "1", "-b:a", "128k", mp3])
    finally:
        part.unlink(missing_ok=True)
    costs.record_cost(costs.LOCAL_SERVICE, task, what, 0.0, project=project, characters=len(text),
                      model=KOKORO_LOCAL_MODEL, voice=vid)
    if align_path is None:
        return
    align_path.unlink(missing_ok=True)
    common.save_json(align_path, spread_alignment([(w, s, e) for words, start, end in spans
                                                   for w, (s, e) in zip(words, _spread(words, start, end))]))


def kokoro_local_test(vid: str = "af_heart") -> dict:
    """The sample sentence read by Kokoro on this computer, whatever KOKORO_ENGINE says (Settings' test, free):
    {"file" (its name among the voice samples), "seconds" (of sound), "took" (seconds it took to read)}."""
    vid = channels.parse_voice(channels.clean_voice(f"kokoro:{vid}"))[1]
    path = samples_dir() / "kokoro-local-test.mp3"
    path.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    kokoro_local_speak(SAMPLE_TEXT, path, None, vid, what=f"Kokoro on this computer: a test sentence ({vid})")
    return {"file": path.name, "seconds": round(common.media_duration(path), 2), "took": round(time.time() - started, 2)}


def samples_dir() -> Path:
    """Where the samples made of MiniMax and Kokoro voices are kept (in the library folder)."""
    return Path(config.LIBRARY_DIR) / "voice-samples"


def sample_path(provider: str, vid: str) -> Path:
    return samples_dir() / f"{provider}-{re.sub(r'[^A-Za-z0-9_.-]', '_', vid)}.mp3"


def voice_sample(value: str) -> Path:
    """A sample of a MiniMax or Kokoro voice: one sentence read through fal.ai (paid, less than a cent) or, for
    Kokoro while it is read on this computer, here (free), made the first time it is asked for and kept."""
    provider, vid = channels.parse_voice(channels.clean_voice(value))
    if provider not in FAL_VOICES:
        raise ValueError("ElevenLabs gives its voices' samples itself")
    path = sample_path(provider, vid)
    if path.is_file():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.stem}.part.mp3")
    try:
        if speaks_here(provider):
            kokoro_local_speak(SAMPLE_TEXT, part, None, vid, what=f"Voice sample: {provider}:{vid}")
        else:
            fal_speak(SAMPLE_TEXT, part, None, provider, vid, what=f"Voice sample: {provider}:{vid}")
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)
    return path


def fal_voice_list(provider: str) -> list[dict]:
    """MiniMax's or Kokoro's voices, with a sample to play when one was made."""
    if provider == "minimax":
        rows = [(vid, vid.replace("_", " "), about, "MiniMax system voices") for vid, about in MINIMAX_VOICES]
    else:
        rows = [(vid, vid[3:].capitalize(), f"{'female' if vid[1] == 'f' else 'male'} · {accent} English",
                 f"{accent} English") for vid in KOKORO_VOICES for accent in [("American", "British")[vid[0] == "b"]]]
    out = []
    for vid, name, about, group in rows:
        sample = sample_path(provider, vid)
        out.append({"id": f"{provider}:{vid}", "name": name, "provider": provider, "about": about, "group": group,
                    "preview": f"/api/voices/sample/{sample.name}" if sample.is_file() else "", "sample": True})
    return out


_VOICE_LISTS: dict = {}   # provider -> (key, when, voices)


def list_voices(provider: str = "elevenlabs") -> list[dict]:
    """The voices to choose from, each {"id" (as kept), "name", "provider", "about", "preview" (a sample's URL),
    "group"}: ElevenLabs' are those of your account (a free request, kept for ten minutes); MiniMax's and Kokoro's
    are the ones fal.ai documents, each with a sample made on request ("sample")."""
    if provider not in channels.VOICE_PROVIDERS:
        raise ValueError("Unknown voice provider")
    if provider in FAL_VOICES:
        return fal_voice_list(provider)
    if not config.ELEVENLABS_API_KEY:
        raise RuntimeError("Add your ElevenLabs API key (ELEVENLABS_API_KEY) to .env to list its voices; you can "
                           "still paste a voice ID.")
    hit = _VOICE_LISTS.get(provider)
    if hit and hit[0] == config.ELEVENLABS_API_KEY and time.time() - hit[1] < 600:
        return hit[2]
    r = common.HTTP.get("https://api.elevenlabs.io/v1/voices", headers={"xi-api-key": config.ELEVENLABS_API_KEY},
                        timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"ElevenLabs error {r.status_code}: {r.text[:300]}")
    out = []
    for v in r.json().get("voices") or []:
        if not isinstance(v, dict) or not v.get("voice_id"):
            continue
        labels = v.get("labels") if isinstance(v.get("labels"), dict) else {}
        about = " · ".join(str(labels[k]) for k in ("gender", "age", "accent", "description", "use_case") if labels.get(k))
        out.append({"id": str(v["voice_id"]), "name": str(v.get("name") or v["voice_id"]), "provider": "elevenlabs",
                    "about": about, "preview": str(v.get("preview_url") or ""), "group": str(v.get("category") or "")})
    out.sort(key=lambda x: x["name"].lower())
    _VOICE_LISTS[provider] = (config.ELEVENLABS_API_KEY, time.time(), out)
    return out


def stt(path: Path) -> dict:
    """ElevenLabs speech-to-text (Scribe) of a sound file, with the timing of every character: the answer's
    `words` (each with `text`, `start`, `end`, `type` and, when the model gives them, `characters`)."""
    with open(path, "rb") as f:
        r = common.HTTP.post(
            "https://api.elevenlabs.io/v1/speech-to-text",
            headers={"xi-api-key": config.ELEVENLABS_API_KEY},
            data={"model_id": config.ELEVENLABS_STT_MODEL, "timestamps_granularity": "character", "tag_audio_events": "false"},
            files={"file": (path.name, f, "application/octet-stream")},
            timeout=300,
        )
    if r.status_code != 200:
        raise RuntimeError(f"ElevenLabs error {r.status_code}: {r.text[:500]}")
    return r.json()


def stt_alignment(answer: dict) -> dict:
    """The per-character timings file the mouth track and captions read ({characters, start, end}), from a
    speech-to-text answer: a word's own character timings when given, else its characters spread evenly over the
    word; the spacing between words as one space."""
    chars, starts, ends = [], [], []
    for w in answer.get("words") or []:
        if w.get("type") == "audio_event":
            continue
        text, start, end = str(w.get("text") or ""), float(w.get("start") or 0), float(w.get("end") or 0)
        if not text:
            continue
        given = w.get("characters") or []
        if len(given) == len(text):
            for ch in given:
                chars.append(str(ch.get("text") or ""))
                starts.append(float(ch.get("start") or start))
                ends.append(float(ch.get("end") or end))
            continue
        if w.get("type") == "spacing":
            text = " "
        step = max(0.0, end - start) / len(text)
        for i, ch in enumerate(text):
            chars.append(ch)
            starts.append(start + i * step)
            ends.append(start + (i + 1) * step)
    if not chars:
        raise ValueError("No speech was found in the sound")
    return {"characters": chars, "start": starts, "end": ends}


def stt_cues(answer: dict, words_per_cue: int = 7, max_seconds: float = 4.0) -> list[tuple[float, float, str]]:
    """Caption cues (start, end, text in seconds) from a speech-to-text answer: a few words each, broken at
    sentence ends, at `words_per_cue` words or at `max_seconds`."""
    cues, cur, cur_start, cur_end = [], [], 0.0, 0.0
    words = [w for w in (answer.get("words") or []) if w.get("type", "word") == "word" and str(w.get("text") or "").strip()]
    for w in words:
        text, start, end = str(w["text"]).strip(), float(w.get("start") or 0), float(w.get("end") or 0)
        if not cur:
            cur_start = start
        cur.append(text)
        cur_end = max(cur_end, end)
        if text[-1] in ".!?" or len(cur) >= words_per_cue or cur_end - cur_start >= max_seconds:
            cues.append((cur_start, cur_end, " ".join(cur)))
            cur, cur_end = [], 0.0
    if cur:
        cues.append((cur_start, cur_end, " ".join(cur)))
    return cues


def audio_files(project: Path, i: int) -> dict:
    """A scene's narration files: the clip, the clip padded to the scene, its text, its timings, and the voice it
    was made in."""
    return {ext: project / "audio" / f"scene_{i:02d}.{ext}" for ext in ("mp3", "wav", "txt", "json", "voice")}


SILENT_SECONDS, SILENT_MIN, SILENT_MAX = 3.0, 1.0, 15.0   # a silent scene's length: by default, at least, at most


def silent_seconds(scene: dict) -> float | None:
    """How long a silent scene lasts (a scene without narration: a beat to let the previous one sink in, over its
    visual and the music), from its "seconds"; None for a narrated scene."""
    if (scene.get("narration") or "").strip():
        return None
    value = scene.get("seconds")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return SILENT_SECONDS
    return min(max(float(value), SILENT_MIN), SILENT_MAX)


def voiceover_todo(project: Path, script: dict) -> list[int]:
    """Scenes whose narration has no clip yet, was edited since its clip was made, or whose clip is in another
    voice than the video's (silent scenes need none). A clip from before voices were recorded counts as made in the
    channel's voice."""
    todo = []
    current = earlier = None
    for i, scene in enumerate(script["scenes"]):
        if silent_seconds(scene) is not None:
            continue
        f = audio_files(project, i)
        if (not f["mp3"].exists() or not f["txt"].exists()
                or f["txt"].read_text(encoding="utf-8") != scene["narration"].strip()):
            todo.append(i)
            continue
        if current is None:
            current = video_voice(project)["id"]
            earlier = channels.channel_voice(channels.project_channel(project))["id"]
        made = f["voice"].read_text(encoding="utf-8").strip() if f["voice"].exists() else earlier
        if current and made != current:
            todo.append(i)
    return todo


def make_voiceover(project: Path, script: dict) -> list[dict]:
    audio_dir = project / "audio"
    audio_dir.mkdir(exist_ok=True)
    scenes = script["scenes"]
    files = [audio_files(project, i) for i in range(len(scenes))]
    # Regenerate a clip only if the narration was edited since the last run.
    todo = voiceover_todo(project, script)
    voice = None
    keep = kept_parts(project)   # (TASK-113) the read parts of narrations that have pauses
    if todo:
        voice = video_voice(project)   # the video's own, its channel's or the default
        chars = sum(unread_chars(scenes[i]["narration"], keep, voice) for i in todo)
        common.log(f"Voiceover: {len(todo)} scene(s) to synthesize, {chars} characters, voice "
                   f"{voice['name'] or voice['id'] or 'the default'} ({provider_label(voice['provider'])})")
    language = channels.video_language(project)
    tl_path = project / "timeline.json"
    before = common.load_json(tl_path) if tl_path.exists() else []   # (what the narration files were padded to)
    before = before if isinstance(before, list) else []
    timeline = []
    for i, (scene, f) in enumerate(zip(scenes, files)):
        text = scene["narration"].strip()
        if i in todo:
            common.log(f"Voiceover {i + 1}/{len(scenes)}")
            prev_text = scenes[i - 1]["narration"] if i > 0 else ""
            next_text = scenes[i + 1]["narration"] if i + 1 < len(scenes) else ""
            speak(text, f["mp3"], f["json"], prev_text, next_text, voice, what=f"Narration of scene {i + 1}",
                  project=project, language=language, keep=keep)
            f["txt"].write_text(text, encoding="utf-8")
            f["voice"].write_text(voice["id"], encoding="utf-8")
            f["wav"].unlink(missing_ok=True)
        silent = silent_seconds(scene) is not None
        entry = scene_entry(scene, 0.0 if silent else common.media_duration(f["mp3"]), i, len(scenes))
        # The narration file is padded to the scene's length (a silent scene's is silence): made again when that
        # changed (a new pause setting), or when the scene became silent or narrated
        made = before[i] if i < len(before) and isinstance(before[i], dict) else {}
        if not f["wav"].exists() or made.get("frames") != entry["frames"] or bool(made.get("silent")) != silent:
            source = ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"] if silent else ["-i", f["mp3"], "-af", "apad"]
            common.run(["ffmpeg", "-y", *source, "-t", f"{entry['duration']:.4f}", "-ar", "44100", "-ac", "2", f["wav"]])
        timeline.append(entry)
    common.save_json(tl_path, timeline)
    if todo:   # (the kept parts that no scene's narration uses any more)
        prune_parts(keep, [s["narration"] for s in scenes if silent_seconds(s) is None], voice)
        pace = narration_pace(project, script, [])   # (TASK-114) a new reading that is much faster than the others
        for i in todo:
            if pace[i] and pace[i]["fast"]:
                common.log(f"Scene {i + 1} was read at {pace[i]['wpm']:.0f} words a minute, this video's scenes "
                           f"usually at about {pace[i]['usual']:.0f}: it may sound rushed. Regenerate voice on the "
                           "Script tab gives another take; a [pause] after a short sentence slows it down")
    if voice and voice["id"] and voice["from"] != "video":   # the video keeps the voice it was narrated in
        common.save_meta(project, dict(common.load_meta(project), voice={"id": voice["id"], "name": voice["name"]}))
    common.log(f"Narration length: {sum(t['duration'] for t in timeline) / 60:.1f} min")
    return timeline


# ---------------------------------------------------------------------------- a narration read too fast (TASK-114)
# A voice now and then reads one scene in a single breath. Each reading is measured from its timings, in words a
# minute from its first word to its last (a pause inside the line counts: it is part of how the scene sounds), and
# compared with the video's usual pace, so a faster voice, a speed setting or another language changes nothing.
PACE_MIN_WORDS = 8     # a shorter line is not judged, and is no part of the usual pace (its measure says little)
PACE_MIN_SCENES = 4    # the measured scenes a video needs before one of them can stand out
_pace_kept: dict = {}  # a timings file's measure, kept while the file is the same


def speech_pace(align: dict) -> tuple[int, float] | None:
    """(words, seconds from the first word's start to the last word's end) of a reading, from its timings; None
    when they hold no words or no time."""
    chars, starts, ends = align["characters"], align["start"], align["end"]
    said = [k for k, ch in enumerate(chars) if not str(ch).isspace()]
    if not said:
        return None
    seconds = float(ends[said[-1]]) - float(starts[said[0]])
    return (len("".join(chars).split()), seconds) if seconds > 0 else None


def scene_pace(project: Path, i: int) -> tuple[int, float] | None:
    """Scene i's reading as speech_pace measures it, from its saved timings; None when there are none to read."""
    path = audio_files(project, i)["json"]
    try:
        stat = path.stat()
    except OSError:
        return None
    same = (stat.st_mtime_ns, stat.st_size)
    kept = _pace_kept.get(str(path))
    if kept and kept[0] == same:
        return kept[1]
    try:
        measured = speech_pace(common.load_json(path))
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        measured = None
    _pace_kept[str(path)] = (same, measured)
    return measured


def narration_pace(project: Path, script: dict, todo: list[int] | None = None) -> list[dict | None]:
    """How fast each scene's narration was read: per scene {"wpm": its words a minute, "usual": the video's usual
    pace (the median of its measured scenes), "fast": whether it is more than VOICE_PACE_LIMIT percent over that},
    or None for a scene that is silent, not narrated, narrated before its line changed (`todo`: voiceover_todo's
    answer when the caller has it), without timings, or shorter than PACE_MIN_WORDS words. No scene is fast in a
    video with fewer than PACE_MIN_SCENES measured scenes, or with the limit at 0."""
    scenes = script["scenes"]
    todo = voiceover_todo(project, script) if todo is None else todo
    wpm: list[float | None] = []
    for i, scene in enumerate(scenes):
        measured = None if silent_seconds(scene) is not None or i in todo else scene_pace(project, i)
        wpm.append(measured[0] * 60 / measured[1] if measured and measured[0] >= PACE_MIN_WORDS else None)
    known = sorted(w for w in wpm if w is not None)
    if not known:
        return [None] * len(scenes)
    half = len(known) // 2
    usual = known[half] if len(known) % 2 else (known[half - 1] + known[half]) / 2
    limit = config.VOICE_PACE_LIMIT if len(known) >= PACE_MIN_SCENES else 0
    return [None if w is None else {"wpm": round(w, 1), "usual": round(usual, 1),
                                    "fast": bool(limit > 0 and w > usual * (1 + limit / 100))} for w in wpm]


MAX_PAUSE = 3.0   # the longest pause a scene may set for itself (as SCENE_PAUSE)


def own_pause(scene: dict | None) -> float | None:
    """The pause a scene sets for itself after its narration ("pause", 0 to MAX_PAUSE seconds), or None: it
    follows SCENE_PAUSE."""
    value = (scene or {}).get("pause")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return min(max(float(value), 0.0), MAX_PAUSE)


def scene_pause(i: int, n: int, scene: dict | None = None) -> float:
    """Seconds after scene i's narration (of n scenes): the scene's own pause, else SCENE_PAUSE; for the last scene
    the ending (END_PAUSE) when one is set."""
    if i == n - 1 and config.END_PAUSE > 0:
        return config.END_PAUSE
    own = own_pause(scene)
    return config.SCENE_PAUSE if own is None else own


def scene_timing(speech: float, pause: float) -> dict:
    """A timeline entry: the narration's length, the pause after it, and the scene's length in seconds and frames."""
    frames = round((speech + pause) * config.FPS)
    return {"speech": speech, "pause": pause, "duration": frames / config.FPS, "frames": frames}


def scene_entry(scene: dict, speech: float, i: int, n: int) -> dict:
    """Scene i's timeline entry (of n scenes): its narration (`speech` seconds) and the pause after it, or for a
    silent scene just its own length ("silent": true)."""
    seconds = silent_seconds(scene)
    if seconds is not None:
        return dict(scene_timing(0.0, seconds), silent=True)
    entry = scene_timing(speech, scene_pause(i, n, scene))
    if i == n - 1 and config.END_PAUSE > 0:   # (the pause it has without the ending, for the Short)
        own = own_pause(scene)
        entry["plain"] = config.SCENE_PAUSE if own is None else own
    return entry


def without_ending(timeline: list[dict]) -> list[dict]:
    """The timeline with its last scene pausing like the others instead of holding for the ending (for the Short,
    which can end on the video's last scene). A silent last scene keeps its own length."""
    if not timeline or "pause" not in timeline[-1] or timeline[-1].get("silent"):
        return timeline
    # (the pause it has without the ending, else, in a timeline saved before that was kept, the one the other
    # scenes were timed with; never longer than the narration file is padded to)
    usual = timeline[-1]["plain"] if "plain" in timeline[-1] else \
        next((t["pause"] for t in reversed(timeline[:-1]) if "pause" in t and not t.get("silent")), config.SCENE_PAUSE)
    if usual >= timeline[-1]["pause"]:
        return timeline
    return timeline[:-1] + [scene_timing(timeline[-1]["speech"], usual)]


def current_timeline(project: Path, script: dict) -> list[dict]:
    """Real scene lengths when the voiceover is complete, otherwise estimates from word counts. Either way with the
    pauses now set (SCENE_PAUSE, END_PAUSE and each scene's own), as the next render will time them."""
    tl_path = project / "timeline.json"
    if tl_path.exists() and not voiceover_todo(project, script):
        tl = common.load_json(tl_path)
        if len(tl) == len(script["scenes"]):
            return [scene_entry(scene, t["speech"], i, len(tl)) for i, (scene, t) in enumerate(zip(script["scenes"], tl))]
    return estimated_timeline(script)


def estimated_timeline(script: dict) -> list[dict]:
    """Scene lengths guessed from word counts, for picking visuals before the voiceover exists."""
    n = len(script["scenes"])
    return [scene_entry(scene, estimated_speech(scene["narration"]), i, n) for i, scene in enumerate(script["scenes"])]


def estimated_speech(text: str) -> float:
    """About how long a narration takes to say: its words at WORDS_PER_MINUTE, and its pauses."""
    parts = common.pause_parts(text)
    return (sum(len(words.split()) for words, _ in parts) * 60 / config.WORDS_PER_MINUTE
            + sum(after for _, after in parts))


def elevenlabs_usage() -> dict:
    """Characters used and left on the ElevenLabs plan this billing period, or {"error": ...}."""
    if not config.ELEVENLABS_API_KEY:
        return {"error": "ELEVENLABS_API_KEY is not set"}
    try:
        r = common.HTTP.get("https://api.elevenlabs.io/v1/user/subscription",
                     headers={"xi-api-key": config.ELEVENLABS_API_KEY}, timeout=20)
    except requests.RequestException as e:
        return {"error": f"Could not reach ElevenLabs ({type(e).__name__})"}
    if r.status_code in (401, 403):
        return {"error": "Your API key cannot read the subscription. In ElevenLabs, give the key the "
                         "User: Read permission to see your balance here."}
    if r.status_code != 200:
        return {"error": f"ElevenLabs answered with error {r.status_code}"}
    d = r.json()
    used, limit = int(d.get("character_count") or 0), int(d.get("character_limit") or 0)
    return {"used": used, "limit": limit, "left": max(limit - used, 0),
            "resets": d.get("next_character_count_reset_unix"), "tier": d.get("tier")}
