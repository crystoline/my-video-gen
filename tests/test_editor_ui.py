"""The Editor's paid jobs through the web UI with fal.ai faked (TASK-038): stills, clips and animated pictures
generated from the editor in a style, estimated first and kept as takes of the edit."""
from __future__ import annotations

import io
import subprocess

import pytest
from PIL import Image

import pipeline as pl
from helpers import H, needs_ffmpeg, png_bytes, run_job
from test_ai import fal  # noqa: F401  (the fake fal.ai: its queue, its storage and its files)


def animation(client, title: str):
    r = client.post("/api/projects", json={"kind": "animation", "title": title, "canvas": "16:9"}, headers=H)
    assert r.status_code == 200, r.get_json()
    return r.get_json()["slug"], pl.PROJECTS_DIR / r.get_json()["slug"]


def takes_of(p) -> list[dict]:
    return [a for a in pl.load_document(p)["assets"].values() if (a.get("prov") or {}).get("ai")]


def test_stills_from_a_prompt_in_a_style_become_takes_of_the_edit(client, fal, monkeypatch):
    monkeypatch.setattr(pl, "AI_IMAGE_COST", 0.05)
    monkeypatch.setattr(pl, "AI_STYLE_ANIME", "Anime illustration, cel shading.")
    slug, p = animation(client, "Generate Mars")
    url = f"/api/projects/{slug}"
    # The estimate: fal.ai's price per image times the takes (1 to 3), and what the video has spent
    e = client.post(f"{url}/estimate", headers=H, json={"action": "editor_generate", "kind": "still", "takes": 3}).get_json()
    assert [(i["service"], i["what"], i["usd"]) for i in e["items"]] == [("fal.ai", "3 AI images", 0.15)] and e["spent"] == 0
    assert client.post(f"{url}/estimate", headers=H, json={"action": "editor_generate", "kind": "still", "takes": 9}).get_json()["usd"] == 0.15
    assert client.get(f"{url}/editor").get_json()["styles"]["anime"] == {"label": "Anime", "text": "Anime illustration, cel shading."}
    j = run_job(client, slug, action="editor_generate", kind="still", style="anime", prompt="  A wide  Martian plain at dusk ", takes=3)
    body = fal.calls["posts"][-1][2]
    assert body["prompt"] == f"A wide Martian plain at dusk. Anime illustration, cel shading. {pl.AI_CLEAN}" and body["num_images"] == 3
    takes = takes_of(p)
    assert len(takes) == 2   # (the fake fal.ai answers two pictures)
    a = takes[0]
    assert a["kind"] == "image" and a["file"].startswith("ai/") and (p / a["file"]).exists() and not a["alpha"]
    assert a["name"] == "A wide Martian plain at dusk" and a["meta"] == "AI still · Anime"
    assert a["prov"]["text"] == "AI-generated · fal.ai · Anime style" and a["prov"]["provider"] == "fal.ai" and a["prov"]["chosen"] == "ai"
    assert a["prov"]["ai"]["style"] == "anime" and a["prov"]["ai"]["prompt"] == "A wide Martian plain at dusk"
    assert a["prov"]["ai"]["model"] == pl.AI_IMAGE_MODEL and a["prov"]["ai"]["job"] == j["id"] and a["prov"]["ai"]["item"].startswith("ai:")
    assert "fal.ai" in a["prov"]["credit"]
    # Every take is kept in ai/ with how it was asked for, so Project media and the other videos' AI picker see it
    items = pl.ai_items(p)
    assert [it["id"] for it in items] == [t["prov"]["ai"]["item"] for t in takes]
    assert items[0]["style"] == "anime" and items[0]["request"] == "A wide Martian plain at dusk" and items[0]["editor"]
    assert items[0]["job"] == j["id"] and items[0]["style_text"] == "Anime illustration, cel shading."
    other, _ = animation(client, "Generate other")
    assert {x["id"] for _, x in pl.other_ai_items(pl.PROJECTS_DIR / other)} >= {it["id"] for it in items}
    # The spend is recorded on the video and the job
    cost = pl.load_costs(p)[-1]
    assert cost["usd"] == pytest.approx(0.10) and cost["job"] == j["id"]
    assert client.get(url).get_json()["costs"]["usd"] == pytest.approx(0.10)
    assert client.post(f"{url}/estimate", headers=H, json={"action": "editor_generate", "kind": "still", "takes": 1}).get_json()["spent"] == pytest.approx(0.10)


def test_refusals_and_the_custom_style(client, fal, monkeypatch):
    slug, p = animation(client, "Generate refusals")
    url = f"/api/projects/{slug}/jobs"

    def post(**b):
        return client.post(url, headers=H, json={"action": "editor_generate", **b})

    assert post(kind="still", prompt=" ").status_code == 400
    assert post(kind="poster", prompt="x").status_code == 400
    assert post(kind="still", prompt="x", style="gothic").status_code == 400
    assert post(kind="still", prompt="x", takes="many").status_code == 400
    assert post(kind="animate", source="nope").status_code == 400
    r = post(kind="clip", prompt="x")   # AI_VISUALS is "images" in the fake
    assert r.status_code == 400 and "switched off" in r.get_json()["error"]
    monkeypatch.setattr(pl, "AI_VISUALS", "off")
    r = post(kind="still", prompt="x")
    assert r.status_code == 409 and "FAL_KEY" in r.get_json()["error"]
    monkeypatch.setattr(pl, "AI_VISUALS", "images")
    # The Custom style is the video's own text, and the video's style is the default for a request
    doc = pl.load_document(p)
    doc["style"] = {"preset": "custom", "custom": "Chalk drawing on a blackboard."}
    pl.save_document(p, doc, None)
    assert client.get(f"/api/projects/{slug}/editor").get_json()["styles"]["custom"]["text"] == "Chalk drawing on a blackboard."
    run_job(client, slug, action="editor_generate", kind="still", prompt="A comet", takes=1)
    assert fal.calls["posts"][-1][2]["prompt"] == f"A comet. Chalk drawing on a blackboard. {pl.AI_CLEAN}"
    a = takes_of(p)[0]
    assert a["meta"] == "AI still · Custom" and a["prov"]["ai"]["style"] == "custom" and a["name"] == "A comet"
    # The three styles' guidance texts are settings
    r = client.put("/api/settings", headers=H, json={"AI_STYLE_CARTOON": "Bold cartoon."})
    assert r.status_code == 200, r.get_json()
    assert pl.AI_STYLE_CARTOON == "Bold cartoon." and r.get_json()["settings"]["AI_STYLE_CARTOON"] == "Bold cartoon."
    assert client.get(f"/api/projects/{slug}/editor").get_json()["styles"]["cartoon"]["text"] == "Bold cartoon."


@needs_ffmpeg
def test_pictures_of_the_edit_are_animated_and_clips_come_one_request_per_take(client, fal, monkeypatch, tmp_path):
    monkeypatch.setattr(pl, "AI_VISUALS", "images_and_video")
    monkeypatch.setattr(pl, "AI_ANIMATE_COST", 0.4)
    slug, p = animation(client, "Generate animate")
    img = Image.new("RGBA", (64, 32), (255, 0, 0, 0))
    img.putpixel((1, 1), (255, 0, 0, 255))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    r = client.post(f"/api/projects/{slug}/editor/media", headers=H, content_type="multipart/form-data",
                    data={"file": (io.BytesIO(buf.getvalue()), "rover.png"), "name": "Rover drawing.png"})
    aid = r.get_json()["asset"]
    e = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "editor_generate", "kind": "animate", "takes": 2}).get_json()
    assert [(i["service"], i["usd"]) for i in e["items"]] == [("fal.ai", 0.8)]
    clip = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=2:size=640x360:rate=24",
                    "-pix_fmt", "yuv420p", str(clip)], check=True)
    fal.state["result"] = {"video": {"url": "https://v3.fal.media/files/clip.mp4"}}
    monkeypatch.setattr(pl, "download", lambda u, dest: dest.write_bytes(clip.read_bytes()))
    j = run_job(client, slug, action="editor_generate", kind="animate", source=aid, prompt="Waves roll in", takes=2)
    # The picture is uploaded once (as a JPEG), and both takes start from it
    [(_, _, data, _)] = fal.calls["uploads"]
    assert data[:2] == b"\xff\xd8"
    posts = fal.calls["posts"]
    assert len(posts) == 2
    assert all(b["image_url"] == "https://v3.fal.media/files/uploaded1.jpg" and b["prompt"] == "Waves roll in" for _, _, b in posts)
    assert j["stage"] == {"name": "Generating take 2", "step": 2, "of": 2}
    takes = takes_of(p)
    assert len(takes) == 2 and all(a["kind"] == "video" and a["frames"] == 60 for a in takes)
    a = takes[0]
    assert a["name"] == "Rover drawing.png · animated" and a["meta"] == "AI clip · from Rover drawing.png"
    assert a["prov"]["text"] == "AI-animated · fal.ai · from Rover drawing.png" and a["prov"]["ai"]["from"] == aid
    assert a["prov"]["ai"]["job"] == j["id"] and "AI-animated" in a["prov"]["credit"]
    pl.wait_derived()
    aid_a = next(k for k, v in pl.load_document(p)["assets"].items() if v == a)
    assert pl.proxy_path(p, aid_a).exists()
    costs = pl.load_costs(p)
    assert len(costs) == 2 and costs[-1]["usd"] == pytest.approx(0.4) and costs[-1]["job"] == j["id"]
    # A clip from a prompt: one request per take, 16:9, the style's guidance added
    monkeypatch.setattr(pl, "AI_STYLE_REALISTIC", "Photorealistic.")
    run_job(client, slug, action="editor_generate", kind="clip", style="realistic", prompt="A dust storm", takes=2)
    bodies = [b for _, _, b in fal.calls["posts"][-2:]]
    assert all(b["aspect_ratio"] == "16:9" and b["prompt"] == f"A dust storm. Photorealistic. {pl.AI_CLEAN}" for b in bodies)
    clips = [a for a in takes_of(p) if a["meta"] == "AI clip · Realistic"]
    assert len(clips) == 2 and clips[0]["prov"]["text"] == "AI-generated · fal.ai · Realistic style"
    # An AI still of this video is animated from where fal.ai keeps it, its prompt saying what it shows
    fal.state["result"] = {"images": [{"url": "https://v3.fal.media/files/a.jpg"}]}
    monkeypatch.setattr(pl, "download", lambda u, dest: dest.write_bytes(png_bytes()))
    run_job(client, slug, action="editor_generate", kind="still", prompt="A lava river", takes=1)
    still_aid = next(k for k, v in pl.load_document(p)["assets"].items() if v["kind"] == "image" and v["prov"].get("ai"))
    fal.state["result"] = {"video": {"url": "https://v3.fal.media/files/clip.mp4"}}
    monkeypatch.setattr(pl, "download", lambda u, dest: dest.write_bytes(clip.read_bytes()))
    run_job(client, slug, action="editor_generate", kind="animate", source=still_aid, prompt="", takes=1)
    body = fal.calls["posts"][-1][2]
    assert body["image_url"] == "https://v3.fal.media/files/a.jpg" and len(fal.calls["uploads"]) == 1
    assert body["prompt"].startswith(pl.ANIMATE_MOTION) and "The picture: A lava river." in body["prompt"]
    animated = takes_of(p)[-1]
    assert animated["kind"] == "video" and animated["prov"]["ai"]["from"] == still_aid and animated["name"] == "A lava river · animated"
    pl.wait_derived()   # (the clips' proxies finish before the test's files go)
