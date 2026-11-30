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
        return schema(scenes=[
            {"scene": 0, "transition": "fadeblack", "motion": "Slow push-in on the island."},   # nothing comes before it
            {"scene": 1, "transition": "zoomin", "motion": "  Bold push-in   on the eruption as ash billows. "},
            {"scene": 2, "transition": "cut", "motion": "Pan across the lava."},                 # has its own of both
            {"scene": 3, "transition": "default", "motion": "Still camera; steam drifts."},
            {"scene": 4, "transition": "fade", "motion": "Slow pull-back."},                     # the default anyway
            {"scene": 9, "transition": "cut", "motion": "Out of range."}])

    monkeypatch.setattr(pl, "claude_json", fake)
    script = {"title": "Lava", "scenes": [
        scene("An island rises."), scene("Then it erupted.", "eruption"),
        scene("Lava flows.", transition="hblur", visual={"source": "nasa", "query": "lava", "motion": "Mine."}),
        {"narration": "", "seconds": 3, "visual": {"source": "ai", "query": "steam", "prompt": "Steam over black rock"}},
        scene("It cools.")]}
    assert pl.suggest_direction(script) == {"transitions": 1, "motions": 4}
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
    assert [(i["service"], i["what"]) for i in est["items"]] == [("Claude", "suggest transitions and picture motion")]
    run_job(client, slug, action="direction")
    assert fakes.direction_calls == [4, 4]
    rewrite = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "rewrite"}).get_json()
    assert "suggest transitions and picture motion" in [i["what"] for i in rewrite["items"]]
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
