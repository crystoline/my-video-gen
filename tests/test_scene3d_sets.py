"""Sets and looks of a 3D shot (TASK-123): more kits and items, the time of day, a picture of the edit standing
behind the stage, and the toon look. The sets, the light and the backdrop's place are arithmetic; the app's flow runs
with the stand-in Blender of test_scene3d_edit; one test renders five small frames with the real one and reads their
pixels."""
from __future__ import annotations

import json
import math
from collections import Counter

import pytest
from PIL import Image

import pipeline as pl
import webui as wu
from helpers import H, REAL_BLENDER, needs_blender, needs_ffmpeg, png_bytes, run_job
from test_assistant import on, tool, tool_error   # noqa: F401 (on is a fixture)
from test_editor import upload
from test_editor_ui import animation
from test_scene3d import ROBOT, use_blender
from test_scene3d_assistant import refused
from test_scene3d_edit import blender, character, shot, shown   # noqa: F401 (blender is a fixture)
from test_scene3d_storyboard import beat, member

WIDE = (1920, 1080)
PIP = {"name": "Pip", "model": "robot", "at": ["centre", "front"]}


def pieces(kit: str, upright: bool = False, **stage) -> dict:
    return pl.set_pieces({"kit": kit, "seed": 3, "items": [], **stage}, upright)


SMALL = ("patch", "grass", "pebble", "shell", "floor")   # what lies on the ground around the cast (TASK-136)


def kinds(built: dict, small: bool = False) -> Counter:
    """How many of each kind a set has: its scenery, or (small) what lies on the ground around the cast."""
    return Counter(item["kind"] for item in built["items"] if (item["kind"] in SMALL or item["y"] < 6.3 and item["kind"] == "flowers") == small)


def test_every_kit_builds_a_set_and_the_older_ones_lay_out_as_before():
    day = {"sun": 3.4, "lean": 50, "turn": 35, "colour": "#ffffff", "fill": 0.4}
    for kit in pl.KITS:
        built = pieces(kit)
        assert built["kit"] == kit and built["ground"].startswith("#") and built["sky"] == pl.KIT_LOOKS[kit]["sky"]
        assert built["light"] == dict(day, ambient={"space": "#5d6480", "space_station": "#9aa6c4"}.get(kit)), "a dark sky lights nothing: space has a light of its own"
    # A seed's layout is the same as before this task: shots of a place already made keep their scenery
    park = pieces("park")
    assert park["items"][0] == {"kind": "tree", "x": 14.02, "y": 12.73, "size": 1.08, "turn": 127}
    assert kinds(park) == {"tree": 9, "bush": 8, "rock": 3, "cloud": 4} and (park["hills"], park["road"]) == ("#3f8a34", None)
    assert kinds(pieces("room")) == {} and pieces("room")["walls"] == "#efe3cc"
    assert kinds(pieces("room"), small=True) == {"floor": 1}, "its boards"
    # A street: a road behind the acting area, houses side by side on its far side with a lamp before every other
    # one, and trees behind them (never in one)
    street = pieces("street")
    houses = [i for i in street["items"] if i["kind"] == "house"]
    assert street["road"] == "#5b5e66" and kinds(street) == {"house": 7, "lamp": 3, "tree": 6, "bush": 4, "cloud": 3}
    assert all(h["y"] == 10.4 and h["turn"] == 0 for h in houses)
    assert all(b["x"] - a["x"] > 4.7 for a, b in zip(houses, houses[1:])), "side by side"
    assert all(i["y"] == 9.2 for i in street["items"] if i["kind"] == "lamp")
    assert all(i["y"] >= 12.6 for i in street["items"] if i["kind"] in ("tree", "bush"))
    forest, desert, space = pieces("forest"), pieces("desert"), pieces("space")
    assert kinds(forest)["tree"] == 24 and kinds(forest)["flowers"] == 6
    assert kinds(desert) == {"cactus": 7, "rock": 7, "mountain": 3, "cloud": 2}
    assert all(i["y"] >= 40 for i in desert["items"] if i["kind"] == "mountain"), "far away, as mountains are"
    assert kinds(space) == {"rock": 10, "star": 80, "planet": 1} and space["sky"] == "#060914"
    # Every item stands at a mark: just behind it, or far behind and up as a mountain and a cloud are
    assert set(pl.BEHIND) == set(pl.ITEMS) - {"cloud", "mountain"}
    own = pl.set_pieces({"kit": "plain", "seed": 0, "items": [{"kind": k, "at": ["left", "back"]} for k in pl.ITEMS]}, False)["items"]
    assert [i["kind"] for i in own] == list(pl.ITEMS)
    at = {i["kind"]: i for i in own}
    assert at["table"]["y"] == pytest.approx(4.4 + 1.0) and at["mountain"]["y"] == pytest.approx(4.4 + 36) and at["cloud"]["z"] == 7.5
    with pytest.raises(ValueError) as e:
        pl.clean_shot({"cast": [PIP], "seconds": 2, "stage": {"kit": "park", "items": [{"kind": "piano", "at": ["left", "back"]}]}}, ROBOT)
    assert "stage.items.0.kind: Input should be 'tree', 'bush'" in str(e.value) and "'crate' or 'rocket'" in str(e.value)


def test_a_place_has_a_layout_of_its_own_and_what_a_seed_scattered_stays_where_it_was():
    # (TASK-136) A city, a school, a classroom, a playground, a space station, a farm and a bedroom: each has what
    # makes it that place, where that place has it
    has = {"city": {"building": 7, "tower": 9, "traffic_light": 1, "bus_stop": 1, "car": 2}, "school": {"school": 1, "flagpole": 1},
           "classroom": {"board": 1, "desk": 2, "chair": 2, "bookshelf": 1, "globe": 1, "window": 2}, "playground": {"slide": 1, "swing": 1, "seesaw": 1, "sandbox": 1},
           "space_station": {"viewport": 1, "console": 2, "hatch": 1, "crate": 3}, "farm": {"barn": 1, "silo": 1, "hay": 3, "fence": 11},
           "bedroom": {"bed": 1, "wardrobe": 1, "toybox": 1, "window": 1, "rug": 1}}
    assert set(has) == set(pl.KITS[10:]) and pl.KITS[:10] == ("park", "beach", "snow", "room", "plain", "forest", "desert", "street", "space", "none")
    marks = [((a - 2) * 2.2, y) for a in range(5) for y in (0.0, 2.2, 4.4)]
    for kit, own in has.items():
        built, again, other = pieces(kit), pieces(kit), pl.set_pieces({"kit": kit, "seed": 4, "items": []}, False)
        assert built == again, "a seed lays a place out the same way every time"
        assert {k: kinds(built)[k] for k in own} == own, kit
        # Its layout is the other way round for an odd seed and an even one: two places of a kind
        this, that = ({(i["kind"], i["x"]) for i in b["items"] if i["kind"] in own and i["kind"] not in ("building", "tower", "fence")} for b in (built, other))
        assert that == {(k, -x) for k, x in this}, kit
        # Nothing of it stands where the cast acts, but a rug to stand on and the lines of its floor
        for item in built["items"]:
            if item["kind"] not in ("rug", "floor", "patch") and not item.get("z"):
                assert all(math.hypot(item["x"] - x, item["y"] - y) > 0.55 for x, y in marks), (kit, item)
        assert built["walls"] if pl.KIT_LOOKS[kit].get("inside") else built["walls"] is None
    assert pieces("classroom")["skirting"] == "#b98d5a" and pieces("park")["skirting"] is None
    # A window shows the sky of the shot's time of day
    assert {i["colour"] for i in pieces("bedroom")["items"] if i["kind"] == "window"} == {"#8cc8ff"}
    assert {i["colour"] for i in pieces("bedroom", time="night")["items"] if i["kind"] == "window"} == {"#0f1838"}
    # Small things lie on the ground around the cast, outdoors: near the camera while the scenery is far. None is
    # on a mark, none with a backdrop picture, and what a seed scattered before this task stands where it stood
    park = pieces("park")
    assert kinds(park, small=True) == {"patch": 9, "grass": 26, "flowers": 4, "pebble": 4}
    near = [i for i in park["items"] if i["kind"] in ("grass", "pebble") or i["kind"] == "flowers" and i["y"] < 6.3]
    assert all(-4.4 <= i["y"] <= 6.2 and abs(i["x"]) <= 10.5 for i in near)
    assert all(math.hypot(i["x"] - x, i["y"] - y) > 0.59 for i in near for x, y in marks)
    assert all(i["colour"] != park["ground"] and i["colour"].startswith("#") for i in park["items"] if i["kind"] == "patch")
    assert kinds(pieces("plain"), small=True) == {} and kinds(pieces("none"), small=True) == {}
    assert [i["kind"] for i in pieces("city")["items"] if i["kind"] == "floor"] == ["floor"], "a pavement's slabs"
    # An item of the new kinds stands behind its mark as the older ones do
    own = pl.set_pieces({"kit": "plain", "seed": 0, "items": [{"kind": "rocket", "at": ["left", "back"]}, {"kind": "desk", "at": ["centre", "front"]}]}, False)["items"]
    assert own == [{"kind": "rocket", "x": -2.2, "y": 4.4 + 1.6, "size": 1.0, "turn": 0}, {"kind": "desk", "x": 0.0, "y": 0.9, "size": 1.0, "turn": 0}]


def test_outdoors_the_sky_is_paler_at_the_horizon_and_far_things_are_paler_than_near_ones():
    # (TASK-136) A sky has three colours: the one written for it a little above the horizon, a paler one at the
    # horizon and a deeper one overhead. The air has the horizon's colour, and far scenery takes it on
    day, sunset, night = pieces("park"), pieces("park", time="sunset"), pieces("park", time="night")
    bright = lambda c: sum(int(c[i:i + 2], 16) for i in (1, 3, 5))   # noqa: E731
    for built in (day, sunset, night):
        assert bright(built["horizon"]) > bright(built["sky"]) > bright(built["zenith"]) and built["sky_at"] == 0.18
        assert built["haze"] == {"from": 16.0, "to": 110.0, "most": 0.5, "colour": built["horizon"]}
    assert (sunset["horizon"], sunset["zenith"]) == ("#ffdc8f", "#b56a8e") and (night["horizon"], night["zenith"]) == ("#27356b", "#070b1e")
    own = pieces("park", time="sunset", sky="#223344")
    assert own["sky"] == "#223344" and bright(own["horizon"]) > bright("#223344") > bright(own["zenith"]), "a sky the shot gives has its own tones"
    assert pl.tone_between("#000000", "#ffffff", 0.5) == "#808080" and pl.tone_between("#102030", "#102030", 0.3) == "#102030"
    # Indoors, in space and with nothing behind the cast there is no air and the "sky" is one colour
    for kit in ("room", "plain", "classroom", "bedroom", "space", "space_station", "none"):
        built = pieces(kit)
        assert built["haze"] is None and built["horizon"] == built["zenith"] == built["sky"], kit
    assert pieces("park", backdrop="pic1")["haze"] is None, "a picture is its own air"
    # A low sun stands in a sunset's sky and a moon in a night's, far behind the stage; the Earth, in space's
    assert [i for i in sunset["items"] if i["kind"] == "sun"] == [{"kind": "sun", "x": -26.0, "y": 230.0, "z": 17.0, "size": 1.0}]
    assert [i for i in night["items"] if i["kind"] == "moon"] == [{"kind": "moon", "x": 30.0, "y": 200.0, "z": 26.0, "size": 1.0}]
    assert not [i for i in day["items"] if i["kind"] in ("sun", "moon")]
    assert not [i for i in pieces("room", time="night")["items"] if i["kind"] == "moon"], "none indoors"
    assert not [i for i in pieces("park", time="night", backdrop="pic1")["items"]], "none before a picture"


def test_the_time_of_day_sets_the_light_the_sky_and_the_stars_and_a_look_is_kept():
    day, sunset, night = pieces("park"), pieces("park", time="sunset"), pieces("park", time="night")
    assert pieces("park", time="day") == day, "day is what a set is when nothing is said"
    assert (day["sky"], sunset["sky"], night["sky"]) == ("#7dbcff", "#f7a56c", "#0f1838")
    assert pieces("park", time="night", sky="#223344")["sky"] == "#223344", "a sky the shot gives is kept"
    assert night["light"]["sun"] < sunset["light"]["sun"] < day["light"]["sun"] and sunset["light"]["lean"] > day["light"]["lean"], "a low sun"
    assert (day["light"]["ambient"], night["light"]["ambient"]) == (None, "#46558c"), "a night's sky is too dark to light the set"
    # The same place by day and by night: its scenery stands where it stood, and the stars are out
    assert [i for i in night["items"] if i["kind"] not in ("star", "moon")] == day["items"] and kinds(night)["star"] == 60
    assert all(i["y"] >= 55 and i["z"] >= 6 for i in night["items"] if i["kind"] == "star")
    assert kinds(pieces("room", time="night")) == {} and kinds(pieces("space", time="night"))["star"] == 80, "none indoors; space has its own"

    def cleaned(look="", **stage) -> dict:
        return pl.clean_shot({"cast": [PIP], "seconds": 2, "look": look, "stage": dict({"kit": "park", "seed": 3}, **stage)}, ROBOT)

    assert cleaned()["stage"] == {"kit": "park", "seed": 3, "items": []} and cleaned()["look"] == "soft", "a shot written before this task reads the same"
    assert cleaned(time="")["stage"] == cleaned()["stage"] and cleaned(time="night")["stage"]["time"] == "night"
    assert cleaned("toon")["look"] == "toon"
    for bad, says in ((dict(time="noon"), "stage.time: Input should be 'day', 'sunset' or 'night'"), (dict(look="clay"), "look: Input should be 'soft' or 'toon'")):
        with pytest.raises(ValueError) as e:
            cleaned(**bad)
        assert says in str(e.value)
    # Another time of day or another look is another picture: its clip is not the one kept
    quality = pl.render_quality("draft", WIDE)
    keys = {pl.shot_key(pl.plan_shot(cleaned(look, **stage), ROBOT, WIDE), quality)
            for look, stage in (("", {}), ("toon", {}), ("", {"time": "night"}), ("", {"time": "sunset"}))}
    assert len(keys) == 4
    plan = pl.plan_shot(cleaned("toon", time="night"), ROBOT, WIDE)
    assert plan["look"] == "toon" and plan["stage"]["light"]["sun"] == 1.0
    assert pl.set_words(cleaned()) == "park" and pl.set_words(cleaned("toon", time="night")) == "park at night, toon look"


def test_a_picture_stands_behind_the_stage_in_its_own_shape_and_no_edge_of_it_is_seen(tmp_path):
    hall, other = tmp_path / "hall.png", tmp_path / "elsewhere" / "the same picture.png"
    other.parent.mkdir()
    for file in (hall, other):
        Image.new("RGB", (1600, 900), (200, 40, 160)).save(file)
    pictures = {"pic1": hall}

    def planned(size=WIDE, pictures=pictures, **camera) -> dict:
        data = {"cast": [dict(PIP, at=["left", "front"]), dict(PIP, name="Mo", at=["right", "front"])], "seconds": 2,
                "stage": {"kit": "park", "seed": 3, "backdrop": "pic1"}, "camera": dict({"frame": "wide", "on": ["Pip", "Mo"]}, **camera)}
        return pl.plan_shot(pl.clean_shot(data, ROBOT, pictures), ROBOT, size, pictures=pictures)

    for none in (None, {}, {"pic2": hall}):
        with pytest.raises(ValueError) as e:
            pl.clean_shot({"cast": [PIP], "seconds": 2, "stage": {"backdrop": "pic1"}}, ROBOT, none)
        assert "stage.backdrop: 'pic1' is not a picture of this edit (a backdrop is a still picture in the edit's media" in str(e.value)
    assert "backdrop" not in pl.clean_shot({"cast": [PIP], "seconds": 2, "stage": {"backdrop": ""}}, ROBOT)["stage"]
    for size, camera in ((WIDE, {}), (WIDE, {"frame": "medium"}), (WIDE, {"frame": "close", "on": ["Pip"]}), (WIDE, {"angle": "high", "move": "push_in"}),
                         (WIDE, {"angle": "left", "move": "pan_right"}), (WIDE, {"angle": "low", "move": "pull_back"}),
                         (WIDE, {"angle": "right", "move": "follow", "on": ["Pip"]}), ((1080, 1920), {}), ((1080, 1920), {"angle": "left"})):
        plan = planned(size, **camera)
        stage, b = plan["stage"], plan["stage"]["backdrop"]
        # The picture is the scenery: the kit's own is left out, its ground and its light stay
        assert stage["items"] == [] and (stage["hills"], stage["sea"], stage["walls"], stage["road"]) == (None,) * 4 and stage["ground"] == "#4c9a3a"
        assert b["file"] == str(hall) and b["y"] == pl.BACKDROP_Y and b["w"] / b["h"] == pytest.approx(16 / 9, rel=0.001), "never stretched"
        left, right, top, foot = b["x"] - b["w"] / 2, b["x"] + b["w"] / 2, b["z"] + b["h"] / 2, b["z"] - b["h"] / 2
        assert foot <= 0, "what is too much of it is under the ground"
        # No edge of it above the ground is inside the frame at any moment, so the frame sees no sky beside or over it
        edge = [(x, z) for x in (left, right) for z in (k * top / 40 for k in range(41))] + [(left + k * (right - left) / 40, top) for k in range(41)]
        for frame in sorted({k[0] for k in plan["camera"]["keys"]}):
            place, aim = pl.camera_at(plan["camera"], frame)
            for x, z in edge:
                across, down, far = pl.on_screen(place, aim, plan["camera"]["lens"], size, (x, b["y"], z))
                assert far <= 0 or not (0.002 < across < 0.998 and 0.002 < down < 0.998), (camera, frame, x, z, across, down)
    # The clip is kept by what the picture holds, not by where its file is: the same picture elsewhere is the same
    # clip, another picture is another
    quality = pl.render_quality("draft", WIDE)
    key = pl.shot_key(planned(), quality)
    assert pl.shot_key(planned(pictures={"pic1": other}), quality) == key
    Image.new("RGB", (1600, 900), (20, 40, 160)).save(other)
    assert pl.shot_key(planned(pictures={"pic1": other}), quality) != key


@needs_ffmpeg
def test_the_assistant_sets_a_time_a_look_and_a_backdrop_and_the_scene_follows_its_picture(client, fakes, on, blender):
    slug, p = animation(client, "Sets and looks")
    robot = character(client, slug)
    hall = upload(client, slug, png_bytes((200, 40, 160)), "hall.png", name="Hall").get_json()["asset"]
    # The edit's still pictures are listed, placed or not: each is a backdrop a set may stand in front of
    summary = tool(slug, "editor_summary", project="")
    assert summary["pictures"] == [{"id": hall, "name": "Hall"}]
    defs = {d["name"]: d for d in pl.assist_definitions()}
    stage = defs["scene3d"]["input_schema"]["properties"]["stage"]["properties"]
    assert "day, sunset, night" in stage["time"]["description"] and "editor_summary's pictures" in stage["backdrop"]["description"]
    assert "soft, toon" in defs["scene3d"]["input_schema"]["properties"]["look"]["description"] and "forest, desert, street, space" in stage["kit"]["description"]
    assert "stage.time: day, sunset or night" in pl.assistant.system_text() and "toon for flat colours with dark outlines" in pl.assistant.system_text()
    assert "stage.backdrop: 'nope' is not a picture of this edit" in refused(slug, robot, stage={"kit": "room", "backdrop": "nope"})
    assert "stage.backdrop" in refused(slug, robot, stage={"kit": "room", "backdrop": robot}), "a 3D character is not a picture"
    text, bad = pl.run_tool(wu.ASSISTANT_HOST, slug, "scene3d", dict(shot(robot, stage={
        "kit": "room", "seed": 3, "time": "night", "backdrop": hall, "items": [], "ground": "", "sky": ""}), project="", asset="", look="toon"))
    assert not bad, text
    sid = json.loads(text)["asset"]
    kept = pl.read_scene3d(p, sid)["shot"]
    assert kept["stage"] == {"kit": "room", "seed": 3, "items": [], "time": "night", "backdrop": hall} and kept["look"] == "toon"
    said = "room at night, in front of the picture Hall, toon look"
    assert shown(client, slug)["scenes3d"][sid]["set"] == said
    assert tool(slug, "editor_summary", project="")["scenes3d"][0]["set"] == said
    # Rendered: the builder is given the picture's file and where it stands, the night's light and the look
    run_job(client, slug, action="editor_scene3d", asset=sid, quality="draft")
    sent = blender.plans[-1]
    assert sent["look"] == "toon" and sent["stage"]["light"]["ambient"] == "#46558c" and sent["stage"]["walls"] is None
    assert sent["stage"]["backdrop"]["file"] == str(p / pl.load_document(p)["assets"][hall]["file"]) and sent["stage"]["backdrop"]["w"] > 10
    assert shown(client, slug)["scenes3d"][sid]["state"] == "rendered"
    # A storyboard's set takes them too, by its key
    laid = tool(slug, "storyboard", project="", beats=[beat(2, [member("Pip", robot)])],
                stages={"park": {"kit": "street", "seed": 1, "time": "sunset", "backdrop": hall}})
    shot3d = pl.read_scene3d(p, laid["beats"][0]["scene3d"])["shot"]
    assert shot3d["stage"] == {"kit": "street", "seed": 1, "items": [], "time": "sunset", "backdrop": hall}
    assert "stage.backdrop: 'gone' is not a picture" in tool_error(slug, "storyboard", project="", beats=[beat(2, [member("Pip", robot)])],
                                                                   stages={"park": {"kit": "street", "backdrop": "gone"}})
    # Its picture taken out of the edit: out of date with that reason, and a render is refused with it
    doc = pl.load_document(p)
    del doc["assets"][hall]
    assert client.put(f"/api/projects/{slug}/editor", json={"doc": doc, "rev": doc["rev"]}, headers=H).status_code == 200
    state = shown(client, slug)["scenes3d"][sid]
    assert (state["state"], state["why"]) == ("stale", "its backdrop picture is no longer in the edit")
    r = client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "editor_scene3d", "asset": sid})
    assert r.status_code == 400 and r.get_json()["error"].startswith("This 3D scene cannot be rendered: stage.backdrop:")


@needs_blender
def test_the_real_blender_renders_the_looks_the_night_a_backdrop_and_every_item(monkeypatch, tmp_path):
    use_blender(monkeypatch, REAL_BLENDER)
    hall = tmp_path / "hall.png"
    Image.new("RGB", (800, 600), (200, 40, 160)).save(hall)
    pictures, size = {"pic1": hall}, (640, 360)

    def planned(stage: dict, look: str = "soft") -> dict:
        data = {"cast": [PIP], "seconds": 1, "look": look, "stage": stage, "camera": {"frame": "wide", "on": ["Pip"]}}
        return pl.plan_shot(pl.clean_shot(data, ROBOT, pictures), ROBOT, size, pictures=pictures)

    plans = {"soft": planned({"kit": "park", "seed": 3}), "toon": planned({"kit": "park", "seed": 3}, "toon"),
             "night": planned({"kit": "park", "seed": 3, "time": "night"}), "backdrop": planned({"kit": "park", "backdrop": "pic1"}),
             "sunset": planned({"kit": "beach", "seed": 3, "time": "sunset"}, "toon"),
             # (every item there is, on a street at sunset in the toon look: each is built without a fault)
             "street": planned({"kit": "street", "seed": 1, "time": "sunset", "items": [{"kind": k, "at": ["left", "back"]} for k in pl.ITEMS]}, "toon")}
    job = tmp_path / "sets.json"
    pl.save_json(job, pl.for_blender({"plans": [{k: plan[k] for k in ("fps", "frames", "stage", "cast", "camera", "look")}
                                                | {"size": list(size), "samples": 4, "had": 0, "render": [[10, str(tmp_path / f"{name}.png")]]}
                                                for name, plan in plans.items()]}))
    pl.run_blender("build_scene.py", [job], timeout=600)
    seen = {name: Image.open(tmp_path / f"{name}.png").convert("RGB") for name in plans}
    assert all(img.size == size for img in seen.values())

    def sky(img) -> tuple:   # the colour of most of the frame's top rows
        return Counter(img.crop((0, 0, size[0], 8)).get_flattened_data()).most_common(1)[0][0]

    def near(a: tuple, b: tuple, by: int = 2) -> bool:
        return all(abs(u - v) <= by for u, v in zip(a, b))

    def light(img) -> float:
        px = img.get_flattened_data()
        return sum(0.2126 * r + 0.7152 * g + 0.0722 * b for r, g, b in px) / len(px)

    # The sky is the colour written for its time of day (near enough: the frame's top is a little under where the
    # sky has that colour, towards the paler horizon: TASK-136), and the picture is seen as it is, whatever the light
    assert near(sky(seen["soft"]), (125, 188, 255), 9) and near(sky(seen["night"]), (15, 24, 56), 9) and near(sky(seen["sunset"]), (247, 165, 108), 9)
    assert sky(seen["soft"])[0] > 125 and sky(seen["night"])[2] > 56, "paler than written, not darker"
    assert near(sky(seen["backdrop"]), (200, 40, 160))
    assert light(seen["night"]) < 0.6 * light(seen["soft"]), "a night is darker than a day"
    # The toon look: the ground in front is one flat colour, the one written for it; the soft look shades and dithers it
    ground = lambda img: Counter(img.crop((0, size[1] - 40, size[0], size[1])).get_flattened_data()).most_common(1)[0]   # noqa: E731
    colour, count = ground(seen["toon"])
    assert colour == (76, 154, 58) and count > 0.6 * 40 * size[0]
    assert ground(seen["soft"])[0] != (76, 154, 58)
    # and a dark line around the character: more black in its box than the soft look has there (black, not dark:
    # the soft look's shadow under a character is dark too, where it meets the ground: TASK-136)
    box = pl.shot_report(plans["soft"])["characters"][0]["at"][0]["box"]
    body = lambda img: img.crop((round(box[0] * size[0]), round(box[1] * size[1]), round(box[2] * size[0]), round(box[3] * size[1])))   # noqa: E731
    dark = lambda img: sum(0.2126 * r + 0.7152 * g + 0.0722 * b < 30 for r, g, b in body(img).get_flattened_data())   # noqa: E731
    assert dark(seen["toon"]) > 1.25 * dark(seen["soft"])
