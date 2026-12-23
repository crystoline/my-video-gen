"""Helpers shared by the tests: fakes for the paid services and small API shortcuts."""
from __future__ import annotations

import io
import itertools
import os
import shutil
import time
from pathlib import Path

import pytest
from PIL import Image

import pipeline as pl

H = {"X-Requested-By": "myvideogen"}
HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="FFmpeg is not installed")
# The Blender on this computer, wherever the test environment's BLENDER_PATH points: only the tests marked
# needs_blender start it (a few frames at 320x180); every other test uses fake_blender or a faked run
REAL_BLENDER = pl.find_blender("")
needs_blender = pytest.mark.skipif(not REAL_BLENDER, reason="Blender is not installed")
_topics = itertools.count(1)


def fake_blender(folder: Path, version: str = "4.5.18 LTS", says: str | None = None) -> Path:
    """A stand-in for Blender's program that only answers --version (`says`: its whole answer instead), and counts
    how often it was asked in <folder>/asked.txt."""
    folder.mkdir(parents=True, exist_ok=True)
    line = says if says is not None else f"Blender {version}"
    if os.name == "nt":
        path = folder / "blender.bat"
        path.write_text(f"@echo x>>\"%~dp0asked.txt\"\r\n@echo {line}\r\n", encoding="utf-8")
    else:
        path = folder / "blender"
        path.write_text(f"#!/bin/sh\necho x >> \"$(dirname \"$0\")/asked.txt\"\necho '{line}'\n", encoding="utf-8")
        path.chmod(0o755)
    return path


def png_bytes(color=(40, 80, 160), size=(1600, 900)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


class Fakes:
    """Stand-ins for Claude, ElevenLabs, the stock searches, downloads and the YouTube upload."""

    def __init__(self):
        self.visuals = 0
        self.tts_calls: list[str] = []
        self.uploads: list = []
        self.factcheck_delay = 0.0
        self.scene_count = 4
        self.plans: list = []
        self.factchecks = 0
        self.channels_used: list = []
        self.voices: list = []
        self.speeds: list = []
        self.prompt_calls: list = []
        self.direction_calls: list = []
        self.plan_calls: list = []
        self.music_calls = 0
        self.extras_calls = 0
        self.plan: list = []   # what plan_visuals_auto answers (per scene dicts), when set

    def write_script(self, topic, minutes, previous, channel=None):
        self.channels_used.append((channel or {}).get("id"))
        return {"title": f"Title for {topic}", "description": "Desc", "tags": ["a", "b"],
                "thumbnail_text": "BIG TEXT", "topic": topic,
                "scenes": [{"narration": f"This is narration number {k} for the test video.",
                            "visual": {"source": "nasa", "query": f"query {k}"}} for k in range(self.scene_count)]}

    def plan_visuals(self, title, narrations, channel=None):
        self.plans.append(list(narrations))
        return {"description": f"About {title}", "tags": ["one", "two"], "thumbnail_text": "WOW",
                "visuals": [{"source": "stock_photo", "query": f"planned {k}"} for k in range(len(narrations))]}

    def fact_check(self, script, project_dir, channel=None):
        self.factchecks += 1
        time.sleep(self.factcheck_delay)
        (project_dir / "factcheck_notes.md").write_text("Full notes", encoding="utf-8")
        return {"issues": [{"scene": 2, "problem": "Wrong number", "fixed_narration": "Corrected scene two.",
                            "source": "https://example.org"}], "claims_to_verify": ["Check this"], "searches": 3}

    def write_image_prompts(self, script, scenes, channel=None):
        self.prompt_calls.append(list(scenes))
        script.setdefault("image_style", "Fake style: photorealistic, 35 mm, muted colours.")
        for i in scenes:
            script["scenes"][i]["visual"]["prompt"] = f"Written prompt for scene {i + 1}"
        return len(scenes)

    def suggest_direction(self, script, scenes=None):
        """Records the call and changes nothing, so other tests see the script as written."""
        self.direction_calls.append(len(script["scenes"]))
        return {"transitions": 0, "motions": 0, "pauses": 0, "origin": None}

    def plan_visuals_auto(self, script, scenes, max_ai, animate_ok, channel=None):
        """Answers self.plan for the scenes asked (or nothing), recording the budget it was given."""
        self.plan_calls.append((list(scenes), max_ai, animate_ok))
        return [dict(p) for p in self.plan if p["scene"] in scenes]

    def suggest_music_cues(self, script):
        self.music_calls += 1
        return 0

    def suggest_extras(self, script):
        self.extras_calls += 1
        return {"callouts": 0, "charts": 0}

    def find_visual(self, scene, used, min_seconds):
        self.visuals += 1
        return {"kind": "image", "url": f"https://example.org/img{self.visuals}.png", "id": f"fake:{self.visuals}",
                "credit": f"Fake credit {self.visuals}", "provider": "NASA", "chosen": "auto"}

    def download(self, url, dest):
        shade = (self.visuals * 37) % 255
        dest.write_bytes(png_bytes((shade, 100, 255 - shade)))

    def tts(self, text, mp3, align_path, prev_text="", next_text="", voice_id=None, speed=None):
        """A sine tone as long as the text would take to say, with evenly spread character timing."""
        self.tts_calls.append(mp3.name)
        self.voices.append(voice_id)
        self.speeds.append(speed)
        dur = 0.8 + 0.035 * len(text)
        pl.run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"sine=frequency=330:duration={dur:.2f}",
                "-ar", "44100", "-ac", "1", mp3])
        step = dur / len(text)
        pl.save_json(align_path, {"characters": list(text), "start": [i * step for i in range(len(text))],
                                  "end": [(i + 1) * step for i in range(len(text))]})

    def upload(self, project, script, assets, args, progress=None):
        self.uploads.append(args)
        if progress:   # (as the real upload tells it: TASK-144)
            progress("Uploading to YouTube", 100, 100, "1.0 MB of 1.0 MB")
        return "VID123"

    def upload_short(self, project, script, assets, args, progress=None):
        self.uploads.append(("short", args))
        return "SHORT1"


def wait(client, job_id: str, want: str = "done", timeout: float = 900) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        j = client.get(f"/api/jobs/{job_id}?since=0").get_json()
        if j["status"] in ("done", "failed", "stopped"):
            assert j["status"] == want, f"job {j['label']} ended {j['status']}: {j['error']}\n" + "\n".join(j["lines"])
            return j
        time.sleep(0.05)
    raise AssertionError("job timed out")


def job(client, slug: str, **body) -> str:
    r = client.post(f"/api/projects/{slug}/jobs", json=body, headers=H)
    assert r.status_code == 200, r.get_json()
    return r.get_json()["id"]


def run_job(client, slug: str, want: str = "done", **body) -> dict:
    return wait(client, job(client, slug, **body), want)


def project(client, slug: str) -> dict:
    r = client.get(f"/api/projects/{slug}")
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def new_project(client, topic: str | None = None) -> tuple[str, Path]:
    """Create a video through the API (with the fake writer and fact-checker) and wait for its script."""
    topic = topic or f"Test topic {next(_topics)}"
    r = client.post("/api/projects", json={"topic": topic, "minutes": 3}, headers=H)
    assert r.status_code == 200, r.get_json()
    slug = r.get_json()["slug"]
    wait(client, r.get_json()["job"]["id"])
    return slug, pl.PROJECTS_DIR / slug


STRICT_LIMITS = {"tools": 20, "optional": 24, "unions": 16}   # structured outputs' documented limits
STRICT_UNSUPPORTED = ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "minLength",
                      "maxLength", "maxItems", "oneOf", "not")


def strict_problems(tools: list[dict]) -> list[str]:
    """What the API would refuse in a request's strict tools: more than 20 of them, more than 24 optional or 16
    union-typed properties across them, an object left open, or a constraint strict schemas do not support."""
    strict = [t for t in tools if t.get("strict")]
    problems = [f"{len(strict)} strict tools (at most {STRICT_LIMITS['tools']})"] if len(strict) > STRICT_LIMITS["tools"] else []
    counts = {"optional": 0, "unions": 0}

    def walk(name, s, where):
        if not isinstance(s, dict):
            return
        problems.extend(f"{name}: {where} uses {k}" for k in STRICT_UNSUPPORTED if k in s)
        if (s.get("minItems") or 0) > 1:
            problems.append(f"{name}: {where} has minItems above 1")
        if "anyOf" in s or isinstance(s.get("type"), list):
            counts["unions"] += 1
        if s.get("type") == "object" or "properties" in s:
            if s.get("additionalProperties") is not False:
                problems.append(f"{name}: {where} is an object without additionalProperties false")
            props = s.get("properties") or {}
            counts["optional"] += len([k for k in props if k not in (s.get("required") or [])])
            for k, v in props.items():
                walk(name, v, f"{where}.{k}")
        walk(name, s.get("items"), f"{where}[]")
        for v in s.get("anyOf") or []:
            walk(name, v, where)

    for t in strict:
        walk(t["name"], t.get("input_schema"), "input")
    problems += [f"{counts[k]} {k} properties across the strict tools (at most {STRICT_LIMITS[k]})"
                 for k in ("optional", "unions") if counts[k] > STRICT_LIMITS[k]]
    return problems


class FakeAnthropic:
    """A stand-in for the Anthropic client's beta.messages.create and .stream: answers the scripted responses in
    order (an exception is raised instead; a function is called with the request), streamed as FakeStream when asked
    so, and records a copy of every request, which of the two each was (`calls`) and each stream (`streams`)."""

    def __init__(self, *responses):
        import copy
        from types import SimpleNamespace
        self._copy = copy.deepcopy
        self.responses = list(responses)
        self.requests: list[dict] = []
        self.calls: list[str] = []
        self.streams: list[FakeStream] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create, stream=self.stream))

    def stream(self, **request):
        self.calls.append("stream")
        s = FakeStream(self._answer(request))
        self.streams.append(s)
        return s

    def create(self, **request):
        self.calls.append("create")
        return self._answer(request)

    def _answer(self, request):
        self.requests.append(self._copy(request))
        problems = strict_problems(request.get("tools") or [])
        if problems:   # (the API answers 400, as it did with 33 strict tools on 2026-12-04)
            raise AssertionError("FakeAnthropic: the API would refuse these tools: " + "; ".join(problems))
        if not self.responses:
            raise AssertionError("FakeAnthropic: no response left for this request")
        r = self.responses.pop(0)
        if callable(r) and not isinstance(r, FakeResponse):
            r = r(request)
        if isinstance(r, BaseException):
            raise r
        return r


class FakeStream:
    """beta.messages.stream's stand-in for one scripted response: a context manager whose events are the SDK's (each
    text block's text a word at a time, a tool call's input in one piece), with current_message_snapshot growing as
    they go and get_final_message giving the response itself. `closed` once the `with` ends."""

    def __init__(self, resp):
        self.resp, self.closed, self.snapshot = resp, False, None
        self._events = self._stream()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True

    def __iter__(self):
        return self._events

    @property
    def current_message_snapshot(self):
        assert self.snapshot is not None   # (as the SDK's, before message_start)
        return self.snapshot

    def get_final_message(self):
        for _ in self._events:
            pass
        return self.resp

    def _stream(self):
        import json
        import re
        from types import SimpleNamespace as NS
        r = self.resp
        usage = NS(**vars(r.usage)) if r.usage is not None else None
        if usage is not None:
            usage.output_tokens = 1   # (message_start reports the input; the output comes with message_delta)
        self.snapshot = NS(model=r.model, content=[], usage=usage, stop_reason=None)
        yield NS(type="message_start", message=self.snapshot)
        for k, b in enumerate(r.content):
            data = b.to_dict()
            part = FakeBlock(dict(data, text="") if data.get("type") == "text" else data)
            self.snapshot.content.append(part)
            yield NS(type="content_block_start", index=k, content_block=NS(type=data.get("type")))
            if data.get("type") == "text":
                for word in re.findall(r"\S+\s*|\s+", data.get("text") or ""):
                    part.data["text"] += word
                    yield NS(type="content_block_delta", index=k, delta=NS(type="text_delta", text=word))
            elif data.get("type") == "tool_use":
                raw = json.dumps(data.get("input") or {})
                yield NS(type="content_block_delta", index=k, delta=NS(type="input_json_delta", partial_json=raw))
            yield NS(type="content_block_stop", index=k)
        self.snapshot.stop_reason = r.stop_reason
        yield NS(type="message_delta", delta=NS(stop_reason=r.stop_reason), usage=r.usage)
        yield NS(type="message_stop")


class FakeBlock:
    def __init__(self, data: dict):
        self.data = data
        self.type = data.get("type")

    def to_dict(self) -> dict:
        import copy
        return copy.deepcopy(self.data)


class FakeResponse:
    def __init__(self, *blocks: dict, stop: str = "end_turn", model: str = "claude-opus-5-5", usage=None, explanation=None):
        from types import SimpleNamespace
        self.content = [FakeBlock(b) for b in blocks]
        self.stop_reason = stop
        self.model = model
        self.stop_details = SimpleNamespace(explanation=explanation) if explanation else None
        self.usage = usage or fake_usage()


def fake_usage(input_tokens: int = 1000, output_tokens: int = 200, iterations=None, **more):
    from types import SimpleNamespace
    return SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens, cache_creation_input_tokens=0,
                           cache_read_input_tokens=0, cache_creation=None, server_tool_use=None,
                           iterations=iterations, **more)


def say(text: str) -> dict:
    return {"type": "text", "text": text}


def use(name: str, uid: str, **args) -> dict:
    return {"type": "tool_use", "id": uid, "name": name, "input": args}
