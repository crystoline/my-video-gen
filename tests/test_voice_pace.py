"""A narration read too fast is noticed (TASK-114): each scene's reading is measured from its timings, in words a
minute, against the video's usual pace; one read much faster is named after the narration, shown on the Script tab
and found by the Assistant's health check, with the two things that help: another take, or a pause inside the line."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

import pipeline as pl
import webui as wu
from helpers import H, needs_ffmpeg, new_project, project, run_job


def timings(text: str, seconds: float, lead: float = 0.0) -> dict:
    """Timings for `text` read evenly over `seconds`, starting `lead` seconds into the clip."""
    step = seconds / len(text)
    return {"characters": list(text), "start": [lead + i * step for i in range(len(text))],
            "end": [lead + (i + 1) * step for i in range(len(text))]}


def test_a_reading_is_measured_in_words_a_minute_from_its_timings():
    text = "Hold out a pen and let go."
    assert pl.speech_pace(timings(text, 2.0)) == (7, pytest.approx(2.0))
    # The quiet before the first word and after the last is not speaking time
    lead = timings(text, 2.0, lead=0.5)
    lead["characters"] += [" "]
    lead["start"] += [2.5]
    lead["end"] += [3.5]
    assert pl.speech_pace(lead) == (7, pytest.approx(2.0))
    for nothing in ({"characters": [], "start": [], "end": []}, {"characters": [" "], "start": [0], "end": [1]},
                    {"characters": ["a"], "start": [1.0], "end": [1.0]}):
        assert pl.speech_pace(nothing) is None


class Paced:
    """A fake voice that reads each scene at a pace of its own: words a minute by the scene's number in its text
    ("narration number 2"), `usual` for any other text."""

    def __init__(self, fakes, paces: dict[int, float], usual: float = 160.0):
        self.fakes, self.paces, self.usual, self.read = fakes, paces, usual, []

    def __call__(self, text, mp3, align_path, prev_text="", next_text="", voice_id=None, speed=None):
        self.read.append(text)
        m = re.search(r"number (\d+)", text)
        wpm = self.paces.get(int(m.group(1)), self.usual) if m else self.usual
        seconds = len(text.split()) * 60 / wpm
        pl.run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"sine=frequency=330:duration={seconds:.3f}",
                "-ar", "44100", "-ac", "1", mp3])
        pl.save_json(align_path, timings(text, seconds))


def paces(client, slug) -> list:
    return [(i["audio"].get("pace") or None) for i in project(client, slug)["scene_info"]]


@needs_ffmpeg
def test_a_scene_read_much_faster_than_the_others_is_named_and_a_pause_settles_it(client, fakes, monkeypatch):
    fakes.scene_count = 6
    voice = Paced(fakes, {0: 236, 1: 167, 2: 150, 3: 172, 4: 122, 5: 163})
    monkeypatch.setattr(pl, "tts", voice)
    slug, P = new_project(client)
    assert paces(client, slug) == [None] * 6, "nothing is narrated yet"
    job = run_job(client, slug, action="voiceover")
    found = paces(client, slug)
    assert [round(x["wpm"]) for x in found] == [236, 167, 150, 172, 122, 163]
    assert all(x["usual"] == pytest.approx(165.0, abs=0.5) for x in found), "the median of the video's scenes"
    assert [x["fast"] for x in found] == [True, False, False, False, False, False]
    # The narration's log says so, with what helps
    said = [line for line in job["lines"] if "may sound rushed" in line]
    assert len(said) == 1 and "Scene 1 was read at 236 words a minute" in said[0] and "about 165" in said[0]
    assert "Regenerate voice" in said[0] and "[pause]" in said[0]
    # The Assistant's health check finds it, with the two fixes
    state = project(client, slug)
    rushed = [f for f in pl.health_findings(state) if f["code"] == "narration_rushed"]
    assert [(f["scene"], [(x["tool"], x["args"]) for x in f["fixes"]]) for f in rushed] == [
        (1, [("run_action", {"project": slug, "action": "revoice", "scene": 1}), ("set_narration", {"project": slug, "scene": 1})])]
    assert "236 words a minute" in rushed[0]["text"] and "about 165" in rushed[0]["text"]

    # How much faster counts is a setting; 0 switches the check off
    for limit, flagged in ((25, True), (40, True), (45, False), (0, False)):
        monkeypatch.setattr(pl, "VOICE_PACE_LIMIT", limit)
        assert paces(client, slug)[0]["fast"] is flagged, limit
    monkeypatch.setattr(pl, "VOICE_PACE_LIMIT", 25)

    # A line that was edited is not judged by its old reading
    s = state["script"]
    line = s["scenes"][0]["narration"]
    words = line.split()
    s["scenes"][0]["narration"] = f"{' '.join(words[:3])} [pause 0.8] {' '.join(words[3:6])} [pause 0.8] {' '.join(words[6:])}"
    assert client.put(f"/api/projects/{slug}/script", headers=H, json={"script": s}).status_code == 200
    assert paces(client, slug)[0] is None and paces(client, slug)[1]["fast"] is False
    # Narrated with its two pauses, the scene is no longer fast: the quiet is part of how it sounds
    job = run_job(client, slug, action="voiceover")
    now = paces(client, slug)[0]
    assert now["fast"] is False and now["wpm"] < 165
    assert not [line for line in job["lines"] if "may sound rushed" in line]
    assert not [f for f in pl.health_findings(project(client, slug)) if f["code"] == "narration_rushed"]


def test_a_video_needs_enough_scenes_before_one_can_stand_out(tmp_path, monkeypatch):
    """Judged from files alone: short lines and scenes that are silent, not narrated or changed are left out."""
    P = tmp_path / "video"
    (P / "audio").mkdir(parents=True)
    line = "This line has exactly eight words in it."

    def narrated(i, text, wpm):
        f = pl.audio_files(P, i)
        f["mp3"].write_bytes(b"sound")
        f["txt"].write_text(text, encoding="utf-8")
        pl.save_json(f["json"], timings(text, len(text.split()) * 60 / wpm))

    def scene(text):
        return {"narration": text, "visual": {"source": "nasa", "query": "x"}}

    script = {"scenes": [scene(line), scene(line), scene(line)]}
    for i, wpm in enumerate((240, 160, 150)):
        narrated(i, line, wpm)
    three = pl.narration_pace(P, script)
    assert [round(x["wpm"]) for x in three] == [240, 160, 150] and not any(x["fast"] for x in three), "three are too few"
    script["scenes"] += [scene(line), scene("Too short."), {"narration": "", "seconds": 3, "visual": {"source": "nasa", "query": "x"}},
                         scene(line), scene(line)]
    narrated(3, line, 170)
    narrated(4, "Too short.", 400)             # under eight words: never judged, and not part of the usual pace
    narrated(6, "An older wording of this line, read fast.", 400)   # the line was edited since
    found = pl.narration_pace(P, script)       # (scene 8 was never narrated)
    assert [x and round(x["wpm"]) for x in found] == [240, 160, 150, 170, None, None, None, None]
    assert found[0]["fast"] is True and found[0]["usual"] == pytest.approx(165.0, abs=0.5)
    # Timings that cannot be read are no measure, and the others are still judged
    pl.audio_files(P, 2)["json"].write_text("not json", encoding="utf-8")
    again = pl.narration_pace(P, script)
    assert again[2] is None and [x and round(x["wpm"]) for x in again[:4]] == [240, 160, None, 170]
    assert not any(x["fast"] for x in again if x), "three measured scenes are too few again"
    # A reading made again is measured again (the measure is kept only while its file is the same)
    narrated(2, line, 150)
    narrated(0, line, 168)
    fresh = pl.narration_pace(P, script)
    assert [x and round(x["wpm"]) for x in fresh[:4]] == [168, 160, 150, 170] and not any(x["fast"] for x in fresh if x)


def test_the_limit_is_a_setting_and_the_script_tab_says_what_helps(client):
    loaded = client.get("/api/status").get_json()["settings"]
    assert loaded["VOICE_PACE_LIMIT"] == 25
    r = client.put("/api/settings", json={"VOICE_PACE_LIMIT": 40}, headers=H)
    assert r.status_code == 200 and "\nVOICE_PACE_LIMIT=40\n" in wu.ENV_PATH.read_text(encoding="utf-8") and pl.VOICE_PACE_LIMIT == 40
    assert client.put("/api/settings", json={"VOICE_PACE_LIMIT": 0}, headers=H).status_code == 200 and pl.VOICE_PACE_LIMIT == 0
    for bad in (5, 150, -10):
        r = client.put("/api/settings", json={"VOICE_PACE_LIMIT": bad}, headers=H)
        assert r.status_code == 400 and "VOICE_PACE_LIMIT" in r.get_json()["error"], bad
    assert pl.VOICE_PACE_LIMIT == 0
    root = Path(pl.__file__).resolve().parent
    assert "\nVOICE_PACE_LIMIT=25\n" in (root / ".env.example").read_text(encoding="utf-8")
    app = (root / "webui" / "app.js").read_text(encoding="utf-8")
    assert 'chip("Read fast", "warn")' in app and 'class: "muted small scene-pace"' in app
    assert 'num("VOICE_PACE_LIMIT", 0, 100, 5)' in app
    described = {d["name"]: d["description"] for d in pl.assist_definitions()}["health_check"]
    assert "a narration read much faster than the video's others" in described
