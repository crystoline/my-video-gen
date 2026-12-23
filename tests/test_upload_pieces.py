"""A video goes to YouTube in pieces (TASK-144): the upload says how far it is, a break is gone on with from where
it was, by the same call or by a later one, and only an upload that cannot be gone on with is uncertain. YouTube here
is the stand-in on this computer (tests/youtube_standin.py): the Google library itself sends the pieces, to
127.0.0.1 and nowhere else."""
from __future__ import annotations

import hashlib
import os
from datetime import datetime, timedelta

import pytest
from googleapiclient.errors import HttpError

import pipeline as pl
from youtube_standin import StandIn

PIECE = 256 * 1024
BODY = {"snippet": {"title": "Why is Mars red?", "description": "Iron.", "tags": ["mars"], "categoryId": "28"},
        "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": False}}
SIX = [(i * PIECE, PIECE) for i in range(5)] + [(5 * PIECE, 1000)]   # the pieces of the test's file, each taken once


@pytest.fixture()
def standin(monkeypatch):
    """The stand-in, with pieces of 256 KiB whatever the speed, and the lines the upload logs (`lines`)."""
    s = StandIn()
    s.lines = []
    heard = s.lines.append
    monkeypatch.setattr(pl, "UPLOAD_FIRST_PIECES", 1)
    monkeypatch.setattr(pl, "UPLOAD_MOST_PIECES", 1)
    pl.LOG_HOOKS.append(heard)
    yield s
    pl.LOG_HOOKS.remove(heard)
    s.close()


def video(tmp_path, name: str = "video.mp4", pieces: int = 5, more: int = 1000):
    """A file of five pieces and a little more (1.3 MB), of bytes that are no video: the upload does not look."""
    path = tmp_path / name
    path.write_bytes(os.urandom(pieces * PIECE + more))
    return path


def sha(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def interrupted(standin, file, plan, body=BODY) -> str:
    """Upload with a connection that breaks as `plan` says and stays broken; then it is back. The error's text."""
    standin.plan = list(plan)
    with pytest.raises(pl.UploadInterrupted) as stopped:
        pl.upload_file(standin.youtube(), file, body)
    standin.down = 0
    return str(stopped.value)


def test_a_video_goes_in_pieces_and_says_how_far_it_is(standin, tmp_path):
    file = video(tmp_path)
    told = []
    video_id = pl.upload_file(standin.youtube(), file, BODY, progress=lambda *a: told.append(a))
    assert [v["id"] for v in standin.videos] == [video_id]
    made = standin.videos[0]
    assert made["sha256"] == sha(file) and made["bytes"] == file.stat().st_size and made["body"] == BODY
    assert standin.pieces == SIX and standin.begun == 1 and standin.asked == 0
    # When it begins and after every piece: the percent, and how much of how much
    assert [t[1] for t in told] == [0, 19, 39, 59, 79, 99, 100]
    assert all(t[0] == "Uploading to YouTube" and t[2] == 100 for t in told)
    assert told[0][3] == "0 KB of 1.3 MB" and told[2][3].startswith("524 KB of 1.3 MB") and told[-1][3] == "1.3 MB of 1.3 MB"
    assert not pl.session_path(file).exists(), "the upload's record goes when the video is there"
    # How fast it went is kept beside the sign-in, for the next upload's estimate
    assert pl.last_upload_speed() > 0 and pl.speed_path().parent == pl.YT_TOKEN.parent
    assert pl.upload_estimate(file)["seconds"] is not None and "at the last upload's speed" in pl.upload_words(file)
    # Without anyone to tell, the log says each new percent
    file2 = video(tmp_path, "two.mp4")
    pl.upload_file(standin.youtube(), file2, BODY)
    assert sum(line.rstrip().endswith("% (524 KB of 1.3 MB, under a minute left)") for line in standin.lines) == 1
    assert any("Sending 1.3 MB: under a minute at the last upload's speed" in line for line in standin.lines)


def test_an_upload_that_breaks_after_the_second_piece_goes_on_and_ends_with_one_video(standin, tmp_path):
    file = video(tmp_path)
    # The connection breaks while the third piece is sent (twice: the library sends a piece once more by itself)
    standin.plan = [None, None, "cut", "cut"]
    video_id = pl.upload_file(standin.youtube(), file, BODY)
    assert [v["id"] for v in standin.videos] == [video_id] and standin.videos[0]["sha256"] == sha(file)
    assert standin.begun == 1 and standin.asked == 1, "YouTube was asked how far the upload is; no new one was begun"
    assert standin.pieces == SIX, "every piece was taken once"
    broke = [line for line in standin.lines if "broke off" in line]
    assert len(broke) == 1 and "broke off at 39%" in broke[0] and "Asking YouTube how far it is" in broke[0]
    assert not pl.session_path(file).exists()
    # A break that lasts a few tries: each is said, and the upload goes on when the connection is back
    file2 = video(tmp_path, "two.mp4")
    standin.plan, standin.outage, standin.pieces = [None, None, "down"], 3, []
    video_id = pl.upload_file(standin.youtube(), file2, BODY)
    assert [v["id"] for v in standin.videos][1:] == [video_id] and standin.videos[1]["sha256"] == sha(file2)
    assert standin.pieces == SIX and standin.begun == 2
    assert sum("broke off at 39%" in line for line in standin.lines) == 1 + 2
    # A piece that arrived though its answer was lost is not sent again, and a server's error is tried again
    for n, plan in enumerate(([None, None, "lost", "cut"], [None, 503]), 3):
        again = video(tmp_path, f"{n}.mp4")
        standin.plan, standin.pieces, standin.asked = list(plan), [], 0
        video_id = pl.upload_file(standin.youtube(), again, BODY)
        assert standin.videos[-1]["id"] == video_id and standin.videos[-1]["sha256"] == sha(again) and len(standin.videos) == n
        assert standin.pieces == SIX and standin.asked == 1 and standin.begun == n


def test_an_upload_that_stays_broken_is_gone_on_with_by_the_next_call(standin, tmp_path):
    file = video(tmp_path)
    said = interrupted(standin, file, [None, None, "down"])
    assert "The upload stopped at 39% (524 KB of 1.3 MB sent)" in said and "YouTube could not be reached" in said
    assert "Nothing is lost" in said and "goes on from there" in said
    assert standin.videos == [] and standin.pieces == SIX[:2]
    assert sum("broke off at 39%" in line for line in standin.lines) == len(pl.UPLOAD_WAITS), "it tried again by itself first"
    kept = pl.upload_begun(file, BODY)
    assert kept["sent"] == 2 * PIECE and kept["size"] == file.stat().st_size and not kept["finishing"]
    assert kept["uri"].startswith(standin.url) and pl.session_path(file) == tmp_path / "upload_session.json"
    assert pl.upload_estimate(file)["begun"] == {"sent": 2 * PIECE, "started": kept["started"]}
    assert pl.upload_words(file).startswith("787 KB of 1.3 MB still to send")
    # The connection is back: the next call asks YouTube how far the upload is and sends the rest
    standin.pieces, told = [], []
    video_id = pl.upload_file(standin.youtube(), file, BODY, progress=lambda *a: told.append(a[1]))
    assert told[0] == 39 and told[-1] == 100
    assert [v["id"] for v in standin.videos] == [video_id] and standin.videos[0]["sha256"] == sha(file)
    assert standin.begun == 1 and standin.asked == 1 and standin.pieces == SIX[2:]
    assert any("Going on with the upload begun" in line and "524 KB of 1.3 MB was sent" in line for line in standin.lines)
    assert not pl.session_path(file).exists()


def test_a_last_piece_whose_answer_was_lost_makes_no_second_video(standin, tmp_path):
    # The last piece arrived and the video was made: asked how far the upload is, YouTube answers with the video
    file = video(tmp_path)
    standin.plan = [None] * 5 + ["lost", "cut"]
    video_id = pl.upload_file(standin.youtube(), file, BODY)
    assert [v["id"] for v in standin.videos] == [video_id] and standin.begun == 1 and standin.asked == 1
    # The same, and the connection stays broken: the upload is gone on with later, and the answer is the video made
    file2 = video(tmp_path, "two.mp4")
    said = interrupted(standin, file2, [None] * 5 + ["lost", "down"])
    assert "stopped at 99%" in said and pl.upload_begun(file2, BODY)["finishing"] and len(standin.videos) == 2
    standin.pieces = []
    assert pl.upload_file(standin.youtube(), file2, BODY) == standin.videos[1]["id"]
    assert len(standin.videos) == 2 and standin.pieces == [] and standin.begun == 2, "nothing was sent again"
    # YouTube no longer knows an upload whose last piece was on its way: that alone is uncertain, and no new upload
    # is begun (the library's own second sending of the piece is what gets the "not found")
    file3 = video(tmp_path, "three.mp4")
    standin.plan = [None] * 5 + ["gone"]
    with pytest.raises(pl.UploadUncertain) as lost:
        pl.upload_file(standin.youtube(), file3, BODY)
    assert "did not come back" in str(lost.value) and len(standin.videos) == 3 and standin.begun == 3
    assert not pl.session_path(file3).exists()
    # ...and so it is when the next call finds it gone
    file4 = video(tmp_path, "four.mp4")
    interrupted(standin, file4, [None] * 5 + ["lost", "down"])
    standin.forget()
    with pytest.raises(pl.UploadUncertain):
        pl.upload_file(standin.youtube(), file4, BODY)
    assert len(standin.videos) == 4 and standin.begun == 4 and not pl.session_path(file4).exists()


def test_an_upload_youtube_no_longer_knows_starts_again(standin, tmp_path):
    # Forgotten in the middle (none of it can be a video): the upload starts again, once
    file = video(tmp_path)
    interrupted(standin, file, [None, None, "down"])
    standin.forget()
    video_id = pl.upload_file(standin.youtube(), file, BODY)
    assert standin.begun == 2 and [v["id"] for v in standin.videos] == [video_id] and standin.videos[0]["sha256"] == sha(file)
    assert any("no longer knows the upload" in line for line in standin.lines)
    # An upload begun longer ago than YouTube keeps one is not gone on with at all
    file2 = video(tmp_path, "two.mp4")
    interrupted(standin, file2, [None, None, "down"])
    kept = pl.load_json(pl.session_path(file2))
    kept["started"] = (datetime.now() - timedelta(days=pl.UPLOAD_KEPT_DAYS, hours=1)).isoformat(timespec="seconds")
    pl.save_json(pl.session_path(file2), kept)
    assert pl.upload_begun(file2) is None and "begun" not in pl.upload_estimate(file2)
    standin.asked = 0
    pl.upload_file(standin.youtube(), file2, BODY)
    assert standin.begun == 4 and standin.asked == 0 and standin.videos[-1]["sha256"] == sha(file2)


def test_a_refused_upload_is_raised_as_it_is_and_an_unreachable_youtube_is_said(standin, tmp_path):
    file = video(tmp_path)
    standin.refuse = (403, "quotaExceeded")
    with pytest.raises(HttpError) as refused:
        pl.upload_file(standin.youtube(), file, BODY)
    assert "quotaExceeded" in str(refused.value) and standin.begun == 0 and not pl.session_path(file).exists()
    assert not any("Trying again" in line or "broke off" in line for line in standin.lines), "a refusal is not tried again"
    standin.refuse, standin.down = None, 10 ** 6
    with pytest.raises(RuntimeError) as unreachable:
        pl.upload_file(standin.youtube(), file, BODY)
    assert not isinstance(unreachable.value, (pl.UploadInterrupted, pl.UploadUncertain))
    assert "YouTube could not be reached" in str(unreachable.value) and "Nothing was sent" in str(unreachable.value)
    assert sum("Trying again" in line for line in standin.lines) == pl.UPLOAD_FIRST_WAITS
    assert standin.begun == 0 and not pl.session_path(file).exists() and pl.last_upload_speed() is None


def test_other_details_or_another_file_start_the_upload_again(standin, tmp_path):
    file = video(tmp_path)
    interrupted(standin, file, [None, None, "down"])
    other = {**BODY, "snippet": {**BODY["snippet"], "title": "Another title"}}
    assert pl.upload_begun(file, other) is None and pl.upload_begun(file) and pl.upload_begun(file, BODY)
    standin.pieces = []
    pl.upload_file(standin.youtube(), file, other)
    assert standin.begun == 2 and standin.asked == 0 and standin.pieces == SIX
    assert [v["body"]["snippet"]["title"] for v in standin.videos] == ["Another title"]
    # The file was made again since: what YouTube has is of another file
    interrupted(standin, file, [None, None, "down"])
    file.write_bytes(os.urandom(3 * PIECE + 5))
    assert pl.upload_begun(file) is None
    pl.upload_file(standin.youtube(), file, BODY)
    assert standin.begun == 4 and standin.videos[-1]["sha256"] == sha(file) and len(standin.videos) == 2


def test_what_is_said_of_an_upload_before_it_starts(tmp_path):
    assert [pl.megabytes(n) for n in (0, 400, 640_000, 12_400_000, 1_350_000_000)] == ["0 KB", "1 KB", "640 KB", "12.4 MB", "1.35 GB"]
    assert [pl.time_words(s) for s in (20, 60, 840, 7500)] == ["under a minute", "about 1 minute", "about 14 minutes", "about 2 h 05 min"]
    assert pl.time_words(840, about=False) == "14 minutes"
    # A piece is about fifteen seconds of the speed: one megabyte where no speed is known, 256 KiB at least, 32 MiB at most
    assert [pl.piece_size(speed) // PIECE for speed in (None, 15_000, 1_000_000, 50e6)] == [4, 1, 57, 128]
    file = tmp_path / "final.mp4"
    file.write_bytes(b"0" * 1_240_000)
    assert pl.upload_estimate(file) == {"bytes": 1_240_000, "speed": None, "seconds": None} and pl.upload_words(file) == "1.2 MB"
    pl.keep_upload_speed(100, 1)   # (less than a piece says nothing of the speed)
    assert pl.last_upload_speed() is None
    pl.keep_upload_speed(15_000 * 60, 60)
    assert pl.last_upload_speed() == 15_000 and pl.upload_estimate(file)["seconds"] == 83
    assert pl.upload_words(file) == "1.2 MB: about 1 minute at the last upload's speed (15 KB a second)"
    assert pl.upload_estimate(tmp_path / "none.mp4") == {"bytes": 0, "speed": 15_000, "seconds": None}


def test_the_assistants_card_says_the_file_and_knows_an_upload_that_is_gone_on_with():
    said = "12.4 MB: about 14 minutes at the last upload's speed (15 KB a second)"
    state = {"upload": {"words": said}, "short": {"upload": None}}
    assert pl.upload_told(None, "x", "upload", {}, state) == said and pl.upload_told(None, "x", "upload_short", {}, state) is None

    class Host:
        def call(self, method, url):
            assert (method, url) == ("GET", "/api/projects/x/editor/exports/r1")
            return {"upload": {"words": "7.2 MB of 12.4 MB still to send"}}

    assert pl.upload_told(Host(), "x", "editor_publish", {"export": "r1"}, {}) == "7.2 MB of 12.4 MB still to send"
    assert pl.upload_told(None, "x", "editor_publish", {"export": "r1"}, {}) is None, "what the app does not say is left out"
    # Going on with an upload that broke off chooses nothing new: the card says so, and no privacy of its own
    facts = pl.publish_facts("editor_publish", {"export": "r1", "resume": True}, {})
    assert facts["resume"] and "whose upload broke off" in facts["what"] and "privacy" not in facts and "begun with" in facts["note"]
    assert pl.assist_job_data("editor_publish", 0, {"export": "r1", "resume": True}) == {"export": "r1", "resume": True, "action": "editor_publish"}
    assert "options.resume" in pl.ASSIST_ACTIONS["editor_publish"][1] and "goes on from there" in pl.ASSIST_ACTIONS["upload"][1]
