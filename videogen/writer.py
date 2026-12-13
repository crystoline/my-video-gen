"""The script: Claude writes it from a topic, or plans the visuals for a script you wrote, then
fact-checks it and writes review.md. Also the other writing about a script: chapters, on-screen text and
charts, translations (with dubbed versions), and the prompts for AI-generated images.
"""

from __future__ import annotations

import hashlib
import itertools
import os
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import List, Literal

from pydantic import BaseModel, ConfigDict, Field

from . import config, common, claude, channels, chart


class Visual(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Literal["nasa", "stock_video", "stock_photo", "archive", "cartoon"] = Field(
        description="Where to look for this scene's visual")
    query: str = Field(description="2-5 concrete, searchable words describing what is visible, "
                                   "e.g. 'Jupiter Great Red Spot' or 'aurora night sky'. Never abstract ideas.")


class Scene(BaseModel):
    model_config = ConfigDict(extra="forbid")
    narration: str = Field(description="1-3 spoken sentences, about 15-45 words")
    visual: Visual


class Script(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(description="YouTube title, at most 90 characters, curiosity-driven but accurate")
    description: str = Field(description="2-3 short paragraphs for the YouTube description")
    tags: List[str] = Field(description="10 to 15 short tags")
    thumbnail_text: str = Field(description="2-5 punchy words for the thumbnail")
    scenes: List[Scene]


class Issue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scene: int = Field(description="Scene number, counting from 0")
    problem: str = Field(description="What is wrong or misleading")
    fixed_narration: str = Field(description="The full corrected narration for that scene, same length and tone")
    source: str = Field(description="URL or reference that supports the correction, or an empty string")


class FactCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    issues: List[Issue]
    claims_to_verify: List[str] = Field(
        description="Specific numbers or claims a human should double-check against a primary source, "
                    "each followed by the source consulted if there was one")


SILENT_LINE = "(silent scene: no narration, a pause over its visual and the music)"


PAUSE_NOTE = ("\n\nA mark such as [pause] or [pause 0.8] inside a narration is a stop for the voice, not a word: "
              "keep each one where it is in the narration you give back.")


def spoken(scene: dict, marks: bool = False) -> str:
    """A scene's narration as Claude is shown it; a silent scene is described as one. Its pause marks (TASK-113) are
    left out, unless `marks`: for a call that gives the narration back to be read (the fact-checker's correction)."""
    text = (scene.get("narration") or "").strip()
    return (text if marks else common.without_pauses(text)) or SILENT_LINE


def pause_note(script: dict) -> str:
    """PAUSE_NOTE for a script whose narration holds a pause mark, else nothing."""
    return PAUSE_NOTE if any(common.has_pauses(s.get("narration")) for s in script.get("scenes") or []) else ""


def writer_system(channel: dict | None = None) -> str:
    ch = channel or channels.get_channel()
    language = channels.LANGUAGES.get(ch.get("language") or "en", "English")
    return f"""You are the head writer for a faceless YouTube channel about {ch['about']}.

Voice: {ch['voice'] or 'Clear, warm and engaging. Open with a hook in the first two sentences, then pay it off by the end.'}

Accuracy rules (non-negotiable):
- Only state things that are well established. Where experts disagree or facts are uncertain, say so plainly.
- No clickbait claims such as "experts are baffled", "they don't want you to know" or "this changes everything".
- {ch['accuracy'] or 'Prefer primary and authoritative sources. Round numbers sensibly.'}
- Never invent quotes, studies, people or events.

Write the narration in {language}, for the ear: short sentences, no parentheses, no lists, and spell out symbols ("degrees Celsius", not "°C").""" + brief_note(ch, "Write for that audience, in that tone.") + age_note(ch, visuals=True)


def brief_note(channel: dict, ask: str) -> str:
    """The video's brief for a system prompt, when it has one (empty otherwise)."""
    brief = channel.get("brief") or {}
    parts = [f"{k}: {brief[k]}" for k in ("audience", "tone", "style") if brief.get(k)]
    return f"\n\nThis video's brief: {'; '.join(parts)}. {ask}" if parts else ""


AGE_GUIDES = {   # what the writer, the fact-checker and the planners are told for each age range (adults: nothing)
    "4-7": ("young children aged 4 to 7. Use very simple, everyday words and short sentences, and explain with "
            "comparisons from a small child's world (toys, food, animals, the playground). Keep the tone warm, playful "
            "and reassuring, and leave out anything frightening, violent or upsetting"),
    "8-12": ("children aged 8 to 12. Use plain words and explain every new term; keep it lively, curious and "
             "encouraging. Keep it suitable for children: no graphic or frightening detail, no violence and no adult "
             "themes"),
    "13-17": ("teenagers aged 13 to 17. Treat them as capable learners and never talk down to them. Keep it suitable "
              "for teens: no graphic violence or gore, no sexual content, and never make risky behaviour look "
              "attractive"),
    "all": ("a family audience that includes children. Keep the words clear and everything suitable for all ages: "
            "nothing graphic or frightening"),
}
AGE_VISUALS = ('For a video for children, choose "cartoon" for most scenes, and real footage only where it is gentle '
               'and clearly suitable for children.')
AGE_IMAGES = ("This video is for children: every image is a bright, friendly cartoon illustration, not a photograph, "
              "with nothing frightening in it; choose a cartoon style.")


def age_note(channel: dict, visuals: bool = False) -> str:
    """Who the video is for, for a system prompt or a plan (empty for adults, the default). With `visuals`, a
    children's video is also steered to cartoons."""
    age = channel.get("age")
    if age not in AGE_GUIDES:
        return ""
    return f"\n\nThis video is for {AGE_GUIDES[age]}." + (f" {AGE_VISUALS}" if visuals and age in channels.KID_AGES else "")


def factcheck_system(channel: dict | None = None) -> str:
    ch = channel or channels.get_channel()
    return f"""You are a meticulous fact-checker for a YouTube channel about {ch['about']}.

Check every number, date, name, quote and causal claim. When you can search the web, verify against primary and authoritative sources instead of relying on memory, and prefer the most recent figures. {ch['accuracy']} Flag substance only, never style. Corrected narration must keep the original length, tone and language.""" + brief_note(ch, "Corrected narration suits that audience.") + age_note(ch)


def previous_titles(exclude: Path, limit: int = 40, channel_id: str | None = None) -> list[str]:
    """Titles of videos already made in projects/ (for one channel, if given), newest first, so the writer
    avoids repeating them."""
    if not config.PROJECTS_DIR.exists():
        return []
    default = channels.load_channels()["default"]
    titles = []
    for path in sorted(config.PROJECTS_DIR.glob("*/script.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        if path.parent.resolve() == exclude.resolve():
            continue
        if channel_id and (common.load_meta(path.parent).get("channel") or default) != channel_id:
            continue
        try:
            s = common.load_json(path)
            titles.append(f"{s.get('title', '')} (topic: {s.get('topic', '')})")
        except (OSError, ValueError, AttributeError):
            continue
        if len(titles) >= limit:
            break
    return titles


def write_script(topic: str, minutes: float, previous: list[str], channel: dict | None = None) -> dict:
    channel = channel or channels.get_channel()
    words = int(minutes * config.WORDS_PER_MINUTE)
    avoid = ""
    if previous:
        avoid = ("\n\nVideos this channel has already published. Find a fresh angle and do not reuse "
                 "their titles, hooks or phrasing:\n" + "\n".join(f"- {t}" for t in previous))
    tips = f"\nChannel guidance for visuals: {channel['visuals']}" if channel.get("visuals") else ""
    prompt = f"""Write a YouTube video script about: {topic}

Target length: about {words} words of narration (roughly {minutes:g} minutes).

Split the narration into scenes of 1-3 sentences each (about 15-45 words). For every scene choose ONE visual source:
- "nasa": NASA image library. Best for planets, moons, the Sun, stars, galaxies, nebulae, spacecraft, rockets, astronauts and Earth seen from orbit.
- "stock_video": stock footage. Best for the real world today: nature, oceans, weather, cities, people, animals, technology, everyday life.
- "stock_photo": stock photo, when a still image fits better.
- "archive": historical photos, artworks, documents and museum objects (Wikimedia Commons, Openverse, the Smithsonian). Best for history, famous people, real places, inventions and artefacts.
- "cartoon": cartoons, animated clips and drawn illustrations. Best for a video aimed at children, or a simple, playful explanation; otherwise only for an idea no camera can film.
The query must be 2-5 concrete, searchable English words describing what is visible (e.g. "Jupiter Great Red Spot", "lava flow ocean", "aurora night sky"). Never abstract ideas.{tips}

Also give a YouTube title (max 90 characters, curiosity-driven but accurate), a description of 2-3 short paragraphs, 10 to 15 short tags, and 2-5 punchy words of thumbnail text.{avoid}"""
    script = claude.claude_json(config.ANTHROPIC_MODEL, writer_system(channel), prompt, Script, task="write").model_dump()
    if not script["scenes"]:
        raise ValueError("Claude returned a script with no scenes")
    script["topic"] = topic
    return script


# ----------------------------------------------------------------------------
# Scripts you write yourself: your narration is kept word for word
# ----------------------------------------------------------------------------
class VisualPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: str = Field(description="2-3 short paragraphs for the YouTube description")
    tags: List[str] = Field(description="10 to 15 short tags")
    thumbnail_text: str = Field(description="2-5 punchy words for the thumbnail")
    visuals: List[Visual] = Field(description="Exactly one visual per scene, in scene order")


PLANNER_SYSTEM = """You are the editor of a faceless YouTube channel. The narration you are given is final: never change, correct or comment on it. Your job is to choose a fitting visual for every scene and to write the YouTube description, tags and thumbnail text."""

_SCENE_LABEL = re.compile(r"^\s*[\[(]?\s*scene\s*\d+\s*[\])]?\s*[:.)\-–—]?\s*", re.I)
_VISUAL_LINE = re.compile(r"^\s*[\[(]?\s*visual\s*[:\-–—]\s*(.*?)\s*[\])]?\s*$", re.I)
_HINT_SOURCE = re.compile(r"^\s*(nasa|stock[ _]video|stock[ _]photo|video|photo|cartoon|animation)\s*:\s*(.+)$", re.I)
_HINT_SOURCES = {"nasa": "nasa", "stock video": "stock_video", "video": "stock_video",
                 "stock photo": "stock_photo", "photo": "stock_photo", "cartoon": "cartoon", "animation": "cartoon"}
_STOPWORDS = set("""a an the and or but if of to in on at by for with from as is are was were be been being it its
this that these those there their they them we our you your he she his her i me my not no so than then too very can
could would should will just about into over under more most such what which who whom how why when where while also
only even because each every some many much like after before during through between until upon""".split())


def _visual_hint(hint: str | None) -> dict:
    """'ocean waves', 'nasa: Jupiter' or 'photo: old library' -> a scene's visual."""
    hint = (hint or "").strip()
    m = _HINT_SOURCE.match(hint)
    if m:
        return {"source": _HINT_SOURCES[m.group(1).lower().replace("_", " ")], "query": m.group(2).strip()[:100]}
    return {"source": "stock_video", "query": hint[:100]}


def split_sentences(text: str) -> list[str]:
    out, start = [], 0
    for m in re.finditer(r'[.!?…]+["”’)\]]*\s+(?=["“‘(\[]?[A-Z0-9])', text):
        out.append(text[start:m.end()].strip())
        start = m.end()
    if text[start:].strip():
        out.append(text[start:].strip())
    return out


def group_sentences(sentences: list[str], target: int = 28, limit: int = 50) -> list[str]:
    """Scenes of about two sentences: close a scene once it reaches `target` words, never pass `limit`."""
    scenes, current, n = [], [], 0
    for s in sentences:
        w = len(s.split())
        if current and n + w > limit:
            scenes.append(" ".join(current))
            current, n = [], 0
        current.append(s)
        n += w
        if n >= target:
            scenes.append(" ".join(current))
            current, n = [], 0
    if current:
        if scenes and n < 8:   # no tiny last scene
            scenes[-1] += " " + " ".join(current)
        else:
            scenes.append(" ".join(current))
    return scenes


def parse_manual_script(text: str) -> list[dict]:
    """Scenes from narration you wrote yourself:
    - a blank line, or a line starting with "Scene 3:", starts a new scene;
    - a line "Visual: ocean waves" (or "Visual: nasa: Jupiter", "Visual: photo: old map") sets the scene's visual search;
    - text without any scene breaks is split into scenes of about two sentences."""
    scenes: list[dict] = []
    lines: list[str] = []
    visual: str | None = None

    def flush():
        nonlocal lines, visual
        narration = " ".join(" ".join(lines).split())
        if narration:
            scenes.append({"narration": narration, "visual": _visual_hint(visual)})
        elif visual and scenes and not scenes[-1]["visual"]["query"]:   # a "Visual:" line on its own after a scene
            scenes[-1]["visual"] = _visual_hint(visual)
        lines, visual = [], None

    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not raw.strip():
            flush()
            continue
        m = _VISUAL_LINE.match(raw)
        if m:
            visual = m.group(1)
            continue
        if _SCENE_LABEL.match(raw):
            flush()
            raw = _SCENE_LABEL.sub("", raw, count=1)
        if raw.strip():
            lines.append(raw.strip())
    flush()
    if len(scenes) == 1 and len(scenes[0]["narration"].split()) > 50:
        only = scenes[0]
        parts = group_sentences(split_sentences(only["narration"]))
        scenes = [{"narration": t, "visual": dict(only["visual"]) if k == 0 else _visual_hint(None)}
                  for k, t in enumerate(parts)]
    return scenes


def keyword_query(text: str, fallback: str) -> str:
    """A rough visual search from a scene's own words (used when Claude does not choose visuals)."""
    words = [w.strip(".,;:!?\"'()[]{}—–-…“”‘’").lower() for w in text.split()]
    candidates = [w for w in words if len(w) > 3 and w.isalpha() and w not in _STOPWORDS]
    best = set(sorted(dict.fromkeys(candidates), key=lambda w: -len(w))[:3])
    return " ".join(w for w in dict.fromkeys(candidates) if w in best) or fallback[:100]


def plan_visuals(title: str, narrations: list[str], channel: dict | None = None) -> dict:
    """Claude chooses a visual for each scene and writes the description, tags and thumbnail text."""
    channel = channel or channels.get_channel()
    numbered = "\n".join(f"{i}. {t}" for i, t in enumerate(narrations))
    tips = f"\nChannel guidance for visuals: {channel['visuals']}" if channel.get("visuals") else ""
    language = channels.LANGUAGES.get(channel.get("language") or "en", "English")
    prompt = f"""This video is for a YouTube channel about {channel['about']}.
Video title: {title}

Narration, numbered from 0, one scene per line:
{numbered}

For every scene, in order, choose ONE visual source:
- "nasa": NASA image library. Only for space: planets, moons, the Sun, stars, galaxies, spacecraft, rockets, astronauts, Earth from orbit.
- "stock_video": stock footage. The best choice for almost everything else: people, places, cities, nature, animals, history, technology, everyday life.
- "stock_photo": stock photo, when a still image fits better (objects, portraits, modern places).
- "archive": historical photos, artworks, documents and museum objects (Wikimedia Commons, Openverse, the Smithsonian). Best for history, famous people, real named places, inventions and artefacts.
- "cartoon": cartoons, animated clips and drawn illustrations. Best for a video aimed at children, or a simple, playful explanation; otherwise only for an idea no camera can film.
The query must be 2-5 concrete, searchable English words describing what is visible on screen (e.g. "busy city street night", "old printing press", "lava flow ocean"). Never abstract ideas, never names of people who are not famous.{tips}{age_note(channel, visuals=True)}

Return exactly {len(narrations)} visuals. Also write, in {language}, a YouTube description of 2-3 short paragraphs, 10 to 15 short tags and 2-5 punchy words of thumbnail text."""
    return claude.claude_json(config.ANTHROPIC_MODEL, PLANNER_SYSTEM, prompt, VisualPlan, task="plan").model_dump()


def script_from_text(title: str, text: str, suggest: bool = True, channel: dict | None = None) -> dict:
    """A script from your own narration. With suggest=True, Claude fills in the visuals you did not choose,
    the description, tags and thumbnail text; the narration is never changed."""
    scenes = parse_manual_script(text)
    if not scenes:
        raise ValueError("The script has no narration")
    script = {"title": title.strip(), "description": "", "tags": [], "thumbnail_text": "", "topic": title.strip(),
              "scenes": scenes}
    if suggest:
        common.log("Claude is choosing visuals and writing the description and tags (your narration stays as written)")
        plan = plan_visuals(script["title"], [common.without_pauses(s["narration"]) for s in scenes], channel=channel)
        for scene, visual in zip(scenes, plan.get("visuals") or []):
            if not scene["visual"]["query"] and visual.get("query"):
                scene["visual"] = {"source": visual["source"], "query": visual["query"][:100]}
        script.update(description=plan.get("description", ""), tags=plan.get("tags", []),
                      thumbnail_text=plan.get("thumbnail_text", ""))
    for scene in scenes:
        if not scene["visual"]["query"]:
            scene["visual"]["query"] = keyword_query(common.without_pauses(scene["narration"]), script["title"])
    return script


def fact_check(script: dict, project: Path, channel: dict | None = None) -> dict:
    """Two passes: research with web search (free text), then convert the notes to structured data."""
    channel = channel or channels.project_channel(project)
    numbered = "\n".join(f"{i}. {spoken(s, marks=True)}" for i, s in enumerate(script["scenes"]))
    notes_prompt = f"""Fact-check this video narration. Scenes are numbered from 0.

{numbered}

Write your findings as notes with two sections:
1. Issues: for each factual error, outdated figure or misleading simplification give the scene number, what is wrong, the full corrected narration for that scene, and the URL of the source you used.
2. Claims to verify: specific numbers or claims a human should double-check against a primary source, each with the source you consulted, if any.
If the narration is sound, say "No issues found" and still list the claims worth verifying.{pause_note(script)}"""
    notes, searches = claude.claude_research(config.FACTCHECK_MODEL, factcheck_system(channel), notes_prompt, config.FACTCHECK_SEARCHES)
    (project / "factcheck_notes.md").write_text(notes, encoding="utf-8")
    common.log(f"Fact-checker ran {searches} web search(es)")

    structure_prompt = f"""Convert these fact-check notes into the required structure. Keep every issue and every claim, and do not add new ones. The narration has {len(script['scenes'])} scenes numbered from 0.

{notes}"""
    check = claude.claude_json(config.ANTHROPIC_MODEL, "You convert fact-check notes into structured data without changing their substance.",
                               structure_prompt, FactCheck, task="factcheck").model_dump()
    check["searches"] = searches
    return check


def apply_fixes(script: dict, check: dict) -> int:
    applied = 0
    for issue in check.get("issues", []):
        i, fixed = issue.get("scene"), issue.get("fixed_narration")
        if isinstance(i, int) and 0 <= i < len(script["scenes"]) and fixed \
                and script["scenes"][i]["narration"].strip():   # (a silent scene stays silent)
            script["scenes"][i]["narration"] = fixed
            applied += 1
    return applied


def narration_stats(script: dict) -> tuple[int, int]:
    """(words, characters) of the narration as it is said (its pause marks are neither). ElevenLabs bills per
    character."""
    text = " ".join(common.without_pauses(s["narration"]).strip() for s in script["scenes"])
    return len(text.split()), len(text)


def write_review(project: Path, script: dict, check: dict) -> Path:
    words, chars = narration_stats(script)
    lines = [f"# {script['title']}", "",
             f"Thumbnail text: **{script.get('thumbnail_text', '')}**", "",
             f"Narration: {words} words, **{chars} characters** (ElevenLabs bills per character), "
             f"about {words / config.WORDS_PER_MINUTE:.1f} minutes.", ""]
    lines += ["## Fact-check issues", ""]
    for issue in check.get("issues", []) or []:
        lines += [f"- Scene {issue.get('scene')}: {issue.get('problem')}",
                  f"  - Suggested: {issue.get('fixed_narration')}"]
        if issue.get("source"):
            lines.append(f"  - Source: {issue['source']}")
    if not check.get("issues"):
        lines.append("None found.")
    lines += ["", "## Claims to double-check yourself", ""]
    lines += [f"- {c}" for c in check.get("claims_to_verify", [])] or ["None listed."]
    lines += ["", f"The fact-checker's full notes are in factcheck_notes.md "
                  f"({check.get('searches', 0)} web search(es) used).", ""]
    lines += ["## Script", ""]
    for i, s in enumerate(script["scenes"]):
        v = s.get("visual", {})
        lines.append(f"{i}. [{v.get('source')}: {v.get('query')}] {spoken(s, marks=True)}")
    path = project / "review.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


# ----------------------------------------------------------------------------
# Other languages: translated captions, title and description for an uploaded video, and dubbed versions
# ----------------------------------------------------------------------------
class Translation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(description="The translated YouTube title, at most 90 characters")
    description: str = Field(description="The translated description")
    tags: List[str] = Field(description="The tags, translated")
    thumbnail_text: str = Field(description="The thumbnail text, translated, 2-5 punchy words")
    scenes: List[str] = Field(description="Every scene's narration translated, in the same order")


def script_hash(script: dict) -> str:
    """What a translation is made from: the title, description, thumbnail text, tags and the narration as it is said
    (a pause mark added or changed leaves a translation as it is: TASK-113)."""
    parts = [script.get("title", ""), script.get("description", ""), script.get("thumbnail_text", ""),
             *script.get("tags", []), *(common.without_pauses(s["narration"]) for s in script["scenes"])]
    return hashlib.sha1("\n".join(parts).encode()).hexdigest()


def translate_script(project: Path, script: dict, language: str) -> dict:
    """Claude translates the narration (scene by scene), title, description, tags and thumbnail text.
    Kept in translations/<language>.json and reused until the script changes."""
    if language not in channels.LANGUAGES:
        raise ValueError(f"Unknown language: {language}")
    cache = project / "translations" / f"{language}.json"
    digest = script_hash(script)
    if cache.exists():
        saved = common.load_json(cache)
        if saved.get("hash") == digest:
            return saved["translation"]
    name = channels.LANGUAGES[language]
    n = len(script["scenes"])
    numbered = "\n".join(f"{i}. {spoken(s)}" for i, s in enumerate(script["scenes"]))   # (as said: captions show it)
    prompt = f"""Translate this YouTube video into {name}.

Title: {script.get('title', '')}
Thumbnail text: {script.get('thumbnail_text', '')}
Tags: {', '.join(script.get('tags', []))}
Description:
{script.get('description', '')}

Narration, {n} scenes numbered from 0:
{numbered}

The narration will be read aloud by a narrator, so write natural spoken {name}, not a word-for-word rendering. Keep every fact, number and unit exactly, keep proper names, and keep each scene about the same length. Return exactly {n} scene translations, in order; for a silent scene return an empty string."""
    common.log(f"Translating into {name}")
    result = claude.claude_json(config.ANTHROPIC_MODEL, f"You are a professional translator of documentaries into {name}.",
                                prompt, Translation, task="translate").model_dump()
    if len(result["scenes"]) != n:
        raise RuntimeError(f"The {name} translation has {len(result['scenes'])} scenes instead of {n}; try again")
    cache.parent.mkdir(exist_ok=True)
    common.save_json(cache, {"hash": digest, "translation": result})
    return result


def translated_script(script: dict, tr: dict) -> dict:
    return dict(script, title=tr["title"][:100], description=tr["description"], tags=tr["tags"],
                thumbnail_text=tr["thumbnail_text"],
                scenes=[dict(s, narration=t.strip() if s["narration"].strip() else "")   # (silent stays silent)
                        for s, t in zip(script["scenes"], tr["scenes"])])


def make_dub(project: Path, language: str) -> Path:
    """A new video in another language: same visuals and music, translated script (to review before it is
    narrated). Returns the new project folder."""
    script = common.load_json(project / "script.json")
    if channels.video_language(project) == language:
        raise ValueError(f"This video is already in {channels.LANGUAGES.get(language, language)}")
    dest = project.parent / f"{project.name}-{language.lower()}"
    if (dest / "script.json").exists():
        raise RuntimeError(f"There is already a {channels.LANGUAGES[language]} version: {dest.name}")
    tr = translate_script(project, script, language)
    dest.mkdir(parents=True, exist_ok=True)
    if (project / "assets").exists():
        shutil.copytree(project / "assets", dest / "assets", dirs_exist_ok=True)
    manifest = common.load_manifest(project)
    for asset in manifest:
        for a in ([asset] + (asset.get("shots") or [])) if asset else []:
            if a and a.get("path"):
                a["path"] = str(dest / "assets" / Path(a["path"]).name)
    common.save_json(dest / "assets.json", manifest)
    new = translated_script(script, tr)
    new.pop("chapters", None)   # chapter titles are suggested again in the new language
    common.save_json(dest / "script.json", new)
    meta = common.load_meta(project)
    common.save_meta(dest, {k: v for k, v in meta.items() if k in ("channel", "age", "voice", "music", "music_auto")} |
              {"topic": tr["title"], "language": language, "translation_of": project.name, "source": "translation",
               "created": datetime.now().isoformat()})
    write_review(dest, new, {})
    common.log(f"{channels.LANGUAGES[language]} version created: {dest.name}. Review it, then generate its voiceover.")
    return dest


# ----------------------------------------------------------------------------
# Chapters: timestamps in the description that split the video into titled parts
# ----------------------------------------------------------------------------
class Chapter(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scene: int = Field(description="Number of the scene the chapter starts at, counting from 0")
    title: str = Field(description="2-6 words, specific to what this part covers")


class ChapterPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    chapters: List[Chapter]


def scene_starts(timeline: list[dict]) -> list[float]:
    """When each scene starts in the finished video, in seconds."""
    return list(itertools.accumulate([0.0] + [t["duration"] for t in timeline[:-1]]))


def clock(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def clean_chapters(chapters: list, n: int) -> list[dict]:
    """Chapters in order, one per starting scene, the first at scene 0."""
    out: dict[int, str] = {}
    for c in chapters or []:
        scene, title = (c.get("scene"), c.get("title")) if isinstance(c, dict) else (None, None)
        title = " ".join(str(title or "").split())[:60]
        if isinstance(scene, int) and 0 <= scene < n and title and scene not in out:
            out[scene] = title
    items = [{"scene": s, "title": t} for s, t in sorted(out.items())]
    if items:
        items[0]["scene"] = 0
    return items


def chapter_lines(script: dict, timeline: list[dict]) -> list[str]:
    """YouTube chapter lines ("1:23 Title"), or [] when they would break YouTube's rules
    (at least 3 chapters, the first at 0:00, each at least 10 seconds long)."""
    n = min(len(script["scenes"]), len(timeline))
    starts = scene_starts(timeline[:n])
    total = sum(t["duration"] for t in timeline[:n])
    kept: list[dict] = []
    for c in clean_chapters(script.get("chapters"), n):
        if kept and starts[c["scene"]] - starts[kept[-1]["scene"]] < 10:
            continue   # too soon after the previous chapter
        kept.append(c)
    if kept and total - starts[kept[-1]["scene"]] < 10:
        kept.pop()
    if len(kept) < 3:
        return []
    return [f"{clock(starts[c['scene']])} {c['title']}" for c in kept]


def suggest_chapters(script: dict, timeline: list[dict]) -> list[dict]:
    starts = scene_starts(timeline)
    numbered = "\n".join(f"{i}. [{clock(starts[i])}] {spoken(s)}" for i, s in enumerate(script["scenes"]))
    total = sum(t["duration"] for t in timeline)
    prompt = f"""Video title: {script.get('title', '')}

Narration by scene, numbered from 0, with each scene's start time:
{numbered}

The video lasts {clock(total)}. Split it into YouTube chapters: {'3 to 5' if total < 300 else '4 to 8'} chapters, the first starting at scene 0, each at least 40 seconds long, each starting where the narration moves to a new part of the story. Titles: 2-6 words, specific to that part, no clickbait, no numbering, no emoji."""
    plan = claude.claude_json(config.ANTHROPIC_MODEL, "You write clear, accurate YouTube chapter titles.", prompt, ChapterPlan,
                              max_tokens=2000, task="chapters")
    return clean_chapters([c.model_dump() for c in plan.chapters], len(script["scenes"]))


def ensure_chapters(project: Path, script: dict, timeline: list[dict]) -> None:
    """With AUTO_CHAPTERS on, suggest chapters for a rendered video that has none (failures only log a note)."""
    if not config.AUTO_CHAPTERS or script.get("chapters") or not os.getenv("ANTHROPIC_API_KEY"):
        return
    try:
        script["chapters"] = suggest_chapters(script, timeline)
        common.save_json(project / "script.json", script)
        common.log(f"Chapters suggested: {', '.join(c['title'] for c in script['chapters'])}")
    except Exception as e:
        common.log(f"Note: chapters could not be suggested ({type(e).__name__}: {str(e)[:150]})")


# ----------------------------------------------------------------------------
# A description as YouTube shows one (TASK-110). Its first lines say what the video is about, since YouTube shows
# only those until the description is opened; then what it covers, the points it explains, the creator's own
# closing line and a few hashtags. Chapters, credits and the AI note are added by the app at upload.
# ----------------------------------------------------------------------------
class VideoDescription(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hook: str = Field(description="One or two sentences that say what the viewer finds out; the first is at most "
                                  "100 characters")
    summary: str = Field(description="One short paragraph, or two separated by an empty line, on what the video covers")
    heading: str = Field(description="A heading for the points in the video's language, such as 'In this video:'")
    points: List[str] = Field(description="3 to 6 short lines, each one thing the video explains, in its order")
    hashtags: List[str] = Field(description="Up to 15 hashtags without the # sign, the most specific first; one word "
                                            "each, or several written together as in SolarSystem")


DESCRIPTION_SAID = 12000   # how much of what a video says Claude is shown for its description, in characters


def hashtag(text) -> str:
    """One hashtag as YouTube takes it: letters, digits and underscores, with at least one letter ('' otherwise)."""
    word = re.sub(r"[^\w]", "", str(text or ""))[:40]
    return f"#{word}" if re.search(r"[^\W\d_]", word) else ""


def compose_description(plan: dict, closing: str | None = None, hashtags: int | None = None) -> str:
    """The description from the parts Claude wrote: the hook, the summary, the points under their heading, then the
    creator's closing line and a last line of hashtags (both as Settings say unless given)."""
    def line(text) -> str:
        return " ".join(str(text or "").split())
    closing = config.DESCRIPTION_CLOSING if closing is None else closing
    count = config.DESCRIPTION_HASHTAGS if hashtags is None else hashtags
    parts = [line(plan.get("hook"))]
    parts += [line(p) for p in str(plan.get("summary") or "").split("\n\n")][:3]
    points = [line(p).lstrip("-•* ") for p in plan.get("points") or []]
    points = [p for p in points if p][:6]
    if points:
        parts.append("\n".join([line(plan.get("heading")) or "In this video:", *(f"• {p}" for p in points)]))
    parts.append(line(closing))
    tags, seen = [], set()
    for tag in (hashtag(t) for t in plan.get("hashtags") or []):
        if tag and tag.casefold() not in seen:
            seen.add(tag.casefold())
            tags.append(tag)
    parts.append(" ".join(tags[:max(0, count)]))
    return "\n\n".join(p for p in parts if p)


def write_description(title: str, said: list[str], channel: dict | None = None, shown: list[str] | None = None) -> str:
    """A YouTube description for a video that says `said` (its narration or captions, in order) and shows `shown`
    (the words on screen), written by Claude in the video's language and put together by compose_description.
    Raises when there is nothing to write from."""
    channel = channel or channels.get_channel()
    said = [t for t in (" ".join(str(x or "").split()) for x in said or []) if t]
    shown = [t for t in (" ".join(str(x or "").split()) for x in shown or []) if t]
    if not said and not shown:
        raise ValueError("There is nothing to write a description from yet: no narration, captions or titles")
    language = channels.LANGUAGES.get(channel.get("language") or "en", "English")
    text = "\n".join(said)
    if len(text) > DESCRIPTION_SAID:
        text = text[:DESCRIPTION_SAID].rsplit(" ", 1)[0] + " […]"
    on_screen = f"\nWords shown on screen: {' · '.join(shown)[:1500]}\n" if shown else ""
    prompt = f"""Video title: {title}

What the video says, in order:
{text or '(nothing is said)'}
{on_screen}
Write this video's YouTube description in {language}:
- hook: one or two sentences that say what the viewer will find out. The first sentence is at most 100 characters and carries the words someone would search for, because YouTube shows only the start of a description until it is opened. Do not repeat the title word for word.
- summary: one or two short paragraphs on what the video covers, in plain words.
- heading and points: 3 to 6 short lines, each one thing the video explains, in the video's order, under a heading such as "In this video:".
- hashtags: up to 15, the most specific first.

Only say what the video itself says: no facts, numbers or promises that are not in it. No clickbait, no emoji, no links, no timestamps, no request to like or subscribe, and nothing about credits, music or AI: the app adds the chapters, the credits and those notes itself."""
    system = (f"You write accurate, inviting YouTube descriptions for a channel about {channel.get('about') or 'its videos'}."
              + brief_note(channel, "Write for that audience, in that tone.") + age_note(channel))
    plan = claude.claude_json(config.ANTHROPIC_MODEL, system, prompt, VideoDescription, max_tokens=3000,
                              task="description")
    out = compose_description(plan.model_dump())
    if not out:
        raise RuntimeError("Claude returned an empty description")
    return out


def describe_video(script: dict, channel: dict | None = None) -> str:
    """A YouTube description for a script, from its narration (silent scenes say nothing)."""
    return write_description(script.get("title") or script.get("topic") or "",
                             [common.without_pauses(s.get("narration")) for s in script.get("scenes") or []], channel)


# ----------------------------------------------------------------------------
# On-screen extras: a scene's key fact as a short callout, and charts for scenes that compare amounts
# ----------------------------------------------------------------------------
class CalloutPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scene: int = Field(description="Scene number, counting from 0")
    text: str = Field(description="The key fact as it should appear on screen, at most 28 characters, e.g. '4 cm a year'")
    anchor: str = Field(description="The word of the narration at which it should appear, copied exactly")


class ChartRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(description="What this value is, at most 24 characters")
    value: float


class ChartPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scene: int = Field(description="Scene number, counting from 0")
    title: str = Field(description="Chart title, at most 50 characters")
    unit: str = Field(description="Unit of the values, e.g. 'km' or '°C', or empty")
    type: Literal["bar", "column", "line", "pie", "donut"] = Field(
        description="bar: amounts compared (the usual choice). column: a few amounts with short labels. line: one "
                    "quantity at points in order, such as years. pie or donut: the parts of one whole, three to six "
                    "of them that add up to it")
    items: List[ChartRow] = Field(description="2 to 6 values taken from the narration, in the order shown")


class ExtrasPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    callouts: List[CalloutPlan]
    charts: List[ChartPlan]


def clean_callout(c) -> dict | None:
    if not isinstance(c, dict):
        return None
    text = " ".join(str(c.get("text") or "").split())[:32]
    return {"text": text, "anchor": " ".join(str(c.get("anchor") or "").split())[:40]} if text else None


def suggest_extras(script: dict) -> dict:
    """Claude picks each scene's on-screen fact (where it has one) and proposes charts where amounts are compared.
    Fills only scenes that do not have them yet; returns {"callouts": n, "charts": n}."""
    numbered = "\n".join(f"{i}. {spoken(s)}" for i, s in enumerate(script["scenes"]))
    prompt = f"""Narration of a YouTube video, numbered from 0:
{numbered}

1. Callouts: for the scenes whose narration has a striking number, date, name or fact worth seeing on screen, give that fact as short on-screen text (at most 28 characters, e.g. "4 cm a year", "1969", "−173 °C") and the word of the narration at which it should appear. At most one per scene, and only where it helps: usually fewer than half the scenes.
2. Charts: only for scenes that compare two to six quantities stated in the narration, propose a simple chart with those exact values. Choose its type by what the numbers are: "bar" to compare amounts (the usual choice), "column" for a few amounts with short labels, "line" only for one quantity at points in order (years, steps), "pie" or "donut" only for the parts of one whole (three to six parts that add up to it), never to compare amounts that are close. Never invent numbers. Most videos have none or one."""
    plan = claude.claude_json(config.ANTHROPIC_MODEL, "You design clear, accurate on-screen graphics for documentaries.", prompt,
                              ExtrasPlan, max_tokens=4000, task="extras")
    n = len(script["scenes"])
    added = {"callouts": 0, "charts": 0}
    for c in plan.callouts:
        if 0 <= c.scene < n and not script["scenes"][c.scene].get("callout"):
            callout = clean_callout(c.model_dump())
            if callout:
                script["scenes"][c.scene]["callout"] = callout
                added["callouts"] += 1
    for c in plan.charts:
        if 0 <= c.scene < n and not script["scenes"][c.scene].get("chart"):
            made = chart.clean_chart(c.model_dump())
            if made:
                script["scenes"][c.scene]["chart"] = made
                added["charts"] += 1
    return added


# ----------------------------------------------------------------------------
# Prompts for AI-generated images: one per scene (the scene's visual "prompt"), plus the look all of a video's
# images share (the script's "image_style"), which is added after each prompt when the image is made
# ----------------------------------------------------------------------------
class ImagePrompt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scene: int = Field(description="The scene's number as listed")
    prompt: str = Field(description="What the camera sees, 40 to 80 words")


class ImagePrompts(BaseModel):
    model_config = ConfigDict(extra="forbid")
    style: str = Field(description="One line on the look every image of this video shares, without subject matter")
    prompts: List[ImagePrompt]


IMAGE_PROMPT_SYSTEM = """You are the art director of a faceless documentary YouTube channel. Each scene of a video is narrated over one photorealistic 16:9 still made by an AI image model, and you write the prompts for that model.

A prompt describes only what the camera sees, in 40 to 80 words: the subject and what it is doing, the setting with details true to its place and period, the shot size (wide, medium or close-up) and camera angle, the light and time of day, and the atmosphere. Use concrete, visible things, and turn an abstract idea in the narration into a literal scene that shows it. Vary shot sizes and angles from one scene to the next. Never quote the narration, and never ask for text, captions, labels, logos, writing on signs, or watermarks.

Show things the way they are really used. A tool, a lamp or an instrument that is in use is held by a hand or stands on something that would hold it: nothing floats, balances impossibly, lies switched on by itself or works on its own, and whoever does something is an anonymous figure or only their hands. When the narration describes a demonstration, an experiment or something changing ("shine it straight down, then tilt it"), show it being done at its first moment: whoever or whatever does it, the thing in its starting position, and its result in the frame (the circle of light on the table, the shadow on the wall), with room for what happens next. Some scenes come with how their picture will move when it is animated: compose that still as the first frame of the move, with everything that moves, and whatever moves it, already in the picture.

Never show a real, identifiable person's face: show people from behind, at a distance, in silhouette, or as anonymous figures who are not the focus. Do not present a scene as an authentic photograph of a real event; reconstruct it as a scene.

The style is one line on the look all of the video's images share (photographic medium, lens and depth of field, colour palette, grain, mood of the light), with no subject matter. It is added after every prompt, so do not repeat it in the prompts."""


def write_image_prompts(script: dict, scenes: list[int], channel: dict | None = None) -> int:
    """Claude writes the image prompt of each of these scenes (their visual "prompt"), and the video's image style
    if it has none yet, from the whole narration. Changes `script` in place; returns how many prompts it wrote."""
    channel = channel or channels.get_channel(None)
    style = (script.get("image_style") or "").strip()

    def moves(s) -> str:   # (TASK-097) how the scene's picture will move: its still is that move's first frame
        motion = " ".join(str((s.get("visual") or {}).get("motion") or "").split())
        return f"; when animated: {motion}" if motion else ""

    numbered = "\n".join(f"{k}. {spoken(s)} (search words: {(s.get('visual') or {}).get('query', '')}{moves(s)})"
                         for k, s in enumerate(script["scenes"], start=1))
    wanted = sorted({i for i in scenes if 0 <= i < len(script["scenes"])})
    if not wanted:
        return 0
    prompt = f"""Video title: {script.get('title', '')}
{f"Channel guidance for visuals: {channel['visuals']}" if channel.get('visuals') else ''}
{f"Style notes from the video's brief: {(channel.get('brief') or {}).get('style')}" if (channel.get('brief') or {}).get('style') else ''}
{AGE_IMAGES if channel.get('age') in channels.KID_AGES else ''}
{f"The video's style is already chosen; return it unchanged: {style}" if style else "Choose the style for this video."}

The narration, scene by scene:
{numbered}

Write one prompt for each of these scenes: {', '.join(str(i + 1) for i in wanted)}."""
    plan = claude.claude_json(config.ANTHROPIC_MODEL, IMAGE_PROMPT_SYSTEM, prompt, ImagePrompts, max_tokens=8000,
                              task="prompts")
    if not style and plan.style.strip():
        script["image_style"] = " ".join(plan.style.split())[:300]
    written = 0
    for p in plan.prompts:
        i = p.scene - 1
        text = " ".join(p.prompt.split())[:1500]
        if i in wanted and text:
            script["scenes"][i].setdefault("visual", {})["prompt"] = text
            written += 1
    return written


# ----------------------------------------------------------------------------
# Direction: Claude suggests how each scene comes in (its transition) from the narration's tempo, drama and turns,
# and how its picture could move if it is animated into a clip (its visual "motion")
# ----------------------------------------------------------------------------
TRANSITION_USES = {   # what each transition suits, for Claude (keys of config.TRANSITIONS, plus "default")
    "default": "the video's usual transition; right for most scenes",
    "fade": "a cross-fade: a calm, gentle continuation",
    "cut": "a hard cut: a sudden shift, a shock, a punchline, a quick run of facts",
    "fadeblack": "a dip to black: a big turn, a jump in time, the end of a chapter, a sombre moment",
    "fadewhite": "a dip to white: a revelation, a flash of light, a memory, an explosion",
    "wipeleft": "a wipe: on to a new place, topic or item in a list",
    "wiperight": "a wipe the other way: back to something, the other side of a comparison",
    "slideleft": "a slide: the next step of a sequence",
    "slideright": "a slide back: a return, a contrast",
    "smoothleft": "a smooth sweep: a journey that carries on",
    "smoothright": "a smooth sweep the other way",
    "circleopen": "an iris opening: a reveal, a new world opening up",
    "circleclose": "an iris closing: closing in on one thing, the end of a story",
    "zoomin": "a zoom in: dramatic emphasis, diving into a detail",
    "hblur": "a blur: a dream, a memory, confusion, time passing",
    "pixelize": "pixels: technology, the digital world, a glitch",
    "radial": "a clock sweep: time passing, cycles",
}
TransitionChoice = Literal[tuple(["default", *config.TRANSITIONS])]


class SceneDirection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scene: int = Field(description="Scene number, counting from 0")
    transition: TransitionChoice = Field(description="How this scene comes in after the scene before it")
    motion: str = Field(description="How this scene's picture should move if it is animated into a 5-second clip: "
                                    "one camera move and what moves within the picture, at most 25 words")
    pause_after: float = Field(description="Seconds of silent pause after this scene (2 to 5), or 0 for none")
    pause_visual: str = Field(description="For a pause: 2-5 concrete search words for what to show during it; "
                                          "otherwise empty")
    beat: float = Field(description="Seconds of quiet after this scene's narration before the next scene starts, "
                                    "when a line should land without a whole silent scene (1 to 2.5), or 0 for the "
                                    "usual short pause")
    breaths: List[str] = Field(default_factory=list, description=(
        "Places inside this scene's narration where the voice should stop for a moment before it goes on: for each, "
        "the 2 to 6 words that come right before the stop, copied exactly. An empty list for almost every scene"))


class Direction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenes: List[SceneDirection]


MAX_BEAT = 2.5   # the longest quiet Claude gives a line to land (a scene's own "pause"; at most voice.MAX_PAUSE)
DIRECTION_SYSTEM = """You are the film editor of a faceless documentary YouTube channel. The narration is final: never change or comment on it. You decide how each scene comes in after the one before it, how each scene's picture should move if it is turned into a short clip, and where a moment of silence lets the story land. You favour restraint: an effect or a pause is noticed only when it is rare and earned."""


def suggest_direction(script: dict, scenes: list[int] | None = None) -> dict:
    """Claude suggests each scene's transition (from the narration's tempo, drama and turns), how its picture
    could move when animated (the visual's "motion"), and a few silent scenes after big moments. Fills only what
    is missing, for these scenes (all by default): a scene keeps its own transition and motion, the first scene has
    no transition, and a script that already has silent scenes gets no more. Changes `script` in place (silent
    scenes are inserted). Claude also gives a few lines that should land a longer quiet after them (the scene's own
    "pause", 1 to MAX_BEAT seconds), on scenes without a pause of their own, not followed by a silent scene. And
    (TASK-113, CLAUDE_VOICE_PAUSES) a few places inside a line where the voice should stop for a moment: a pause
    mark is put into the narration there (add_breath), in scenes whose narration has none.
    Returns {"transitions": n, "motions": n, "pauses": n, "beats": n, "breaths": n, "origin": None or, when scenes
    were inserted, where each scene came from (see insert_pauses)}."""
    n = len(script["scenes"])
    wanted = set(range(n)) if scenes is None else {i for i in scenes if 0 <= i < n}
    if not wanted:
        return {"transitions": 0, "motions": 0, "pauses": 0, "beats": 0, "breaths": 0, "origin": None}
    lines = []
    for i, s in enumerate(script["scenes"]):
        v = s.get("visual") or {}
        lines.append(f"{i}. {spoken(s)} [its visual shows: {v.get('prompt') or v.get('query') or 'unknown'}]")
    effects = "\n".join(f'- "{k}": {TRANSITION_USES.get(k, config.TRANSITIONS.get(k, k))}'
                        for k in ["default", *config.TRANSITIONS])
    numbered = "\n".join(lines)
    silent = [i for i, sc in enumerate(script["scenes"]) if not (sc.get("narration") or "").strip()]
    cap = max(1, (n - len(silent)) // 8)   # (the most pauses Claude may add)
    beat_cap = max(1, (n - len(silent)) // 5)   # (the most longer pauses after a line)
    breath_cap = max(1, (n - len(silent)) // 4)   # (the most scenes that get a stop inside a line)
    breath_rule = ("an empty list for every scene." if not config.CLAUDE_VOICE_PAUSES else
                   "places inside this scene's narration where the voice should stop for about half a second before "
                   "it goes on: after a question to the viewer, before a reveal, or between two short sentences that "
                   "each need their own moment. For each, copy the 2 to 6 words that come right before the stop, "
                   "exactly as they are written, with their punctuation. An empty list for almost every scene: at "
                   f"most {breath_cap} scene(s) in the whole video get any, at most {MAX_BREATHS} in one scene, never "
                   "after a scene's last words (the pause after the scene is there), and none for a silent scene.")
    pause_rule = ("The video already has its silent scenes: give pause_after 0 and an empty pause_visual for every scene."
                  if silent else
                  "whether a short silent pause should follow this scene, so a big reveal, a twist, an emotional line or "
                  "the end of a chapter can sink in over a visual and the music. 0 for none, which is right for almost "
                  f"every scene; otherwise 2 to 5 seconds. At most {cap} in the whole video, never after the last scene "
                  "(the video's ending already holds), never two close together. For a pause, pause_visual is 2-5 "
                  "concrete search words for what to show during it: something calm that echoes the scene, e.g. "
                  "\"starfield slowly turning\"; otherwise empty.")
    prompt = f"""Video title: {script.get('title', '')}

The scenes, numbered from 0, with what each one's visual shows:
{numbered}

For every scene give:
1. transition: how it comes in after the scene before it. The options:
{effects}
Use "default" for most scenes. Choose another effect only where the story's tempo, drama or a twist calls for it: at most about one scene in five, never two eye-catching effects in a row, and the same effect for the same kind of moment. Scene 0 has nothing before it: give it "default". A silent scene is a pause to let the scene before it sink in: a slow way in suits it.
2. motion: how its picture should move if it is animated into a 5-second clip: one camera move (a push-in, pull-back, pan, tilt, orbit, sideways glide, or a still camera) and what moves within the picture (water, smoke, clouds, light, leaves, people), in at most 25 words, e.g. "Slow push-in on the glowing lava as steam drifts upward". Calm moments get slow, gentle moves, dramatic ones bolder ones. Describe only what the visual is said to show.
3. pause_after and pause_visual: {pause_rule}
4. beat: seconds of quiet after this scene's narration before the next scene starts, when a line should land without a whole silent scene: 1 to 2.5 after a striking fact, a question to the viewer or a turn in the story. 0 for the usual short pause, which is right for almost every scene. At most {beat_cap} in the whole video, never after the last scene, never on a scene that gets a silent pause or is followed by one, and 0 for a silent scene.
5. breaths: {breath_rule}"""
    plan = claude.claude_json(config.ANTHROPIC_MODEL, DIRECTION_SYSTEM, prompt, Direction, max_tokens=8000,
                              task="direction")
    added = {"transitions": 0, "motions": 0, "pauses": 0, "beats": 0, "breaths": 0, "origin": None}
    pauses = []
    for d in plan.scenes:
        if d.scene in wanted and not silent and 0 <= d.scene < n - 1 and d.pause_after >= 1 and len(pauses) < cap:
            pauses.append((d.scene, round(min(max(d.pause_after, 2.0), 5.0), 1), " ".join(d.pause_visual.split())[:100]))
        if d.scene not in wanted:
            continue
        scene = script["scenes"][d.scene]
        # (the default effect is left unset, so the scene goes on following the default from Settings)
        if d.scene > 0 and d.transition in config.TRANSITIONS and d.transition != config.TRANSITION \
                and not scene.get("transition"):
            scene["transition"] = d.transition
            added["transitions"] += 1
        motion = " ".join(d.motion.split())[:300]
        visual = scene.setdefault("visual", {})
        if motion and not (visual.get("motion") or "").strip():
            visual["motion"] = motion
            added["motions"] += 1
    paused = {i for i, _, _ in pauses}
    for d in plan.scenes:   # (before the silent scenes are inserted: d.scene is still the scene's index)
        if added["beats"] >= beat_cap:
            break
        if d.scene not in wanted or not 0 <= d.scene < n - 1 or d.scene in paused or d.beat < 0.5:
            continue
        scene, following = script["scenes"][d.scene], script["scenes"][d.scene + 1]
        if not (scene.get("narration") or "").strip() or not (following.get("narration") or "").strip() \
                or scene.get("pause") is not None:   # a silent scene, one before a silent scene, or the creator's own
            continue
        scene["pause"] = round(min(max(d.beat, 1.0), MAX_BEAT), 1)
        added["beats"] += 1
    breathed = 0
    for d in plan.scenes if config.CLAUDE_VOICE_PAUSES else []:   # (TASK-113) a stop inside a line, where Claude asks
        if breathed >= breath_cap:
            break
        if d.scene not in wanted or not 0 <= d.scene < n or not d.breaths:
            continue
        scene = script["scenes"][d.scene]
        text = (scene.get("narration") or "").strip()
        if not text or common.has_pauses(text):   # a silent scene, or one with the creator's own pauses
            continue
        marked, count = text, 0
        for words in d.breaths:
            new = add_breath(marked, words) if count < MAX_BREATHS else None
            if new:
                marked, count = new, count + 1
        if count:
            scene["narration"] = marked
            added["breaths"] += count
            breathed += 1
    if pauses:
        added["origin"] = insert_pauses(script, pauses)
        added["pauses"] = len(pauses)
    return added


MAX_BREATHS = 2   # the most stops Claude puts inside one scene's narration
_BREATH_CLOSERS = re.compile(r"[.,;:!?…\"'”’)\]]*")


def add_breath(narration: str, words: str) -> str | None:
    """The narration with a pause mark ("[pause]") after `words`, as Claude copied them from it: only where they are
    found once, as whole words, with more to say after them (their closing punctuation stays with them). None when
    they cannot be placed, so nothing is ever put in a wrong spot."""
    tokens = str(words or "").split()
    if not tokens or len(tokens) > 12:
        return None
    pattern = r"\s+".join(re.escape(t) for t in tokens)
    found = list(re.finditer(pattern, narration)) or list(re.finditer(pattern, narration, re.IGNORECASE))
    if len(found) != 1:
        return None
    start, end = found[0].span()
    if start and narration[start - 1].isalnum():   # (it starts inside a word)
        return None
    end = _BREATH_CLOSERS.match(narration, end).end()
    rest = narration[end:]
    if not rest.strip() or not rest[0].isspace():   # at the end, or inside a word
        return None
    return f"{narration[:end]} [pause]{rest}"


def insert_pauses(script: dict, pauses: list[tuple[int, float, str]]) -> list[int | None]:
    """Insert a silent scene after each of these scenes: (scene, seconds, search words for its visual; empty = the
    scene's own), searched where the scene's visual is. Chapters and the thumbnail scene follow their scenes.
    Returns where each scene now came from (its old index; None for a new silent scene), as remapping needs."""
    after = {i: (seconds, words) for i, seconds, words in pauses}
    scenes, origin = [], []
    for i, scene in enumerate(script["scenes"]):
        scenes.append(scene)
        origin.append(i)
        if i in after:
            seconds, words = after[i]
            v = scene.get("visual") or {}
            scenes.append({"narration": "", "seconds": seconds,
                           "visual": {"source": v.get("source") or "stock_video", "query": words or v.get("query") or ""}})
            origin.append(None)
    script["scenes"] = scenes
    for c in script.get("chapters") or []:
        if c.get("scene") in origin:
            c["scene"] = origin.index(c["scene"])
    if isinstance(script.get("thumbnail_scene"), int) and script["thumbnail_scene"] in origin:
        script["thumbnail_scene"] = origin.index(script["thumbnail_scene"])
    return origin


def add_direction(script: dict) -> None:
    """When a script is written: Claude's transitions and picture motion (CLAUDE_DIRECTION), never failing the
    script over them."""
    if not config.CLAUDE_DIRECTION:
        return
    try:
        added = suggest_direction(script)
    except Exception as e:   # (the script is what matters; this can be asked for again on the Script tab)
        common.log(f"Claude could not suggest transitions and motion ({str(e)[:200]}); "
                   "use “Suggest transitions and motion” on the Script tab to try again")
        return
    common.log(f"Claude suggested {added.get('transitions', 0)} transition(s) for dramatic moments, how "
               f"{added.get('motions', 0)} picture(s) could move when animated, {added.get('pauses', 0)} silent scene(s), "
               f"{added.get('beats', 0)} longer pause(s) after a line and {added.get('breaths', 0)} short stop(s) "
               "inside a line")
