"""A final's level and the soft look's finish (TASK-142, docs/HIDEF_PLAN.md): a level's passes reach the builder
and are no reason to call a scene out of date; a finish is given to the builder only when it is not the classic
one, is part of what a render is kept by, and a scene rendered before is out of date only when its look changed;
both are chosen in Settings and kept in range. The run of Blender is a stand-in, except in the last test, where
the real one renders a frame in each finish."""
from __future__ import annotations

import pytest
from PIL import Image

import pipeline as pl
from helpers import H, REAL_BLENDER, fake_blender, needs_blender, run_job
from test_scene3d import ROBOT, WIDE, one_second, use_blender
from test_scene3d_edit import blender, estimate, scene, shot, shown   # noqa: F401 (blender is a fixture)

OTHERS = [k for k in pl.FINISHES if k != "classic"]   # every finish but the look as it was
CHANGED = "the soft look's finish was changed in Settings after it was rendered"


def settings(client, **values) -> None:
    r = client.put("/api/settings", json=values, headers=H)
    assert r.status_code == 200, r.get_json()


def test_the_classic_finish_gives_the_builder_what_it_always_had(monkeypatch, tmp_path):
    use_blender(monkeypatch, fake_blender(tmp_path / "stand-in"))
    assert pl.SCENE3D_FINISH == "classic" and pl.SCENE3D_LEVEL == "standard" and pl.FINISHES["classic"] == {}
    assert OTHERS and set(pl.FINISH_NAMES) == set(pl.FINISHES) and all(pl.FINISHES[k] for k in OTHERS)
    plan = one_second()
    assert "finish" not in plan and set(pl.builder_plan(plan)) == {"fps", "frames", "stage", "cast", "camera", "look"}
    assert pl.soft_finish("soft") == {} and pl.soft_finish("toon") == {}
    draft, keys = pl.render_quality("draft", WIDE), {}
    keys["classic"] = pl.shot_key(plan, draft)
    for name in OTHERS:   # another finish: the builder is given it by name with what it sets, and it is another render
        monkeypatch.setenv("SCENE3D_FINISH", name)
        pl.configure()
        other = one_second()
        assert other["finish"] == {"name": name, **pl.FINISHES[name]} == pl.builder_plan(other)["finish"]
        assert {k: v for k, v in other.items() if k != "finish"} == plan, "nothing else of the plan changes"
        keys[name] = pl.shot_key(other, draft)
        assert "finish" not in one_second(look="toon"), "the toon look has no finish"
        assert pl.shot_key(one_second(look="toon"), draft) not in keys.values()
    assert len(set(keys.values())) == len(keys)
    monkeypatch.setenv("SCENE3D_FINISH", "glossy")
    pl.configure()
    assert any("SCENE3D_FINISH is 'glossy'" in problem for problem in pl.settings_problems())
    assert "finish" not in one_second(), "an unknown finish is said as the setting's mistake, and renders as the classic one"


def test_a_finals_level_gives_the_builder_its_passes(client, fakes, blender):
    slug, p, _robot, sid = scene(client, "A final's level")
    choices = client.get("/api/status").get_json()["scene3d_choices"]
    assert choices == {"finishes": [[k, pl.FINISH_NAMES[k]] for k in pl.FINISHES], "high": pl.HIGH_SAMPLES, "base": pl.PASS_BASE} and pl.HIGH_SAMPLES > 16
    run_job(client, slug, action="editor_scene3d", asset=sid)
    assert blender.plans[-1]["samples"] == 16 and blender.plans[-1]["size"] == [1920, 1080] and "finish" not in blender.plans[-1]
    state = shown(client, slug)["scenes3d"][sid]
    assert (state["state"], state["quality"], state["samples"], state["level"]) == ("rendered", "final", 16, "standard")
    assert state["final"] == {"level": "standard", "samples": 16}
    # High is chosen in Settings: a final then has its passes; a draft is as rough as it was
    settings(client, SCENE3D_LEVEL="high")
    assert pl.render_quality("final", WIDE) == {"kind": "final", "size": [1920, 1080], "samples": pl.HIGH_SAMPLES, "step": 1, "level": "high"}
    assert pl.render_quality("draft", WIDE) == {"kind": "draft", "size": [640, 360], "samples": 4, "step": 1}
    # The scene rendered before is not out of date (a level is no part of its look); what a final would be now is said
    state = shown(client, slug)["scenes3d"][sid]
    assert (state["state"], state["why"], state["samples"], state["level"]) == ("rendered", "", 16, "standard")
    assert state["final"] == {"level": "high", "samples": pl.HIGH_SAMPLES}
    e = estimate(client, slug, sid).get_json()
    assert (e["frames"], e["of"]) == (30, 30), "its passes are part of what a render is kept by: Render again renders"
    done = run_job(client, slug, action="editor_scene3d", asset=sid)
    assert blender.plans[-1]["samples"] == pl.HIGH_SAMPLES and blender.runs == [30, 30]
    assert any("Rendered the High final of the 3D scene “Pip waves”: 30 frames at 1920×1080" in line for line in done["lines"])
    state = shown(client, slug)["scenes3d"][sid]
    assert (state["state"], state["samples"], state["level"]) == ("rendered", pl.HIGH_SAMPLES, "high")
    assert pl.read_scene3d(p, sid)["render"]["level"] == "high"
    assert estimate(client, slug, sid).get_json()["frames"] == 0, "rendered at this level: nothing is left to render"
    # Standard's own passes above High's: a High final never has fewer
    settings(client, SCENE3D_SAMPLES=64)
    assert pl.render_quality("final", WIDE)["samples"] == max(64, pl.HIGH_SAMPLES)
    settings(client, SCENE3D_LEVEL="standard", SCENE3D_SAMPLES=16)
    assert pl.render_quality("final", WIDE) == {"kind": "final", "size": [1920, 1080], "samples": 16, "step": 1}
    assert shown(client, slug)["scenes3d"][sid]["state"] == "rendered", "and back: still not out of date"
    for key, value in (("SCENE3D_LEVEL", "best"), ("SCENE3D_FINISH", "glossy")):
        r = client.put("/api/settings", json={key: value}, headers=H)
        assert r.status_code == 400 and key in r.get_json()["error"], (key, r.get_json())
    assert (pl.SCENE3D_LEVEL, pl.SCENE3D_FINISH) == ("standard", "classic")


def test_a_render_at_a_larger_size_has_the_passes_of_the_scenes_own_clip(client, fakes, blender):
    """An export shows what the edit shows: a final's level chosen in Settings does not orphan a scene's render at
    1440p, and that render follows the scene when the scene itself is rendered again at the new level."""
    slug, p, _robot, sid = scene(client, "A level and a larger size")
    big = (2560, 1440)
    at_size = lambda: pl.sized_scene(p, pl.load_document(p), sid, big)   # noqa: E731
    run_job(client, slug, action="editor_scene3d", asset=sid)
    assert (at_size()["state"], at_size()["frames"]) == ("todo", 30)
    pl.render_sized(p, sid, big)
    assert (blender.plans[-1]["size"], blender.plans[-1]["samples"]) == ([2560, 1440], 16) and at_size()["state"] == "rendered"
    # High is chosen, and Standard's passes changed: the scene in the edit is as it was, so its render at the size is still its picture
    settings(client, SCENE3D_LEVEL="high", SCENE3D_SAMPLES=24)
    assert at_size()["state"] == "rendered" and len(blender.runs) == 2
    # The scene itself rendered again (a High final now): its render at the size is to be made, with those passes
    run_job(client, slug, action="editor_scene3d", asset=sid)
    assert blender.plans[-1]["samples"] == pl.HIGH_SAMPLES and (at_size()["state"], at_size()["frames"]) == ("todo", 30)
    pl.render_sized(p, sid, big)
    assert (blender.plans[-1]["size"], blender.plans[-1]["samples"]) == ([2560, 1440], pl.HIGH_SAMPLES)
    settings(client, SCENE3D_LEVEL="standard", SCENE3D_SAMPLES=16)
    assert at_size()["state"] == "rendered", "Standard chosen again: the High scene and its High render at the size stay"
    # A draft in the edit: its render at a size is a final as the settings say now
    settings(client, SCENE3D_SAMPLES=8)
    run_job(client, slug, action="editor_scene3d", asset=sid, quality="draft")
    assert pl.read_scene3d(p, sid)["render"]["quality"] == "draft"
    pl.render_sized(p, sid, big)
    assert (blender.plans[-1]["size"], blender.plans[-1]["samples"]) == ([2560, 1440], 8)


def test_a_scene_rendered_before_is_out_of_date_only_when_its_look_changed(client, fakes, blender):
    slug, p, robot, sid = scene(client, "A finish chosen")
    toon, _plan = pl.save_scene3d(p, shot(robot, name="Pip in ink", look="toon"))
    for one in (sid, toon):
        run_job(client, slug, action="editor_scene3d", asset=one)
    assert "finish" not in pl.read_scene3d(p, sid)["render"] and all("finish" not in plan for plan in blender.plans)
    # Its level, its passes, every second frame: none is its look
    settings(client, SCENE3D_LEVEL="high", SCENE3D_SAMPLES=8, SCENE3D_STEP=2)
    assert [shown(client, slug)["scenes3d"][one]["state"] for one in (sid, toon)] == ["rendered", "rendered"]
    settings(client, SCENE3D_LEVEL="standard", SCENE3D_SAMPLES=16, SCENE3D_STEP=1)
    name = OTHERS[0]
    settings(client, SCENE3D_FINISH=name)
    # Another finish is chosen: the soft scene's clip stays as it is and is out of date, with why; the toon one is not
    states = shown(client, slug)["scenes3d"]
    assert (states[sid]["state"], states[sid]["why"]) == ("stale", CHANGED)
    assert (states[toon]["state"], states[toon]["why"]) == ("rendered", "")
    before = pl.load_document(p)["assets"][sid]["file"]
    assert estimate(client, slug, sid).get_json()["frames"] == 30 and estimate(client, slug, toon).get_json()["frames"] == 0
    # Rendered again: the builder is given the finish, and the scene shows it
    run_job(client, slug, action="editor_scene3d", asset=sid)
    assert blender.plans[-1]["finish"] == {"name": name, **pl.FINISHES[name]} and blender.plans[-1]["look"] == "soft"
    assert pl.read_scene3d(p, sid)["render"]["finish"] == {"name": name, **pl.FINISHES[name]}
    assert pl.load_document(p)["assets"][sid]["file"] != before
    state = shown(client, slug)["scenes3d"][sid]
    assert (state["state"], state["why"]) == ("rendered", "")
    runs = len(blender.runs)
    run_job(client, slug, action="editor_scene3d", asset=toon)
    assert len(blender.runs) == runs, "the toon scene is as it was rendered: nothing is rendered"
    # Back to the classic finish: the scene rendered in the other one is out of date in its turn
    settings(client, SCENE3D_FINISH="classic")
    state = shown(client, slug)["scenes3d"][sid]
    assert (state["state"], state["why"]) == ("stale", CHANGED)
    # A change to the shot itself is said first, as before
    pl.save_scene3d(p, shot(robot, camera={"frame": "close", "on": ["Pip"]}), sid)
    assert shown(client, slug)["scenes3d"][sid]["why"] == "its camera was changed after it was rendered"


def test_the_first_high_final_is_estimated_from_the_standard_ones():
    done = [{"task": "scene3d", "frames": 150, "seconds": 120.0, "size": [1920, 1080], "samples": 16},
            {"task": "scene3d", "frames": 50, "seconds": 60.0, "size": [1920, 1080], "samples": 16},
            {"task": "scene3d", "frames": 150, "seconds": 30.0, "size": [640, 360], "samples": 4}]
    assert pl.frame_seconds([1920, 1080], 16, done) == pytest.approx(0.9)
    # No render at 48 passes is recorded yet: by the passes of the nearest that are (16, not a draft's 4), at that
    # size; a frame's time is that of its passes and of a few more (measured: not three times the time, 2.3 times)
    more = (48 + pl.PASS_BASE) / (16 + pl.PASS_BASE)
    assert 2 < more < 2.5 and pl.frame_seconds([1920, 1080], 48, done) == pytest.approx(0.9 * more)
    assert pl.frame_seconds([2560, 1440], 48, done) == pytest.approx(0.9 * more * 16 / 9)
    assert pl.frame_seconds([1920, 1080], 6, done) == pytest.approx(0.2 * 9 * (6 + pl.PASS_BASE) / (4 + pl.PASS_BASE)), "nearer a draft's passes: from the drafts"
    # Once one is recorded, its own time counts
    done.append({"task": "scene3d", "frames": 30, "seconds": 150.0, "size": [1920, 1080], "samples": 48})
    assert pl.frame_seconds([1920, 1080], 48, done) == pytest.approx(5.0)
    assert pl.frame_seconds([1920, 1080], 48, []) == 3.0, "nothing recorded: the guess, by pixels and passes"


@needs_blender
def test_the_real_blender_renders_a_frame_in_each_finish(monkeypatch, tmp_path):
    """Every finish is one this Blender can make: each of its settings is set by a name the renderer has (the
    builder says the ones it could not set), and its frame is not the classic one's."""
    use_blender(monkeypatch, REAL_BLENDER)
    monkeypatch.setenv("PROJECTS_DIR", str(tmp_path / "projects"))
    pl.configure()
    said, run = [], pl.run_blender

    def heard(*a, **k):
        said.append(run(*a, **k))
        return said[-1]

    monkeypatch.setattr(pl, "run_blender", heard)
    quality, frames = {"kind": "draft", "size": [480, 270], "samples": 8, "step": 1}, {}
    for name in pl.FINISHES:
        monkeypatch.setenv("SCENE3D_FINISH", name)
        pl.configure()
        plan = pl.plan_shot(pl.clean_shot(dict(scene3d_shot(), seconds=1), ROBOT), ROBOT, (480, 270))
        [still] = pl.render_stills(plan, tmp_path / "work", quality, [15])
        with Image.open(still) as img:
            frames[name] = img.convert("RGB").copy()
        assert frames[name].size == (480, 270) and len(frames[name].getcolors(1 << 20) or range(999)) > 200, name
    for name in OTHERS:
        assert pl.apart(frames["classic"], frames[name]) > 4, f"the {name} finish renders the classic picture"
    # A sunset's set has a disc called "sun" beside the light: a finish changes the light, and renders there too
    plan = pl.plan_shot(pl.clean_shot(dict(scene3d_shot(), stage={"kit": "beach", "time": "sunset", "seed": 1}), ROBOT), ROBOT, (480, 270))
    assert plan["finish"]["name"] == OTHERS[-1]
    with Image.open(pl.render_stills(plan, tmp_path / "work", quality, [15])[0]) as img:
        assert img.size == (480, 270)
    assert not [line for text in said for line in text.splitlines() if line.startswith("MVG unset")], "a setting this Blender lacks"


def scene3d_shot() -> dict:
    """A close shot of the sample robot in a room: walls, a floor and a character near the camera."""
    return {"name": "Mo in class", "stage": {"kit": "classroom", "seed": 2},
            "cast": [{"name": "Mo", "model": "robot", "colour": "#3380ff", "at": ["centre", "front"]}], "seconds": 1,
            "camera": {"frame": "medium", "on": ["Mo"]}, "acts": [{"who": "Mo", "at": 0, "clip": "Wave"}]}
