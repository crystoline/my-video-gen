"""A live check of the services, run deliberately from a terminal: one smallest call to each, so a wrong key,
voice or sign-in shows up for a fraction of a cent instead of in the middle of a video.

    python pipeline.py --smoke          # the plan: what each call does and costs, and what is not set up yet
    python pipeline.py --smoke --yes    # make the calls

The tests never reach a real service: they check the plan and run the checks with every service faked
(tests/test_smoke.py). The calls are recorded in costs.json in the projects folder, as topic ideas are.
"""

from __future__ import annotations

import io
import os
import tempfile
import time
from pathlib import Path

from pydantic import BaseModel

from . import assistant, channels, claude, common, config, costs, instagram, scene3d, visuals, voice, youtube


SMOKE_TASK = "smoke"      # the task the calls are recorded under (costs.TASK_LABELS names it)
SMOKE_TEXT = "Hello."     # what ElevenLabs reads: the fewest characters that make a sound
SMOKE_TOKENS = {"input_tokens": 60, "output_tokens": 12, "cache_write_tokens": 0, "cache_write_1h_tokens": 0,
                "cache_read_tokens": 0, "searches": 0}   # about what the Claude check uses, for its estimate
SMOKE_SECONDS = 1.0       # about how long the sound ElevenLabs reads is, for the transcription's estimate
SMOKE_IDS = ("claude", "assistant", "fal", "narrate", "transcribe", "youtube", "instagram", "blender")
SMOKE_ASK = "This is a connection check from the app, not the creator. Answer with the single word: ok"
SMOKE_MARKS = {"ok": "✓", "failed": "✗", "skipped": "–"}


class SmokeAnswer(BaseModel):
    ok: bool


class SmokeSkipped(Exception):
    """A check that cannot run because an earlier one did not give it what it needs."""


def smoke_voice() -> str:
    """The voice the narration check uses (as kept): the default channel's, else ELEVENLABS_VOICE_ID."""
    return channels.get_channel().get("voice_id") or config.ELEVENLABS_VOICE_ID


def smoke_assistant_tokens() -> int:
    """About how many tokens the Assistant's instructions and tools are (what its check sends, and caches)."""
    import json
    return (len(assistant.system_text()) + len(json.dumps(assistant.assist_definitions()))) // 3


def smoke_checks() -> list[dict]:
    """The plan: for each service, what its smallest call does, what it costs (`usd`: 0 for a free call, None when
    the price is not set, with `unit` saying what is billed) and what stops it (`blocked`, empty when it can run).
    Nothing is called."""
    model = config.ANTHROPIC_MODEL
    tts_price, stt_price = config.ELEVENLABS_COST_PER_1K, config.ELEVENLABS_STT_COST_PER_HOUR
    voice_id = smoke_voice() if config.ELEVENLABS_API_KEY else ""
    el_missing = "" if config.ELEVENLABS_API_KEY else "ELEVENLABS_API_KEY is missing from .env"
    provider, vid = channels.parse_voice(smoke_voice())
    if voice.speaks_here(provider):   # (TASK-099) the default channel's Kokoro voice is read on this computer
        narrate = {"id": "narrate", "service": costs.LOCAL_SERVICE,
                   "what": f"read “{SMOKE_TEXT}” aloud (Kokoro on this computer, voice {vid})",
                   "usd": 0.0, "unit": "free", "blocked": voice.kokoro_local_status()["problem"]}
    elif provider in voice.FAL_VOICES:   # the default channel speaks through fal.ai (MiniMax or Kokoro)
        narrate = {"id": "narrate", "service": "fal.ai",
                   "what": f"read “{SMOKE_TEXT}” aloud ({voice.fal_voice_model(provider, vid)}, voice {vid})",
                   "usd": voice.fal_voice_usd(provider, len(SMOKE_TEXT), timings=False),
                   "unit": f"{len(SMOKE_TEXT)} characters",
                   "blocked": "" if config.FAL_KEY else "FAL_KEY is missing from .env (the default channel's voice "
                                                        "speaks through fal.ai)"}
    else:
        narrate = {"id": "narrate", "service": "ElevenLabs",
                   "what": f"read “{SMOKE_TEXT}” aloud ({config.ELEVENLABS_MODEL}, voice {voice_id or '?'})",
                   "usd": len(SMOKE_TEXT) / 1000 * tts_price if tts_price > 0 else None,
                   "unit": f"{len(SMOKE_TEXT)} characters",
                   "blocked": el_missing or ("" if voice_id else "No voice: set ELEVENLABS_VOICE_ID in .env, or give "
                                                                 "the default channel a voice in Settings")}
    return [
        {"id": "claude", "service": "Claude", "what": f"ask {model} for a one-word answer",
         "usd": claude.claude_usd(model, SMOKE_TOKENS), "unit": "about 70 tokens",
         "blocked": "" if os.getenv("ANTHROPIC_API_KEY") else "ANTHROPIC_API_KEY is missing from .env"},
        {"id": "assistant", "service": "Assistant",
         "what": f"send {config.ASSISTANT_MODEL} one Assistant request (its instructions and tools) for a one-word answer",
         "usd": claude.claude_usd(config.ASSISTANT_MODEL, dict(SMOKE_TOKENS, input_tokens=40, output_tokens=300,
                                                               cache_write_tokens=smoke_assistant_tokens())),
         "unit": f"about {smoke_assistant_tokens():,} tokens",
         "blocked": "" if os.getenv("ANTHROPIC_API_KEY") else "ANTHROPIC_API_KEY is missing from .env"},
        {"id": "fal", "service": "fal.ai",
         "what": f"remove the background of a 16-pixel picture ({config.AI_REMOVE_BG_MODEL})",
         "usd": config.AI_REMOVE_BG_COST, "unit": "1 picture",
         "blocked": "" if visuals.ai_enabled() else "FAL_KEY is missing from .env, or AI visuals are off (AI_VISUALS)"},
        narrate,
        {"id": "transcribe", "service": "ElevenLabs", "what": f"transcribe that sound ({config.ELEVENLABS_STT_MODEL})",
         "usd": SMOKE_SECONDS / 3600 * stt_price if stt_price > 0 else None, "unit": "about a second of sound",
         "blocked": el_missing},
        {"id": "youtube", "service": "YouTube", "what": "look up the signed-in channel", "usd": 0.0, "unit": "free",
         "blocked": "" if config.YT_TOKEN.exists() else "Not signed in to YouTube (python pipeline.py --login)"},
        {"id": "instagram", "service": "Instagram", "what": "look up the account and its posting quota", "usd": 0.0,
         "unit": "free", "blocked": "" if instagram.ig_enabled() else instagram.IG_NOT_SET_UP},
        {"id": "blender", "service": "Blender",
         "what": f"render one small frame on this computer ({(blender := scene3d.blender_status())['name'] or 'Blender'})",
         "usd": 0.0, "unit": "free", "blocked": blender["problem"]},
    ]


# ---------------------------------------------------------------------------- the calls
def smoke_claude(state: dict) -> str:
    answer = claude.claude_json(config.ANTHROPIC_MODEL, "You are checking a connection. Answer with the JSON asked "
                                "for and nothing else.", "Set ok to true.", SmokeAnswer, max_tokens=64, task=SMOKE_TASK)
    if not answer.ok:   # (claude_json recorded the tokens)
        raise RuntimeError("Claude answered, but not with ok: true")
    return f"{config.ANTHROPIC_MODEL} answered"


def smoke_assistant(state: dict) -> str:
    """One request as a turn sends it (the model, effort, fallback, caching, the system prompt and every tool), with
    tools not to be used: the API checks the request's shape, which the tests' fake Claude cannot."""
    resp = assistant.assist_request(None, None, [{"role": "user", "content": SMOKE_ASK}], 0, True)
    claude.record_usage(config.ASSISTANT_MODEL, SMOKE_TASK, [resp])
    if getattr(resp, "stop_reason", None) == "refusal":
        raise RuntimeError("Claude declined the check")
    said = " ".join(d.get("text") or "" for d in (b.to_dict() for b in resp.content) if d.get("type") == "text").strip()
    model, fallback = assistant.answered_by(resp)
    answered = "streamed its answer" if config.ASSISTANT_STREAM else "answered"
    return (f"{model} took the request with {len(assistant.ASSIST_TOOLS)} tools and {answered} “{said[:40]}”"
            + (" (a fallback model answered)" if fallback else ""))


def smoke_picture() -> bytes:
    """A 16-pixel PNG with a red square on white: the least a matting model can be asked to cut out."""
    from PIL import Image
    img = Image.new("RGB", (16, 16), (255, 255, 255))
    for x in range(4, 12):
        for y in range(4, 12):
            img.putpixel((x, y), (200, 30, 30))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def smoke_fal(state: dict) -> str:
    model = config.AI_REMOVE_BG_MODEL
    url = visuals.fal_upload(smoke_picture(), "image/png", "smoke.png")
    result = visuals.fal_run(model, {"image_url": url})   # a refused request raises before anything is billed
    costs.record_cost("fal.ai", SMOKE_TASK, "Live check: the background of a 16-pixel picture removed",
                      usd=config.AI_REMOVE_BG_COST, model=model, count=1)
    out = result.get("image") or (result.get("images") or [{}])[0] or {}
    if not out.get("url"):
        raise RuntimeError(f"{model} answered without a picture ({str(result)[:200]})")
    return f"{model} answered with a picture"


def smoke_narrate(state: dict) -> str:
    mp3, align = state["tmp"] / "smoke.mp3", state["tmp"] / "smoke.align.json"
    provider, vid = channels.parse_voice(smoke_voice())
    if provider in voice.FAL_VOICES:   # (fal_speak records the spend; Kokoro on this computer spends nothing)
        if voice.speaks_here(provider):
            voice.kokoro_local_speak(SMOKE_TEXT, mp3, None, vid, what=f"Live check: “{SMOKE_TEXT}” read aloud",
                                     task=SMOKE_TASK)
        else:
            voice.fal_speak(SMOKE_TEXT, mp3, None, provider, vid, what=f"Live check: “{SMOKE_TEXT}” read aloud",
                            task=SMOKE_TASK)
        if not mp3.exists() or mp3.stat().st_size == 0:
            raise RuntimeError("fal.ai answered without a sound")
        try:
            seconds = common.media_duration(mp3)
        except (RuntimeError, OSError, ValueError):
            seconds = 0.0
        state["sound"], state["seconds"] = mp3, seconds or SMOKE_SECONDS
        return f"{mp3.stat().st_size:,} bytes of sound from {voice.voice_model(provider, vid)}"
    voice.tts(SMOKE_TEXT, mp3, align, voice_id=smoke_voice())
    costs.record_cost("ElevenLabs", SMOKE_TASK, f"Live check: “{SMOKE_TEXT}” read aloud", characters=len(SMOKE_TEXT),
                      model=config.ELEVENLABS_MODEL)
    if not mp3.exists() or mp3.stat().st_size == 0:
        raise RuntimeError("ElevenLabs answered without a sound")
    seconds = 0.0
    if align.exists():
        try:
            seconds = float((common.load_json(align).get("end") or [0])[-1])
        except (ValueError, TypeError, IndexError, KeyError, AttributeError):
            seconds = 0.0
    state["sound"], state["seconds"] = mp3, seconds or SMOKE_SECONDS
    timed = f"{seconds:.1f} s with word timings" if seconds else "without word timings"
    return f"{mp3.stat().st_size:,} bytes of sound, {timed}"


def smoke_transcribe(state: dict) -> str:
    sound = state.get("sound")
    if not sound:
        raise SmokeSkipped("the narration check made no sound to transcribe")
    answer = voice.stt(sound)
    seconds, price = state.get("seconds") or SMOKE_SECONDS, config.ELEVENLABS_STT_COST_PER_HOUR
    costs.record_cost("ElevenLabs", SMOKE_TASK, "Live check: that sound transcribed",
                      usd=seconds / 3600 * price if price > 0 else None, seconds=round(seconds, 2),
                      model=config.ELEVENLABS_STT_MODEL)
    heard = " ".join(str(answer.get("text") or "").split())
    if not heard:
        raise RuntimeError("ElevenLabs answered without any words")
    return f"heard “{heard[:60]}”"


def smoke_youtube(state: dict) -> str:
    c = youtube.youtube_channel()
    return f"signed in as {c['title']} ({c['url']})"


def smoke_instagram(state: dict) -> str:
    a = instagram.ig_account()
    quota = f", {a['quota_usage']} of {a['quota_total']} posts used today" if a.get("quota_total") is not None else ""
    return f"@{a.get('username') or a['id']}{quota}"


def smoke_blender(state: dict) -> str:
    made = scene3d.blender_test_frame(state["tmp"])
    return (f"{scene3d.blender_status()['name']} rendered a frame"
            + (f" on {made['renderer']}" if made["renderer"] else ""))


SMOKE_RUNNERS = {"claude": smoke_claude, "assistant": smoke_assistant, "fal": smoke_fal, "narrate": smoke_narrate, "transcribe": smoke_transcribe,
                 "youtube": smoke_youtube, "instagram": smoke_instagram, "blender": smoke_blender}


# ---------------------------------------------------------------------------- the command
def smoke_run(only: set[str] | None = None, say=print) -> list[dict]:
    """Make the calls of the checks that can run (all of them, or `only` these ids), one after another, each
    recorded in the ledger outside any video; a failure does not stop the others. Each check comes back with its
    status (ok, failed or skipped), a note and the seconds it took."""
    results = []
    with tempfile.TemporaryDirectory(prefix="mvg-smoke-") as tmp:
        state = {"tmp": Path(tmp)}
        for check in smoke_checks():
            if (only is not None and check["id"] not in only) or check["blocked"]:
                continue
            started = time.time()
            try:
                note, status = SMOKE_RUNNERS[check["id"]](state), "ok"
            except SmokeSkipped as e:
                note, status = str(e), "skipped"
            except Exception as e:   # noqa: BLE001 (the other services are still checked)
                note, status = f"{type(e).__name__}: {str(e)[:300]}".replace("\n", " "), "failed"
            results.append({**check, "status": status, "note": note, "seconds": round(time.time() - started, 1)})
            say(f"  {SMOKE_MARKS[status]} {check['service']}: {note} ({results[-1]['seconds']} s)")
    return results


def smoke_spend(checks: list[dict]) -> str:
    """What these checks cost together: the priced part in dollars, then what is unpriced in its own units."""
    priced = sum(c["usd"] for c in checks if c["usd"])
    unpriced = [c["unit"] for c in checks if c["usd"] is None]
    parts = []
    if priced:
        parts.append(f"about {costs.usd_text(priced)}")
    if unpriced:
        parts.append(f"{' and '.join(unpriced)} at your ElevenLabs plan's price (set ELEVENLABS_COST_PER_1K and "
                     f"ELEVENLABS_STT_COST_PER_HOUR in Settings to see it in dollars)")
    return ", plus ".join(parts) if parts else "nothing (these calls are free)"


def smoke_price(check: dict) -> str:
    if check["usd"] is None:
        return f"{check['unit']}, unpriced"
    return "free" if check["usd"] == 0 else costs.usd_text(check["usd"])


def smoke_main(yes: bool, only: str | None = None, say=print) -> int:
    """The command: print the plan and, with `yes`, make the calls. The exit code is 0 when every call answered,
    1 when one failed or nothing could run, 2 for an unknown check in `only`."""
    wanted = {s.strip().lower() for s in (only or "").split(",") if s.strip()}
    unknown = wanted - set(SMOKE_IDS)
    if unknown:
        say(f"Unknown check: {', '.join(sorted(unknown))}. The checks are: {', '.join(SMOKE_IDS)}")
        return 2
    checks = [c for c in smoke_checks() if not wanted or c["id"] in wanted]
    say("Live check of the services: one smallest call to each.")
    for c in checks:
        say(f"  {c['service']:<11} {c['what']:<72} {smoke_price(c)}")
        if c["blocked"]:
            say(f"  {'':<11} not ready: {c['blocked']}")
    ready = [c for c in checks if not c["blocked"]]
    if not ready:
        say("Nothing can be checked yet: finish the setup above first.")
        return 1
    say(f"Planned spend: {smoke_spend(ready)}; recorded in {costs.ledger_path(None)}.")
    if not yes:
        say("Nothing was called. Add --yes to make these calls.")
        return 0
    say("Calling…")
    results = smoke_run({c["id"] for c in ready}, say)
    ok = [r for r in results if r["status"] == "ok"]
    failed = [r for r in results if r["status"] == "failed"]
    skipped = [r for r in results if r["status"] == "skipped"]
    summary = f"{len(ok)} of {len(results)} calls answered"
    if failed:
        summary += f", {len(failed)} failed"
    if skipped:
        summary += f", {len(skipped)} skipped"
    if len(ready) < len(checks):
        summary += f", {len(checks) - len(ready)} not ready"
    say(f"{summary}. Spent: {smoke_spend(ok)}.")
    return 1 if failed else 0
