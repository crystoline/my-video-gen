"""3D characters over 2D backgrounds (TASK-126): a shot with no place (stage.kit none) is a layer. Its frames are
clear where nothing stands, its clip keeps that transparency (VP9 in a .webm), and it goes on Characters at the size
of the canvas, over what the edit has on Background. The plan is arithmetic; the app's flow runs with the stand-in
Blender of test_scene3d_edit and the real FFmpeg; one test renders a layer with the real Blender and reads its pixels."""
from __future__ import annotations

import numpy as np
import pytest

import pipeline as pl
from helpers import H, REAL_BLENDER, FakeResponse, needs_blender, needs_ffmpeg, png_bytes, run_job, say, use, wait
from test_assistant import ask, blocks_of, card_of, claude_answers, new_thread, on, quick, tool, tool_error   # noqa: F401 (on and quick are fixtures)
from test_editor import upload
from test_editor_ui import animation
from test_scene3d import ROBOT, use_blender
from test_scene3d_assistant import refused, render, result_of, write
from test_scene3d_edit import blender, character, estimate, shot, shown   # noqa: F401 (blender is a fixture)
from test_scene3d_storyboard import member
from videogen import compose

NOWHERE = {"kit": "none"}
PIP = {"name": "Pip", "model": "robot", "at": ["centre", "front"]}
FULL = dict(pl.LAYER_POSE, rot=0.0, op=100.0)


def planned(stage: dict, size=(640, 360)) -> dict:
    data = {"cast": [PIP], "seconds": 1, "stage": stage, "camera": {"frame": "wide", "on": ["Pip"]}}
    return pl.plan_shot(pl.clean_shot(data, ROBOT), ROBOT, size)


def near(pixel, colour, by: int = 14) -> bool:
    return all(abs(int(a) - b) <= by for a, b in zip(pixel, colour))


def test_a_shot_with_no_place_is_planned_as_a_layer(tmp_path):
    built = pl.set_pieces({"kit": "none", "seed": 3, "items": []}, False)
    assert built["clear"] is True and built["items"] == [] and not pl.set_pieces({"kit": "park", "seed": 3, "items": []}, False)["clear"]
    plan = planned({"kit": "none", "items": [{"kind": "bench", "at": ["left", "middle"]}]})
    assert plan["stage"]["clear"] and [i["kind"] for i in plan["stage"]["items"]] == ["bench"], "what is placed is kept"
    assert pl.clip_name(plan) == "clip.webm" and pl.clip_name(planned({"kit": "park"})) == "clip.mp4"
    assert pl.shot_report(plan)["layer"].startswith("no place: the frames are clear where nothing stands")
    assert "layer" not in pl.shot_report(planned({"kit": "park"}))
    # It is over the edit's own background, so it has no picture of its own behind it
    with pytest.raises(ValueError, match="a shot with no place .kit none. is a layer over the edit's own Background"):
        pl.clean_shot({"cast": [PIP], "seconds": 1, "stage": {"kit": "none", "backdrop": "pic1"}}, ROBOT, {"pic1": tmp_path / "p.png"})
    # On Characters at this pose a clip of the canvas's own shape covers the canvas, as its camera framed it
    for W, H in ((1920, 1080), (1080, 1920)):
        lay = compose.layout("char", FULL, W, H, W // 3, H // 3)
        assert (round(lay["w"]), round(lay["h"]), lay["cx"], lay["cy"]) == (W, H, W / 2, H / 2)


@needs_ffmpeg
def test_a_layer_keeps_its_transparency_from_its_frames_to_the_export(client, fakes, blender):
    slug, p = animation(client, "A layer over a picture")
    robot = character(client, slug)
    sid, plan = pl.save_scene3d(p, shot(robot, 1, stage=NOWHERE))
    assert plan["stage"]["clear"] and shown(client, slug)["scenes3d"][sid]["set"] == "no place: a layer over the edit's background"
    before = estimate(client, slug, sid, "draft").get_json()
    assert before["layer"] is True and before["frames"] > 0
    run_job(client, slug, action="editor_scene3d", asset=sid, quality="draft")
    asset = pl.load_document(p)["assets"][sid]
    assert asset["file"].endswith(".webm") and asset["alpha"] is True and asset["meta"].startswith("3D layer · draft · ")
    assert (asset["kind"], asset["frames"], asset["width"]) == ("video", 30, 640)
    probed = pl.probe_media(p / asset["file"])
    assert probed["alpha"] is True and probed["duration"] == pytest.approx(1.0, abs=0.05)
    assert estimate(client, slug, sid, "draft").get_json()["frames"] == 0, "its clip is kept: nothing is left to render"
    # The preview plays the clip itself: an H.264 copy would lose what is clear
    assert pl.make_proxy(p, sid) == p / asset["file"] and not pl.proxy_path(p, sid).exists()
    assert shown(client, slug)["urls"][sid]["proxy"] is None
    # Over a picture on Background, the export shows the picture where the layer is clear
    sky = upload(client, slug, png_bytes((40, 80, 160)), "sky.png", name="Sky").get_json()["asset"]
    doc = pl.load_document(p)
    doc["clips"] += [{"id": "sky", "track": "bg", "asset": sky, "start": 0, "len": 30},
                     dict({"id": "layer", "track": "char", "asset": sid, "start": 0, "len": 30}, **pl.LAYER_POSE)]
    r = client.put(f"/api/projects/{slug}/editor", json={"doc": doc, "rev": doc["rev"]}, headers=H)
    assert r.status_code == 200, r.get_json()
    doc = r.get_json()["doc"]
    sources = pl.Sources(p, doc)
    try:
        frame = np.asarray(pl.render_frame(doc, 10, pl.CANVASES["16:9"], False, sources))
    finally:
        sources.close()
    assert near(frame[40, 40], (40, 80, 160)) and near(frame[1040, 1880], (40, 80, 160)), "the picture, at the corners"
    assert near(frame[540, 960], (230, 120, 20)), "the layer, in the middle"
    # A scene on Background that becomes a layer is rendered again in place, and its clip moves to Characters
    place, _ = pl.save_scene3d(p, shot(robot, 1, name="Pip in the park"))
    run_job(client, slug, action="editor_scene3d", asset=place, quality="draft")
    doc = pl.load_document(p)
    assert doc["assets"][place]["file"].endswith(".mp4") and doc["assets"][place]["alpha"] is False
    doc["clips"].append({"id": "park", "track": "bg", "asset": place, "start": 30, "len": 30})
    assert client.put(f"/api/projects/{slug}/editor", json={"doc": doc, "rev": doc["rev"]}, headers=H).status_code == 200
    pl.save_scene3d(p, shot(robot, 1, name="Pip in the park", stage=NOWHERE), place)
    assert shown(client, slug)["scenes3d"][place]["state"] == "stale"
    run_job(client, slug, action="editor_scene3d", asset=place, quality="draft")
    doc = pl.load_document(p)
    moved = next(c for c in doc["clips"] if c["id"] == "park")
    assert doc["assets"][place]["alpha"] is True and doc["assets"][place]["file"].endswith(".webm")
    assert (moved["track"], moved["start"], moved["len"]) == ("char", 30, 30) and {k: moved[k] for k in pl.LAYER_POSE} == pl.LAYER_POSE
    assert shown(client, slug)["scenes3d"][place]["state"] == "rendered", "found on Characters"
    # A layer that got longer runs up to the next layer on Characters, and no further
    pl.save_scene3d(p, shot(robot, 2, stage=NOWHERE), sid)
    run_job(client, slug, action="editor_scene3d", asset=sid, quality="draft")
    doc = pl.load_document(p)
    first = next(c for c in doc["clips"] if c["id"] == "layer")
    assert doc["assets"][sid]["frames"] == 60 and (first["start"], first["len"]) == (0, 30), "the layer at 1 s is in its way"


@needs_ffmpeg
def test_the_assistant_looks_at_a_layer_and_its_render_goes_on_characters(client, fakes, on, quick, blender, monkeypatch):
    slug, p = animation(client, "A layer by the Assistant")
    robot = character(client, slug)
    out = write(slug, robot, stage=NOWHERE)
    sid = out["asset"]
    assert out["layer"].startswith("no place") and "none" in refused(slug, robot, stage={"kit": "nowhere"}), "the kits are named"
    monkeypatch.setattr(pl, "all_costs", lambda: pl.load_costs(p))   # (this video's recorded renders only)
    fake = claude_answers(monkeypatch,
                          FakeResponse(use("look_at_scene3d", "tu1", project="", asset=sid, seconds=[0]), stop="tool_use"),
                          FakeResponse(say("Pip stands on nothing, as a layer should.")),
                          render("tu2", sid, quality="draft", place_at=4), FakeResponse(say("The draft is over your background.")),
                          render("tu3", sid, place_at=4), FakeResponse(say("Not now, then.")))
    tid = new_thread(client, slug)
    ask(client, tid, "How does the layer look?", slug)
    data, captions, _images = blocks_of(fake.requests[1]["messages"][-1]["content"][0]["content"])
    assert captions == ["Pip waves at 0 s of 1 s (a rough draft frame; white is where the layer is clear)"] and "layer" in data
    r = client.post(f"/api/assistant/threads/{tid}/messages?project={slug}", headers=H,
                    json={"text": "Render a draft and put it at 4 s", "context": {}})
    wait(client, r.get_json()["job"]["id"])
    result = result_of(fake, 3)
    assert result["status"] == "done", result
    assert result["placed"] == "“Pip waves” placed at 4.0 s on Characters, over what is on Background there"
    [clip] = [c for c in pl.load_document(p)["clips"] if c.get("asset") == sid]
    assert (clip["track"], clip["start"], clip["len"]) == ("char", 120, 30) and {k: clip[k] for k in pl.LAYER_POSE} == pl.LAYER_POSE
    # A render that waits on its card says where the layer's clip will go
    monkeypatch.setattr(pl, "SCENE3D_CARD_MINUTES", 0)
    card = card_of(ask(client, tid, "Now the final", slug))
    assert card["then"].endswith("(free). Then placed on Characters, over the Background, at 4 s")


def test_a_storyboard_beat_keeps_its_background_under_a_layer(client, fakes, on, blender):
    slug, p = animation(client, "A cartoon over pictures")
    robot = character(client, slug)
    sky = upload(client, slug, png_bytes(), "sky.png", name="Sky").get_json()["asset"]
    pip = member("Pip", robot)
    stages = {"nowhere": NOWHERE, "park": {"kit": "park", "seed": 3}}

    def beat(stage: str, **more) -> dict:
        return dict({"seconds": 2, "scene3d": {"stage": stage, "cast": [pip], "camera": {"frame": "wide", "on": ["Pip"]}}}, **more)

    said = tool_error(slug, "storyboard", project="", beats=[beat("nowhere", characters=[{"asset": sky}])], stages=stages)
    assert "Beat 1's 3D shot is a layer over its background: leave out characters" in said
    said = tool_error(slug, "storyboard", project="", beats=[beat("park", background={"asset": sky})], stages=stages)
    assert "leave out background" in said and "Only a shot with no place (stage.kit none) goes over a background" in said
    out = tool(slug, "storyboard", project="", beats=[beat("nowhere", background={"asset": sky}, camera="push_in")], stages=stages)
    sid = out["beats"][0]["scene3d"]
    [under] = [c for c in pl.load_document(p)["clips"] if c["track"] == "bg"]
    assert (under["asset"], under["start"], under["len"]) == (sky, 0, 60) and under["kfs"], "the picture, with the camera's move over it"
    assert out["to_make"][-1] == {"action": "editor_scene3d", "scene": 0,
                                  "options": {"asset": sid, "quality": "final", "place_at": 0.0}}
    assert shown(client, slug)["scenes3d"][sid]["set"] == "no place: a layer over the edit's background"


@needs_blender
@needs_ffmpeg
def test_the_real_blender_renders_a_layer_clear_around_its_character_with_a_soft_shade(monkeypatch, tmp_path):
    use_blender(monkeypatch, REAL_BLENDER)
    plan, quality = planned(NOWHERE), pl.render_quality("draft", (640, 360))
    made = pl.render_shot(plan, tmp_path, quality)
    assert made["file"].name == "clip.webm" and pl.probe_media(made["file"])["alpha"] is True
    source = compose.FrameSource(made["file"], 0, 640, 360, alpha=True)
    try:
        frame = np.asarray(source.get(10))
    finally:
        source.close()
    alpha = frame[..., 3]
    assert frame.shape == (360, 640, 4) and alpha[:40].max() == 0 and alpha[:, :40].max() == 0, "clear at the edges"
    box = pl.shot_report(plan)["characters"][0]["at"][0]["box"]
    body = alpha[round(box[1] * 360):round(box[3] * 360), round(box[0] * 640):round(box[2] * 640)]
    assert (body == 255).mean() > 0.25, "the character is solid"
    soft = ((alpha > 20) & (alpha < 200)).mean()
    assert 0.005 < soft < 0.2, "a soft patch of shade under it, and no ground"
