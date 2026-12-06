"""Cartoons & animation (TASK-076): a visual source of its own for children's videos and simple, playful
explanations. Pixabay's animated clips, illustrations and vector drawings, and Openverse's illustrations; searched only
when a scene asks for it. HTTP is faked with the providers' real response shapes."""
from __future__ import annotations

import inspect
import sys

import pytest
import requests

import pipeline as pl
from helpers import H, new_project, project


class Resp:
    def __init__(self, data, status=200):
        self.data, self.status_code = data, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        return self.data


def clip(i, w=1920):
    return {"id": i, "duration": 8 + i, "user": f"animator{i}", "videos": {
        "large": {"url": f"https://cdn.pixabay.com/a{i}_{w}.mp4", "width": w, "height": w * 9 // 16,
                  "thumbnail": f"https://cdn.pixabay.com/a{i}.jpg"},
        "tiny": {"url": f"https://cdn.pixabay.com/a{i}_640.mp4", "width": 640, "height": 360}}}


def drawing(i, user="ann"):
    return {"id": i, "user": user, "type": "illustration", "largeImageURL": f"https://pixabay.com/get/d{i}_1280.png",
            "webformatURL": f"https://pixabay.com/get/d{i}_640.png", "imageWidth": 1920, "imageHeight": 1280}


@pytest.fixture()
def http(monkeypatch):
    """Pixabay and Openverse faked; each call recorded with its parameters."""
    calls = []
    routes = {}

    def get(url, params=None, headers=None, timeout=None, **kw):
        params = dict(params or {})
        calls.append((url, params))
        key = url if url in routes else (url, params.get("image_type"))
        if key not in routes:
            raise AssertionError(f"unexpected request {url} {params}")
        data = routes[key]
        return data if isinstance(data, Resp) else Resp(data)

    monkeypatch.setattr(pl.HTTP, "get", get)
    monkeypatch.setattr(pl, "PIXABAY_API_KEY", "pix-key")
    routes.update({
        "https://pixabay.com/api/videos/": {"hits": [clip(1), clip(2), clip(3, w=960)]},   # (3 is too small)
        ("https://pixabay.com/api/", "illustration"): {"hits": [drawing(10), drawing(11), drawing(12)]},
        ("https://pixabay.com/api/", "vector"): {"hits": [drawing(20, "vic"), drawing(11)]},   # (11 is both)
        "https://api.openverse.org/v1/images/": {"results": [
            {"id": "ov1", "title": "Smiling sun", "url": "https://ov/sun.png", "thumbnail": "https://ov/sun_t.png",
             "license": "cc0", "creator": "Kim", "width": 2000, "height": 1200, "source": "wikimedia"},
            {"id": "ov2", "title": "Tall tree", "url": "https://ov/tree.png", "license": "by", "license_version": "4.0",
             "width": 1200, "height": 2400, "source": "flickr"},   # (portrait: left out)
            {"id": "ov3", "title": "moon", "url": "https://svgsilh.com/png/1-ff5722.png", "license": "cc0",
             "source": "svgsilh"},   # (no size: an icon, left out of drawings)
            {"id": "ov4", "title": "star", "url": "https://ov/star.svg", "filetype": "svg", "license": "cc0",
             "width": 2000, "height": 1000, "source": "wikimedia"}]}})   # (SVG: left out everywhere)
    return calls, routes


def test_pixabay_cartoons_are_animated_clips_and_drawings_interleaved(http, monkeypatch):
    calls, _ = http
    found = pl.pixabay_cartoon_candidates("happy sun")
    assert [c["id"] for c in found] == ["pixabay-video:1", "pixabay-photo:10", "pixabay-photo:20", "pixabay-video:2",
                                        "pixabay-photo:11", "pixabay-photo:12"]
    assert {c["source"] for c in found} == {"cartoon"} and {c["provider"] for c in found} == {"Pixabay"}
    first, drawn = found[0], found[1]
    assert (first["kind"], first["url"], first["credit"], first["duration"], first["preview"]) == (
        "video", "https://cdn.pixabay.com/a1_1920.mp4", "Animation by animator1 on Pixabay", 9,
        "https://cdn.pixabay.com/a1_640.mp4")
    assert (drawn["kind"], drawn["url"], drawn["credit"], drawn["thumb"]) == (
        "image", "https://pixabay.com/get/d10_1280.png", "Illustration by ann on Pixabay", "https://pixabay.com/get/d10_640.png")
    videos = next(p for u, p in calls if u.endswith("/videos/"))
    assert (videos["video_type"], videos["safesearch"], videos["min_width"], videos["q"], videos["key"]) == (
        "animation", "true", 1280, "happy sun", "pix-key")
    images = [p for u, p in calls if u == "https://pixabay.com/api/"]
    assert [p["image_type"] for p in images] == ["illustration", "vector"]
    assert all(p["safesearch"] == "true" and p["orientation"] == "horizontal" for p in images)
    # Page 2 past the last result is empty, and without a key nothing is asked
    _, routes = http
    routes["https://pixabay.com/api/videos/"] = Resp({}, 400)
    routes[("https://pixabay.com/api/", "illustration")] = Resp({}, 400)
    routes[("https://pixabay.com/api/", "vector")] = Resp({}, 400)
    assert pl.pixabay_cartoon_candidates("happy sun", page=2) == []
    monkeypatch.setattr(pl, "PIXABAY_API_KEY", "")
    n = len(calls)
    assert pl.pixabay_cartoon_candidates("happy sun") == [] and len(calls) == n


def test_openverse_illustrations_are_its_illustration_category(http):
    calls, _ = http
    found = pl.openverse_illustration_candidates("smiling sun")
    assert [(c["id"], c["source"], c["license"]) for c in found] == [("openverse:ov1", "cartoon", "CC0")]
    assert calls[-1][1]["category"] == "illustration" and calls[-1][1]["mature"] == "false"
    archive = pl.openverse_candidates("smiling sun")   # (the archive search keeps a picture of unknown size)
    assert "category" not in calls[-1][1] and [c["id"] for c in archive] == ["openverse:ov1", "openverse:ov3"]
    assert {c["source"] for c in archive} == {"archive"}


def test_the_cartoon_source_searches_pixabay_and_openverse_and_says_so(http, client):
    assert [n for n, _ in pl.providers_for("cartoon")] == ["Pixabay", "Openverse"]
    results, errors = pl.search_candidates("cartoon", "happy sun")
    assert [c["id"] for c in results][:4] == ["pixabay-video:1", "openverse:ov1", "pixabay-photo:10", "pixabay-photo:20"]
    assert errors == []
    st = client.get("/api/status").get_json()
    kinds = {p["id"]: p["kinds"] for p in st["providers"]}
    assert "cartoons & animation" in kinds["pixabay"] and "cartoons & animation" in kinds["openverse"]
    # The automatic search takes the first unused result
    assert pl.cartoon_search("happy sun", {"pixabay-video:1"}, 5)["id"] == "pixabay-photo:10"


def test_a_cartoon_scene_keeps_its_look_and_other_scenes_never_fall_back_to_it(monkeypatch):
    asked = []

    def searcher(name):
        return lambda q, used, m: asked.append((name, q)) or None

    monkeypatch.setattr(pl, "SEARCHERS", {s: searcher(s) for s in ("nasa", "stock_video", "stock_photo", "archive", "cartoon")})
    monkeypatch.setattr(pl, "AUTO_PICK", "off")
    with pytest.raises(RuntimeError):
        pl.find_visual({"visual": {"source": "cartoon", "query": "happy cartoon sun"}}, set(), 0)
    assert asked[:3] == [("cartoon", "happy cartoon sun"), ("cartoon", "happy cartoon"), ("nasa", "happy cartoon sun")]
    assert [a for a in asked if a[0] == "cartoon"] == asked[:2]
    asked.clear()
    with pytest.raises(RuntimeError):
        pl.find_visual({"visual": {"source": "stock_video", "query": "ocean waves crashing"}}, set(), 0)
    assert asked[:2] == [("stock_video", "ocean waves crashing"), ("nasa", "ocean waves crashing")]
    assert "cartoon" not in {a[0] for a in asked}


def test_a_drawing_cut_out_on_transparency_is_laid_on_white(tmp_path, monkeypatch):
    from PIL import Image

    def transparent(url, dest):
        img = Image.new("RGBA", (400, 300), (0, 0, 0, 0))
        img.paste((200, 30, 30, 255), (100, 100, 300, 200))
        img.save(dest, "PNG")

    monkeypatch.setattr(pl, "download", transparent)
    manifest = []
    pl.store_asset(tmp_path, manifest, 0, {"kind": "image", "url": "https://x/sun.png", "id": "pixabay-photo:1",
                                          "credit": "", "source": "cartoon"}, download_from="https://x/sun.png")
    with Image.open(tmp_path / "assets" / "scene_00.png") as img:
        assert img.mode == "RGB" and img.getpixel((5, 5)) == (255, 255, 255) and img.getpixel((200, 150)) == (200, 30, 30)
    pl.store_asset(tmp_path, manifest, 1, {"kind": "image", "url": "https://x/logo.png", "id": "openverse:2",
                                          "credit": "", "source": "archive"}, download_from="https://x/logo.png")
    with Image.open(tmp_path / "assets" / "scene_01.png") as img:
        assert img.mode == "RGBA"   # (only drawings: other sources are left as they came)


def test_scripts_plans_and_the_assistant_know_the_cartoon_source(client, fakes, monkeypatch):
    assert "cartoon" in pl.Visual.model_json_schema()["properties"]["source"]["enum"]
    assert "cartoon" in pl.ScenePlan.model_json_schema()["properties"]["source"]["enum"]
    guide = '"cartoon": cartoons, animated clips and drawn illustrations'   # (the write, plan and auto-plan prompts)
    assert inspect.getsource(sys.modules["videogen.writer"]).count(guide) == 2
    assert inspect.getsource(sys.modules["videogen.auto"]).count(guide) == 1
    assert pl._visual_hint("cartoon: a smiling sun") == {"source": "cartoon", "query": "a smiling sun"}
    assert pl._visual_hint("Animation: bouncing ball") == {"source": "cartoon", "query": "bouncing ball"}
    defs = {d["name"]: d for d in pl.assist_definitions()}
    assert "cartoon" in defs["search_visuals"]["input_schema"]["properties"]["source"]["enum"]
    assert "cartoon" in defs["set_visual"]["input_schema"]["properties"]["source"]["enum"]
    # A scene can be set to it on the Script tab, and the picker searches it
    slug, P = new_project(client, "Why do we dream")
    script = project(client, slug)["script"]
    script["scenes"][0]["visual"] = {"source": "cartoon", "query": "sleeping cartoon cat"}
    r = client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script})
    assert r.status_code == 200, r.get_json()
    assert project(client, slug)["script"]["scenes"][0]["visual"]["source"] == "cartoon"
    asked = []

    def search(source, query, page):
        asked.append((source, query))
        return [{"id": "pixabay-video:5", "kind": "video", "url": "https://cdn/x.mp4", "provider": "Pixabay",
                 "source": "cartoon", "credit": "Animation by a on Pixabay", "duration": 9}], []

    monkeypatch.setattr(pl, "search_candidates", search)
    r = client.get(f"/api/projects/{slug}/scenes/0/candidates").get_json()
    assert asked == [("cartoon", "sleeping cartoon cat")] and r["source"] == "cartoon"
    assert r["results"][0]["id"] == "pixabay-video:5" and "providers" in r
