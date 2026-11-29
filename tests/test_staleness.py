"""render.json records what the video and thumbnail were made from, so the web UI can say what changed since."""
from __future__ import annotations

import os

import pipeline as pl
from helpers import H, new_project, png_bytes, project


def rendered_project(client):
    """A project whose narration, visuals, final video and thumbnail exist (as stand-in files) and are recorded."""
    slug, P = new_project(client)
    script = project(client, slug)["script"]
    (P / "audio").mkdir()
    (P / "assets").mkdir()
    manifest = []
    for k, s in enumerate(script["scenes"]):
        f = pl.audio_files(P, k)
        f["mp3"].write_bytes(f"audio {k}".encode())
        f["txt"].write_text(s["narration"].strip(), encoding="utf-8")
        img = P / "assets" / f"scene_{k:02d}.png"
        img.write_bytes(png_bytes((k * 40, 90, 200)))
        manifest.append({"kind": "image", "id": f"fake:{k}", "credit": "", "source": "nasa", "query": "q",
                         "url": "", "path": str(img)})
    pl.save_json(P / "assets.json", manifest)
    (P / "final.mp4").write_bytes(b"video")
    (P / "thumbnail.jpg").write_bytes(b"thumb")
    pl.save_render_record(P, "video", pl.video_inputs(P, script))
    pl.save_render_record(P, "thumbnail", pl.thumbnail_inputs(P, script))
    return slug, P


def save(client, slug, script, origin=None):
    body = {"script": script} if origin is None else {"script": script, "origin": origin}
    r = client.put(f"/api/projects/{slug}/script", json=body, headers=H)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def test_a_fresh_render_is_ready_and_each_change_is_named(client, fakes):
    slug, P = rendered_project(client)
    p = project(client, slug)
    assert (p["video"], p["video_changes"], p["thumbnail_outdated"]) == ("ready", [], False)

    script = p["script"]
    script["scenes"][1]["callout"] = {"text": "4 cm a year", "anchor": "number"}
    p = save(client, slug, script)
    assert p["video"] == "outdated" and p["video_changes"] == ["On-screen text changed (scene 2)"]
    assert not p["thumbnail_outdated"], "on-screen text is not part of the thumbnail"

    os.environ["CROSSFADE"] = "1.0"
    pl.configure()
    assert project(client, slug)["video_changes"] == ["On-screen text changed (scene 2)", "Transition length changed"]
    os.environ["CALLOUTS"] = "false"
    pl.configure()
    assert "On-screen text was switched off" in project(client, slug)["video_changes"]


def test_reordering_scenes_and_swapping_a_visual_are_named(client, fakes):
    slug, P = rendered_project(client)
    script = project(client, slug)["script"]
    s = script["scenes"]
    p = save(client, slug, dict(script, scenes=[s[1], s[0], s[2], s[3]]), origin=[1, 0, 2, 3])
    assert p["video"] == "outdated" and p["video_changes"] == ["Scenes were reordered"]

    p = save(client, slug, dict(script, scenes=s), origin=[1, 0, 2, 3])   # and back again
    assert p["video"] == "ready", p["video_changes"]
    (P / "assets" / "scene_02.png").write_bytes(png_bytes((1, 2, 3)))   # a new picture for scene 3
    os.utime(P / "assets" / "scene_02.png", ns=(1, 1))
    assert project(client, slug)["video_changes"] == ["Visuals changed (scene 3)"]


def test_a_scenes_number_of_visuals_is_part_of_the_video(client, fakes):
    slug, P = rendered_project(client)
    script = project(client, slug)["script"]
    script["scenes"][2]["shots"] = 2
    p = save(client, slug, script)
    assert p["video"] == "outdated" and p["video_changes"] == ["Visuals changed (scene 3)"]
    del script["scenes"][2]["shots"]
    assert save(client, slug, script)["video"] == "ready"


def test_the_thumbnail_names_its_own_changes(client, fakes):
    slug, P = rendered_project(client)
    script = project(client, slug)["script"]
    p = save(client, slug, dict(script, thumbnail_text="NEW WORDS"))
    assert p["thumbnail_outdated"] and p["thumbnail_changes"] == ["Thumbnail text changed"]
    assert p["video"] == "ready", "the thumbnail text is not part of the video"
    p = save(client, slug, dict(script, thumbnail_text="NEW WORDS", thumbnail_scene=2))
    assert p["thumbnail_changes"] == ["Thumbnail text changed", "Background scene changed"]


def test_projects_rendered_before_the_record_keep_the_file_time_check(client, fakes):
    slug, P = rendered_project(client)
    (P / pl.RENDER_RECORD).unlink()
    p = project(client, slug)
    assert p["video"] == "ready" and p["video_changes"] == [] and p["thumbnail_changes"] == []


def test_scene_count_and_narration_changes_are_described():
    def inputs(*narrations, music=None):
        return {"scenes": [{"narration": n, "audio": [1, 1], "visual": ["v", None, []], "callout": None}
                           for n in narrations],
                "settings": {"crossfade": 0.5, "voice_tone": "soft", "music": music, "music_volume": 0.1,
                             "music_ducking": True, "callouts": True, "shot_seconds": 0, "renderer": 2}}
    old = inputs("a", "b", "c")
    assert pl.video_changes(old, inputs("a", "b")) == ["Scenes were added or removed (3 then, 2 now)"]
    assert pl.video_changes(old, inputs("a", "x", "y")) == ["Narration changed (scenes 2, 3)"]
    assert pl.video_changes(old, inputs("a", "b", "c", music=["bed.mp3", [1, 2]])) == ["Music track changed"]
    assert pl.video_changes(old, inputs("a", "b", "c")) == []
    # A video rendered before Automatic filled scenes with visuals says so (re-rendering may add some)
    now = inputs("a", "b", "c")
    now["settings"]["automatic_visuals"] = pl.AUTOMATIC_VISUALS
    assert pl.video_changes(old, now) == [pl.SETTING_CHANGES["automatic_visuals"]]
