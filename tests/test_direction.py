"""Claude's direction: a transition for the scenes whose tempo, drama or twist calls for one, and how each picture
could move when animated; written with the script, or asked for on the Script tab."""
from __future__ import annotations

import pipeline as pl
from helpers import H, new_project, project, run_job


def scene(narration, query="lava", **extra):
    return {"narration": narration, "visual": {"source": "stock_video", "query": query}, **extra}


def test_claude_fills_only_what_a_scene_does_not_have(monkeypatch):
    seen = {}

    def fake(model, system, prompt, schema, max_tokens=16000, task=""):
        seen.update(system=system, prompt=prompt, task=task)
        return schema(scenes=[dict(d, pause_after=d.get("pause_after", 0), pause_visual="", beat=0) for d in [
            {"scene": 0, "transition": "fadeblack", "motion": "Slow push-in on the island."},   # nothing comes before it
            {"scene": 1, "transition": "zoomin", "motion": "  Bold push-in   on the eruption as ash billows. "},
            {"scene": 2, "transition": "cut", "motion": "Pan across the lava."},                 # has its own of both
            {"scene": 3, "transition": "default", "motion": "Still camera; steam drifts."},
            {"scene": 4, "transition": "fade", "motion": "Slow pull-back."},                     # the default anyway
            {"scene": 9, "transition": "cut", "motion": "Out of range."},
            {"scene": 1, "transition": "default", "motion": "", "pause_after": 3}]])   # (it has silent scenes already)

    monkeypatch.setattr(pl, "claude_json", fake)
    script = {"title": "Lava", "scenes": [
        scene("An island rises."), scene("Then it erupted.", "eruption"),
        scene("Lava flows.", transition="hblur", visual={"source": "nasa", "query": "lava", "motion": "Mine."}),
        {"narration": "", "seconds": 3, "visual": {"source": "ai", "query": "steam", "prompt": "Steam over black rock"}},
        scene("It cools.")]}
    assert pl.suggest_direction(script) == {"transitions": 1, "motions": 4, "pauses": 0, "beats": 0, "breaths": 0,
                                            "origin": None}
    s = script["scenes"]
    assert "transition" not in s[0] and s[0]["visual"]["motion"] == "Slow push-in on the island."
    assert s[1]["transition"] == "zoomin" and s[1]["visual"]["motion"] == "Bold push-in on the eruption as ash billows."
    assert s[2]["transition"] == "hblur" and s[2]["visual"]["motion"] == "Mine."   # yours are kept
    assert "transition" not in s[3] and "transition" not in s[4]   # (they go on following the default from Settings)
    assert seen["task"] == "direction" and "restraint" in seen["system"]
    # Claude sees the narration, which scene is silent, what each visual shows, and every effect it may choose
    assert "1. Then it erupted. [its visual shows: eruption]" in seen["prompt"]
    assert f"3. {pl.SILENT_LINE} [its visual shows: Steam over black rock]" in seen["prompt"]
    assert all(f'"{k}"' in seen["prompt"] for k in pl.TRANSITIONS) and "one scene in five" in seen["prompt"]


def test_a_failure_does_not_stop_the_script(monkeypatch):
    def broken(*a, **kw):
        raise RuntimeError("overloaded")

    logs = []
    monkeypatch.setattr(pl, "suggest_direction", broken)
    monkeypatch.setattr(pl, "LOG_HOOKS", [logs.append])
    script = {"title": "T", "scenes": [scene("One.")]}
    pl.add_direction(script)
    assert any("could not suggest transitions" in line for line in logs)
    calls = []
    monkeypatch.setattr(pl, "suggest_direction", lambda s: calls.append(1))
    monkeypatch.setattr(pl, "CLAUDE_DIRECTION", False)   # switched off in Settings
    pl.add_direction(script)
    assert calls == []


def test_direction_comes_with_the_script_and_can_be_asked_for_again(client, fakes):
    slug, P = new_project(client)
    assert fakes.direction_calls == [4]   # written with the script, before the fact-check
    est = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "direction"}).get_json()
    assert [(i["service"], i["what"]) for i in est["items"]] == [("Claude", "suggest transitions, picture motion and pauses")]
    run_job(client, slug, action="direction")
    assert fakes.direction_calls == [4, 4]
    rewrite = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "rewrite"}).get_json()
    assert "suggest transitions, picture motion and pauses" in [i["what"] for i in rewrite["items"]]
    # The motion Claude wrote stays when a page that does not send it saves the script
    script = project(client, slug)["script"]
    script["scenes"][1]["visual"]["motion"] = "Slow pan across the city at dusk."
    assert client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script}).status_code == 200
    for s in script["scenes"]:
        s["visual"].pop("motion", None)
    p = client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script}).get_json()
    assert p["script"]["scenes"][1]["visual"]["motion"] == "Slow pan across the city at dusk."
    # Switched off, a new script comes without it
    assert client.put("/api/settings", headers=H, json={"CLAUDE_DIRECTION": False}).status_code == 200
    new_project(client)
    assert fakes.direction_calls == [4, 4]


def answer(*pauses):
    """A fake Claude that suggests these pauses: (scene, seconds, search words)."""
    def fake(model, system, prompt, schema, max_tokens=16000, task=""):
        answer.prompt = prompt
        return schema(scenes=[{"scene": i, "transition": "default", "motion": "", "pause_after": sec, "pause_visual": words,
                               "beat": 0} for i, sec, words in pauses])
    return fake


def beats(*entries):
    """A fake Claude that gives these scenes a longer pause after their narration: (scene, beat[, pause_after])."""
    def fake(model, system, prompt, schema, max_tokens=16000, task=""):
        beats.prompt = prompt
        return schema(scenes=[{"scene": e[0], "transition": "default", "motion": "", "beat": e[1],
                               "pause_after": e[2] if len(e) > 2 else 0, "pause_visual": ""} for e in entries])
    return fake


def test_claude_lets_a_few_lines_land_with_a_longer_pause(monkeypatch):
    """TASK-051: a striking line gets a longer quiet after it (the scene's own "pause", 1 to 2.5 s): at most one in
    five narrated scenes, never after the last scene, never on a scene that has its own pause, gets a silent scene
    after it or is followed by one."""
    script = {"title": "T", "scenes": [scene(f"Scene {k} says something.", f"query {k}") for k in range(10)]}
    script["scenes"][4]["pause"] = 0.2   # the creator's own
    s = list(script["scenes"])
    monkeypatch.setattr(pl, "claude_json", beats((1, 2), (4, 2), (9, 2), (6, 2, 3), (5, 0.3), (3, 9), (7, 1.5)))
    added = pl.suggest_direction(script)
    assert "4. beat:" in beats.prompt and "At most 2 in the whole video" in beats.prompt
    assert (added["beats"], added["pauses"]) == (2, 1)
    assert [x.get("pause") for x in s] == [None, 2.0, None, 2.5, 0.2, None, None, None, None, None]
    assert script["scenes"][7] == {"narration": "", "seconds": 3.0, "visual": {"source": "stock_video", "query": "query 6"}}
    # A script with silent scenes: none is added, and the scene before one gets no longer pause
    script = {"title": "T", "scenes": [scene("One."), scene("Two."), {"narration": "", "seconds": 3, "visual": {"source": "nasa", "query": "x"}},
                                       scene("Three."), scene("Four."), scene("Five.")]}
    monkeypatch.setattr(pl, "claude_json", beats((1, 2), (3, 1.2), (4, 2)))
    added = pl.suggest_direction(script)
    assert (added["beats"], added["pauses"]) == (1, 0)
    assert [x.get("pause") for x in script["scenes"]] == [None, None, None, 1.2, None, None]
    # Only the scenes asked for
    script = {"title": "T", "scenes": [scene(f"Scene {k}.") for k in range(6)]}
    monkeypatch.setattr(pl, "claude_json", beats((1, 2), (2, 2)))
    assert pl.suggest_direction(script, [2])["beats"] == 1 and "pause" not in script["scenes"][1]


def test_claude_adds_a_few_silent_scenes_after_big_moments(monkeypatch):
    narrated = [scene(f"Scene {k} says something.", f"query {k}") for k in range(16)]
    script = {"title": "T", "scenes": [dict(x) for x in narrated], "thumbnail_scene": 5,
              "chapters": [{"scene": 0, "title": "Start"}, {"scene": 9, "title": "Turn"}]}
    # 16 narrated scenes: at most 2 pauses; never after the last scene; lengths kept to 2-5 s
    monkeypatch.setattr(pl, "claude_json", answer((3, 9, "starfield slowly turning"), (8, 1.2, ""), (15, 3, "x"),
                                                  (11, 3, "a third one")))
    added = pl.suggest_direction(script)
    assert "At most 2 in the whole video" in answer.prompt and "never after the last scene" in answer.prompt
    assert added["pauses"] == 2 and added["origin"] == [0, 1, 2, 3, None, 4, 5, 6, 7, 8, None, 9, 10, 11, 12, 13, 14, 15]
    s = script["scenes"]
    assert s[4] == {"narration": "", "seconds": 5.0, "visual": {"source": "stock_video", "query": "starfield slowly turning"}}
    assert s[10] == {"narration": "", "seconds": 2.0, "visual": {"source": "stock_video", "query": "query 8"}}
    assert script["thumbnail_scene"] == 6 and [c["scene"] for c in script["chapters"]] == [0, 11]
    # Asked again, a script that has silent scenes gets no more
    monkeypatch.setattr(pl, "claude_json", answer((0, 3, "more")))
    assert pl.suggest_direction(script)["pauses"] == 0 and "already has its silent scenes" in answer.prompt


def test_pauses_added_to_a_narrated_script_keep_each_clip_with_its_scene(client, fakes, monkeypatch):
    slug, P = new_project(client)
    run_job(client, slug, action="voiceover")
    run_job(client, slug, action="visuals")
    clips = [pl.audio_files(P, k)["mp3"].read_bytes() for k in range(4)]
    visual_2 = pl.load_json(P / "assets.json")[2]["id"]
    # (the faked direction inserts a pause after scene 2, as Claude's would)
    monkeypatch.setattr(pl, "suggest_direction", lambda script: {
        "transitions": 0, "motions": 0, "pauses": 1, "origin": pl.insert_pauses(script, [(1, 3.0, "quiet sea")])})
    run_job(client, slug, action="direction")
    p = project(client, slug)
    assert len(p["script"]["scenes"]) == 5 and p["script"]["scenes"][2]["seconds"] == 3.0
    assert [pl.audio_files(P, k)["mp3"].read_bytes() for k in (0, 1, 3, 4)] == clips   # nothing to narrate again
    assert not pl.audio_files(P, 2)["mp3"].exists() and p["voice_todo"] == []
    m = pl.load_json(P / "assets.json")
    assert m[2] is None and m[3]["id"] == visual_2   # the silent scene's visual is fetched next
