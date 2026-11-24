"""Each visual keeps where it came from, its licence and how it was chosen, and fetching keeps your own choices."""
from __future__ import annotations

import io

import pipeline as pl
from helpers import H, new_project, png_bytes, project, run_job

RESULT = {"kind": "video", "url": "https://example.org/v.mp4", "id": "pexels:1", "credit": "Video by A on Pexels",
          "provider": "Pexels"}


def test_the_planned_search_is_automatic_and_anything_else_a_fallback(monkeypatch):
    planned = {"result": None}
    monkeypatch.setattr(pl, "SEARCHERS", {
        "stock_video": lambda q, used, m: dict(planned["result"]) if planned["result"] else None,
        "nasa": lambda q, used, m: dict(RESULT, id="nasa:1", provider="NASA") if q == "earth from space" else None})
    monkeypatch.setattr(pl, "AUTO_PICK", "off")
    scene = {"narration": "Waves.", "visual": {"source": "stock_video", "query": "ocean waves crashing"}}
    fallback = pl.find_visual(scene, set(), 0)
    assert (fallback["chosen"], fallback["source"], fallback["query"]) == ("fallback", "nasa", "earth from space")
    planned["result"] = RESULT
    found = pl.find_visual(scene, set(), 0)
    assert (found["chosen"], found["query"]) == ("auto", "ocean waves crashing")

    monkeypatch.setattr(pl, "AUTO_PICK", "auto")
    monkeypatch.setattr(pl, "claude_pick", lambda scene, used, m: dict(RESULT, id="pexels:2"))
    assert pl.find_visual(scene, set(), 0)["chosen"] == "claude"


def test_stored_visuals_name_provider_licence_and_who_chose_them(client, fakes):
    slug, P = new_project(client)
    run_job(client, slug, action="visuals")
    a = project(client, slug)["scene_info"][0]["asset"]
    assert (a["provider"], a["chosen"]) == ("NASA", "auto") and a["license"].startswith("NASA media guidelines")

    pl.use_visual(P, 1, {"kind": "image", "url": "https://example.org/c.png", "id": "commons:9", "credit": "By B",
                         "provider": "Wikimedia Commons", "license": "CC BY 4.0", "source": "archive"})
    r = client.post(f"/api/projects/{slug}/scenes/2/visual", headers=H, content_type="multipart/form-data",
                    data={"file": (io.BytesIO(png_bytes()), "mine.png"), "credit": "My photo"})
    assert r.status_code == 200, r.get_json()
    info = project(client, slug)["scene_info"]
    assert (info[1]["asset"]["chosen"], info[1]["asset"]["license"]) == ("you", "CC BY 4.0")
    assert (info[2]["asset"]["chosen"], info[2]["asset"]["provider"]) == ("upload", "Your file")

    (P / "assets" / "scene_03.png").unlink()   # scene 4 needs a visual again
    before = fakes.visuals
    run_job(client, slug, action="visuals")
    info = project(client, slug)["scene_info"]
    assert fakes.visuals == before + 1, "only the missing visual was fetched"
    assert [i["asset"]["chosen"] for i in info] == ["auto", "you", "upload", "auto"], "your choices were kept"


def test_visuals_saved_before_this_was_recorded_show_as_not_recorded(client, fakes):
    slug, P = new_project(client)
    run_job(client, slug, action="visuals")
    manifest = pl.load_json(P / "assets.json")
    for a in manifest:
        a.pop("chosen"), a.pop("provider"), a.pop("license", None)
    pl.save_json(P / "assets.json", manifest)
    a = project(client, slug)["scene_info"][0]["asset"]
    assert (a["chosen"], a["provider"], a["license"]) == (None, None, None)
