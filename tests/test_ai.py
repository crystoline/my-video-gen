"""AI-generated visuals through fal.ai, with fal.ai faked (its queue protocol: submit, poll status, fetch result)."""
from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest

import pipeline as pl
from helpers import H, needs_ffmpeg, new_project, png_bytes, project, run_job


class Resp:
    def __init__(self, data, status=200, text=""):
        self.data, self.status_code, self.text = data, status, text

    def json(self):
        return self.data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise pl.requests.HTTPError(f"{self.status_code} error")

    def close(self):
        pass


@pytest.fixture()
def fal(monkeypatch):
    """A fake fal.ai: the queue (the submission, two status polls and the result; later requests finish at once),
    its file storage (uploads), and its files (those in state["gone"] have expired)."""
    monkeypatch.setattr(pl, "FAL_KEY", "fal-secret")
    monkeypatch.setattr(pl, "AI_VISUALS", "images")
    monkeypatch.setattr(pl, "AI_IMAGE_MODEL", "fal-ai/flux/dev")   # several images per request
    monkeypatch.setattr(pl.time, "sleep", lambda s: None)
    calls = {"posts": [], "gets": [], "uploads": []}
    state = {"result": {"images": [{"url": "https://v3.fal.media/files/a.jpg"}, {"url": "https://v3.fal.media/files/b.png"}]},
             "statuses": [{"status": "IN_QUEUE", "queue_position": 2}, {"status": "COMPLETED"}], "gone": set()}

    def post(url, headers=None, json=None, timeout=None, data=None):
        if "/storage/auth/token" in url:
            return Resp({"token": "cdn-token", "token_type": "Bearer", "base_url": "https://v3.fal.media"})
        if url.endswith("/files/upload"):
            calls["uploads"].append((url, headers, data, timeout))
            return Resp({"access_url": f"https://v3.fal.media/files/uploaded{len(calls['uploads'])}.jpg"})
        calls["posts"].append((url, headers, json))
        return Resp({"request_id": "r1", "status_url": "https://queue.fal.run/fal-ai/flux/requests/r1/status",
                     "response_url": "https://queue.fal.run/fal-ai/flux/requests/r1"})

    def get(url, headers=None, timeout=None, **kw):
        calls["gets"].append((url, headers))
        if url in state["gone"]:
            return Resp({}, 404)
        if url.endswith("/status"):
            return Resp(state["statuses"].pop(0) if state["statuses"] else {"status": "COMPLETED"})
        return Resp(state["result"])

    monkeypatch.setattr(pl.requests, "post", post)
    monkeypatch.setattr(pl.HTTP, "get", get)
    monkeypatch.setattr(pl, "download", lambda url, dest: dest.write_bytes(png_bytes()))
    return SimpleNamespace(calls=calls, state=state)


def test_fal_queue_protocol(fal):
    result = pl.fal_run("fal-ai/flux/dev", {"prompt": "x"})
    assert result == fal.state["result"]
    url, headers, body = fal.calls["posts"][0]
    assert url == "https://queue.fal.run/fal-ai/flux/dev" and headers["Authorization"] == "Key fal-secret"
    assert body == {"prompt": "x"} and len(fal.calls["posts"]) == 1   # submitted exactly once
    assert [u for u, _ in fal.calls["gets"]] == ["https://queue.fal.run/fal-ai/flux/requests/r1/status"] * 2 + [
        "https://queue.fal.run/fal-ai/flux/requests/r1"]
    fal.state["statuses"] = [{"status": "COMPLETED", "error": "NSFW content detected"}]
    with pytest.raises(RuntimeError, match="NSFW"):
        pl.fal_run("fal-ai/flux/dev", {"prompt": "x"})


def test_a_request_that_does_not_get_through_says_whether_it_may_have_been_made(fal, monkeypatch):
    def stalls(*a, **kw):
        raise pl.requests.ConnectionError("('Connection aborted.', TimeoutError('The write operation timed out'))")

    monkeypatch.setattr(pl.requests, "post", stalls)
    with pytest.raises(RuntimeError, match="could not be sent to fal.ai.*Nothing was generated"):
        pl.fal_run("fal-ai/flux/dev", {"prompt": "x"})

    def no_answer(*a, **kw):
        raise pl.requests.ReadTimeout("read timed out")

    monkeypatch.setattr(pl.requests, "post", no_answer)
    with pytest.raises(RuntimeError, match="may still have been accepted"):
        pl.fal_run("fal-ai/flux/dev", {"prompt": "x"})
    with pytest.raises(RuntimeError, match="could not be uploaded to fal.ai"):   # both storage routes fail
        pl.fal_upload(b"jpeg", "image/jpeg", "x.jpg")


def test_generated_images_are_kept_in_the_project(fal, tmp_path):
    items = pl.generate_ai_visual(tmp_path, "a lava river at night", "image", 2)
    assert [i["kind"] for i in items] == ["image", "image"] and items[0]["id"].startswith("ai:")
    body = fal.calls["posts"][0][2]
    assert body == {"prompt": "a lava river at night", "image_size": "landscape_16_9", "num_images": 2}
    assert all((tmp_path / "ai" / i["file"]).exists() for i in items) and items[1]["file"].endswith(".png")
    assert pl.ai_items(tmp_path) == items and "fal.ai" in items[0]["credit"]
    [cost] = pl.load_costs(tmp_path)   # what the generation cost, at the configured price per image
    assert (cost["service"], cost["task"], cost["count"]) == ("fal.ai", "image", 2)
    assert cost["usd"] == pytest.approx(2 * pl.AI_IMAGE_COST)
    with pytest.raises(RuntimeError, match="video clips are switched off"):
        pl.generate_ai_visual(tmp_path, "x", "video")


def test_each_model_family_gets_the_input_it_understands():
    for model, args, rounds in (
            ("fal-ai/flux/dev", {"prompt": "p", "image_size": "landscape_16_9", "num_images": 3}, 1),
            ("fal-ai/flux-2-pro", {"prompt": "p", "image_size": {"width": 1920, "height": 1080}}, 3),   # one per request
            ("fal-ai/bytedance/seedream/v4.5/text-to-image",
             {"prompt": "p", "image_size": {"width": 2560, "height": 1440}, "num_images": 3}, 1),
            ("fal-ai/nano-banana-pro", {"prompt": "p", "aspect_ratio": "16:9", "resolution": "2K", "num_images": 3}, 1)):
        assert pl.fal_image_request(model, "p", 3) == (args, rounds), model
    # Clips are 16:9 and silent: Kling 2.6 and 3 make sound unless told not to (it costs more, and the render drops it)
    assert pl.fal_video_request("fal-ai/kling-video/v2.5-turbo/pro/text-to-video", "p") == {
        "prompt": "p", "duration": "5", "aspect_ratio": "16:9"}
    assert pl.fal_video_request("fal-ai/kling-video/v3/pro/text-to-video", "p") == {
        "prompt": "p", "duration": "5", "aspect_ratio": "16:9", "generate_audio": False}
    # Animating a still: the clip takes the picture's shape; the field naming it differs between versions
    assert pl.fal_video_request("fal-ai/kling-video/v2.5-turbo/pro/image-to-video", "p", "data:x") == {
        "prompt": "p", "duration": "5", "image_url": "data:x"}
    assert pl.fal_video_request("fal-ai/kling-video/v2.6/pro/image-to-video", "p", "data:x") == {
        "prompt": "p", "duration": "5", "start_image_url": "data:x", "generate_audio": False}
    assert pl.fal_video_request("fal-ai/kling-video/v3/pro/image-to-video", "p", "data:x")["start_image_url"] == "data:x"


def test_a_model_that_makes_one_image_per_request_is_asked_again(fal, tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "AI_IMAGE_MODEL", "fal-ai/flux-2-pro")
    fal.state["result"] = {"images": [{"url": "https://v3.fal.media/files/one.jpg"}]}
    items = pl.generate_ai_visual(tmp_path, "a lava river", "image", 2)
    assert len(items) == 2 and len(fal.calls["posts"]) == 2 and len(pl.ai_items(tmp_path)) == 2
    assert fal.calls["posts"][1][2] == {"prompt": "a lava river", "image_size": {"width": 1920, "height": 1080}}
    assert [c["count"] for c in pl.load_costs(tmp_path)] == [1, 1]   # each request is recorded as it is billed


@needs_ffmpeg
def test_an_ai_image_can_be_animated_into_a_silent_clip(client, fakes, fal, monkeypatch, tmp_path):
    monkeypatch.setattr(pl, "AI_VISUALS", "images_and_video")
    monkeypatch.setattr(pl, "AI_ANIMATE_MODEL", "fal-ai/kling-video/v3/pro/image-to-video")
    monkeypatch.setattr(pl, "AI_ANIMATE_COST", 0.56)
    slug, P = new_project(client)
    run_job(client, slug, action="generate_visual", scene=0, prompt="a lava river at night", count=1)
    still = pl.ai_items(P)[0]
    url = f"/api/projects/{slug}/jobs"
    assert client.post(url, headers=H, json={"action": "generate_visual", "scene": 0,
                                             "source": "ai:nothere"}).status_code == 400
    e = client.post(f"/api/projects/{slug}/estimate", headers=H,
                    json={"action": "generate_visual", "scene": 0, "source": still["id"]}).get_json()
    assert [(i["service"], i["usd"]) for i in e["items"]] == [("fal.ai", 0.56)]

    clip = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=2:size=640x360:rate=24",
                    "-pix_fmt", "yuv420p", str(clip)], check=True)
    fal.state["result"] = {"video": {"url": "https://v3.fal.media/files/clip.mp4"}}
    monkeypatch.setattr(pl, "download", lambda url, dest: dest.write_bytes(clip.read_bytes()))
    run_job(client, slug, action="generate_visual", scene=0, source=still["id"], prompt="Waves roll in")
    endpoint, _, body = fal.calls["posts"][-1]
    assert endpoint == "https://queue.fal.run/fal-ai/kling-video/v3/pro/image-to-video"
    # A fresh image is read from where fal.ai put it: nothing is uploaded, so the request stays small
    assert still["fal_url"] == "https://v3.fal.media/files/a.jpg" and not fal.calls["uploads"]
    assert body["start_image_url"] == still["fal_url"] and body["generate_audio"] is False
    assert body["duration"] == "5" and "aspect_ratio" not in body
    assert body["prompt"] == "Waves roll in. The picture: a lava river at night"
    made = pl.ai_items(P)[-1]
    assert made["kind"] == "video" and made["from"] == still["id"] and made["model"] == pl.AI_ANIMATE_MODEL
    cost = pl.load_costs(P)[-1]
    assert (cost["task"], cost["usd"]) == ("video", pytest.approx(0.56))

    # Once fal.ai has let the picture expire, it is uploaded (as a JPEG of at most 1920 px) and remembered
    fal.state["gone"].add(still["fal_url"])
    run_job(client, slug, action="generate_visual", scene=0, source=still["id"], prompt="")
    [(upload_url, upload_headers, data, timeout)] = fal.calls["uploads"]
    assert upload_url == "https://v3.fal.media/files/upload" and upload_headers["Authorization"] == "Bearer cdn-token"
    # A single number: as a (connect, read) pair, the short connect value would also limit the time to send the picture
    assert isinstance(timeout, (int, float)) and timeout >= 300
    assert data[:2] == b"\xff\xd8" and fal.calls["posts"][-1][2]["start_image_url"] == "https://v3.fal.media/files/uploaded1.jpg"
    assert fal.calls["posts"][-1][2]["prompt"].startswith(pl.ANIMATE_MOTION)
    assert next(i for i in pl.ai_items(P) if i["id"] == still["id"])["fal_url"].endswith("uploaded1.jpg")
    # A clip cannot be animated again, and animating needs video clips switched on
    assert client.post(url, headers=H, json={"action": "generate_visual", "scene": 0,
                                             "source": made["id"]}).status_code == 400
    monkeypatch.setattr(pl, "AI_VISUALS", "images")
    assert client.post(url, headers=H, json={"action": "generate_visual", "scene": 0,
                                             "source": still["id"]}).status_code == 400


@needs_ffmpeg
def test_video_clips_when_switched_on(fal, tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "AI_VISUALS", "images_and_video")
    clip = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=2:size=640x360:rate=24",
                    "-pix_fmt", "yuv420p", str(clip)], check=True)
    fal.state["result"] = {"video": {"url": "https://v3.fal.media/files/clip.mp4"}}
    monkeypatch.setattr(pl, "download", lambda url, dest: dest.write_bytes(clip.read_bytes()))
    [item] = pl.generate_ai_visual(tmp_path / "p", "waves", "video")
    assert item["kind"] == "video" and item["file"].endswith(".mp4") and item["thumb"].endswith(".jpg")
    assert fal.calls["posts"][0][2] == {"prompt": "waves", "aspect_ratio": "16:9", "duration": "5"}
    assert fal.calls["posts"][0][0] == f"https://queue.fal.run/{pl.AI_VIDEO_MODEL}"


def test_scenes_set_to_ai_get_an_image_or_fall_back_to_stock(fal, tmp_path, monkeypatch):
    scene = {"narration": "Lava meets the sea.", "visual": {"source": "ai", "query": "lava ocean"}}
    asset = pl.fetch_into(tmp_path, [], 0, scene, set(), 5)
    assert asset["source"] == "ai" and (tmp_path / "assets" / "scene_00.jpg").exists()
    assert fal.calls["posts"][0][2]["prompt"].startswith("lava ocean. Photorealistic")
    assert fal.calls["posts"][0][2]["num_images"] == 1
    monkeypatch.setattr(pl, "AI_VISUALS", "off")
    monkeypatch.setitem(pl.SEARCHERS, "stock_photo", lambda q, used, s: {
        "kind": "image", "url": "https://cdn/p.jpg", "id": "x:1", "credit": "stock"})
    asset = pl.fetch_into(tmp_path, [], 1, scene, set(), 5)
    assert asset["id"] == "x:1" and asset["source"] == "stock_photo" and len(fal.calls["posts"]) == 1


def test_claude_keeps_the_best_of_several_takes(fal, tmp_path, monkeypatch, client):
    """TASK-050: with AI_TAKES above 1 a scene set to AI-generated gets that many takes and Claude keeps the best;
    when Claude finds none good or cannot be reached the first take is used. Every take stays in ai/."""
    monkeypatch.setattr(pl, "AI_TAKES", 2)
    seen, answer = [], {"ranking": [2, 1], "error": False}

    def judge(model, system, content, schema, **kw):
        seen.append((system, content, kw))
        if answer["error"]:
            raise RuntimeError("overloaded")
        return schema(ranking=answer["ranking"], reason="no garbled lettering")

    monkeypatch.setattr(pl, "claude_json", judge)
    scene = {"narration": "Lava meets the sea.", "visual": {"source": "ai", "query": "lava ocean"}}
    asset = pl.fetch_into(tmp_path, [], 0, scene, set(), 5)
    assert fal.calls["posts"][0][2]["num_images"] == 2
    takes = pl.ai_items(tmp_path)
    assert len(takes) == 2 and asset["id"] == takes[1]["id"] and asset["chosen"] == "ai", "Claude's first choice"
    system, content, kw = seen[0]
    assert kw["task"] == "pick" and "garbled" in system and "extra or missing fingers" in system
    assert [c["text"] for c in content if c["type"] == "text"][1:] == ["Take 1", "Take 2", "Rank the takes worth using, best first."]
    assert "Lava meets the sea." in content[0]["text"] and "Image prompt: lava ocean. Photorealistic" in content[0]["text"]
    assert sum(c["type"] == "image" for c in content) == 2
    answer["ranking"] = [7]   # (a number that is no take is ignored)
    assert pl.fetch_into(tmp_path, [], 0, scene, set(), 5)["id"] == pl.ai_items(tmp_path)[2]["id"], "none good: the first take"
    answer["error"] = True
    assert pl.fetch_into(tmp_path, [], 0, scene, set(), 5)["id"] == pl.ai_items(tmp_path)[4]["id"], "no Claude: the first take"
    assert len(pl.ai_items(tmp_path)) == 6 and len(seen) == 3
    # An unreadable take is not shown; with none readable Claude is not asked
    items = pl.ai_items(tmp_path)[:2]
    (tmp_path / "ai" / items[0]["file"]).write_bytes(b"not a picture")
    answer.update(error=False, ranking=[1])
    assert pl.pick_take(tmp_path, scene, items)["id"] == items[1]["id"]
    assert sum(c["type"] == "image" for c in seen[-1][1]) == 1
    (tmp_path / "ai" / items[1]["file"]).write_bytes(b"")
    assert pl.pick_take(tmp_path, scene, items)["id"] == items[0]["id"] and len(seen) == 4
    # Without a Claude key there is no one to choose, so one image is made
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert pl.ai_takes() == 1
    pl.fetch_into(tmp_path, [], 0, scene, set(), 5)
    assert fal.calls["posts"][-1][2]["num_images"] == 1 and len(seen) == 4
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-a-real-key")
    monkeypatch.setattr(pl, "AI_TAKES", 9)
    assert pl.ai_takes() == pl.MAX_AI_TAKES == 4
    assert any("AI_TAKES" in p for p in pl.settings_problems())
    monkeypatch.setattr(pl, "AI_TAKES", 1)
    # The setting, through Settings
    r = client.put("/api/settings", json={"AI_TAKES": 3}, headers=H)
    assert r.status_code == 200 and r.get_json()["settings"]["AI_TAKES"] == 3 and pl.ai_takes() == 3
    assert client.put("/api/settings", json={"AI_TAKES": 0}, headers=H).status_code == 400
    assert client.put("/api/settings", json={"AI_TAKES": 5}, headers=H).status_code == 400
    assert client.put("/api/settings", json={"AI_TAKES": 1}, headers=H).status_code == 200 and pl.AI_TAKES == 1


def test_ai_visuals_are_always_disclosed_to_youtube():
    args = SimpleNamespace(privacy="private", synthetic=False, publish_at=None)
    assert not pl.upload_status(args, [{"source": "nasa"}])["containsSyntheticMedia"]
    assert pl.upload_status(args, [{"source": "nasa"}, {"source": "ai"}])["containsSyntheticMedia"]
    assert pl.upload_status(args, [{"source": "nasa", "shots": [{"source": "ai"}]}])["containsSyntheticMedia"]
    # (a scene's shots can have a gap, when a later shot was picked before an earlier one)
    assert pl.upload_status(args, [{"source": "nasa", "shots": [None, {"source": "ai"}]}])["containsSyntheticMedia"]


def test_generating_and_picking_in_the_web_ui(client, fakes, fal):
    slug, P = new_project(client)
    url = f"/api/projects/{slug}/jobs"
    assert client.post(url, headers=H, json={"action": "generate_visual", "scene": 1, "prompt": "x",
                                             "kind": "video"}).status_code == 400   # video is off
    assert client.post(url, headers=H, json={"action": "generate_visual", "scene": 1, "prompt": " "}).status_code == 400
    run_job(client, slug, action="generate_visual", scene=1, prompt="a lava river", count=2)
    r = client.get(f"/api/projects/{slug}/scenes/1/candidates?source=ai").get_json()
    assert len(r["results"]) == 2 and r["results"][0]["thumb"].startswith(f"/files/{slug}/ai/")
    assert r["ai_prompt"].endswith("No text, no watermark.")
    picked = r["results"][1]["id"]
    run_job(client, slug, action="pick_visual", scene=1, candidate=picked, query="")
    m = pl.load_json(P / "assets.json")
    assert m[1]["id"] == picked and m[1]["source"] == "ai"
    assert project(client, slug)["scene_info"][1]["asset"]["source"] == "ai"
    assert client.post(url, headers=H, json={"action": "pick_visual", "scene": 1,
                                             "candidate": "ai:doesnotexist"}).status_code == 400


def test_ai_settings_are_validated(client):
    r = client.put("/api/settings", headers=H, json={"AI_VISUALS": "images_and_video", "AI_IMAGE_COST": 0.03,
                                                     "AI_IMAGE_MODEL": "fal-ai/flux-pro/v1.1"})
    assert r.status_code == 200, r.get_json()
    assert pl.AI_VISUALS == "images_and_video" and pl.AI_IMAGE_COST == 0.03 and pl.AI_IMAGE_MODEL == "fal-ai/flux-pro/v1.1"
    for bad in ({"AI_VISUALS": "everything"}, {"AI_VIDEO_COST": -1}, {"AI_IMAGE_MODEL": "rm -rf /"},
                {"AI_ANIMATE_MODEL": "not a model"}, {"AI_ANIMATE_COST": -1}, {"AI_REMOVE_BG_MODEL": "not a model"},
                {"AI_REMOVE_BG_COST": -1}):
        assert client.put("/api/settings", headers=H, json=bad).status_code == 400, bad
    r = client.put("/api/settings", headers=H, json={"AI_REMOVE_BG_MODEL": "fal-ai/imageutils/rembg", "AI_REMOVE_BG_COST": 0.005})
    assert r.status_code == 200, r.get_json()
    assert pl.AI_REMOVE_BG_MODEL == "fal-ai/imageutils/rembg" and pl.AI_REMOVE_BG_COST == 0.005
    st = client.get("/api/status").get_json()["settings"]
    assert st["AI_REMOVE_BG_MODEL"] == "fal-ai/imageutils/rembg" and st["AI_REMOVE_BG_COST"] == 0.005


def test_a_picture_is_fitted_to_the_video_model_before_the_upload(tmp_path):
    """TASK-065: fal.ai refused a small cut-out character ("Image dimensions are too small. Minimum dimensions are
    300x300 pixels"). The JPEG that goes up is at least 300 px a side, with transparency on white (not black), white
    margins past 2.5:1, at most 1920 wide unless the minimum needs more; a picture that fits is left alone."""
    import io
    from PIL import Image
    size_of = lambda data: Image.open(io.BytesIO(data)).size   # noqa: E731
    small = tmp_path / "small.png"   # a 120 × 200 transparent cut-out with a red character in the middle
    cut = Image.new("RGBA", (120, 200), (0, 0, 0, 0))
    cut.paste((200, 30, 30, 255), (30, 50, 90, 150))
    cut.save(small)
    data = pl.image_jpeg(small)
    out = Image.open(io.BytesIO(data))
    assert data[:2] == b"\xff\xd8" and out.size == (300, 500), "enlarged two and a half times to the 300 px minimum"
    assert all(v >= 240 for v in out.getpixel((5, 5))), "the transparent margin is white"
    r, g, b = out.getpixel((150, 250))
    assert r > 150 and g < 90 and b < 90, "the character, enlarged with it"
    tall = tmp_path / "tall.png"
    Image.new("RGB", (100, 900), (0, 0, 255)).save(tall)
    assert size_of(pl.image_jpeg(tall)) == (1080, 2700), "300 × 2700, then widened with margins to 1:2.5"
    wide = tmp_path / "wide.png"
    Image.new("RGB", (4000, 500), (0, 255, 0)).save(wide)
    assert size_of(pl.image_jpeg(wide)) == (2400, 960), "1920 × 240 would be under the minimum: 2400 × 300, then margins"
    fine = tmp_path / "fine.png"
    Image.new("RGB", (1280, 720), (0, 255, 0)).save(fine)
    assert size_of(pl.image_jpeg(fine)) == (1280, 720), "a picture that fits is left as it is"
    big = tmp_path / "big.jpg"
    Image.new("RGB", (3840, 2160), (0, 255, 0)).save(big)
    assert size_of(pl.image_jpeg(big)) == (1920, 1080), "a big one is shrunk to 1920 wide"


@needs_ffmpeg
def test_a_picture_from_any_source_can_be_animated(client, fakes, fal, monkeypatch, tmp_path):
    monkeypatch.setattr(pl, "AI_VISUALS", "images_and_video")
    slug, P = new_project(client)
    run_job(client, slug, action="visuals")   # stock pictures (from the fake NASA search)
    picture = pl.load_json(P / "assets.json")[1]
    url, est = f"/api/projects/{slug}/jobs", f"/api/projects/{slug}/estimate"
    e = client.post(est, headers=H, json={"action": "animate_visual", "scene": 1}).get_json()
    assert [(i["service"], i["usd"]) for i in e["items"]] == [("fal.ai", pl.AI_ANIMATE_COST)]

    clip = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=2:size=640x360:rate=24",
                    "-pix_fmt", "yuv420p", str(clip)], check=True)
    fal.state["result"] = {"video": {"url": "https://v3.fal.media/files/clip.mp4"}}
    monkeypatch.setattr(pl, "download", lambda u, dest: dest.write_bytes(clip.read_bytes()))
    run_job(client, slug, action="animate_visual", scene=1, prompt="Clouds drift past")
    # The picture is not on fal.ai, so it is uploaded (a JPEG of at most 1920 px), and the clip starts from it
    [(_, _, data, _)] = fal.calls["uploads"]
    assert data[:2] == b"\xff\xd8"
    endpoint, _, body = fal.calls["posts"][-1]
    assert endpoint == f"https://queue.fal.run/{pl.AI_ANIMATE_MODEL}"
    assert body["image_url"] == "https://v3.fal.media/files/uploaded1.jpg" and body["prompt"] == "Clouds drift past"
    # The clip replaces the picture in its scene, credits it, and is disclosed to YouTube as AI
    m = pl.load_json(P / "assets.json")
    assert m[1]["kind"] == "video" and m[1]["source"] == "ai" and pl.uses_ai(m)
    assert picture["credit"] in m[1]["credit"] and "animated with AI" in m[1]["credit"]
    assert m[1]["license"] == picture["license"]
    item = next(i for i in pl.ai_items(P) if i["id"] == m[1]["id"])
    assert item["from"] == picture["id"] and item["kind"] == "video"
    assert [(c["service"], c["task"]) for c in pl.load_costs(P)][-1] == ("fal.ai", "video")

    # Not every visual can be animated: a clip, a picture whose licence forbids changed versions, a chart, an
    # extra shot the scene does not have, or anything while AI video clips are off
    m[2]["license"] = "CC BY-ND 4.0"
    m[3]["source"] = "chart"
    pl.save_json(P / "assets.json", m)
    for scene, shot, why in ((1, 1, "Only a picture"), (2, 1, "does not allow"), (3, 1, "chart"),
                             (0, 2, "no visual"), (0, 7, "Unknown shot")):
        r = client.post(url, headers=H, json={"action": "animate_visual", "scene": scene, "shot": shot})
        assert r.status_code == 400 and why in r.get_json()["error"], (scene, shot, r.get_json())
    monkeypatch.setattr(pl, "AI_VISUALS", "images")
    assert client.post(url, headers=H, json={"action": "animate_visual", "scene": 0}).status_code == 400


@needs_ffmpeg
def test_animating_without_words_uses_the_scenes_suggested_motion(client, fakes, fal, monkeypatch, tmp_path):
    monkeypatch.setattr(pl, "AI_VISUALS", "images_and_video")
    slug, P = new_project(client)
    run_job(client, slug, action="visuals")
    script = project(client, slug)["script"]
    script["scenes"][0]["visual"]["motion"] = "Slow pan across the craters as dust drifts"   # (as Claude writes it)
    assert client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script}).status_code == 200
    clip = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=2:size=640x360:rate=24",
                    "-pix_fmt", "yuv420p", str(clip)], check=True)
    fal.state["result"] = {"video": {"url": "https://v3.fal.media/files/clip.mp4"}}
    monkeypatch.setattr(pl, "download", lambda u, dest: dest.write_bytes(clip.read_bytes()))
    run_job(client, slug, action="animate_visual", scene=0)
    assert fal.calls["posts"][-1][2]["prompt"] == "Slow pan across the craters as dust drifts"


def test_a_generated_visual_goes_where_it_was_asked_for(client, fakes, fal):
    slug, P = new_project(client)
    url = f"/api/projects/{slug}/jobs"
    # An extra shot needs the scene's main visual: refused (estimate too) before anything is paid for
    for route in ("jobs", "estimate"):
        r = client.post(f"/api/projects/{slug}/{route}", headers=H,
                        json={"action": "generate_visual", "scene": 1, "prompt": "a lava river", "shot": 2})
        assert r.status_code == 400 and "Scene 2 needs its main visual" in r.get_json()["error"]
    for bad in (True, 7, "2", -1):
        assert client.post(url, headers=H, json={"action": "generate_visual", "scene": 1, "prompt": "x",
                                                 "shot": bad}).status_code == 400
    assert not fal.calls["posts"]
    # Shot 1 with two: the main visual and shot 2, and the scene (Automatic gives it one visual: SHOT_SECONDS is
    # off) set to show both
    run_job(client, slug, action="generate_visual", scene=1, prompt="a lava river", count=2, shot=1)
    first, second = pl.ai_items(P)
    a = pl.load_json(P / "assets.json")[1]
    assert a["id"] == first["id"] and a["source"] == "ai" and a["chosen"] == "ai"
    assert [s["id"] for s in a["shots"]] == [second["id"]]
    assert pl.load_json(P / "script.json")["scenes"][1]["shots"] == 2
    # Shot 2: placed beside the main visual, in place of the one there
    fal.state["result"] = {"images": [{"url": "https://v3.fal.media/files/c.jpg"}]}
    job = run_job(client, slug, action="generate_visual", scene=1, prompt="the lava cools", shot=2)
    third = pl.ai_items(P)[-1]
    assert job["label"] == "Generate AI image for scene 2, shot 2"
    a = pl.load_json(P / "assets.json")[1]
    assert a["id"] == first["id"] and a["shots"][0]["id"] == third["id"] and second["id"] != third["id"]
    assert pl.load_json(P / "script.json")["scenes"][1]["shots"] == 2
    assert project(client, slug)["scene_info"][1]["shots_wanted"] == 2
    # A scene already set to show more keeps its setting
    script = project(client, slug)["script"]
    script["scenes"][1]["shots"] = 3
    assert client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script}).status_code == 200
    run_job(client, slug, action="generate_visual", scene=1, prompt="the lava cools", shot=2)
    assert pl.load_json(P / "script.json")["scenes"][1]["shots"] == 3
    # No shot: only kept in the AI visuals, as before
    before = pl.load_json(P / "assets.json")
    run_job(client, slug, action="generate_visual", scene=2, prompt="a cold rock")
    assert pl.load_json(P / "assets.json") == before and len(pl.ai_items(P)) == 5


def test_clips_that_cover_a_scene_in_one_go(client, fakes, fal, monkeypatch, tmp_path):
    monkeypatch.setattr(pl, "AI_VISUALS", "images_and_video")
    monkeypatch.setattr(pl, "AI_VIDEO_COST", 0.35)
    slug, P = new_project(client)
    script = project(client, slug)["script"]
    script["scenes"][1]["narration"] = " ".join(["Lava flows slowly down the side of the mountain at night."] * 4)
    assert client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script}).status_code == 200
    seconds = pl.current_timeline(P, pl.load_json(P / "script.json"))[1]["duration"]
    estimate = lambda **d: client.post(f"/api/projects/{slug}/estimate", headers=H,
                                       json=dict({"action": "generate_visual", "scene": 1, "prompt": "lava", "kind": "video"}, **d)).get_json()
    # One clip in a long scene plays again and again; three fill it with a few seconds each
    one = estimate(shot=1)
    assert one["placement"]["seconds"] == round(seconds, 1) and one["placement"]["visuals"] == 1
    assert one["placement"]["shots"] == [{"shot": 1, "seconds": round(seconds, 1), "plays": round(seconds / 5, 1)}]
    three = estimate(shot=1, count=3)
    assert [(i["what"], i["usd"]) for i in three["items"]] == [("3 5-second AI video clips", 1.05)]
    assert [s["shot"] for s in three["placement"]["shots"]] == [1, 2, 3]
    assert sum(s["seconds"] for s in three["placement"]["shots"]) == pytest.approx(seconds, abs=0.2)
    assert estimate(count=9)["items"][0]["usd"] == 1.05 and "placement" not in estimate(count=3)   # (at most 3; no shot)
    assert estimate(source="ai:x", count=3)["items"][0]["usd"] == pl.AI_ANIMATE_COST   # (animating makes one)
    # Three clips made (one request each) and placed as shots 1 to 3; the scene set to show them
    clip = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=2:size=640x360:rate=24",
                    "-pix_fmt", "yuv420p", str(clip)], check=True)
    fal.state["result"] = {"video": {"url": "https://v3.fal.media/files/clip.mp4"}}
    monkeypatch.setattr(pl, "download", lambda url, dest: dest.write_bytes(clip.read_bytes()))
    job = run_job(client, slug, action="generate_visual", scene=1, prompt="lava", kind="video", count=3, shot=1)
    assert job["label"] == "Generate AI clips for scene 2" and len(fal.calls["posts"]) == 3
    made = [x["id"] for x in pl.ai_items(P)]
    a = pl.load_json(P / "assets.json")[1]
    assert len(made) == 3 and [a["id"]] + [s["id"] for s in a["shots"]] == made
    # (Automatic already shows all three: these clips last 2 s each in a scene of about 16 s, so none is set)
    assert "shots" not in pl.load_json(P / "script.json")["scenes"][1]
    assert project(client, slug)["scene_info"][1]["shots_wanted"] >= 3
    # The Visuals tab's own dialog still makes one clip
    assert 'count: aiKind.value === "video" ? 1 : Number(aiCount.value)' in (pl.SCRIPT_DIR / "webui" / "app.js").read_text()
