"""Settings from .env, and the fixed sizes and encoder settings of the render.

configure() reads the settings at import and again after the web UI saves them; other modules read them
as config.NAME when they need them, so they always get the current value.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv


SCRIPT_DIR = Path(__file__).resolve().parent.parent   # the MyVideoGen folder (this file is in videogen/)
load_dotenv(SCRIPT_DIR / ".env")


def _path(name: str, default: str) -> Path:
    """A path from .env, relative to the MyVideoGen folder unless it is absolute (empty counts as unset)."""
    value = Path(os.getenv(name) or default)
    return value if value.is_absolute() else SCRIPT_DIR / value


# ----------------------------------------------------------------------------
# Configuration (set these in .env)
# ----------------------------------------------------------------------------
def _flag(name: str, default: bool) -> bool:
    value = os.getenv(name, "").strip().lower()
    return default if not value else value not in ("0", "false", "no", "off")


# Post-processing applied to the narration in the final mix (free, no re-synthesis needed).
# "natural" leaves the ElevenLabs audio untouched; "soft" and "warm" tame harsh "s" sounds and
# the 3 kHz presence peak and add a little low-end body.
VOICE_TONES = {
    "natural": [],
    "soft": ["highpass=f=70", "deesser=i=0.4", "equalizer=f=3200:t=q:w=1.0:g=-4",
             "treble=g=-4:f=7000", "bass=g=1.5:f=150"],
    "warm": ["highpass=f=70", "deesser=i=0.6", "equalizer=f=3000:t=q:w=1.0:g=-6",
             "treble=g=-7:f=6000", "bass=g=3:f=160"],
}


DEFAULT_PROVIDERS = "pexels,pixabay,unsplash,wikimedia,openverse,smithsonian,nasa"
# The children's narrator, and the voices characters are given in turn (MiniMax's, through fal.ai: soft and calm for
# the narrator; young, lively and varied for the characters)
DEFAULT_KIDS_VOICE = "minimax:Calm_Woman"
DEFAULT_CHARACTER_VOICES = ("minimax:Lively_Girl,minimax:Decent_Boy,minimax:Exuberant_Girl,minimax:Young_Knight,"
                            "minimax:Sweet_Girl_2,minimax:Casual_Guy,minimax:Lovely_Girl,minimax:Deep_Voice_Man,"
                            "minimax:Patient_Man,minimax:Friendly_Person")

# How one scene gives way to the next: a cut, or one of FFmpeg's xfade transitions (name: label). Each scene can
# choose its own (script.json "transition", the way it appears); the rest use TRANSITION. All last CROSSFADE seconds.
TRANSITIONS = {
    "fade": "Cross-fade", "cut": "Cut", "fadeblack": "Dip to black", "fadewhite": "Dip to white",
    "wipeleft": "Wipe left", "wiperight": "Wipe right", "slideleft": "Slide left", "slideright": "Slide right",
    "smoothleft": "Smooth left", "smoothright": "Smooth right", "circleopen": "Circle open",
    "circleclose": "Circle close", "zoomin": "Zoom in", "hblur": "Blur", "pixelize": "Pixelate", "radial": "Radial",
}

# The one table of sizes (docs/HIDEF_PLAN.md D6): what a wide video is made at. A level multiplies the 1080p
# canvas: level: (its label as the creator reads it, its scale as a fraction). The Editor's exports take their
# sizes from it (editor.EXPORT_SIZES) and so does a scripted video (OUTPUT_SIZE, TASK-145).
SIZE_LEVELS = {"1080p": ("1080p", 1, 1), "1440p": ("1440p", 4, 3), "2160p": ("4K", 2, 1)}
SIZE_LEVEL = "1080p"       # the size of a video that names none
WIDE_CANVAS = (1920, 1080)   # a wide video at 1080p


def size_level(name=None) -> str | None:
    """A size level as the table names it, from what a setting or a request says ("4k" is 2160p; none is 1080p).
    None when it names no size."""
    said = str(name or SIZE_LEVEL).strip().lower()
    said = "2160p" if said == "4k" else said
    return said if said in SIZE_LEVELS else None


def level_size(level: str | None = None, canvas: tuple[int, int] = WIDE_CANVAS) -> tuple[int, int]:
    """The pixels of a canvas at a size level: the canvas times the level's scale, each side even (an encoder
    needs that)."""
    _, num, den = SIZE_LEVELS[size_level(level) or SIZE_LEVEL]
    w, h = canvas
    return (w, h) if num == den else (int(round(w * num / den / 2)) * 2, int(round(h * num / den / 2)) * 2)


def configure() -> None:
    """Read settings from the environment (.env). Called at import, and again by the web UI after it saves settings."""
    global ANTHROPIC_MODEL, FACTCHECK_MODEL, FACTCHECK_SEARCHES, ELEVENLABS_API_KEY, ELEVENLABS_VOICE_ID
    global ELEVENLABS_MODEL, ELEVENLABS_COST_PER_1K, ELEVENLABS_STT_MODEL, ELEVENLABS_STT_COST_PER_HOUR
    global VOICE_STABILITY, VOICE_SIMILARITY, VOICE_STYLE, VOICE_SPEAKER_BOOST, VOICE_SPEED, VOICE_PAUSE
    global CLAUDE_VOICE_PAUSES, VOICE_PACE_LIMIT
    global MINIMAX_MODEL, MINIMAX_COST_PER_1K, KOKORO_COST_PER_1K, VOICE_TIMINGS, FAL_STT_MODEL, FAL_STT_COST_PER_MIN
    global KOKORO_ENGINE, KOKORO_LOCAL_DIR
    global KIDS_VOICE, KIDS_VOICE_SPEED, CHARACTER_VOICES
    global VOICE_TONE, PEXELS_API_KEY, PIXABAY_API_KEY, MUSIC_PATH, MUSIC_VOLUME, MUSIC_DUCKING, CROSSFADE, TRANSITION
    global UNSPLASH_ACCESS_KEY, SMITHSONIAN_API_KEY, VISUAL_PROVIDERS, ALLOW_SHARE_ALIKE, AUTO_PICK, VISION_MODEL
    global FAL_KEY, AI_VISUALS, AI_IMAGE_MODEL, AI_VIDEO_MODEL, AI_IMAGE_COST, AI_VIDEO_COST, AI_ANIMATE_MODEL, AI_ANIMATE_COST
    global AI_REMOVE_BG_MODEL, AI_REMOVE_BG_COST, AI_TAKES, AI_MODEL3D_MODEL, AI_MODEL3D_COST, AI_IMAGE_SIZE
    global INSTAGRAM_ACCESS_TOKEN, INSTAGRAM_USER_ID, INSTAGRAM_API, INSTAGRAM_UPLOAD, INSTAGRAM_API_VERSION
    global CLAUDE_IMAGE_PROMPTS, CLAUDE_MOTION_CHECK, CLAUDE_DIRECTION, AUTO_AI_IMAGES, AUTO_AI_CLIPS, AUTO_APPLY_FIXES
    global SCENE_PAUSE, END_PAUSE, EDITOR_REVISIONS, EDITOR_PROXY_HEIGHT, EDITOR_CHUNK_SECONDS, EDITOR_DUCK_DB, LIBRARY_DIR
    global AI_STYLE_CARTOON, AI_STYLE_ANIME, AI_STYLE_REALISTIC, CHARACTER_SIZE, AI_CHARACTER_PROMPT
    global DRAWING_MODEL, DRAWING_STYLE, DRAWING_SECONDS, DRAW_COLOURS, DRAW_STEADY, DRAW_STARTER_POSES
    global CHART_ANIMATE, CHART_SECONDS, CHART_THEME
    global DESCRIPTION_CLOSING, DESCRIPTION_HASHTAGS
    global SCENES_3D, BLENDER_PATH, SCENE3D_SAMPLES, SCENE3D_STEP, SCENE3D_STALL, SCENE3D_CARD_MINUTES
    global SCENE3D_LEVEL, SCENE3D_FINISH
    global ASSISTANT, ASSISTANT_MODEL, ASSISTANT_EFFORT, ASSISTANT_MAX_STEPS, ASSISTANT_FRAMES, ASSISTANT_FALLBACK, ASSISTANT_DIR
    global ASSISTANT_CHIPS, ASSISTANT_SUGGESTIONS, ASSISTANT_SUGGESTIONS_AUTO, ASSISTANT_STREAM, KEEP_UPLOADS, ASSISTANT_LOOK, ASSISTANT_MAX_CHIPS
    global ASSISTANT_CACHE_HOUR, ASSISTANT_FILE_CHARS
    global RENDER_JOBS, SHOT_SECONDS, AUTO_CHAPTERS, CAPTION_LANGUAGES, CALLOUTS, YT_CLIENT_SECRETS, YT_TOKEN, THUMB_FONT, PROJECTS_DIR, MAX_ATTEMPTS
    global OUTPUT_SIZE, W, H
    ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")
    FACTCHECK_MODEL = os.getenv("ANTHROPIC_FACTCHECK_MODEL", "claude-opus-5-5")
    FACTCHECK_SEARCHES = int(os.getenv("FACTCHECK_SEARCHES", "8"))
    ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY", "")
    ELEVENLABS_VOICE_ID = os.getenv("ELEVENLABS_VOICE_ID", "")
    ELEVENLABS_MODEL = os.getenv("ELEVENLABS_MODEL", "eleven_multilingual_v2")
    # What 1,000 narration characters cost on your ElevenLabs plan, in USD; 0 = count characters only
    ELEVENLABS_COST_PER_1K = float(os.getenv("ELEVENLABS_COST_PER_1K") or 0)
    # Speech-to-text for the word timings of an imported sound (the Editor): the model, and what an hour of sound
    # costs on your plan in USD; 0 = count minutes only
    ELEVENLABS_STT_MODEL = os.getenv("ELEVENLABS_STT_MODEL", "scribe_v1")
    ELEVENLABS_STT_COST_PER_HOUR = float(os.getenv("ELEVENLABS_STT_COST_PER_HOUR") or 0)
    # Voices through fal.ai (FAL_KEY): MiniMax Speech (the model, and what 1,000 characters cost in USD) and Kokoro
    MINIMAX_MODEL = (os.getenv("MINIMAX_MODEL") or "fal-ai/minimax/speech-2.8-hd").strip()
    MINIMAX_COST_PER_1K = float(os.getenv("MINIMAX_COST_PER_1K") or 0.10)
    KOKORO_COST_PER_1K = float(os.getenv("KOKORO_COST_PER_1K") or 0.02)
    # Where Kokoro's voices are read (TASK-099): fal = through fal.ai (priced above), local = on this computer, free,
    # with the kokoro-onnx package and its model files in KOKORO_LOCAL_DIR (nothing is sent anywhere)
    KOKORO_ENGINE = (os.getenv("KOKORO_ENGINE") or "fal").strip().lower()
    KOKORO_LOCAL_DIR = _path("KOKORO_LOCAL_DIR", "models/kokoro")
    # A fal.ai voice's word timings (captions, a speaking character's mouth): exact = heard by speech-to-text
    # (FAL_STT_MODEL, priced per minute of sound), even = the words spread over the clip (free)
    VOICE_TIMINGS = (os.getenv("VOICE_TIMINGS") or "exact").strip().lower()
    FAL_STT_MODEL = (os.getenv("FAL_STT_MODEL") or "fal-ai/elevenlabs/speech-to-text").strip()
    FAL_STT_COST_PER_MIN = float(os.getenv("FAL_STT_COST_PER_MIN") or 0.03)
    # ElevenLabs voice settings; they only affect narration generated after a change
    VOICE_STABILITY = float(os.getenv("VOICE_STABILITY", "0.5"))
    VOICE_SIMILARITY = float(os.getenv("VOICE_SIMILARITY", "0.75"))
    VOICE_STYLE = float(os.getenv("VOICE_STYLE", "0"))
    VOICE_SPEAKER_BOOST = _flag("VOICE_SPEAKER_BOOST", True)
    VOICE_SPEED = float(os.getenv("VOICE_SPEED", "1.0"))
    # A pause inside a narration: how long "[pause]" lasts when it gives no length, in seconds (0.1-3; "[pause 0.8]"
    # sets its own). The voice reads the words between the marks and the app puts the quiet between them
    VOICE_PAUSE = float(os.getenv("VOICE_PAUSE") or 0.5)
    # A scene read too fast: how many percent faster than the video's usual pace (the median of its scenes, in words
    # a minute) a scene's reading must be to be named as one that may sound rushed (10-100; 0 = the check is off)
    VOICE_PACE_LIMIT = float(os.getenv("VOICE_PACE_LIMIT") or 25)
    # A video for children (ages 4-7 and 8-12) is narrated in a soft voice of its own (a voice as kept: an
    # ElevenLabs ID, or "minimax:..." / "kokoro:..."; empty = the channel's voice), unless the video has its own
    # voice or its channel is a children's channel with a voice chosen; and every children's narration reads at a
    # gentler speed (0.7-1.2)
    KIDS_VOICE = os.getenv("KIDS_VOICE", DEFAULT_KIDS_VOICE).strip()
    KIDS_VOICE_SPEED = float(os.getenv("KIDS_VOICE_SPEED") or 0.9)
    # The voices characters speak in when they have none of their own, given in this order to each new speaker
    # that the narrator and the other characters do not already speak in (comma-separated; empty = none)
    CHARACTER_VOICES = [v.strip() for v in os.getenv("CHARACTER_VOICES", DEFAULT_CHARACTER_VOICES).split(",") if v.strip()]
    VOICE_TONE = os.getenv("VOICE_TONE", "soft").strip().lower() or "soft"
    PEXELS_API_KEY = os.getenv("PEXELS_API_KEY", "")
    PIXABAY_API_KEY = os.getenv("PIXABAY_API_KEY", "")
    UNSPLASH_ACCESS_KEY = os.getenv("UNSPLASH_ACCESS_KEY", "")
    SMITHSONIAN_API_KEY = os.getenv("SMITHSONIAN_API_KEY", "")
    # Visual providers that are switched on, in the order they are tried (Settings in the web UI)
    VISUAL_PROVIDERS = [p.strip().lower() for p in (os.getenv("VISUAL_PROVIDERS") or DEFAULT_PROVIDERS).split(",")
                        if p.strip() and p.strip().lower() != "none"]
    ALLOW_SHARE_ALIKE = _flag("ALLOW_SHARE_ALIKE", False)
    # Pictures and clips uploaded for scenes are kept in the video's mine/ folder, for the picker's My own
    KEEP_UPLOADS = _flag("KEEP_UPLOADS", True)
    # Claude looks at the search results' previews: off, rank (in the picker) or auto (also automatic fetches)
    AUTO_PICK = (os.getenv("AUTO_PICK") or "off").strip().lower()
    VISION_MODEL = os.getenv("ANTHROPIC_VISION_MODEL") or ANTHROPIC_MODEL
    # AI-generated visuals through fal.ai: off, images, or images_and_video
    FAL_KEY = os.getenv("FAL_KEY", "")
    AI_VISUALS = (os.getenv("AI_VISUALS") or "off").strip().lower()
    AI_IMAGE_MODEL = (os.getenv("AI_IMAGE_MODEL") or "fal-ai/flux-2-pro").strip()
    AI_VIDEO_MODEL = (os.getenv("AI_VIDEO_MODEL") or "fal-ai/kling-video/v2.5-turbo/pro/text-to-video").strip()
    # Image-to-video: turns one of the video's AI images into a 5-second clip
    AI_ANIMATE_MODEL = (os.getenv("AI_ANIMATE_MODEL") or "fal-ai/kling-video/v2.5-turbo/pro/image-to-video").strip()
    AI_IMAGE_COST = float(os.getenv("AI_IMAGE_COST") or 0.045)   # USD per image, shown before generating
    # A scene's AI picture in a video larger than 1080p: "video" asks for one as large as the video where the model
    # has the size, at that size's price; "usual" keeps the model's usual size and the price above (TASK-150)
    AI_IMAGE_SIZE = (os.getenv("AI_IMAGE_SIZE") or "video").strip().lower()
    AI_VIDEO_COST = float(os.getenv("AI_VIDEO_COST") or 0.35)    # USD per 5-second clip
    AI_ANIMATE_COST = float(os.getenv("AI_ANIMATE_COST") or 0.35)   # USD per animated 5-second clip
    # Takes of a scene's AI image: with 2 to 4, Claude looks at them all and keeps the best (each take is paid for)
    AI_TAKES = int(float(os.getenv("AI_TAKES") or 1))
    # Background removal in the Editor (a matting model that takes image_url and answers image.url)
    AI_REMOVE_BG_MODEL = (os.getenv("AI_REMOVE_BG_MODEL") or "fal-ai/birefnet").strip()
    AI_REMOVE_BG_COST = float(os.getenv("AI_REMOVE_BG_COST") or 0.01)   # USD per picture
    # A 3D character from a picture (TASK-125): a picture-to-3D model, and what one character costs (Meshy with
    # textures and a skeleton: 1.20 + 0.20 USD)
    AI_MODEL3D_MODEL = (os.getenv("AI_MODEL3D_MODEL") or "meshy/v7.1/image-to-3d").strip()
    AI_MODEL3D_COST = float(os.getenv("AI_MODEL3D_COST") or 1.40)
    # Claude writes each AI-generated scene's image prompt from the narration (about a cent per video); off = the
    # scene's visual search words are the prompt
    CLAUDE_IMAGE_PROMPTS = _flag("CLAUDE_IMAGE_PROMPTS", True)
    # Before a picture is animated into a clip, Claude looks at it and writes the move for what is really in it;
    # when the picture cannot show the move, the clip is not made and Claude describes the picture that would
    CLAUDE_MOTION_CHECK = _flag("CLAUDE_MOTION_CHECK", True)
    # When Claude writes a script, it also suggests transitions for its dramatic moments and how each picture could
    # move when animated (one more call, about a cent)
    CLAUDE_DIRECTION = _flag("CLAUDE_DIRECTION", True)
    # With those suggestions, Claude also marks a few places inside a line where the voice should stop for a moment
    # (a "[pause]" in the narration: after a question, before a reveal)
    CLAUDE_VOICE_PAUSES = _flag("CLAUDE_VOICE_PAUSES", True)
    # "Prepare the whole video": the most AI images and animated clips Claude may spend on per video, and whether
    # the fact-checker's corrections go into the narration by themselves
    AUTO_AI_IMAGES = int(float(os.getenv("AUTO_AI_IMAGES") or 4))
    AUTO_AI_CLIPS = int(float(os.getenv("AUTO_AI_CLIPS") or 2))
    AUTO_APPLY_FIXES = _flag("AUTO_APPLY_FIXES", True)
    # The Editor: how many kept revisions of a video's timeline, and the height of the preview proxies made for
    # clips added in the editor (the export always uses the originals)
    EDITOR_REVISIONS = int(float(os.getenv("EDITOR_REVISIONS") or 50))
    EDITOR_PROXY_HEIGHT = int(float(os.getenv("EDITOR_PROXY_HEIGHT") or 540))
    # An export renders in chunks of this many seconds, each cached by what it shows (a change re-renders only
    # the chunks it touches)
    EDITOR_CHUNK_SECONDS = float(os.getenv("EDITOR_CHUNK_SECONDS") or 5)
    # How far the music dips while the narration speaks in a new edit, in dB (0 = no ducking; each edit can change
    # it in the Inspector of a music clip). An edit imported from prepared scenes ducks only with MUSIC_DUCKING on.
    EDITOR_DUCK_DB = float(os.getenv("EDITOR_DUCK_DB") or 6)
    # A character Claude draws (the Assistant's draw_character): the longer side of its box in pixels
    CHARACTER_SIZE = int(float(os.getenv("CHARACTER_SIZE") or 1024))
    # A drawing Claude makes for a scene (the Visuals tab's "Claude draws it", TASK-100): the model that draws
    # (empty = ANTHROPIC_MODEL), the look its drawings share (part of what Claude is told), and how long a
    # drawing's move takes unless Claude gives it another length (1 to 12 seconds)
    DRAWING_MODEL = (os.getenv("DRAWING_MODEL") or "").strip()
    DRAWING_STYLE = " ".join((os.getenv("DRAWING_STYLE") or "Flat, clean explainer illustration: simple bold shapes, "
                              "a few calm colours, a plain background that suits the subject (dark when the picture "
                              "shows light), outlines of one width or none.").split())
    try:
        DRAWING_SECONDS = min(12.0, max(1.0, float(os.getenv("DRAWING_SECONDS") or 4)))
    except ValueError:
        DRAWING_SECONDS = 4.0
    # The app's drawing tool (TASK-101): the colours it offers (hex colours, e.g. "#111827 #ef4444 #3b82f6"; empty =
    # its own), and whether a freehand line is steadied (fewer points, joined by a curve)
    DRAW_COLOURS = " ".join((os.getenv("DRAW_COLOURS") or "").split())[:200]
    DRAW_STEADY = _flag("DRAW_STEADY", True)
    # A character drawn by hand starts with a few poses found from its parts' names (drawing.starter_poses)
    DRAW_STARTER_POSES = _flag("DRAW_STARTER_POSES", True)
    # Charts (videogen/chart.py): whether a chart builds up when it appears (it is then a clip, not a picture), how
    # long that takes in seconds (0.5-6), and its look (dark or light). A chart can say otherwise for itself.
    CHART_ANIMATE = _flag("CHART_ANIMATE", True)
    try:
        CHART_SECONDS = min(6.0, max(0.5, float(os.getenv("CHART_SECONDS") or 2)))
    except ValueError:
        CHART_SECONDS = 2.0
    CHART_THEME = "light" if (os.getenv("CHART_THEME") or "").strip().lower() == "light" else "dark"
    # A description Claude writes as YouTube shows one (videogen/writer.py): the creator's own closing line (a
    # request to subscribe, a link), added to each one as it is written here, and how many hashtags it ends with
    # (0-15; YouTube shows up to three of them by the title)
    DESCRIPTION_CLOSING = " ".join((os.getenv("DESCRIPTION_CLOSING") or "").split())[:200]
    try:
        DESCRIPTION_HASHTAGS = min(15, max(0, int(float(os.getenv("DESCRIPTION_HASHTAGS") or 3))))
    except ValueError:
        DESCRIPTION_HASHTAGS = 3
    # 3D scenes (videogen/scene3d.py, docs/SCENES_3D_PLAN.md): whether the Editor and the Assistant offer them, and
    # where Blender is (its program, or Blender.app on a Mac; empty = `blender` on the PATH, then the usual places).
    # A missing Blender stops only the jobs that need it
    SCENES_3D = _flag("SCENES_3D", False)
    BLENDER_PATH = (os.getenv("BLENDER_PATH") or "").strip()
    # A final render: the passes Blender makes over each frame to smooth edges and shadows (4-64; the time grows
    # with them), whether every frame is rendered (1) or every second one, shown twice (2: half the time, and
    # camera moves less smooth), and the minutes Blender may print nothing before a render is ended (1-60)
    SCENE3D_SAMPLES = int(float(os.getenv("SCENE3D_SAMPLES") or 16))
    SCENE3D_STEP = int(float(os.getenv("SCENE3D_STEP") or 1))
    SCENE3D_STALL = float(os.getenv("SCENE3D_STALL") or 5)
    # A final's level (docs/HIDEF_PLAN.md, TASK-142): standard renders the passes above; high renders more
    # (scene3d.HIGH_SAMPLES), for smoother edges and shadows in more time. And the soft look's
    # finish, one of scene3d.FINISHES: classic is the look as it was, and a scene changes only when another is
    # chosen here (its render is then out of date)
    SCENE3D_LEVEL = (os.getenv("SCENE3D_LEVEL") or "standard").strip().lower()
    SCENE3D_FINISH = (os.getenv("SCENE3D_FINISH") or "classic").strip().lower()
    # A render estimated to take longer than this many minutes waits for Confirm, as paid work does (0-120; 0 =
    # every render waits)
    SCENE3D_CARD_MINUTES = float(os.getenv("SCENE3D_CARD_MINUTES") or 2)
    # The shared library of characters and rendered clips saved from the Editor (index.json, the files, thumbs/);
    # relative to the MyVideoGen folder unless absolute
    LIBRARY_DIR = _path("LIBRARY_DIR", "library")
    # The Editor's styles: the guidance each adds to a prompt when generating with AI (Custom is written per video)
    AI_STYLE_CARTOON = (os.getenv("AI_STYLE_CARTOON") or "Flat 2D cartoon illustration, bold clean outlines, bright "
                        "saturated colours, simple shapes, soft shading.").strip()
    AI_STYLE_ANIME = (os.getenv("AI_STYLE_ANIME") or "Anime illustration, cel shading, expressive characters, detailed "
                      "painted backgrounds, soft cinematic lighting.").strip()
    AI_STYLE_REALISTIC = (os.getenv("AI_STYLE_REALISTIC") or "Photorealistic, cinematic documentary style, natural "
                          "lighting, shallow depth of field.").strip()
    # A character made with AI from a description (Generate, Character): what is added to the description so it
    # comes out alone, whole and on a plain background, ready to be cut out of it
    AI_CHARACTER_PROMPT = " ".join((os.getenv("AI_CHARACTER_PROMPT") or "One character alone, full body from head to "
                                    "feet, standing and facing the viewer, centred, on a plain flat white background "
                                    "with nothing else in the picture and no shadow.").split())
    # The Assistant (docs/ASSISTANT_PRD.md): a chat dock beside every page that answers about the videos and works
    # with the app's own functions. on/off; the model and its effort (low, medium, high); the tool calls one turn may
    # make; whether a review may send stills of the render; whether a request the model declines is answered by
    # the model Anthropic routes it to (server-side fallback); whether the answer shows word by word as it is
    # written; the folder of the threads not about one video
    ASSISTANT = (os.getenv("ASSISTANT") or "off").strip().lower()
    ASSISTANT_MODEL = (os.getenv("ASSISTANT_MODEL") or "claude-opus-5-5").strip()
    ASSISTANT_EFFORT = (os.getenv("ASSISTANT_EFFORT") or "medium").strip().lower()
    ASSISTANT_MAX_STEPS = int(float(os.getenv("ASSISTANT_MAX_STEPS") or 12))
    ASSISTANT_FRAMES = _flag("ASSISTANT_FRAMES", True)
    ASSISTANT_LOOK = _flag("ASSISTANT_LOOK", True)   # look_at_visuals: a scene's visuals and search results, small
    ASSISTANT_CHIPS = _flag("ASSISTANT_CHIPS", True)   # quick-action chips above the dock's input, by page
    ASSISTANT_SUGGESTIONS = _flag("ASSISTANT_SUGGESTIONS", True)   # a thread's fix chips as a list with their states
    ASSISTANT_SUGGESTIONS_AUTO = _flag("ASSISTANT_SUGGESTIONS_AUTO", True)   # each message names what is not done on it
    ASSISTANT_MAX_CHIPS = min(max(int(float(os.getenv("ASSISTANT_MAX_CHIPS") or 5)), 1), 15)   # fix chips in one answer
    ASSISTANT_FALLBACK = _flag("ASSISTANT_FALLBACK", True)
    ASSISTANT_STREAM = _flag("ASSISTANT_STREAM", True)
    ASSISTANT_FILE_CHARS = min(max(int(float(os.getenv("ASSISTANT_FILE_CHARS") or 100000)), 5000), 500000)   # (FR-A53)
    ASSISTANT_CACHE_HOUR = _flag("ASSISTANT_CACHE_HOUR", True)   # a thread kept in Claude's cache for an hour, not 5 min
    ASSISTANT_DIR = _path("ASSISTANT_DIR", "assistant")
    MUSIC_PATH = _path("MUSIC_PATH", "") if os.getenv("MUSIC_PATH") else None
    MUSIC_VOLUME = float(os.getenv("MUSIC_VOLUME", "0.10"))
    MUSIC_DUCKING = _flag("MUSIC_DUCKING", True)
    # Seconds of quiet after each scene's narration before the next one starts (its transition starts here)
    SCENE_PAUSE = float(os.getenv("SCENE_PAUSE") or 0.75)
    # The ending: seconds the last picture stays after the narration, fading to black with the music over its last
    # 2 seconds; 0 = the video stops after the usual pause
    END_PAUSE = float(os.getenv("END_PAUSE") or 2.5)
    CROSSFADE = float(os.getenv("CROSSFADE", "0.5"))   # every transition's length in seconds; 0 = hard cuts
    TRANSITION = (os.getenv("TRANSITION") or "fade").strip().lower()   # for scenes without their own (TRANSITIONS)
    RENDER_JOBS = int(os.getenv("RENDER_JOBS") or 0)   # scenes rendered at once; 0 = automatic
    # The size a scripted video is made at (docs/HIDEF_PLAN.md, TASK-145): one of SIZE_LEVELS ("4k" is 2160p).
    # W and H are its pixels, worked out here each time the settings are read; a name that is no size is kept as
    # it was written, so the setup check can say so, and the video is made at 1080p. A Short is always 1080×1920,
    # and an Editor export chooses its own size in the Export dialog
    OUTPUT_SIZE = size_level(os.getenv("OUTPUT_SIZE")) or os.getenv("OUTPUT_SIZE", "").strip().lower()
    W, H = level_size(OUTPUT_SIZE)
    # Automatic number of visuals: a scene gets as many as fill it without playing a clip twice, and a picture on
    # screen for at most this many seconds (0 = one picture can fill a scene)
    SHOT_SECONDS = float(os.getenv("SHOT_SECONDS") or 0)
    AUTO_CHAPTERS = _flag("AUTO_CHAPTERS", True)   # Claude suggests chapters at render time if there are none
    CALLOUTS = _flag("CALLOUTS", True)   # show each scene's on-screen text (if it has one) in the video
    # Extra caption languages: translated captions, title and description are added to uploaded videos
    CAPTION_LANGUAGES = [c.strip() for c in os.getenv("CAPTION_LANGUAGES", "").split(",") if c.strip()]
    YT_CLIENT_SECRETS = _path("YT_CLIENT_SECRETS", "client_secret.json")
    YT_TOKEN = _path("YT_TOKEN", "youtube_token.json")
    # Posting Reels from the Editor (Meta's Instagram Platform; see the README). The long-lived access token and the
    # professional account's id come from the Meta app dashboard. INSTAGRAM_API is the login the token was made with:
    # "instagram" (Instagram Login on graph.instagram.com, no Facebook Page needed) or "facebook" (Facebook Login
    # for Business on graph.facebook.com, the account linked to a Page). INSTAGRAM_UPLOAD is how the video reaches
    # Meta: "resumable" from this computer, "link" through fal.ai's storage, or "auto" (resumable with facebook)
    INSTAGRAM_ACCESS_TOKEN = os.getenv("INSTAGRAM_ACCESS_TOKEN", "").strip()
    INSTAGRAM_USER_ID = os.getenv("INSTAGRAM_USER_ID", "").strip()
    INSTAGRAM_API = (os.getenv("INSTAGRAM_API") or "instagram").strip().lower()
    INSTAGRAM_UPLOAD = (os.getenv("INSTAGRAM_UPLOAD") or "auto").strip().lower()
    INSTAGRAM_API_VERSION = (os.getenv("INSTAGRAM_API_VERSION") or "v27.0").strip()
    THUMB_FONT = str(_path("THUMB_FONT", "")) if os.getenv("THUMB_FONT") else ""
    PROJECTS_DIR = _path("PROJECTS_DIR", "projects")
    MAX_ATTEMPTS = int(os.getenv("MAX_ATTEMPTS", "3"))


configure()

VOICE_LUFS = -14.0         # narration loudness in the final mix (YouTube's reference level)
FPS = 30                   # (the video's width and height, W and H, are set by configure: OUTPUT_SIZE)
WORDS_PER_MINUTE = 150
HTTP_TIMEOUT = 60
MAX_CUE_WORDS, MAX_CUE_CHARS = 8, 42   # caption cue size
ENCODE = ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(FPS)]
CODECS = {"libx264": "h264", "libx265": "hevc"}   # an encoder, and what a file made with it says it holds


def video_codec(encode: list | None = None) -> str:
    """The codec ENCODE (or another list of encoder settings) writes, as a file names it ("h264")."""
    encode = ENCODE if encode is None else encode
    encoder = encode[encode.index("-c:v") + 1] if "-c:v" in encode else ""
    return CODECS.get(encoder, encoder)


# What a finished video is encoded with (docs/HIDEF_PLAN.md D8, TASK-143). ENCODE above is the app's working encode:
# every clip the app keeps is written with it, and so is a finished video at 1080p as H.264, as always. A finished
# video may be H.265 instead, for a smaller file: YouTube's list of the formats it takes has "HEVC (H.265)" and
# Instagram's for a Reel says "HEVC or H264" (both read on 2026-12-23), but fewer players and browsers play it, so
# H.264 stays what is made unless the creator chooses. codec: (its name as the creator reads it, its FFmpeg encoder).
EXPORT_CODECS = {"h264": ("H.264", "libx264"), "hevc": ("H.265", "libx265")}
EXPORT_CODEC = "h264"      # the codec of a video that names none
# What the Export dialog says under a codec that is not the usual one
CODEC_NOTES = {"hevc": "A smaller file where the picture has film grain or soft shading: about half the size for stock "
                       "film and for 3D scenes in the soft look, a fifth smaller for a grainy photo, a little smaller "
                       "or the same for the toon look, and no smaller for flat drawings and charts (measured on this "
                       "app's own pictures). It takes longer to make. YouTube and Instagram take it; fewer players "
                       "and browsers show it."}
# A video's quality number (the encoder's CRF: lower is nearer to the picture it was given, and a larger file) by
# its codec and its size level. Measured for TASK-143 (docs/BACKLOG.md) on five kinds of the app's pictures at the
# three sizes: with one number, a larger size is as near to the picture the encoder was given as 1080p is (within a
# tenth of a point by VMAF, or nearer), so H.264 keeps its 20 at every size and nothing made before is made again.
# H.265 with the same number is within two points of H.264 on each of them, in a file of 0.4 to 1 times the size
# (1.6 times for a chart, whose file is tiny either way). A level can still have a number of its own here.
EXPORT_QUALITY = {"h264": {"1080p": 20, "1440p": 20, "2160p": 20},
                  "hevc": {"1080p": 20, "1440p": 20, "2160p": 20}}
# H.265 as the services ask for it and as Apple's players need it named: a closed GOP (the encoder's own choice is
# an open one; YouTube and Instagram both say closed), and the tag "hvc1"
HEVC_ENCODE = ["-tag:v", "hvc1", "-x265-params", "log-level=error:open-gop=0"]


def export_codec(name=None) -> str:
    """A video codec as the app names it ("h264" or "hevc"; none: H.264), from what a request says ("h265", "H.265"
    and "hevc" are one), or why it is not one."""
    said = str(name or EXPORT_CODEC).strip().lower().replace(".", "").replace("-", "")
    said = {"h265": "hevc", "x265": "hevc", "avc": "h264", "x264": "h264"}.get(said, said)
    if said not in EXPORT_CODECS:
        labels = [label for label, _ in EXPORT_CODECS.values()]
        raise ValueError(f"Unknown format {name!r}: choose {' or '.join(labels)}")
    return said


def export_encode(level: str | None = None, codec: str | None = None) -> list:
    """The encoder's settings a finished video of a size level ("1080p", "1440p", "2160p"; none: 1080p) is written
    with as a codec (none: H.264): ENCODE with that level's quality number, and for H.265 its encoder and what
    HEVC_ENCODE adds. H.264 at 1080p is ENCODE itself, so what was made before this could be chosen is kept."""
    codec, level = export_codec(codec), str(level or "1080p").lower()
    out = list(ENCODE)
    if codec == EXPORT_CODEC and level == "1080p":
        return out
    quality = EXPORT_QUALITY[codec]
    if "-crf" in out:
        out[out.index("-crf") + 1] = str(quality.get(level, quality["1080p"]))
    if codec != EXPORT_CODEC and "-c:v" in out:
        out[out.index("-c:v") + 1] = EXPORT_CODECS[codec][1]
        out += HEVC_ENCODE
    return out
