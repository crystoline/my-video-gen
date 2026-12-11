"""Preparing the whole video with Claude: script, fact-check with fixes applied, extras, direction, the visual plan
(within the AI budget), music pauses, every visual fetched with Claude picking, key stills animated; then review."""
from __future__ import annotations

import subprocess

import pipeline as pl
from helpers import H, needs_ffmpeg, new_project, png_bytes, project, run_job, wait
from test_ai import fal  # noqa: F401  (the faked fal.ai)


def test_fact_check_fixes_are_applied_and_remembered():
    script = {"scenes": [{"narration": "The Moon is 300,000 km away."}, {"narration": "", "seconds": 3},
                         {"narration": "Already right."}]}
    check = {"issues": [{"scene": 0, "fixed_narration": "The Moon is about 384,000 km away."},
                        {"scene": 1, "fixed_narration": "Words for a pause"},        # silent: stays silent
                        {"scene": 2, "fixed_narration": "Already right."},           # nothing to change
                        {"scene": 7, "fixed_narration": "x"}, {"scene": 0, "fixed_narration": ""}]}
    assert pl.apply_fact_fixes(script, check) == 1
    assert script["scenes"][0]["narration"] == "The Moon is about 384,000 km away."
    assert check["issues"][0] == {"scene": 0, "fixed_narration": "The Moon is about 384,000 km away.",
                                  "original_narration": "The Moon is 300,000 km away.", "applied": True}
    assert script["scenes"][1]["narration"] == "" and "applied" not in check["issues"][1]


def test_claude_plans_the_visuals_within_the_budget(monkeypatch):
    seen = {}

    def fake(model, system, prompt, schema, max_tokens=16000, task=""):
        seen.update(prompt=prompt, task=task)
        return schema(scenes=[
            {"scene": 0, "source": "ai", "query": "early Earth molten surface", "visuals": 0, "animate": True, "priority": 1},
            {"scene": 1, "source": "chart", "query": "chart", "visuals": 0, "animate": False, "priority": 5},
            {"scene": 2, "source": "chart", "query": "no chart here", "visuals": 2, "animate": False, "priority": 4},
            {"scene": 3, "source": "stock_video", "query": "  ocean   waves crashing ", "visuals": 7, "animate": False, "priority": 3},
            {"scene": 9, "source": "nasa", "query": "out of range", "visuals": 0, "animate": False, "priority": 1}])

    monkeypatch.setattr(pl, "claude_json", fake)
    script = {"title": "T", "scenes": [
        {"narration": "Four billion years ago.", "visual": {"source": "nasa", "query": "early earth"}},
        {"narration": "Three numbers compared.", "visual": {"source": "stock_photo", "query": "numbers"},
         "chart": {"title": "Sizes", "unit": "km", "items": [{"label": "a", "value": 1}, {"label": "b", "value": 2}]}},
        {"narration": "No chart.", "visual": {"source": "stock_photo", "query": "x"}},
        {"narration": "Waves.", "visual": {"source": "stock_video", "query": "waves"}}]}
    plans = pl.plan_visuals_auto(script, [0, 1, 2, 3], max_ai=2, animate_ok=True)
    assert [(p["scene"], p["source"], p["visuals"], p["animate"]) for p in plans] == [
        (0, "ai", None, True), (1, "chart", None, False), (2, "stock_photo", 2, False), (3, "stock_video", None, False)]
    assert plans[3]["query"] == "ocean waves crashing" and plans[0]["priority"] == 1
    assert seen["task"] == "plan" and "At most 2 scenes" in seen["prompt"] and "[has a chart of its numbers]" in seen["prompt"]
    # With no AI budget, Claude is told so
    pl.plan_visuals_auto(script, [0], max_ai=0, animate_ok=False)
    assert '"ai" is not available' in seen["prompt"] and "always false" in seen["prompt"]


def test_claude_places_music_pauses_that_stop_and_return(monkeypatch):
    def fake(model, system, prompt, schema, max_tokens=16000, task=""):
        fake.task = task
        return schema(cues=[{"scene": 2, "music": "none"}, {"scene": 4, "music": "music"}, {"scene": 5, "music": "music"},
                            {"scene": 6, "music": "none"}, {"scene": 8, "music": "music"}, {"scene": 9, "music": "none"},
                            {"scene": 40, "music": "none"}])

    monkeypatch.setattr(pl, "claude_json", fake)
    script = {"scenes": [{"narration": f"Scene {k}."} for k in range(12)]}
    assert pl.suggest_music_cues(script) == 4   # a third pause and a return without a stop are dropped
    assert [(i, s["music"]) for i, s in enumerate(script["scenes"]) if s.get("music")] == [
        (2, "none"), (4, "music"), (6, "none"), (8, "music")]
    assert fake.task == "music"
    assert pl.suggest_music_cues(script) == 0   # a script with cues gets no more
    # In the mix, "music" brings the video's own track back after "none"
    base = pl.Path("/music/base.mp3")
    timeline = [{"duration": 2.0}] * 12
    sections = pl.music_sections(script, timeline, base)
    assert [(s["track"], s["seconds"]) for s in sections] == [(base, 4.0), (None, 4.0), (base, 4.0), (None, 4.0), (base, 8.0)]


@needs_ffmpeg
def test_preparing_a_whole_video_from_a_topic(client, fakes, fal, monkeypatch, tmp_path):
    monkeypatch.setattr(pl, "AI_VISUALS", "images_and_video")
    monkeypatch.setattr(pl, "AUTO_AI_IMAGES", 1)
    monkeypatch.setattr(pl, "AUTO_AI_CLIPS", 1)
    # The faked fact-checker corrects scene 2 (helpers.Fakes.fact_check); Claude's plan: an AI image for scene 0 and
    # another for scene 3 (over the budget of 1: real footage instead), the chart for scene 1, two visuals for scene 2,
    # and scenes 0 and 1 worth animating
    fakes.plan = [
        {"scene": 0, "source": "ai", "query": "young earth glowing", "visuals": None, "animate": True, "priority": 2},
        {"scene": 1, "source": "chart", "query": "chart", "visuals": None, "animate": True, "priority": 1},
        {"scene": 2, "source": "stock_video", "query": "lab glassware", "visuals": 2, "animate": False, "priority": 5},
        {"scene": 3, "source": "ai", "query": "deep time", "visuals": None, "animate": False, "priority": 3}]
    extras_calls = []

    def extras(script):
        extras_calls.append(1)
        script["scenes"][1]["chart"] = {"title": "Ages", "unit": "years", "items": [{"label": "a", "value": 1}, {"label": "b", "value": 3}]}
        return {"callouts": 0, "charts": 1}

    monkeypatch.setattr(pl, "suggest_extras", extras)
    picks = []   # what AUTO_PICK was while visuals were searched: Claude must be choosing
    real_find = fakes.find_visual

    def find(scene, used, min_seconds):
        picks.append(pl.AUTO_PICK)
        return real_find(scene, used, min_seconds)

    monkeypatch.setattr(pl, "find_visual", find)
    clip = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=2:size=640x360:rate=24",
                    "-pix_fmt", "yuv420p", str(clip)], check=True)
    fal.state["result"] = {"images": [{"url": "https://v3.fal.media/files/one.jpg"}]}
    downloads = []

    def download(url, dest):
        downloads.append(url)
        dest.write_bytes(clip.read_bytes() if url.endswith(".mp4") else png_bytes())

    monkeypatch.setattr(pl, "download", download)
    results = iter([{"images": [{"url": "https://v3.fal.media/files/one.jpg"}]}, {"video": {"url": "https://v3.fal.media/files/c.mp4"}}])
    monkeypatch.setattr(pl, "fal_run", lambda model, args: (fal.calls["posts"].append((model, None, args)), next(results))[1])

    r = client.post("/api/projects", headers=H, json={"topic": "How old is the Earth", "minutes": 3, "auto": True})
    assert r.status_code == 200, r.get_json()
    slug = r.get_json()["slug"]
    assert r.get_json()["job"]["label"] == "Prepare the whole video"
    job = wait(client, r.get_json()["job"]["id"])
    assert job["stage"] == {"name": "Animating key stills", "step": 7, "of": 7}
    P = pl.PROJECTS_DIR / slug
    p = project(client, slug)
    script = p["script"]
    # The script, with the fact-check fix applied and remembered
    assert script["scenes"][2]["narration"] == "Corrected scene two."
    fc = pl.load_json(P / "factcheck.json")
    assert fc["issues"][0]["applied"] and fc["issues"][0]["original_narration"] == "This is narration number 2 for the test video."
    assert extras_calls == [1] and fakes.direction_calls == [4] and fakes.music_calls == 1
    # The plan was asked for every scene with the budget, then applied within it
    assert fakes.plan_calls == [([0, 1, 2, 3], 1, True)]
    assert script["scenes"][0]["visual"]["source"] == "ai" and script["scenes"][3]["visual"]["source"] == "stock_video"
    assert script["scenes"][2]["visual"]["query"] == "lab glassware" and script["scenes"][2]["shots"] == 2
    assert script["scenes"][1]["visual"]["source"] == "stock_photo" and script["scenes"][1]["visual"]["query"] == "chart"
    # Every scene has a visual: the chart, the AI image (prompt written), Claude's picks for the rest
    m = pl.load_json(P / "assets.json")
    assert m[1]["source"] == "chart" and m[0]["source"] == "ai" and m[3].get("source") != "ai"
    assert m[1]["kind"] == "video" and m[1]["seconds"] >= 59   # the chart builds up (Settings), then holds: a clip
    assert fakes.prompt_calls == [[0]] and set(picks) == {"auto"} and len(picks) == 3   # scenes 2 (2 shots) and 3
    assert len(m[2]["shots"]) == 1 and p["visuals_ready"] == 4
    # Only scene 0's still was animated (scene 1's chart cannot be; the budget is 1 anyway)
    assert [c[0] for c in fal.calls["posts"]] == [pl.AI_IMAGE_MODEL, pl.AI_ANIMATE_MODEL]
    m = pl.load_json(P / "assets.json")
    assert m[0]["kind"] == "video" and m[0]["source"] == "ai"
    # Nothing was narrated: the creator reviews first
    assert fakes.tts_calls == [] and p["step"] == "review" and p["voice_todo"] == [0, 1, 2, 3]
    assert pl.AUTO_PICK == "off"   # (Claude's picking was only for the preparation)


def test_preparing_an_existing_script_fills_only_what_is_missing(client, fakes, monkeypatch):
    slug, P = new_project(client)
    run_job(client, slug, action="visuals")
    (P / "assets" / "scene_01.png").unlink()   # scene 2 lost its visual
    fakes.plan = [{"scene": 1, "source": "archive", "query": "old map", "visuals": None, "animate": False, "priority": 3}]
    monkeypatch.setattr(pl, "suggest_extras", lambda script: {"callouts": 0, "charts": 0})
    before = pl.load_json(P / "assets.json")
    e = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "prepare"}).get_json()
    whats = [i["what"] for i in e["items"]]
    assert "write the script" not in whats and any(w.startswith("fact-check") for w in whats)
    assert "plan the visuals and place music pauses" in whats and "picks 1 visual from search previews" in whats
    assert not any("AI image" in w for w in whats)   # no FAL_KEY in the tests: no AI budget
    run_job(client, slug, action="prepare")
    assert fakes.plan_calls[-1] == ([1], 0, False)
    after = pl.load_json(P / "assets.json")
    assert after[0] == before[0] and after[2] == before[2] and after[3] == before[3]
    assert after[1]["id"] != before[1]["id"]
    assert project(client, slug)["script"]["scenes"][1]["visual"] == {"source": "archive", "query": "old map"}


def test_the_music_resume_cue_is_saved_and_shown(client, fakes):
    slug, P = new_project(client)
    script = project(client, slug)["script"]
    script["scenes"][1]["music"] = "none"
    script["scenes"][2]["music"] = "music"
    r = client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["music"]["cues"] == [{"scene": 1, "music": "none"}, {"scene": 2, "music": "music"}]
    assert pl.video_inputs(P, r.get_json()["script"])["scenes"][2]["music"] == "music"


def test_preparation_settings_are_validated(client):
    for bad in ({"AUTO_AI_IMAGES": -1}, {"AUTO_AI_IMAGES": 21}, {"AUTO_AI_CLIPS": 11}):
        assert client.put("/api/settings", headers=H, json=bad).status_code == 400, bad
    assert client.put("/api/settings", headers=H, json={"AUTO_AI_IMAGES": 2, "AUTO_AI_CLIPS": 0, "AUTO_APPLY_FIXES": False}).status_code == 200
    assert (pl.AUTO_AI_IMAGES, pl.AUTO_AI_CLIPS, pl.AUTO_APPLY_FIXES) == (2, 0, False)
