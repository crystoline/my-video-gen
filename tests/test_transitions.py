"""Transitions per scene: the default (TRANSITION), each scene's own, rendering, joining and the render record."""
from __future__ import annotations

import pipeline as pl
from helpers import H, needs_ffmpeg, project
from test_render import clip, frame_psnr
from test_shots import solid
from test_staleness import rendered_project, save


def test_each_scene_appears_with_its_own_transition_or_the_default(monkeypatch):
    monkeypatch.setattr(pl, "ffmpeg_has_filter", lambda name: True)
    monkeypatch.setattr(pl, "ffmpeg_filter_has_option", lambda name, option: option != "zoomin")   # an older FFmpeg
    # The first scene's own transition is ignored: nothing comes before it
    scenes = [{"transition": "wipeleft"}, {}, {"transition": "cut"}, {"transition": "zoomin"}, {"transition": "spin"}]
    assert pl.scene_joins(scenes, 5) == [{"effect": "fade", "frames": 15}, {"effect": "cut", "frames": 0},
                                         {"effect": "fade", "frames": 15}, {"effect": "fade", "frames": 15}]
    monkeypatch.setattr(pl, "TRANSITION", "fadeblack")
    assert [j["effect"] for j in pl.scene_joins(scenes, 5)] == ["fadeblack", "cut", "fade", "fadeblack"]
    monkeypatch.setattr(pl, "CROSSFADE", 0)   # length 0: every scene cuts
    assert pl.scene_joins(scenes, 5) == [{"effect": "cut", "frames": 0}] * 4
    assert pl.scene_joins(None, 1) == []


@needs_ffmpeg
def test_cuts_and_other_transitions_join_quickly_and_exactly(tmp_path, monkeypatch):
    logs = []
    monkeypatch.setattr(pl, "LOG_HOOKS", [logs.append])
    (tmp_path / "assets").mkdir()
    assets = [clip(tmp_path / "assets" / f"scene_{k:02d}.mp4", p)
              for k, p in enumerate(("testsrc2", "testsrc", "smptebars", "testsrc2"))]
    timeline = [{"frames": f, "duration": f / pl.FPS} for f in (61, 47, 75, 52)]
    scenes = [{}, {"transition": "cut"}, {"transition": "wipeleft"}, {}]
    joins = pl.render_segments(tmp_path, timeline, assets, scenes=scenes)
    assert [j["effect"] for j in joins] == ["cut", "wipeleft", "fade"]
    seg = tmp_path / "segments"
    # A scene is rendered longer only by its transition into the next one; a cut needs no extra frames
    assert [pl.video_frames(seg / f"seg_{k:02d}.mp4") for k in range(4)] == [61, 47 + 15, 75 + 15, 52]
    fast, slow = tmp_path / "fast.mp4", tmp_path / "slow.mp4"
    pl.join_segments(seg, timeline, joins, fast)
    pl._join_chain(seg, timeline, joins, slow)
    total = sum(t["frames"] for t in timeline)
    assert pl.video_frames(fast) == pl.video_frames(slow) == total
    assert any("2 of 2 transitions re-made" in line for line in logs) and not any("slow way" in line for line in logs)
    assert min(frame_psnr(fast, slow)) > 30
    assert not pl.join_needed(seg, timeline, fast, joins)

    # Another effect of the same length renders no scene again and re-makes only that transition
    logs.clear()
    scenes[2] = {"transition": "slideleft"}
    joins = pl.render_segments(tmp_path, timeline, assets, scenes=scenes)
    assert not any("Rendering scene" in line or "re-rendering" in line for line in logs), logs
    assert pl.join_needed(seg, timeline, fast, joins)
    pl.join_segments(seg, timeline, joins, fast)
    assert any("1 of 2 transitions re-made" in line for line in logs) and pl.video_frames(fast) == total
    assert not pl.join_needed(seg, timeline, fast, joins)


def side_color(video, t, left: bool) -> tuple:
    """The average colour of the left or right quarter of a frame."""
    crop = "crop=iw/4:ih:0:0" if left else "crop=iw/4:ih:iw*3/4:0"
    raw = pl.subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(video), "-frames:v", "1",
                             "-vf", f"{crop},scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                            capture_output=True).stdout
    return tuple(raw[:3])


@needs_ffmpeg
def test_the_chosen_effect_is_what_the_viewer_sees(tmp_path):
    (tmp_path / "assets").mkdir()
    red = solid(tmp_path / "assets" / "scene_00.png", (220, 30, 30))
    blue = solid(tmp_path / "assets" / "scene_01.png", (30, 30, 220))
    timeline = [{"frames": 30, "duration": 1.0}, {"frames": 30, "duration": 1.0}]

    def halfway(transition):
        joins = pl.render_segments(tmp_path, timeline, [red, blue], size=(320, 180),
                                   scenes=[{}, {"transition": transition}])
        out = tmp_path / f"{transition}.mp4"
        pl.join_segments(tmp_path / "segments", timeline, joins, out)
        assert pl.video_frames(out) == 60
        t = (30 + 7) / pl.FPS   # halfway through the half-second transition, which starts with scene 2
        return side_color(out, t, True), side_color(out, t, False)

    left, right = halfway("wipeleft")
    assert abs(left[0] - right[0]) > 100, (left, right)          # one side still red, the other already blue
    left, right = halfway("fade")
    assert abs(left[0] - right[0]) < 30 and 60 < left[0] < 190   # the whole picture is a blend of both
    left, right = halfway("cut")
    assert left[2] > 150 and right[2] > 150 and left[0] < 90     # scene 2 from its first frame


def test_scene_transitions_are_checked_saved_and_named_as_changes(client, fakes):
    slug, P = rendered_project(client)
    script = project(client, slug)["script"]
    for bad in ("spin", 3, ["fade"]):
        script["scenes"][1]["transition"] = bad
        r = client.put(f"/api/projects/{slug}/script", headers=H, json={"script": script})
        assert r.status_code == 400 and "transition" in r.get_json()["error"], bad
    script["scenes"][1]["transition"] = "fadeblack"
    p = save(client, slug, script)
    assert p["script"]["scenes"][1]["transition"] == "fadeblack" and "transition" not in p["script"]["scenes"][2]
    assert p["video"] == "outdated" and p["video_changes"] == ["Transition changed (scene 2)"]
    script["scenes"][1]["transition"] = None
    assert save(client, slug, script)["video"] == "ready"

    # The default comes from Settings, which accept only known transitions
    assert client.put("/api/settings", headers=H, json={"TRANSITION": "spin"}).status_code == 400
    assert client.put("/api/settings", headers=H, json={"TRANSITION": "fadewhite"}).status_code == 200
    assert pl.TRANSITION == "fadewhite" and project(client, slug)["video_changes"] == ["Default transition changed"]
    status = client.get("/api/status").get_json()
    assert status["settings"]["TRANSITION"] == "fadewhite" and ["cut", "Cut"] in status["transitions"]


def test_renders_recorded_before_transitions_could_vary_stay_current():
    def inputs(**settings):
        return {"scenes": [{"narration": "a", "audio": [1, 1], "visual": ["v", None, []], "callout": None}],
                "settings": dict({"crossfade": 0.5, "voice_tone": "soft", "music": None, "music_volume": 0.1,
                                  "music_ducking": True, "callouts": True, "shot_seconds": 0, "renderer": 2}, **settings)}
    assert pl.video_changes(inputs(), inputs(transition="fade")) == []
    assert pl.video_changes(inputs(), inputs(transition="cut")) == ["Default transition changed"]
