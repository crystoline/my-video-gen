"""Postures and livelier clips of a 3D character (TASK-138): a clip that gets into a posture stays in it and goes
on in the posture's own clip (sat, it sits about), each posture has its clip for getting up, a talk clip plays beside
a mouth that opens, an act's own clip may carry a character to a mark (skipping, sneaking), and a clip may move the
face. All of it is arithmetic on a model's clip names; the builder's part is read in its script."""
from __future__ import annotations

from pathlib import Path

import pipeline as pl
from videogen import scene3d

WIDE = (1920, 1080)
# The clips of a child made by the creator's own generator, and of a pack that names its postures with underscores
KID = {"Idle": 4.0, "IdleLook": 6.0, "Walking": 0.9, "Running": 0.6, "Skipping": 0.8, "Sneaking": 1.4, "Marching": 1.0,
       "Talking": 4.0, "Wave": 2.0, "Laugh": 2.4, "PointRight": 1.6, "Shrug": 1.4, "Dance": 2.0, "DanceTwist": 2.0,
       "Sitting": 1.0, "SittingIdle": 4.0, "Standing": 1.0, "SitChair": 1.2, "SitChairIdle": 4.0, "SitChairStandUp": 1.0,
       "Kneel": 1.0, "KneelIdle": 4.0, "KneelGetUp": 0.9, "Crouch": 0.9, "CrouchIdle": 4.0, "CrouchGetUp": 0.8,
       "LieDown": 1.6, "LieDownIdle": 5.0, "LieGetUp": 1.6, "CrossArms": 0.8, "CrossArmsIdle": 4.0, "Think": 1.0, "ThinkIdle": 5.0}
PACK = {"Idle": 2.0, "Walk": 1.0, "Sit_Chair_Down": 1.2, "Sit_Chair_Idle": 3.0, "Sit_Chair_StandUp": 1.1, "Sit_Floor_Down": 1.5,
        "Sit_Floor_Idle": 3.0, "Sit_Floor_StandUp": 1.4, "Lie_Down": 2.0, "Lie_Idle": 3.0, "Lie_StandUp": 2.2, "Death": 1.8}


def model(clips: dict, expressions=("open", "round", "Happy", "Laugh"), paces=("Walking", "Running", "Skipping", "Sneaking", "Marching", "Walk")) -> dict:
    inspected = {"clips": [{"name": n, "seconds": s} | ({"pace": 1.2} if n in paces else {}) for n, s in sorted(clips.items(), key=lambda c: c[0].lower())],
                 "expressions": list(expressions), "box": {"min": [-0.5, -0.4, 0.0], "max": [0.5, 0.4, 2.0]}, "height": 2.0,
                 "head": "Head", "jaw": "", "hands": {"left": "Hand.L", "right": "Hand.R"}, "materials": [], "triangles": 100}
    return pl.model_details(inspected, Path("kid.glb"), "Kid")


def laid(acts: list, seconds: float = 8, clips: dict = KID, says: str = "") -> list:
    """A lone character's strips for a shot with these acts: [clip, from, to, and how], in seconds."""
    models = {"kid": model(clips)}
    shot = pl.clean_shot({"cast": [{"name": "Mei", "model": "kid", "at": ["centre", "front"]}], "seconds": seconds,
                          "acts": [dict(a, who="Mei") for a in acts]}, models)
    plan = pl.plan_shot(shot, models, WIDE, 30, says={"Mei": says} if says else None)
    return [[s["clip"], round((s["start"] - 1) / 30, 2), round((s["end"] - 1) / 30, 2)]
            + ([how] if (how := "hold" if s.get("hold") else "once" if s.get("once") else "") else []) for s in plan["cast"][0]["strips"]], plan


def test_a_clips_name_says_how_it_plays_and_a_posture_has_its_own_idle_and_its_way_up():
    kid = model(KID)
    plays = {name: c["plays"] for name, c in kid["clips"].items()}
    assert {n for n, p in plays.items() if p == "loop"} == {
        "Idle", "IdleLook", "Walking", "Running", "Skipping", "Sneaking", "Marching", "Talking", "Dance", "DanceTwist",
        "SittingIdle", "SitChairIdle", "KneelIdle", "CrouchIdle", "LieDownIdle", "CrossArmsIdle", "ThinkIdle"}
    assert {n for n, p in plays.items() if p == "hold"} == {"Sitting", "SitChair", "Kneel", "Crouch", "LieDown", "CrossArms", "Think"}
    assert {n for n, p in plays.items() if p == "once"} == {"Wave", "Laugh", "PointRight", "Shrug", "Standing", "SitChairStandUp",
                                                            "KneelGetUp", "CrouchGetUp", "LieGetUp"}
    # Each posture goes on in its own clip, and the ones that are off their feet have a clip that gets up
    assert {n: (c.get("then"), c.get("up")) for n, c in kid["clips"].items() if c["plays"] == "hold"} == {
        "Sitting": ("SittingIdle", "Standing"), "SitChair": ("SitChairIdle", "SitChairStandUp"), "Kneel": ("KneelIdle", "KneelGetUp"),
        "Crouch": ("CrouchIdle", "CrouchGetUp"), "LieDown": ("LieDownIdle", "LieGetUp"), "CrossArms": ("CrossArmsIdle", None),
        "Think": ("ThinkIdle", None)}
    assert not any("then" in c or "up" in c for c in kid["clips"].values() if c["plays"] != "hold")
    # Its roles are the plain clips: it stands about in Idle (not sat, not knelt), sits with Sitting, gets up with Standing
    assert kid["roles"] == {"idle": "Idle", "walk": "Walking", "run": "Running", "talk": "Talking", "sit": "Sitting", "stand": "Standing"}
    # A pack's names, with underscores and Down for getting into a posture
    pack = model(PACK)
    assert {n: (c["plays"], c.get("then"), c.get("up")) for n, c in pack["clips"].items() if c["plays"] == "hold"} == {
        "Sit_Chair_Down": ("hold", "Sit_Chair_Idle", "Sit_Chair_StandUp"), "Sit_Floor_Down": ("hold", "Sit_Floor_Idle", "Sit_Floor_StandUp"),
        "Lie_Down": ("hold", "Lie_Idle", "Lie_StandUp"), "Death": ("hold", None, None)}
    assert pack["clips"]["Sit_Chair_Idle"]["plays"] == "loop" and pack["clips"]["Sit_Chair_StandUp"]["plays"] == "once"
    assert pack["roles"] == {"idle": "Idle", "walk": "Walk", "run": "", "talk": "", "sit": "Sit_Chair_Down", "stand": "Sit_Chair_StandUp"}
    # The sample robot is as it was, and its sit clip now says its way up
    robot = pl.sample_model()
    assert robot["roles"]["sit"] == "Sitting" and robot["clips"]["Sitting"] == {"seconds": robot["clips"]["Sitting"]["seconds"], "plays": "hold", "up": "Standing"}
    assert scene3d.clip_kind("Skipping") == scene3d.clip_kind("Tiptoe_Loop") == "loop" and scene3d.clip_kind("Squat") == "hold"


def test_a_posture_is_got_into_once_and_gone_on_in_until_its_next_act():
    # Sat on a chair at 1 s: the clip once, then its own idle, alive, until it gets up; then it stands about again
    strips, plan = laid([{"at": 1, "clip": "SitChair"}, {"at": 5, "clip": "SitChairStandUp"}])
    assert strips == [["Idle", 0.0, 1.0], ["SitChair", 1.0, 2.2, "once"], ["SitChairIdle", 2.2, 5.0], ["SitChairStandUp", 5.0, 6.0, "once"],
                      ["Idle", 6.0, 8.0]]
    assert plan["warnings"] == []
    # With no later act it stays in its posture to the end of the shot; arms crossed, the same, and any act ends it
    assert laid([{"at": 1, "clip": "Kneel"}])[0] == [["Idle", 0.0, 1.0], ["Kneel", 1.0, 2.0, "once"], ["KneelIdle", 2.0, 8.0]]
    strips, plan = laid([{"at": 0.5, "clip": "CrossArms"}, {"at": 4, "clip": "Wave"}])
    assert strips == [["Idle", 0.0, 0.5], ["CrossArms", 0.5, 1.3, "once"], ["CrossArmsIdle", 1.3, 4.0], ["Wave", 4.0, 6.0, "once"], ["Idle", 6.0, 8.0]]
    assert plan["warnings"] == [], "it is on its feet with its arms crossed: nothing to get up from"
    # "for" says how long the posture lasts: then it stands about (a posture with no way up only)
    assert laid([{"at": 1, "clip": "Think", "for": 3}])[0] == [["Idle", 0.0, 1.0], ["Think", 1.0, 2.0, "once"], ["ThinkIdle", 2.0, 4.0], ["Idle", 4.0, 8.0]]
    # An act that begins before the posture is reached cuts it: its own idle does not come back over that act
    assert laid([{"at": 1, "clip": "Kneel"}, {"at": 1.5, "clip": "Wave"}])[0][1:4] == [["Kneel", 1.0, 1.5, "once"], ["Wave", 1.5, 3.5, "once"], ["Idle", 3.5, 8.0]]
    # A posture with no clip of its own to go on in is held still, as before (the robot's Sitting; a pack's Death)
    assert laid([{"at": 1, "clip": "Death"}], clips=PACK)[0] == [["Idle", 0.0, 1.0], ["Death", 1.0, 2.8, "once"], ["Death", 2.8, 8.0, "hold"]]
    # Each strip eases in from the one before, the posture's idle from the pose the posture ended in
    eased = [s.get("ease", 0) for s in laid([{"at": 1, "clip": "SitChair"}, {"at": 5, "clip": "SitChairStandUp"}])[1]["cast"][0]["strips"]]
    assert eased == [0, 6, 6, 6, 6]


def test_a_character_off_its_feet_is_warned_of_until_it_gets_up_with_its_postures_own_clip():
    warned = lambda acts, clips=KID: laid(acts, clips=clips)[1]["warnings"]   # noqa: E731
    assert warned([{"at": 1, "clip": "Kneel"}, {"at": 4, "clip": "Wave"}]) == [
        "Mei is in its Kneel pose when it plays Wave at 4 s, so it is on its feet at once: give it its KneelGetUp clip first (0.9 s), then this act"]
    assert warned([{"at": 1, "clip": "SitChair"}, {"at": 4, "to": ["left", "front"]}])[0].startswith(
        "Mei is sitting when it walks to left front at 4 s, so it is on its feet at once: give it its SitChairStandUp clip first (1.0 s)")
    # The wrong way up is warned of too; going on in the posture's own clip, by name, is not
    assert "give it its LieGetUp clip first" in warned([{"at": 1, "clip": "LieDown"}, {"at": 4, "clip": "Standing"}])[0]
    assert warned([{"at": 1, "clip": "Sitting"}, {"at": 3, "clip": "SittingIdle"}, {"at": 5, "clip": "Standing"}, {"at": 6.5, "clip": "Wave"}]) == []
    assert warned([{"at": 1, "clip": "Sitting"}, {"at": 3, "clip": "SittingIdle"}, {"at": 5, "clip": "Wave"}])[0].startswith("Mei is sitting when it plays Wave at 5 s")
    assert warned([{"at": 1, "clip": "Sit_Floor_Down"}, {"at": 4, "clip": "Sit_Floor_StandUp"}, {"at": 6, "to": ["left", "front"]}], PACK) == []


def test_it_talks_with_its_body_beside_its_mouth_and_goes_to_a_mark_with_the_clip_its_act_names():
    kid = model(KID)
    assert pl.mouth_way(kid) == "keys"
    assert pl.speaks_how(kid) == "its mouth opens with its own lines, and it plays its Talking clip while it speaks and stands about"
    assert pl.speaks_how(pl.sample_model()) == pl.MOUTH_WAYS[pl.mouth_way(pl.sample_model())], "no talk clip: as it was"
    # It speaks from 2 s to 4 s of an 8 s shot: its talk clip there, where it would stand about, and its mouth's keys
    says = "c" * 60 + "o" * 60 + "c" * 120
    strips, plan = laid([], says=says)
    assert strips == [["Idle", 0.0, 2.0], ["Talking", 2.0, 4.0], ["Idle", 4.0, 8.0]]
    assert any(k[1] == "open" and k[2] == 1.0 for k in plan["cast"][0]["feels"])
    # Sat, it speaks sat: its posture is not cut into
    strips, _ = laid([{"at": 0.5, "clip": "Sitting"}], says=says)
    assert strips == [["Idle", 0.0, 0.5], ["Sitting", 0.5, 1.5, "once"], ["SittingIdle", 1.5, 8.0]]
    # It skips to a mark at the skipping clip's own pace, and sneaks at its own
    for clip in ("Skipping", "Sneaking", "Marching"):
        strips, plan = laid([{"at": 1, "to": ["far_left", "front"], "clip": clip}])
        assert strips[1][0] == clip and plan["warnings"] == [] and abs(strips[1][2] - strips[1][1] - 4.4 / 1.2) < 0.02, clip


def test_the_builder_lays_a_clips_own_face_and_the_assistant_is_told_of_postures():
    built = (Path(pl.__file__).parent / "videogen/blender/build_scene.py").read_text(encoding="utf-8")
    # The clips are laid on the face's shape keys as on the bones, and the shot's feelings and speech add to them
    assert built.count("lay_clips(") == 3 and 'kd.action_blend_type = "ADD"' in built and 's.target_id_type == "KEY"' in built
    inspect = (Path(pl.__file__).parent / "videogen/blender/inspect_model.py").read_text(encoding="utf-8")
    assert 'MOVING = ("walk", "run", "jog", "sprint", "skip", "march", "sneak", "tiptoe")' in inspect
    told = " ".join(pl.assistant.ASSIST_SYSTEM_3D.replace("\\\n", "").split())
    assert 'one with "then" goes on in that clip of its own' in told and 'one with "up" needs that clip to get up' in told
    assert "put that item at the character's own mark" in told and "a cast that only stands and waves is dull" in told


def test_a_clip_with_a_face_of_its_own_takes_the_shots_feeling_away_while_it_plays():
    # (TASK-138) A laugh moves the face itself (its shape keys are in the clip). A happy face under it would shut
    # the eyes twice, so the feeling goes over 0.2 s as the laugh starts and is back as it ends. A clip with a hint
    # of a face (a smile as it waves, eyes that look about) leaves the feeling whole
    read = {"box": {"min": [-0.5, -0.5, 0], "max": [0.5, 0.5, 2]}, "expressions": ["open", "Happy", "Sad", "Laugh", "Confused", "LookLeft"],
            "clips": [{"name": "Idle", "seconds": 2.0, "face": {"Happy": 0.15, "LookLeft": 0.9}},
                      {"name": "Laugh", "seconds": 2.0, "face": {"Laugh": 1.0, "open": 0.22}},
                      {"name": "Wave", "seconds": 1.0, "face": {"Happy": 0.25}}, {"name": "Yawn", "seconds": 1.0, "face": {"open": 0.95}},
                      {"name": "Shrug", "seconds": 1.0, "face": {"Confused": 0.7}}, {"name": "Clap", "seconds": 1.0},
                      {"name": "Slump", "seconds": 1.0, "face": {"Sad": 0.85}}, {"name": "SlumpIdle", "seconds": 2.0, "face": {"Sad": 0.85}}]}
    model = pl.model_details(read, Path("kid.glb"), "Kid")
    assert model["clips"]["Laugh"] == {"seconds": 2.0, "plays": "once", "face": {"Laugh": 1.0, "open": 0.22}} and "face" not in model["clips"]["Clap"]
    assert model["mouth"] == {"open": "open", "round": ""}
    assert [pl.own_face(model, c) for c in ("Laugh", "Shrug", "Wave", "Idle", "Yawn", "Clap")] == [1.0, 0.7, 0.25, 0.15, 0.0, 0.0], \
        "its strongest expression: not where its eyes look, not how its mouth opens"
    models = {"kid": model}

    def feels(*acts, seconds=5) -> list:
        shot = pl.clean_shot({"cast": [{"name": "Ann", "model": "kid", "at": ["centre", "front"]}], "seconds": seconds,
                              "camera": {"frame": "wide", "on": []}, "acts": list(acts)}, models)
        return pl.plan_shot(shot, models, (1920, 1080), 30)["cast"][0]["feels"]

    happy = {"who": "Ann", "at": 0, "feels": "Happy"}
    whole = [[1, "Happy", 0.0], [7, "Happy", 1.0]]
    for clip in ("Wave", "Yawn", "Clap"):
        assert feels(happy, {"who": "Ann", "at": 1, "clip": clip}) == whole, clip
    under = feels(happy, {"who": "Ann", "at": 1, "clip": "Laugh"})   # (the laugh: frames 31 to 91)
    assert under == [[1, "Happy", 0.0], [7, "Happy", 1.0], [31, "Happy", 1.0], [37, "Happy", 0.0], [85, "Happy", 0.0], [91, "Happy", 1.0]]
    # As much of the feeling goes as the clip's own face is strong: a shrug that is 0.7 confused leaves 0.3 of it
    assert feels(happy, {"who": "Ann", "at": 1, "clip": "Shrug"}) == \
        [[1, "Happy", 0.0], [7, "Happy", 1.0], [31, "Happy", 1.0], [37, "Happy", 0.3], [55, "Happy", 0.3], [61, "Happy", 1.0]]
    assert feels({"who": "Ann", "at": 1, "clip": "Laugh"}) == [], "nothing to take away"
    # A feeling that begins during the laugh shows when the laugh is over
    late = feels({"who": "Ann", "at": 1, "clip": "Laugh"}, {"who": "Ann", "at": 2, "feels": "Sad"})
    assert [k for k in late if k[2]] == [[91, "Sad", 1.0]] and late[-1] == [91, "Sad", 1.0]
    # A posture with a face goes on in its own clip with the same face: the feeling does not flash between the two
    slumped = feels(happy, {"who": "Ann", "at": 1, "clip": "Slump"})   # (Slump: 31 to 61, then SlumpIdle to the end)
    assert slumped == [[1, "Happy", 0.0], [7, "Happy", 1.0], [31, "Happy", 1.0], [37, "Happy", 0.15], [61, "Happy", 0.15], [67, "Happy", 0.15]]
    # No clip with a face of its own: the keys are left as they are
    assert pl.own_faces(whole, [{"clip": "Wave", "start": 31, "end": 61}], model, 30) is whole
