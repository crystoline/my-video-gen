"""Shared setup for the tests.

Everything runs in a temporary folder with fake versions of the paid services (Claude, ElevenLabs,
stock searches, YouTube), so the tests never read your API keys, never touch projects/, topics.txt
or .env, and never spend anything. Tests that need FFmpeg are skipped when it is not installed.

Run them with:  .venv/bin/python -m pytest
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="mvg-tests-"))

# Set before pipeline is imported. load_dotenv never overrides variables that already exist,
# so these win over anything in your .env.
TEST_ENV = {
    "PROJECTS_DIR": str(TMP / "projects"),
    "MUSIC_PATH": "", "MUSIC_VOLUME": "0.1", "MUSIC_DUCKING": "true", "VOICE_TONE": "soft", "CROSSFADE": "0.5",
    "TRANSITION": "", "SCENE_PAUSE": "", "END_PAUSE": "",
    "VOICE_STABILITY": "0.5", "VOICE_SIMILARITY": "0.75", "VOICE_STYLE": "0", "VOICE_SPEAKER_BOOST": "true",
    "VOICE_SPEED": "1.0", "VOICE_PAUSE": "", "CLAUDE_VOICE_PAUSES": "", "VOICE_PACE_LIMIT": "", "RENDER_JOBS": "", "OUTPUT_SIZE": "", "SHOT_SECONDS": "", "AUTO_CHAPTERS": "false",
    "PEXELS_API_KEY": "", "PIXABAY_API_KEY": "", "UNSPLASH_ACCESS_KEY": "", "SMITHSONIAN_API_KEY": "",
    "VISUAL_PROVIDERS": "", "ALLOW_SHARE_ALIKE": "", "KEEP_UPLOADS": "", "AUTO_PICK": "", "ANTHROPIC_VISION_MODEL": "",
    "FAL_KEY": "", "AI_VISUALS": "", "AI_IMAGE_MODEL": "", "AI_VIDEO_MODEL": "", "AI_IMAGE_COST": "", "AI_IMAGE_SIZE": "", "AI_VIDEO_COST": "",
    "AI_ANIMATE_MODEL": "", "AI_ANIMATE_COST": "", "AI_REMOVE_BG_MODEL": "", "AI_REMOVE_BG_COST": "", "AI_MODEL3D_MODEL": "", "AI_MODEL3D_COST": "", "AI_TAKES": "",
    "CLAUDE_IMAGE_PROMPTS": "", "CLAUDE_DIRECTION": "", "CLAUDE_MOTION_CHECK": "off",
    "AUTO_AI_IMAGES": "", "AUTO_AI_CLIPS": "", "AUTO_APPLY_FIXES": "", "EDITOR_REVISIONS": "", "EDITOR_PROXY_HEIGHT": "", "EDITOR_CHUNK_SECONDS": "", "EDITOR_DUCK_DB": "",
    "LIBRARY_DIR": str(TMP / "library"), "AI_STYLE_CARTOON": "", "AI_STYLE_ANIME": "", "AI_STYLE_REALISTIC": "", "AI_CHARACTER_PROMPT": "",
    "ANTHROPIC_API_KEY": "test-not-a-real-key", "ELEVENLABS_API_KEY": "test-not-a-real-key",
    "ELEVENLABS_VOICE_ID": "test-voice", "ELEVENLABS_COST_PER_1K": "", "ANTHROPIC_MODEL": "claude-sonnet-5-5",
    "MINIMAX_MODEL": "", "MINIMAX_COST_PER_1K": "", "KOKORO_COST_PER_1K": "", "VOICE_TIMINGS": "", "FAL_STT_MODEL": "",
    "FAL_STT_COST_PER_MIN": "", "KOKORO_ENGINE": "", "KOKORO_LOCAL_DIR": str(TMP / "kokoro"), "CHARACTER_SIZE": "", "DRAWING_MODEL": "", "DRAWING_STYLE": "", "DRAWING_SECONDS": "", "DRAW_COLOURS": "", "DRAW_STEADY": "", "DRAW_STARTER_POSES": "", "CHART_ANIMATE": "", "CHART_SECONDS": "", "CHART_THEME": "", "DESCRIPTION_CLOSING": "", "DESCRIPTION_HASHTAGS": "", "KIDS_VOICE": "", "KIDS_VOICE_SPEED": "", "CHARACTER_VOICES": "",
    "ANTHROPIC_FACTCHECK_MODEL": "claude-opus-5-5",
    "YT_CLIENT_SECRETS": str(TMP / "client_secret.json"), "YT_TOKEN": str(TMP / "youtube_token.json"),
    "INSTAGRAM_ACCESS_TOKEN": "", "INSTAGRAM_USER_ID": "", "INSTAGRAM_API": "", "INSTAGRAM_UPLOAD": "", "INSTAGRAM_API_VERSION": "",
    "CHANNELS_FILE": str(TMP / "channels.json"),
    "ASSISTANT": "", "ASSISTANT_MODEL": "", "ASSISTANT_EFFORT": "", "ASSISTANT_MAX_STEPS": "", "ASSISTANT_MAX_CHIPS": "", "ASSISTANT_FILE_CHARS": "", "ASSISTANT_FRAMES": "", "ASSISTANT_LOOK": "", "ASSISTANT_CACHE_HOUR": "", "ASSISTANT_CHIPS": "", "ASSISTANT_SUGGESTIONS": "", "ASSISTANT_SUGGESTIONS_AUTO": "",
    "ASSISTANT_FALLBACK": "", "ASSISTANT_STREAM": "", "ASSISTANT_DIR": str(TMP / "assistant"),
    # No test finds a Blender by accident: the ones that need one say where it is (helpers.fake_blender, needs_blender)
    "SCENES_3D": "", "BLENDER_PATH": str(TMP / "no-blender"), "SCENE3D_SAMPLES": "", "SCENE3D_STEP": "", "SCENE3D_STALL": "", "SCENE3D_CARD_MINUTES": "",
    "SCENE3D_LEVEL": "", "SCENE3D_FINISH": "",
}
os.environ.update(TEST_ENV)
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True

import pipeline as pl  # noqa: E402
import webui as wu     # noqa: E402

_worker_started = False


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(TMP, ignore_errors=True)


@pytest.fixture(autouse=True)
def clean_settings():
    """Undo any setting a test changed (environment and pipeline globals)."""
    saved = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(saved)
    pl.configure()


@pytest.fixture(autouse=True)
def quick_uploads(monkeypatch):
    """An upload that breaks tries again at once in a test (TASK-144), and no test starts with another's upload
    speed: the file that keeps it is beside the tests' stand-in sign-in."""
    monkeypatch.setattr(pl, "UPLOAD_WAITS", (0,) * len(pl.UPLOAD_WAITS))
    pl.speed_path().unlink(missing_ok=True)
    yield
    pl.speed_path().unlink(missing_ok=True)


@pytest.fixture()
def client(tmp_path):
    """Flask test client with the job worker running, and .env / topics.txt pointing at temporary copies."""
    global _worker_started
    if not _worker_started:
        threading.Thread(target=wu.worker, daemon=True, name="test-jobs").start()
        threading.Thread(target=wu.worker, args=(wu.RENDER_QUEUE,), daemon=True, name="test-renders").start()
        _worker_started = True
    old = wu.ENV_PATH, wu.TOPICS_PATH
    wu.ENV_PATH = tmp_path / ".env"
    shutil.copy(ROOT / ".env.example", wu.ENV_PATH)
    wu.TOPICS_PATH = tmp_path / "topics.txt"
    wu.TOPICS_PATH.write_text("# queue comment\nTopic A\nTopic B\n", encoding="utf-8")
    yield wu.app.test_client()
    wu.ENV_PATH, wu.TOPICS_PATH = old


@pytest.fixture()
def fakes(monkeypatch):
    """Fake every step that costs money. Returns a namespace that records calls."""
    from helpers import Fakes
    f = Fakes()
    monkeypatch.setattr(pl, "write_script", f.write_script)
    monkeypatch.setattr(pl, "fact_check", f.fact_check)
    monkeypatch.setattr(pl, "plan_visuals", f.plan_visuals)
    monkeypatch.setattr(pl, "write_image_prompts", f.write_image_prompts)
    monkeypatch.setattr(pl, "suggest_direction", f.suggest_direction)
    monkeypatch.setattr(pl, "plan_visuals_auto", f.plan_visuals_auto)
    monkeypatch.setattr(pl, "suggest_music_cues", f.suggest_music_cues)
    monkeypatch.setattr(pl, "find_visual", f.find_visual)
    monkeypatch.setattr(pl, "download", f.download)
    monkeypatch.setattr(pl, "tts", f.tts)
    monkeypatch.setattr(pl, "upload", f.upload)
    monkeypatch.setattr(pl, "upload_short", f.upload_short)
    for path in (pl.YT_CLIENT_SECRETS, pl.YT_TOKEN):   # a stand-in YouTube sign-in, since uploads are faked too
        if not path.exists():
            path.write_text("{}", encoding="utf-8")
    return f
