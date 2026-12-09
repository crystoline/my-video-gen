"""A storyboard the creator attaches as a file (TASK-091): its rows laid out as beats without being retyped, each
line said by its speaker (a picture's name without its extension), pauses kept as silences, "All" read by the
narrator, chosen voices, places that share one background, the camera moving over a still, and the paid parts
proposed by the storyboard's change id. Claude, ElevenLabs and fal.ai are faked."""
from __future__ import annotations

import base64
import json

import pytest

import pipeline as pl
import webui as wu
import videogen.assistant as A
from helpers import H, FakeResponse, needs_ffmpeg, png_bytes, run_job, say, use, wait
from test_assistant import card_of, claude_answers, decide, new_thread, on, tool, tool_error   # noqa: F401 (on)
from test_ai import fal   # noqa: F401 (the fake fal.ai)
from test_drawing import animation
from test_editor import rgba_png, upload

CAST = "elevenAAA,elevenBBB,elevenCCC"   # ElevenLabs voices: ready in the tests (ELEVENLABS_API_KEY is set)
BOARD = (
    "scene,title,start_seconds,duration_seconds,narration,visual,camera_motion,reference_asset,ai_prompt,notes\n"
    '1,Backyard mystery,0,15,"Narrator: Look up at the night sky!\nLeo: Luna, look! That star keeps blinking.",'
    "Leo and Luna sit on a blanket.,Slow push-in; tilt from sky to Leo.,backyard_night,A backyard at night with Leo,keep\n"
    '2,What is a star?,15,20,"Twinkle: Real stars are enormous.\nLuna: Even our Sun is a star!",A glowing star.,'
    "Pull back from glowing surface to reveal space.,outer_space,Outer space with Twinkle in it,\n"
    '3,Twinkle explained,35,,"Pixel: Light travels from a star.\nSometimes the moving air sends more light.\n'
    'Luna: That is the twinkle!",Pixel shows a diagram.,Static diagram.,science_lab,A bright science lab,\n'
    '4,Quiz,55,0:20,"Pixel: Quick quiz! Stars or moving air? [Pause 3 seconds.] Moving air!\n'
    'Luna: Is the Sun a star? [Pause 3 seconds.] Yes!\nAll: Stay curious!",Everyone waves.,Gentle orbit around group.,'
    "outer_space,Space again,\n")


def enc(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def settings(monkeypatch, **env):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    pl.configure()


def cartoon(client, title: str) -> tuple[str, object, dict]:
    """A 16:9 animation with the four characters' pictures in its media, named as save_attachment names them
    (Leo.png), and a picture of the backyard named as the storyboard names the place."""
    ani, P = animation(client, title)
    ids = {n: upload(client, ani, rgba_png(), f"{n}.png", name=f"{n}.png").get_json()["asset"]
           for n in ("Leo", "Luna", "Pixel", "Twinkle")}
    ids["yard"] = upload(client, ani, png_bytes(), "backyard_night.png", name="backyard_night.png").get_json()["asset"]
    return ani, P, ids


def attached(client, monkeypatch, slug, files) -> tuple[str, dict]:
    """A thread of the video whose first message carries the files; their attachment ids by name."""
    batches = [files[k:k + 4] for k in range(0, len(files), 4)]   # (at most 4 with one message)
    claude_answers(monkeypatch, *[FakeResponse(say("I have them.")) for _ in batches])
    tid = new_thread(client, slug)
    q = f"?project={slug}"
    for batch in batches:
        r = client.post(f"/api/assistant/threads/{tid}/messages{q}", headers=H, json={
            "text": "Here they are", "context": {},
            "images": [{"name": n, "type": "text/plain", "data": enc(d if isinstance(d, bytes) else d.encode())}
                       for n, d in batch]})
        assert r.status_code == 200, r.get_json()
        wait(client, r.get_json()["job"]["id"])
    mine = [i for i in client.get(f"/api/assistant/threads/{tid}{q}").get_json()["items"] if i["type"] == "user"]
    return tid, {a["name"]: a["id"] for me in mine for a in me["attachments"]}


def in_turn(slug, tid, name, **args) -> tuple[str, bool]:
    """A tool run as it is in a turn of the thread (which knows the thread's attachments)."""
    token = A._assist_turn.set({"slug": slug, "tid": tid})
    try:
        return pl.run_tool(wu.ASSISTANT_HOST, slug, name, args)
    finally:
        A._assist_turn.reset(token)


def note_id(request, name: str) -> str:
    """The attachment id the note before a file's text gives."""
    for m in request["messages"]:
        for b in m["content"] if isinstance(m["content"], list) else []:
            if b.get("type") == "text" and f"attached a file: {name} " in b["text"]:
                return b["text"].split("attachment ")[1].split(".")[0]
    raise AssertionError(f"no note for {name}")


def narr(text, name, at, length, speaker=None, pause=None) -> dict:
    options = {"text": text, "name": name, "place_at": at, "place_len": length, "captions": True}
    if speaker:
        options["speaker"] = speaker
    if pause:
        options["place_pause"] = pause
    return {"action": "editor_narrate", "scene": 0, "options": options}


def test_scripts_are_read_as_lines_pauses_lengths_and_camera_moves():
    assert pl.script_lines("Narrator: Look up!\nLeo: Luna, look!\nIt blinks.\n**Luna:** Maybe.\n"
                           "Leo (whispering): Wow.\nFun fact: stars are hot.\nAll: Bye!") == [
        {"speaker": "Narrator", "text": "Look up!"}, {"speaker": "Leo", "text": "Luna, look! It blinks."},
        {"speaker": "Luna", "text": "Maybe."}, {"speaker": "Leo", "text": "Wow. Fun fact: stars are hot."},
        {"speaker": "All", "text": "Bye!"}], "a line without a name goes on with the one before"
    assert pl.script_lines("Once upon a time.\n\nLeo: Hi.") == [{"speaker": "", "text": "Once upon a time."},
                                                                 {"speaker": "Leo", "text": "Hi."}]
    assert pl.split_pauses("Stars or air? [Pause 3 seconds.] Air! (pause) Yes. [PAUSE 1.5s]") == [
        ("Stars or air?", 0.0), ("Air!", 3.0), ("Yes.", 2.0), ("", 1.5)]
    assert pl.split_pauses("[a pause] Hello  there") == [("Hello there", 2.0)]
    assert [pl.speaker_key(n) for n in ("Leo.png", "  Old_Owl ", "LUNA.JPEG", None)] == ["leo", "old owl", "luna", ""]
    assert [pl.camera_move(t) for t in (
        "Slow wide-to-medium push-in; tilt from sky to Leo.", "Pull back from glowing surface to reveal space",
        "Smooth forward tracking shot", "Slow pan across space; reaction close-up", "Gentle orbit around group",
        "Static readable quiz cards, gentle pull", "Zoom out slowly", "Tilt up to the sky", "pan to the left",
        "Follow light downward", "Over-the-shoulder shot", "")] == [
        "push_in", "pull_back", "push_in", "pan_right", "pan_right", "", "pull_back", "tilt_up", "pan_left",
        "tilt_down", "", ""]
    assert [pl.story_secs(v) for v in (15, "15", "15 s", "15 seconds", "0:15", "1:02:30", "", None, "soon", -1)] == [
        15.0, 15.0, 15.0, 15.0, 15.0, 3750.0, None, None, None, None]
    assert [pl.field_name(h) for h in ("Duration (s)", "aiPrompt", " Start Seconds ")] == [
        "duration_s", "ai_prompt", "start_seconds"]
    rows = pl.story_rows("script.json", json.dumps({"title": "Why?", "scenes": [
        {"sceneTitle": "One", "durationSeconds": 5, "dialogue": [{"character": "Leo", "line": "Hi"},
                                                                  {"speaker": "narrator", "text": "Then."}]}]}))
    assert rows == [{"scene_title": "One", "duration_seconds": 5, "dialogue": [
        {"character": "Leo", "line": "Hi"}, {"speaker": "narrator", "text": "Then."}]}]
    assert pl.row_lines(rows[0]) == ([{"speaker": "Leo", "text": "Hi"}, {"speaker": "narrator", "text": "Then."}],
                                     ["dialogue"])
    table = "Notes first.\n\n| Scene | Duration (s) | Narration |\n|---|:-:|---|\n| 1 | 5 | Leo: Hi<br>Luna: Hello |\n\nAfter."
    assert pl.story_rows("board.md", table) == [{"scene": "1", "duration_s": "5", "narration": "Leo: Hi\nLuna: Hello"}]
    with pytest.raises(pl.AssistantError, match="has no table of beats"):
        pl.story_rows("notes.txt", "Just some notes.")
    with pytest.raises(pl.AssistantError, match="has no list of beats"):
        pl.story_rows("script.json", '{"title": "Why?"}')


def test_an_attached_storyboard_is_laid_out_and_its_paid_parts_planned_by_its_id(client, fakes, on, monkeypatch):
    settings(monkeypatch, CHARACTER_VOICES=CAST)
    ani, P, ids = cartoon(client, "Why do stars twinkle")
    L, U, X, T = ids["Leo"], ids["Luna"], ids["Pixel"], ids["Twinkle"]

    def lay_out(request):
        return FakeResponse(use("storyboard_file", "tu1", project="", attachment=note_id(request, "storyboard.csv"),
                                show_speakers=True, cast=[], voices=[{"speaker": "Leo", "voice": "Decent_Boy"}],
                                backgrounds=[{"key": "outer_space", "prompt": "Deep space, nobody in it"}],
                                share_backgrounds=True, titles=True, music="", style="custom"), stop="tool_use")

    def plan_it(request):
        done = json.loads(request["messages"][-1]["content"][0]["content"])
        return FakeResponse(use("plan", "tu2", project="", title="Voices and backgrounds", steps=[],
                                storyboard=done["change"], part=0), stop="tool_use")
    fake = claude_answers(monkeypatch, lay_out, plan_it, FakeResponse(say("Nothing was started.")))
    tid = new_thread(client, ani)
    q = f"?project={ani}"
    r = client.post(f"/api/assistant/threads/{tid}/messages{q}", headers=H, json={
        "text": "Make the video from this storyboard", "context": {},
        "images": [{"name": "storyboard.csv", "type": "text/csv", "data": enc(BOARD.encode())}]})
    assert r.status_code == 200, r.get_json()
    wait(client, r.get_json()["job"]["id"])
    out = json.loads(fake.requests[1]["messages"][-1]["content"][0]["content"])
    assert out["read"] == {
        "file": "storyboard.csv", "beats": 4, "seconds": 75.0,
        "columns": {"title": "title", "seconds": "duration_seconds", "start": "start_seconds", "prompt": "ai_prompt",
                    "visual": "visual", "key": "reference_asset", "camera": "camera_motion", "said": "narration"},
        "speakers": ["Leo", "Twinkle", "Luna", "Pixel"],
        "shared": {"outer space": "one background behind beats 2, 4"}, "not_used": ["notes"]}
    assert out["beats"] == [{"beat": 1, "start": 0.0, "end": 15.0}, {"beat": 2, "start": 15.0, "end": 35.0},
                            {"beat": 3, "start": 35.0, "end": 55.0}, {"beat": 4, "start": 55.0, "end": 75.0}], \
        "beat 3's length is up to the next row's start, beat 4's written 0:20"
    space = {"action": "editor_generate", "scene": 0, "options": {
        "kind": "still", "style": "custom", "prompt": "Deep space, nobody in it", "takes": 1, "place_at": 15.0,
        "name": "Outer space",
        "place_len": 20.0, "place_camera": "pull_back", "place_also": [{"at": 55.0, "len": 20.0, "camera": "pan_right"}]}}
    lab = {"action": "editor_generate", "scene": 0, "options": {
        "kind": "still", "style": "custom", "prompt": "A bright science lab", "takes": 1, "place_at": 35.0,
        "name": "Science lab",
        "place_len": 20.0}}
    assert out["to_make"] == [
        narr("Look up at the night sky!", "Beat 1", 0.0, 15.0),
        narr("Luna, look! That star keeps blinking.", "Beat 1 · Leo", 0.0, 15.0, L),
        space,
        narr("Real stars are enormous.", "Beat 2 · Twinkle", 15.0, 20.0, T),
        narr("Even our Sun is a star!", "Beat 2 · Luna", 15.0, 20.0, U),
        lab,
        narr("Light travels from a star. Sometimes the moving air sends more light.", "Beat 3 · Pixel", 35.0, 20.0, X),
        narr("That is the twinkle!", "Beat 3 · Luna", 35.0, 20.0, U),
        narr("Quick quiz! Stars or moving air?", "Beat 4 · Pixel", 55.0, 20.0, X),
        narr("Moving air!", "Beat 4 · Pixel", 55.0, 20.0, X, pause=3.0),
        narr("Is the Sun a star?", "Beat 4 · Luna", 55.0, 20.0, U),
        narr("Yes!", "Beat 4 · Luna", 55.0, 20.0, U, pause=3.0),
        narr("Stay curious!", "Beat 4", 55.0, 20.0)], \
        "the backyard is the edit's own picture; outer space is made once, for beats 2 and 4"
    assert out["voices"] == {"narrator": "ElevenLabs voice test-voice", "Leo": "Decent Boy (MiniMax)",
                             "Twinkle": "ElevenLabs voice elevenAAA", "Luna": "ElevenLabs voice elevenBBB",
                             "Pixel": "ElevenLabs voice elevenCCC"}
    assert out["voices_given"]["Leo"] == "Decent Boy (MiniMax)"
    assert out["chorus"].startswith("1 line(s) said by all are read by the narrator")
    assert any(w.startswith("The voice Decent Boy (MiniMax) cannot speak until") for w in out["warnings"]), \
        "MiniMax speaks through fal.ai, whose key is not set here"
    assert f'storyboard "{out["change"]}"' in out["next"]
    doc = pl.load_document(P)
    assert doc["assets"][L]["voice"] == {"id": "minimax:Decent_Boy", "name": "Decent Boy"}
    fps = pl.FPS
    chars = [(c["start"] // fps, c["asset"], c["x"]) for c in doc["clips"] if c["track"] == "char"]
    assert chars == [(0, L, 20.0), (0, U, 60.0), (15, T, 40.0), (15, U, 60.0), (35, U, 60.0), (35, X, 80.0),
                     (55, L, 20.0), (55, T, 40.0), (55, U, 60.0), (55, X, 80.0)], \
        "each beat shows its speakers (and whom its visual names: Luna in beat 1), each in its own place; all for All"
    yard = [c for c in doc["clips"] if c["track"] == "bg"]
    assert [(c["asset"], c["start"], c["len"]) for c in yard] == [(ids["yard"], 0, 15 * fps)]
    assert [(k["f"], k["scale"], k.get("ease")) for k in yard[0]["kfs"]] == [(0, 100.0, "ease_in_out"), (15 * fps, 115.0, None)]
    assert [c["text"] for c in doc["clips"] if c["track"] == "title"] == [
        "Backyard mystery", "What is a star?", "Twinkle explained", "Quiz"]
    # The plan is the storyboard's to_make, by its id: nothing retyped
    view = client.get(f"/api/assistant/threads/{tid}{q}").get_json()
    card = card_of(view)
    assert len(card["steps"]) == 13 and [s["data"]["action"] for s in card["steps"]] == [
        s["action"] for s in out["to_make"]]
    assert card["steps"][2]["then"] == "Then placed on Background at 15 s for 20 s, and again at 55 s"
    assert card["steps"][9]["then"] == "Then placed on Narration at 55 s, 3 s after the line before it, with its captions"
    assert all(not any(k.startswith("place_") for k in s["data"]) for s in card["steps"])
    decide(client, tid, card["id"], "decline", ani)
    assert not [j for j in wu.all_jobs() if j.project == ani and j.action.startswith("editor_")], "nothing started"


def test_a_json_script_speaks_through_pictures_by_name_without_placing_them(client, fakes, on, monkeypatch):
    settings(monkeypatch, CHARACTER_VOICES=CAST)
    ani, P, ids = cartoon(client, "A script in JSON")
    script = {"title": "Why?", "scenes": [
        {"title": "One", "durationSeconds": 6, "background": "backyard night",
         "dialogue": [{"character": "LEO", "line": "Hi!"}, {"character": "Rex", "line": "Woof."}]},
        {"title": "Two", "dialogue": [{"speaker": "", "text": "The end. [Pause] Really."}]}]}
    tid, files = attached(client, monkeypatch, ani, [("script.json", json.dumps(script))])
    text, bad = in_turn(ani, tid, "storyboard_file", project="", attachment=files["script.json"],
                        cast=[{"speaker": "Rex", "asset": ids["Twinkle"]}])
    assert not bad, text
    out = json.loads(text)
    assert out["read"]["estimated"] == "beat(s) 2 give no length, so each lasts as long as its words take"
    assert out["read"]["columns"]["key"] == "background" and out["read"]["speakers"] == ["LEO", "Rex"]
    assert [(m["options"]["name"], m["options"].get("speaker"), m["options"]["text"], m["options"].get("place_pause"))
            for m in out["to_make"]] == [
        ("Beat 1 · Leo", ids["Leo"], "Hi!", None), ("Beat 1 · Twinkle", ids["Twinkle"], "Woof.", None),
        ("Beat 2", None, "The end.", None), ("Beat 2", None, "Really.", 2.0)], \
        "LEO is Leo.png; Rex is the picture cast gives; a pause without a number is 2 s"
    doc = pl.load_document(P)
    assert not [c for c in doc["clips"] if c["track"] == "char"], "without show_speakers nobody is placed"
    assert [c["asset"] for c in doc["clips"] if c["track"] == "bg"] == [ids["yard"]], "the place's picture, by its name"
    assert "title" not in {c["track"] for c in doc["clips"]}, "titles are shown only when asked"


def test_a_storyboard_file_says_what_is_missing_and_changes_nothing(client, fakes, on, monkeypatch):
    ani, P = animation(client, "Nobody drawn yet")
    luna = upload(client, ani, rgba_png(), "Luna.png", name="Luna.png").get_json()["asset"]
    tid, files = attached(client, monkeypatch, ani, [
        ("board.csv", "scene,duration,narration\n1,5,\"Leo: Hi!\nLuna: Hello.\"\n"),
        ("long.csv", "scene,duration,narration\n1,61,Hello.\n"),
        ("soon.csv", "scene,duration,narration\n1,soon,Hello.\n"),
        ("plain.csv", "a,b\n1,2\n"),
        ("notes.txt", "Just some notes."),
        ("place.csv", "scene,duration,narration,location,prompt\n1,5,Hello.,yard,A yard\n")])
    rev = pl.load_document(P)["rev"]

    def why(**args):
        text, bad = in_turn(ani, tid, "storyboard_file", project="", **args)
        assert bad, text
        return text
    assert why(attachment=files["board.csv"]).startswith(
        "No character is called Leo in this edit, so nobody can say their lines: attach each one's picture")
    assert "No character is called Leo in this edit or the library" in why(attachment=files["board.csv"],
                                                                         show_speakers=True)
    assert "Beat 1 is 61 s long: a beat is at most 60 s" in why(attachment=files["long.csv"])
    assert "Beat 1's length 'soon' is not a number of seconds" in why(attachment=files["soon.csv"])
    assert "has none of the columns a storyboard is read by" in why(attachment=files["plain.csv"])
    assert "notes.txt has no table of beats" in why(attachment=files["notes.txt"])
    assert "backgrounds: no beat's place is 'moon' (the file's places: yard)" in why(
        attachment=files["place.csv"], backgrounds=[{"key": "moon", "prompt": "The Moon"}])
    assert "backgrounds[1] gives one of prompt, asset or library" in why(
        attachment=files["place.csv"], backgrounds=[{"key": "yard"}])
    assert "There is no attachment 'a0000000000'" in why(attachment="a0000000000")
    assert pl.load_document(P)["rev"] == rev, "nothing changed"
    # storyboard's own checks of voices
    beats = [{"seconds": 3, "lines": [{"speaker": "Luna", "text": "Hi."}]}]
    for voices, msg in (([{"speaker": "Narrator", "voice": "elevenAAA"}], "The narrator reads in the video's own voice"),
                        ([{"speaker": "Bob", "voice": "elevenAAA"}], "voices: no line is said by 'bob' (speakers: luna)"),
                        ([{"speaker": "Luna", "voice": "kokoro:zz_nobody"}], "Luna's voice: A Kokoro voice is"),
                        ([{"voice": "elevenAAA"}], "voices[1] is {speaker, voice}")):
        assert msg in tool_error(ani, "storyboard", project="", beats=beats, voices=voices)
    assert "Beat 1's line 1's pause is a number from 0 to 10" in tool_error(
        ani, "storyboard", project="", beats=[{"seconds": 3, "lines": [{"speaker": "Luna", "text": "Hi.", "pause": 11}]}])
    assert 'beats[0].camera must be one of "", "push_in", "pull_back"' in tool_error(
        ani, "storyboard", project="", beats=[{"seconds": 3, "camera": "spin"}])
    assert pl.load_document(P)["rev"] == rev
    out = tool(ani, "storyboard", project="", beats=beats)
    assert out["to_make"][0]["options"]["speaker"] == luna, "a picture kept in the media speaks by its name"


def test_plan_takes_a_storyboards_steps_by_its_id_in_parts(client, fakes, on, monkeypatch):
    ani, P = animation(client, "A long storyboard")
    beats = [{"seconds": 2, "narration": f"Beat {k} begins.", "lines": [{"speaker": "", "text": f"Beat {k} ends."}]}
             for k in range(1, 41)]
    out = tool(ani, "storyboard", project="", beats=beats)
    assert len(out["to_make"]) == 80 and "so 2 plans of up to 40: part 1, then part 2" in out["next"]
    cid = out["change"]
    for args, msg in ((dict(steps=[{"action": "editor_narrate"}], storyboard=cid), "not both"),
                      (dict(steps=[], storyboard="c000000000000"), "There is no storyboard 'c000000000000'"),
                      (dict(steps=[], storyboard=cid, part=3), "That storyboard's 80 steps make 2 plan(s): part is 1 to 2")):
        assert msg in tool_error(ani, "plan", project="", title="Voices", **args)
    for part, first in ((0, "Beat 1 begins."), (2, "Beat 21 begins.")):
        with pytest.raises(pl.CardNeeded) as got:
            pl.run_tool(wu.ASSISTANT_HOST, ani, "plan", {"project": "", "title": "Voices", "steps": [],
                                                         "storyboard": cid, "part": part})
        steps = got.value.card["steps"]
        assert len(steps) == 40 and steps[0]["data"]["text"] == first
    tool(ani, "undo", project="", change=cid)
    assert "That storyboard was undone" in tool_error(ani, "plan", project="", title="Voices", steps=[], storyboard=cid)


@needs_ffmpeg
def test_a_pause_keeps_its_silence_and_a_shared_background_goes_behind_each_beat(client, fakes, fal, monkeypatch):
    ani, P = animation(client, "Pauses and places")
    said = lambda t: run_job(client, slug=ani, action="editor_narrate", text=t, name="")["id"]
    lines = [said(t) for t in ("Quick quiz! Stars or moving air?", "Moving air!", "Is the Sun a star?", "Yes!")]
    for jid, pause in zip(lines, (0, 3, 0, 3)):
        put = pl.place_result(wu.ASSISTANT_HOST, ani, jid, {"place_at": 1.0, "place_len": 20.0, "place_pause": pause,
                                                            "captions": False})
        assert put.get("placed"), put
    fps, gap = pl.FPS, round(pl.LINE_GAP * pl.FPS)
    nar = sorted((c for c in pl.load_document(P)["clips"] if c["track"] == "nar"), key=lambda c: c["start"])
    end = lambda c: c["start"] + c["len"]
    assert nar[0]["start"] == fps
    assert nar[1]["start"] == end(nar[0]) + 3 * fps, "a pause of 3 s after the line before"
    assert nar[2]["start"] == end(nar[1]) + gap, "the next line comes after the paused one, not in the pause"
    assert nar[3]["start"] == end(nar[2]) + 3 * fps
    pl.place_result(wu.ASSISTANT_HOST, ani, said("And now."), {"place_at": 40.0, "place_len": 5.0, "place_pause": 2})
    last = max((c for c in pl.load_document(P)["clips"] if c["track"] == "nar"), key=lambda c: c["start"])
    assert last["start"] == 42 * fps, "a beat's first line waits its pause after the beat's start"
    # A picture made once goes behind each beat of its place, the camera moving over it as each beat asks
    made = run_job(client, slug=ani, action="editor_generate", kind="still", prompt="Deep space", takes=1)["id"]
    put = pl.place_result(wu.ASSISTANT_HOST, ani, made, {
        "place_at": 0.0, "place_len": 2.0, "place_camera": "push_in",
        "place_also": [{"at": 4.0, "len": 1.0, "camera": "pan_left"}, {"at": 6.0, "len": 2.0}]})
    assert put["placed"].endswith("placed at 0.0 s on Background, and again at 4, 6 s"), put
    bgs = [c for c in pl.load_document(P)["clips"] if c["track"] == "bg"]
    assert [(c["start"], c["len"]) for c in bgs] == [(0, 2 * fps), (4 * fps, fps), (6 * fps, 2 * fps)]
    assert [(k["f"], k["x"], k["scale"], k.get("ease")) for k in bgs[0]["kfs"]] == [
        (0, 50.0, 100.0, "ease_in_out"), (2 * fps, 50.0, 115.0, None)]
    assert [(k["x"], k["scale"]) for k in bgs[1]["kfs"]] == [(46.0, 110.0), (54.0, 110.0)] and not bgs[2].get("kfs")
    # The plan's checks of where a result goes
    for options, msg in (({"text": "Hi", "place_at": 1, "place_camera": "push_in"}, "place_camera is for editor_generate"),
                         ({"text": "Hi", "place_at": 1, "place_also": []}, "place_also is for editor_generate"),
                         ({"text": "Hi", "place_at": 1, "place_pause": 12}, "place_pause is a number from 0 to 10")):
        assert msg in tool_error(ani, "run_action", project="", action="editor_narrate", scene=0, options=options)
    assert "place_pause is for editor_narrate" in tool_error(ani, "run_action", project="", action="editor_generate",
                                                             scene=0, options={"prompt": "Sky", "place_at": 1,
                                                                               "place_pause": 1})
    assert "place_also's at is the time in seconds" in tool_error(
        ani, "run_action", project="", action="editor_generate", scene=0,
        options={"prompt": "Sky", "place_at": 1, "place_also": [{"len": 2}]})
