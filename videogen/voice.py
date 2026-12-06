"""The voiceover: ElevenLabs narrates each scene into its own file, so visuals line up exactly, and only
changed scenes are narrated again.
"""

from __future__ import annotations

import base64
import time
from pathlib import Path

import requests

from . import config, common, costs, channels


def tts(text: str, mp3: Path, align_path: Path, prev_text: str = "", next_text: str = "",
        voice_id: str | None = None) -> None:
    body = {
        "text": text,
        "model_id": config.ELEVENLABS_MODEL,
        "voice_settings": {"stability": config.VOICE_STABILITY, "similarity_boost": config.VOICE_SIMILARITY,
                           "style": config.VOICE_STYLE, "use_speaker_boost": config.VOICE_SPEAKER_BOOST,
                           "speed": config.VOICE_SPEED},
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


def video_voice(project: Path) -> dict:
    """The voice a video is narrated in: its own (chosen on the Video tab, or kept from its first narration), else
    its channel's, else ELEVENLABS_VOICE_ID. {"id" (as kept), "name", "from" ("video", "channel", "settings" or ""
    for none), "provider", "voice_id" (the provider's own ID)}."""
    own = common.load_meta(project).get("voice")
    if isinstance(own, dict) and own.get("id"):
        v = {"id": str(own["id"]), "name": str(own.get("name") or ""), "from": "video"}
    else:
        v = channels.channel_voice(channels.project_channel(project))
    provider, vid = channels.parse_voice(v["id"])
    return dict(v, provider=provider, voice_id=vid)


def speak(text: str, mp3: Path, align_path: Path, prev_text: str = "", next_text: str = "", voice: dict | None = None) -> None:
    """Narrate `text` into `mp3`, with its per-character timings in `align_path`, in `voice` (as video_voice gives
    it; the default voice when none)."""
    voice = voice or {}
    if voice.get("from") in ("video", "channel") and voice.get("voice_id"):
        tts(text, mp3, align_path, prev_text, next_text, voice_id=voice["voice_id"])
    else:
        tts(text, mp3, align_path, prev_text, next_text)


_VOICE_LISTS: dict = {}   # provider -> (key, when, voices)


def list_voices(provider: str = "elevenlabs") -> list[dict]:
    """The voices to choose from, each {"id" (as kept), "name", "provider", "about", "preview" (a sample's URL),
    "group"}: ElevenLabs' are those of your account (a free request, kept for ten minutes)."""
    if provider not in channels.VOICE_PROVIDERS:
        raise ValueError("Unknown voice provider")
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
    if todo:
        chars = sum(len(scenes[i]["narration"].strip()) for i in todo)
        voice = video_voice(project)   # the video's own, its channel's or the default
        common.log(f"Voiceover: {len(todo)} scene(s) to synthesize, {chars} characters, voice "
                   f"{voice['name'] or voice['id'] or 'the default'}")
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
            speak(text, f["mp3"], f["json"], prev_text, next_text, voice)
            costs.record_cost("ElevenLabs", "narrate", f"Narration of scene {i + 1}", project=project,
                              characters=len(text), model=config.ELEVENLABS_MODEL)   # only `text` is billed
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
    if voice and voice["id"] and voice["from"] != "video":   # the video keeps the voice it was narrated in
        common.save_meta(project, dict(common.load_meta(project), voice={"id": voice["id"], "name": voice["name"]}))
    common.log(f"Narration length: {sum(t['duration'] for t in timeline) / 60:.1f} min")
    return timeline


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
    return [scene_entry(scene, len(scene["narration"].split()) * 60 / config.WORDS_PER_MINUTE, i, n)
            for i, scene in enumerate(script["scenes"])]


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
