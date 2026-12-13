"""A pause inside a narration (TASK-113): "[pause]" or "[pause 0.8]" typed in a line. The voice reads the words
between the marks and the app puts real quiet between them, the same in every voice; a mark is never read aloud,
shown in captions, counted or billed; a scene's read parts are kept, so changing only a pause reads nothing again;
and Claude marks a few stops with its direction."""
from __future__ import annotations

import json
import wave
from array import array
from pathlib import Path

import pytest

import pipeline as pl
import webui as wu
from helpers import H, needs_ffmpeg, new_project, project, run_job
from test_editor_ui import animation

GRAVITY = "Hold out a pen and let go. It falls. But why? Not how fast, or which way, but why does matter attract anything at all?"


class Reader:
    """The fake voice (a tone as long as its text would take to say), noting what it was asked to read and the words
    it was given as before and after."""

    def __init__(self, fakes):
        self.fakes, self.read = fakes, []

    def __call__(self, text, mp3, align_path, prev_text="", next_text="", voice_id=None, speed=None):
        self.read.append((text, prev_text, next_text))
        self.fakes.tts(text, mp3, align_path, prev_text, next_text, voice_id, speed)

    def said(self) -> list[str]:
        return [text for text, _, _ in self.read]


def tone(text: str) -> float:
    """How long the fake voice takes over these words."""
    return 0.8 + 0.035 * len(text)


def samples(mp3: Path, tmp_path: Path) -> array:
    """A clip's sound as 16-bit mono samples at 44.1 kHz."""
    wav = tmp_path / f"{mp3.stem}.heard.wav"
    pl.run(["ffmpeg", "-y", "-i", mp3, "-ar", 44100, "-ac", 1, "-c:a", "pcm_s16le", wav])
    with wave.open(str(wav), "rb") as f:
        pcm = array("h")
        pcm.frombytes(f.readframes(f.getnframes()))
    wav.unlink()
    return pcm


def loudest(pcm: array, start: float, end: float) -> int:
    return max((abs(x) for x in pcm[round(start * 44100):round(end * 44100)]), default=0)


# ---------------------------------------------------------------------------- the mark
def test_a_pause_mark_is_cut_out_of_the_words_with_its_length(monkeypatch):
    parts = pl.pause_parts
    assert parts("No marks here.") == [("No marks here.", 0.0)] and not pl.has_pauses("No marks here.")
    assert parts("Hold out a pen and let go. [pause] It falls. [pause 0.8] But why?") == [
        ("Hold out a pen and let go.", 0.5), ("It falls.", 0.8), ("But why?", 0.0)]
    for inside, seconds in (("", 0.5), (" 0.8", 0.8), (" 0,8 s", 0.8), (" 800 ms", 0.8), (": 2", 2.0), (" 1.25s", 1.25),
                            (" 2 seconds", 2.0), (" for 1 second", 1.0), ("2", 2.0), (" 9", 3.0), (" 0.01", 0.1),
                            (" 40 ms", 0.1), (" a little", 0.5)):
        assert pl.pause_seconds(inside) == seconds, inside
        assert parts(f"One [pause{inside}] two") == [("One", seconds), ("two", 0.0)], inside
    monkeypatch.setattr(pl, "VOICE_PAUSE", 0.3)   # Settings: how long a mark without a number lasts
    assert parts("One [pause] two [ Pause 1 ] three") == [("One", 0.3), ("two", 1.0), ("three", 0.0)]
    monkeypatch.setattr(pl, "VOICE_PAUSE", 30)    # (out of range in .env: never longer than a pause may be)
    assert parts("One [PAUSE] two")[0] == ("One", pl.SPEECH_PAUSE_MAX) == ("One", 3.0)
    monkeypatch.setattr(pl, "VOICE_PAUSE", 0.5)
    # At the start the voice waits first, at the end it waits last; marks in a row are one pause, of 3 s at most
    assert parts("[pause 1] Now it begins.") == [("", 1.0), ("Now it begins.", 0.0)]
    assert parts("The end. [pause 2]") == [("The end.", 2.0)]
    assert parts("One [pause 2][pause 2] two") == [("One", 3.0), ("two", 0.0)]
    assert parts("[pause] [pause 2]") == [("", 2.5)]
    # The full stop that a mark cut off its sentence goes back to it
    assert parts("let go [pause]. It falls [pause]! But why?") == [("let go.", 0.5), ("It falls!", 0.5), ("But why?", 0.0)]
    # What is said and shown is the words without the marks; any other bracket is not a pause
    said = pl.without_pauses
    assert said("Hold on. [pause] It falls.  [pause 0.8]  But why?") == "Hold on. It falls. But why?"
    assert said("He said [whispers] hush [pause] now [paused] [citation 3].") == "He said [whispers] hush now [paused] [citation 3]."
    assert said("No marks  here ") == "No marks  here " and said(None) == "" and said("[pause]") == ""
    assert not pl.has_pauses("[paused] [pausing] (pause) pause [a pause]") and pl.has_pauses("a [pause2] b")


def test_a_mark_is_neither_a_word_nor_a_character_nor_a_cost():
    marked = {"scenes": [{"narration": "One two [pause 1] three."}, {"narration": "Four [pause] five. [pause 0.2]"}]}
    plain = {"scenes": [{"narration": "One two three."}, {"narration": "Four five."}]}
    assert pl.narration_stats(marked) == pl.narration_stats(plain) == (5, 25)
    # The length guessed before there is a voice: the words at the usual pace, and the pauses
    assert pl.estimated_speech("One two [pause 1] three.") == pytest.approx(3 * 60 / pl.WORDS_PER_MINUTE + 1.0)
    assert pl.estimated_speech("One two three.") == pytest.approx(3 * 60 / pl.WORDS_PER_MINUTE)
    longer, usual = pl.estimated_timeline(marked), pl.estimated_timeline(plain)
    assert [round(a["speech"] - b["speech"], 2) for a, b in zip(longer, usual)] == [1.0, 0.7]
    # What a reading sends to the voice: the words between the marks
    assert pl.unread_chars("One two [pause 1] three.") == len("One two") + len("three.")
    assert pl.unread_chars("  Plain words. ") == len("Plain words.") and pl.unread_chars("[pause] [pause 2]") == 0
    # Claude reads the line as it is said (the fact-checker sees the marks, since its correction is read aloud)
    assert pl.spoken(marked["scenes"][0]) == "One two three." and pl.spoken(marked["scenes"][0], marks=True) == "One two [pause 1] three."
    assert pl.pause_note(marked) == pl.PAUSE_NOTE and pl.pause_note(plain) == ""
    # A translation is of the words: a pause added or changed leaves the one that was made as it is
    assert pl.script_hash(dict(marked, title="T")) == pl.script_hash(dict(plain, title="T"))
    assert pl.script_hash(dict(plain, title="T")) != pl.script_hash({"title": "T", "scenes": [{"narration": "One two."}, {"narration": "Four five."}]})


# ---------------------------------------------------------------------------- the reading
@needs_ffmpeg
def test_the_voice_reads_the_words_between_the_marks_and_the_app_makes_the_quiet(fakes, monkeypatch, tmp_path):
    reader = Reader(fakes)
    monkeypatch.setattr(pl, "tts", reader)
    video = tmp_path / "video"
    video.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    mp3, align = work / "line.mp3", work / "line.json"
    first, second, third = "Hold out a pen and let go.", "It falls.", "But why?"
    pl.speak(f"{first} [pause] {second} [pause 1.2] {third}", mp3, align, "The scene [pause] before.", "The scene after.",
             project=video)
    # Each part is a reading of its own, told what is said before and after it (never a mark)
    assert reader.read == [(first, "The scene before.", f"{second} {third} The scene after."),
                           (second, f"The scene before. {first}", f"{third} The scene after."),
                           (third, f"The scene before. {first} {second}", "The scene after.")]
    assert sorted(f.name for f in work.iterdir()) == ["line.json", "line.mp3"], "the parts were only on the way"
    assert pl.media_duration(mp3) == pytest.approx(tone(first) + 0.5 + tone(second) + 1.2 + tone(third), abs=0.15)
    # One set of timings for the whole clip: the words as said, each part moved to its place
    timed = pl.load_json(align)
    said = f"{first} {second} {third}"
    assert "".join(timed["characters"]) == said and len(timed["start"]) == len(timed["end"]) == len(said)
    assert timed["start"] == sorted(timed["start"]) and all(e >= s for s, e in zip(timed["start"], timed["end"]))
    words = pl.word_timings(timed)
    assert [w for w, _, _ in words] == said.split()
    go, it, falls, but = words[6], words[7], words[8], words[9]
    assert go[2] == pytest.approx(tone(first), abs=0.02)
    assert it[1] - go[2] == pytest.approx(0.5, abs=0.06) and but[1] - falls[2] == pytest.approx(1.2, abs=0.06)
    # And the quiet is quiet: nothing between the parts, the voice on either side
    pcm = samples(mp3, tmp_path)
    peak = max(abs(x) for x in pcm)
    assert loudest(pcm, go[2] + 0.1, it[1] - 0.1) < peak * 0.02 and loudest(pcm, falls[2] + 0.1, but[1] - 0.1) < peak * 0.02
    assert min(loudest(pcm, go[2] - 0.3, go[2] - 0.1), loudest(pcm, it[1] + 0.1, it[1] + 0.3),
               loudest(pcm, but[1] + 0.1, but[1] + 0.3)) > peak * 0.5
    # Every part is a spend of its own, for its own characters
    assert [(c["service"], c["what"], c["characters"]) for c in pl.load_costs(video)] == [
        ("ElevenLabs", "Narration (part 1 of 3)", len(first)), ("ElevenLabs", "Narration (part 2 of 3)", len(second)),
        ("ElevenLabs", "Narration (part 3 of 3)", len(third))]

    # A mark before the first word waits first; one after the last word waits last
    reader.read.clear()
    pl.speak("[pause 1] Now. [pause 0.6]", mp3, align, project=video)
    assert reader.read == [("Now.", "", "")]
    assert pl.media_duration(mp3) == pytest.approx(1.0 + tone("Now.") + 0.6, abs=0.12)
    timed = pl.load_json(align)
    assert "".join(timed["characters"]) == "Now." and timed["start"][0] == pytest.approx(1.0, abs=0.03)
    pcm = samples(mp3, tmp_path)
    peak = max(abs(x) for x in pcm)
    assert loudest(pcm, 0.0, 0.9) < peak * 0.02 and loudest(pcm, 1.1, 1.5) > peak * 0.5
    assert loudest(pcm, 1.0 + tone("Now.") + 0.1, 1.0 + tone("Now.") + 0.5) < peak * 0.02

    # Marks and nothing to say: refused before anything is sent. Words without marks: one reading, as ever
    reader.read.clear()
    with pytest.raises(ValueError, match="only pauses"):
        pl.speak("[pause] [pause 2]", mp3, align, project=video)
    pl.speak("Plain words.", mp3, align, "Before [pause 2] it.", project=video)
    assert reader.read == [("Plain words.", "Before it.", "")]
    assert "".join(pl.load_json(align)["characters"]) == "Plain words."


@needs_ffmpeg
def test_a_part_without_timings_has_its_words_spread_over_its_length(fakes, monkeypatch, tmp_path):
    """A voice whose timings did not come (a failed listen) still gives a joined clip with timings for every word."""
    def no_timings(text, mp3, align_path, prev_text="", next_text="", voice_id=None, speed=None):
        fakes.tts(text, mp3, align_path, prev_text, next_text, voice_id, speed)
        if text == "It falls.":
            align_path.unlink()

    monkeypatch.setattr(pl, "tts", no_timings)
    mp3, align = tmp_path / "line.mp3", tmp_path / "line.json"
    pl.speak("Let go. [pause 0.4] It falls.", mp3, align, project=tmp_path)
    words = pl.word_timings(pl.load_json(align))
    assert [w for w, _, _ in words] == ["Let", "go.", "It", "falls."]
    assert words[2][1] - words[1][2] == pytest.approx(0.4, abs=0.06)
    assert words[3][2] == pytest.approx(pl.media_duration(mp3), abs=0.12)


# ---------------------------------------------------------------------------- a video's narration
@needs_ffmpeg
def test_changing_only_a_pause_reads_nothing_again_and_regenerate_reads_it_all(client, fakes, monkeypatch):
    reader = Reader(fakes)
    monkeypatch.setattr(pl, "tts", reader)
    slug, P = new_project(client)
    run_job(client, slug, action="voiceover")
    lines = [s["narration"] for s in project(client, slug)["script"]["scenes"]]
    assert reader.said() == lines and len(lines) == 4
    a, b = "This is narration number 1", "for the test video."
    assert lines[1] == f"{a} {b}"
    mp3, parts_dir = pl.audio_files(P, 1)["mp3"], P / "audio" / "parts"
    plain_seconds = pl.media_duration(mp3)

    def save(narration):
        s = project(client, slug)["script"]
        s["scenes"][1]["narration"] = narration
        r = client.put(f"/api/projects/{slug}/script", headers=H, json={"script": s})
        assert r.status_code == 200, r.get_json()
        return r.get_json()

    def estimate(action="voiceover", **body):
        r = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": action, **body})
        assert r.status_code == 200, r.get_json()
        return [(i["service"], i["what"], i["chars"]) for i in r.get_json()["items"]]

    def narrate(action="voiceover", **body):
        reader.read.clear()
        run_job(client, slug, action=action, **body)
        return reader.said()

    # A pause goes into the line: the scene is narrated again, in the two parts around it
    p = save(f"{a} [pause] {b}")
    assert p["script"]["scenes"][1]["narration"] == f"{a} [pause] {b}", "kept as written"
    assert (p["words"], p["chars"]) == pl.narration_stats({"scenes": [{"narration": x} for x in lines]})
    assert p["voice_todo"] == [1] and p["voice_todo_chars"] == len(a) + len(b)
    assert estimate() == [("ElevenLabs", "narrate 1 scene", len(a) + len(b))]
    assert narrate() == [a, b]
    assert reader.read[0][1:] == (lines[0], f"{b} {lines[2]}") and reader.read[1][1:] == (f"{lines[0]} {a}", lines[2])
    assert sorted(f.suffix for f in parts_dir.iterdir()) == [".json", ".json", ".mp3", ".mp3"]
    assert pl.audio_files(P, 1)["txt"].read_text(encoding="utf-8") == f"{a} [pause] {b}"
    assert project(client, slug)["voice_todo"] == []
    with_pause = pl.media_duration(mp3)
    assert with_pause == pytest.approx(tone(a) + 0.5 + tone(b), abs=0.12) and with_pause > plain_seconds
    timeline = pl.load_json(P / "timeline.json")
    assert timeline[1]["speech"] == pytest.approx(with_pause, abs=0.01)
    # The captions show the words and wait through the pause
    script = pl.load_json(P / "script.json")
    words = pl.scene_words(P, 1, script["scenes"][1], timeline[1])
    assert [w for w, _, _ in words] == f"{a} {b}".split()
    assert words[5][1] - words[4][2] == pytest.approx(0.5, abs=0.06)
    cues = pl.build_cues(P, script, timeline)
    assert not [text for _, _, text in cues if "[" in text or "pause" in text.lower()]

    # Only the pause changes: nothing to read and nothing to pay, the same readings, a longer clip
    kept = {f.name: f.read_bytes() for f in parts_dir.iterdir()}
    p = save(f"{a} [pause 1.5] {b}")
    assert p["voice_todo"] == [1] and p["voice_todo_chars"] == 0
    assert estimate() == [("ElevenLabs", "narrate 1 scene", 0)]
    assert narrate() == []
    assert pl.media_duration(mp3) == pytest.approx(with_pause + 1.0, abs=0.08)
    assert {f.name: f.read_bytes() for f in parts_dir.iterdir()} == kept
    assert pl.audio_files(P, 1)["txt"].read_text(encoding="utf-8") == f"{a} [pause 1.5] {b}"

    # A pause somewhere else: only words never read on their own are read; the parts no line uses are dropped
    c, d = "This is narration", "number 1 for the test video."
    p = save(f"{c} [pause] {d}")
    assert p["voice_todo_chars"] == len(c) + len(d)
    assert narrate() == [c, d]
    assert len(list(parts_dir.iterdir())) == 4 and not set(kept) & {f.name for f in parts_dir.iterdir()}
    p = save(f"{c} [pause] number 1 [pause 0.3] {b}")
    assert p["voice_todo_chars"] == len("number 1") + len(b)
    assert narrate() == ["number 1", b]
    assert len(list(parts_dir.iterdir())) == 6

    # "Regenerate voice" is a new reading of every part, and is estimated as one
    assert estimate("revoice", scene=1) == [("ElevenLabs", "narrate scene 2 again", len(c) + len("number 1") + len(b))]
    assert narrate("revoice", scene=1) == [c, "number 1", b]
    assert project(client, slug)["voice_todo"] == []

    # A kept part is a reading in one voice at one speed: another voice, or another speed, reads it again
    text, mine = f"{c} [pause] number 1 [pause 0.3] {b}", pl.video_voice(P)
    assert pl.unread_chars(text, parts_dir, mine) == 0
    assert pl.unread_chars(text, parts_dir, {**mine, "from": "video", "voice_id": "anotherVoice"}) == len(c) + len("number 1") + len(b)
    assert pl.unread_chars(text, parts_dir, dict(mine, speed=0.9)) == len(c) + len("number 1") + len(b)
    assert pl.voice_print(mine) != pl.voice_print(dict(mine, provider="kokoro", voice_id="af_heart"))

    # Without its marks the line is one reading again, and nothing is kept
    save(lines[1])
    narrate()
    assert lines[1] in reader.said() and not parts_dir.exists()
    assert pl.media_duration(mp3) == pytest.approx(plain_seconds, abs=0.05)


def test_a_scene_of_only_pauses_is_refused_wherever_it_is_typed(client, fakes, monkeypatch):
    slug, P = new_project(client)
    s = project(client, slug)["script"]
    s["scenes"][0]["narration"] = "[pause] [pause 2]"
    r = client.put(f"/api/projects/{slug}/script", headers=H, json={"script": s})
    assert r.status_code == 400 and "Scene 1: the narration holds only pauses" in r.get_json()["error"]
    s["scenes"][0]["narration"] = "  One two [pause 1] three.  "
    r = client.put(f"/api/projects/{slug}/script", headers=H, json={"script": s})
    assert r.status_code == 200 and r.get_json()["script"]["scenes"][0]["narration"] == "One two [pause 1] three."
    # The Assistant's own edit: a mark goes in as written, and marks alone are refused with what to do
    monkeypatch.setenv("ASSISTANT", "on")
    pl.configure()
    text, bad = pl.run_tool(wu.ASSISTANT_HOST, slug, "set_narration", {"project": "", "scene": 2, "narration": "Wait. [pause 0.8] Now go."})
    assert not bad and json.loads(text)["done"] == "scene 2's narration changed"
    assert pl.load_json(P / "script.json")["scenes"][1]["narration"] == "Wait. [pause 0.8] Now go."
    text, bad = pl.run_tool(wu.ASSISTANT_HOST, slug, "set_narration", {"project": "", "scene": 2, "narration": "[pause 2]"})
    assert bad and "holds only pauses" in text
    assert pl.load_json(P / "script.json")["scenes"][1]["narration"] == "Wait. [pause 0.8] Now go."
    # What the Assistant is told about a scene counts its words, not its marks, and shows the line as written
    line = pl.scene_line(1, {"narration": "Wait. [pause 0.8] Now go.", "visual": {"source": "nasa", "query": "x"}}, {}, 0.0, 3.0)[0]
    assert "3 words" in line and "'Wait. [pause 0.8] Now go.'" in line
    assert "[pause 0.8] for its length in seconds" in pl.ASSIST_SYSTEM
    described = {d["name"]: d["description"] for d in pl.assist_definitions()}["set_narration"]
    assert "[pause] or [pause 0.8] in it is a stop for the voice" in described


@needs_ffmpeg
def test_a_narration_made_in_the_editor_can_pause_too(client, fakes, monkeypatch):
    reader = Reader(fakes)
    monkeypatch.setattr(pl, "tts", reader)
    slug, p = animation(client, "Narration with a pause")
    text, said = "Mars looks red. [pause 0.6] Its dust is rusty.", "Mars looks red. Its dust is rusty."
    read = len("Mars looks red.") + len("Its dust is rusty.")
    e = client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "editor_narrate", "text": text}).get_json()
    assert [(i["service"], i["what"], i["chars"]) for i in e["items"]] == [("ElevenLabs", f"narrate {read} characters", read)]
    for only in ("[pause]", " [pause 2] [pause] "):
        assert client.post(f"/api/projects/{slug}/estimate", headers=H, json={"action": "editor_narrate", "text": only}).status_code == 400
        assert client.post(f"/api/projects/{slug}/jobs", headers=H, json={"action": "editor_narrate", "text": only}).status_code == 400
    with pytest.raises(ValueError, match="Type what the voice should say"):
        pl.editor_narrate(p, "[pause 1]")
    assert reader.read == [], "nothing was sent"
    j = run_job(client, slug, action="editor_narrate", text=text, name="")
    assert j["label"] == f"Narrate {read} characters with ElevenLabs"
    doc = pl.load_document(p)
    [aid] = [k for k, a in doc["assets"].items() if ((a.get("prov") or {}).get("ai") or {}).get("job") == j["id"]]
    a = doc["assets"][aid]
    assert a["name"] == f"Narration · {said}" and a["prov"]["ai"]["text"] == text, "named by its words, kept as typed"
    assert reader.said() == ["Mars looks red.", "Its dust is rusty."]
    words = pl.word_timings(pl.load_json(p / a["align"]))
    assert [w for w, _, _ in words] == said.split() and words[3][1] - words[2][2] == pytest.approx(0.6, abs=0.06)
    assert a["frames"] == pytest.approx((tone("Mars looks red.") + 0.6 + tone("Its dust is rusty.")) * pl.FPS, abs=4)
    media = sorted(f.name for f in (p / "editor" / "media").iterdir() if f.name.startswith(aid) and f.suffix in (".mp3", ".json"))
    assert media == [f"{aid}.align.json", f"{aid}.mp3"], "no part is left beside it"
    costs = pl.load_costs(p)[-2:]
    assert [(c["characters"], c["job"]) for c in costs] == [(15, j["id"]), (18, j["id"])]
    assert costs[0]["what"] == f"Narration in the Editor: Narration · {said} (part 1 of 2)"


# ---------------------------------------------------------------------------- Claude's stops
def test_a_stop_goes_in_only_where_the_words_are_found_once():
    add = pl.add_breath
    assert add(GRAVITY, "and let go.") == GRAVITY.replace("let go. ", "let go. [pause] ")
    assert add(GRAVITY, "It falls") == GRAVITY.replace("It falls. ", "It falls. [pause] "), "its full stop stays with it"
    assert add(GRAVITY, "it   FALLS.") == GRAVITY.replace("It falls. ", "It falls. [pause] "), "however it is spaced or cased"
    assert add(GRAVITY, "But why?") == GRAVITY.replace("But why? ", "But why? [pause] "), "the exact words win over a near match"
    assert add(GRAVITY, "or which way") == GRAVITY.replace("which way, ", "which way, [pause] ")
    assert add('She said "stop." Then he ran.', 'said "stop') == 'She said "stop." [pause] Then he ran.'
    for nowhere in ("why", "anything at all?", "at all", "out a pe", "old out a pen", "a pen that is not there", "", "   ",
                    " ".join(["word"] * 13)):
        assert add(GRAVITY, nowhere) is None, nowhere   # twice, at the end, inside a word, not there, too long


def breaths(*entries):
    """A fake Claude that asks for a stop after these words: (scene, [words, ...])."""
    def fake(model, system, prompt, schema, max_tokens=16000, task=""):
        breaths.prompt = prompt
        return schema(scenes=[{"scene": i, "transition": "default", "motion": "", "pause_after": 0, "pause_visual": "",
                               "beat": 0, "breaths": list(words)} for i, words in entries])
    return fake


def direction_script() -> dict:
    visual = {"source": "stock_video", "query": "x", "motion": "Still."}
    lines = ["Hold out a pen and let go. It falls. But why? Nobody knows.",
             "Gravity pulls. Or does it? Nobody ever felt a pull.",
             "One line here. And one more [pause] of the creator's own.",
             "",
             "A fourth line. With two sentences.",
             "A fifth line. With two sentences.",
             "A sixth line. With two sentences.",
             "A seventh line. With two sentences.",
             "The last line. With two sentences."]
    return {"title": "Gravity", "scenes": [dict({"narration": text, "visual": dict(visual)}, **({} if text else {"seconds": 3}))
                                           for text in lines]}


def test_claude_marks_a_few_stops_inside_lines_with_its_direction(monkeypatch):
    script = direction_script()
    before = [s["narration"] for s in script["scenes"]]
    monkeypatch.setattr(pl, "claude_json", breaths(
        (0, ["and let go.", "It falls.", "But why?"]),   # at most two in a scene
        (2, ["One line here."]),                        # has the creator's own pauses
        (3, ["anything"]),                              # a silent scene
        (5, ["words that are not in it"]),              # cannot be placed: not counted
        (1, ["Or does it?"]),
        (4, ["A fourth line."]),                        # over the most scenes that get any (8 narrated: 2)
        (42, ["nowhere"])))
    added = pl.suggest_direction(script)
    assert added == {"transitions": 0, "motions": 0, "pauses": 0, "beats": 0, "breaths": 3, "origin": None}
    after = [s["narration"] for s in script["scenes"]]
    assert after[0] == "Hold out a pen and let go. [pause] It falls. [pause] But why? Nobody knows."
    assert after[1] == "Gravity pulls. Or does it? [pause] Nobody ever felt a pull."
    assert after[2:] == before[2:]
    assert "5. breaths: places inside this scene's narration" in breaths.prompt
    assert "at most 2 scene(s) in the whole video get any, at most 2 in one scene" in breaths.prompt
    assert "2. One line here. And one more of the creator's own. [its visual shows: x]" in breaths.prompt, "Claude sees what is said"
    # Asked again, the scenes that have their stops keep them as they are
    monkeypatch.setattr(pl, "claude_json", breaths((0, ["Hold out a pen"]), (1, ["Gravity pulls."])))
    assert pl.suggest_direction(script)["breaths"] == 0 and [s["narration"] for s in script["scenes"]] == after
    # Only the scenes asked for
    script = direction_script()
    monkeypatch.setattr(pl, "claude_json", breaths((0, ["and let go."]), (1, ["Or does it?"])))
    assert pl.suggest_direction(script, [1])["breaths"] == 1
    assert script["scenes"][0]["narration"] == before[0] and "[pause]" in script["scenes"][1]["narration"]
    # Switched off in Settings: Claude is not asked for any, and none goes in whatever it answers
    script = direction_script()
    monkeypatch.setattr(pl, "CLAUDE_VOICE_PAUSES", False)
    monkeypatch.setattr(pl, "claude_json", breaths((0, ["and let go."])))
    assert pl.suggest_direction(script)["breaths"] == 0 and [s["narration"] for s in script["scenes"]] == before
    assert "5. breaths: an empty list for every scene." in breaths.prompt


def test_the_fact_checker_is_told_to_keep_the_marks_only_when_there_are_some(monkeypatch, tmp_path):
    seen = []

    def research(model, system, prompt, searches):
        seen.append(prompt)
        return "No issues found.", 1

    monkeypatch.setattr(pl, "claude_research", research)
    monkeypatch.setattr(pl, "claude_json", lambda model, system, prompt, schema, max_tokens=16000, task="":
                        schema(issues=[], claims_to_verify=[]))
    channel = pl.project_channel(tmp_path)
    plain = {"title": "T", "scenes": [{"narration": "One line."}, {"narration": "Another line."}]}
    marked = {"title": "T", "scenes": [{"narration": "One line."}, {"narration": "Another [pause 0.8] line."}]}
    pl.fact_check(plain, tmp_path, channel)
    pl.fact_check(marked, tmp_path, channel)
    assert "[pause" not in seen[0]
    assert "1. Another [pause 0.8] line." in seen[1] and seen[1].endswith(pl.PAUSE_NOTE)
    assert "keep each one where it is" in pl.PAUSE_NOTE


# ---------------------------------------------------------------------------- settings and pages
def test_how_long_a_pause_lasts_and_claudes_stops_are_settings(client):
    loaded = client.get("/api/status").get_json()["settings"]
    assert loaded["VOICE_PAUSE"] == 0.5 and loaded["CLAUDE_VOICE_PAUSES"] is True
    r = client.put("/api/settings", json={"VOICE_PAUSE": 0.8, "CLAUDE_VOICE_PAUSES": False}, headers=H)
    assert r.status_code == 200, r.get_json()
    env = wu.ENV_PATH.read_text(encoding="utf-8")
    assert "\nVOICE_PAUSE=0.8\n" in env and "\nCLAUDE_VOICE_PAUSES=false\n" in env
    assert pl.VOICE_PAUSE == 0.8 and pl.CLAUDE_VOICE_PAUSES is False
    assert pl.pause_parts("One [pause] two")[0] == ("One", 0.8)
    for bad in (5, 0, -1):
        r = client.put("/api/settings", json={"VOICE_PAUSE": bad}, headers=H)
        assert r.status_code == 400 and "VOICE_PAUSE" in r.get_json()["error"], bad
    assert pl.VOICE_PAUSE == 0.8
    example = (Path(pl.__file__).resolve().parent / ".env.example").read_text(encoding="utf-8")
    assert "\nVOICE_PAUSE=0.5\n" in example and "\nCLAUDE_VOICE_PAUSES=true\n" in example


def test_the_pages_offer_a_pause_and_read_a_mark_as_the_app_does():
    root = Path(pl.__file__).resolve().parent / "webui"
    app, editor = (root / "app.js").read_text(encoding="utf-8"), (root / "editor.js").read_text(encoding="utf-8")
    assert pl.SPEECH_PAUSE.pattern == r"\[\s*pause(?![a-z])([^\]]*)\]"
    mark = r"/\[\s*pause(?![a-z])[^\]]*\]/gi"
    assert f"const PAUSE_MARK = {mark};" in app and mark in editor
    assert 'class: "scene-add-pause"' in app and '"Add a pause at cursor"' in app
    assert "narration.value = `${before} [pause] ${after}`;" in app
    assert '` · ${p} pause${p === 1 ? "" : "s"} inside`' in app
    assert 'num("VOICE_PAUSE", 0.1, 3, 0.05)' in app and "vals.CLAUDE_VOICE_PAUSES = e.target.checked" in app
    assert "Type [pause] where the voice should stop for a moment ([pause 0.8] for its length in seconds)" in editor
