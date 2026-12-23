"""Pictures asked for at the size the video needs (docs/HIDEF_PLAN.md, TASK-146): what each source is asked at each
Output size, an AI picture's request and price with each model, and a visual smaller than the video said where it
is picked. Every service is a stand-in that answers in the service's own shapes: nothing is asked for real, and
nothing is paid."""
from __future__ import annotations

import os

import pytest
import requests

import pipeline as pl
import webui as wu
from helpers import H, new_project, png_bytes, project, run_job

SIZES = {"1080p": (1920, 1080), "1440p": (2560, 1440), "4k": (3840, 2160)}
FROM = "utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content"
FLUX2, SEEDREAM, NANO, FLUX1 = ("fal-ai/flux-2-pro", "fal-ai/bytedance/seedream/v4.5/text-to-image",
                                "fal-ai/nano-banana-pro", "fal-ai/flux/dev")


def settings(**values) -> None:
    """Settings as the app reads them from its environment (undone after each test by conftest)."""
    os.environ.update({k: str(v) for k, v in values.items()})
    pl.configure()


class Resp:
    def __init__(self, data=None, status=200, text="", headers=None):
        self.data, self.status_code, self.text, self.headers = data, status, text, headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        return self.data


@pytest.fixture()
def http(monkeypatch):
    """The app's HTTP session answering from `routes` (an address's start: what it answers, or a function of the
    request's parameters), with every request kept."""
    calls = []

    def install(routes):
        def get(url, params=None, headers=None, timeout=None, **kw):
            calls.append((url, dict(params or {})))
            for prefix, data in routes.items():
                if url.startswith(prefix):
                    return Resp(data(dict(params or {})) if callable(data) else data)
            raise AssertionError(f"unexpected URL {url}")
        monkeypatch.setattr(pl.HTTP, "get", get)
        return calls
    return install


def commons(files: dict):
    """Wikimedia Commons' answer for these files (name: width and height), as it answered on 2026-12-23: for the
    width asked, a copy of the next width its file server makes (500, 960, 1280, 1920, 3840), or the file itself
    where it is not wider than that copy would be."""
    def answer(params):
        pages = []
        for n, (name, (w, h)) in enumerate(files.items(), 1):
            own = f"https://upload.wikimedia.org/wikipedia/commons/a/ab/{name}"
            made = next(s for s in (500, 960, 1280, 1920, 3840, 10 ** 6) if s >= params["iiurlwidth"])
            copy = f"https://thumb.wikimedia.org/wikipedia/commons/thumb/a/ab/{name}/{made}px-{name}?{FROM}=thumbnail"
            pages.append({"pageid": n, "title": f"File:{name}", "index": n, "imageinfo": [{
                "url": f"{own}?{FROM}=original", "width": w, "height": h, "mime": "image/jpeg",
                "thumburl": copy if made < w else f"{own}?{FROM}=thumbnail_unscaled",
                "descriptionurl": f"https://commons.wikimedia.org/wiki/File:{name}",
                "extmetadata": {"LicenseShortName": {"value": "CC0"}, "ObjectName": {"value": name[:-4]}}}]})
        return {"query": {"pages": pages}}
    return answer


def test_a_picture_is_asked_for_as_wide_as_the_video(http, monkeypatch):
    """The three sources that asked for 1920 pixels whatever the video (Wikimedia Commons, the Smithsonian and
    Unsplash) ask for the video's width, and each result says how wide the file it brings is."""
    museum = {"id": "m1", "type": "Images", "usage": {"access": "CC0"}, "width": 2880, "height": 2290,
              "content": "https://ids.si.edu/ids/deliveryService?id=NMAH-1",
              "thumbnail": "https://ids.si.edu/ids/deliveryService?id=NMAH-1&max=150"}
    calls = http({
        "https://commons.wikimedia.org/w/api.php": commons({"Pleiades.jpg": (4877, 3515), "Helens.jpg": (2912, 1968)}),
        "https://api.si.edu/openaccess/api/v1.0/search": {"response": {"rows": [{"title": "Pioneer", "content": {
            "descriptiveNonRepeating": {"data_source": "NMAH", "online_media": {"media": [museum]}}}}]}},
        "https://api.unsplash.com/search/photos": {"results": [{
            "id": "u1", "width": 6000, "height": 4000, "urls": {"raw": "https://images.unsplash.com/photo-1?ixid=x"},
            "user": {"name": "Ana"}, "links": {}}, {
            "id": "u2", "width": 2400, "height": 1600, "urls": {"raw": "https://images.unsplash.com/photo-2"},
            "user": {"name": "Ben"}, "links": {}}]},
        "https://api.openverse.org/v1/images/": {"results": [{
            "id": "o1", "title": "Raikoke", "url": "https://live.staticflickr.com/x_b.jpg", "creator": "NASA",
            "license": "by", "license_version": "2.0", "width": 1600, "height": 1000, "source": "flickr"}]}})
    preview = "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/{0}/500px-{0}"
    expected = {   # the video's size: what Commons is asked and brings (the large file, the smaller one), and the rest
        "1080p": (1920, ("/1920px-Pleiades.jpg", 1920), ("/1920px-Helens.jpg", 1920), "&max=1920", 1920, "w=1920"),
        "1440p": (2560, ("/3840px-Pleiades.jpg", 3840), ("/ab/Helens.jpg", 2912), "&max=2560", 2560, "w=2560"),
        "4k": (3840, ("/3840px-Pleiades.jpg", 3840), ("/ab/Helens.jpg", 2912), "&max=3840", 2880, "w=3840")}
    for size, (asked, large, small, museum_asks, museum_wide, unsplash_asks) in expected.items():
        settings(OUTPUT_SIZE=size, SMITHSONIAN_API_KEY="si-key", UNSPLASH_ACCESS_KEY="un-key")
        assert pl.picture_width() == asked == SIZES[size][0]
        found = pl.commons_image_candidates("stars")
        assert calls[-1][1]["iiurlwidth"] == asked, size
        assert [(c["url"].split("?")[0].endswith(end), c["wide"]) for c, (end, _) in zip(found, (large, small))] == \
            [(True, large[1]), (True, small[1])], (size, [(c["url"], c["wide"]) for c in found])
        # (the preview is the same small copy at every size: one of the widths Wikimedia's file server makes)
        assert [c["thumb"] for c in found] == [preview.format("Pleiades.jpg"), preview.format("Helens.jpg")]
        [m] = pl.smithsonian_candidates("locomotive")
        assert m["url"].endswith(museum_asks) and m["wide"] == museum_wide and m["thumb"].endswith("&max=640"), size
        first, second = pl.unsplash_candidates("forest")
        assert first["url"] == f"https://images.unsplash.com/photo-1?ixid=x&{unsplash_asks}&fm=jpg&q=85", size
        assert second["url"] == f"https://images.unsplash.com/photo-2?{unsplash_asks}&fm=jpg&q=85"
        assert (first["wide"], second["wide"]) == (asked, min(2400, asked)), size
        [o] = pl.openverse_candidates("volcano")   # (it has the one file: what it says is its own width)
        assert o["url"] == "https://live.staticflickr.com/x_b.jpg" and o["wide"] == 1600
    # A Commons file's poster, for a clip, is asked small, and the clip says its own width
    assert pl._commons_preview("https://example.org/other/Name.jpg") is None


def test_a_clip_is_fetched_as_the_file_as_wide_as_the_video(http):
    """Of a clip's files the one at least as wide as the video is taken, the narrowest such; where none is, the
    widest there is, and the result says how wide that is."""
    f = lambda w: {"width": w, "height": w * 9 // 16, "url": f"https://x/{w}.mp4"}   # noqa: E731
    cases = {"1080p": (1920, 2560, 1280), "1440p": (3840, 2560, 1280), "4k": (3840, 2560, 1280)}
    for size, (of_all, without_4k, small_only) in cases.items():
        settings(OUTPUT_SIZE=size, PIXABAY_API_KEY="pix-key", PEXELS_API_KEY="pex-key")
        assert pl.file_for_video([f(3840), f(1920), f(1280)])["width"] == of_all, size
        assert pl.file_for_video([f(1280), f(2560)])["width"] == without_4k, size
        assert pl.file_for_video([f(1280)])["width"] == small_only, size
    files = lambda *widths: {name: {"url": f"https://cdn.pixabay.com/v_{w}.mp4" if w else "", "width": w,   # noqa: E731
                                    "height": w * 9 // 16, "size": w, "thumbnail": f"https://cdn.pixabay.com/v_{w}.jpg"}
                             for name, w in zip(("large", "medium", "small", "tiny"), widths)}
    http({"https://pixabay.com/api/videos/": {"hits": [
        {"id": 1, "duration": 12, "user": "ann", "videos": files(3840, 1920, 1280, 960)},
        # (Pixabay's largest may come empty: an address of nothing and a size of zero)
        {"id": 2, "duration": 12, "user": "bob", "videos": files(0, 1920, 1280, 960)}]},
        "https://api.pexels.com/videos/search": {"videos": [{
            "id": 9, "duration": 12, "user": {"name": "Pat"}, "image": "https://images.pexels.com/9.jpg",
            "video_files": [{"file_type": "video/mp4", "width": w, "height": w * 9 // 16, "link": f"https://pexels/9_{w}.mp4"}
                            for w in (640, 1920, 2560, 3840)]}]},
        "https://api.pexels.com/v1/search": {"photos": [{
            "id": 5, "width": 5000, "height": 3000, "photographer": "Kim",
            "src": {"original": "https://images.pexels.com/5.jpeg", "medium": "https://images.pexels.com/5m.jpeg"}}]}})
    for size, pixabay, pexels in (("1080p", [1920, 1920], 1920), ("1440p", [3840, 1920], 2560), ("4k", [3840, 1920], 3840)):
        settings(OUTPUT_SIZE=size, PIXABAY_API_KEY="pix-key", PEXELS_API_KEY="pex-key")
        clips = pl.pixabay_video_candidates("waves")
        assert [(c["wide"], c["width"]) for c in clips] == [(w, w) for w in pixabay], size
        assert [c["url"] for c in clips] == [f"https://cdn.pixabay.com/v_{w}.mp4" for w in pixabay]
        assert all(c["preview"] == "https://cdn.pixabay.com/v_960.mp4" for c in clips)   # (the preview stays small)
        [clip] = pl.pexels_video_candidates("waves")
        assert clip["url"] == f"https://pexels/9_{pexels}.mp4" and clip["wide"] == pexels, size
        assert clip["preview"] == "https://pexels/9_640.mp4"
        [photo] = pl.pexels_photo_candidates("waves")   # (Pexels gives the original, whatever the video)
        assert photo["url"] == "https://images.pexels.com/5.jpeg" and photo["wide"] == 5000


def test_pixabays_pictures_say_how_wide_the_file_they_bring_is(http):
    """A standard Pixabay key is given pictures of at most 1280 pixels: each says so, at every size of video. A key
    with full access is also given a 1920-pixel copy and the original, and the one the video needs is taken."""
    hit = lambda i, w, h, **more: dict({   # noqa: E731
        "id": i, "user": "ann", "imageWidth": w, "imageHeight": h, "webformatURL": f"https://pixabay.com/get/{i}_640.jpg",
        "largeImageURL": f"https://pixabay.com/get/{i}_1280.jpg"}, **more)
    full = lambda i: {"fullHDURL": f"https://pixabay.com/get/{i}_1920.jpg",   # noqa: E731
                      "imageURL": f"https://pixabay.com/get/{i}_orig.jpg"}
    standard = {"hits": [hit(1, 4000, 3000), hit(2, 3000, 4000), hit(3, 1100, 800)]}
    approved = {"hits": [hit(1, 4000, 3000, **full(1)), hit(4, 2000, 1500, **full(4))]}
    for size in SIZES:
        settings(OUTPUT_SIZE=size, PIXABAY_API_KEY="pix-key")
        http({"https://pixabay.com/api/": standard})
        found = pl.pixabay_photo_candidates("lava")
        assert [c["url"][-9:] for c in found] == ["_1280.jpg"] * 3
        # (a copy's longer side is 1280 at the most: an upright picture is narrower still, a small one is itself)
        assert [c["wide"] for c in found] == [1280, 960, 1100], size
        assert [(c["width"], c["height"]) for c in found] == [(4000, 3000), (3000, 4000), (1100, 800)]
        http({"https://pixabay.com/api/": approved})
        large, small = pl.pixabay_photo_candidates("lava")
        want = {"1080p": ("1_1920.jpg", 1920, "4_1920.jpg", 1920), "1440p": ("1_orig.jpg", 4000, "4_orig.jpg", 2000),
                "4k": ("1_orig.jpg", 4000, "4_orig.jpg", 2000)}[size]
        assert (large["url"][-10:], large["wide"], small["url"][-10:], small["wide"]) == want, size
        # Drawings come the same way
        http({"https://pixabay.com/api/videos/": {"hits": []}, "https://pixabay.com/api/": standard,
              "https://api.openverse.org/v1/images/": {"results": []}})
        drawings = [c for c in pl.pixabay_cartoon_candidates("lava") if c["kind"] == "image"]
        assert drawings and all(c["url"].endswith("_1280.jpg") and c["wide"] <= 1280 for c in drawings), size


def test_a_nasa_picture_is_its_original_for_a_video_wider_than_its_large_copy(http, monkeypatch):
    """NASA keeps a copy of 1920 pixels and the original, nothing between. A 1080p video takes the copy, as ever;
    a larger one takes the original where that is a JPEG or PNG of a size worth fetching, asked first."""
    base = "https://images-assets.nasa.gov/image/PIA1/PIA1"
    asked = []
    weigh = {"bytes": 3 * 1024 ** 2, "status": 200, "fails": False}

    def head(url, timeout=None, allow_redirects=False, **kw):
        asked.append(url)
        if weigh["fails"]:
            raise requests.ConnectionError("no route")
        return Resp(status=weigh["status"], headers={"Content-Length": str(weigh["bytes"])})

    monkeypatch.setattr(pl.HTTP, "head", head)
    listed = lambda *ends: http({"https://images-assets.nasa.gov/": [f"http://images-assets.nasa.gov/image/PIA1/PIA1{e}"   # noqa: E731
                                                                     for e in ends]})
    listed("~orig.jpg", "~large.jpg", "~medium.jpg", "~thumb.jpg", "/metadata.json")
    assert pl.nasa_image_url(f"{base}/collection.json") == f"{base}~large.jpg" and not asked   # (1080p: nothing asked)
    for size in ("1440p", "4k"):
        settings(OUTPUT_SIZE=size)
        asked.clear()
        weigh.update(bytes=3 * 1024 ** 2, status=200, fails=False)
        assert pl.nasa_image_url(f"{base}/collection.json") == f"{base}~orig.jpg" and asked == [f"{base}~orig.jpg"], size
        weigh["bytes"] = pl.NASA_ORIGINAL_BYTES + 1   # a whole mosaic: its 1920-pixel copy instead
        assert pl.nasa_image_url(f"{base}/collection.json") == f"{base}~large.jpg"
        weigh.update(bytes=3 * 1024 ** 2, status=404)
        assert pl.nasa_image_url(f"{base}/collection.json") == f"{base}~large.jpg"
        weigh.update(status=200, fails=True)   # its size cannot be asked: not fetched blind
        assert pl.nasa_image_url(f"{base}/collection.json") == f"{base}~large.jpg"
        weigh["fails"] = False
        listed("~orig.tif", "~large.jpg")   # an original the render cannot read
        assert pl.nasa_image_url(f"{base}/collection.json") == f"{base}~large.jpg"
        listed("~orig.png", "~thumb.jpg")
        assert pl.nasa_image_url(f"{base}/collection.json") == f"{base}~orig.png"
        listed("~orig.jpg", "~large.jpg", "~medium.jpg", "~thumb.jpg", "/metadata.json")


def test_an_ai_picture_is_asked_for_in_the_models_larger_size_at_its_price():
    """Each model's request, the size it names in words and what a picture costs, at each size of video: by
    fal.ai's own pages as read on 2026-12-23. Without a size (the Editor's own stills) everything is as it was."""
    box = lambda w, h: {"image_size": {"width": w, "height": h}}   # noqa: E731
    cases = {   # model: the price in Settings, then per size (the request's own part, in words, the price)
        FLUX2: (0.045, {"1080p": (box(1920, 1080), None, 0.045), "1440p": (box(2560, 1440), "2560×1440", 0.075),
                        "4k": (box(2560, 1440), "2560×1440", 0.075)}),   # (four megapixels are its most)
        SEEDREAM: (0.04, {"1080p": (box(2560, 1440), None, 0.04), "1440p": (box(2560, 1440), None, 0.04),
                          "4k": (box(3840, 2160), "3840×2160", 0.04)}),   # (one price for every size)
        NANO: (0.15, {"1080p": ({"resolution": "2K"}, None, 0.15), "1440p": ({"resolution": "2K"}, None, 0.15),
                      "4k": ({"resolution": "4K"}, "4K", 0.30)}),   # ("4K outputs will be charged at double")
        FLUX1: (0.025, {s: ({"image_size": "landscape_16_9"}, None, 0.025) for s in SIZES})}
    for model, (usual, by_size) in cases.items():
        before = pl.fal_image_request(model, "p", 2)
        for size, (part, words, price) in by_size.items():
            settings(OUTPUT_SIZE=size, AI_IMAGE_MODEL=model, AI_IMAGE_COST=usual)
            video = (pl.W, pl.H)
            assert video == SIZES[size]
            args, rounds = pl.fal_image_request(model, "p", 2, video)
            assert {k: args[k] for k in part} == part and args["prompt"] == "p", (model, size, args)
            assert rounds == before[1] and set(args) == set(before[0])   # (the same fields, asked as often)
            assert pl.ai_image_asked(model, video) == words, (model, size)
            assert pl.ai_image_price(video) == pytest.approx(price), (model, size)
            assert pl.ai_image_price(video, model) == pl.ai_image_price(video)
            # Without a size: the request and the price of before
            assert pl.fal_image_request(model, "p", 2) == before and pl.ai_image_price() == pytest.approx(usual)
            assert pl.ai_image_asked(model) is None
    assert pl.fal_image_request(FLUX2, "p", 2) == ({"prompt": "p", "image_size": {"width": 1920, "height": 1080}}, 2)
    # FLUX.2 by the megapixel (1024 × 1024, rounded up): $0.03 for the first, $0.015 for each more
    assert pl.ai_image_factor(FLUX2, (2560, 1440)) == pytest.approx(0.075 / 0.045)
    assert pl.ai_image_factor(FLUX2, (1920, 1080)) == 1 and pl.ai_image_factor(FLUX2) == 1


class Fal:
    """A stand-in for fal.ai's queue. Every request is kept; one that asks for a picture wider than `widest` is
    answered 422, as fal.ai answers an input a model does not take."""

    def __init__(self, monkeypatch):
        self.posts, self.widest = [], 10 ** 6
        monkeypatch.setattr(pl.requests, "post", self.post)
        monkeypatch.setattr(pl.HTTP, "get", self.get)
        monkeypatch.setattr(pl.time, "sleep", lambda s: None)
        monkeypatch.setattr(pl, "download", self.download)

    def post(self, url, headers=None, json=None, timeout=None, data=None):
        assert url.startswith("https://queue.fal.run/"), url
        self.posts.append(json)
        size = json.get("image_size")
        if isinstance(size, dict) and size["width"] > self.widest:
            return Resp({}, 422, '{"detail": [{"loc": ["body", "image_size"], "msg": "too large"}]}')
        return Resp({"request_id": "r1", "status_url": f"{url}/requests/r1/status", "response_url": f"{url}/requests/r1"})

    def get(self, url, headers=None, timeout=None, **kw):
        if url.endswith("/status"):
            return Resp({"status": "COMPLETED"})
        return Resp({"images": [{"url": "https://v3.fal.media/files/a.png"}]})

    def download(self, url, dest):
        size = (self.posts[-1].get("image_size") or {}) if self.posts else {}
        size = (size["width"], size["height"]) if isinstance(size, dict) and size else (1600, 900)
        dest.write_bytes(png_bytes(size=size) if dest.suffix == ".png" else png_bytes())


def test_a_scenes_ai_picture_is_made_as_large_as_the_video_with_the_price_said_first(client, fakes, monkeypatch):
    """With FLUX.2 and a 1440p video: the status, the estimate and the log say $0.075 a picture before it is made,
    the request asks for 2560×1440, and that is what the cost's record holds. The Editor's stills stay as they
    were. At 1080p nothing has changed."""
    fal = Fal(monkeypatch)
    slug, P = new_project(client)
    estimate = lambda **body: client.post(f"/api/projects/{slug}/estimate", json=body, headers=H).get_json()   # noqa: E731
    line = lambda job, word: next(ln for ln in job["lines"] if word in ln)   # noqa: E731
    on = dict(AI_VISUALS="images", FAL_KEY="fal-test", AI_IMAGE_MODEL=FLUX2, AI_IMAGE_COST="0.045", CLAUDE_IMAGE_PROMPTS="false")

    settings(OUTPUT_SIZE="1080p", **on)
    assert client.get("/api/status").get_json()["ai_image"] == {"price": 0.045, "size": None, "usual": 0.045,
                                                                "larger": {"price": 0.045, "size": None}}
    assert estimate(action="generate_visual", scene=0, count=2)["usd"] == 0.09
    job = run_job(client, slug, action="generate_visual", scene=0, prompt="a lava river", count=1, shot=1)
    assert fal.posts[-1] == {"prompt": "a lava river", "image_size": {"width": 1920, "height": 1080}}
    assert line(job, "Generating").endswith("Generating 1 AI image(s) with fal-ai/flux-2-pro (about $0.05)")
    assert not any("Note:" in ln for ln in job["lines"])   # (as large as the video: nothing to say)
    assert [c["usd"] for c in pl.load_costs(P)][-1] == pytest.approx(0.045)

    settings(OUTPUT_SIZE="1440p", **on)
    assert client.get("/api/status").get_json()["ai_image"] == {"price": 0.075, "size": "2560×1440", "usual": 0.045,
                                                                "larger": {"price": 0.075, "size": "2560×1440"}}
    assert estimate(action="generate_visual", scene=0, count=2)["usd"] == 0.15
    one = estimate(action="generate_visual", scene=0, count=1)
    assert one["usd"] == 0.08 and "about $0.08" in one["text"]   # (half a cent is said rounded up, never down)
    job = run_job(client, slug, action="generate_visual", scene=0, prompt="a lava river", count=1, shot=1)
    assert fal.posts[-1] == {"prompt": "a lava river", "image_size": {"width": 2560, "height": 1440}}
    assert line(job, "Generating").endswith("Generating 1 AI image(s) with fal-ai/flux-2-pro at 2560×1440 (about $0.08)")
    assert not any("Note:" in ln for ln in job["lines"])
    assert [c["usd"] for c in pl.load_costs(P)][-1] == pytest.approx(0.075)
    state = project(client, slug)
    assert state["video_size"] == [2560, 1440] and state["scene_info"][0]["asset"]["size"] == [2560, 1440]
    # The picture made while the video was 1080p is still in the picker, and says it is narrower than this video
    r = client.get(f"/api/projects/{slug}/scenes/0/candidates?source=ai").get_json()
    assert r["video_size"] == [2560, 1440] and sorted(c["wide"] for c in r["results"]) == [1920, 2560]

    # A scene set to AI-generated, fetched with the others: the same size and price, estimated first
    script = pl.load_json(P / "script.json")
    script["scenes"][1]["visual"].update(source="ai", prompt="a cold rock")
    pl.save_json(P / "script.json", script)
    e = estimate(action="find_visual", scene=1)
    assert [(i["service"], i["usd"]) for i in e["items"]] == [("fal.ai", 0.08)]
    job = run_job(client, slug, action="find_visual", scene=1)
    assert fal.posts[-1]["image_size"] == {"width": 2560, "height": 1440}
    assert [c["usd"] for c in pl.load_costs(P)][-1] == pytest.approx(0.075)
    # The Editor's own stills are asked for and priced as before
    assert estimate(action="editor_generate", kind="still", takes=2)["usd"] == 0.09

    # The model does not take a picture that large: its usual size at its usual price, and the log says so
    fal.widest = 1920
    before = len(fal.posts)
    job = run_job(client, slug, action="generate_visual", scene=0, prompt="a lava river", count=1, shot=1)
    assert [p["image_size"]["width"] for p in fal.posts[before:]] == [2560, 1920]
    assert line(job, "did not take").endswith(
        "fal-ai/flux-2-pro did not take a picture of 2560×1440; asking for its usual size instead (about $0.05)")
    assert [c["usd"] for c in pl.load_costs(P)][-1] == pytest.approx(0.045)
    # (and that picture, smaller than the video, is said where it is put into the scene)
    assert line(job, "Note:").endswith("Note: scene 1's picture is 1920×1080, smaller than the video (2560×1440): "
                                       "it is shown at 1.3 times its size and looks softer")
    assert project(client, slug)["scene_info"][0]["asset"]["size"] == [1920, 1080]
    # A refusal at the usual size is an error as before
    fal.widest = 0
    job = run_job(client, slug, "failed", action="generate_visual", scene=0, prompt="a lava river", count=1)
    assert "422" in job["error"]


def test_ai_pictures_stay_at_the_models_usual_size_and_price_where_the_creator_keeps_them_so(client, fakes, monkeypatch):
    """Settings → AI visuals, AI_IMAGE_SIZE (TASK-150). "video", the default, asks for a scene's AI picture as large
    as the video. "usual" keeps the model's usual size and the price in Settings whatever the Output size: the
    status, the estimates, the request, the log and the cost kept are a 1080p video's, the status still says what
    a picture as large as the video would be, and the picture is said to be smaller than the video."""
    fal = Fal(monkeypatch)
    slug, P = new_project(client)
    estimate = lambda **body: client.post(f"/api/projects/{slug}/estimate", json=body, headers=H).get_json()   # noqa: E731
    line = lambda job, word: next(ln for ln in job["lines"] if word in ln)   # noqa: E731
    status = lambda: client.get("/api/status").get_json()   # noqa: E731
    on = dict(OUTPUT_SIZE="1440p", AI_VISUALS="images", FAL_KEY="fal-test", AI_IMAGE_MODEL=FLUX2, AI_IMAGE_COST="0.045",
              CLAUDE_IMAGE_PROMPTS="false")
    larger = {"price": 0.075, "size": "2560×1440"}

    settings(**on)   # (nothing said: as large as the video)
    assert pl.AI_IMAGE_SIZE == "video" and pl.ai_scene_size() == (2560, 1440) and pl.AI_IMAGE_SIZES == ("video", "usual")
    assert status()["settings"]["AI_IMAGE_SIZE"] == "video"
    assert status()["ai_image"] == {"price": 0.075, "size": "2560×1440", "usual": 0.045, "larger": larger}

    # Chosen and saved on the Settings page, with the page's other settings as it loaded them
    r = client.put("/api/settings", json=dict(status()["settings"], AI_IMAGE_SIZE="usual"), headers=H)
    assert r.status_code == 200, r.get_json()
    assert pl.AI_IMAGE_SIZE == "usual" and pl.ai_scene_size() is None and (pl.W, pl.H) == (2560, 1440)
    assert r.get_json()["settings"]["AI_IMAGE_SIZE"] == "usual"
    assert r.get_json()["ai_image"] == {"price": 0.045, "size": None, "usual": 0.045, "larger": larger}
    assert "AI_IMAGE_SIZE=usual" in wu.ENV_PATH.read_text(encoding="utf-8")
    assert not [p for p in pl.settings_problems() if "AI_IMAGE_SIZE" in p]

    # The picker's Generate: the usual request at the usual price, estimated first
    assert estimate(action="generate_visual", scene=0, count=2)["usd"] == 0.09
    job = run_job(client, slug, action="generate_visual", scene=0, prompt="a lava river", count=1, shot=1)
    assert fal.posts[-1] == {"prompt": "a lava river", "image_size": {"width": 1920, "height": 1080}}
    assert line(job, "Generating").endswith("Generating 1 AI image(s) with fal-ai/flux-2-pro (about $0.05)")
    assert [c["usd"] for c in pl.load_costs(P)][-1] == pytest.approx(0.045)
    # (it is smaller than the video, and that is said where it is put into the scene and on its card)
    assert line(job, "Note:").endswith("Note: scene 1's picture is 1920×1080, smaller than the video (2560×1440): "
                                       "it is shown at 1.3 times its size and looks softer")
    state = project(client, slug)
    assert state["video_size"] == [2560, 1440] and state["scene_info"][0]["asset"]["size"] == [1920, 1080]

    # A scene set to AI-generated, fetched with the others: the same
    script = pl.load_json(P / "script.json")
    script["scenes"][1]["visual"].update(source="ai", prompt="a cold rock")
    pl.save_json(P / "script.json", script)
    e = estimate(action="find_visual", scene=1)
    assert [(i["service"], i["usd"]) for i in e["items"]] == [("fal.ai", 0.05)]
    job = run_job(client, slug, action="find_visual", scene=1)
    assert fal.posts[-1]["image_size"] == {"width": 1920, "height": 1080}
    assert [c["usd"] for c in pl.load_costs(P)][-1] == pytest.approx(0.045)

    # With a model that charges twice for 4K, in a 4K video: its 2K at the usual price, and what 4K would be
    settings(OUTPUT_SIZE="4k", AI_IMAGE_MODEL=NANO, AI_IMAGE_COST="0.15", AI_IMAGE_SIZE="usual")
    assert status()["ai_image"] == {"price": 0.15, "size": None, "usual": 0.15, "larger": {"price": 0.30, "size": "4K"}}
    assert pl.fal_image_request(NANO, "p", 1, pl.ai_scene_size())[0]["resolution"] == "2K"

    # Back to a picture as large as the video
    r = client.put("/api/settings", json={"AI_IMAGE_SIZE": "video"}, headers=H)
    assert r.status_code == 200 and pl.ai_scene_size() == (3840, 2160)
    assert r.get_json()["ai_image"] == {"price": 0.30, "size": "4K", "usual": 0.15, "larger": {"price": 0.30, "size": "4K"}}
    # A choice the app does not know is refused by the page, and named by the setup check where .env holds it
    r = client.put("/api/settings", json={"AI_IMAGE_SIZE": "huge"}, headers=H)
    assert r.status_code == 400 and "AI_IMAGE_SIZE is video" in r.get_json()["error"] and pl.AI_IMAGE_SIZE == "video"
    settings(AI_IMAGE_SIZE="huge")
    assert [p for p in pl.settings_problems() if "AI_IMAGE_SIZE" in p] == [
        "AI_IMAGE_SIZE is 'huge'; use video (a scene's AI picture as large as the video) or usual (the model's usual "
        "size and price)"]
    assert pl.ai_scene_size() == (3840, 2160)   # (and until it is put right, a picture is as large as the video)
    # The Assistant reads the setting with the others of its section
    assert "AI_IMAGE_SIZE" in dict((key, names) for key, _, names in pl.ASSIST_SETTING_SECTIONS)["ai"]


def test_a_visual_smaller_than_the_video_is_said_where_it_is_picked(client, fakes, monkeypatch):
    """The picker is told the video's size and each result's width; picking a picture smaller than the video says
    so in the log; and the Visuals tab is given the picture's own size beside the video's."""
    slug, P = new_project(client)
    found = [{"kind": "image", "url": "https://example.org/small.png", "id": "pix:1", "credit": "Photo by Ann on Pixabay",
              "thumb": "https://example.org/small_t.png", "width": 4000, "height": 3000, "wide": 1280,
              "provider": "Pixabay", "source": "stock_photo"},
             {"kind": "image", "url": "https://example.org/large.png", "id": "pex:2", "credit": "Photo by Kim on Pexels",
              "thumb": "https://example.org/large_t.png", "width": 5000, "height": 3000, "wide": 5000,
              "provider": "Pexels", "source": "stock_photo"}]
    monkeypatch.setattr(pl, "search_candidates", lambda source, query, page=1: ([dict(c) for c in found], []))
    monkeypatch.setattr(pl, "download", lambda url, dest: dest.write_bytes(
        png_bytes(size=(1280, 960) if "small" in url else (5000, 3000))))
    for size in ("1080p", "1440p"):
        settings(OUTPUT_SIZE=size)
        w, h = SIZES[size]
        r = client.get(f"/api/projects/{slug}/scenes/0/candidates?source=stock_photo&q=lava").get_json()
        assert r["video_size"] == [w, h] and [c["wide"] for c in r["results"]] == [1280, 5000]
        job = run_job(client, slug, action="pick_visual", scene=0, candidate="pix:1", query="lava")
        times = max(w / 1280, h / 960)
        assert any(ln.endswith(f"Note: scene 1's picture is 1280×960, smaller than the video ({w}×{h}): it is shown at "
                               f"{times:.1f} times its size and looks softer") for ln in job["lines"]), job["lines"]
        state = project(client, slug)
        assert state["video_size"] == [w, h] and state["scene_info"][0]["asset"]["size"] == [1280, 960]
        job = run_job(client, slug, action="pick_visual", scene=0, candidate="pex:2", query="lava")
        assert not any("Note:" in ln for ln in job["lines"])
        assert project(client, slug)["scene_info"][0]["asset"]["size"] == [5000, 3000]
        # An extra shot says which shot it is
        job = run_job(client, slug, action="pick_visual", scene=0, candidate="pix:1", query="lava", shot=2)
        assert any(f"Note: scene 1's picture (shot 2) is 1280×960, smaller than the video ({w}×{h})" in ln
                   for ln in job["lines"]), job["lines"]
        assert project(client, slug)["scene_info"][0]["asset"]["shots"][0]["size"] == [1280, 960]
    # A chart or a drawing is drawn again at the video's size by the render: it has no size to compare
    asset = pl.load_json(P / "assets.json")[0]
    assert wu.shown_size(dict(asset, source="chart")) is None and wu.shown_size(dict(asset, source="drawing")) is None
    assert tuple(wu.shown_size(asset)) == (5000, 3000) and wu.shown_size({"path": str(P / "nothing.png")}) is None
