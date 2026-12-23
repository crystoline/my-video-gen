"""Claude writes the prompts for AI-generated images: one per scene, plus one look for the whole video."""
from __future__ import annotations

import pipeline as pl
from helpers import H, new_project, png_bytes, project, run_job


def scene(narration, source="ai", query="words"):
    return {"narration": narration, "visual": {"source": source, "query": query}}


def test_claude_writes_prompts_for_the_scenes_asked_and_one_style(monkeypatch):
    seen = {}

    def fake(model, system, prompt, schema, max_tokens=16000, task=""):
        seen.update(system=system, prompt=prompt, task=task)
        return schema(style="Photorealistic 35 mm documentary photograph, muted colours.", prompts=[
            {"scene": 2, "prompt": "  A wide shot of   lava meeting the sea at dusk. "},
            {"scene": 3, "prompt": "Not asked for"}, {"scene": 9, "prompt": "Out of range"}])

    monkeypatch.setattr(pl, "claude_json", fake)
    script = {"title": "Lava", "scenes": [scene("One.", "nasa", "a"), scene("Lava meets the sea.", query="lava ocean"),
                                          scene("Three.")]}
    assert pl.write_image_prompts(script, [1], {"visuals": "Prefer night scenes"}) == 1
    assert script["scenes"][1]["visual"]["prompt"] == "A wide shot of lava meeting the sea at dusk."
    assert "prompt" not in script["scenes"][2]["visual"] and "prompt" not in script["scenes"][0]["visual"]
    assert script["image_style"] == "Photorealistic 35 mm documentary photograph, muted colours."
    assert seen["task"] == "prompts" and seen["prompt"].endswith("for each of these scenes: 2.")
    assert "2. Lava meets the sea. (search words: lava ocean)" in seen["prompt"] and "Prefer night scenes" in seen["prompt"]
    assert "Choose the style" in seen["prompt"] and "identifiable person" in seen["system"]
    # A video that already has a style keeps it, so its images go on looking alike
    script["image_style"] = "Kept style."
    assert pl.write_image_prompts(script, [2]) == 1
    assert script["image_style"] == "Kept style." and "return it unchanged: Kept style." in seen["prompt"]
    assert script["scenes"][2]["visual"]["prompt"] == "Not asked for"


def test_the_image_prompt_is_the_written_description_then_the_style():
    s = scene("Lava meets the sea.", query="lava ocean")
    assert pl.ai_prompt(s) == "lava ocean. Photorealistic, cinematic documentary style, natural lighting. No text, no watermark."
    s["visual"]["prompt"] = "A wide shot of lava meeting the sea at dusk."
    assert pl.ai_prompt(s, "Muted 35 mm photograph.") == \
        "A wide shot of lava meeting the sea at dusk. Muted 35 mm photograph. No text, no watermark."


def test_without_claude_the_search_words_make_the_picture(tmp_path, monkeypatch):
    calls = []

    def broken(*a, **kw):
        calls.append(a)
        raise RuntimeError("Claude is overloaded")

    monkeypatch.setattr(pl, "write_image_prompts", broken)
    script = {"title": "t", "scenes": [scene("Lava."), scene("Stock.", "stock_photo")]}
    assert pl.ensure_ai_prompts(tmp_path, script, [0, 1]) == 0 and len(calls) == 1 and calls[0][1] == [0]
    assert "prompt" not in script["scenes"][0]["visual"]
    monkeypatch.setattr(pl, "CLAUDE_IMAGE_PROMPTS", False)   # switched off in Settings: Claude is not asked
    assert pl.ensure_ai_prompts(tmp_path, script, [0]) == 0 and len(calls) == 1


def test_fetching_visuals_has_claude_write_the_missing_prompts_in_one_call(client, fakes, monkeypatch):
    monkeypatch.setattr(pl, "FAL_KEY", "fal-secret")
    monkeypatch.setattr(pl, "AI_VISUALS", "images")
    made = []

    def generate(project, prompt, kind="image", count=1, source=None, size=None):   # (size: the video's, TASK-146)
        made.append(prompt)
        folder = project / "ai"
        folder.mkdir(exist_ok=True)
        f = folder / f"g{len(made)}.png"
        f.write_bytes(png_bytes())
        item = {"id": f"ai:g{len(made)}", "kind": "image", "file": f.name, "thumb": f.name, "prompt": prompt,
                "source": "ai", "provider": "AI (fal.ai)", "credit": "AI image"}
        pl.save_json(folder / "index.json", pl.ai_items(project) + [item])
        return [item]

    monkeypatch.setattr(pl, "generate_ai_visual", generate)
    slug, P = new_project(client)
    script = project(client, slug)["script"]
    for k in (1, 3):
        script["scenes"][k]["visual"] = {"source": "ai", "query": f"ai words {k}"}
    assert client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script}).status_code == 200
    e = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "visuals"}).get_json()
    assert [(i["service"], i["what"]) for i in e["items"]][:2] == [
        ("Claude", "write the image prompts for 2 scenes"), ("fal.ai", "2 AI images for scenes set to AI-generated")]

    run_job(client, slug, action="visuals")
    assert fakes.prompt_calls == [[1, 3]]   # one call for both scenes
    style = "Fake style: photorealistic, 35 mm, muted colours."
    assert made == [f"Written prompt for scene 2. {style} No text, no watermark.",
                    f"Written prompt for scene 4. {style} No text, no watermark."]
    saved = project(client, slug)["script"]
    assert saved["scenes"][1]["visual"]["prompt"] == "Written prompt for scene 2" and saved["image_style"] == style
    e = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "find_visual", "scene": 1}).get_json()
    assert [i["service"] for i in e["items"]] == ["fal.ai"], "a written prompt is not paid for again"

    # A page loaded before the prompts were written keeps them when it saves; it can still clear one
    r = client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script})
    kept = r.get_json()["script"]
    assert kept["scenes"][3]["visual"]["prompt"] == "Written prompt for scene 4" and kept["image_style"] == style
    script["scenes"][1]["visual"]["prompt"] = ""
    kept = client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script}).get_json()["script"]
    assert "prompt" not in kept["scenes"][1]["visual"] and kept["scenes"][3]["visual"]["prompt"]
    # Moving scenes moves their prompts with them
    s = kept["scenes"]
    moved = client.put(f"/api/projects/{slug}/script", headers=H, json={
        "script": dict(kept, scenes=[s[3], s[1], s[2], s[0]]), "origin": [3, 1, 2, 0]}).get_json()["script"]
    assert moved["scenes"][0]["visual"]["prompt"] == "Written prompt for scene 4"

    # "Next result" on an AI scene without a prompt has Claude write that one first
    run_job(client, slug, action="find_visual", scene=1)
    assert fakes.prompt_calls[-1] == [1] and made[-1].startswith("Written prompt for scene 2.")


def test_claude_can_rewrite_one_scenes_prompt_from_the_picker(client, fakes, monkeypatch):
    monkeypatch.setattr(pl, "FAL_KEY", "fal-secret")
    monkeypatch.setattr(pl, "AI_VISUALS", "images")
    slug, P = new_project(client)
    e = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "write_prompt", "scene": 0}).get_json()
    assert [(i["service"], i["what"]) for i in e["items"]] == [("Claude", "write the image prompt for scene 1")]
    r = client.get(f"/api/projects/{slug}/scenes/0/candidates?source=ai").get_json()
    assert not r["ai_prompt_written"] and r["ai_prompt"].startswith("query 0. Photorealistic")
    run_job(client, slug, action="write_prompt", scene=0)
    assert fakes.prompt_calls == [[0]]
    r = client.get(f"/api/projects/{slug}/scenes/0/candidates?source=ai").get_json()
    assert r["ai_prompt_written"] and r["ai_prompt"].startswith("Written prompt for scene 1. Fake style")
    # The setting can be switched off in Settings
    assert client.put("/api/settings", headers=H, json={"CLAUDE_IMAGE_PROMPTS": False}).status_code == 200
    assert pl.CLAUDE_IMAGE_PROMPTS is False
