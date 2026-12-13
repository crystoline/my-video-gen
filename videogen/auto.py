"""Preparing a whole video with Claude in one go, up to the point where the creator reviews it and builds: the
script, the fact-check (with its fixes applied), on-screen text and charts, transitions, motion and pauses, a
visual plan (which scenes get real footage, an AI image, an animated clip or the chart), music pauses, and every
visual fetched with Claude picking from the previews. Paid AI work stays within AUTO_AI_IMAGES and AUTO_AI_CLIPS.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, List, Literal

from pydantic import BaseModel, ConfigDict, Field

from . import config, common, claude, channels, writer, voice, visuals, render, chart


# ----------------------------------------------------------------------------
# The visual plan: per scene, where its visual comes from and whether it is worth animating
# ----------------------------------------------------------------------------
class ScenePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scene: int = Field(description="Scene number, counting from 0")
    source: Literal["nasa", "stock_video", "stock_photo", "archive", "cartoon", "ai", "chart"] = Field(
        description="Where this scene's visual comes from")
    query: str = Field(description="2-5 concrete, searchable English words for what is visible (also for an AI image: "
                                   "the full prompt is written later)")
    visuals: int = Field(description="How many different visuals the scene shows: 0 for automatic (almost always), "
                                     "2 or 3 only when the narration lists several things to see in turn")
    animate: bool = Field(description="Whether this scene's picture, if it ends up a still, is worth turning into a "
                                      "moving clip: only the most important moments")
    priority: int = Field(description="How much this scene would gain from AI work, 1 (most) to 5 (least)")


class VisualPlanAuto(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenes: List[ScenePlan]


PLAN_SYSTEM = """You are the picture editor of a faceless documentary YouTube channel. You decide where every scene's visual comes from so that each picture matches what is being said, nothing feels out of place, and real footage is used wherever real footage can exist. You spend the AI budget only where it buys something real footage cannot show."""


def plan_visuals_auto(script: dict, scenes: list[int], max_ai: int, animate_ok: bool,
                      channel: dict | None = None) -> list[dict]:
    """Claude plans the visuals of these scenes: the source, search words, how many visuals, and which stills are
    worth animating. At most `max_ai` scenes get an AI image (0: none). Returns the plans for the scenes asked, in
    scene order; a scene without a chart never gets "chart"."""
    channel = channel or channels.get_channel(None)
    wanted = sorted({i for i in scenes if 0 <= i < len(script["scenes"])})
    if not wanted:
        return []
    lines = []
    for i, s in enumerate(script["scenes"]):
        v = s.get("visual") or {}
        extra = " [has a chart of its numbers]" if s.get("chart") else ""
        lines.append(f"{i}. {writer.spoken(s)} (current search: {v.get('source', '')}: {v.get('query', '')}){extra}")
    tips = f"\nChannel guidance for visuals: {channel['visuals']}" if channel.get("visuals") else ""
    kids = channel.get("age") in channels.KID_AGES
    ai_rule = (f"- \"ai\": an AI-generated {'cartoon illustration' if kids else 'photorealistic image'}. Only where no real footage or photograph can exist: "
               f"the distant past, extinct creatures, the inside of a cell or a star, a hypothetical scene, a specific "
               f"moment nobody filmed. At most {max_ai} scenes in the whole video, the ones that gain most; give every "
               f"other scene real footage." if max_ai > 0 else
               "- \"ai\" is not available for this video: choose real footage for every scene.")
    animate_rule = ("`animate`: true for the two or three most important moments whose visual will be a still (an AI "
                    "image, a photo or an artwork), so a slow camera move brings it to life; false for clips and for "
                    "everything ordinary." if animate_ok else "`animate`: always false.")
    prompt = f"""Video title: {script.get('title', '')}
Channel: {channel['about']}

The scenes, numbered from 0, each with the search it has now:
{chr(10).join(lines)}

Plan the visual of each of these scenes: {', '.join(str(i) for i in wanted)}.
Sources:
- "stock_video": stock footage. The first choice for the real world today: nature, oceans, weather, cities, people, animals, technology, everyday life. Moving pictures keep viewers watching.
- "stock_photo": a stock photo, when a still fits better (an object, a portrait, a modern place).
- "nasa": NASA's library. Only for space: planets, moons, the Sun, stars, galaxies, spacecraft, astronauts, Earth from orbit.
- "archive": historical photos, artworks, documents, maps and museum objects (Wikimedia Commons, Openverse, the Smithsonian). For history, famous people, named places, inventions, artefacts.
- "cartoon": cartoons, animated clips and drawn illustrations (free). For a video aimed at children, or a simple, playful explanation; otherwise only for an idea no camera can film.
{ai_rule}
- "chart": the scene's own chart of the numbers in its narration. Only for a scene marked as having a chart, and only when seeing those numbers compared is the point of the scene.
`query`: 2-5 concrete, searchable English words for what is visible (e.g. "lava flow ocean night", "Apollo 11 launch", "medieval manuscript illumination"). Name what the camera sees, never an idea; keep consecutive scenes visually varied; for a named thing, name it. For "ai", words that describe the picture (its prompt is written later).
`visuals`: 0 (automatic) for almost every scene; 2 or 3 only when the narration lists several things to see one after another.
{animate_rule}
`priority`: 1 (gains most from AI) to 5 (least), used to keep within the budget.{tips}{writer.age_note(channel, visuals=True)}"""
    plan = claude.claude_json(config.ANTHROPIC_MODEL, PLAN_SYSTEM, prompt, VisualPlanAuto, max_tokens=8000, task="plan")
    by_scene = {p.scene: p for p in plan.scenes if p.scene in wanted}
    out = []
    for i in wanted:
        p = by_scene.get(i)
        if not p:
            continue
        s = script["scenes"][i]
        source = p.source
        if source == "chart" and not s.get("chart"):
            source = "stock_photo"
        query = " ".join(p.query.split())[:100] or (s.get("visual") or {}).get("query") or ""
        out.append({"scene": i, "source": source, "query": query,
                    "visuals": p.visuals if p.visuals in (2, 3) else None, "animate": bool(p.animate),
                    "priority": min(max(p.priority, 1), 5)})
    return out


# ----------------------------------------------------------------------------
# Music pauses: Claude decides where the music stops and where it comes back
# ----------------------------------------------------------------------------
MUSIC_RESUME = "music"   # the cue that brings the video's own track back after "none"


class MusicCue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scene: int = Field(description="Scene number, counting from 0")
    music: Literal["none", "music"] = Field(description="\"none\": the music stops from this scene on; \"music\": "
                                                        "the video's track comes back from this scene on")


class MusicCues(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cues: List[MusicCue]


MUSIC_SYSTEM = """You are the sound editor of a faceless documentary YouTube channel. Background music plays under the whole video unless you stop it. You stop it only where silence serves the story, and you bring it back where the story moves on."""


def suggest_music_cues(script: dict) -> int:
    """Claude decides where the background music pauses and resumes: a "none" cue where silence serves a grave or
    tense passage, and a "music" cue (the video's own track) where it comes back. Scenes that already have a cue
    are kept; a script with cues gets no more. Returns how many cues were set."""
    if any(render.music_cue(s) for s in script["scenes"]):
        return 0
    n = len(script["scenes"])
    numbered = "\n".join(f"{i}. {writer.spoken(s)}" for i, s in enumerate(script["scenes"]))
    prompt = f"""Narration of a YouTube video, {n} scenes numbered from 0 (background music plays under all of it by default):
{numbered}

Where should the music stop, and where should it come back? Stop it ("none") only for a passage where silence serves the story: a death, a disaster, a solemn fact, a moment of tension or a big reveal that the voice should carry alone. Bring it back ("music") at the scene where the story moves on, usually 1 to 3 scenes later; never leave the video silent to the end unless the last scenes are the solemn passage. Most videos need no pause, and none needs more than two. Return only the scenes where something changes, in order; return an empty list when the music should simply play throughout."""
    plan = claude.claude_json(config.ANTHROPIC_MODEL, MUSIC_SYSTEM, prompt, MusicCues, max_tokens=2000, task="music")
    cues = sorted({c.scene: c.music for c in plan.cues if 0 <= c.scene < n}.items())
    # Only a stop followed by a return makes sense (and at most two pauses): drop anything else
    kept, state, pauses = [], MUSIC_RESUME, 0
    for i, cue in cues:
        if cue == "none" and state == MUSIC_RESUME and pauses < 2:
            kept.append((i, cue))
            state, pauses = "none", pauses + 1
        elif cue == MUSIC_RESUME and state == "none":
            kept.append((i, cue))
            state = MUSIC_RESUME
    for i, cue in kept:
        script["scenes"][i]["music"] = cue
    if kept:
        common.log("Music pauses: " + ", ".join(f"{'stops' if c == 'none' else 'returns'} at scene {i + 1}" for i, c in kept))
    return len(kept)


# ----------------------------------------------------------------------------
# The whole preparation
# ----------------------------------------------------------------------------
@contextmanager
def claude_picking():
    """While this runs, every visual search ends with Claude choosing from the previews (as AUTO_PICK=auto)."""
    before = config.AUTO_PICK
    config.AUTO_PICK = "auto" if os.getenv("ANTHROPIC_API_KEY") else before
    try:
        yield
    finally:
        config.AUTO_PICK = before


def apply_fact_fixes(script: dict, check: dict) -> int:
    """Put the fact-checker's corrected narration into the script, remembering each scene's wording before (so the
    Script tab can show the change and undo it). Returns how many were applied."""
    applied = 0
    for issue in check.get("issues") or []:
        i, fixed = issue.get("scene"), (issue.get("fixed_narration") or "").strip()
        if not (isinstance(i, int) and 0 <= i < len(script["scenes"]) and fixed):
            continue
        scene = script["scenes"][i]
        if not scene["narration"].strip() or scene["narration"].strip() == fixed:   # (silent, or already so)
            continue
        issue["original_narration"] = scene["narration"]
        issue["applied"] = True
        scene["narration"] = fixed
        applied += 1
    return applied


def ai_budget() -> tuple[int, int]:
    """(AI images, animated clips) the preparation may spend on, given the settings and the keys."""
    images = config.AUTO_AI_IMAGES if visuals.ai_enabled() else 0
    clips = config.AUTO_AI_CLIPS if visuals.ai_enabled("video") else 0
    return max(images, 0), max(clips, 0)


def prepare(project: Path, script: dict | None, stage: Callable[[str, int, int], None],
            remap: Callable[[list, int], None], topic: str | None = None, minutes: float = 6.0) -> dict:
    """Prepare a video for review: the script (written from `topic` when there is none), fact-check with fixes
    applied (AUTO_APPLY_FIXES), on-screen text and charts, transitions, motion and pauses, the visual plan, music
    pauses, and every missing visual fetched with Claude picking (AI images and animated clips within the budget).
    `stage(name, step, of)` reports progress; `remap(origin, old_n)` moves files when scenes are inserted.
    Returns what was done. Narration is not made: the creator reviews, then builds."""
    project = Path(project)
    channel = channels.project_channel(project)
    steps = 7
    done: dict = {}

    stage("Script", 1, steps)
    if script is None:
        if not topic:
            raise RuntimeError("No script and no topic to write one from")
        common.log(f"Writing script: {topic} (channel: {channel['name']})")
        script = writer.write_script(topic, minutes, writer.previous_titles(project, channel_id=channel["id"]), channel=channel)
        common.save_json(project / "script.json", script)
        done["script"] = True
    else:
        common.log("Using the script this video has")

    stage("Fact-check", 2, steps)
    common.log("Fact-checking (web search)")
    check = writer.fact_check(script, project, channel=channel)
    if config.AUTO_APPLY_FIXES:
        done["fixes"] = apply_fact_fixes(script, check)
        if done["fixes"]:
            common.log(f"Applied {done['fixes']} fact-check fix(es) to the narration (the Script tab shows each one; "
                       "Undo puts the old wording back)")
    common.save_json(project / "factcheck.json", check)
    common.save_json(project / "script.json", script)
    writer.write_review(project, script, check)
    common.log(f"Fact-check found {len(check.get('issues') or [])} issue(s)")

    stage("On-screen text and charts", 3, steps)
    try:
        extras = writer.suggest_extras(script)
        common.log(f"On-screen text for {extras['callouts']} scene(s), {extras['charts']} chart(s)")
        done["extras"] = extras
    except Exception as e:
        common.log(f"Claude could not suggest on-screen text and charts ({str(e)[:160]}); going on without")
    common.save_json(project / "script.json", script)

    stage("Transitions, motion and pauses", 4, steps)
    old_n = len(script["scenes"])
    try:
        direction = writer.suggest_direction(script)
        if direction.get("origin"):
            remap(direction["origin"], old_n)
        common.log(f"{direction['transitions']} transition(s), motion for {direction['motions']} picture(s), "
                   f"{direction.get('pauses', 0)} silent scene(s), {direction.get('beats', 0)} longer pause(s) after a line, "
                   f"{direction.get('breaths', 0)} short stop(s) inside a line")
        done["direction"] = direction
    except Exception as e:
        common.log(f"Claude could not suggest transitions and motion ({str(e)[:160]}); going on without")
    common.save_json(project / "script.json", script)

    stage("Visual plan", 5, steps)
    manifest = common.load_manifest(project)
    missing = [i for i in range(len(script["scenes"]))
               if not (i < len(manifest) and manifest[i] and Path(manifest[i]["path"]).exists())]
    max_images, max_clips = ai_budget()
    plans = []
    if missing:
        try:
            plans = plan_visuals_auto(script, missing, max_images, max_clips > 0, channel)
        except Exception as e:
            common.log(f"Claude could not plan the visuals ({str(e)[:160]}); using each scene's own search")
    ai_scenes = sorted((p for p in plans if p["source"] == "ai"), key=lambda p: p["priority"])
    for p in ai_scenes[max_images:]:   # over the budget: real footage instead (drawings for a children's video)
        p["source"] = "cartoon" if channel.get("age") in channels.KID_AGES else "stock_video"
    for p in plans:
        scene = script["scenes"][p["scene"]]
        scene["visual"] = dict(scene.get("visual") or {}, source=p["source"] if p["source"] != "chart" else "stock_photo",
                               query=p["query"])
        if p["visuals"]:
            scene["shots"] = p["visuals"]
    common.save_json(project / "script.json", script)
    if plans:
        sources = {}
        for p in plans:
            sources[p["source"]] = sources.get(p["source"], 0) + 1
        common.log("Visual plan: " + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in sorted(sources.items())))
    done["plan"] = {"scenes": len(plans), "ai": sum(1 for p in plans if p["source"] == "ai")}

    try:
        done["music"] = suggest_music_cues(script)
    except Exception as e:
        common.log(f"Claude could not place music pauses ({str(e)[:160]}); the music plays throughout")
    common.save_json(project / "script.json", script)

    stage("Visuals", 6, steps)
    for p in plans:
        if p["source"] == "chart" and script["scenes"][p["scene"]].get("chart"):
            chart.use_chart(project, p["scene"], script["scenes"][p["scene"]]["chart"])
    timeline = voice.current_timeline(project, script)
    with claude_picking():
        visuals.gather_visuals(project, script, timeline)
    done["visuals"] = len(missing)

    stage("Animating key stills", 7, steps)
    manifest = common.load_manifest(project)
    animated = 0
    for p in sorted((p for p in plans if p["animate"]), key=lambda p: p["priority"]):
        if animated >= max_clips:
            break
        i = p["scene"]
        still = visuals.scene_slot(manifest, i, 1)
        if visuals.animate_problem(still):
            continue
        try:
            common.log(f"Animating scene {i + 1}'s picture")
            # (a picture Claude finds unable to show the move stays a picture, and the script is left alone)
            visuals.animate_visual(project, i, 1, (script["scenes"][i].get("visual") or {}).get("motion") or "",
                                   rewrite=False)
            animated += 1
        except Exception as e:
            common.log(f"  Could not animate scene {i + 1} ({str(e)[:160]}); it stays a picture")
    done["animated"] = animated
    if max_clips and not animated and any(p["animate"] for p in plans):
        common.log("No still was animated (the chosen scenes ended up as clips, or animating failed)")
    common.log("Prepared: review the script and visuals, then build the preview")
    return done
