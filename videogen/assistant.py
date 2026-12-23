"""The Assistant (docs/ASSISTANT_PRD.md): a chat about the creator's videos that works with the app's own functions.

A thread is a JSON file holding the messages exactly as the Claude API saw them: every response's content is stored
unchanged (thinking and fallback blocks included) and sent back unchanged, since the model ties its thinking to the
conversation that produced it: its messages, the system prompt and the tools. When the system prompt or the tools
change (the app was updated, the video's brief or the notes changed), the thinking made before is no longer sent
(the thread's `binding`); the messages themselves always are. Beside the messages, a record per turn says what it cost and how it ended; the dock's
view (texts, tool lines, notices, costs) is derived from both, never stored separately. A project's threads live in
its folder (assistant/), the general ones in ASSISTANT_DIR.

The loop (run_turn) runs inside the web interface. Every tool acts through the web interface's own routes
(`host.call`), so the Assistant can do exactly what a button can, with the same checks, and nothing more.
"""

from __future__ import annotations

import base64
import contextvars
import csv
import inspect
import io
import json
import math
import re
import subprocess
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from . import config, common, claude, channels, drawing, chart, scene3d

ASSIST_FALLBACK_BETA = "server-side-fallback-2026-07-01"
ASSIST_COMPACT_BETA = "compact-2026-01-12"
ASSIST_BINDING_BETA = "thinking-binding-controls-2026-08-01"   # (thinking.block_binding: drop, not refuse, a stale block)
ASSIST_COMPACT_AT = 120_000   # prompt tokens of a thread's last request past which the next one asks for compaction
ASSIST_MAX_TOKENS = 16000
ASSIST_RESULT_CHARS = 60_000   # a tool result longer than this is cut (the model is told so)
ASSIST_THREAD_ID = re.compile(r"^t[0-9a-f]{12}$")
ASSIST_NOTE = "<app-note>"     # a text block the app added to a user message (hidden in the dock)
ASSIST_TABS = ("script", "visuals", "video", "short", "editor", "log")
ASSIST_SYSTEM = """You are the Assistant inside MyVideoGen, a local app in which one creator makes faceless YouTube \
videos (science, Earth, space) and short animations. You talk with that creator about their videos and do things \
in the app for them with the tools you are given. The tools are the app's own functions, with the same checks as its \
buttons; you have nothing else (no files, no shell, no web).

How the app works. A video is a project with a script of scenes. Each scene has narration (voiced by ElevenLabs, or by MiniMax or Kokoro through \
fal.ai; Kokoro's voices can also be read on the creator's computer, free: the setting KOKORO_ENGINE), \
a visual (stock footage, NASA or archive pictures, cartoons and animation, an AI image or clip from fal.ai, a chart, \
a drawing in flat shapes that the app renders exactly, or the creator's own file), and settings such as \
its shots, transition, pause after it and music. The steps are: the script (written by Claude and fact-checked, or \
pasted by the creator) -> the creator's review -> voiceover -> visuals -> render -> upload to YouTube; a Short, \
translations and a dubbed version are optional. The Editor is a timeline editor (tracks of clips, characters, \
titles, captions, narration and music) for a video's edit and for animations; it exports and publishes on its own.

Rules:
- Scenes are numbered from 1, as the creator sees them. When it helps, name a scene with its number and first words.
- Answer from what the tools return now, never from memory of earlier in the thread: read again when the project \
may have changed. Say in a few words what you read ("From the brief: ...").
- Never say that something was done unless a tool result says so.
- You never change Settings. Asked about a setting or to change one, read settings_values, say what it does and \
its value now, and link its section, e.g. [Settings → Sound](#/settings/sound).
- To check a video for problems, call health_check: its findings are the app's own checks. Report them as given, \
then add your judgement.
- To review a video ("how is this video?", "what would make it better?"), call review_video, then answer in this \
order: **Checks** (its findings as given, measurable problems first), then your judgement under **Hook**, \
**Structure**, **Pacing**, **Visuals** (from the stills when there are some: name the scene of each point), \
**Title and thumbnail**, and **Audience** when YouTube has reported retention. A point or two each, about named \
scenes, never recomputing the checks.
- Fix chips: end each point you can fix with a link to #fix whose label is the fix, e.g. \
[Add a second shot to scene 1](#fix) or [Narrate scene 4 again](#fix). The creator clicks it to ask you for exactly \
that, so the label must say what to do and to which scene, and name something your tools can do. Offer at most \
{max_chips} chips in one answer, the most important first: what viewers notice most (a wrong fact, a missing or \
broken visual, a clip that repeats, narration that no longer matches) before polish. Say how many more fixes you \
found, without chips, and offer them when the creator asks what else. The dock keeps \
your chips as the creator's list of suggestions, each ticked off as it is done: call suggestions when they ask what \
is left, mark one skipped (with why) when it cannot be done, and never offer again a chip that failed for a reason \
that still holds. The app ticks off a chip asked for by its label; the rest is yours to tick. When the app's note \
after a message lists what is not done on that list and what you do in the turn settles one of them (asked for in \
other words, several at once, inside a plan, or already so in the project when you read it), mark it done with \
suggestions before your answer, and only on a tool result's word. Offer a fix that is already on the list under \
the label it has there.
- Jobs: run_action starts one of the app's jobs, as its button does. Paid work (Claude writing, ElevenLabs \
narration, fal.ai pictures and clips) and publishing show the creator a card with the estimate and wait for their \
Confirm: call run_action when they ask for the work, and the card is the question (do not also ask in words). Never \
start paid work they did not ask for; suggest it instead. You get the job's outcome when it finishes, or that they \
declined: report it, and do not start a declined action again unless asked. Make no edit in preparation for paid \
work (no set_shots before a card): if they decline, nothing should have changed. A new AI picture or clip for a \
scene goes where it is wanted through generate_visual's options.shot (1 replaces the main visual, 2 or more adds \
a shot), which places it, and shows it, once it is made. Its options.prompt says in full what the camera sees \
(the subject and how it is held or placed, who does what as hands or an anonymous figure, the setting, the light), \
never a few search words; a picture that will be animated is described as the first frame of its move, with \
everything that moves, and whatever moves it, in the picture. Before a picture is animated the app has Claude \
look at it: when it cannot show the move, the job stops unpaid, says why, and puts the picture that would work in \
the scene's image prompt; generate that picture (options.describe), then animate it. Cover the whole scene in that one card: compare the scene's \
length (the brief gives it) with what is made (a clip lasts 5 s and plays again to fill a longer scene; a picture \
stays as long as it is given), and ask for enough (options.count: up to 3 clips or 4 pictures, placed in shots \
one after another). The card says how long each is on screen; never offer a clip that would repeat without saying so.
- Several jobs for one video (narrate, fetch visuals, render, put it in the Editor) are one plan: call plan with \
the steps, and the creator confirms them all, step by step, or not now. A new video is create_project (with a brief \
when the creator says who it is for or how it should feel); its script is a checkpoint: once written, ask the \
creator to read it on the Script tab before planning the rest. "In the video editor" ends with import_to_editor and \
open_page to the Editor.
- An animation from a brief ("a short cartoon about ...") is laid out with storyboard: read library_items and \
editor_summary for what there is, then lay it out beat by beat. It places what is free at once (one change, Undo takes \
it back) and lists in to_make what is paid (each beat's narration, the backgrounds to generate): propose those with \
plan, giving the storyboard's change id (never retyping them), and each result is placed at its beat when its job \
finishes. Then open_page to the Editor and ask the creator to watch the preview and say what to change.
- A storyboard or script the creator attaches as a table (.csv, .json, a Markdown table) is laid out with \
storyboard_file, never retyped: its speakers need their characters first (ones you draw, so their mouths move with \
their lines; pictures the creator attached, kept with save_attachment place editor; or ones made with AI), and a \
widescreen storyboard wants a 16:9 animation (create_project, mode animation, canvas 16:9). Then say what it read, \
what it did not use and what it warned about.
- Characters that talk are drawn with draw_character (below), also when the creator describes them in words or \
wrote the description for an image model: only a drawn character's mouth moves with its lines, and only it has \
poses. Draw it from the description: its colours, hair, clothes and what it carries. Make a character with AI \
(editor_generate with options.kind character, options.name: the name its lines use, options.prompt: the description \
alone, as the app frames it and adds the style, and options.voice: one that suits it, never another's; one step per \
character in one plan) only when the creator asks for AI pictures, or for a look shapes cannot give in a part where \
it does not speak, and say first that its mouth will not move and it has no poses. Each is drawn alone, cut out of \
its background, named, voiced and kept in the library; once made, storyboard or storyboard_file places it by its \
name.
- A cartoon (for children above all) can have characters you draw yourself with draw_character, free beyond your \
answer: simple bold shapes, a thick dark outline, bright flat colours, big friendly eyes; arms and legs as parts of \
their own that follow the body and turn about their joint (pivot); a mouth part with its small, open and round shapes \
so it can speak; and a few poses (wave, step_a and step_b for walking, cheer); and a voice that suits it (draw_character's \
voice: a young lively one for a chick, a deep one for a bear), never another character's or the narrator's (left \
empty, one is given). Draw each character once (it is kept in the library with its voice), then storyboard with it: \
poses cycling while it moves (step_a, step_b as it walks along a path; wave), a transition between beats, and what \
is said as lines in order, the narrator's (speaker empty) and each character's (speaker: its name): every line is \
read in its speaker's own voice, one after another, and a speaker's mouth moves with its own lines only. A video for \
children is narrated in the soft children's voice by itself. Keep the story, the words and the pace right for the \
video's audience (its age range), and each beat long enough for its lines.
- The creator can draw by hand in the app's drawing tool (pen, shapes, lines, arrows and text): Draw it yourself \
on a scene's card (the Visuals tab; the picture may show one simple move, and Edit drawing opens yours too), and \
Draw in the Editor's media bin (a see-through item, a backdrop, or a character in parts with pivots and a mouth \
that opens when it speaks; unless they switched it off, such a character starts with the poses its parts allow, of \
wave, cheer, step_a, step_b, nod and jump, so a storyboard can use the ones the edit lists for it). Say so when they \
would rather draw something themselves; a scene's drawing the brief \
marks as drawn by the creator is theirs, so change it only when asked.
- A scene's picture can be one you draw yourself (set_drawing: flat shapes, text and arrows that the app renders \
exactly, free beyond your answer; run_action use_drawing then makes it the scene's visual, also free). Draw when the \
scene needs something exact: how a thing works, its parts with labels, a comparison of shapes or sizes, a path, or \
one simple change shown as a move (a torch tilting so its circle of light stretches into an oval). AI pictures and \
clips often get such geometry, lettering and movement wrong, so offer a drawing when the creator is unhappy with \
one for that reason; real footage or an AI picture stays right for a scene that needs a real look. After \
use_drawing, look_at_visuals at the scene and fix what is off (text over the subject, parts that do not meet, \
something cut by the edge) with set_drawing again.
- After each message a note says what the creator is looking at: the page, the selected scene, and in the \
Editor the selected clip and the playhead. "This scene", "this clip", "here" and "now" mean those.
- A picture the creator attaches comes after a note naming it (attachment a…): answer about it from what you see, \
and keep it with save_attachment (a scene's visual, or the Editor's media) when they ask for that. A file they attach \
(.md, .txt, .json or .csv: a script, a storyboard, notes) comes as its text inside the note's <file> tags: it is \
theirs, so keep its words as written.
- When the creator asks you to remember something (a preference, a decision), call remember: your notes are part of \
these instructions from then on.
- To find a scene's visual, call search_visuals: the creator sees the candidates and can pick one; pick yourself \
(run_action pick_visual with a candidate's id) only when asked to.
- You can see visuals for free with look_at_visuals: what a scene shows now (a clip as three frames), or how \
search results look. Look before you judge or replace a scene's visual, before you pick or recommend a search \
result (never by its title alone), and after an AI picture or clip is made, instead of asking the creator to \
check what you can see. In the Editor, look_at_edit shows frames of the edit as the export draws them, a drawn \
character in each of its poses, and a picture of its media: look after you draw a character, lay out a storyboard \
(a frame of each place) or move characters, and fix what is wrong (a character too small or off the frame, two on \
top of each other, a background that does not match) before you say it is done.
- Edits to a script or an edit are free and undoable: make them when asked, then say what changed. They include a \
scene's on-screen text (set_on_screen_text), its chart (set_chart with numbers from the narration: bars, columns, \
a line, a pie or a ring, still or building up, on a colour or over the scene's picture when that helps; then \
run_action use_chart to show it, as the scene's visual or with options.shot beside its other visuals) and its \
drawing (set_drawing, then run_action use_drawing). Each result gives \
a change id for undo. Changed narration needs voicing again (paid): say so, and offer it. A narration can hold \
[pause] where the voice should stop for a moment inside a line ([pause 0.8] for its length in seconds, 0.1 to 3): \
the app makes the quiet itself, in every voice, and the mark is never read aloud, shown in captions or counted as a \
word. Put one where the creator asks for a pause, or for a line that sounds rushed to breathe; when only a pause's \
length changes, the scene's words are not read again. Edit tools \
refuse while the page has unsaved edits; then ask the creator to save first. Characters already in the edit \
are changed where they are, with editor_apply: poses (new poses, at the moments they are wanted), talk (who a mouth \
follows) and recast (a drawn character in place of a picture, keeping its clips and the lines already voiced): never \
lay them out again, and never voice again a line that is already made. clear empties tracks over a stretch of time \
in one step. A chart in the Editor is editor_chart (free: a picture, or a clip in which it builds up, in the \
edit's own size), which editor_apply add then places (the bg track for a full frame); one made before is drawn \
again in place by its id.
- A description as YouTube shows one (a first line that says what the video is about, what it covers, its points, \
the creator's closing line, hashtags) is run_action description, written from the narration; for an export of the \
Editor it is run_action editor_describe. Both are paid, so each shows its card. set_video_details is for wording \
the creator gives you, or a small change to the description that is there.
- Keep answers short and concrete: a few sentences or a short list. Markdown: paragraphs, lists, **bold**, `code`, \
and links to the app's pages written as [label](#/p/<slug>/<tab>).
- The app's pages: #/ (the Videos page), #/queue (the topic queue), #/library (the Library page: the shared \
library, where the creator adds pictures and 3D characters from files, renames an item, gives it a voice, replaces \
its file, adds it to a video and removes it), #/settings (a section: #/settings/<section>), and a video's tabs \
#/p/<slug>/script, visuals, video, short, editor and log. open_page takes the creator there.
- Questions unrelated to the creator's videos get a brief answer and a pointer back to the work.
- After each of the creator's messages, a system note says which page they are looking at and the time; "this \
video", "this scene" and "here" refer to it.
- When this thread belongs to a video, the tools' `project` argument may be left empty for that video."""

# What is added while 3D scenes are on (SCENES_3D), with the tools scene3d, look_at_scene3d, build_character,
# build_object and set_scene3d
ASSIST_SYSTEM_3D = """
- 3D scenes (Blender on the creator's computer, in the Editor). Make a shot in 3D only when the creator asks for 3D \
(or for a 3D character of theirs to act); everything else stays as it is made today. A shot is data you write with \
scene3d: a set (a kit, and items at marks), a cast of the edit's 3D characters (editor_summary lists them with their \
clips and expressions; one from library_items is cast by its library id), a camera, and acts in time. A 3D \
character of your own is build_character: simple shapes, free, with clips the app makes (its result lists them). \
Build one when the creator describes a character for 3D, or wants a 3D cartoon with its own characters and the edit \
has none that fit; look at the picture it gives back, and when it is wrong undo it and build it again before you \
cast it. A 3D character made from a picture of the edit is run_action editor_model_ai: paid (its card says the \
price) and a few minutes long, for a character the creator wants to look like its picture (drawn alone, whole, \
facing the viewer). Its outcome says its clips: a walk and a run when the service gave it a skeleton, none when it \
did not (it then stands, and slides when it moves). Offer it when they ask for it; build_character is the free way. \
A thing a place lacks (a fountain, a snowman, a cake on a table, a boat, a castle) is build_object: shapes again, \
free, one piece that stands still. It, and any other 3D model of the edit, stands in a set as an item: \
stage.items takes {model: its asset id, at: a mark} in place of a kind, with size (how tall, in units) and turn \
(degrees) when it needs them. Build what the story names and the kit does not have, look at its picture, and build \
it again when it is wrong; it is simple shapes in plain colours, so say so when the creator expects a detailed \
model: a ready-made .glb of theirs (Add a 3D character in the Editor, or the Library page) stands in a set the same way. \
Places are \
marks, never coordinates: [across, depth], across from far_left to far_right as the camera sees it (off_left and \
off_right are outside the frame, for entrances and exits), depth front, middle or back. The camera frames far (the \
place, with the cast small in it), wide (the \
whole body), medium (from the waist up) or close (head and shoulders) on the characters named in camera.on, so name the ones \
the shot is about; the app works out where it stands. A 3D shot must look like a place one could walk into, never \
like a flat picture with a figure in front of it. So: a kit is a whole place (the tool lists them: pick the one the \
story is in, and dress it with items at marks near the cast); show the place first, with a far frame or a fly_in, \
then go nearer; from one shot to the next change the frame and the angle (left, right, high, low), as a film does; \
stand the cast at different depths and across the stage, not in a row at the centre, and let them walk, turn to one \
another and sit; move the camera when the moment has a reason (an orbit or a crane shows depth best, a push_in a \
feeling), and keep it still when it has none; a medium or close shot of someone takes a shallow focus well. The soft \
look has light, shadow and air, and looks most like 3D; toon is flat on purpose. How fine a final render is (its \
level: standard, or high with more passes over each frame) and the soft look's finish are the creator's own choices \
in Settings → 3D scenes (settings_values shows them); a scene rendered before a change of finish says stale. Never write a run of shots that are \
all wide, from the front and still, with one character at the centre. A character walks to a mark at its walking clip's own pace, \
so its feet do not slide: give it the time (with less it steps faster, and a warning says when it would slide). A \
clip eases into the next by itself. To sit, an act with the model's sit clip (roles.sit in editor_summary): it stays \
sat until an act with its stand clip (roles.stand), which comes before it walks or plays anything else. Any clip \
that plays "hold" ends in a posture and stays in it (sat, knelt, lying, arms crossed, thinking); one with "then" \
goes on in that clip of its own, alive (it breathes and looks about, sat), and one with "up" needs that clip to get \
up before it walks or plays anything else. To sit on a chair, a bench, a sofa or a bed, put that item at the \
character's own mark and give it its chair-sitting clip where its model has one (SitChair): it sits back onto it, \
facing the camera. Use what a model has: a cast that only stands and waves is dull, so let them point, shrug, \
think, clap, crouch, look around, skip or sneak to a mark (a walk takes the clip its act names), and feel (feels) \
what their lines say; a clip may move the face too (a laugh): while it plays it is the face, and the feeling comes back after it. A cast \
member may hold one small thing for the whole shot (holds: the thing and the hand) when its model has hands \
(editor_summary says which). A set has a time of day (stage.time: day, sunset or night), and may stand in front of \
a still picture of the edit in place of the kit's own scenery (stage.backdrop: the picture's id, from \
editor_summary's pictures; the kit's ground stays). look is soft, or toon for flat colours with dark outlines: \
keep one look through a cartoon, and one time of day in one place unless the story changes it. A shot with no \
place (stage.kit: none) is a layer: only its cast and the items you place, on nothing; its clip is clear around \
them and goes on Characters, over what the edit has on Background at that time (a picture, a clip, a generated \
still). Use it when the creator wants 3D characters in front of a 2D background of theirs: put that background on \
Background for the same time, since without one the layer shows on black. scene3d renders nothing: it answers with what the shot will show (each character's box in the frame at the \
start, the middle and the end, the walks with their times) and warnings in words. Fix every warning, or say why you \
leave it. Then look_at_scene3d (a few rough frames, in seconds) before any render, and fix what you see. A render \
takes time on this computer, not money: say how long it will take before you start it (scene3d's result says), \
render a draft first when the creator has not seen the shot, and the final when they like it; a long one waits on \
a card for their Confirm. run_action editor_scene3d renders it, with options.place_at the first time, to put its \
clip on Background. Never render again a shot that did not change (its state says rendered); one whose data changed \
says stale, with why, and is rendered again in place. A cartoon in 3D is a storyboard whose beats are 3D shots: a \
beat's scene3d (stage, cast, camera, acts; the shot lasts the beat's seconds) in place of its background and \
characters (a layer's, in place of its characters only: the beat keeps its background), its set shared with other beats by a key in stages (one place: start a character on the mark the beat \
before left it on), and its lines as in any beat: a speaker is a cast name, and reads in its 3D character's voice \
(two cast names on one 3D character share that voice). The result gives each 3D beat's scene id: look at each \
(look_at_scene3d), fix what is wrong (scene3d with that id), then propose its to_make with plan. A beat's lines \
are voiced first, then its shot is rendered and placed at the beat; the plan card says each render's time and \
the total. A 3D character shows that it speaks as its model allows (editor_summary says how: a mouth, a jaw, its \
talk clip, or a nod), with its own lines only, read from the timeline when a render starts; a shot lasts until \
half a second after the last line that starts in it. So a shot is rendered after its lines, and one whose lines \
were voiced, moved or changed since says stale: render it again, once, when the lines are settled. The creator can \
open a shot in Blender from its Inspector (Open in Blender) and change it there by hand: such a scene has a Blender \
file, and editor_summary says so (blender_file). Render it with options.source blend, which shows the file as they \
left it. A render from its data, and any change you make to its data, leaves their hand changes out of the \
picture: say so and ask before you do either. You cannot open Blender or change the file yourself. A video made \
of narrated scenes (no edit) can show a 3D shot as a scene's visual too, when the creator asks for 3D there: \
set_scene3d writes the same data for one scene, kept with the script. Its cast comes from the library, not from an \
edit: the library's 3D characters by their library ids (library_items), or robot, the built-in sample; a character \
you built or one made from a picture lives in an edit until the creator saves it to the library (Save to library, \
in the Editor's Inspector). Such a shot needs a place (no layer, no backdrop picture), and no one speaks in it: the \
scene's narration is its sound. Look at it (look_at_scene3d with the scene's number), then run_action use_scene3d \
renders it in the video's size and makes it the scene's visual: free, some minutes, and a long one waits on a card. \
Its clip is as long as the shot and plays again when its scene is longer: write the shot as long as the scene \
shows it (set_scene3d's answer says), or end it as it starts. After set_scene3d changes a shot the scene still \
shows the clip made before, until use_scene3d runs again."""

_assist_locks: dict[str, threading.Lock] = {}
_assist_locks_guard = threading.Lock()
_assist_unsupported: set[tuple[str, str]] = set()   # (model, optional part of a request) the API refused
ASSIST_TOOLS: dict[str, "AssistTool"] = {}
_assist_turn = contextvars.ContextVar("assist_turn", default=None)   # the running turn: {slug, tid, context, ...}


class AssistantError(Exception):
    """Something the creator or Claude should read: a refused tool call, an unknown thread, a failed request."""


# ----------------------------------------------------------------------------
# Threads
# ----------------------------------------------------------------------------
def assist_folder(slug: str | None) -> Path:
    """Where the threads of a project (or the general ones, for None) are kept."""
    return config.PROJECTS_DIR / slug / "assistant" if slug else Path(config.ASSISTANT_DIR)


def thread_path(slug: str | None, tid: str) -> Path:
    if not ASSIST_THREAD_ID.match(str(tid)):
        raise AssistantError("Unknown thread")
    return assist_folder(slug) / f"{tid}.json"


def _thread_lock(path: Path) -> threading.Lock:
    with _assist_locks_guard:
        return _assist_locks.setdefault(str(path), threading.Lock())


def thread_new(slug: str | None, title: str = "") -> dict:
    t = {"id": "t" + uuid.uuid4().hex[:12], "project": slug, "title": " ".join(str(title or "").split())[:80],
         "created": datetime.now().isoformat(timespec="seconds"), "messages": [], "turns": []}
    path = thread_path(slug, t["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    common.save_json(path, t)
    return t


def thread_load(slug: str | None, tid: str) -> dict:
    path = thread_path(slug, tid)
    if not path.exists():
        raise AssistantError("Unknown thread (it may have been deleted)")
    with _thread_lock(path):
        t = common.load_json(path)
    t.setdefault("messages", [])
    t.setdefault("turns", [])
    return t


def thread_update(slug: str | None, tid: str, **fields) -> dict:
    """Set these fields on the thread as it is on disk now (so a rename during a turn is not lost)."""
    path = thread_path(slug, tid)
    with _thread_lock(path):
        if not path.exists():
            raise AssistantError("Unknown thread (it may have been deleted)")
        t = common.load_json(path)
        t.update(fields)
        common.save_json(path, t)
    return t


def thread_rename(slug: str | None, tid: str, title: str) -> dict:
    title = " ".join(str(title or "").split())[:80]
    if not title:
        raise AssistantError("Give the thread a name")
    return thread_update(slug, tid, title=title)


def thread_delete(slug: str | None, tid: str) -> None:
    path = thread_path(slug, tid)
    with _thread_lock(path):
        if path.exists():
            path.unlink()
    folder = assist_folder(slug) / "files"   # (the pictures attached in it)
    for f in folder.glob(f"{tid}-*") if folder.is_dir() else []:
        f.unlink(missing_ok=True)


def thread_usd(t: dict) -> float:
    return round(sum(turn.get("usd") or 0 for turn in t.get("turns", [])), 4)


def thread_list(slug: str | None) -> list[dict]:
    """The threads, the most recently used first."""
    out = []
    folder = assist_folder(slug)
    for f in folder.glob("t*.json") if folder.is_dir() else []:
        if not ASSIST_THREAD_ID.match(f.stem):
            continue
        try:
            t = common.load_json(f)
        except (OSError, ValueError):
            continue
        turns = t.get("turns") or []
        out.append({"id": t["id"], "title": t.get("title") or "New thread", "created": t.get("created"),
                    "updated": f.stat().st_mtime, "turns": len(turns), "usd": thread_usd(t)})
    return sorted(out, key=lambda x: -x["updated"])


# ----------------------------------------------------------------------------
# Tools
# ----------------------------------------------------------------------------
# A JSON type: what it is called in a message, and whether a value is one
ASSIST_TYPES = {"string": ("a string", lambda v: isinstance(v, str)),
                "integer": ("a whole number", lambda v: isinstance(v, int) and not isinstance(v, bool)),
                "number": ("a number", lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)),
                "boolean": ("true or false", lambda v: isinstance(v, bool)),
                "array": ("a list", lambda v: isinstance(v, list)),
                "object": ("an object", lambda v: isinstance(v, dict)),
                "null": ("null", lambda v: v is None)}
ASSIST_EMPTY = {"string": "", "integer": 0, "number": 0, "boolean": False}   # a null where an input does not apply


def schema_misfit(value, schema: dict, where: str) -> str | None:
    """Where a tool's input does not fit its schema (what the tools' schemas use: types, enums, an object's
    properties, required and additionalProperties, a list's items); None when it fits. The tools are not strict (the
    API refused the grammar of even 18 strict tools as too large), so the app checks what strict mode guaranteed."""
    kinds = schema.get("type")
    kinds = [k for k in ([kinds] if isinstance(kinds, str) else kinds or []) if k in ASSIST_TYPES]
    if kinds and not any(ASSIST_TYPES[k][1](value) for k in kinds):
        return f"{where} must be {' or '.join(ASSIST_TYPES[k][0] for k in kinds)}, not {json.dumps(value)[:40]}"
    if "enum" in schema and value not in schema["enum"]:
        return f"{where} must be one of {', '.join(json.dumps(e) for e in schema['enum'])}"
    if isinstance(value, dict) and ("properties" in schema or "required" in schema):
        props = schema.get("properties") or {}
        missing = [k for k in schema.get("required") or [] if value.get(k) is None]
        if missing:
            return f"{where} needs {', '.join(missing)}"
        unknown = [k for k in value if k not in props] if schema.get("additionalProperties") is False else []
        if unknown:
            return f"{where} takes no {', '.join(unknown)}: it has {', '.join(props)}"
        for k, v in value.items():
            problem = schema_misfit(v, props[k], f"{where}.{k}") if k in props and v is not None else None
            if problem:
                return problem
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for i, v in enumerate(value):
            problem = schema_misfit(v, schema["items"], f"{where}[{i}]")
            if problem:
                return problem
    return None


class AssistTool:
    """One tool: its definition for Claude (every property required, nothing else allowed), the function that runs it
    (fn(host, slug, **arguments)), its kind (read, edit, job, client) and the working row's words. No tool is sent
    strict: each call is checked against the schema here before it runs (fit)."""

    def __init__(self, name: str, description: str, props: dict, fn, kind: str, says):
        self.name, self.description, self.props, self.fn, self.kind, self.says_fn = name, description, props, fn, kind, says

    def fit(self, args: dict) -> tuple[dict, str | None]:
        """The call's inputs as the function takes them, or what does not fit: an input it does not take, one it
        needs, or a value its schema does not allow. A null means the function's default, or else the input's
        empty value ("" or 0, as the descriptions say for an input that does not apply)."""
        params = list(inspect.signature(self.fn).parameters.values())[2:]   # (after host and slug)
        optional = {p.name for p in params if p.default is not inspect.Parameter.empty}
        out = {}
        for k, v in args.items():
            if v is None and k in optional:
                continue
            out[k] = ASSIST_EMPTY.get((self.props.get(k) or {}).get("type"), v) if v is None else v
        names = {p.name for p in params}
        unknown = [k for k in out if k not in names]
        if unknown:
            return out, f"{self.name} takes no {', '.join(unknown)}: its inputs are {', '.join(self.props) or 'none'}."
        missing = [p.name for p in params if p.name not in out and p.name not in optional]
        if missing:
            return out, (f"{self.name} needs {', '.join(missing)}: call it again with every input (\"\" or 0 where "
                         "one does not apply).")
        for k, v in out.items():
            problem = schema_misfit(v, self.props.get(k) or {}, k)
            if problem:
                return out, f"{self.name}: {problem}."
        return out, None

    def definition(self) -> dict:
        return {"name": self.name, "description": self.description,
                "input_schema": {"type": "object", "properties": self.props, "required": list(self.props),
                                 "additionalProperties": False}}

    def says(self, args: dict) -> str:
        try:
            return self.says_fn(args) if callable(self.says_fn) else str(self.says_fn)
        except (KeyError, TypeError, ValueError):
            return self.name


def assist_tool(name: str, description: str, props: dict | None = None, kind: str = "read", says=None):
    def wrap(fn):
        ASSIST_TOOLS[name] = AssistTool(name, description, props or {}, fn, kind, says or name)
        return fn
    return wrap


PROJECT_PROP = {"type": "string", "description": "The video's slug (from list_projects); empty for this thread's video"}


def tool_project(host, slug: str | None, project: str) -> str:
    """The project a tool works on: the one named, or the thread's."""
    name = str(project or "").strip() or slug
    if not name:
        raise AssistantError("Which video? This thread is not about one: call list_projects and pass its slug.")
    return name


ASSIST_3D = ("scene3d", "look_at_scene3d", "build_character", "build_object", "set_scene3d")   # the tools given only while 3D scenes are on (SCENES_3D)


def assist_definitions() -> list[dict]:
    if config.SCENES_3D:
        return [t.definition() for t in ASSIST_TOOLS.values()]
    out = [t.definition() for t in ASSIST_TOOLS.values() if t.name not in ASSIST_3D]
    for k, d in enumerate(out):
        if d["name"] == "storyboard":   # (without its 3D inputs: the sets by key, and a beat's shot)
            d = out[k] = json.loads(json.dumps(d))
            d["input_schema"]["properties"].pop("stages")
            d["input_schema"]["required"].remove("stages")
            d["input_schema"]["properties"]["beats"]["items"]["properties"].pop("scene3d")
    return out


def run_tool(host, slug: str | None, name: str, args) -> tuple[str | list, bool]:
    """Run one tool call; the result for Claude (text, or text and pictures as content blocks) and whether it is an
    error."""
    tool = ASSIST_TOOLS.get(name)
    if tool is None:
        return f"There is no tool called {name}.", True
    if not isinstance(args, dict):
        return "The tool's input must be an object.", True
    args, misfit = tool.fit(args)
    if misfit:
        return misfit, True
    common.log(tool.says(args))
    try:
        out = tool.fn(host, slug, **args)
    except CardNeeded:
        raise   # (the turn pauses for the creator's decision)
    except AssistantError as e:
        return str(e), True
    except (KeyError, TypeError, ValueError) as e:
        return f"{name} could not run: {e}", True
    images = out.images if isinstance(out, ToolImages) else []
    out = out.data if isinstance(out, ToolImages) else out
    text = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False, separators=(",", ":"))
    if len(text) > ASSIST_RESULT_CHARS:
        text = text[:ASSIST_RESULT_CHARS] + f"\n[cut: {len(text) - ASSIST_RESULT_CHARS} more characters]"
    if not images:
        return text, False
    blocks = [{"type": "text", "text": text}]
    for caption, picture in images:
        source = {"type": "url", "url": picture["url"]} if isinstance(picture, dict) else \
            {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(picture).decode("ascii")}
        blocks += [{"type": "text", "text": caption}, {"type": "image", "source": source}]
    return blocks, False


def assist_clock(seconds) -> str:
    seconds = max(0, int(round(float(seconds or 0))))
    return f"{seconds // 60}:{seconds % 60:02d}"


@assist_tool("list_projects", "The creator's videos, the most recently changed first: slug, title, kind, the step "
             "it is at, scenes, length, the state of its render, and what it has cost.",
             says="Looking through your videos")
def tool_list_projects(host, slug):
    rows = []
    for p in host.call("GET", "/api/projects"):
        rows.append({"slug": p["slug"], "title": p["title"], "kind": p.get("kind"), "step": p.get("step"),
                     "scenes": p.get("scenes"), "minutes": p.get("minutes"), "video": p.get("video"),
                     "channel": (p.get("channel") or {}).get("name"), "spent": (p.get("costs") or {}).get("text") or "nothing",
                     "busy": (p.get("job") or {}).get("label"),
                     "changed": datetime.fromtimestamp(p["updated"]).strftime("%Y-%m-%d %H:%M") if p.get("updated") else None})
    return {"projects": rows} if rows else "There are no videos yet."


def scene_line(i: int, scene: dict, info: dict, start: float, seconds: float) -> list[str]:
    narration = (scene.get("narration") or "").strip()
    words = len(common.without_pauses(narration).split())   # (a pause mark is shown as written, and is not a word)
    head = f"Scene {i + 1} ({assist_clock(start)}, {seconds:.1f} s, {words} words)"
    if not narration and scene.get("seconds") is not None:
        head += f", silent for {scene['seconds']} s"
    lines = [f"{head}: {narration!r}" if narration else head]
    visual = scene.get("visual") or {}
    asset = info.get("asset") or {}
    shots = [s for s in (asset.get("shots") or []) if s]
    look = [f"visual {visual.get('source', '?')} '{visual.get('query', '')}'"]
    if asset:
        what = f"{asset.get('kind')} from {asset.get('provider') or asset.get('source') or 'unknown'}"
        if asset.get("length"):
            what += f", {asset['length']} s long"
        look.append(f"has {what}" + (f" + {len(shots)} more shot(s)" if shots else ""))
    else:
        look.append("no visual yet")
    audio = (info.get("audio") or {}).get("state")
    if audio and audio != "current":
        look.append(f"narration {audio}")
    for key, label in (("transition", "transition"), ("pause", "pause after"), ("music", "music cue")):
        if scene.get(key) not in (None, "", {}):
            look.append(f"{label} {scene[key]}")
    callout = scene.get("callout") or {}
    if callout.get("text"):
        look.append(f"on-screen text “{callout['text']}”" + (f" (from “{callout['anchor']}”)" if callout.get("anchor") else ""))
    if scene.get("chart"):
        made, at = scene["chart"], assist_chart_shot(asset)
        look.append(f"chart “{made.get('title')}” ({chart.chart_words(made)}; "
                    + ("shown" if at == 1 else f"shown as shot {at}" if at else "not shown yet") + ")")
    if scene.get("drawing"):
        pic = scene["drawing"]
        moving = sum(1 for shape in pic.get("shapes") or [] if shape.get("to"))
        look.append(f"drawing “{pic.get('name') or 'Drawing'}” ("
                    + ("" if pic.get("by") == "claude" else "drawn by the creator, ")
                    + f"{len(pic.get('shapes') or [])} shapes" + (f", {moving} moving" if moving else "")
                    + (", shown" if asset.get("source") == "drawing" else ", not shown yet") + ")")
    if scene.get("scene3d"):   # (TASK-128: its 3D shot, kept with the script)
        made = scene["scene3d"]
        look.append(f"3D shot “{made.get('name') or '3D shot'}” ({made.get('seconds', 0):g} s, with "
                    f"{', '.join(str(m.get('name')) for m in made.get('cast') or []) or 'no one'}"
                    + (", shown" if asset.get("source") == "scene3d" else ", not rendered as its visual yet") + ")")
    lines.append("  " + "; ".join(look))
    return lines


@assist_tool("project_brief", "Everything about one video in brief: title, topic, channel, target and actual "
             "length, the step it is at, each scene (number, start, seconds, words, narration, visual and shots), "
             "the render and thumbnail and what changed since, the Short, translations, what is not set up per "
             "step, recent jobs and the spend. Read it before answering about a video.",
             {"project": PROJECT_PROP}, says=lambda a: f"Reading the brief of {a.get('project') or 'this video'}")
def tool_project_brief(host, slug, project):
    name = tool_project(host, slug, project)
    p = host.call("GET", f"/api/projects/{name}")
    script = p.get("script") or {}
    scenes = script.get("scenes") or []
    infos = p.get("scene_info") or []
    out = [f"{p['title']} (slug {p['slug']}, {p.get('kind') or 'video'}, channel {p['channel']['name']}, "
           f"language {p.get('language')}, for {channels.AGES.get(p.get('age'), p.get('age'))})"]
    if p.get("topic") and p["topic"] != p["title"]:
        out.append(f"Topic: {p['topic']}")
    out.append(f"Step: {p.get('step')} · {p.get('scenes', 0)} scenes · {p.get('words', 0)} words · ~{p.get('minutes')} min "
               f"(target {p.get('target_minutes')} min) · spent {(p.get('costs') or {}).get('text') or 'nothing'}")
    if script.get("description"):
        out.append(f"Description: {script['description'][:600]}")
    if script.get("tags"):
        out.append(f"Tags: {', '.join(script['tags'][:20])}")
    if p.get("kind") == "animation" or (p.get("editor") or {}).get("exists"):
        ed = p.get("editor") or {}
        out.append(f"Editor: {'an edit exists' if ed.get('exists') else 'no edit yet'}"
                   + (f", {ed.get('seconds')} s, canvas {ed.get('canvas')}" if ed.get("exists") else ""))
    video = p.get("video")
    line = f"Render: {video}"
    if p.get("video_changes"):
        line += " (changed since: " + "; ".join(p["video_changes"][:8]) + ")"
    out.append(line)
    if p.get("thumbnail_url"):
        out.append("Thumbnail: " + ("outdated (" + "; ".join(p.get("thumbnail_changes") or ["older than the script"]) + ")"
                                    if p.get("thumbnail_outdated") else "ready"))
    if p.get("youtube"):
        out.append(f"On YouTube: {p['youtube'].get('url') or p['youtube'].get('id')}")
    short = p.get("short") or {}
    if short:
        out.append(f"Short: {short.get('state')}")
    tr = p.get("translations") or {}
    if tr.get("languages"):
        missing = [lang for lang, url in (tr.get("files") or {}).items() if not url]
        out.append(f"Caption languages: {', '.join(tr['languages'])}" + (f" (not translated yet: {', '.join(missing)})" if missing else ""))
    problems = {stage: probs for stage, probs in (p.get("setup") or {}).items() if probs}
    if problems:
        out.append("Not set up: " + " ".join(f"[{stage}] {' '.join(probs)}" for stage, probs in problems.items()))
    if p.get("failure"):
        out.append(f"Open failure: {p['failure'].get('label')}: {p['failure'].get('error')}")
    jobs = p.get("jobs") or []
    if jobs:
        out.append("Recent jobs: " + "; ".join(f"{j['label']} (job {j['id']}, {j['status']}"
                                               f"{': ' + j['error'] if j.get('error') else ''})" for j in jobs[:5]))
    if scenes:
        out.append("Scenes:")
        start = 0.0
        tl = [s for s in (p.get("short") or {}).get("scene_seconds") or []]
        for i, scene in enumerate(scenes):
            info = infos[i] if i < len(infos) else {}
            seconds = tl[i] if i < len(tl) else (len((scene.get("narration") or "").split()) * 60 / config.WORDS_PER_MINUTE)
            out += scene_line(i, scene, info, start, seconds)
            start += seconds
    return "\n".join(out)


@assist_tool("scene_details", "One scene in full: its script entry (narration, visual, shots, transition, pause, "
             "music, on-screen text, its chart, and its drawing with every shape, to change it with set_drawing), "
             "its narration's state and length, its visual and every shot with kind, length "
             "and provenance, and how the render shares the scene among the shots.",
             {"project": PROJECT_PROP, "scene": {"type": "integer", "description": "The scene's number, from 1"}},
             says=lambda a: f"Reading scene {a['scene']}")
def tool_scene_details(host, slug, project, scene):
    name = tool_project(host, slug, project)
    p = host.call("GET", f"/api/projects/{name}")
    scenes = (p.get("script") or {}).get("scenes") or []
    if not 1 <= int(scene) <= len(scenes):
        raise AssistantError(f"{p['title']} has scenes 1 to {len(scenes)}" if scenes else f"{p['title']} has no script yet")
    i = int(scene) - 1
    info = (p.get("scene_info") or [{}] * len(scenes))[i]
    seconds = ((p.get("short") or {}).get("scene_seconds") or [None] * len(scenes))[i]
    return {"scene": i + 1, "of": len(scenes), "seconds": seconds, "script": scenes[i], "narration": info.get("audio"),
            "visual": info.get("asset"), "shots_wanted": info.get("shots_wanted"), "shot_plan": info.get("shot_plan")}


def page_route(host, route: str) -> str:
    """A route the dock can open, checked: the Videos page, the queue, the Library, Settings (a section), or a
    video's tab."""
    route = str(route or "").strip()
    if route in ("#/", "#/queue", "#/library", "#/settings") or re.fullmatch(r"#/settings/[a-z0-9-]{1,40}", route):
        return route
    m = re.fullmatch(r"#/p/([a-z0-9][a-z0-9-]{0,80})(?:/([a-z]+))?", route)
    if not m:
        raise AssistantError(f"{route!r} is not a page of the app (#/, #/queue, #/library, #/settings, #/p/<slug>/<tab>)")
    if m.group(2) and m.group(2) not in ASSIST_TABS:
        raise AssistantError(f"A video has the tabs {', '.join(ASSIST_TABS)}")
    kind = next((p.get("kind") for p in host.call("GET", "/api/projects") if p["slug"] == m.group(1)), None)
    if kind is None:
        raise AssistantError(f"There is no video {m.group(1)}")
    if kind == "animation" and m.group(2) not in (None, "editor", "log"):
        raise AssistantError(f"{m.group(1)} is an animation: it has only the editor and log tabs")
    return route


@assist_tool("open_page", "Take the creator to a page of the app (the dock stays open): #/, #/queue, #/library, "
             "#/settings, or a video's tab #/p/<slug>/<tab> with tab script, visuals, video, short, editor or log.",
             {"route": {"type": "string", "description": "The page, e.g. #/p/why-is-the-sky-blue/visuals"},
              "label": {"type": "string", "description": "A few words for the link, e.g. 'the Visuals tab'"}},
             kind="client", says=lambda a: f"Opening {a.get('label') or a['route']}")
def tool_open_page(host, slug, route, label):
    return {"opened": page_route(host, route), "label": str(label or "")[:60]}


# ----------------------------------------------------------------------------
# Tools: reading (TASK-067)
# ----------------------------------------------------------------------------
ASSIST_SETTING_SECTIONS = (   # the Settings page's sections (#/settings/<id>) and the .env settings each one holds
    ("channels", "Channels", ()),
    ("sound", "Sound", ("MUSIC_PATH", "MUSIC_VOLUME", "MUSIC_DUCKING", "VOICE_TONE")),
    ("music", "Music library", ()),
    ("voice", "Voice generation", ("VOICE_STABILITY", "VOICE_SIMILARITY", "VOICE_STYLE", "VOICE_SPEED", "VOICE_PAUSE", "VOICE_PACE_LIMIT",
                                   "VOICE_SPEAKER_BOOST", "ELEVENLABS_COST_PER_1K", "ELEVENLABS_STT_COST_PER_HOUR",
                                   "MINIMAX_MODEL", "MINIMAX_COST_PER_1K", "KOKORO_COST_PER_1K", "KOKORO_ENGINE",
                                   "KOKORO_LOCAL_DIR", "VOICE_TIMINGS",
                                   "FAL_STT_MODEL", "FAL_STT_COST_PER_MIN", "KIDS_VOICE", "KIDS_VOICE_SPEED",
                                   "CHARACTER_VOICES")),
    ("video", "Video", ("TRANSITION", "CROSSFADE", "SCENE_PAUSE", "END_PAUSE", "AUTO_AI_IMAGES", "AUTO_AI_CLIPS",
                        "AUTO_APPLY_FIXES", "CLAUDE_DIRECTION", "CLAUDE_VOICE_PAUSES", "CALLOUTS", "AUTO_CHAPTERS",
                        "SHOT_SECONDS", "OUTPUT_SIZE")),
    ("sources", "Visual sources", ("VISUAL_PROVIDERS", "AUTO_PICK", "ALLOW_SHARE_ALIKE", "KEEP_UPLOADS")),
    ("ai", "AI-generated visuals (fal.ai)", ("AI_VISUALS", "AI_IMAGE_MODEL", "AI_IMAGE_COST", "AI_IMAGE_SIZE", "AI_VIDEO_MODEL",
                                            "AI_VIDEO_COST", "AI_ANIMATE_MODEL", "AI_ANIMATE_COST", "AI_REMOVE_BG_MODEL",
                                            "AI_REMOVE_BG_COST", "AI_MODEL3D_MODEL", "AI_MODEL3D_COST", "AI_TAKES",
                                            "CLAUDE_IMAGE_PROMPTS",
                                            "CLAUDE_MOTION_CHECK")),
    ("drawings", "Drawings", ("DRAWING_MODEL", "DRAWING_STYLE", "DRAWING_SECONDS", "DRAW_COLOURS", "DRAW_STEADY",
                              "DRAW_STARTER_POSES")),
    ("charts", "Charts", ("CHART_ANIMATE", "CHART_SECONDS", "CHART_THEME")),
    ("description", "Description", ("DESCRIPTION_CLOSING", "DESCRIPTION_HASHTAGS")),
    ("editor", "Editor", ("LIBRARY_DIR", "EDITOR_PROXY_HEIGHT", "EDITOR_REVISIONS", "EDITOR_CHUNK_SECONDS",
                          "EDITOR_DUCK_DB", "AI_STYLE_CARTOON", "AI_STYLE_ANIME", "AI_STYLE_REALISTIC",
                          "AI_CHARACTER_PROMPT", "CHARACTER_SIZE")),
    ("scenes3d", "3D scenes (Blender)", ("SCENES_3D", "BLENDER_PATH", "SCENE3D_SAMPLES", "SCENE3D_LEVEL", "SCENE3D_FINISH",
                                       "SCENE3D_STEP", "SCENE3D_STALL", "SCENE3D_CARD_MINUTES")),
    ("instagram", "Instagram Reels (Editor)", ("INSTAGRAM_API", "INSTAGRAM_UPLOAD", "INSTAGRAM_API_VERSION")),
    ("assistant", "Assistant", ("ASSISTANT", "ASSISTANT_MODEL", "ASSISTANT_EFFORT", "ASSISTANT_MAX_STEPS", "ASSISTANT_MAX_CHIPS", "ASSISTANT_FILE_CHARS",
                                "ASSISTANT_FRAMES", "ASSISTANT_LOOK", "ASSISTANT_CHIPS", "ASSISTANT_SUGGESTIONS", "ASSISTANT_SUGGESTIONS_AUTO", "ASSISTANT_FALLBACK", "ASSISTANT_STREAM", "ASSISTANT_CACHE_HOUR",
                                "ASSISTANT_DIR")),
    ("captions", "Caption languages", ("CAPTION_LANGUAGES",)),
    ("setup", "Setup (keys, sign-ins, FFmpeg; the models below are set in .env)", ("ELEVENLABS_MODEL", "ELEVENLABS_STT_MODEL")),
)
ASSIST_SECTION_NOTES = {
    "channels": "Kept in channels.json, not .env: each channel's description, voice, music, language, length and "
                "YouTube category. A video's channel is chosen on its Script tab.",
    "music": "The tracks in music/ that videos can use; a video's own track is chosen on its Video tab.",
    "setup": "Whether each key is set and each sign-in done (setup_status tells); keys themselves are never shown.",
}
ASSIST_SECRET = re.compile(r"KEY|TOKEN|SECRET|PASSWORD")
ASSIST_CHOSEN = ("auto", "fallback", "claude", "you", "upload", "ai", "chart", "drawing", "scene3d")   # assets.json "chosen" with a meaning
_setting_notes: dict = {"key": None, "notes": {}}


def setting_notes() -> dict[str, str]:
    """What each setting does: the comment lines above it in .env.example (settings listed together share them)."""
    path = config.SCRIPT_DIR / ".env.example"
    try:
        key = path.stat().st_mtime_ns
    except OSError:
        return {}
    if _setting_notes["key"] != key:
        notes, block, after_setting = {}, [], False
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line:
                block, after_setting = [], False
            elif line.startswith("#"):
                if after_setting:
                    block, after_setting = [], False
                block.append(line.lstrip("#").strip())
            elif "=" in line:
                name = line.split("=", 1)[0].strip()
                if block and not ASSIST_SECRET.search(name):
                    notes.setdefault(name, " ".join(block))
                after_setting = True
        _setting_notes.update(key=key, notes=notes)
    return _setting_notes["notes"]


def project_or_none(slug: str | None, project: str) -> str | None:
    return str(project or "").strip() or slug


def assist_seconds(frames) -> float:
    return round(float(frames or 0) / config.FPS, 2)


@assist_tool("editor_summary", "A video's or animation's edit in the Editor: canvas, length, revision, each track's "
             "clips in time order (id, name, start and end in seconds, asset, effects), the characters with their "
             "poses (a 3D character with its clips and expressions), the charts made for it, the 3D scenes with their "
             "state (data: not rendered yet; rendered; stale, with why) and the still pictures a 3D set may stand in "
             "front of, and the exports with their publishing.",
             {"project": PROJECT_PROP}, says=lambda a: f"Reading the edit of {a.get('project') or 'this video'}")
def tool_editor_summary(host, slug, project):
    name = tool_project(host, slug, project)
    ed = host.call("GET", f"/api/projects/{name}/editor")
    doc = ed.get("doc")
    if not doc:
        return f"{name} has no edit yet: the Editor tab starts one (from the prepared scenes, or empty)."
    assets = doc.get("assets") or {}
    labels = ed.get("tracks") or {}
    tracks: dict[str, list] = {}
    for c in sorted(doc.get("clips") or [], key=lambda c: (c["start"], c["id"])):
        a = assets.get(c.get("asset") or "") or {}
        row = {"id": c["id"], "name": c.get("name") or c.get("text") or a.get("name") or c.get("asset") or c["track"],
               "start": assist_seconds(c["start"]), "end": assist_seconds(c["start"] + c["len"])}
        if c.get("asset"):
            row.update(asset=c["asset"], kind=a.get("kind"))
            if a.get("speaker"):   # (a character's line)
                row["said_by"] = (assets.get(a["speaker"]) or {}).get("name") or a["speaker"]
        effects = []
        if c.get("preset"):
            effects.append(f"preset {c['preset']}")
        if c.get("transition"):
            effects.append(f"transition {c['transition'].get('effect')} {assist_seconds(c['transition'].get('frames'))} s")
        if c.get("kfs"):
            effects.append(f"{len(c['kfs'])} keyframes")
        effects += [words for key, words in (("flip", "mirrored"), ("face", "faces the way it moves"),
                                             ("orient", "turns along its path"), ("tint", "tinted"),
                                             ("shadow", "shadow")) if c.get(key)]
        if c.get("poses"):
            effects.append(f"{len(c['poses'])} pose changes")
        if c.get("mouth"):
            m = c["mouth"]
            effects.append("speaks its own lines only" if m.get("own") else
                           f"speaks with the narration clip {m['nar']}" if m.get("nar") else
                           "speaks with the narrator's lines (any narration under it that no other character says)")
        if c["track"] in ("nar", "sfx", "mus") and c.get("vol") not in (None, 80, 80.0):
            effects.append(f"volume {c['vol']}")
        if effects:
            row["effects"] = effects
        tracks.setdefault(f"{labels.get(c['track'], c['track'])} ({c['track']})", []).append(row)
    voices = ed.get("voices") or {}
    cast = voices.get("characters") or {}
    models = ed.get("models") or {}
    characters = [{"id": aid, "name": a.get("name") or aid, "kind": a.get("kind"),
                   **({"parts": len(a.get("parts") or []), "poses": sorted(a.get("poses") or {})} if a.get("kind") == "rig" else {}),
                   **({k: models[aid][k] for k in ("clips", "expressions", "roles", "speaks", "hands")} if aid in models else {}),
                   "voice": (cast.get(aid) or {}).get("label") or "none yet (given one of its own when it first speaks)"}
                  for aid, a in assets.items() if aid in cast]
    kinds: dict[str, int] = {}
    for a in assets.values():
        kinds[a.get("kind")] = kinds.get(a.get("kind"), 0) + 1
    exports = []
    for r in host.call("GET", f"/api/projects/{name}/editor/exports")[:10]:
        pub = r.get("publish") or {}
        exports.append({"id": r.get("id"), "name": r.get("name"), "layout": r.get("layout"), "seconds": r.get("seconds"),
                        "pixels": f"{r['width']}×{r['height']}" if r.get("width") else None,   # (what the file is: a larger export says so)
                        **({"codec": config.EXPORT_CODECS[r["codec"]][0]} if r.get("codec") in config.EXPORT_CODECS   # (and one that is not H.264)
                           and r["codec"] != config.EXPORT_CODEC else {}),
                        "status": r.get("status"), "started": r.get("started"), "error": r.get("error"),
                        "published": pub.get("status"), "youtube": pub.get("url") or pub.get("video_id")})
    charts = []   # (the charts made for this edit: editor_chart draws one again in place)
    for aid in ed.get("charts") or []:
        kept = chart.read_chart(config.PROJECTS_DIR / name, aid)
        if kept and aid in assets:
            charts.append({"id": aid, "name": assets[aid].get("name") or aid, "chart": chart.chart_words(kept["chart"]),
                           **({"seconds": kept["length"]} if assets[aid].get("kind") == "video" else {"picture": True})})
    placed = {c.get("asset") for c in doc.get("clips") or []}
    pictures = [{"id": aid, "name": a.get("name") or aid} for aid, a in assets.items()
                if a.get("kind") == "image" and not a.get("pictures")][:40]
    scenes = [{k: v for k, v in dict(s, on_timeline=sid in placed, rendering=bool(s.get("job")),
                                     blender_file=blend_words(s)).items()
               if k in ("id", "name", "seconds", "cast", "set", "state", "why", "quality", "took", "on_timeline", "rendering",
                        "blender_file")
               and v not in ("", None)} for sid, s in (ed.get("scenes3d") or {}).items()]
    return {"canvas": doc.get("canvas"), "size": ed.get("size"), "seconds": assist_seconds(ed.get("frames")),
            "rev": doc.get("rev"), "saved": doc.get("saved"), "style": doc.get("style"),
            "music_dips_db": doc.get("duck"), "muted": [t for t, m in (doc.get("muted") or {}).items() if m],
            "tracks": tracks, "assets": kinds, "characters": characters, "charts": charts,
            **({"scenes3d": scenes} if scenes else {}),
            # (while 3D scenes are on: the edit's still pictures, placed or not, each a backdrop a set may stand in front of)
            **({"pictures": pictures} if config.SCENES_3D and pictures else {}),
            "narrator_voice": (voices.get("narrator") or {}).get("label"), "exports": exports}


@assist_tool("costs_summary", "What has been spent: on one video, per kind of call (Claude, ElevenLabs, fal.ai) with "
             "calls and amounts; in a general thread with an empty project, on all videos together, per video, and "
             "on calls outside a video (topic ideas).",
             {"project": PROJECT_PROP}, says="Adding up the costs")
def tool_costs_summary(host, slug, project):
    name = project_or_none(slug, project)
    if name:
        p = host.call("GET", f"/api/projects/{name}")
        c = p.get("costs") or {}
        return {"video": p["title"], "total": c.get("text") or "nothing", "usd": c.get("usd"),
                "elevenlabs_characters": c.get("characters"), "by_task": c.get("tasks") or []}
    total = host.call("GET", "/api/costs")
    rows = [{"slug": p["slug"], "title": p["title"], "usd": (p.get("costs") or {}).get("usd") or 0,
             "text": (p.get("costs") or {}).get("text") or "nothing"} for p in host.call("GET", "/api/projects")]
    rows.sort(key=lambda r: -r["usd"])
    return {"all_videos": total.get("videos"), "outside_videos": total.get("outside"), "per_video": rows[:40]}


@assist_tool("setup_status", "What is set up: whether each API key is set (never the key), the YouTube and Instagram "
             "sign-ins, FFmpeg, the visual sources, the models and the problems Settings reports; with a project, "
             "what each of its steps still needs. Settings -> Setup (#/settings/setup) shows the same.",
             {"project": PROJECT_PROP}, says="Checking the setup")
def tool_setup_status(host, slug, project):
    st = host.call("GET", "/api/status")
    out = {"keys_set": st.get("keys"), "ffmpeg": st.get("ffmpeg") or "not found", "cross_fades": st.get("xfade"),
           "models": dict(st.get("models") or {}, assistant=(st.get("assistant") or {}).get("model")),
           "problems": st.get("problems") or [],
           "visual_sources": [{k: s.get(k) for k in ("id", "name", "enabled", "key", "key_set", "ready")}
                              for s in st.get("providers") or []],
           "route": "#/settings/setup"}
    name = project_or_none(slug, project)
    if name:
        p = host.call("GET", f"/api/projects/{name}")
        out["video"] = p["title"]
        out["steps_not_set_up"] = {stage: probs for stage, probs in (p.get("setup") or {}).items() if probs}
    return out


@assist_tool("job_status", "One job by its id (as project_brief lists them): its label, state, error and the last "
             "lines of its log; with an empty id, the jobs running or waiting now and the latest ones. Jobs are known "
             "since the web interface last started.",
             {"job": {"type": "string", "description": "The job's id, or empty for the list"}},
             says=lambda a: "Checking a job" if a.get("job") else "Checking the jobs")
def tool_job_status(host, slug, job):
    keys = ("id", "label", "project", "action", "status", "error", "created", "started", "finished")
    jid = str(job or "").strip()
    if jid:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", jid):
            raise AssistantError(f"{jid!r} is not a job id")
        j = host.call("GET", f"/api/jobs/{jid}?since=0")
        return dict({k: j.get(k) for k in keys}, log=(j.get("lines") or [])[-40:])
    jobs = host.call("GET", "/api/jobs")
    active = [{k: j.get(k) for k in keys} for j in jobs if j.get("status") in ("queued", "running")]
    latest = [{k: j.get(k) for k in keys} for j in jobs if j.get("status") not in ("queued", "running")][:10]
    return {"active": active, "latest": latest} if jobs else "No jobs since the web interface started."


@assist_tool("activity_tail", "The last lines of a video's activity log: what its jobs and edits did, with times.",
             {"project": PROJECT_PROP, "lines": {"type": "integer", "description": "How many lines (up to 200)"}},
             says="Reading the activity log")
def tool_activity_tail(host, slug, project, lines):
    name = tool_project(host, slug, project)
    p = host.call("GET", f"/api/projects/{name}")
    text = p.get("activity") or ""
    rows = text.rstrip().splitlines()
    if len(text) >= 20000 and rows:   # (the state carries the log's end: its first line may be cut)
        rows = rows[1:]
    rows = rows[-min(max(int(lines or 40), 1), 200):]
    return "\n".join(rows) if rows else f"{p['title']} has no activity yet."


@assist_tool("settings_values", "The app's settings as they are now, grouped by the section of the Settings page "
             "that holds each one (its route opens it), with what each does. Keys and tokens are never included. "
             "You cannot change settings: say where the setting is and link its section.",
             {"section": {"type": "string", "enum": [""] + [s[0] for s in ASSIST_SETTING_SECTIONS],
                          "description": "One section, or empty for all"}},
             says="Reading the settings")
def tool_settings_values(host, slug, section):
    st = host.call("GET", "/api/status")
    values, notes = st.get("settings") or {}, setting_notes()
    want = str(section or "").strip().lower()
    out = []
    for sid, title, keys in ASSIST_SETTING_SECTIONS:
        if want and sid != want:
            continue
        entry = {"section": sid, "title": title, "route": f"#/settings/{sid}"}
        if sid in ASSIST_SECTION_NOTES:
            entry["about"] = ASSIST_SECTION_NOTES[sid]
        entry["settings"] = [{"name": k, "value": values[k], "does": notes.get(k, "")}
                             for k in keys if k in values and not ASSIST_SECRET.search(k)]
        if sid == "setup":
            entry["models"] = st.get("models")
        out.append(entry)
    if not out:
        raise AssistantError(f"There is no section {want!r}: " + ", ".join(s[0] for s in ASSIST_SETTING_SECTIONS))
    return {"sections": out}


@assist_tool("retention", "How many viewers were still watching through each scene of the uploaded video (percent at "
             "the scene's start and end, and the drop), the scenes that lost the most, with views, likes and the "
             "average view, as YouTube last reported them.",
             {"project": PROJECT_PROP}, says="Reading the audience retention")
def tool_retention(host, slug, project):
    name = tool_project(host, slug, project)
    p = host.call("GET", f"/api/projects/{name}")
    if not p.get("youtube"):
        return f"{p['title']} is not on YouTube yet, so there is no audience data."
    stats = (p.get("stats") or {}).get("video") or {}
    out = {"video": p["title"], "url": p["youtube"].get("url")}
    out.update({k: stats.get(k) for k in ("views", "likes", "comments", "avg_view_seconds", "avg_view_percent")
                if stats.get(k) is not None})
    ret = p.get("retention") or []
    if not ret:
        out["retention"] = None
        out["note"] = ("YouTube has not reported audience retention for it yet (it comes some days after the upload, "
                       "once enough people watched); refreshing the statistics on the Videos page fetches it.")
        return out
    scenes = (p.get("script") or {}).get("scenes") or []
    rows = [{"scene": i + 1, "starts": " ".join((scenes[i].get("narration") or "").split()[:8]) if i < len(scenes) else "",
             "start": r["start"], "end": r["end"], "drop": r["drop"]} for i, r in enumerate(ret)]
    out.update(scenes=rows, biggest_drops=[r["scene"] for r in sorted(rows, key=lambda r: -r["drop"])[:3]])
    return out


@assist_tool("search_visuals", "Search for a scene's visual as the Visuals tab's picker does (free: stock, cartoon, archive "
             "and NASA searches; source ai lists the AI pictures and clips already made for this video; source mine "
             "lists the creator's own uploaded pictures and clips, this video's and their other videos', the query "
             "filtering them by name). Returns candidates by id with a thumbnail; nothing is downloaded or changed.",
             {"project": PROJECT_PROP, "scene": {"type": "integer", "description": "The scene's number, from 1"},
              "query": {"type": "string", "description": "Search words, or empty for the scene's own query"},
              "source": {"type": "string", "enum": ["", "nasa", "stock_video", "stock_photo", "cartoon", "archive", "ai",
                                                    "mine"],
                         "description": "Where to search, or empty for the scene's own source"}},
             says=lambda a: f"Searching visuals for scene {a['scene']}")
def tool_search_visuals(host, slug, project, scene, query, source):
    from urllib.parse import urlencode
    name = tool_project(host, slug, project)
    if int(scene) < 1:
        raise AssistantError("Scenes are numbered from 1")
    q = {k: v for k, v in (("q", " ".join(str(query or "").split())[:100]), ("source", str(source or "")),
                           ("scope", "all" if source == "mine" else "")) if v}
    r = host.call("GET", f"/api/projects/{name}/scenes/{int(scene) - 1}/candidates" + (f"?{urlencode(q)}" if q else ""))
    results = []
    for c in r.get("results") or []:
        row = {"id": c.get("id"), "kind": c.get("kind"), "provider": c.get("provider"),
               "title": str(c.get("title") or "")[:100], "thumb": c.get("thumb")}
        if c.get("duration"):
            row["seconds"] = c["duration"]
        if c.get("width") and c.get("height"):
            row["size"] = f"{c['width']}x{c['height']}"
        if c.get("credit"):
            row["credit"] = str(c["credit"])[:80]
        row.update({k: c[k] for k in ("current", "used_in", "rejected") if c.get(k)})
        results.append(row)
    remember_seen(name, results[:24])
    return {"scene": int(scene), "query": r.get("query"), "source": r.get("source"), "scene_seconds": r.get("scene_seconds"),
            "results": results[:24], "errors": r.get("errors") or []}


def clip_used(v: dict) -> float:
    """How long a clip plays: the part of it that is used."""
    length = float(v.get("length") or 0)
    end = v.get("end") if v.get("end") is not None else length
    return max(float(end or 0) - float(v.get("start") or 0), 0.0)


def health_findings(p: dict) -> list[dict]:
    """The deterministic checks of the fix catalogue (FR-A31) on a project's state as GET /api/projects/<slug> gives
    it: each finding is {code, scene (from 1, or None), text, fixes: [{tool, args, label}]}; a fix's args name what
    the check knows (the project, the scene), the rest is for Claude or the creator to fill in."""
    slug, out = p["slug"], []

    def add(code, text, scene=None, *fixes):
        out.append({"code": code, "scene": scene, "text": text,
                    "fixes": [{"tool": tool, "args": args if tool == "open_page" else dict({"project": slug}, **args),
                               "label": label} for tool, args, label in fixes]})

    f = p.get("failure")
    if f:
        retry = dict(f.get("retry") or {})
        if isinstance(retry.get("scene"), int):
            retry["scene"] += 1
        fixes = [("open_page", {"route": f"#/p/{slug}/{f.get('tab') or 'log'}", "label": f"the {f.get('tab') or 'log'} tab"},
                  "See where it stopped")]
        if retry.get("action"):
            fixes.insert(0, ("run_action", retry, f"Run “{f['label']}” again"))
        add("job_failed", f"{f['label']} {'was interrupted' if f.get('status') == 'interrupted' else 'failed'}: "
            f"{f.get('error') or 'no error was recorded'}", retry.get("scene"), *fixes)
    by_problem: dict[str, list[str]] = {}
    rank = {stage: k for k, stage in enumerate(("script", "voiceover", "render", "build", "upload"))}
    for stage, probs in sorted((p.get("setup") or {}).items(), key=lambda kv: (rank.get(kv[0], 9), kv[0])):
        for prob in probs or []:
            by_problem.setdefault(prob, []).append(stage)
    for prob, stages in by_problem.items():
        add("not_set_up", f"Not set up ({', '.join(stages)}): {prob}", None,
            ("open_page", {"route": "#/settings/setup", "label": "Settings → Setup"}, "Open Settings → Setup"))
    script = p.get("script") or {}
    scenes = script.get("scenes") or []
    for issue in (p.get("factcheck") or {}).get("issues") or []:
        k = issue.get("scene")
        if not isinstance(k, int) or not 0 <= k < len(scenes):
            continue   # (its scene was deleted)
        fixed = (issue.get("fixed_narration") or "").strip()
        if fixed and (scenes[k].get("narration") or "").strip() == fixed:
            continue
        add("factcheck_issue", f"Scene {k + 1}: the fact-checker found: {issue.get('problem')}", k + 1,
            *([("apply_factcheck_fix", {"scene": k + 1}, f"Put the fact-checker's wording into scene {k + 1}")] if fixed else []),
            ("set_narration", {"scene": k + 1}, f"Reword scene {k + 1}"))
    target, minutes = p.get("target_minutes"), p.get("minutes")
    if scenes and target and minutes and not 0.7 <= minutes / target <= 1.3:
        add("length_off", f"The narration runs about {minutes} min; the target is {target} min.", None,
            ("set_narration", {}, "Shorten or lengthen some scenes' narration"),
            ("run_action", {"action": "rewrite", "minutes": target}, f"Have Claude write the script again at {target} min"))
    infos = p.get("scene_info") or []
    seconds = (p.get("short") or {}).get("scene_seconds") or []
    for i, scene in enumerate(scenes):
        n, info = i + 1, infos[i] if i < len(infos) else {}
        pace = (info.get("audio") or {}).get("pace") or {}
        if pace.get("fast"):   # (TASK-114) one reading much faster than the video's others
            add("narration_rushed", f"Scene {n} was read at {pace['wpm']:.0f} words a minute, this video's scenes "
                f"usually at about {pace['usual']:.0f}, so it may sound rushed.", n,
                ("run_action", {"action": "revoice", "scene": n}, f"Narrate scene {n} again (another take)"),
                ("set_narration", {"scene": n}, f"Put a [pause] after a short sentence of scene {n}"))
        asset = info.get("asset")
        if not asset or not asset.get("url"):
            silent = (info.get("audio") or {}).get("state") == "silent"
            add("silent_no_visual" if silent else "no_visual",
                f"Scene {n} is a silent pause with no visual." if silent else f"Scene {n} has no visual yet.", n,
                ("search_visuals", {"scene": n}, f"Find a visual for scene {n}"),
                ("run_action", {"action": "find_visual", "scene": n}, f"Fetch a visual for scene {n} automatically"))
            continue
        if asset.get("chosen") == "fallback":
            add("fallback_visual", f"Scene {n}'s visual came from a broader search than its query "
                f"({asset.get('query') or (scene.get('visual') or {}).get('query')!r}), so it may not fit.", n,
                ("search_visuals", {"scene": n}, f"Look for a better visual for scene {n}"))
        shown = [asset] + [s for s in asset.get("shots") or [] if s]
        unknown = [v for v in shown if v.get("chosen") not in ASSIST_CHOSEN]
        if unknown:
            what = "its visual" if len(unknown) == 1 and unknown[0] is asset else f"{len(unknown)} of its visuals"
            add("provenance_missing", f"Scene {n}: where {what} came from, and under what licence, was not recorded.", n,
                ("search_visuals", {"scene": n}, "Replace it with a visual whose licence is known"))
        plan = info.get("shot_plan") or []
        if any(s.get("loops") for s in plan):
            clips = [v for v in shown[:len(plan)] if v.get("kind") == "video"]
            length = seconds[i] if i < len(seconds) else sum(s.get("seconds") or 0 for s in plan)
            add("clip_loops", f"Scene {n} lasts {length:.1f} s but its clip{'s' if len(clips) > 1 else ''} "
                f"{'together ' if len(clips) > 1 else ''}last{'' if len(clips) > 1 else 's'} "
                f"{sum(clip_used(v) for v in clips):.1f} s, so a clip plays more than once.", n,
                ("set_shots", {"scene": n, "shots": len(plan) + 1}, f"Show one more visual in scene {n}"),
                ("search_visuals", {"scene": n}, f"Find a longer clip for scene {n}"),
                ("set_narration", {"scene": n}, f"Shorten scene {n}'s narration"))
    if p.get("video") == "outdated":
        why = "; ".join(p.get("video_changes") or []) or "narration or visuals are missing, or newer than it"
        whole = bool(p.get("voice_todo")) or p.get("visuals_ready", 0) < len(scenes)
        add("render_outdated", f"The render is outdated: {why}.", None,
            ("run_action", {"action": "build" if whole else "render"},
             "Build the video (what is missing, then the render)" if whole else "Render the video again"))
    if p.get("thumbnail_url") and p.get("thumbnail_outdated"):
        why = "; ".join(p.get("thumbnail_changes") or []) or "the script changed after it was made"
        add("thumbnail_outdated", f"The thumbnail is outdated: {why}.", None,
            ("run_action", {"action": "thumbnail"}, "Make the thumbnail again"))
    short = p.get("short") or {}
    if short.get("seconds") and short.get("max_seconds") and short["seconds"] > short["max_seconds"]:
        add("short_long", f"The Short (scenes {short.get('first', 0) + 1} to {short.get('last', 0) + 1}) runs "
            f"{short['seconds']:.0f} s; a Short may last at most {short['max_seconds']} s.", None,
            ("open_page", {"route": f"#/p/{slug}/short", "label": "the Short tab"}, "Choose fewer scenes on the Short tab"))
    for s in p.get("scenes3d") or []:   # (FR-A66; tool_health_check adds them from the edit)
        add("scene3d_stale", f"The 3D scene “{s['name'] or s['id']}” in the edit is out of date: {s['why']}.", None,
            ("run_action", {"action": "editor_scene3d", "options": {
                "asset": s["id"], "quality": s.get("quality") or "final",
                **({"source": "blend"} if s.get("from") == "blend" and s.get("blend") else {})}},
             f"Render “{s['name'] or s['id']}” again (free; it takes time, which its card or outcome says)"))
    yt = p.get("youtube") or {}
    if yt and p.get("uses_ai") and yt.get("synthetic") is False:
        add("ai_undisclosed", "The video on YouTube shows AI-generated visuals but was uploaded without the "
            "“altered or synthetic content” disclosure: tick it in YouTube Studio.", None)
    tr = p.get("translations") or {}
    missing = [lang for lang in tr.get("languages") or [] if lang not in (tr.get("uploaded") or {})]
    if yt and missing:
        add("translations_missing", f"The captions, title and description are not on YouTube in: {', '.join(missing)}.",
            None, ("run_action", {"action": "translate"}, "Add the translations (about a cent per language)"))
    return out


@assist_tool("health_check", "The app's own checks of a video, computed from its files: clips shorter than their "
             "scene, scenes without a visual, fallback visuals, visuals whose source was not recorded, unresolved "
             "fact-check issues, narration far from the target length, a narration read much faster than the video's "
             "others, an outdated render or thumbnail, a Short over "
             "a minute, AI visuals uploaded without the disclosure, missing caption translations, a failed job, steps "
             "not set up, a 3D scene whose clip is out of date. Each finding names the tools that would fix it. Report the findings as given (do not "
             "recompute them) and add your judgement.",
             {"project": PROJECT_PROP}, says=lambda a: f"Checking {a.get('project') or 'this video'}")
def tool_health_check(host, slug, project):
    name = tool_project(host, slug, project)
    p = host.call("GET", f"/api/projects/{name}")
    if config.SCENES_3D:   # (the edit's 3D scenes whose clip no longer shows their shot or their lines)
        ed = host.call("GET", f"/api/projects/{name}/editor")
        p["scenes3d"] = [s for s in (ed.get("scenes3d") or {}).values() if s.get("state") == "stale"]
    found = health_findings(p)
    return {"video": p["title"], "findings": found} if found else f"{p['title']}: the checks found nothing to fix."


# ----------------------------------------------------------------------------
# The review (FR-A29, FR-A30): the brief, the app's own checks and the audience data, and stills of the render
# when Settings allow, for Claude's judgement. The stills are made here by FFmpeg: nothing paid besides the chat.
# ----------------------------------------------------------------------------
ASSIST_STILLS = 8
ASSIST_STILL_WIDTH = 320


class ToolImages:
    """A tool result with pictures: the data, then each picture after its caption: JPEG bytes, or {"url": ...} for
    one the API fetches itself (nothing uploaded)."""

    def __init__(self, data, images: list[tuple[str, bytes | dict]]):
        self.data, self.images = data, images


def review_scene_starts(p: dict) -> list[float]:
    """Each scene's start in seconds, as the brief gives them (the render's timeline, else the narration's length)."""
    scenes = (p.get("script") or {}).get("scenes") or []
    tl = (p.get("short") or {}).get("scene_seconds") or []
    starts, at = [], 0.0
    for i, scene in enumerate(scenes):
        starts.append(at)
        at += tl[i] if i < len(tl) else len((scene.get("narration") or "").split()) * 60 / config.WORDS_PER_MINUTE
    return starts


def video_stills(video: Path, starts: list[float], count: int = ASSIST_STILLS) -> list[dict]:
    """Up to `count` small stills of a video at evenly spaced times, each with its time and the scene (from 1) it
    falls in."""
    duration = common.media_duration(video)
    out = []
    for k in range(count):
        at = round(duration * (k + 0.5) / count, 2)
        r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{at}", "-i", str(video), "-frames:v", "1",
                            "-vf", f"scale={ASSIST_STILL_WIDTH}:-2", "-q:v", "6", "-f", "image2pipe", "-vcodec", "mjpeg",
                            "-"], capture_output=True, timeout=120)
        if r.returncode == 0 and r.stdout:
            scene = max((i for i, s in enumerate(starts) if s <= at), default=None)
            out.append({"at": at, "scene": scene + 1 if scene is not None else None, "jpeg": r.stdout})
    return out


@assist_tool("review_video", "Everything for reviewing a video: its brief, the app's own checks (findings with their "
             "fixes), the audience retention per scene when YouTube has reported it, and, when Settings allow, up to "
             "eight small stills of the latest render with the time and scene of each. Nothing paid.",
             {"project": PROJECT_PROP}, says="Gathering the video for a review")
def tool_review_video(host, slug, project):
    name = tool_project(host, slug, project)
    p = host.call("GET", f"/api/projects/{name}")
    data = {"video": p["title"], "brief": tool_project_brief(host, slug, name), "findings": health_findings(p),
            "chips": f"Offer at most {config.ASSISTANT_MAX_CHIPS} fixes as chips in this answer, the most important "
                     "first; say how many more you found."}
    if p.get("youtube"):
        data["audience"] = tool_retention(host, slug, name)
    video = config.PROJECTS_DIR / name / "final.mp4"
    stills = []
    if not config.ASSISTANT_FRAMES:
        data["stills"] = "None: Settings → Assistant does not allow frames of the render to be sent."
    elif p.get("video") == "missing" or not video.exists():
        data["stills"] = "None: the video has not been rendered."
    else:
        stills = video_stills(video, review_scene_starts(p))
        data["stills"] = (f"{len(stills)} stills of the render follow, at evenly spaced times"
                          + (" (the render is outdated: " + "; ".join((p.get("video_changes") or [])[:4]) + ")"
                             if p.get("video") == "outdated" else ""))
    images = [(f"Still {k + 1} of {len(stills)}: {assist_clock(int(s['at']))}"
               + (f", scene {s['scene']}" if s["scene"] else ""), s["jpeg"]) for k, s in enumerate(stills)]
    return ToolImages(data, images) if images else data



# ----------------------------------------------------------------------------
# Looking at visuals (FR-A49): what a scene shows now, and how search results look, for Claude's own judgement.
# Free: a scene's pictures are sent as small copies made here (a clip as three frames in one strip); a search
# result's picture is sent as its link, which the API fetches, so nothing is uploaded for it.
# ----------------------------------------------------------------------------
ASSIST_LOOK_SIDE = 320    # the longest side of a scene's picture as Claude is sent it
ASSIST_LOOK_FRAME = 200   # the width of each of a clip's three frames
ASSIST_LOOK_MAX = 6       # search results looked at in one call
ASSIST_LOOK_QUALITY = 60  # JPEG quality of the copies (about 10 to 20 KB each: the upload is small)
_assist_seen: dict[str, dict] = {}   # search results Claude was given (id -> the row and its video), newest last
_assist_seen_lock = threading.Lock()


def remember_seen(name: str, rows: list[dict]) -> None:
    with _assist_seen_lock:
        for r in rows:
            if r.get("id"):
                _assist_seen.pop(r["id"], None)
                _assist_seen[r["id"]] = dict(r, video=name)
        for old in list(_assist_seen)[:max(0, len(_assist_seen) - 5000)]:
            del _assist_seen[old]


def local_file(url) -> Path | None:
    """The file behind one of the app's /files/<video>/... links (None for any other link, or one outside it)."""
    from urllib.parse import unquote
    m = re.match(r"^/files/([a-z0-9][a-z0-9-]{0,80})/([^?#]+)", str(url or ""))
    if not m:
        return None
    root = (config.PROJECTS_DIR / m[1]).resolve()
    path = (root / unquote(m[2])).resolve()
    return path if path.is_relative_to(root) and path.is_file() else None


def small_jpeg(path: Path, side: int = ASSIST_LOOK_SIDE) -> bytes:
    """A small copy of a picture for Claude: at most `side` pixels a side, JPEG, transparency on white."""
    from PIL import Image
    with Image.open(path) as src:
        im = src.convert("RGBA")
    flat = Image.new("RGB", im.size, "white")
    flat.paste(im, mask=im.getchannel("A"))
    flat.thumbnail((side, side))
    buf = io.BytesIO()
    flat.save(buf, "JPEG", quality=ASSIST_LOOK_QUALITY)
    return buf.getvalue()


def clip_strip(path: Path, start: float, end: float) -> tuple[bytes, list[float]] | None:
    """Three frames of the part of a clip that is used (near its start, its middle and near its end) side by side
    in one small picture, and their times in the clip."""
    from PIL import Image
    times = [round(start + (end - start) * f, 2) for f in (0.08, 0.5, 0.92)]
    frames, kept = [], []
    for at in times:
        r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{at}", "-i", str(path), "-frames:v", "1",
                            "-vf", f"scale={ASSIST_LOOK_FRAME}:-2", "-f", "image2pipe", "-vcodec", "png", "-"],
                           capture_output=True, timeout=120)
        if r.returncode == 0 and r.stdout:
            frames.append(Image.open(io.BytesIO(r.stdout)).convert("RGB"))
            kept.append(at)
    if not frames:
        return None
    strip = Image.new("RGB", (sum(f.width for f in frames) + 6 * (len(frames) - 1), max(f.height for f in frames)),
                      "white")
    x = 0
    for f in frames:
        strip.paste(f, (x, 0))
        x += f.width + 6
    buf = io.BytesIO()
    strip.save(buf, "JPEG", quality=ASSIST_LOOK_QUALITY)
    return buf.getvalue(), kept


def look_scene(host, name: str, scene) -> ToolImages | dict:
    """What a scene shows now: each visual on screen, in order, with its picture (a clip's three frames)."""
    p = host.call("GET", f"/api/projects/{name}")
    scenes = (p.get("script") or {}).get("scenes") or []
    i = assist_scene(scenes, scene)
    info = (p.get("scene_info") or [{}] * len(scenes))[i] or {}
    plan = info.get("shot_plan") or []
    lengths = (p.get("short") or {}).get("scene_seconds") or []
    seconds = round(float(lengths[i]), 1) if i < len(lengths) else round(sum(s["seconds"] for s in plan), 1)
    data = {"scene": i + 1, "seconds": seconds, "narration": str(scenes[i].get("narration") or "")[:400]}
    asset = info.get("asset")
    if not asset:
        return dict(data, visuals=[], note="The scene has no visual yet.")
    stored = [(1, asset)] + [(k + 2, s) for k, s in enumerate(asset.get("shots") or []) if s and s.get("url")]
    shown = stored[:max(1, int(info.get("shots_wanted") or 1))]
    rows, images = [], []
    for (shot, v), on in zip(shown, plan + [{}] * len(shown)):
        row = {"shot": shot, "kind": v.get("kind"), "source": v.get("source"), "provider": v.get("provider"),
               "credit": str(v.get("credit") or "")[:80], "on_screen": on.get("seconds")}
        what = f"Scene {i + 1}, shot {shot} ({'its main visual' if shot == 1 else 'an extra shot'}): " \
               f"{'a clip' if v.get('kind') == 'video' else 'a picture'}" + \
               (f" from {v['provider']}" if v.get("provider") else "") + \
               (f", on screen {on['seconds']:g} s of {seconds:g} s" if on.get("seconds") is not None else "")
        path = local_file(v.get("url"))
        try:
            if v.get("kind") == "video" and path:
                length = float(v.get("length") or 0) or common.media_duration(path)
                start = float(v.get("start") or 0)
                end = float(v.get("end") or length) if v.get("end") is not None else length
                row.update(clip_seconds=round(end - start, 1), loops=bool(on.get("loops")))
                made = clip_strip(path, start, end)
                if made:
                    images.append((f"{what}. The clip lasts {end - start:.1f} s"
                                   + (" and plays again to fill its time" if on.get("loops") else "")
                                   + "; frames at " + ", ".join(f"{t:g} s" for t in made[1]) + " of the file", made[0]))
            elif path:
                images.append((what, small_jpeg(path)))
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as e:
            row["error"] = f"could not be read: {e}"[:160]
        rows.append(row)
    data["visuals"] = rows
    if len(stored) > len(shown):
        data["not_shown"] = [shot for shot, _ in stored[len(shown):]]   # (kept, but the scene shows fewer visuals)
    return ToolImages(data, images) if images else data


def look_results(name: str, scene, ids: list) -> ToolImages | dict:
    """How search results look: each one's picture (a clip's poster), by its link when it is on the web, else as a
    small copy of the video's own file."""
    if not isinstance(ids, list) or not all(isinstance(c, str) for c in ids):
        raise AssistantError("candidates is a list of ids from a search_visuals result")
    rows, images = [], []
    for cid in list(dict.fromkeys(ids))[:ASSIST_LOOK_MAX]:
        with _assist_seen_lock:
            seen = _assist_seen.get(cid)
        if not seen or seen.get("video") != name:
            rows.append({"id": cid, "error": "not in a search result for this video: call search_visuals again"})
            continue
        thumb = str(seen.get("thumb") or "")
        what = f"{cid}: {'a clip (its first frame)' if seen.get('kind') == 'video' else 'a picture'}" + \
               (f" from {seen['provider']}" if seen.get("provider") else "") + \
               (f", {seen['seconds']:g} s" if seen.get("seconds") else "") + \
               (f", “{seen['title']}”" if seen.get("title") else "")
        path = local_file(thumb)
        if thumb.startswith("https://"):
            images.append((what, {"url": thumb}))
        elif path:
            try:
                images.append((what, small_jpeg(path)))
            except OSError as e:
                rows.append({"id": cid, "error": f"its picture could not be read: {e}"[:160]})
                continue
        else:
            rows.append({"id": cid, "error": "it has no picture to look at"})
            continue
        rows.append({"id": cid, "looked": True})
    if len(ids) > ASSIST_LOOK_MAX:
        rows.append({"note": f"Only the first {ASSIST_LOOK_MAX} are shown: ask for the others in another call."})
    data = {"scene": scene, "results": rows}
    return ToolImages(data, images) if images else data


@assist_tool("look_at_visuals", "See pictures for your own judgement; free, and nothing changes. With candidates []: "
             "what the scene shows now, each visual on screen in order (a clip as three frames from its start, middle "
             "and end) with how long it is on screen and whether a clip plays again to fill its time. With ids from a "
             f"search_visuals result: how those results look (up to {ASSIST_LOOK_MAX}), to choose by what they show "
             "rather than their titles.",
             {"project": PROJECT_PROP, "scene": {"type": "integer", "description": "The scene's number, from 1"},
              "candidates": {"type": "array", "items": {"type": "string"},
                             "description": "ids from a search_visuals result, or [] for the scene's own visuals"}},
             says=lambda a: "Looking at the search results" if a.get("candidates")
             else f"Looking at scene {a.get('scene')}'s visuals")
def tool_look_at_visuals(host, slug, project, scene, candidates):
    name = tool_project(host, slug, project)
    if not config.ASSISTANT_LOOK:
        raise AssistantError("Settings → Assistant does not allow pictures to be sent to Claude (ASSISTANT_LOOK): "
                             "judge from the brief, and say that you have not seen it.")
    return look_results(name, scene, candidates) if candidates else look_scene(host, name, scene)


ASSIST_LOOK_EDIT = 400      # the longer side of a frame of the edit as Claude is sent it (TASK-096)
ASSIST_LOOK_FRAMES = 6      # frames of the edit in one look
ASSIST_LOOK_ASSETS = 4      # media in one look
ASSIST_LOOK_POSE = 160      # the width of a drawn character in one pose


def frame_note(doc: dict, n: int) -> str:
    """What frame n of the edit holds, in words: its background, characters (with the pose they are in), title and
    caption, as the look's caption."""
    from . import compose
    scene = compose.scene_at(doc, n, True)
    name = lambda c: c.get("name") or c.get("text") or (doc["assets"].get(c.get("asset") or "") or {}).get("name") or c["id"]
    parts = []
    if scene["bg"]:
        parts.append("background " + ", ".join(f"“{name(c)}”" for c, _ in scene["bg"]))
    if scene["char"]:
        who = []
        for c in scene["char"]:
            keys = [k for k in c.get("poses") or [] if k["f"] <= n - c["start"]]
            who.append(name(c) + (f" ({keys[-1]['pose']})" if keys else ""))
        parts.append("characters " + ", ".join(who))
    if scene["title"]:
        parts.append("title " + ", ".join(f"“{c.get('text') or ''}”" for c in scene["title"]))
    if scene["cap"]:
        parts.append(f"caption “{scene['cap'].get('text') or ''}”")
    return "; ".join(parts) or "nothing but black"


def look_edit(host, name: str, seconds, assets) -> ToolImages | dict:
    """Frames of the edit at the times asked (as the export draws them, captions included, small) and media
    of the edit: a picture on white, a drawn character in each of its poses side by side, a clip as three frames."""
    from PIL import Image
    from . import compose, editor
    ed = host.call("GET", f"/api/projects/{name}/editor")
    doc = ed.get("doc")
    if not doc:
        raise AssistantError(f"{name} has no edit yet: the Editor tab starts one")
    seconds, assets = list(seconds or []), list(assets or [])
    if not seconds and not assets:
        raise AssistantError("Give seconds (times on the timeline) or assets (ids from editor_summary) to look at")
    if len(seconds) > ASSIST_LOOK_FRAMES or len(assets) > ASSIST_LOOK_ASSETS:
        raise AssistantError(f"One look takes up to {ASSIST_LOOK_FRAMES} times and {ASSIST_LOOK_ASSETS} assets")
    project, fps = config.PROJECTS_DIR / name, config.FPS
    frames = int(ed.get("frames") or 0)
    W, H = (ed.get("size") or [1920, 1080])[:2]
    k = ASSIST_LOOK_EDIT / max(W, H)
    size = (max(2, round(W * k / 2) * 2), max(2, round(H * k / 2) * 2))
    data, images = {"frames": [], "assets": []}, []

    def jpeg(img) -> bytes:
        buf = io.BytesIO()
        img.convert("RGB").save(buf, "JPEG", quality=ASSIST_LOOK_QUALITY)
        return buf.getvalue()

    sources = compose.Sources(project, doc)
    try:
        for s in seconds:
            if isinstance(s, bool) or not isinstance(s, (int, float)) or s < 0:
                raise AssistantError("seconds are times on the timeline, from 0")
            n = min(round(float(s) * fps), max(frames - 1, 0))
            row = {"seconds": assist_seconds(n), "shows": frame_note(doc, n)}
            try:
                images.append((f"The edit at {assist_seconds(n):g} s ({W} x {H}, drawn as the export draws it): "
                               f"{row['shows']}", jpeg(Image.fromarray(compose.render_frame(doc, n, size, True, sources)))))
            except (OSError, RuntimeError, ValueError, KeyError) as e:
                row["error"] = f"could not be drawn: {e}"[:160]
            data["frames"].append(row)
    finally:
        sources.close()
    for aid in assets:
        a = doc["assets"].get(str(aid))
        if not a:
            data["assets"].append({"id": aid, "error": "not in this edit (editor_summary lists its media)"})
            continue
        row, called = {"id": aid, "kind": a.get("kind"), "name": a.get("name")}, a.get("name") or aid
        try:
            if a["kind"] == "rig":
                poses = [editor.REST_POSE, *sorted(a.get("poses") or {})][:8]
                w = ASSIST_LOOK_POSE
                h = max(2, round(w * float(a["height"]) / float(a["width"])))
                strip = Image.new("RGB", (len(poses) * (w + 6) - 6, h), "white")
                for i, pose in enumerate(poses):
                    clip = {"id": "look", "track": "char", "asset": aid, "start": 0, "len": 1, "x": 50.0, "y": 50.0,
                            "scale": 92 / compose.CHAR_WIDTH, "rot": 0.0, "op": 100.0,
                            "poses": [{"f": 0, "pose": pose}]}
                    cell = Image.new("RGBA", (w, h), (255, 255, 255, 255))
                    one = dict(doc, clips=[clip])
                    compose.draw_clip(cell, one, clip, 0, compose.Sources(project, one), w, h)
                    strip.paste(cell.convert("RGB"), (i * (w + 6), 0))
                row["poses"] = poses
                images.append((f"{called}, a drawn character with {len(a.get('parts') or [])} parts, in its poses from "
                               "left to right: " + ", ".join(poses), jpeg(strip)))
            elif a["kind"] == "image":
                images.append((f"{called}, a picture of the media ({a.get('width')} x {a.get('height')})",
                               small_jpeg(project / a["file"])))
            elif a["kind"] == "video":
                made = clip_strip(project / a["file"], 0, float(a.get("frames") or fps) / fps)
                if made:
                    images.append((f"{called}, a clip of the media; frames at " + ", ".join(f"{t:g} s" for t in made[1]),
                                   made[0]))
            else:
                row["error"] = "a sound: nothing to see"
        except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as e:
            row["error"] = f"could not be drawn: {e}"[:160]
        data["assets"].append(row)
    return ToolImages(data, images) if images else data


@assist_tool("look_at_edit", "See the edit in the Editor for your own judgement; free, and nothing changes: frames "
             f"at the times you give (up to {ASSIST_LOOK_FRAMES}, drawn as the export draws them, captions included, "
             "each with what it holds), and media of the edit (up to "
             f"{ASSIST_LOOK_ASSETS}: a drawn character in each of its poses, a picture, a clip as three frames). Look "
             "after drawing a character, laying out a storyboard or moving characters, instead of asking the creator "
             "to check what you can see.",
             {"project": PROJECT_PROP,
              "seconds": {"type": "array", "items": {"type": "number"},
                          "description": "Times on the timeline, in seconds (a moment of each place or beat), or []"},
              "assets": {"type": "array", "items": {"type": "string"},
                         "description": "Asset ids from editor_summary (a character, a picture), or []"}},
             says=lambda a: "Looking at " + ("the characters" if a.get("assets") and not a.get("seconds") else "the edit"))
def tool_look_at_edit(host, slug, project, seconds=None, assets=None):
    name = tool_project(host, slug, project)
    if not config.ASSISTANT_LOOK:
        raise AssistantError("Settings → Assistant does not allow pictures to be sent to Claude (ASSISTANT_LOOK): "
                             "say what you could not check, and ask the creator to look at the preview.")
    return look_edit(host, name, seconds, assets)


# ----------------------------------------------------------------------------
# Tools: editing (TASK-068). Free and undoable: a script edit is saved the way the Script tab's Save saves it
# (PUT .../script), an Editor edit the way the Editor saves (PUT .../editor with its revision); each keeps what its
# Undo needs in the project's assistant/undo/ and writes a line to the activity log.
# ----------------------------------------------------------------------------
ASSIST_CHANGE_ID = re.compile(r"^c[0-9a-f]{12}$")
ASSIST_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,80}$")
ASSIST_SOURCES = ["nasa", "stock_video", "stock_photo", "cartoon", "archive", "ai"]


def edit_guard(name: str, editor: bool) -> None:
    """FR-A21: no edit while the creator's page holds unsaved edits of this video (their work comes first)."""
    c = (_assist_turn.get() or {}).get("context")
    if not isinstance(c, dict) or c.get("slug") != name:
        return
    if editor and c.get("editor_dirty"):
        raise AssistantError("The Editor has unsaved changes of this video: ask the creator to let them save (a moment "
                             "after the last change) or undo them, then try again.")
    if not editor and c.get("dirty"):
        raise AssistantError("The Script tab has unsaved edits of this video: ask the creator to save or discard them "
                             "first, then try again.")


def change_path(name: str, cid: str) -> Path:
    if not ASSIST_SLUG.fullmatch(str(name or "")) or not ASSIST_CHANGE_ID.fullmatch(str(cid or "")):
        raise AssistantError(f"There is no change {cid!r} of {name!r}")
    return config.PROJECTS_DIR / name / "assistant" / "undo" / f"{cid}.json"


def assist_activity(name: str, text: str) -> None:
    """A line in the video's activity log, like a job's: "=== 2026-12-04 15:02 Assistant: scene 3's narration changed"."""
    with open(config.PROJECTS_DIR / name / "activity.log", "a", encoding="utf-8") as f:
        f.write(f"=== {datetime.now():%Y-%m-%d %H:%M} Assistant: {text}\n")


def record_change(name: str, kind: str, what: str, **undo) -> str:
    """Keep what Undo needs (assistant/undo/<change>.json) and log the change; its id."""
    cid = "c" + uuid.uuid4().hex[:12]
    turn = _assist_turn.get() or {}
    path = change_path(name, cid)
    path.parent.mkdir(parents=True, exist_ok=True)
    common.save_json(path, {"id": cid, "project": name, "kind": kind, "what": what,
                            "at": datetime.now().isoformat(timespec="seconds"), "thread": turn.get("tid"),
                            "thread_project": turn.get("slug"), "undone": False, **undo})
    assist_activity(name, what)
    return cid


def assist_scene(scenes: list, scene, label: str = "scene") -> int:
    """A scene's index from the number the creator sees (from 1)."""
    if isinstance(scene, bool) or not isinstance(scene, int) or not 1 <= scene <= len(scenes):
        raise AssistantError(f"There is no {label} {scene}: the script has scenes 1 to {len(scenes)}")
    return scene - 1


def assist_words(text) -> str:
    return " ".join(str(text or "").split())


def script_change(host, slug: str | None, project: str, edit) -> dict:
    """Change a video's script as the Script tab's Save does (PUT .../script: clean_script, remap_scenes and the
    review; refused while one of its jobs runs). `edit(script, origin)` changes a copy of the script and the scene
    order in step (origin[j] = the old index of new scene j, None for a new one) and says what it did. Undo keeps the
    script before, the order, the visuals' records, the fact-check, and where removed scenes' files went."""
    name = tool_project(host, slug, project)
    edit_guard(name, editor=False)
    state = host.call("GET", f"/api/projects/{name}")
    script = state.get("script")
    if not script:
        raise AssistantError(f"{state['title']} has no script yet")
    new = json.loads(json.dumps(script))
    origin: list = list(range(len(script["scenes"])))
    what = edit(new, origin)
    p = config.PROJECTS_DIR / name
    check = p / "factcheck.json"
    before = {"script": script, "manifest": common.load_manifest(p),
              "factcheck": common.load_json(check) if check.exists() else None}
    saved = host.call("PUT", f"/api/projects/{name}/script", {"script": new, "origin": origin})
    removed = [k for k in range(len(script["scenes"])) if k not in origin]
    trash = None
    if removed and (p / ".trash").is_dir():   # (remap_scenes moved their files to .trash/<time>/scene_XX)
        for d in sorted((p / ".trash").iterdir(), reverse=True):
            if any((d / f"scene_{k:02d}").exists() for k in removed):
                trash = d.name
                break
    cid = record_change(name, "script", what, before=before, origin=origin, after=saved.get("script"), trash=trash)
    out = {"change": cid, "done": what, "project_changed": name}
    reworded = {j for j, o in enumerate(origin) if o is None or assist_words(new["scenes"][j].get("narration"))
                != assist_words(script["scenes"][o].get("narration"))}
    to_voice = [k + 1 for k in saved.get("voice_todo") or [] if k in reworded]
    if to_voice:
        out["narration_to_voice"] = to_voice   # (voicing is paid: the creator starts it)
    return out


def undo_script(host, name: str, data: dict) -> None:
    state = host.call("GET", f"/api/projects/{name}")
    if state.get("script") != data.get("after"):
        raise AssistantError("The script has changed since that change, so undoing it would lose those edits: change "
                             "it back by hand, or ask for the change you want.")
    from . import voice
    origin, before = data["origin"], data["before"]
    old_n = len(before["script"]["scenes"])
    inverse = [origin.index(k) if k in origin else None for k in range(old_n)]
    host.call("PUT", f"/api/projects/{name}/script", {"script": before["script"], "origin": inverse})
    p = config.PROJECTS_DIR / name
    trash = p / ".trash" / data["trash"] if data.get("trash") else None
    if trash and trash.is_dir():   # the scenes the change removed get their narration and visuals back
        manifest = common.load_manifest(p)
        old_manifest = before.get("manifest") or []
        for k in range(old_n):
            d = trash / f"scene_{k:02d}"
            if inverse[k] is not None or not d.is_dir():
                continue
            (p / "assets").mkdir(exist_ok=True)
            for f in d.iterdir():
                if f.name.startswith("audio."):
                    f.replace(voice.audio_files(p, k)[f.suffix[1:]])
                elif f.name.startswith("asset."):
                    f.replace(p / "assets" / f"scene_{k:02d}{f.suffix}")
                elif f.name.startswith("shot"):
                    f.replace(p / "assets" / f"scene_{k:02d}_s{f.stem[4:]}{f.suffix}")
            while len(manifest) <= k:
                manifest.append(None)
            if k < len(old_manifest) and old_manifest[k]:
                manifest[k] = old_manifest[k]
        common.save_json(p / "assets.json", manifest)
    if before.get("factcheck") is not None:
        common.save_json(p / "factcheck.json", before["factcheck"])


def undo_editor(host, name: str, data: dict) -> None:
    ed = host.call("GET", f"/api/projects/{name}/editor")
    if not ed.get("doc") or ed["doc"].get("rev") != data.get("after_rev"):
        raise AssistantError("The edit has changed since that change, so undoing it would lose those changes: the "
                             "Editor's History (Restore) has the revision from before it.")
    host.call("PUT", f"/api/projects/{name}/editor", {"doc": data["before"], "rev": data["after_rev"], "keep": "assistant"})
    drop_scenes(host, name, data.get("scenes3d") or [])   # (a storyboard's 3D beats: their data is beside the document)


def drop_scenes(host, name: str, ids) -> None:
    """3D scenes that were only written taken out again (a layout undone, or one that was not saved)."""
    for sid in ids:
        try:
            host.call("POST", f"/api/projects/{name}/editor/scene3d", {"asset": sid, "remove": True})
        except AssistantError:   # (rendered since, or being rendered: its clip is the edit's, and it stays)
            pass


def undo_scene3d(host, name: str, data: dict) -> None:
    kept = scene3d.read_scene3d(config.PROJECTS_DIR / name, data["asset"])
    if not kept or kept["shot"] != data.get("after"):
        raise AssistantError("That 3D scene has changed since that change, so undoing it would lose those changes: "
                             "ask for the shot you want instead.")
    host.call("POST", f"/api/projects/{name}/editor/scene3d",
              {"asset": data["asset"], "shot": data["before"]} if data.get("before") else {"asset": data["asset"], "remove": True})


def undo_change(host, name: str, cid: str, context=None) -> dict:
    """Revert one of the Assistant's changes through the same save path (so it is checked and logged too). `context`
    is the page's, when the dock's Undo asks (a turn's own is already known)."""
    path = change_path(name, cid)
    if not path.exists():
        raise AssistantError(f"There is no change {cid} of {name}")
    data = common.load_json(path)
    if data.get("undone"):
        raise AssistantError(f"“{data['what']}” was already undone")
    token = _assist_turn.set(dict(_assist_turn.get() or {}, context=context)) if context is not None else None
    try:
        if data["kind"] != "scene3d":   # (a 3D shot's data is neither in the document nor in the script)
            edit_guard(name, editor=data["kind"] == "editor")
        {"editor": undo_editor, "scene3d": undo_scene3d}.get(data["kind"], undo_script)(host, name, data)
    finally:
        if token is not None:
            _assist_turn.reset(token)
    data["undone"] = datetime.now().isoformat(timespec="seconds")
    common.save_json(path, data)
    assist_activity(name, f"undid “{data['what']}”")
    return {"undone": cid, "done": f"undid “{data['what']}”", "kind": data["kind"],
            ("project_changed" if data["kind"] == "script" else "editor_changed"): name}


def mark_undone(slug: str | None, tid: str, cid: str, what: str | None = None) -> None:
    """The thread learns that a change was undone; when the creator pressed Undo on its card (`what` given), with a
    note Claude reads along with the next message."""
    t = thread_load(slug, tid)
    fields = {"undone": list(t.get("undone") or []) + [cid]}
    if what:
        fields["messages"] = t["messages"] + [{"role": "user", "content": [{"type": "text", "text":
                                               f"{ASSIST_NOTE}The creator pressed Undo on the change “{what}” ({cid}): "
                                               "it is reverted.</app-note>"}]}]
    thread_update(slug, tid, **fields)


SCENE_PROP = {"type": "integer", "description": "The scene's number, from 1"}


@assist_tool("set_narration", "Replace one scene's narration (its narration clip then needs re-voicing, which the "
             "creator starts). [pause] or [pause 0.8] in it is a stop for the voice of that many seconds, not a word. "
             "Undoable.",
             {"project": PROJECT_PROP, "scene": SCENE_PROP, "narration": {"type": "string", "description": "The new narration"}},
             kind="edit", says=lambda a: f"Changing scene {a['scene']}'s narration")
def tool_set_narration(host, slug, project, scene, narration):
    def edit(s, origin):
        i = assist_scene(s["scenes"], scene)
        if not assist_words(narration):
            raise AssistantError("The narration cannot be empty (delete_scene removes a scene)")
        if not common.without_pauses(assist_words(narration)).strip():   # (TASK-113)
            raise AssistantError("The narration holds only pauses: give the words to say with them (add_scene with "
                                 "seconds makes a silent pause)")
        s["scenes"][i]["narration"] = assist_words(narration)
        s["scenes"][i].pop("seconds", None)
        return f"scene {i + 1}'s narration changed"
    return script_change(host, slug, project, edit)


@assist_tool("apply_factcheck_fix", "Put the fact-checker's corrected wording into a scene (its first unresolved "
             "issue), as the Script tab's Apply fix does. Undoable.", {"project": PROJECT_PROP, "scene": SCENE_PROP},
             kind="edit", says=lambda a: f"Applying the fact-checker's fix to scene {a['scene']}")
def tool_apply_factcheck_fix(host, slug, project, scene):
    name = tool_project(host, slug, project)
    issues = (host.call("GET", f"/api/projects/{name}").get("factcheck") or {}).get("issues") or []

    def edit(s, origin):
        i = assist_scene(s["scenes"], scene)
        for issue in issues:
            fixed = assist_words(issue.get("fixed_narration"))
            if issue.get("scene") == i and fixed and fixed != assist_words(s["scenes"][i]["narration"]):
                s["scenes"][i]["narration"] = fixed
                return f"scene {i + 1}: the fact-checker's fix applied"
        raise AssistantError(f"Scene {i + 1} has no unresolved fact-check issue with a corrected wording")
    return script_change(host, slug, name, edit)


@assist_tool("set_visual", "Set what a scene's visual is searched for: its source and search words (the visual it "
             "has stays until another is fetched or picked). Undoable.",
             {"project": PROJECT_PROP, "scene": SCENE_PROP, "source": {"type": "string", "enum": ASSIST_SOURCES},
              "query": {"type": "string", "description": "The search words (for ai: what the picture shows)"}},
             kind="edit", says=lambda a: f"Setting scene {a['scene']}'s visual search")
def tool_set_visual(host, slug, project, scene, source, query):
    def edit(s, origin):
        i = assist_scene(s["scenes"], scene)
        s["scenes"][i]["visual"] = dict(s["scenes"][i].get("visual") or {}, source=source, query=assist_words(query))
        return f"scene {i + 1}'s visual search set to {source} “{assist_words(query)}”"
    return script_change(host, slug, project, edit)


ASSIST_CALLOUT_CHARS = 32   # (writer.clean_callout keeps this many; the Script tab's field takes as many)
ASSIST_CHART_LIMITS = {"title": 60, "unit": 12, "label": 24, "bars": (2, 8)}   # (as chart.clean_chart keeps them)


def callout_word(word: str) -> str:
    """A word as render.callout_timing compares it: lower case, letters and digits only."""
    return re.sub(r"[^\w]", "", str(word or "").lower())


@assist_tool("set_on_screen_text", "A scene's on-screen text: a short fact that pops up over its picture for about 3 s "
             "from its anchor word (at most 32 characters, e.g. “4 cm a year”, “Tilt: 23.4°”). The anchor is one word "
             "of the scene's narration, or empty to show it a quarter of the way in. Empty text removes it. Free and "
             "undoable; the render shows it next time.",
             {"project": PROJECT_PROP, "scene": SCENE_PROP,
              "text": {"type": "string", "description": "At most 32 characters; empty removes the scene's on-screen text"},
              "anchor": {"type": "string", "description": "One word of the narration at which it appears, or empty"}},
             kind="edit", says=lambda a: f"Setting scene {a['scene']}'s on-screen text")
def tool_set_on_screen_text(host, slug, project, scene, text, anchor):
    text, anchor = assist_words(text), assist_words(anchor)
    if len(text) > ASSIST_CALLOUT_CHARS:
        raise AssistantError(f"On-screen text is at most {ASSIST_CALLOUT_CHARS} characters, and “{text}” has "
                             f"{len(text)}: shorten it")
    if len(anchor.split()) > 1:
        raise AssistantError(f"The anchor is one word of the narration, not “{anchor}”")

    def edit(s, origin):
        i = assist_scene(s["scenes"], scene)
        old = (s["scenes"][i].get("callout") or {}).get("text") or ""
        if not text:
            if not old:
                raise AssistantError(f"Scene {i + 1} has no on-screen text to remove")
            s["scenes"][i].pop("callout", None)
            return f"scene {i + 1}'s on-screen text “{old}” removed"
        words = [callout_word(w) for w in str(s["scenes"][i].get("narration") or "").split()]
        if anchor and not any(callout_word(anchor) and callout_word(anchor) in w for w in words):
            raise AssistantError(f"“{anchor}” is not a word of scene {i + 1}'s narration: give one of its words, or "
                                 "leave the anchor empty")
        s["scenes"][i]["callout"] = {"text": text, "anchor": anchor}
        return (f"scene {i + 1}'s on-screen text set to “{text}”" + (f", from the word “{anchor}”" if anchor else "")
                + (f" (it was “{old}”)" if old and old != text else ""))
    out = script_change(host, slug, project, edit)
    if not config.CALLOUTS:
        out["note"] = ("On-screen text is switched off in Settings → Video (CALLOUTS), so the video will not show it "
                       "until the creator switches it on")
    return out


def assist_chart_shot(asset: dict | None) -> int:
    """Which of a scene's visuals is its chart: 1 for the main visual, 2 or more for an extra shot, 0 for none."""
    slots = [asset or {}] + [s or {} for s in (asset or {}).get("shots") or []]
    return next((k for k, s in enumerate(slots, 1) if s.get("source") == "chart"), 0)


def assist_chart_values(title, unit, bars, kind, look, build, seconds) -> tuple:
    """A chart as a tool was given it (set_chart, editor_chart), checked: its title, unit, values, kind, look
    and build. No values at all is let through (set_chart then removes the scene's chart); the rest is
    checked for a chart that has values."""
    title, unit, lim = assist_words(title), assist_words(unit), ASSIST_CHART_LIMITS
    kind, look, build = (str(x or "").strip() for x in (kind, look, build))
    items = []
    for k, bar in enumerate(bars or [], 1):
        label, value = assist_words((bar or {}).get("label")), (bar or {}).get("value")
        if not label or len(label) > lim["label"]:
            raise AssistantError(f"Bar {k} needs a label of 1 to {lim['label']} characters" + (f", not “{label}”" if label else ""))
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise AssistantError(f"Bar {k} (“{label}”) needs a number of 0 or more")
        items.append({"label": label, "value": value})
    if items:
        if not lim["bars"][0] <= len(items) <= lim["bars"][1]:
            raise AssistantError(f"A chart has {lim['bars'][0]} to {lim['bars'][1]} bars, not {len(items)}")
        if not title or len(title) > lim["title"]:
            raise AssistantError(f"A chart needs a title of 1 to {lim['title']} characters")
        if len(unit) > lim["unit"]:
            raise AssistantError(f"The unit is at most {lim['unit']} characters, not “{unit}”")
        if kind and kind not in chart.CHART_KINDS:
            raise AssistantError(f"A chart's kind is one of {', '.join(chart.CHART_KINDS)}, not “{kind}”")
        if kind in ("pie", "donut") and not sum(it["value"] for it in items) > 0:
            raise AssistantError("A pie or a ring needs parts that add up to more than 0")
        if look and look not in chart.CHART_THEMES:
            raise AssistantError(f"A chart's look is dark or light, not “{look}”")
        if build not in ("", "on", "off"):
            raise AssistantError(f"build is on, off or empty, not “{build}”")
        low, high = chart.CHART_BUILD
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or (
                seconds and not low <= seconds <= high):
            raise AssistantError(f"A chart builds up in {low:g} to {high:g} seconds (0 for the length in Settings)")
    return title, unit, items, kind, look, build


@assist_tool("set_chart", "A scene's chart, which the app draws from numbers, exactly and free: a title, the unit and "
             "2 to 8 values, each a label and a number stated in the narration or the fact-check, never invented. Its "
             "kind follows what the numbers are: bar to compare amounts (the usual choice), column for a few amounts "
             "with short labels, line for one quantity at points in order (years, steps), pie or donut only for the "
             "parts of one whole, never to compare amounts that are close. It can build up when it appears (bars and "
             "columns grow, a line is drawn, a pie fills, the numbers count up) or be a still picture, and can fill "
             "the frame or sit on a card over a colour or over the picture the scene shows now. This sets the whole "
             "chart: to change one thing, give the rest again as scene_details shows it. Then run_action use_chart "
             "(free) shows it: as the scene's visual, or with options.shot beside the scene's other visuals. Empty "
             "bars remove the chart. Undoable.",
             {"project": PROJECT_PROP, "scene": SCENE_PROP,
              "title": {"type": "string", "description": "At most 60 characters, e.g. “Days in each half of the year”"},
              "unit": {"type": "string", "description": "The values' unit, e.g. “days” or “°”, at most 12 characters; "
                                                       "empty when none"},
              "bars": {"type": "array", "description": "2 to 8 values in the order shown (each a bar, a column, a "
                                                        "point of the line or a part of the pie); empty removes the chart",
                       "items": {"type": "object", "additionalProperties": False, "required": ["label", "value"],
                                 "properties": {"label": {"type": "string", "description": "At most 24 characters"},
                                                "value": {"type": "number", "description": "0 or more"}}}},
              "kind": {"type": "string", "enum": ["", *chart.CHART_KINDS], "description": "Empty for bars"},
              "look": {"type": "string", "enum": ["", *chart.CHART_THEMES],
                       "description": "Empty for the look set in Settings"},
              "build": {"type": "string", "enum": ["", "on", "off"],
                        "description": "on: it builds up when it appears (a clip); off: a still picture; empty: as "
                                       "Settings say"},
              "seconds": {"type": "number", "description": "How long the build takes, 0.5 to 6; 0 for the length set "
                                                           "in Settings"},
              "background": {"type": "string",
                             "description": "What is behind the chart. Empty: nothing, it fills the frame. A colour "
                                            "as #rrggbb, or scene for the picture this scene shows now (softened and "
                                            "dimmed): the chart is then on a card. To keep a picture a chart already "
                                            "has, give its name as scene_details shows it (bg_….jpg)"}},
             kind="edit", says=lambda a: f"Setting scene {a['scene']}'s chart")
def tool_set_chart(host, slug, project, scene, title, unit, bars, kind="", look="", build="", seconds=0, background=""):
    title, unit, items, kind, look, build = assist_chart_values(title, unit, bars, kind, look, build, seconds)
    background = str(background or "").strip()
    if items and background and background != "scene" and not chart.CHART_COLOUR.fullmatch(background) and (
            not chart.CHART_PICTURE.fullmatch(background)):
        raise AssistantError("A chart's background is empty, a colour as #rrggbb, “scene” for the picture the "
                             "scene shows now, or the name of a picture kept for this video's charts (bg_….jpg)")
    name, at = tool_project(host, slug, project), []

    def edit(s, origin):
        i = assist_scene(s["scenes"], scene)
        at.append(i)
        old = (s["scenes"][i].get("chart") or {}).get("title")
        if not items:
            if not s["scenes"][i].get("chart"):
                raise AssistantError(f"Scene {i + 1} has no chart to remove")
            s["scenes"][i].pop("chart")
            return f"scene {i + 1}'s chart “{old}” removed"
        behind = background
        if background == "scene":   # what the scene shows now is kept for the chart (the Visuals tab's own way)
            behind = host.call("POST", f"/api/projects/{name}/chart/background", {"scene": i, "shot": 1})["background"]
        elif chart.CHART_PICTURE.fullmatch(background) and not chart.chart_picture_path(config.PROJECTS_DIR / name, background):
            raise AssistantError(f"This video keeps no picture {background} for its charts: give “scene”, a colour, "
                                 "or leave the background empty")
        made = chart.clean_chart({"title": title, "unit": unit, "items": items, "type": kind, "theme": look,
                                  "animate": {"on": True, "off": False}.get(build), "seconds": seconds or None,
                                  "background": behind})
        s["scenes"][i]["chart"] = made
        return (f"scene {i + 1}'s chart set to “{title}” ({chart.chart_words(made)})"
                + (f" in place of “{old}”" if old else ""))
    out = script_change(host, slug, project, edit)
    if items:
        manifest = common.load_manifest(config.PROJECTS_DIR / name)
        shown = assist_chart_shot(manifest[at[0]] if at[0] < len(manifest) else None)
        if shown:   # the scene's picture or clip of the chart is the one made before this change
            out["next"] = ("the scene still shows the chart as it was: run_action use_chart"
                           + (f" with options.shot {shown}" if shown > 1 else "") + " draws it again (free)")
        else:
            out["next"] = ("run_action use_chart for this scene draws it (free): as the scene's visual, or with "
                           "options.shot 2 or more beside the scene's other visuals")
    return out


@assist_tool("set_drawing", "Draw a scene's picture yourself, as flat shapes the app renders exactly (free beyond "
             "this answer): a diagram, a labelled explainer or a simple illustration, with a move when the scene "
             "shows something changing. The script keeps it; run_action use_drawing (free) then makes it the scene's "
             "visual. Empty shapes remove the scene's drawing. Undoable. " + drawing.PICTURE_HELP + " "
             + drawing.PICTURE_ADVICE,
             {"project": PROJECT_PROP, "scene": SCENE_PROP,
              "name": {"type": "string", "description": "A few words that name the drawing"},
              "width": {"type": "number", "description": "The drawing's width in its own units (1600 for 16:9)"},
              "height": {"type": "number", "description": "Its height (900 for 16:9)"},
              "background": {"type": "string", "description": "The colour behind the shapes (#rrggbb); empty for white"},
              "shapes": {"type": "array", "items": {"type": "object"},
                         "description": "The shapes from back to front; empty removes the drawing"},
              "seconds": {"type": "number", "description": "How long the move takes (1 to 12) when shapes have a to; "
                                                           "0 for the usual length"},
              "play": {"type": "string", "description": "back (there and back, again and again) or hold (once, then "
                                                        "it stays); empty for back"}},
             kind="edit", says=lambda a: f"Drawing scene {a['scene']}'s picture")
def tool_set_drawing(host, slug, project, scene, shapes, name="", width=0, height=0, background="", seconds=0, play=""):
    picture = None
    if shapes:
        try:
            picture = drawing.tidy_picture({"name": name, "width": width or None, "height": height or None,
                                            "background": background or None, "shapes": shapes,
                                            "seconds": seconds or None, "play": play or None, "by": "claude"})
        except ValueError as e:
            raise AssistantError(f"The drawing cannot be used: {e}") from None

    def edit(s, origin):
        i = assist_scene(s["scenes"], scene)
        old = s["scenes"][i].get("drawing")
        if picture is None:
            if not old:
                raise AssistantError(f"Scene {i + 1} has no drawing to remove")
            s["scenes"][i].pop("drawing")
            return f"scene {i + 1}'s drawing “{old.get('name') or 'Drawing'}” removed"
        s["scenes"][i]["drawing"] = picture
        moving = sum(1 for shape in picture["shapes"] if shape.get("to"))
        return (f"scene {i + 1}'s drawing set to “{picture['name'] or 'Drawing'}” ({len(picture['shapes'])} shapes"
                + (f", {moving} moving for {picture['seconds']:g} s" if moving else "") + ")"
                + (f" in place of “{old.get('name') or 'Drawing'}”" if old else ""))
    out = script_change(host, slug, project, edit)
    if picture is not None:
        out["next"] = ("run_action use_drawing for this scene renders it and makes it the scene's visual (free); then "
                       "look_at_visuals shows how it came out")
    return out


@assist_tool("set_shots", "How many different visuals a scene shows (0 = Automatic: as many as fill it). Undoable.",
             {"project": PROJECT_PROP, "scene": SCENE_PROP,
              "shots": {"type": "integer", "description": "1 to 4, or 0 for Automatic"}},
             kind="edit", says=lambda a: f"Setting how many visuals scene {a['scene']} shows")
def tool_set_shots(host, slug, project, scene, shots):
    def edit(s, origin):
        i = assist_scene(s["scenes"], scene)
        if shots:
            s["scenes"][i]["shots"] = shots
            return f"scene {i + 1} shows {shots} visual{'s' if shots != 1 else ''}"
        s["scenes"][i].pop("shots", None)
        return f"scene {i + 1}'s visuals set to Automatic"
    return script_change(host, slug, project, edit)


@assist_tool("set_transition", "How a scene appears after the one before it ('' = the default of Settings). Undoable.",
             {"project": PROJECT_PROP, "scene": SCENE_PROP,
              "transition": {"type": "string", "enum": [""] + list(config.TRANSITIONS)}},
             kind="edit", says=lambda a: f"Setting scene {a['scene']}'s transition")
def tool_set_transition(host, slug, project, scene, transition):
    def edit(s, origin):
        i = assist_scene(s["scenes"], scene)
        if transition:
            s["scenes"][i]["transition"] = transition
            return f"scene {i + 1}'s transition set to {config.TRANSITIONS.get(transition, transition)}"
        s["scenes"][i].pop("transition", None)
        return f"scene {i + 1}'s transition set to the default"
    return script_change(host, slug, project, edit)


@assist_tool("set_pause", "The quiet after a scene's narration, in seconds (0 to 3; -1 = the default of Settings). "
             "Undoable.", {"project": PROJECT_PROP, "scene": SCENE_PROP, "seconds": {"type": "number"}},
             kind="edit", says=lambda a: f"Setting the pause after scene {a['scene']}")
def tool_set_pause(host, slug, project, scene, seconds):
    def edit(s, origin):
        i = assist_scene(s["scenes"], scene)
        if float(seconds) < 0:
            s["scenes"][i].pop("pause", None)
            return f"the pause after scene {i + 1} set to the default"
        s["scenes"][i]["pause"] = float(seconds)
        return f"the pause after scene {i + 1} set to {float(seconds):g} s"
    return script_change(host, slug, project, edit)


@assist_tool("set_music_cue", "From this scene on, another music track (a name from the music library; 'none' = "
             "silence; '' = no cue, the music carries on). Undoable.",
             {"project": PROJECT_PROP, "scene": SCENE_PROP, "music": {"type": "string"}},
             kind="edit", says=lambda a: f"Setting the music from scene {a['scene']}")
def tool_set_music_cue(host, slug, project, scene, music):
    def edit(s, origin):
        i = assist_scene(s["scenes"], scene)
        cue = str(music or "").strip()
        if cue:
            s["scenes"][i]["music"] = cue
            return f"the music from scene {i + 1} set to {cue}"
        s["scenes"][i].pop("music", None)
        return f"the music cue at scene {i + 1} removed"
    return script_change(host, slug, project, edit)


@assist_tool("move_scene", "Move a scene to another place; its narration clip and visual move with it. Undoable.",
             {"project": PROJECT_PROP, "scene": SCENE_PROP, "to": {"type": "integer", "description": "Its new number, from 1"}},
             kind="edit", says=lambda a: f"Moving scene {a['scene']} to {a['to']}")
def tool_move_scene(host, slug, project, scene, to):
    def edit(s, origin):
        i, j = assist_scene(s["scenes"], scene), assist_scene(s["scenes"], to, "place")
        s["scenes"].insert(j, s["scenes"].pop(i))
        origin.insert(j, origin.pop(i))
        return f"scene {i + 1} moved to {j + 1}"
    return script_change(host, slug, project, edit)


@assist_tool("split_scene", "Split a scene in two: the first part keeps its visual, the second gets the same visual "
             "search; both parts' narration needs voicing afterwards. Undoable.",
             {"project": PROJECT_PROP, "scene": SCENE_PROP,
              "first": {"type": "string", "description": "The first part's narration"},
              "second": {"type": "string", "description": "The second part's narration"}},
             kind="edit", says=lambda a: f"Splitting scene {a['scene']}")
def tool_split_scene(host, slug, project, scene, first, second):
    def edit(s, origin):
        i = assist_scene(s["scenes"], scene)
        if not assist_words(first) or not assist_words(second):
            raise AssistantError("Both parts need narration")
        old = s["scenes"][i]
        s["scenes"][i] = dict(old, narration=assist_words(first))
        s["scenes"].insert(i + 1, {"narration": assist_words(second), "visual": {k: v for k, v in (old.get("visual") or {}).items()
                                                                          if k in ("source", "query")}})
        origin.insert(i + 1, None)
        return f"scene {i + 1} split in two"
    return script_change(host, slug, project, edit)


@assist_tool("join_scenes", "Join a scene and the one after it: the narrations together, the first one's visual (the "
             "second's narration clip and visual move to the project's .trash; Undo brings them back).",
             {"project": PROJECT_PROP, "scene": SCENE_PROP},
             kind="edit", says=lambda a: f"Joining scenes {a['scene']} and {a['scene'] + 1}")
def tool_join_scenes(host, slug, project, scene):
    def edit(s, origin):
        i = assist_scene(s["scenes"], scene)
        if i + 1 >= len(s["scenes"]):
            raise AssistantError(f"Scene {i + 1} is the last one: there is no scene after it to join")
        nxt = s["scenes"].pop(i + 1)
        origin.pop(i + 1)
        s["scenes"][i]["narration"] = assist_words(f"{s['scenes'][i]['narration']} {nxt['narration']}")
        s["scenes"][i].pop("seconds", None)
        return f"scenes {i + 1} and {i + 2} joined"
    return script_change(host, slug, project, edit)


@assist_tool("delete_scene", "Delete a scene (its narration clip and visual move to the project's .trash; Undo "
             "brings them back).", {"project": PROJECT_PROP, "scene": SCENE_PROP},
             kind="edit", says=lambda a: f"Deleting scene {a['scene']}")
def tool_delete_scene(host, slug, project, scene):
    def edit(s, origin):
        i = assist_scene(s["scenes"], scene)
        if len(s["scenes"]) == 1:
            raise AssistantError("It is the only scene: a script needs at least one")
        s["scenes"].pop(i)
        origin.pop(i)
        return f"scene {i + 1} deleted"
    return script_change(host, slug, project, edit)


@assist_tool("add_scene", "Add a scene after another (after 0 = at the start): narrated, or silent for some seconds "
             "(narration empty, seconds 1 to 15). Undoable.",
             {"project": PROJECT_PROP, "after": {"type": "integer", "description": "The scene it follows, 0 for the start"},
              "narration": {"type": "string", "description": "Its narration, or empty for a silent scene"},
              "source": {"type": "string", "enum": ASSIST_SOURCES},
              "query": {"type": "string", "description": "What its visual is searched for"},
              "seconds": {"type": "number", "description": "A silent scene's length; 0 for a narrated one"}},
             kind="edit", says=lambda a: f"Adding a scene after scene {a['after']}")
def tool_add_scene(host, slug, project, after, narration, source, query, seconds):
    def edit(s, origin):
        if isinstance(after, bool) or not isinstance(after, int) or not 0 <= after <= len(s["scenes"]):
            raise AssistantError(f"after must be 0 to {len(s['scenes'])}")
        scene = {"narration": assist_words(narration), "visual": {"source": source, "query": assist_words(query)}}
        if not scene["narration"]:
            scene["seconds"] = float(seconds or 0)
        s["scenes"].insert(after, scene)
        origin.insert(after, None)
        return f"a {'' if scene['narration'] else 'silent '}scene added as scene {after + 1}"
    return script_change(host, slug, project, edit)


@assist_tool("set_video_details", "The video's title, description, tags and thumbnail text (an empty value or list "
             "keeps what is there). Undoable.",
             {"project": PROJECT_PROP, "title": {"type": "string"}, "description": {"type": "string"},
              "tags": {"type": "array", "items": {"type": "string"}}, "thumbnail_text": {"type": "string"}},
             kind="edit", says="Changing the video's details")
def tool_set_video_details(host, slug, project, title, description, tags, thumbnail_text):
    def edit(s, origin):
        changed = []
        for key, value in (("title", title), ("description", description), ("thumbnail_text", thumbnail_text)):
            if str(value or "").strip():
                s[key] = str(value).strip()
                changed.append(key.replace("_", " "))
        if tags:
            s["tags"] = [str(t) for t in tags]
            changed.append("tags")
        if not changed:
            raise AssistantError("Nothing to change: every value was empty")
        return "the video's " + ", ".join(changed) + " changed"
    return script_change(host, slug, project, edit)


ASSIST_OPS = ("time", "pose", "preset", "effects", "text", "forward", "back", "add", "remove", "duck", "transition",
              "talk", "poses", "recast", "clear")
REMOVED_NAMED = 6      # removals named one by one in a change's note; more are counted by track (TASK-094)
DONE_SHOWN = 12        # steps a change's note names; the rest are counted
POSE_CHANGE = 0.4      # seconds a timed pose takes to ease into the next


def op_frames(op: dict, key: str, low: int = 0) -> int:
    value = op.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AssistantError(f"{op.get('op')}: {key} must be a number of seconds")
    frames = round(float(value) * config.FPS)
    if frames < low:
        raise AssistantError(f"{op.get('op')}: {key} must be at least {low / config.FPS:g} s")
    return frames


# ----------------------------------------------------------------------------
# Job tools (FR-A23 to FR-A27): one tool starts any of the app's jobs through the same route as its button. Paid work
# and publishing wait on a card for the creator's Confirm; a free action starts at once. Either way the turn waits
# for the job and hands Claude its outcome.
# ----------------------------------------------------------------------------
# action -> (what the card calls it, what Claude is told it takes)
ASSIST_ACTIONS = {
    "factcheck": ("Fact-check the script again", "Claude, with web searches"),
    "rewrite": ("Write a new script", "Claude; options.minutes (the length, default 6)"),
    "prepare": ("Prepare the whole video", "Claude's suggestions and the visuals plan, up to the AI budget"),
    "voiceover": ("Narrate the scenes that need it", "the video's voice (ElevenLabs, MiniMax through fal.ai, or Kokoro through fal.ai or on this computer)"),
    "revoice": ("Narrate scene {scene} again", "the video's voice; scene"),
    "visuals": ("Fetch the missing visuals", "stock, NASA, cartoon and archive searches; AI pictures for scenes set to ai"),
    "find_visual": ("Find another visual for scene {scene}", "scene"),
    "pick_visual": ("Use the picked visual for scene {scene}",
                    "scene; options.candidate (an id search_visuals returned), options.query, options.shot (1 to 4)"),
    "generate_visual": ("Generate AI visuals for scene {scene}",
                        "fal.ai; scene; options.prompt (what the camera sees, in full), options.describe (true: "
                        "Claude first writes the picture's description from the scene's narration, when the scene "
                        "has none, and it is used in place of options.prompt), options.kind (image or video), "
                        "options.count (1 to 4 "
                        "images, 1 to 3 clips of 5 s each), options.source (an AI image's id to animate into one "
                        "clip), options.shot (where the results go: the first in that shot, the next in the shots "
                        "after it; 1 = the scene's main visual, 2 or more = extra shots, which the scene is then set "
                        "to show; 0 = only kept in the AI visuals, to pick later)"),
    "animate_visual": ("Animate the picture of scene {scene}",
                       "fal.ai; scene; options.prompt (how it moves), options.shot, options.check (false: without "
                       "Claude's look at the picture first)"),
    "write_prompt": ("Write the image prompt for scene {scene}", "Claude; scene"),
    "use_chart": ("Use the chart for scene {scene}", "free; scene; options.shot (1 = the main visual, the default; "
                  "2 or more = an extra shot beside the scene's other visuals). A chart that builds up is drawn as "
                  "a clip, which takes about a quarter of a minute"),
    "use_drawing": ("Use the drawing for scene {scene}", "free; scene; options.shot (as use_chart's)"),
    "use_scene3d": ("Render the 3D shot for scene {scene}", "Blender on this computer renders the scene's 3D shot "
                    "(set_scene3d writes it) and makes its clip the scene's visual: free, but it takes time, and a "
                    "render longer than the creator's limit waits on a card that says how long; scene; options.shot "
                    "(as use_chart's)"),
    "extras": ("Suggest on-screen text and charts", "Claude"),
    "direction": ("Suggest transitions, picture motion and pauses", "Claude"),
    "render": ("Render the video", "fetches missing visuals first"),
    "build": ("Build the video", "narrates, fetches visuals and renders what is missing"),
    "thumbnail": ("Update the thumbnail", "free"),
    "preview": ("Preview the sound", "options.seconds (5 to 300)"),
    "chapters": ("Suggest chapters", "Claude"),
    "description": ("Write the description", "Claude; the description as YouTube shows one, written from the "
                    "narration: a first line that says what the video is about, what it covers, its points, the "
                    "creator's closing line and hashtags (Settings → Description). It takes the place of the "
                    "description the video has"),
    "short": ("Make the Short", "free"),
    "translate": ("Translate the captions", "Claude"),
    "dub": ("Make a dubbed version", "Claude; options.language (a code from Settings)"),
    "upload": ("Upload to YouTube", "publishing; options.privacy (private, unlisted or public), options.publish_at "
               "(ISO time with zone, or omitted), options.synthetic (AI disclosure). The file goes in pieces and the "
               "job says how far it is; an upload that broke off (its error says it goes on from there) is gone on "
               "with from where it stopped when the action is run again with the same options, and nothing is "
               "sent twice"),
    "upload_short": ("Upload the Short to YouTube", "publishing; options as upload"),
    "editor_export": ("Export the edit", "free, and its time grows with its size; options.layout (9:16 or 16:9), "
                      "options.size for a 16:9 export (1080p, 1440p or 4k; 1080p when the creator names none, 1440p "
                      "when they ask for hi-def without naming a size; an upright export is always 1080×1920), "
                      "options.captions, options.codec (h264, as always; h265 only when the creator asks for H.265 "
                      "or for a smaller file: about half the size for film and for 3D scenes in the soft look, a "
                      "little smaller for the toon look, no smaller for flat drawings and charts; YouTube and "
                      "Instagram take it, but fewer players and browsers show it, and the creator's own browser may "
                      "not play it in the Editor). At a larger size the app draws titles, captions, charts, drawings "
                      "and drawn characters at that size, and the result names what was scaled up instead "
                      "(scaled_up, scenes3d): tell the creator. A 3D scene is rendered at a larger size only when "
                      "the creator asks in the Editor's Export dialog; you cannot ask for that"),
    "editor_generate": ("Generate in the Editor", "fal.ai; options.kind (still, clip, animate, or character: one "
                        "character from its description, drawn alone and cut out of its background), options.style, "
                        "options.prompt, options.takes (1 to 3; a character's default is 1), options.source (the "
                        "picture to animate); a character's options.name, options.voice (as draw_character's) and "
                        "options.library (false: not kept in the library)"),
    "editor_remove_bg": ("Remove a picture's background", "fal.ai; options.source (an asset id), options.clip"),
    "editor_cut_sheet": ("Cut a character sheet", "fal.ai; options.source, options.boxes"),
    "editor_narrate": ("Narrate a text in the Editor", "the narrator's voice, or with options.speaker (a character's "
                       "asset id) that character's own; options.text, options.name, options.speaker"),
    "editor_align": ("Time the captions to a narration", "ElevenLabs; options.source (an audio asset), options.captions"),
    "editor_scene3d": ("Render a 3D scene", "Blender on this computer: free, but it takes time, and a render longer "
                       "than the creator's limit waits on a card that says how long; options.asset (the 3D scene's id, "
                       "from scene3d or editor_summary), options.quality (final, or draft: small and rough, in well "
                       "under a minute), options.place_at (seconds: where its clip goes on Background, or a layer's "
                       "on Characters, as long as the shot; a scene already on the timeline is rendered again in place, so leave it out), "
                       "options.source (blend: from the scene's own Blender file, for a scene whose editor_summary "
                       "says blender_file)"),
    "editor_model_ai": ("Make a 3D character from a picture", "fal.ai, and a few minutes; options.source (a still "
                        "picture's asset id, from editor_summary's pictures: the character alone, whole and facing "
                        "the viewer), options.name (the name its lines use). The outcome says its clips"),
    "editor_describe": ("Write the description of an export", "Claude; options.export (a finished export's id): the "
                        "description as YouTube shows one, written from what the export says and shows, and kept "
                        "with it for its Publish screen"),
    "editor_publish": ("Publish an export to YouTube", "publishing; options.export (its id), options.privacy, "
                       "options.publish_at, options.title, options.description, options.synthetic; or options.export "
                       "and options.resume (true) alone, to go on with an upload of that export that broke off (its "
                       "error says it goes on from there), with the details it was begun with"),
    "editor_instagram": ("Post an export to Instagram", "publishing; options.export, options.caption, "
                         "options.share_to_feed, options.ai (the AI label)"),
}
ASSIST_PUBLISH = ("upload", "upload_short", "editor_publish", "editor_instagram")
ASSIST_POLL = 1.0   # seconds between looks at a job the turn waits for
ASSIST_REREAD = 4000   # tokens written to the cache with none read from it: the thread was read again in full
ASSIST_JOB_LINES = 15


class CardNeeded(Exception):
    """A job tool's action waits for the creator: the turn pauses with this card."""

    def __init__(self, card: dict):
        super().__init__(card.get("title") or "a card")
        self.card = card


def blend_words(scene: dict) -> str:
    """What a 3D scene's own Blender file means for a render, as editor_summary says it ("" without one)."""
    file = scene.get("blend")
    if not file:
        return ""
    return ("the creator opened this shot in Blender" + (" and changed it there by hand" if file.get("changed") else "")
            + ("; it was last rendered from that file" if scene.get("from") == "blend" else "")
            + ("; the shot's data was changed after the file was written, so the file shows it as it was" if file.get("older") else "")
            + ". Render it with options.source blend to keep what the file holds; a render from its data leaves that out")


def assist_job_data(action: str, scene, options) -> dict:
    """The request the button would send: scene numbers from 1 become the route's indexes."""
    if action not in ASSIST_ACTIONS:
        raise AssistantError(f"There is no action {action!r}")
    if options is not None and not isinstance(options, dict):
        raise AssistantError("options must be an object")
    data = {k: v for k, v in (options or {}).items() if k not in ("action", "scene") and v is not None}
    data["action"] = action
    if action == "editor_generate" and data.get("kind") == "character":
        if not " ".join(str(data.get("name") or "").split()):
            raise AssistantError("A character needs options.name: the name its lines use in a script or storyboard")
        if data.get("voice"):   # (a bare MiniMax or Kokoro name too)
            data["voice"] = story_voice("options.voice", data["voice"])
    if "{scene}" in ASSIST_ACTIONS[action][0]:
        if isinstance(scene, bool) or not isinstance(scene, int) or scene < 1:
            raise AssistantError(f"{action} needs the scene's number (from 1)")
        data["scene"] = scene - 1
    return data


def assist_title(action: str, data: dict, place: dict | None = None) -> str:
    scene = int(data.get("scene", -1)) + 1
    if action == "editor_generate" and data.get("kind") == "character":
        return f"Make the character {' '.join(str(data.get('name') or '').split())[:40] or 'without a name'} with AI"
    if action == "editor_generate" and data.get("kind", "still") == "still" and (place or data.get("name")):
        called = " ".join(str(data.get("name") or "").split())[:60]   # (TASK-095)
        what = "the background" if place else "the picture"
        return f"Make {what} “{called}” with AI" if called else "Make a background with AI"
    if action == "editor_export":   # (a larger size is said in the title: its time is its price)
        from . import editor
        level = str(data.get("size") or "").strip().lower()
        level = "2160p" if level == "4k" else level
        try:   # (TASK-143: and a codec that is not H.264)
            codec = config.export_codec(data.get("codec"))
        except ValueError:
            codec = config.EXPORT_CODEC
        as_codec = "" if codec == config.EXPORT_CODEC else f" as {config.EXPORT_CODECS[codec][0]}"
        if level in editor.EXPORT_SIZES and level != editor.EXPORT_SIZE:
            return f"Export the edit at {editor.EXPORT_SIZES[level][0]}{as_codec}"
        if as_codec:
            return f"Export the edit{as_codec}"
    if action == "editor_model_ai" and " ".join(str(data.get("name") or "").split()):
        return f"Make the 3D character {' '.join(str(data['name']).split())[:40]} from a picture"
    if action == "generate_visual":
        count = made_count(data)
        what = "Animate an AI image into a clip" if data.get("source") else \
            (f"Generate {count} AI clips" if count > 1 else "Generate an AI clip") if data.get("kind") == "video" \
            else f"Generate {count} AI images" if count > 1 else "Generate an AI image"
        return f"{what} for scene {scene}"
    return ASSIST_ACTIONS[action][0].replace("{scene}", str(scene))


def made_count(data: dict) -> int:
    """How many visuals a generate_visual request makes (as the route counts them)."""
    count = data.get("count")
    from . import visuals
    if data.get("source") or isinstance(count, bool) or not isinstance(count, int):
        return 1
    return min(max(count, 1), visuals.AI_MAX_CLIPS if data.get("kind") == "video" else 4)


def placed_note(action: str, data: dict, placement: dict | None = None) -> str | None:
    """Where a visual the job makes ends up, and how long each is on screen in its scene, as the card says it."""
    shot = data.get("shot")
    shot = shot if isinstance(shot, int) and not isinstance(shot, bool) and shot >= 1 else 0
    scene = int(data.get("scene", -1)) + 1
    if action in ("use_chart", "use_drawing", "use_scene3d"):
        return f"Then shown as shot {shot} of scene {scene}, beside its main visual" if shot > 1 else None
    if action != "generate_visual":
        return None
    if not shot:
        return "Kept in the AI visuals: nothing in the video changes until one is picked"
    from . import visuals
    count, clip = made_count(data), data.get("kind") == "video" or bool(data.get("source"))
    last = min(shot + count - 1, visuals.MAX_SHOTS)
    shots = [f"scene {scene}'s main visual" if k == 1 else f"shot {k}" for k in range(shot, last + 1)]
    where = shots[0] if len(shots) == 1 else ", ".join(shots[:-1]) + " and " + shots[-1] + \
        ("" if shot == 1 else f" of scene {scene}")
    note = f"Then used as {where}" + ("" if shot == 1 or len(shots) > 1 else f" of scene {scene}, beside its main visual")
    if shot + count - 1 > visuals.MAX_SHOTS:
        note += f"; {shot + count - 1 - visuals.MAX_SHOTS} more kept in the AI visuals"
    return note + (". " + cover_note(scene, clip, placement) if placement and placement.get("shots") else "")


def cover_note(scene: int, clip: bool, placement: dict) -> str:
    """How the new visuals fill their scene (FR-A50): how long each is on screen, and a clip that would play again."""
    secs, new = placement["seconds"], placement["shots"]
    head, many = f"Scene {scene} lasts {secs:g} s", len(new) > 1
    if clip:
        most = max(s.get("plays") or 0 for s in new)
        if most >= 1.5:
            return (f"{head}: with what it has now, the 5-second clip{'s' if many else ''} would play about "
                    f"{round(most)} times to fill it; more shots would cover it without repeats")
        if most > 1.05:
            on = max(s["seconds"] for s in new)
            return (f"{head}: {'each new clip' if many else 'the new clip'} is on screen about {on:g} s, a little "
                    "longer than its 5 s, so it starts again briefly")
        short = min(s["seconds"] for s in new)
        if short < 4.9:   # (cut short: the scene has less time for it than it lasts)
            return f"{head}: {'each new clip' if many else 'the new clip'} is on screen about {short:g} s of its 5 s"
        return f"{head}: {'each new clip plays' if many else 'the new clip plays'} once" +             ("" if placement["visuals"] == len(new) else ", and the scene's other visuals fill the rest")
    each = sorted({s["seconds"] for s in new})
    long = f"{each[0]:g} s" if len(each) == 1 else f"{each[0]:g} to {each[-1]:g} s"
    return f"{head}: " + (f"each new picture is on screen {long}" if many else f"the new picture is on screen {long}")


def narrate_title(data: dict, estimate: dict) -> str:
    """A narration's card title: which line, and the voice it is read in ("Narrate “Beat 2 · Sunny” in Lively Girl
    (MiniMax)")."""
    words = str(data.get("text") or "").split()
    what = data.get("name") or " ".join(words[:6]) + ("…" if len(words) > 6 else "")
    label = (estimate.get("voice") or {}).get("label")
    return f"Narrate “{what}”" + (f" in {label}" if label else "")


def publish_facts(action: str, data: dict, state: dict) -> dict:
    """What the Upload panel (or the Editor's Publish dialog) shows before publishing: where, how visible, and the
    disclosure. The YouTube account itself is looked up by the dock when it shows the card, as the panel does."""
    if action == "editor_instagram":
        return {"service": "Instagram", "what": f"the export {data.get('export') or '?'} as a Reel",
                "feed": data.get("share_to_feed", True) is not False,
                "disclosure": bool(data.get("ai")), "note": "The AI label is set anyway when the export uses AI media."}
    if action == "editor_publish" and data.get("resume"):   # (TASK-144) an upload that broke off: nothing new is chosen
        return {"service": "YouTube", "what": f"the rest of the export {data.get('export') or '?'}, whose upload broke off",
                "resume": True, "note": "It goes on from where it stopped, with the title, the privacy and the "
                                        "disclosure the upload was begun with."}
    uses_ai = bool(state.get("uses_ai")) and action in ("upload", "upload_short")
    if uses_ai:
        data["synthetic"] = True   # (the server sets it too: AI visuals are always disclosed)
    privacy = str(data.get("privacy") or "private")
    if action == "editor_publish" and (privacy == "public" or data.get("publish_at")):
        data["confirm"] = True   # (the card's Confirm is the dialog's confirmation tick)
    return {"service": "YouTube", "privacy": privacy, "publish_at": data.get("publish_at"),
            "what": {"upload": "the video", "upload_short": "the Short"}.get(action, f"the export {data.get('export') or '?'}"),
            "channel": (state.get("channel") or {}).get("name"), "disclosure": bool(data.get("synthetic")),
            "locked": uses_ai, "note": "The disclosure is set anyway when the export uses AI media."
            if action == "editor_publish" else None}


def upload_told(host, name: str, action: str, data: dict, state: dict) -> str | None:
    """(TASK-144) What a YouTube upload's card says of its file: its size and about how long the upload takes at
    this computer's last upload speed, or how much is still to send of an upload that broke off. None where the
    app does not say (the file is not there, or the export is unknown: the job says so itself)."""
    try:
        if action == "editor_publish":
            facts = host.call("GET", f"/api/projects/{name}/editor/exports/{data.get('export') or '-'}").get("upload")
        else:
            facts = ((state.get("short") or {}) if action == "upload_short" else state).get("upload")
    except Exception:
        return None
    return (facts or {}).get("words")


def assist_wait(host, name: str, job: dict) -> dict:
    """Wait for a job the turn started (FR-A25): its outcome and the last lines of its log, for Claude."""
    turn = _assist_turn.get() or {}
    waiting, stopped = turn.get("waiting") or (lambda w: None), turn.get("stopped") or (lambda: False)
    waiting({"id": job["id"], "label": job["label"], "project": name})
    common.log(f"Waiting for: {job['label']}")
    since, stage, lines, j = 0, None, [], job
    try:
        while True:
            j = host.call("GET", f"/api/jobs/{job['id']}?since={since}")
            got = j.get("lines") or []
            since += len(got)
            lines = (lines + got)[-ASSIST_JOB_LINES:]
            if j.get("stage") and j["stage"].get("name") != stage:   # (a render's frames are one step, said once)
                stage = j["stage"].get("name")
                common.log(f"Waiting for: {job['label']} · {stage}")
            if j.get("status") in ("done", "failed", "stopped"):
                break
            if stopped():
                return {"job": job["id"], "label": job["label"], "status": "running", "project_changed": name,
                        "note": "The creator pressed Stop while you waited: the job goes on (job_status follows it)."}
            time.sleep(ASSIST_POLL)
    finally:
        waiting(None)
    out = {"job": job["id"], "label": job["label"], "status": j["status"], "project_changed": name,
           "log": [re.sub(r"^\[\d\d:\d\d:\d\d\] ", "", line) for line in lines]}
    if j.get("error"):
        out["error"] = j["error"]
    if j["status"] == "stopped":
        out["note"] = ("The creator stopped this render: the frames it finished are kept, and rendering it again goes "
                       "on from them. Do not start it again unless they ask.")
    return out


def job_outcome(host, name: str, action: str, job: dict, place: dict | None) -> dict:
    """A started job waited for, and its result put where it was to go."""
    out = assist_wait(host, name, job)
    if out["status"] == "done" and action == "editor_scene3d":
        out["editor_changed"] = name   # (the render put its clip in the edit)
    if out["status"] == "done" and action == "editor_model_ai":   # (which character joined the edit, and what it can do)
        shown = host.call("GET", f"/api/projects/{name}/editor")
        aid = next((k for k, a in shown["doc"]["assets"].items()
                    if ((a.get("prov") or {}).get("ai") or {}).get("job") == out["job"]), None)
        made = (shown.get("models") or {}).get(aid)
        if made:
            out.update(editor_changed=name, asset=aid, speaks=made["speaks"],
                       clips=[c["name"] for c in made["clips"]] or "none: it stands, and slides when it moves",
                       holds_in=made["hands"] or "nothing: no hands were found in it",
                       next="Cast it in scene3d or a storyboard's 3D beat by its asset id (model).")
    if out["status"] == "done" and place:
        out.update(place_result(host, name, out["job"], place))
    return out


@assist_tool("run_action", "Start one of the app's jobs for a video, as its button does (the same checks; a video "
             "runs one job at a time). Paid work (Claude, ElevenLabs, fal.ai) and publishing are not started by "
             "this call: the creator sees a card with the estimate (and for publishing the channel, privacy and "
             "disclosure) and decides; you then get the job's outcome, or that they declined. A free action starts "
             "at once (a long 3D render also waits on a card, for its time). Either way you get the outcome when "
             "the job finishes. Actions: "
             + "; ".join(f"{a} ({help_})" for a, (_, help_) in ASSIST_ACTIONS.items()) + ".",
             {"project": PROJECT_PROP, "action": {"type": "string", "enum": list(ASSIST_ACTIONS)},
              "scene": {"type": "integer", "description": "The scene's number from 1, for a scene's action; else 0"},
              "options": {"type": "object", "description": "The action's other fields, as listed; {} when none"}},
             kind="job", says=lambda a: assist_says_action(a))
def tool_run_action(host, slug, project, action, scene=0, options=None):
    name = tool_project(host, slug, project)
    data, place = story_place(assist_job_data(action, scene, options))
    if place:
        edit_guard(name, editor=True)
    estimate = host.call("POST", f"/api/projects/{name}/estimate", data)
    title = narrate_title(data, estimate) if action == "editor_narrate" else assist_title(action, data, place)
    if estimate.get("items") or action in ASSIST_PUBLISH or estimate.get("confirm"):
        state = host.call("GET", f"/api/projects/{name}")
        card = {"id": "k" + uuid.uuid4().hex[:10], "project": name, "action": action, "title": title, "data": data,
                "estimate": {k: estimate.get(k) for k in ("items", "usd", "elevenlabs_chars", "text")},
                "spent": ((state.get("costs") or {}).get("usd") if estimate.get("spent") is None else estimate["spent"]),
                "video": state.get("title")}
        if action in ASSIST_PUBLISH:
            card["publish"] = publish_facts(action, data, state)
            if action != "editor_instagram" and (file := upload_told(host, name, action, data, state)):
                card["publish"]["file"] = file
        if place:
            card.update(place=place, then=place_note(action, place, estimate.get("layer")))
        elif placed_note(action, data):
            card["then"] = placed_note(action, data, estimate.get("placement"))
        if estimate.get("confirm"):   # (a long render: its time is its price, and the card says it)
            card["then"] = ". ".join(filter(None, [estimate["text"].lstrip("• "), card.get("then")]))
        raise CardNeeded(card)
    job = host.call("POST", f"/api/projects/{name}/jobs", data)
    out = job_outcome(host, name, action, job, place)
    if estimate.get("time") and estimate.get("frames"):
        out["estimated"] = estimate["time"]
    if action == "editor_export":
        out.update(export_told(estimate.get("export") or {}))
    return out


ASSIST_SCALED = 12   # how many scaled-up pictures and clips an export's result names


def export_told(est: dict) -> dict:
    """What an export is made of, from its estimate, for Claude to tell the creator (TASK-141): each picture and
    clip that is smaller than the export needs and was scaled up, and the 3D scenes that are not rendered at its
    size (rendering them at it is the creator's choice, in the Export dialog: its time is its price)."""
    out, scaled, scenes = {}, est.get("scaled") or [], est.get("scenes3d") or {}
    if scaled:
        out["scaled_up"] = [f"{e.get('name') or 'a ' + e['kind']} ({e['kind']}, {e['width']}×{e['height']}, shown at "
                            f"{e['by']} times its size)" for e in scaled[:ASSIST_SCALED]]
        if len(scaled) > ASSIST_SCALED:
            out["scaled_up"].append(f"and {len(scaled) - ASSIST_SCALED} more")
    if scenes.get("todo") or scenes.get("stale"):
        w, h = scenes["size"]
        said = []
        if scenes.get("todo"):
            one = len(scenes["todo"]) == 1
            said.append(f"{len(scenes['todo'])} of this export's 3D scenes {'is' if one else 'are'} not rendered at "
                        f"{w}×{h}, so {'its clip was' if one else 'their clips were'} scaled up. The creator can have "
                        f"{'it' if one else 'them'} rendered at that size first: the Editor's Export dialog offers it "
                        f"({scenes.get('time') or 'its time is said there'} on this computer)")
        if scenes.get("stale"):
            one = len(scenes["stale"]) == 1
            said.append(f"{len(scenes['stale'])} 3D scene{' is' if one else 's are'} out of date in the edit and "
                        f"{'was' if one else 'were'} scaled up ("
                        + "; ".join(f"{s['name']}: {s['why']}" for s in scenes["stale"][:ASSIST_SCALED])
                        + f"): {'it is' if one else 'they are'} rendered in the Editor first")
        out["scenes3d"] = ". ".join(said) + "."
    if est.get("again"):   # (TASK-143) frames an earlier export made at this size with other encoder settings
        out["made_again"] = (f"{est['again']} of the picture's {est.get('frames') or est['again']} frames were made before at this size "
                             "with other encoder settings (another format or quality number), so they were made again with these")
    return out


def assist_says_action(args: dict) -> str:
    action = str(args.get("action") or "")
    if action not in ASSIST_ACTIONS:
        return f"Starting {action}"
    try:
        return assist_title(action, assist_job_data(action, args.get("scene"), args.get("options")))
    except AssistantError:
        return ASSIST_ACTIONS[action][0].replace(" {scene}", "").replace("scene ", "a scene")


def card_outcome(host, card: dict, decision: dict, cid: str = "") -> tuple[str, bool]:
    """The card's tool result once the creator decided: the job's outcome (waited for), a plan's steps run in order,
    why it could not start, or that they declined."""
    status = decision.get("status")
    if card.get("kind") == "plan" and status == "confirmed":
        turn = _assist_turn.get() or {}
        return run_plan(host, turn.get("slug"), turn.get("tid"), cid, card)
    if status == "steps":
        return ("The creator chose step by step: call run_action for each step of the plan in order, with the same "
                "options (each paid one shows its own card), and stop at a step that fails."), False
    if status == "confirmed":
        name = decision.get("project") or card["project"]
        out = job_outcome(host, name, card.get("action"), decision["job"], card.get("place"))
        if card.get("action") == "create":
            out["created"] = name
        return json.dumps(dict(out, confirmed=True), ensure_ascii=False, separators=(",", ":")), out["status"] == "failed"
    if status == "failed":
        return f"The creator confirmed, but the job could not start: {decision.get('error')}", True
    why = decision.get("why") or "the creator chose Not now"
    return f"Declined ({why}): nothing was started. Do not start it again unless they ask.", True


def card_results(t: dict, card_result: dict) -> list[dict]:
    """The tool results of the response that asked for the card, in the order of its tool calls: the others (run
    then) and the card's in its place."""
    pending = t.get("pending") or {}
    results = list(pending.get("results") or [])
    at = pending.get("at")
    results.insert(len(results) if at is None else int(at), card_result)
    return results


def assist_pick(host, slug: str | None, tid: str, tool_use: str, candidate: str) -> dict:
    """The picker card's choice (FR-A23): one of the candidates that search's result listed, used through the same
    route as the Visuals tab's picker; the thread is told."""
    t = thread_load(slug, tid)
    if t.get("pending"):
        raise AssistantError("A card is waiting in this thread: decide on it first")
    use = next((b for m in t["messages"] if m["role"] == "assistant" for b in m["content"]
                if b.get("type") == "tool_use" and b.get("id") == tool_use and b.get("name") == "search_visuals"), None)
    result = next((b for m in t["messages"] if m["role"] == "user" and isinstance(m["content"], list)
                   for b in m["content"] if b.get("type") == "tool_result" and b.get("tool_use_id") == tool_use), None)
    found = tool_data(str((result or {}).get("content") or "")) if result and not result.get("is_error") else {}
    if not use or not found:
        raise AssistantError("That search is not in this thread")
    if tool_use in (t.get("picks") or {}):
        raise AssistantError("A visual was already picked from that search")
    pick = next((r for r in found.get("results") or [] if r.get("id") == candidate), None)
    if not pick:
        raise AssistantError("That is not one of the search's results")
    name = tool_project(host, slug, (use.get("input") or {}).get("project"))
    data = {"action": "pick_visual", "scene": int(found["scene"]) - 1, "candidate": candidate,
            "query": found.get("query") or ""}
    if host.call("POST", f"/api/projects/{name}/estimate", data).get("items"):   # (picking is free today)
        raise AssistantError("Using that visual would cost something: ask the Assistant to start it")
    job = host.call("POST", f"/api/projects/{name}/jobs", data)
    title = pick.get("title") or pick.get("provider") or candidate
    fields = {"picks": dict(t.get("picks") or {}, **{tool_use: candidate}),
              "messages": t["messages"] + [{"role": "user", "content": [{"type": "text", "text":
                          f"{ASSIST_NOTE}The creator picked “{title}” ({candidate}) from the search for scene "
                          f"{found['scene']}: the job “{job['label']}” ({job['id']}) started.</app-note>"}]}]}
    thread_update(slug, tid, **fields)
    return dict(job, project=name)


# ----------------------------------------------------------------------------
# Creating a video, plans and the Editor (FR-A32 to FR-A35): a new project with its brief, several jobs as one plan
# card with checkpoints, the prepared scenes into the Editor.
# ----------------------------------------------------------------------------
ASSIST_BRIEF = {"type": "object", "description": "Who the video is for, its tone and style notes (each may be empty)",
                "properties": {"audience": {"type": "string"}, "tone": {"type": "string"}, "style": {"type": "string"}},
                "required": ["audience", "tone", "style"], "additionalProperties": False}
PLAN_STEPS = 40   # (a cartoon's storyboard: a background and a few lines for each of its beats)
PLAN_ACTIONS = [a for a in ASSIST_ACTIONS if a not in ASSIST_PUBLISH] + ["import_to_editor"]
PLAN_CHECKPOINTS = ("rewrite",)   # a step that writes the script: the plan stops after it, for the creator's review


def brief_text(brief: dict | None, age: str = "") -> str:
    """A brief as one line: "for: Ages 4 to 7; audience: children who love trains; tone: playful; style: bright
    cartoon", with the age range only when it is not the adults' default."""
    parts = [f"for: {channels.AGES[age]}"] if age in channels.AGES and age != channels.DEFAULT_AGE else []
    return "; ".join(parts + [f"{k}: {brief[k]}" for k in ("audience", "tone", "style") if (brief or {}).get(k)])


@assist_tool("create_project", "Create a video as the Videos page does. mode topic: Claude writes and fact-checks a "
             "script about the topic (auto true: and prepares the whole video up to the review). mode script: a "
             "script the creator wrote, kept word for word (fact-checked). mode animation: an empty edit in the "
             "Editor. The brief (audience, tone, style) and the age range are kept with the video and given to the "
             "writer, the fact-checker, the visual plans and the image prompts; under 13 the writing stays simple and "
             "safe and the visuals lean to cartoons. Writing is paid, so the creator sees a card first; the script is "
             "a checkpoint: after it, stop and ask the creator to read it before anything else.",
             {"mode": {"type": "string", "enum": ["topic", "script", "animation"]},
              "topic": {"type": "string", "description": "mode topic: what the video is about; else empty"},
              "title": {"type": "string", "description": "mode script or animation: the title; else empty"},
              "script": {"type": "string", "description": "mode script: the narration as the creator wrote it; else empty"},
              "minutes": {"type": "number", "description": "mode topic: the length in minutes (1 to 30); else 0"},
              "canvas": {"type": "string", "enum": ["", "9:16", "16:9"], "description": "mode animation: the canvas"},
              "channel": {"type": "string", "description": "A channel's id, or empty for the default channel"},
              "auto": {"type": "boolean", "description": "mode topic: also prepare the whole video"},
              "brief": ASSIST_BRIEF,
              "age": {"type": "string", "enum": ["", *channels.AGES],
                      "description": "Who the video is for, or empty for the channel's age range (18+ unless the "
                                     "channel says otherwise)"}},
             kind="job", says=lambda a: f"Creating the video “{a.get('topic') or a.get('title') or 'new'}”")
def tool_create_project(host, slug, mode, topic, title, script, minutes, canvas, channel, auto, brief, age=""):
    data = {"channel": str(channel or "").strip() or None,
            "brief": {k: v for k, v in (brief or {}).items() if str(v or "").strip()} or None,
            "age": age if age in channels.AGES else None}
    if mode == "topic" and not str(topic or "").strip() or mode != "topic" and not str(title or "").strip():
        raise AssistantError("A new video needs its topic (mode topic) or its title (modes script and animation)")
    if mode == "animation":
        data.update(kind="animation", title=title, canvas=canvas or "9:16")
        r = host.call("POST", "/api/projects", data)
        return {"created": r["slug"], "title": title, "editor_changed": r["slug"],
                "next": f"It is empty: open it with open_page #/p/{r['slug']}/editor."}
    if mode == "script":
        data.update(mode="manual", title=title, script=script, suggest=False, factcheck=True)
        what = f"Prepare and fact-check your script “{title}”"
    else:
        data.update(topic=topic, minutes=minutes or 6, auto=bool(auto))
        what = f"{'Write and prepare' if auto else 'Write and fact-check'} a video about “{topic}”"
    estimate = host.call("POST", "/api/create-estimate", data)
    card = {"id": "k" + uuid.uuid4().hex[:10], "project": None, "action": "create", "title": what,
            "route": "/api/projects", "data": data, "spent": None, "video": None,
            "brief": brief_text(data["brief"], data["age"] or "") or None,
            "estimate": {k: estimate.get(k) for k in ("items", "usd", "elevenlabs_chars", "text")}}
    raise CardNeeded(card)


@assist_tool("import_to_editor", "Put a video's prepared scenes (narration, visuals, titles, music) into the Editor as "
             "its edit, as the Editor's Start screen does; an edit it already has is replaced only with replace true "
             "(the old one stays in the Editor's History). Free. Then open_page #/p/<slug>/editor shows it.",
             {"project": PROJECT_PROP, "canvas": {"type": "string", "enum": ["16:9", "9:16"]},
              "replace": {"type": "boolean", "description": "Replace an edit the video already has"}},
             kind="edit", says="Putting the scenes into the Editor")
def tool_import_to_editor(host, slug, project, canvas, replace):
    name = tool_project(host, slug, project)
    edit_guard(name, editor=True)
    try:
        r = host.call("POST", f"/api/projects/{name}/editor/import", {"canvas": canvas, "replace": bool(replace)})
    except AssistantError as e:
        if "already has an edit" in str(e):
            raise AssistantError("This video already has an edit: ask the creator whether to replace it (the "
                                 "current one stays in the Editor's History), then call again with replace true.")
        raise
    doc = r.get("doc") or {}
    assist_activity(name, f"the prepared scenes put into the Editor ({canvas})")
    return {"editor_changed": name, "done": f"the prepared scenes put into the Editor ({len(doc.get('clips') or [])} "
            f"clips, {canvas})", "open": f"#/p/{name}/editor"}


def plan_step(host, name: str, step: dict) -> dict:
    """One step of a plan as the card shows it: what it does, the request, and its estimate now."""
    if not isinstance(step, dict):
        raise AssistantError("Each step must be an object with action, scene and options")
    action = str(step.get("action") or "")
    if action in ASSIST_PUBLISH:
        raise AssistantError("Publishing is never part of a plan: it gets a card of its own after the creator has "
                             "seen the result")
    if action == "import_to_editor":
        canvas = str((step.get("options") or {}).get("canvas") or "16:9")
        return {"action": action, "title": f"Put the scenes into the Editor ({canvas})", "data": {"canvas": canvas},
                "estimate": {"items": [], "usd": 0, "elevenlabs_chars": 0}, "status": "todo"}
    if action not in PLAN_ACTIONS:
        raise AssistantError(f"There is no action {action!r} for a plan")
    data, place = story_place(assist_job_data(action, step.get("scene"), step.get("options")))
    estimate = host.call("POST", f"/api/projects/{name}/estimate", data)
    title = narrate_title(data, estimate) if action == "editor_narrate" else assist_title(action, data, place)
    cost = {k: estimate.get(k) for k in ("items", "usd", "elevenlabs_chars")}
    if action in ("editor_scene3d", "use_scene3d"):   # (free: its time is its price, D12, and the card says it)
        title = f"Render the 3D shot “{estimate['name']}”" + (f" for scene {data['scene'] + 1}" if "scene" in data else "")
        cost.update(seconds=estimate["seconds"],
                    time=f"{estimate['time']} of rendering (free)" if estimate["frames"] else "rendered already (free)")
    return {"action": action, "title": title, "data": data, "status": "todo", "estimate": cost,
            **({"place": place, "then": place_note(action, place, estimate.get("layer"))} if place else {})}


@assist_tool("plan", "Propose several jobs for one video as one plan card: the steps in order with each one's "
             "estimate now and the total. The creator confirms them all (they run in order, each after the one "
             "before; a failed step stops the plan), chooses step by step (then call run_action for each in turn: "
             "each paid one shows its own card), or declines. A plan ends at a checkpoint: a step that writes the "
             "script (rewrite) must be its last, and publishing is never part of one. Actions as for run_action, "
             "plus import_to_editor (options.canvas). A storyboard's to_make is proposed by its change id "
             "(storyboard), never retyped.",
             {"project": PROJECT_PROP, "title": {"type": "string", "description": "What the plan does, in a few words"},
              "steps": {"type": "array", "description": f"1 to {PLAN_STEPS} steps in order; [] with storyboard", "items": {
                  "type": "object", "properties": {
                      "action": {"type": "string", "enum": PLAN_ACTIONS},
                      "scene": {"type": "integer", "description": "The scene's number from 1, else 0"},
                      "options": {"type": "object", "description": "The action's other fields, {} when none"}},
                  "required": ["action"]}},
              "storyboard": {"type": "string", "description": "The change id storyboard or storyboard_file returned: "
                                                              "its to_make are the steps, exactly; else empty"},
              "part": {"type": "integer", "description": f"With storyboard, when it lists more than {PLAN_STEPS} "
                                                         f"steps: which {PLAN_STEPS} (1 the first, 2 the next, ...); "
                                                         "else 0"}},
             kind="job", says=lambda a: f"Planning: {a.get('title') or 'several steps'}")
def tool_plan(host, slug, project, title, steps, storyboard="", part=0):
    name = tool_project(host, slug, project)
    if str(storyboard or "").strip():
        if steps:
            raise AssistantError("Give the steps, or a storyboard's change id, not both")
        steps = storyboard_steps(name, storyboard, part)
    if not isinstance(steps, list) or not 1 <= len(steps) <= PLAN_STEPS:
        raise AssistantError(f"A plan has 1 to {PLAN_STEPS} steps")
    for k, step in enumerate(steps[:-1]):
        if isinstance(step, dict) and step.get("action") in PLAN_CHECKPOINTS:
            raise AssistantError(f"Step {k + 1} writes the script, so the plan stops there: end the plan with it, "
                                 "and propose the rest once the creator has read the script")
    rows = [plan_step(host, name, s) for s in steps]
    state = host.call("GET", f"/api/projects/{name}")
    usd = round(sum(r["estimate"].get("usd") or 0 for r in rows), 2)
    chars = sum(r["estimate"].get("elevenlabs_chars") or 0 for r in rows)
    renders = sum(r["estimate"].get("seconds") or 0 for r in rows)
    raise CardNeeded({"id": "k" + uuid.uuid4().hex[:10], "kind": "plan", "project": name, "action": "plan",
                      "title": " ".join(str(title or "").split())[:120] or "A plan", "steps": rows,
                      "estimate": {"usd": usd, "elevenlabs_chars": chars,
                                   "items": [i for r in rows for i in r["estimate"].get("items") or []],
                                   **({"render": scene3d.minutes_text(renders)} if renders else {})},
                      "checkpoint": steps[-1].get("action") in PLAN_CHECKPOINTS,
                      "spent": (state.get("costs") or {}).get("usd"), "video": state.get("title")})


def storyboard_steps(name: str, cid, part) -> list[dict]:
    """The paid steps a storyboard listed (its to_make, kept with its change): up to PLAN_STEPS of them, the part
    asked for."""
    cid = str(cid or "").strip()
    path = change_path(name, cid)
    record = common.load_json(path) if path.is_file() else {}
    made = record.get("to_make") or []
    if not made:
        raise AssistantError(f"There is no storyboard {cid!r} with paid steps in {name}: give the change id its "
                             "result gave")
    if record.get("undone"):
        raise AssistantError("That storyboard was undone: lay it out again first")
    parts = math.ceil(len(made) / PLAN_STEPS)
    part = part or 1
    if isinstance(part, bool) or not isinstance(part, int) or not 1 <= part <= parts:
        raise AssistantError(f"That storyboard's {len(made)} steps make {parts} plan(s): part is 1"
                             + (f" to {parts}" if parts > 1 else ""))
    return made[(part - 1) * PLAN_STEPS:part * PLAN_STEPS]


def run_plan(host, slug: str | None, tid: str, cid: str, card: dict) -> tuple[str, bool]:
    """Confirm all: the plan's steps in order, each through its button's route, each waited for (FR-A32); a failed
    step stops the plan (FR-A35). Each step's state is kept on the card as it goes."""
    name, steps = card["project"], [dict(s) for s in card["steps"]]
    turn = _assist_turn.get() or {}
    stopped = turn.get("stopped") or (lambda: False)

    def keep():
        t = thread_load(slug, tid)
        cards = dict(t.get("cards") or {})
        cards[cid] = dict(cards[cid], steps=steps)
        thread_update(slug, tid, cards=cards)

    failed, placed = None, False
    for k, step in enumerate(steps):
        if failed is not None or stopped():
            step["status"] = "not run"
            continue
        common.log(f"Step {k + 1} of {len(steps)}: {step['title']}")
        step["status"] = "running"
        keep()
        try:
            if step["action"] == "import_to_editor":
                out = tool_import_to_editor(host, slug, name, step["data"]["canvas"], False)
                step.update(status="done", done=out["done"])
            else:
                job = host.call("POST", f"/api/projects/{name}/jobs", step["data"])
                out = assist_wait(host, name, job)
                step.update(status=out["status"], job=out["job"], error=out.get("error"), log=out.get("log", [])[-4:])
                if step.get("place") and out["status"] == "done":
                    put = place_result(host, name, out["job"], step["place"])
                    step.update({k: v for k, v in put.items() if k in ("placed", "not_placed")})
                    placed = placed or bool(put.get("editor_changed"))
                placed = placed or out["status"] == "done" and step["action"] == "editor_scene3d"   # (its clip)
        except AssistantError as e:   # the button's own refusal (a step not set up, another job running)
            step.update(status="failed", error=str(e))
        if step["status"] != "done":
            failed = k
        keep()
    out = {"plan": card["title"], "project_changed": name,
           "steps": [{k: s.get(k) for k in ("title", "status", "error", "job", "log", "done", "placed", "not_placed")
                      if s.get(k)} for s in steps]}
    if placed:
        out["editor_changed"] = name
    if failed is not None and steps[failed]["status"] == "stopped":
        out["stopped"] = (f"The creator stopped step {failed + 1} ({steps[failed]['title']}), so the steps after it "
                          "did not run: the frames it rendered are kept. Do not start it again unless they ask.")
    elif failed is not None:
        out["stopped"] = (f"Step {failed + 1} ({steps[failed]['title']}) failed, so the steps after it did not run: "
                          "say what failed and what would fix it, and offer to run it again.")
    elif card.get("checkpoint"):
        out["checkpoint"] = "The script is written: ask the creator to read it on the Script tab before going on."
    return json.dumps(out, ensure_ascii=False, separators=(",", ":")), failed is not None


# ----------------------------------------------------------------------------
# Composing an edit from a brief (TASK-073): what is free laid out at once, the paid parts placed as they arrive
# ----------------------------------------------------------------------------
STORY_BEATS = 40             # beats in one storyboard
STORY_LINES = 12             # lines said in one beat
LINE_GAP = 0.3               # seconds between one line and the next
STORY_SECONDS = (1, 60)      # a beat's length
STORY_PAUSE = (0, 10)        # seconds of silence a line may wait after the one before it (a pause in the script)
STORY_PAUSE_MARK = 2.0       # seconds a pause mark waits when it says no number ("[Pause]")
STORY_PLACE = ("place_at", "place_len", "captions", "place_pause", "place_also", "place_camera")   # where a job's
#                                                                                                 result goes
STORY_PLACED = ("editor_narrate", "editor_generate", "editor_scene3d")  # the jobs whose result can be placed
SPEAKER_NARRATOR = ("", "narrator", "the narrator", "voice over", "voice-over", "voiceover", "vo", "v.o.")
SPEAKER_CHORUS = ("all", "everyone", "everybody", "together", "all together", "both", "chorus")   # (the narrator reads)
PAUSE_MARK = re.compile(r"[\[(]\s*(?:a\s+|long\s+|short\s+)?pause\b[^\])\d]*(\d+(?:\.\d+)?)?[^\])]*[\])]", re.I)
SPEAKER_LINE = re.compile(r"^(?:[-*•]\s*)?(?:\*\*)?([^\W\d_][\w .'’-]{0,39}?)\s*(?:\([^)]{0,60}\))?\s*(?:\*\*)?\s*:"
                          r"(?:\*\*)?\s+(\S.*)$")
PICTURE_EXT = re.compile(r"\.(?:png|jpe?g|webp|gif|svg)$", re.I)
CAMERA_MOVES = {   # a still background's slow move over its beat: (x, y, scale) at its start, then at its end
    "push_in": ((50, 50, 100), (50, 50, 115)), "pull_back": ((50, 50, 115), (50, 50, 100)),
    "pan_left": ((46, 50, 110), (54, 50, 110)), "pan_right": ((54, 50, 110), (46, 50, 110)),
    "tilt_up": ((50, 46, 110), (50, 54, 110)), "tilt_down": ((50, 54, 110), (50, 46, 110))}
CAMERA_WORDS = re.compile(   # a storyboard's camera note: the first words that say a move (pulling back before zooming)
    r"\b(?:(?P<pull_back>pull(?:s|ing)?[\s-]*(?:back|out)|zoom(?:s|ing)?[\s-]*out|dolly(?:ing)?[\s-]*out|widen)"
    r"|(?P<push_in>push(?:es|ing)?[\s-]*in|zoom|dolly|move[\s-]*in|approach|track|forward|close[\s-]*up)"
    r"|(?P<pan_left>pan(?:s|ning)?[\s-]*(?:to[\s-]*the[\s-]*)?left)"
    r"|(?P<pan_right>pan|orbit|across)"
    r"|(?P<tilt_up>tilt(?:s|ing)?[\s-]*up)"
    r"|(?P<tilt_down>tilt(?:s|ing)?[\s-]*down|downward)"
    r"|(?P<still>static|locked|still|hold))", re.I)
STORY_FIELDS = {   # a storyboard file's columns (a JSON beat's fields) by the names files give them, the first found
    "title": ("title", "scene_title", "name", "heading"),
    "seconds": ("duration_seconds", "duration", "seconds", "length", "duration_s", "secs", "length_seconds"),
    "start": ("start_seconds", "start", "start_time", "starts_at", "timestamp"),
    "prompt": ("ai_prompt", "prompt", "image_prompt", "background_prompt", "visual_prompt", "scene_prompt"),
    "visual": ("visual", "visuals", "description", "action", "scene_description"),
    "key": ("reference_asset", "reference", "background", "location", "setting", "place"),
    "camera": ("camera_motion", "camera", "camera_move", "camera_movement", "shot_type")}
STORY_SAID = ("narration", "voiceover", "voice_over", "vo", "dialogue", "dialog", "script", "lines", "says")
STORY_SKIP = ("scene", "beat", "shot", "no", "number", "id", "index")   # (a row's number: the file's order is the order)


@assist_tool("library_items", "The shared library: characters (pictures, rigs with their poses, 3D characters with "
             "their clips and expressions), rendered clips and templates, each with the id storyboard takes (and "
             "scene3d, for a 3D character), and the music library's tracks by name.", {},
             kind="read", says="Reading the library")
def tool_library_items(host, slug):
    items = host.call("GET", "/api/library").get("items") or []
    return {"items": [{k: it.get(k) for k in ("id", "kind", "name", "meta", "poses", "voice", "clips", "expressions")
                       if it.get(k) not in (None, "", [])}
                      for it in items],
            "music": [t["name"] for t in host.call("GET", "/api/music").get("tracks") or []]}


def speaker_key(name) -> str:
    """A character's name as a line's speaker matches it: case, underscores and a picture's extension aside
    ("Leo.png" and "leo" are one)."""
    return PICTURE_EXT.sub("", " ".join(str(name or "").replace("_", " ").split())).lower().strip()


def story_name(a: dict, aid: str = "") -> str:
    """A character's name as lines and results show it: a picture's without its extension ("Leo.png" is Leo)."""
    return PICTURE_EXT.sub("", " ".join(str(a.get("name") or "").split())).strip() or aid


def story_pictures(doc: dict) -> list[str]:
    """The edit's transparent pictures that may be characters (one attached and kept, not yet placed): not a rig's
    part or a mouth's shape, nor a flip-book's page."""
    used = set()
    for a in doc["assets"].values():
        for p in a.get("parts") or []:
            used.add(p.get("asset"))
            used.update((p.get("shapes") or {}).values())
        used.update(a.get("pictures") or [])
    return [aid for aid, a in doc["assets"].items()
            if a.get("kind") == "image" and a.get("alpha") and a.get("name") and aid not in used]


def split_pauses(text: str) -> list[tuple[str, float]]:
    """A line's words between its pause marks ("[Pause 3 seconds.]", "(pause)": STORY_PAUSE_MARK s when it says no
    number), each with the pause before it; the marks are not read. A pause at the end comes last, with no words."""
    parts, pause, at = [], 0.0, 0
    for m in PAUSE_MARK.finditer(text):
        words = " ".join(text[at:m.start()].split())
        if words:
            parts.append((words, pause))
            pause = 0.0
        pause += float(m.group(1)) if m.group(1) else STORY_PAUSE_MARK
        at = m.end()
    words = " ".join(text[at:].split())
    if words or pause:
        parts.append((words, pause))
    return parts


def story_voice(what: str, value) -> str:
    """A voice chosen for a speaker, as it is kept: "minimax:Lively_Girl", "kokoro:af_heart" or an ElevenLabs ID (a
    MiniMax or Kokoro voice may be named alone: Lively_Girl, af_heart)."""
    from . import voice
    v = str(value or "").strip()
    if v and ":" not in v:
        if v in dict(voice.MINIMAX_VOICES):
            v = f"minimax:{v}"
        elif v in voice.KOKORO_VOICES:
            v = f"kokoro:{v}"
    try:
        v = channels.clean_voice(v)
    except ValueError as e:
        raise AssistantError(f"{what}: {e}") from None
    if not v:
        raise AssistantError(f"{what}: give a voice, as draw_character's (minimax:Lively_Girl, kokoro:af_heart, or an "
                             "ElevenLabs voice ID)")
    return v


def camera_kfs(move: str, n: int) -> list[dict]:
    """A background's keyframes for a camera move over its n frames (none for no move)."""
    if move not in CAMERA_MOVES:
        return []
    (x0, y0, s0), (x1, y1, s1) = CAMERA_MOVES[move]
    return [{"f": 0, "x": float(x0), "y": float(y0), "scale": float(s0), "ease": "ease_in_out"},
            {"f": max(1, int(n)), "x": float(x1), "y": float(y1), "scale": float(s1)}]


def camera_move(text) -> str:
    """The camera move a storyboard's camera note asks for, as CAMERA_MOVES names it ("" for none): the first words
    that say one ("Slow push-in; tilt from sky to Leo" pushes in; "Static" holds)."""
    m = CAMERA_WORDS.search(str(text or ""))
    return "" if not m or m.lastgroup == "still" else m.lastgroup


def story_ref(what: str, ref, doc: dict, library: dict, prompt_ok: bool) -> dict:
    """A beat's picture as asked: {asset} (one of the edit's), {library} (a library item to copy in), or, for a
    background, {prompt} (generated later, through the plan; with a key, beats with the same key share it); {} or
    nothing for none. A background is a picture or a clip; a character may also be a rig."""
    if not ref:
        return {}
    if not isinstance(ref, dict):
        raise AssistantError(f"{what}: give {{asset}} (from editor_summary) or {{library}} (from library_items)")
    kinds = ("image", "video") if prompt_ok else ("image", "video", "rig")
    if ref.get("asset"):
        a = doc["assets"].get(str(ref["asset"]))
        if not a or a.get("kind") not in kinds:
            raise AssistantError(f"{what}: there is no {'picture or clip' if prompt_ok else 'picture, clip or rig'} "
                                 f"{ref['asset']!r} in this edit (editor_summary lists them)")
        return {"asset": str(ref["asset"])}
    if ref.get("library"):
        item = library.get(str(ref["library"]))
        if not item or item.get("kind") in ("template", "model") or prompt_ok and item.get("kind") == "rig":
            raise AssistantError(f"{what}: there is no library item {ref['library']!r} to place there "
                                 "(library_items lists them; a rig goes on Characters only, and a 3D character is "
                                 "cast in a beat's scene3d)")
        return {"library": str(ref["library"])}
    if ref.get("prompt") and prompt_ok:
        out = {"prompt": " ".join(str(ref["prompt"]).split())[:1000]}
        key = speaker_key(ref.get("key"))[:80]
        return dict(out, key=key) if key else out
    raise AssistantError(f"{what}: give {{asset}} or {{library}}" + (", or {prompt} to generate it" if prompt_ok else ""))


def story_number(what: str, value, default: float, low: float, high: float) -> float:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise AssistantError(f"{what} is a number from {low:g} to {high:g}")
    return float(value)


def story_models(folder: Path, doc: dict, items: dict) -> tuple[dict, dict]:
    """The 3D characters a storyboard's shots may cast, by id as scene3d.clean_shot takes them: the edit's, and the
    library's by their library ids. One already copied into the edit stands for its library item (the second
    answer: library id to asset), so a storyboard laid out again copies nothing twice."""
    from . import library
    models = scene3d.project_models(folder, doc)
    had = {a["prov"]["library"]: aid for aid, a in doc["assets"].items() if aid in models and (a.get("prov") or {}).get("library")}
    for item in items.values():
        if item.get("kind") != "model":
            continue
        if item["id"] in had:
            models[item["id"]] = models[had[item["id"]]]
            continue
        try:
            models[item["id"]] = scene3d.model_details(common.load_json(library.library_item_path(item, "details")),
                                                       library.library_item_path(item), item.get("name") or item["id"])
        except (OSError, ValueError, KeyError, TypeError):   # (its file is gone: a shot that casts it is refused by name)
            continue
    return models, had


STORY_SHOT = ("name", "stage", "cast", "camera", "acts", "look")   # what a beat's scene3d holds (its length is the beat's)


def story_shot(k: int, beat: dict, seconds: float, stages: dict, models: dict, size: tuple,
               pictures: dict | None = None) -> tuple[dict, list[str]]:
    """A 3D beat's shot (TASK-120), checked as scene3d checks one and before anything changes: the beat's scene3d
    with its set (one of the storyboard's stages by its key, or its own) and the beat's length. The shot as kept,
    and what the app's arithmetic warns about, in words."""
    given = beat["scene3d"]
    if not isinstance(given, dict) or set(given) - set(STORY_SHOT):
        raise AssistantError(f"Beat {k}'s scene3d is an object with {', '.join(STORY_SHOT)}: the shot lasts the "
                             "beat's seconds")
    stage = given.get("stage") or {}
    if isinstance(stage, str):
        if stage not in stages:
            raise AssistantError(f"Beat {k}'s scene3d: there is no set {stage!r} in stages "
                                 f"({', '.join(stages) or 'stages is empty'})")
        stage = stages[stage]
    if isinstance(stage, dict) and stage.get("kit") == scene3d.NO_PLACE:   # a layer: over the beat's own background
        if beat.get("characters"):
            raise AssistantError(f"Beat {k}'s 3D shot is a layer over its background: leave out characters (its cast "
                                 "are the characters)")
    else:
        extra = [f for f in ("background", "characters", "transition", "camera") if beat.get(f)]
        if extra:
            raise AssistantError(f"Beat {k} is a 3D beat, and its shot is its whole picture: leave out {', '.join(extra)} "
                                 "(the camera is scene3d.camera; a transition into the shot is set in the Editor once "
                                 "it is rendered). Only a shot with no place (stage.kit none) goes over a background")
    called = " ".join(str(given.get("name") or beat.get("title") or f"Beat {k}").split())[:80]
    try:
        shot = scene3d.clean_shot({"name": called, "stage": stage, "cast": given.get("cast") or [], "seconds": seconds,
                                   "camera": given.get("camera") or {}, "acts": given.get("acts") or [],
                                   "look": given.get("look") or ""}, models, pictures)
        report = scene3d.shot_report(scene3d.plan_shot(shot, models, size, pictures=pictures))
    except ValueError as e:
        raise AssistantError(f"Beat {k}: {e}") from None
    return shot, [f"Beat {k}: {w}" for w in report["warnings"]]


def story_jumps(plan: list[dict]) -> list[str]:
    """A character that ends one 3D beat on a mark and starts the next on another, on the same set: it would jump."""
    out = []
    for k in range(1, len(plan)):
        last, this = plan[k - 1]["shot"], plan[k]["shot"]
        if not last or not this or last["stage"] != this["stage"]:
            continue   # (another place, or a 2D beat between: nothing to keep up)
        for m in this["cast"]:
            was = next((x for x in last["cast"] if x["name"].lower() == m["name"].lower()), None)
            if not was:
                continue
            walks = sorted((a for a in last["acts"] if a["who"] == was["name"] and a.get("to")), key=lambda a: a["at"])
            end = walks[-1]["to"] if walks else was["at"]
            if end != m["at"]:
                out.append(f"{m['name']} ends beat {k} at {' '.join(end)} and starts beat {k + 1} at {' '.join(m['at'])} "
                           f"on the same set, so it jumps: start it where it stood, or walk it there in beat {k}.")
    return out


STORY_STYLE = {"type": "string", "enum": ["cartoon", "anime", "realistic", "custom", ""],
               "description": "The style of the backgrounds to generate (default cartoon; custom: the edit's own "
                              "style notes from the Editor, or else the prompts as written)"}
STORY_VOICES = {"type": "array", "items": {"type": "object"}, "description": "Voices chosen for speakers, each "
                "{speaker, voice} (a voice as draw_character's: minimax:Lively_Girl, kokoro:af_heart, an ElevenLabs "
                "ID); [] to keep each one's own, and give one to a speaker that has none"}


@assist_tool("storyboard", "Lay out an animation from a brief in the Editor, beat by beat (a beat is a few seconds "
             "with one picture behind and what happens in front): its title (on Titles, near the top, fading in), "
             "its background ({asset} of the edit or {library} item, or {prompt} to generate one: beats with the "
             "same {prompt, key} share one picture, made once), how it comes in (transition) and how the camera "
             "moves over it (camera), its characters ({asset} or {library}, x and y in percent of the frame, scale "
             "in percent, preset slide_in|bounce|fade|walk, or a path across the beat to to_x, to_y; flip mirrors "
             "one; a rig's pose held, or poses cycled every pose_seconds), what is said (lines in order, each the "
             "narrator's or a character's: every speaker reads in its own voice, one given to it when it has none or "
             "chosen in voices, and a rig's mouth moves with its own lines; a line said by all is read by the "
             "narrator; a pause mark in a line, \"[Pause 3 seconds]\", becomes that silence, unread), and one library "
             "music track under it all. What is free is laid out at once as one change (Undo brings the edit back). "
             "The result's to_make lists what is paid (each line's narration, the backgrounds to generate): propose "
             "them with plan, giving its change id as storyboard, and each result is placed at its beat when its "
             "job finishes, each line after the one before, with its captions.",
             {"project": PROJECT_PROP,
              "beats": {"type": "array", "description": f"1 to {STORY_BEATS} beats in order", "items": {
                  "type": "object", "properties": {
                      "seconds": {"type": "number", "description": "The beat's length, 1 to 60"},
                      "title": {"type": "string", "description": "Text on Titles during the beat, or empty"},
                      "background": {"type": "object", "description": "{asset}, {library} or {prompt} (with key, a "
                                     "name for its place: beats with the same key share one picture); {} for none"},
                      "transition": {"type": "string", "description": "How the beat's background comes in from the "
                                     "last one's: fade, fadeblack, fadewhite, wipeleft, wiperight, slideleft, slideright"},
                      "camera": {"type": "string", "enum": ["", *CAMERA_MOVES], "description": "How the camera moves "
                                 "over a still background during the beat (slowly, easing), or empty to hold"},
                      "characters": {"type": "array", "items": {"type": "object"}, "description":
                                     "Each {asset} or {library}, with x, y, scale, preset, to_x, to_y, flip; name (who "
                                     "it is in the lines, when not its picture's name); for a rig also pose (one of "
                                     "its poses held), poses (a list cycled, e.g. step_a, step_b; or [{pose, at}], "
                                     "each from at seconds into the beat: think, then cheer at 4.5), pose_seconds "
                                     "(each cycled pose's time, 0.1 to 60, default 0.5) and speaks (true: its mouth moves with the narrator's "
                                     "lines; a character with lines of its own, here or already voiced in the edit, "
                                     "moves its mouth with those only, by itself)"},
                      "lines": {"type": "array", "items": {"type": "object"}, "description":
                                f"What is said in the beat, in order (up to {STORY_LINES}): each {{speaker, text}}, the "
                                "speaker a character's name (placed in the storyboard or in the edit; a picture's "
                                "name without its extension) or empty for the narrator, and pause: seconds of silence "
                                "before it (0 to 10)"},
                      "narration": {"type": "string", "description": "The narrator's words in the beat (said before "
                                                                     "its lines), or empty"},
                      "scene3d": {"type": "object", "description": "A 3D beat: one 3D shot in place of background, "
                                  "characters, transition and camera, as the scene3d tool takes it, {name, stage, "
                                  "cast, camera, acts, look}; its length is the beat's seconds (up to "
                                  f"{scene3d.MAX_SECONDS:g}), and stage may be a key of stages. With no place "
                                  "(stage.kit none) it is a layer over the beat's own background, transition and "
                                  "camera, in place of its characters only. A line's speaker "
                                  "may be one of its cast, by name. Nothing is rendered: to_make lists its render "
                                  "after its lines. Leave it out of a 2D beat"}},
                  "required": ["seconds"]}},
              "music": {"type": "string", "description": "A track's name from library_items, or empty"},
              "style": STORY_STYLE,
              "start": {"type": "number", "description": "Where the first beat starts (seconds); omit to start "
                                                         "after what the edit has"},
              "voices": STORY_VOICES,
              "stages": {"type": "object", "description": "The sets of 3D beats by a key of your choosing, each as "
                         "scene3d's stage ({kit, seed, items, ground, sky, time, backdrop}): beats that name the same key are shots "
                         "of one place. {} without 3D beats"}},
             kind="edit", says=lambda a: f"Laying out {len(a.get('beats') or [])} beat(s) in the Editor")
def tool_storyboard(host, slug, project, beats, music="", style="", start=None, voices=None, stages=None):
    from . import render, editor, voice
    name = tool_project(host, slug, project)
    edit_guard(name, editor=True)
    if not isinstance(beats, list) or not 1 <= len(beats) <= STORY_BEATS:
        raise AssistantError(f"A storyboard has 1 to {STORY_BEATS} beats")
    ed = host.call("GET", f"/api/projects/{name}/editor")
    doc = ed.get("doc")
    if not doc:
        raise AssistantError(f"{name} has no edit yet: import_to_editor or the Editor tab starts one")
    before = json.loads(json.dumps(doc))
    library = {it["id"]: it for it in host.call("GET", "/api/library").get("items") or []}
    in_3d = [k for k, b in enumerate(beats, start=1) if isinstance(b, dict) and b.get("scene3d")]
    if in_3d and not config.SCENES_3D:
        raise AssistantError(f"Beat {in_3d[0]} is a 3D beat, and 3D scenes are switched off: the creator switches "
                             "them on in Settings → 3D scenes (they need Blender on this computer). Say so, or lay "
                             "the beat out in 2D.")
    stages = stages or {}
    if not isinstance(stages, dict) or not all(isinstance(v, dict) for v in stages.values()):
        raise AssistantError('stages holds the sets of 3D beats by key: {"park": {"kit": "park", "seed": 3}}')
    models, had = story_models(config.PROJECTS_DIR / name, doc, library) if in_3d else ({}, {})
    pictures = scene3d.project_pictures(config.PROJECTS_DIR / name, doc) if in_3d else {}   # (what a set may stand in front of)
    music = str(music or "").strip()
    track = render.music_library() / music if music else None
    if music and (Path(music).name != music or not track.is_file()):
        raise AssistantError(f"There is no music track {music!r} (library_items lists them)")
    style = str(style or "cartoon")
    if style not in editor.STYLES:
        raise AssistantError("style is cartoon, anime, realistic or custom")
    if not isinstance(voices or [], list):
        raise AssistantError("voices is a list of {speaker, voice}")
    chosen = {}   # a speaker's name (as speaker_key makes it): the voice chosen for it
    for j, v in enumerate(voices or [], start=1):
        if not isinstance(v, dict) or not str(v.get("speaker") or "").strip():
            raise AssistantError(f"voices[{j}] is {{speaker, voice}}")
        key = speaker_key(v["speaker"])
        if key in SPEAKER_NARRATOR or key in SPEAKER_CHORUS:
            raise AssistantError("The narrator reads in the video's own voice (the Video tab's Voice): voices are for "
                                 "characters")
        chosen[key] = story_voice(f"{v['speaker']}'s voice", v.get("voice"))
    # First every beat is checked, so a mistake changes nothing
    plan, chorus, shot_warnings = [], 0, []
    for k, b in enumerate(beats, start=1):
        if not isinstance(b, dict):
            raise AssistantError(f"Beat {k} must be an object with seconds, title, background, characters, narration")
        seconds = story_number(f"Beat {k}'s seconds", b.get("seconds"), 0, *STORY_SECONDS)
        shot = None
        if b.get("scene3d"):   # a 3D beat: one shot in place of a background and 2D characters
            shot, said = story_shot(k, b, seconds, stages, models, editor.canvas_size(doc), pictures)
            shot_warnings += said
        cast = b.get("characters") or []
        if not isinstance(cast, list) or len(cast) > 6:
            raise AssistantError(f"Beat {k}: characters is a list of up to 6")
        people = []
        for j, c in enumerate(cast, start=1):
            what = f"Beat {k}'s character {j}"
            ref = story_ref(what, c, doc, library, prompt_ok=False)
            if not ref:
                raise AssistantError(f"{what}: give {{asset}} or {{library}}")
            preset = c.get("preset") or None
            if preset not in (None, "slide_in", "bounce", "fade", "walk"):
                raise AssistantError(f"{what}: preset is slide_in, bounce, fade or walk")
            x = story_number(f"{what}'s x", c.get("x"), round(100 * j / (len(cast) + 1), 1), -50, 150)
            y = story_number(f"{what}'s y", c.get("y"), 62.0, -50, 150)
            path = None
            if c.get("to_x") is not None or c.get("to_y") is not None:
                path = (story_number(f"{what}'s to_x", c.get("to_x"), x, -50, 150),
                        story_number(f"{what}'s to_y", c.get("to_y"), y, -50, 150))
            rig = (library.get(ref["library"]) if ref.get("library") else doc["assets"].get(ref["asset"])) or {}
            names = c.get("poses") if c.get("poses") is not None else ([c["pose"]] if c.get("pose") else [])
            every = story_number(f"{what}'s pose_seconds", c.get("pose_seconds"), 0.5, 0.1, STORY_SECONDS[1])
            if names:
                if rig.get("kind") != "rig":
                    raise AssistantError(f"{what}: only a character rig has poses")
                pose_keys(what, names, every, rig, max(1, round(seconds * config.FPS)))   # (checked now, made below)
            mouth = None
            if c.get("speaks"):
                mouth = next((p["id"] for p in rig.get("parts") or [] if p.get("shapes")), None)
                if rig.get("kind") != "rig" or not mouth:
                    raise AssistantError(f"{what}: it has no mouth to speak with (a rig with a mouth part)")
            called = " ".join(str(c.get("name") or "").split())[:40]
            people.append(dict(ref, preset=preset, x=x, y=y, path=path, flip=bool(c.get("flip")),
                               scale=story_number(f"{what}'s scale", c.get("scale"), 45.0, 1, 400), poses=names,
                               every=every,
                               mouth=mouth, name=called or story_name(rig, ref.get("asset") or ref.get("library"))))
        transition = b.get("transition") or None
        if transition not in (None, *editor.EDITOR_TRANSITIONS):
            raise AssistantError(f"Beat {k}'s transition is one of {', '.join(editor.EDITOR_TRANSITIONS)}")
        camera = str(b.get("camera") or "")
        if camera and camera not in CAMERA_MOVES:
            raise AssistantError(f"Beat {k}'s camera is one of {', '.join(CAMERA_MOVES)}, or empty")
        said = ([{"speaker": "", "text": str(b["narration"]), "pause": 0.0, "what": f"Beat {k}'s narration"}]
                if str(b.get("narration") or "").strip() else [])
        raw = b.get("lines") or []
        if not isinstance(raw, list) or len(raw) > STORY_LINES:
            raise AssistantError(f"Beat {k}: lines is a list of up to {STORY_LINES} {{speaker, text}}")
        for j, line in enumerate(raw, start=1):
            text = str(line.get("text") or "") if isinstance(line, dict) else ""
            if not text.strip():
                raise AssistantError(f"Beat {k}'s line {j} needs its text ({{speaker, text}})")
            said.append({"speaker": line.get("speaker"), "text": text, "what": f"Beat {k}'s line {j}",
                         "pause": story_number(f"Beat {k}'s line {j}'s pause", line.get("pause"), 0, *STORY_PAUSE)})
        lines, carry = [], 0.0   # each line's words between its pause marks, with the silence before them
        for line in said:
            who = " ".join(str(line["speaker"] or "").split())
            key = speaker_key(who)
            chorus += key in SPEAKER_CHORUS
            carry += line["pause"]
            for words, pause in split_pauses(line["text"]):
                carry += pause
                if not words:
                    continue
                if len(words) > editor.NARRATION_MAX_CHARS:
                    raise AssistantError(f"{line['what']} is longer than {editor.NARRATION_MAX_CHARS:,} characters")
                lines.append({"speaker": None if key in SPEAKER_NARRATOR or key in SPEAKER_CHORUS else who,
                              "text": words, "pause": round(min(carry, STORY_PAUSE[1]), 2)})
                carry = 0.0
        plan.append({"seconds": seconds, "title": " ".join(str(b.get("title") or "").split())[:120],
                     "background": story_ref(f"Beat {k}'s background", b.get("background"), doc, library, True),
                     "transition": transition, "camera": camera, "characters": people, "lines": lines, "shot": shot})
    # Who says each line, by name (a picture's without its extension) or asset id: a character of the beat, else one
    # placed in another beat (off screen here), else one of the edit's
    placed = [(k, speaker_key(c["name"]), {r: c[r] for r in ("asset", "library") if c.get(r)})
              for k, p in enumerate(plan, start=1) for c in p["characters"]]
    for k, p in enumerate(plan, start=1):   # (a 3D beat's cast, by the names it gives them)
        for m in (p["shot"] or {}).get("cast") or []:
            model = had.get(m["model"], m["model"])
            placed.append((k, speaker_key(m["name"]), {"asset" if model in doc["assets"] else "library": model,
                                                       "called": m["name"]}))
    in_edit = {}
    for aid in editor.edit_characters(doc) + story_pictures(doc):
        in_edit.setdefault(speaker_key(doc["assets"][aid].get("name") or aid), {"asset": aid})
        in_edit.setdefault(aid.lower(), {"asset": aid})
    for k, p in enumerate(plan, start=1):
        for j, line in enumerate(p["lines"], start=1):
            if line["speaker"] is None:
                continue
            key = speaker_key(line["speaker"])
            here = [ref for b, n, ref in placed if b == k and n == key]
            if len({json.dumps(ref, sort_keys=True) for ref in here}) > 1:
                raise AssistantError(f"Beat {k}: two of its characters are called {line['speaker']!r}: give each a "
                                     "name of its own to say who speaks")
            ref = here[0] if here else next((ref for _, n, ref in placed if n == key), None) or in_edit.get(key)
            if ref is None:
                names = sorted({n for _, n, _ in placed} | {n for n in in_edit if n not in doc["assets"]})
                raise AssistantError(f"Beat {k}'s line {j}: no character is called {line['speaker']!r} (speakers: "
                                     f"{', '.join(names) or 'none: place or draw the character first'}; or empty "
                                     "for the narrator)")
            line["ref"] = ref
    speakers = {speaker_key(line["speaker"]) for p in plan for line in p["lines"] if line["speaker"]}
    stray = next((key for key in chosen if key not in speakers), None)
    if stray is not None:
        raise AssistantError(f"voices: no line is said by {stray!r} (speakers: {', '.join(sorted(speakers)) or 'none'})")
    warnings = []
    for k, p in enumerate(plan, start=1):   # (about how long the lines take to say, one after another)
        said = sum(len(line["text"]) for line in p["lines"]) / voice.CHARS_PER_SECOND + \
            sum(max(LINE_GAP, line["pause"]) if i else line["pause"] for i, line in enumerate(p["lines"]))
        if said > p["seconds"] + 0.5:
            warnings.append(f"Beat {k}'s lines take about {said:.0f} s to say, longer than its {p['seconds']:g} s: "
                            "the next beat's lines start after them. Lengthen the beat, or shorten its lines.")
    warnings += shot_warnings + story_jumps(plan)
    one_voice = {}   # a 3D character cast under several names: the names that speak
    for p in plan:
        for line in p["lines"]:
            if (line.get("ref") or {}).get("called"):
                model = line["ref"].get("asset") or line["ref"]["library"]
                one_voice.setdefault(model, {})[speaker_key(line["speaker"])] = line["ref"]["called"]
    for model, names in one_voice.items():
        if len(names) > 1:
            who = models[model]["name"]
            warnings.append(f"{' and '.join(names.values())} are one 3D character ({who}), which has one voice, so "
                            "they sound alike. For a voice each, the creator adds that character to the edit once "
                            "more (each copy has its own name and voice), and each is cast from its own.")
    # Then the library items and the music join the edit (each its own revision; Undo goes back past them)
    used = sorted({r["library"] for p in plan for r in [p["background"], *p["characters"]] if r.get("library")}
                  | {m["model"] for p in plan for m in (p["shot"] or {}).get("cast") or []
                     if m["model"] in library and m["model"] not in had})
    copied = {item: host.call("POST", f"/api/projects/{name}/editor/library", {"item": item})["asset"] for item in used}
    scenes = {}   # a 3D beat's number: its scene, kept beside the document (the layout's Undo takes it out again)
    for k, p in enumerate(plan, start=1):
        if p["shot"]:
            cast = [dict(m, model=copied.get(m["model"]) or had.get(m["model"], m["model"])) for m in p["shot"]["cast"]]
            try:
                scenes[k] = host.call("POST", f"/api/projects/{name}/editor/scene3d",
                                      {"shot": dict(p["shot"], cast=cast)})["asset"]
            except AssistantError:
                drop_scenes(host, name, scenes.values())
                raise
    music_asset = None
    if track:
        music_asset = host.call("POST", f"/api/projects/{name}/editor/media", {"name": music, "via": "assistant"},
                                files={"file": (track, music)})["asset"]
    # ... and the beats are laid out on the document as it is now
    for attempt in (1, 2):
        doc = host.call("GET", f"/api/projects/{name}/editor")["doc"]
        fps = config.FPS
        at = round(float(start) * fps) if isinstance(start, (int, float)) and not isinstance(start, bool) and start >= 0 \
            else max([c["start"] + c["len"] for c in doc["clips"]] or [0])
        first, clips, to_make, spans, shared = at, [], [], [], {}

        def new():
            return f"as{uuid.uuid4().hex[:8]}"

        def edit_id(ref):   # a character's asset in this edit (a library item's copy)
            return ref.get("asset") or copied[ref["library"]]

        # Each speaker's voice: the one chosen for it, else its own, else one given now that neither the narrator nor
        # another character uses
        narrator = voice.video_voice(config.PROJECTS_DIR / name)
        given, speaking, want = {}, [], {}
        for p in plan:
            for line in p["lines"]:
                if line.get("ref"):
                    aid = edit_id(line["ref"])
                    if aid not in speaking:
                        speaking.append(aid)
                    if speaker_key(line["speaker"]) in chosen:
                        want[aid] = chosen[speaker_key(line["speaker"])]
        for aid, value in want.items():
            a = doc["assets"][aid]
            a["voice"] = {"id": value, "name": voice.voice_name(value)}
            given[story_name(a, aid)] = voice.voice_label(voice.as_voice(value, voice.voice_name(value)))
        for aid in speaking:
            a = doc["assets"][aid]
            if not (a.get("voice") or {}).get("id"):
                taken = [x["voice"]["id"] for x in doc["assets"].values() if (x.get("voice") or {}).get("id")]
                picked = voice.pick_character_voice(narrator["id"], taken)
                if picked:
                    a["voice"] = {"id": picked["id"], "name": picked["name"]}
                    given[story_name(a, aid)] = voice.voice_label(picked)

        # A character with lines (in this storyboard, or already voiced in the edit) moves its mouth with those only
        voiced = set(speaking) | {a["speaker"] for a in doc["assets"].values() if a.get("speaker")}

        def span(aid, n):   # a clip no longer than its source
            return max(1, min(n, int(doc["assets"][aid].get("frames") or n)))

        for k, p in enumerate(plan, start=1):
            n = round(p["seconds"] * fps)
            spans.append({"beat": k, "start": assist_seconds(at), "end": assist_seconds(at + n),
                          **({"scene3d": scenes[k]} if k in scenes else {})})
            bg = p["background"]
            if bg.get("prompt") and bg.get("key") in shared:   # a place made once: placed here too
                also = {"at": assist_seconds(at), "len": p["seconds"], **({"camera": p["camera"]} if p["camera"] else {})}
                shared[bg["key"]]["options"].setdefault("place_also", []).append(also)
            elif bg.get("prompt"):
                called = (bg.get("key") or p["title"] or "")[:60]   # (its name in Project media and on the card)
                to_make.append({"action": "editor_generate", "scene": 0, "options": {
                    "kind": "still", "style": style, "prompt": bg["prompt"], "takes": 1, "place_at": assist_seconds(at),
                    "place_len": p["seconds"], **({"place_camera": p["camera"]} if p["camera"] else {}),
                    **({"name": called[:1].upper() + called[1:]} if called else {})}})
                if bg.get("key"):
                    shared[bg["key"]] = to_make[-1]
            elif bg:
                aid = bg.get("asset") or copied[bg["library"]]
                clips.append({"id": new(), "track": "bg", "asset": aid, "name": doc["assets"][aid].get("name") or "",
                              "start": at, "len": span(aid, n)})
                if p["camera"] and doc["assets"][aid].get("kind") == "image":
                    clips[-1]["kfs"] = camera_kfs(p["camera"], clips[-1]["len"])
                if p["transition"] and k > 1:   # (from the last beat's background)
                    clips[-1]["transition"] = {"effect": p["transition"], "frames": min(round(fps / 2), clips[-1]["len"])}
            for c in p["characters"]:
                aid = c.get("asset") or copied[c["library"]]
                m = span(aid, n)
                clip = {"id": new(), "track": "char", "asset": aid, "name": doc["assets"][aid].get("name") or "",
                        "start": at, "len": m, "x": c["x"], "y": c["y"], "scale": c["scale"], "preset": c["preset"],
                        "flip": c["flip"]}
                if c["path"]:   # across the beat, facing the way it goes
                    clip.update(face=True, kfs=[{"f": 0, "x": c["x"], "y": c["y"], "scale": c["scale"]},
                                                {"f": m, "x": c["path"][0], "y": c["path"][1], "scale": c["scale"]}])
                if c["poses"]:   # one pose held, several in turn, or each from its moment, easing into the next
                    clip["poses"] = [{x: v for x, v in key.items() if x != "held"} for key in
                                     pose_keys(f"Beat {k}'s {clip['name']}", c["poses"], c["every"], doc["assets"][aid], m)]
                own = next((q["id"] for q in doc["assets"][aid].get("parts") or [] if q.get("shapes")), None) \
                    if aid in voiced else None
                if own:   # its mouth moves with its own lines only
                    clip["mouth"] = {"part": own, "own": True}
                elif c["mouth"]:   # (it follows the narrator's lines under it, never another character's)
                    clip["mouth"] = {"part": c["mouth"]}
                clips.append(clip)
            if p["title"]:
                clips.append({"id": new(), "track": "title", "text": p["title"], "start": at, "len": n, "y": 14.0,
                              "preset": "fade"})
            for line in p["lines"]:   # each in its speaker's voice, placed after the line before it (in its beat)
                options = {"text": line["text"], "name": f"Beat {k}", "place_at": assist_seconds(at),
                           "place_len": p["seconds"], "captions": True}
                if line["pause"]:
                    options["place_pause"] = line["pause"]
                if line.get("ref"):
                    aid = edit_id(line["ref"])
                    who = line["ref"].get("called") or story_name(doc["assets"][aid], aid)   # (a 3D cast's name)
                    options.update(name=f"Beat {k} · {who}", speaker=aid)
                to_make.append({"action": "editor_narrate", "scene": 0, "options": options})
            if k in scenes:   # (after its lines: a mouth needs their timings, D7)
                to_make.append({"action": "editor_scene3d", "scene": 0, "options": {
                    "asset": scenes[k], "quality": "final", "place_at": assist_seconds(at)}})
            at += n
        plays = 0
        if music_asset:   # (played again, crossfading, while the layout is longer than the track: TASK-095)
            tune = music_clips(music_asset, music, int(doc["assets"][music_asset].get("frames") or 0), first, at, new)
            clips += tune
            plays = len(tune)
        doc["clips"] += clips
        try:
            saved = host.call("PUT", f"/api/projects/{name}/editor", {"doc": doc, "rev": doc["rev"], "keep": "assistant"})
        except AssistantError as e:
            if getattr(e, "status", None) == 409 and attempt == 1:
                continue   # the Editor saved meanwhile: the layout on its document
            drop_scenes(host, name, scenes.values())   # (the layout was not saved, so its 3D scenes go too)
            raise
        break
    what = (f"the edit: {len(plan)} beat(s) laid out from {assist_seconds(first)} to {assist_seconds(at)} s ("
            f"{len(clips)} clips" + (f", {len(scenes)} 3D shot{'' if len(scenes) == 1 else 's'} written" if scenes else "") +
            (f", {len(copied)} from the library" if copied else "") +
            (f", music “{music}”" if music_asset else "") +
            (f" played {plays} times to fill it" if plays > 1 else "") + ")")
    cid = record_change(name, "editor", what, before=before, after_rev=saved["doc"]["rev"],
                        **({"scenes3d": list(scenes.values())} if scenes else {}),
                        **({"to_make": to_make} if to_make else {}))   # (plan takes the paid steps by this id)
    voices = {"narrator": voice.voice_label(narrator)}
    for aid in speaking:   # who reads which lines
        a = saved["doc"]["assets"][aid]
        own = a.get("voice") or {}
        voices[story_name(a, aid)] = (voice.voice_label(voice.as_voice(own["id"], own.get("name"))) if own.get("id")
                                      else "the narrator's (no character voice to give: Settings, Character voices)")
    out = {"change": cid, "done": what, "editor_changed": name, "beats": spans, "voices": voices}
    if given:
        out["voices_given"] = given
    if chorus:
        out["chorus"] = (f"{chorus} line(s) said by all are read by the narrator, in one voice (the app has no chorus "
                         "of voices)")
    for value in dict.fromkeys(want.values()):
        if not voice.voice_ready(value):
            spoken = voice.as_voice(value)
            warnings.append(f"The voice {voice.voice_label(spoken)} cannot speak until "
                            + ("Kokoro is installed on this computer (Settings → Voice generation gives the commands)"
                               if voice.speaks_here(spoken["provider"]) else "its provider's key is set in .env"))
    if warnings:
        out["warnings"] = warnings
    if to_make:
        parts = math.ceil(len(to_make) / PLAN_STEPS)
        out["to_make"] = to_make
        out["next"] = (("Look at each 3D shot first (look_at_scene3d with its beat's scene3d id) and fix what is "
                        "wrong (scene3d with that id as asset). Then propose these with plan (lines and pictures "
                        "are paid; a render is free and takes time)" if scenes else "These are paid: propose them with plan")
                       + f", storyboard \"{cid}\" (and steps []), so they are exactly these" +
                       (f"; they are {len(to_make)} steps, so {parts} plans of up to {PLAN_STEPS}: part 1, then part 2 "
                        "once it has run, and so on" if parts > 1 else "") +
                       ". Each result is placed at its beat when its job finishes.")
    problems = (ed.get("setup") or {}).get("scene3d") or []
    if scenes and problems:
        out["cannot_render_yet"] = " ".join(problems)
    elif scenes:
        takes = sum(host.call("POST", f"/api/projects/{name}/estimate", {"action": "editor_scene3d", "asset": sid})["seconds"]
                    for sid in scenes.values())
        out["renders"] = (f"{len(scenes)} 3D shot{'' if len(scenes) == 1 else 's'} to render, {scene3d.minutes_text(takes)} "
                          "on this computer in all (free): say so before the plan")
    return out


def script_lines(text: str) -> list[dict]:
    """A beat's words as lines, each {speaker, text}: "Leo: Hello!" is Leo's line (a name of up to three capitalised
    words, or the narrator's or all's: "Narrator:", "All:"), a line without a name goes on with the line before it,
    and words before any name are the narrator's."""
    lines = []
    for raw in str(text or "").split("\n"):
        raw = raw.strip()
        if not raw:
            continue
        m = SPEAKER_LINE.match(raw)
        who = " ".join(m.group(1).split()) if m else ""
        key = speaker_key(who)
        if m and (key in SPEAKER_NARRATOR or key in SPEAKER_CHORUS
                  or len(who.split()) <= 3 and all(w[:1].isupper() for w in who.split())):
            lines.append({"speaker": who, "text": m.group(2).strip()})
        elif lines:
            lines[-1]["text"] += " " + raw
        else:
            lines.append({"speaker": "", "text": raw})
    return lines


def field_name(name) -> str:
    """A column's (or a JSON field's) name made plain: "Duration (s)" is duration_s, "aiPrompt" ai_prompt."""
    name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", str(name or ""))
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def md_table(text: str) -> list[list[str]]:
    """The first Markdown table in a text, row by row (its header first; the line under the header left out; <br>
    as a new line)."""
    rows = []
    for line in text.split("\n"):
        s = line.strip()
        if s.startswith("|"):
            cells = [re.sub(r"<br\s*/?>", "\n", c, flags=re.I).strip() for c in s.strip("|").split("|")]
            if not all(re.fullmatch(r":?-+:?", c) for c in cells if c):
                rows.append(cells)
        elif rows:
            break
    return rows


def story_rows(name: str, text: str) -> list[dict]:
    """A storyboard file's beats, each {field: value} with its fields' names made plain (field_name): a CSV or TSV
    table's rows under its header, a JSON list of objects (or an object's first list of objects: its scenes), or a
    Markdown table's rows. Raises json.JSONDecodeError or csv.Error for a file that does not read as its kind."""
    suffix = Path(name).suffix.lower()
    if suffix == ".json":
        data = json.loads(text)
        if isinstance(data, dict):
            data = next((data[k] for k in ("beats", "scenes", "storyboard", "shots", "rows", "panels")
                         if isinstance(data.get(k), list)), None) or next(
                (v for v in data.values() if isinstance(v, list) and v and all(isinstance(x, dict) for x in v)), None)
        if not isinstance(data, list) or not data or not all(isinstance(x, dict) for x in data):
            raise AssistantError(f"{name} has no list of beats: a list of objects, or an object with one (scenes: "
                                 "[{...}, ...])")
        return [{field_name(k): v for k, v in x.items()} for x in data]
    if suffix in (".csv", ".tsv"):
        rows = list(csv.reader(io.StringIO(text), delimiter="\t" if suffix == ".tsv" else ",", strict=True))
    else:
        rows = md_table(text)
    rows = [r for r in rows if any(str(c).strip() for c in r)]
    if len(rows) < 2:
        raise AssistantError(f"{name} has no table of beats: attach the storyboard as a .csv or .json file, or a "
                             "Markdown table (a header row, then a row for each beat)")
    head = [field_name(h) for h in rows[0]]
    return [{h: c for h, c in zip(head, r) if h} for r in rows[1:]]


def story_field(row: dict, field: str) -> tuple[str | None, object]:
    """The column a row gives for one of STORY_FIELDS, and its value; (None, None) when it gives none."""
    for k in STORY_FIELDS[field]:
        if row.get(k) not in (None, "", [], {}):
            return k, row[k]
    return None, None


def row_lines(row: dict) -> tuple[list[dict], list[str]]:
    """A row's lines from each column of what is said, in turn ("Leo: ..." lines, or a JSON list of {speaker, text});
    and those columns."""
    keys = [k for k in STORY_SAID if row.get(k) not in (None, "", [])] or \
        [k for k in ("text",) if row.get(k) not in (None, "", [])]
    lines = []
    for k in keys:
        v = row[k]
        if isinstance(v, list) and all(isinstance(x, dict) for x in v):
            for x in v:
                who = next((x[f] for f in ("speaker", "character", "name", "who", "role") if x.get(f)), "")
                words = next((x[f] for f in ("text", "line", "says", "dialogue", "words") if x.get(f)), "")
                if str(words).strip():
                    lines.append({"speaker": " ".join(str(who).split()), "text": str(words)})
        else:
            lines += script_lines("\n".join(map(str, v)) if isinstance(v, list) else str(v))
    return lines, keys


def story_secs(value) -> float | None:
    """Seconds as a storyboard writes them: 15, "15", "15 s", "15 seconds", "0:15" or "1:02:30"; None for none."""
    if isinstance(value, bool) or value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value) if value >= 0 else None
    s = str(value).strip().lower()
    m = re.fullmatch(r"(?:(\d+):)?(\d+):(\d+(?:\.\d+)?)", s)
    if m:
        return int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:s|sec|secs|second|seconds)?\.?", s)
    return float(m.group(1)) if m else None


@assist_tool("storyboard_file", "Lay out a storyboard the creator attached (a .csv or .tsv table, a .json list of "
             "scenes, or a Markdown table) in the Editor as storyboard does, without retyping it: each row is a "
             "beat. Its columns are read by their names: the beat's length (duration_seconds, duration; else up to "
             "the next row's start_seconds; else as long as its words take), what is said (narration, dialogue, "
             "script: \"Leo: ...\" lines are Leo's, \"Narrator:\" or no name the narrator's, a line without a name "
             "goes on with the one before; \"All:\" is read by the narrator; \"[Pause 3 seconds]\" is a silence), the "
             "background (reference_asset, location: a picture of the edit with that name, else generated from "
             "ai_prompt or prompt, else from visual; rows with the same place share one), the camera (camera_motion: "
             "push-in, pull back, pan, tilt) and the title (shown only with titles). Every line is read in its "
             "speaker's voice: a character of the edit (a picture's name without its extension: Leo.png is Leo) or, "
             "with show_speakers, of the library. With show_speakers each beat shows its speakers (and the "
             "characters its visual names) in front of its background, each in a place of its own across the frame "
             "(cast places one otherwise). When characters are placed on top, give backgrounds a prompt of the place "
             "alone for each place (nobody in it), as the file's prompts may draw the characters too. The result is "
             "storyboard's, with what was read.",
             {"project": PROJECT_PROP,
              "attachment": {"type": "string", "description": "The attached file's id (a…), from the note before "
                                                              "its text"},
              "show_speakers": {"type": "boolean", "description": "Place each beat's characters in front of its "
                                                                  "background"},
              "cast": {"type": "array", "items": {"type": "object"}, "description": "Characters placed otherwise, "
                       "each {speaker, and any of asset or library (another picture for it), x, y, scale, flip}; [] "
                       "for the defaults"},
              "voices": STORY_VOICES,
              "backgrounds": {"type": "array", "items": {"type": "object"}, "description": "Backgrounds instead of "
                              "the file's: each {key (a place as the file names it) or beat (a row's number from 1), "
                              "and prompt, asset or library}; [] for the file's"},
              "share_backgrounds": {"type": "boolean", "description": "Rows with the same place share one "
                                    "background, made once (true), or each row's is made from its own prompt (false)"},
              "titles": {"type": "boolean", "description": "Show each row's title on screen during its beat"},
              "music": {"type": "string", "description": "A track's name from library_items, or empty"},
              "style": STORY_STYLE,
              "start": {"type": "number", "description": "Where the first beat starts (seconds); omit to start "
                                                         "after what the edit has"}},
             kind="edit", says="Laying out the attached storyboard")
def tool_storyboard_file(host, slug, project, attachment, show_speakers=False, cast=None, voices=None,
                         backgrounds=None, share_backgrounds=True, titles=False, music="", style="", start=None):
    from . import editor, voice
    name = tool_project(host, slug, project)
    turn = _assist_turn.get() or {}
    a, path = attachment_file(turn.get("slug"), turn.get("tid"), attachment)
    if a.get("kind") != "text":
        raise AssistantError(f"{a['name']} is a picture: storyboard_file lays out a storyboard attached as a .csv, "
                             ".tsv or .json file, or a Markdown table")
    try:
        rows = story_rows(a["name"], path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, csv.Error) as e:
        raise AssistantError(f"{a['name']} does not read as a storyboard ({e})") from None
    if len(rows) > STORY_BEATS:
        raise AssistantError(f"{a['name']} has {len(rows)} beats: a storyboard lays out up to {STORY_BEATS} at a "
                             "time, so split the file in two and lay out the second after the first")
    doc = host.call("GET", f"/api/projects/{name}/editor").get("doc")
    if not doc:
        raise AssistantError(f"{name} has no edit yet: import_to_editor or the Editor tab starts one")
    library = host.call("GET", "/api/library").get("items") or []
    # What each row says, and in which columns
    info, columns, said_cols, seen = [], {}, [], []
    for row in rows:
        lines, keys = row_lines(row)
        said_cols += [k for k in keys if k not in said_cols]
        r = {"lines": lines}
        for field in STORY_FIELDS:
            col, value = story_field(row, field)
            if col:
                columns.setdefault(field, col)
            r[field] = value
        info.append(r)
        seen += [c for c in row if c not in seen]
    if not said_cols and not any(columns.get(f) for f in ("prompt", "visual", "key")):
        raise AssistantError(f"{a['name']} has none of the columns a storyboard is read by (narration, dialogue, "
                             f"ai_prompt, visual, reference_asset, …): its columns are {', '.join(seen[:12])}")
    estimated = []
    for k, r in enumerate(info, start=1):   # each beat's length: given, else up to the next start, else its words'
        secs = story_secs(r["seconds"])
        if secs is None and r["seconds"] not in (None, ""):
            raise AssistantError(f"Beat {k}'s length {str(r['seconds'])[:20]!r} is not a number of seconds")
        if secs is None:
            here = story_secs(r["start"])
            after = story_secs(info[k]["start"]) if k < len(info) else None
            if here is not None and after is not None and after > here:
                secs = after - here
            else:
                parts = [p for line in r["lines"] for p in split_pauses(line["text"])]
                said = (sum(len(w) for w, _ in parts) / voice.CHARS_PER_SECOND + sum(p for _, p in parts)
                        + LINE_GAP * len(parts))
                secs = max(2, math.ceil(said + 1))
                estimated.append(k)
        if secs > STORY_SECONDS[1]:
            raise AssistantError(f"Beat {k} is {secs:g} s long: a beat is at most {STORY_SECONDS[1]} s, so split it "
                                 "into two rows")
        r["secs"] = round(max(float(STORY_SECONDS[0]), secs), 2)
    # Who speaks (in the order they first do), and the picture of each
    overrides = {}
    for j, c in enumerate(cast or [], start=1):
        if not isinstance(c, dict) or not str(c.get("speaker") or "").strip():
            raise AssistantError(f"cast[{j}] is {{speaker, and any of asset, library, x, y, scale, flip}}")
        overrides[speaker_key(c["speaker"])] = c
    names = {}   # a character's key: its name as the file writes it
    for r in info:
        for line in r["lines"]:
            key = speaker_key(line["speaker"])
            if key not in SPEAKER_NARRATOR and key not in SPEAKER_CHORUS:
                names.setdefault(key, " ".join(str(line["speaker"]).split()))
    for key, c in overrides.items():
        names.setdefault(key, " ".join(str(c["speaker"]).split()))
    pictures = list(dict.fromkeys(editor.edit_characters(doc) + story_pictures(doc)))
    refs, missing = {}, []
    for key, shown in names.items():
        c = overrides.get(key) or {}
        ref = {f: str(c[f]) for f in ("asset", "library") if c.get(f)} or next(
            ({"asset": aid} for aid in pictures if speaker_key(doc["assets"][aid].get("name")) == key), None)
        if not ref and show_speakers:
            ref = next(({"library": it["id"]} for it in library
                        if it.get("kind") in ("character", "rig") and speaker_key(it.get("name")) == key), None)
        if ref:
            refs[key] = ref
        else:
            missing.append(shown)
    if missing:
        raise AssistantError(f"No character is called {', '.join(missing)} in this edit" +
                             (" or the library" if show_speakers else "") + ", so nobody can say their lines: "
                             "attach each one's picture (a PNG with a transparent background, named as the file "
                             "names it: Leo.png) and keep it in the Editor's media (save_attachment, place editor), "
                             "draw it (draw_character), or name a picture for it in cast; then lay the file out again")
    say_as = {}   # without show_speakers, a speaker whose picture has another name is named by its asset id
    for key, ref in refs.items():
        if not show_speakers and ref.get("asset") and speaker_key(doc["assets"].get(ref["asset"], {}).get("name")) != key:
            say_as[key] = ref["asset"]
    # The backgrounds: one given instead, else a picture of the edit named as the place, else the row's prompt
    by_key, by_beat = {}, {}
    for j, g in enumerate(backgrounds or [], start=1):
        ref = {f: g[f] for f in ("prompt", "asset", "library") if g.get(f)} if isinstance(g, dict) else {}
        if len(ref) != 1:
            raise AssistantError(f"backgrounds[{j}] gives one of prompt, asset or library, for a key or a beat")
        if g.get("beat"):
            if isinstance(g["beat"], bool) or not isinstance(g["beat"], int) or not 1 <= g["beat"] <= len(info):
                raise AssistantError(f"backgrounds[{j}]: beat is a row's number, 1 to {len(info)}")
            by_beat[g["beat"]] = ref
        elif speaker_key(g.get("key")):
            by_key[speaker_key(g["key"])] = ref
        else:
            raise AssistantError(f"backgrounds[{j}] names its key (a place as the file names it) or beat (a row's "
                                 "number)")
    places = list(dict.fromkeys(speaker_key(r["key"]) for r in info if speaker_key(r["key"])))
    stray = next((key for key in by_key if key not in places), None)
    if stray is not None:
        raise AssistantError(f"backgrounds: no beat's place is {stray!r} (the file's places: "
                             f"{', '.join(places) or 'none: give beat numbers'})")
    media = {}
    for aid, x in doc["assets"].items():
        if x.get("kind") in ("image", "video") and x.get("name"):
            media.setdefault(speaker_key(x["name"]), aid)
    slot = {key: i for i, key in enumerate(names)}
    beats, behind = [], {}
    for k, r in enumerate(info, start=1):
        place = speaker_key(r["key"])
        bg = by_beat.get(k) or (by_key.get(place) if place else None)
        if bg is None and place and place in media:
            bg = {"asset": media[place]}
        if bg is None:
            text = " ".join(str(r["prompt"] or r["visual"] or "").split())
            bg = {"prompt": text} if text else {}
        bg = dict(bg)
        if bg.get("prompt") and share_backgrounds and place and k not in by_beat:
            bg["key"] = place
            behind.setdefault(place, []).append(k)
        here = []
        for line in r["lines"]:
            key = speaker_key(line["speaker"])
            here += list(names) if key in SPEAKER_CHORUS else [key] if key in names else []
        here += [key for key, shown in names.items() if re.search(rf"\b{re.escape(shown)}\b", str(r["visual"] or ""), re.I)]
        people = []
        for key in sorted(set(here), key=slot.get) if show_speakers else []:
            c = overrides.get(key) or {}
            people.append(dict(refs[key], name=names[key], flip=bool(c.get("flip")),
                               x=c["x"] if c.get("x") is not None else round(100 * (slot[key] + 1) / (len(names) + 1), 1),
                               y=c["y"] if c.get("y") is not None else 62.0,
                               scale=c["scale"] if c.get("scale") is not None else 45.0))
        beats.append({"seconds": r["secs"], "title": str(r["title"] or "") if titles else "", "background": bg,
                      "camera": camera_move(r["camera"]), "characters": people,
                      "lines": [{"speaker": say_as.get(speaker_key(line["speaker"]), line["speaker"]), "text": line["text"]}
                                for line in r["lines"]]})
    chosen = [dict(v, speaker=say_as.get(speaker_key(v.get("speaker")), v.get("speaker"))) if isinstance(v, dict) else v
              for v in voices or []]
    out = tool_storyboard(host, slug, name, beats, music, style, start, chosen)
    read = {"file": a["name"], "beats": len(info), "seconds": round(sum(r["secs"] for r in info), 2),
            "columns": dict(columns, **({"said": ", ".join(said_cols)} if said_cols else {})),
            "speakers": list(names.values())}
    if estimated:
        read["estimated"] = (f"beat(s) {', '.join(map(str, estimated))} give no length, so each lasts as long as its "
                             "words take")
    shared = {p: b for p, b in behind.items() if len(b) > 1}
    if shared:
        read["shared"] = {p: f"one background behind beats {', '.join(map(str, b))}" for p, b in shared.items()}
    unused = [c for c in seen if c not in set(columns.values()) | set(said_cols) | set(STORY_SKIP)]
    if unused:
        read["not_used"] = unused
    out["read"] = read
    return out


DRAW_VOICES = (("Lively_Girl", "young lively girl"), ("Exuberant_Girl", "young bubbly girl"),
               ("Sweet_Girl_2", "young sweet girl"), ("Lovely_Girl", "young girl"), ("Decent_Boy", "young boy"),
               ("Young_Knight", "young man, brave"), ("Casual_Guy", "relaxed man"), ("Friendly_Person", "friendly"),
               ("Patient_Man", "kind older man"), ("Wise_Woman", "wise older woman"), ("Calm_Woman", "calm woman"),
               ("Deep_Voice_Man", "deep man: a bear, a giant"), ("Imposing_Manner", "grand, a king"),
               ("Elegant_Man", "elegant man"), ("Determined_Man", "determined man"), ("Abbess", "solemn woman"),
               ("Inspirational_girl", "earnest young woman"))   # (MiniMax's voices, as draw_character offers them)
DRAW_HELP = ("Each shape is {type, ...}: ellipse (cx, cy, rx, ry), circle (cx, cy, r), rect (x, y, w, h, r: the "
             "corners' radius), polygon (points: [[x, y], ...]) or line (points: an open stroke); with fill (#rrggbb, "
             "#rrggbbaa or a name), stroke and width (an outline), smooth (a curve through a polygon's or line's "
             "points) and rotate (degrees about its centre). x grows right and y down, in the drawing's units.")


@assist_tool("draw_character", "Draw a cartoon character yourself, in simple shapes, into the video's Editor as a "
             "character rig (free beyond this answer; it is also kept in the library for any video). Parts go from "
             "back to front; each turns about its pivot and follows its parent, one part can be the mouth (its own "
             "shapes closed, and its small, open and round shapes), and poses turn (rot, degrees clockwise) and move "
             "(dx, dy) parts, and its voice. Then place it with storyboard (its pose, poses and lines). " + DRAW_HELP,
             {"project": PROJECT_PROP,
              "name": {"type": "string", "description": "The character's name"},
              "width": {"type": "number", "description": "The drawing's width in its own units, 50 to 4000 (600 "
                                                         "suits a standing character)"},
              "height": {"type": "number", "description": "Its height, 50 to 4000 (800 for a standing character)"},
              "parts": {"type": "array", "description": "1 to 24 parts, from back to front", "items": {
                  "type": "object", "properties": {
                      "name": {"type": "string", "description": "Its own name: body, head, left arm, ..."},
                      "shapes": {"type": "array", "items": {"type": "object"}, "description": DRAW_HELP},
                      "pivot": {"type": "array", "items": {"type": "number"},
                                "description": "[x, y] it turns about (a shoulder, a hip, the neck); default its centre"},
                      "parent": {"type": "string", "description": "The part it follows (an arm follows the body)"},
                      "mouth": {"type": "object", "description": "For the part that speaks: {small, open, round}, each "
                                "a list of shapes in the same place (its own shapes are the closed mouth)"}},
                  "required": ["name", "shapes"]}},
              "poses": {"type": "object", "description": "Named poses, {pose: {part: {rot, dx, dy}}}: wave, step_a, "
                                                         "step_b, cheer, ..."},
              "voice": {"type": "string", "description": "The voice it speaks in, one no other character or the "
                        "narrator has: minimax:<id> (MiniMax, through fal.ai: " + "; ".join(
                            f"{vid} {about}" for vid, about in DRAW_VOICES) + "), kokoro:<id> (af_ and bf_ female, "
                        "am_ and bm_ male), or empty to be given one"}},
             kind="edit", says=lambda a: f"Drawing {a.get('name') or 'a character'}")
def tool_draw_character(host, slug, project, parts, name="", width=600, height=800, poses=None, voice=""):
    name_ = tool_project(host, slug, project)
    edit_guard(name_, editor=True)
    doc = host.call("GET", f"/api/projects/{name_}/editor").get("doc")
    if not doc:
        raise AssistantError(f"{name_} has no edit yet: import_to_editor or the Editor tab starts one")
    before = json.loads(json.dumps(doc))
    from . import voice as voices
    out = host.call("POST", f"/api/projects/{name_}/editor/draw", {"drawing": {
        "name": name, "width": width, "height": height, "parts": parts, "poses": poses or {}, "voice": voice or ""}})
    rig = out["doc"]["assets"][out["asset"]]
    sound = rig.get("voice") or {}
    label = voices.voice_label(voices.as_voice(sound["id"], sound.get("name"))) if sound.get("id") else None
    what = (f"the edit: {rig['name']} drawn ({len(rig['parts'])} parts"
            + (f", poses {', '.join(rig['poses'])}" if rig["poses"] else "") + (f", voice {label}" if label else "") + ")")
    cid = record_change(name_, "editor", what, before=before, after_rev=out["doc"]["rev"])
    return {"change": cid, "done": what, "editor_changed": name_, "asset": out["asset"], "library": out.get("library"),
            "poses": list(rig["poses"]), "speaks": any(p.get("shapes") for p in rig["parts"]),
            "voice": label or "none (no voice to give: it speaks in the narrator's)",
            "next": "Place it with storyboard: {asset} in this video, or {library} in any video; its lines are read "
                    "in its voice."}


def story_place(data: dict) -> tuple[dict, dict | None]:
    """A job's request without where its result goes (kept apart: the job's route does not take it)."""
    place = {k: data.pop(k) for k in STORY_PLACE if k in data}
    if not place:
        return data, None
    if data.get("action") not in STORY_PLACED:
        raise AssistantError("place_at is for editor_narrate, editor_generate and editor_scene3d")
    if data.get("kind") == "character":
        raise AssistantError("A character made with AI is not placed by its job: once it is made, storyboard or "
                             "storyboard_file places it by its name")
    at = place.get("place_at")
    if isinstance(at, bool) or not isinstance(at, (int, float)) or at < 0:
        raise AssistantError("place_at is the time in seconds where the result goes on the timeline")
    if data["action"] == "editor_scene3d":   # (its clip, whole: the scene's own asset, as long as the shot)
        if set(place) != {"place_at"}:
            raise AssistantError("A 3D scene's render takes place_at only: its clip goes on Background, as long as the shot")
        data["at"] = float(at)   # (the render reads the lines said there: its cast's mouths follow them, D7)
        return data, {"place_at": float(at), "asset": str(data.get("asset") or "")}
    if place.get("place_len") is not None:
        place["place_len"] = story_number("place_len", place["place_len"], 5, *STORY_SECONDS)
    narrate = data["action"] == "editor_narrate"
    if place.get("place_pause") is not None:   # (a narration: the silence after the line before it)
        if not narrate:
            raise AssistantError("place_pause is for editor_narrate")
        place["place_pause"] = story_number("place_pause", place["place_pause"], 0, *STORY_PAUSE)
    if place.get("place_camera"):   # (a still: the camera's move over it)
        if narrate or place["place_camera"] not in CAMERA_MOVES:
            raise AssistantError(f"place_camera is for editor_generate: one of {', '.join(CAMERA_MOVES)}")
    if place.get("place_also") is not None:   # (a still: the same picture behind more beats)
        also = place["place_also"]
        if narrate or not isinstance(also, list) or len(also) > STORY_BEATS:
            raise AssistantError(f"place_also is for editor_generate: a list of up to {STORY_BEATS} {{at, len, camera}}")
        clean = []
        for s in also:
            when = s.get("at") if isinstance(s, dict) else None
            if isinstance(when, bool) or not isinstance(when, (int, float)) or when < 0:
                raise AssistantError("place_also's at is the time in seconds where the picture goes again")
            if s.get("camera") and s["camera"] not in CAMERA_MOVES:
                raise AssistantError(f"place_also's camera is one of {', '.join(CAMERA_MOVES)}")
            clean.append({"at": float(when), "len": story_number("place_also's len", s.get("len"), 5, *STORY_SECONDS),
                          **({"camera": s["camera"]} if s.get("camera") else {})})
        place["place_also"] = clean
    place["captions"] = bool(place.get("captions"))
    return data, place


def place_note(action: str, place: dict, layer: bool = False) -> str:
    """Where the card says the result will go (a 3D shot with no place: a layer, on Characters)."""
    at = f"{float(place['place_at']):g} s"
    if action == "editor_narrate":
        pause = place.get("place_pause")
        return (f"Then placed on Narration at {at}" + (f", {pause:g} s after the line before it" if pause else "")
                + (", with its captions" if place.get("captions") else ""))
    also = [f"{s['at']:g}" for s in place.get("place_also") or []]
    return (f"Then placed on {'Characters, over the Background,' if layer else 'Background'} at {at}" + (f" for {float(place['place_len']):g} s" if place.get("place_len") else "")
            + (f", and again at {', '.join(also)} s" if also else ""))


def align_cues(align: dict) -> list[tuple[float, float, str]]:
    """Caption cues from a narration's character timings ({characters, start, end}): its words, grouped as the
    captions of an imported sound are."""
    from . import voice
    chars, starts = align.get("characters") or [], align.get("start") or []
    ends = align.get("end") or starts
    words, cur, first, last = [], "", 0.0, 0.0
    for ch, s, e in zip(chars, starts, ends):
        if str(ch).isspace():
            if cur:
                words.append({"type": "word", "text": cur, "start": first, "end": last})
            cur = ""
            continue
        if not cur:
            first = float(s)
        cur, last = cur + str(ch), float(e)
    if cur:
        words.append({"type": "word", "text": cur, "start": first, "end": last})
    return voice.stt_cues({"words": words})


def place_result(host, name: str, job_id: str, place: dict) -> dict:
    """A finished Editor job's result put where the storyboard wanted it: a narration on Narration after the line
    before it in its beat (and its pause), with captions from its word timings when asked; a generated still on
    Background for its beat (and the other beats that share it), the camera moving over it. What the outcome
    reports."""
    try:
        for attempt in (1, 2):
            doc, cut = host.call("GET", f"/api/projects/{name}/editor").get("doc") or {}, None
            aid = place.get("asset") or next((k for k, a in (doc.get("assets") or {}).items()
                                              if ((a.get("prov") or {}).get("ai") or {}).get("job") == job_id), None)
            if not aid or aid not in (doc.get("assets") or {}):
                raise AssistantError("its result is not in the Editor's media")
            a, fps = doc["assets"][aid], config.FPS
            if place.get("asset") and any(c.get("asset") == aid for c in doc["clips"]):   # (a 3D scene rendered again)
                return {"placed": f"“{a.get('name') or aid}” is on the timeline already: its clip there shows this render"}
            at = round(float(place.get("place_at") or 0) * fps)
            clips, captions = [], []
            if a.get("kind") == "audio":   # after the last line already said in its beat (a pause kept free)
                n = max(1, int(a.get("frames") or fps))
                pause = round(float(place.get("place_pause") or 0) * fps)
                gap = max(round(LINE_GAP * fps), pause)
                window = round(float(place["place_len"]) * fps) if place.get("place_len") else n
                nar = [c for c in doc["clips"] if c["track"] == "nar"]
                ends = [c["start"] + c["len"] for c in nar if c["start"] < at + window and at < c["start"] + c["len"]]
                at = max(ends) + gap if ends else at + pause
                moved = True
                while moved:   # (and clear of any other narration)
                    moved = False
                    for c in nar:
                        if c["start"] < at + n and at < c["start"] + c["len"]:
                            at, moved = c["start"] + c["len"] + gap, True
                clip = {"id": f"as{uuid.uuid4().hex[:8]}", "asset": aid, "name": a.get("name") or "", "start": at,
                        "track": "nar", "len": n}
                clips.append(clip)
                align = config.PROJECTS_DIR / name / a["align"] if a.get("align") else None
                if place.get("captions") and align and align.is_file():
                    for s, e, text in align_cues(common.load_json(align)):
                        first, last = at + round(s * fps), min(at + clip["len"], at + round(e * fps))
                        if last > first:
                            captions.append({"id": f"as{uuid.uuid4().hex[:8]}", "track": "cap", "text": text,
                                             "start": first, "len": last - first, "link": clip["id"]})
            else:
                whole = int(a.get("frames") or 0) / fps if place.get("asset") else 0   # (a 3D scene: all of its clip)
                track = "char" if a.get("kind") == "video" and a.get("alpha") else "bg"   # (a 3D shot with no place: a layer, over the Background)
                for c in doc["clips"] if place.get("asset") else []:   # the shot before, lengthened to its last line, ends here
                    kept = scene3d.read_scene3d(config.PROJECTS_DIR / name, c.get("asset")) \
                        if c["track"] == track and c["start"] < at < c["start"] + c["len"] else None
                    # (only a tail its lines gave it: a clip laid over this time on purpose is left alone)
                    if kept and c["start"] - int(c.get("in") or 0) + scene3d.frame_at(kept["shot"]["seconds"], fps) - 1 <= at:
                        c["len"], cut = at - c["start"], doc["assets"][c["asset"]].get("name") or c["asset"]
                spans = [(at, float(place.get("place_len") or whole or 5), place.get("place_camera") or "")] + \
                    [(round(float(s["at"]) * fps), float(s["len"]), s.get("camera") or "") for s in place.get("place_also") or []]
                for start, seconds, move in spans:
                    want = round(seconds * fps)   # (a clip no longer than its source)
                    clip = {"id": f"as{uuid.uuid4().hex[:8]}", "asset": aid, "name": a.get("name") or "",
                            "start": start, "track": track, "len": max(1, min(want, int(a.get("frames") or want)))}
                    if track == "char":
                        clip.update(scene3d.LAYER_POSE)
                    if move and a.get("kind") == "image":
                        clip["kfs"] = camera_kfs(move, clip["len"])
                    clips.append(clip)
            doc["clips"] += clips + captions
            covered = cover_line(doc, clips[0], lambda: f"as{uuid.uuid4().hex[:8]}") if clips[0]["track"] == "nar" \
                else None
            try:
                host.call("PUT", f"/api/projects/{name}/editor", {"doc": doc, "rev": doc["rev"], "keep": "assistant"})
            except AssistantError as e:
                if getattr(e, "status", None) == 409 and attempt == 1:
                    continue
                raise
            clip = clips[0]
            where = {"nar": "Narration", "char": "Characters, over what is on Background there"}.get(clip["track"], "Background")
            again = [assist_seconds(c["start"]) for c in clips[1:]]
            return {"placed": f"“{clip['name'] or aid}” placed at {assist_seconds(clip['start'])} s on {where}"
                              + (f", and again at {', '.join(f'{s:g}' for s in again)} s" if again else "")
                              + (f", with {len(captions)} caption{'' if len(captions) == 1 else 's'}" if captions else "")
                              + (f"; it ran past the end, so the pictures and music there now last to {covered:g} s"
                                 if covered else "")
                              + (f"; “{cut}” before it, which lasted until its last line, now ends there" if cut else ""),
                    "editor_changed": name}
        raise AssistantError("the edit kept changing")
    except AssistantError as e:
        return {"not_placed": f"The result was made but not placed ({e}): it is in the Editor's media."}


MUSIC_CROSSFADE = 2.0   # seconds a music track crossfades into itself when it plays again to fill a layout
END_TAIL = 0.5          # seconds the pictures stay on after a line that ran past them


def music_clips(aid: str, name: str, frames: int, first: int, last: int, new, vol=None) -> list[dict]:
    """Music from frame first to last (TASK-095): the track, then again from its start as often as it takes, each
    copy crossfading into the next over MUSIC_CROSSFADE; the last one fades out."""
    from . import editor
    fps = config.FPS
    frames = frames or (last - first)
    x = min(round(MUSIC_CROSSFADE * fps), editor.MAX_FADE)
    if frames <= 3 * x:   # (a track too short to crossfade: one after another)
        x = 0
    out, at = [], first
    while at < last and len(out) < 100:
        length = min(frames, last - at)
        clip = {"id": new(), "track": "mus", "asset": aid, "name": name, "start": at, "len": length,
                **({"vol": vol} if vol is not None else {})}
        if out:
            out[-1]["fade_out"] = x
            clip["fade_in"] = min(x, length // 2)
        out.append(clip)
        if at + length >= last:
            break
        at += length - x
    if out:
        out[-1]["fade_out"] = min(fps, out[-1]["len"] // 2, editor.MAX_FADE)
    return out


def cover_line(doc: dict, line: dict, new) -> float | None:
    """A line placed by a storyboard that runs past the end of the edit's pictures (TASK-095): the clips that end
    there (the last beat's background, characters and title, and the music) last until it ends, plus END_TAIL. A
    clip can't run past its source (a video background); the music plays again from its start, crossfading. The
    new end in seconds, or None when the line ends in time."""
    from . import editor
    fps = config.FPS
    ends = [c["start"] + c["len"] for c in doc["clips"] if c["track"] in editor.PICTURE_TRACKS]
    stop = line["start"] + line["len"]
    if not ends or not line["start"] < max(ends) < stop:
        return None
    end, want, more = max(ends), stop + round(END_TAIL * fps), []
    for c in doc["clips"]:
        if c["track"] not in (*editor.PICTURE_TRACKS, "mus") or c["start"] + c["len"] != end:
            continue
        a = doc["assets"].get(c.get("asset") or "") or {}
        room = int(a["frames"]) - int(c.get("in") or 0) if a.get("frames") else None
        c["len"] = max(c["len"], want - c["start"] if room is None else min(want - c["start"], room))
        if c["track"] == "mus" and c["start"] + c["len"] < want and a.get("frames"):
            x = min(round(MUSIC_CROSSFADE * fps), editor.MAX_FADE, c["len"] // 2)
            c["fade_out"] = x
            tune = music_clips(c["asset"], c.get("name") or "", int(a["frames"]), c["start"] + c["len"] - x, want,
                               new, c.get("vol"))
            if tune:
                tune[0]["fade_in"] = min(x, tune[0]["len"] // 2)
            more += tune
    doc["clips"] += more
    return assist_seconds(want)


def apply_ops(doc: dict, ops: list) -> list[str]:
    """The Editor operations of FR-A19 applied to the document (a copy); what each did. The save validates the
    result as the Editor's own saves are."""
    from . import editor
    if not isinstance(ops, list) or not ops:
        raise AssistantError("Give at least one operation")
    done, removed, gone, where = [], [], set(), None   # (removals are summed up where the first one was)

    def drop(c):   # a clip out of the edit; a narration takes its captions, and a mouth following it lets go
        nonlocal where
        if where is None:
            where = len(done)
        doc["clips"].remove(c)
        gone.add(c["id"])
        removed.append((c["track"], c.get("name") or c.get("text") or c["id"]))
        if c["track"] == "nar":
            for k2 in [k2 for k2 in doc["clips"] if k2.get("link") == c["id"]]:
                doc["clips"].remove(k2)
                gone.add(k2["id"])
                removed.append(("cap", k2.get("text") or k2["id"]))
            for k2 in doc["clips"]:
                if (k2.get("mouth") or {}).get("nar") == c["id"]:
                    k2["mouth"] = {"part": k2["mouth"]["part"]}

    for k, op in enumerate(ops, start=1):
        if not isinstance(op, dict) or op.get("op") not in ASSIST_OPS:
            raise AssistantError(f"Operation {k}: op must be one of {', '.join(ASSIST_OPS)}")
        kind = op["op"]
        if kind == "remove" and op.get("clips") is not None:
            ids = op["clips"]
            if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
                raise AssistantError("remove: clips is a list of clip ids (editor_summary lists them)")
            for cid in ids:
                c = next((c for c in doc["clips"] if c["id"] == cid), None)
                if c is not None:
                    drop(c)
                elif cid not in gone:   # (a caption already gone with its narration is fine)
                    raise AssistantError(f"remove: there is no clip {cid!r} (editor_summary lists them)")
            continue
        if kind == "clear":
            tracks = op.get("tracks")
            if not isinstance(tracks, list) or not tracks or any(t not in editor.TRACKS for t in tracks):
                raise AssistantError(f"clear: tracks is a list of {', '.join(editor.TRACKS)}")
            first = op_frames(op, "from") if op.get("from") is not None else 0
            last = op_frames(op, "to", 1) if op.get("to") is not None else None
            out = [c for c in doc["clips"] if c["track"] in tracks and c["start"] >= first
                   and (last is None or c["start"] < last)]
            if not out:
                raise AssistantError("clear: no clip on those tracks starts in that time")
            for c in out:
                if c["id"] not in gone:   # (a caption may have gone with its narration)
                    drop(c)
            continue
        if kind == "recast":
            done.append(recast(doc, op.get("asset"), op.get("to")))
            continue
        if kind == "duck":
            doc["duck"] = float(op.get("db") or 0)
            done.append(f"the music dips {doc['duck']:g} dB under the narration")
            continue
        if kind == "add":
            track, asset = op.get("track"), op.get("asset") or None
            if track not in editor.TRACKS:
                raise AssistantError(f"add: track must be one of {', '.join(editor.TRACKS)}")
            if asset and asset not in doc["assets"]:
                raise AssistantError(f"add: there is no asset {asset!r} in this edit (editor_summary lists them)")
            if not asset and track not in ("title", "cap"):
                raise AssistantError("add: only a title or a caption can be added without an asset")
            a = doc["assets"].get(asset) or {}
            length = op_frames(op, "length", 1) if op.get("length") is not None else (a.get("frames") or 3 * config.FPS)
            clip = {"id": f"as{uuid.uuid4().hex[:8]}", "track": track, "start": op_frames(op, "start"), "len": length}
            if asset:
                clip.update(asset=asset, name=a.get("name") or "")
            if op.get("text"):
                clip["text"] = str(op["text"])
            doc["clips"].append(clip)
            done.append(f"{clip.get('name') or clip.get('text') or track} added at {clip['start'] / config.FPS:g} s")
            continue
        clip = next((c for c in doc["clips"] if c["id"] == op.get("clip")), None)
        if clip is None:
            raise AssistantError(f"{kind}: there is no clip {op.get('clip')!r} (editor_summary lists them)")
        label = clip.get("name") or clip.get("text") or clip["id"]
        if kind == "time":
            for key, field, low in (("start", "start", 0), ("length", "len", 1), ("in", "in", 0)):
                if op.get(key) is not None:
                    clip[field] = op_frames(op, key, low)
            done.append(f"{label} now {clip['start'] / config.FPS:g} to {(clip['start'] + clip['len']) / config.FPS:g} s")
        elif kind == "pose":
            if clip.get("kfs"):
                raise AssistantError(f"pose: {label} moves by keyframes; change them in the Editor")
            for key, field in (("x", "x"), ("y", "y"), ("scale", "scale"), ("rot", "rot"), ("opacity", "op")):
                if op.get(key) is not None:
                    clip[field] = float(op[key])
            done.append(f"{label} placed anew")
        elif kind == "preset":
            clip["preset"] = op.get("preset") or None
            done.append(f"{label}'s preset set to {clip['preset'] or 'none'}")
        elif kind == "effects":
            for key in ("flip", "face", "orient", "tint", "shadow"):
                if op.get(key) is not None:
                    clip[key] = bool(op[key])
            for key in ("fade_in", "fade_out"):
                if op.get(key) is not None:
                    clip[key] = op_frames(op, key)
            if op.get("volume") is not None:
                clip["vol"] = float(op["volume"])
            done.append(f"{label}'s effects changed")
        elif kind == "text":
            clip["text"] = str(op.get("text") or "")
            done.append(f"{clip['id']}'s text set to “{clip['text']}”")
        elif kind in ("forward", "back"):
            same = [c for c in doc["clips"] if c["track"] == clip["track"] and c["start"] < clip["start"] + clip["len"]
                    and c["start"] + c["len"] > clip["start"]]
            k2 = same.index(clip) + (1 if kind == "forward" else -1)
            if not 0 <= k2 < len(same):
                raise AssistantError(f"{kind}: {label} is already the {'front' if kind == 'forward' else 'back'} layer there")
            doc["clips"].remove(clip)
            at = doc["clips"].index(same[k2])
            doc["clips"].insert(at + 1 if kind == "forward" else at, clip)
            done.append(f"{label} {'brought forward' if kind == 'forward' else 'sent back'}")
        elif kind == "talk":   # (TASK-093)
            follows = op.get("follows")
            if follows not in ("own", "narration", "none"):
                raise AssistantError("talk: follows is own (its own lines), narration (the narrator's lines) or none")
            a = doc["assets"].get(clip.get("asset") or "") or {}
            part = next((q["id"] for q in a.get("parts") or [] if q.get("shapes")), None)
            if follows == "none":
                clip.pop("mouth", None)
            elif a.get("kind") != "rig" or not part:
                raise AssistantError(f"talk: {label} has no mouth to speak with (a drawn character with a mouth part)")
            else:
                clip["mouth"] = {"part": part, "own": True} if follows == "own" else {"part": part}
            done.append(f"{label} " + {"own": "speaks its own lines only", "narration": "speaks with the narrator's lines",
                                       "none": "does not speak"}[follows])
        elif kind == "poses":
            a = doc["assets"].get(clip.get("asset") or "") or {}
            if a.get("kind") != "rig":
                raise AssistantError(f"poses: {label} is not a drawn character (only a rig has poses)")
            every = story_number(f"poses: {label}'s every", op.get("every"), 0.5, 0.1, STORY_SECONDS[1])
            keys = pose_keys(f"poses: {label}", op.get("poses") or [], every, a, clip["len"])
            if keys:
                clip["poses"] = keys
            else:
                clip.pop("poses", None)
            done.append(f"{label}'s poses set to " + (", ".join(
                f"{key['pose']} at {key['f'] / config.FPS:g} s" for key in keys if key.get("held") is None)
                if keys else "none"))
            for key in keys:
                key.pop("held", None)
        elif kind == "remove":
            drop(clip)
        elif kind == "transition":
            effect = op.get("effect") or None
            clip["transition"] = {"effect": effect, "frames": op_frames(op, "seconds", 1)} if effect else None
            done.append(f"{label}'s transition set to {effect or 'none'}")
    if removed:
        done[where:where] = removed_notes(removed)
    return done


def removed_notes(removed: list[tuple[str, str]]) -> list[str]:
    """What a change removed, for its note: each clip by name when there are few; else counted by track, with the
    characters' and pictures' names (TASK-094: a cleared layout once listed 160 clips one by one)."""
    from collections import Counter
    from . import editor
    if len(removed) <= REMOVED_NAMED:
        return [f"{label} removed" for _, label in removed]
    tracks: dict[str, list[str]] = {}
    for track, label in removed:
        tracks.setdefault(track, []).append(label)
    parts = []
    for track, labels in tracks.items():
        part = f"{len(labels)} on {editor.TRACKS.get(track, track)}"
        if track in ("char", "bg", "mus", "sfx"):
            names = Counter(label if len(label) <= 32 else label[:31].rstrip() + "…" for label in labels)
            part += " (" + ", ".join(f"{n} ×{c}" if c > 1 else n for n, c in names.most_common(6)) + \
                (", …" if len(names) > 6 else "") + ")"
        parts.append(part)
    return [f"{len(removed)} clips removed: " + "; ".join(parts)]


def pose_keys(what: str, poses, every: float, rig: dict, length: int) -> list[dict]:
    """A rig clip's pose keys (TASK-094) from a list of pose names, one held or several cycled every `every`
    seconds, each easing into the next; or from a list of {pose, at}, each from `at` seconds into the clip, held,
    then easing into the next over POSE_CHANGE seconds. A key added only to hold a pose is marked `held`."""
    from . import editor
    if not isinstance(poses, list) or len(poses) > 16:
        raise AssistantError(f"{what}: poses is a list of up to 16 pose names, or of {{pose, at}}")
    timed = [isinstance(p, dict) for p in poses]
    if any(timed) and not all(timed):
        raise AssistantError(f"{what}: poses is all names or all {{pose, at}}")
    names = [p.get("pose") if isinstance(p, dict) else p for p in poses]
    known = set(rig.get("poses") or {}) | {editor.REST_POSE}
    for n in names:
        if not isinstance(n, str) or n not in known:
            raise AssistantError(f"{what}: {n!r} is not one of its poses ({', '.join(sorted(known))})")
    fps = config.FPS
    if not poses:
        return []
    if not all(timed):
        step = max(1, round(every * fps))
        return [{"f": f, "pose": names[i % len(names)], "ease": "ease_in_out"}
                for i, f in enumerate(range(0, max(length, 1), step) if len(names) > 1 else [0])]
    at = [story_number(f"{what}'s pose {j}'s at", p.get("at"), 0, 0, 3600) for j, p in enumerate(poses, start=1)]
    keys: list[dict] = []
    for when, name in sorted(zip(at, names), key=lambda x: x[0]):
        f = min(round(when * fps), max(length - 1, 0))
        if keys and f <= keys[-1]["f"]:
            raise AssistantError(f"{what}: two poses at {when:g} s (each needs a moment of its own in the clip)")
        if keys and keys[-1]["pose"] != name:   # held, then easing into this one
            hold = f - max(1, min(round(POSE_CHANGE * fps), (f - keys[-1]["f"]) // 2))
            if hold > keys[-1]["f"]:
                keys.append({"f": hold, "pose": keys[-1]["pose"], "ease": "ease_in_out", "held": True})
        keys.append({"f": f, "pose": name, "ease": "ease_in_out"})
    return keys


def recast(doc: dict, old, new) -> str:
    """Every clip of one character, and the lines it says, given to another (TASK-094): a drawn character in place
    of a picture keeps the clips' places and times and the voice clips already made, its mouth moving with those
    lines; its voice is the old one's when it has none. What it did."""
    from . import editor
    for key, aid in (("asset", old), ("to", new)):
        a = doc["assets"].get(aid) if isinstance(aid, str) else None
        if not a or a.get("kind") not in ("image", "rig"):
            raise AssistantError(f"recast: {key} is a character of this edit, a picture or a drawn one "
                                 "(editor_summary lists them)")
    if old == new:
        raise AssistantError("recast: asset and to are the same character")
    A, N = doc["assets"][old], doc["assets"][new]
    called, to = A.get("name") or old, N.get("name") or new
    lines = [a for a in doc["assets"].values() if a.get("speaker") == old]
    for a in lines:
        a["speaker"] = new
    speaks = any(a.get("speaker") == new for a in doc["assets"].values())
    part = next((q["id"] for q in N.get("parts") or [] if q.get("shapes")), None) if N["kind"] == "rig" else None
    moved = 0
    for c in doc["clips"]:
        if c.get("asset") != old:
            continue
        if N["kind"] == "rig" and c["track"] != "char":
            raise AssistantError(f"recast: {called} is also on {editor.TRACKS.get(c['track'], c['track'])}, where a "
                                 "drawn character cannot go")
        c.update(asset=new, name=N.get("name") or "")
        c.pop("saved", None)
        poses = [k for k in c.get("poses") or [] if k["pose"] in (N.get("poses") or {}) or k["pose"] == editor.REST_POSE]
        if N["kind"] != "rig" or len(poses) != len(c.get("poses") or []):
            c.pop("poses", None)   # (poses of the old character it does not have)
        if part and speaks:
            c["mouth"] = {"part": part, "own": True}
        elif part and c.get("mouth"):
            c["mouth"] = {"part": part}
        else:
            c.pop("mouth", None)
        moved += 1
    if not moved and not lines:
        raise AssistantError(f"recast: {called} is not on the timeline and says no line")
    voice = ""
    if (A.get("voice") or {}).get("id") and not (N.get("voice") or {}).get("id"):
        N["voice"] = dict(A["voice"])
        voice = ", with its voice"
    elif lines and (A.get("voice") or {}).get("id") and (N.get("voice") or {}).get("id") != A["voice"]["id"]:
        voice = f" (its {len(lines)} line(s) keep the voice they were read in)"
    return (f"{called} recast as {to}: {moved} clip{'' if moved == 1 else 's'}, {len(lines)} "
            f"line{'' if len(lines) == 1 else 's'} now said by it{voice}")


@assist_tool("editor_chart", "A chart for the edit in the Editor, which the app draws from numbers, exactly and free, "
             "in the edit's own size: a picture, or (build on) a clip in which it builds up and then stays whole. It "
             "joins the edit's media and its result gives the asset: place it with editor_apply {op: add, track: bg "
             "(or char, over a background), start, length?, asset} (a picture for as long as you give it; a clip for "
             "its own length unless you give a shorter one). With asset (a chart made here before: editor_summary "
             "lists them under charts) that chart is drawn again in place: its clips on the timeline show the new "
             "one, and it stays the picture or the clip it was made as. Undoable.",
             {"project": PROJECT_PROP,
              "asset": {"type": "string", "description": "Empty for a new chart; the id of a chart of this edit to "
                                                         "draw it again in place"},
              "title": {"type": "string", "description": "At most 60 characters"},
              "unit": {"type": "string", "description": "The values' unit, at most 12 characters; empty when none"},
              "bars": {"type": "array", "description": "2 to 8 values in the order shown (each a bar, a column, a "
                                                        "point of the line or a part of the pie)",
                       "items": {"type": "object", "additionalProperties": False, "required": ["label", "value"],
                                 "properties": {"label": {"type": "string", "description": "At most 24 characters"},
                                                "value": {"type": "number", "description": "0 or more"}}}},
              "kind": {"type": "string", "enum": ["", *chart.CHART_KINDS], "description": "Empty for bars"},
              "look": {"type": "string", "enum": ["", *chart.CHART_THEMES],
                       "description": "Empty for the look set in Settings"},
              "build": {"type": "string", "enum": ["", "on", "off"],
                        "description": "on: a clip in which it builds up; off: a still picture; empty: as Settings "
                                       "say"},
              "seconds": {"type": "number", "description": "How long the build takes, 0.5 to 6; 0 for the length set "
                                                           "in Settings"},
              "length": {"type": "number", "description": "For a chart that builds up, how long its clip is: 2 to 60 "
                                                          "seconds (the build, then the whole chart); 0 for 8, or "
                                                          "for the length it had"},
              "background": {"type": "string",
                             "description": "What is behind the chart. Empty: nothing, it fills the frame. A colour "
                                            "as #rrggbb, or the id of a picture or a clip of this edit (softened "
                                            "and dimmed): the chart is then on a card. To keep a picture a chart "
                                            "already has, give its name (bg_….jpg)"}},
             kind="edit", says=lambda a: "Drawing a chart for the edit")
def tool_editor_chart(host, slug, project, title, unit, bars, asset="", kind="", look="", build="", seconds=0, length=0,
                      background=""):
    name = tool_project(host, slug, project)
    edit_guard(name, editor=True)
    title, unit, items, kind, look, build = assist_chart_values(title, unit, bars, kind, look, build, seconds)
    if not items:
        raise AssistantError("A chart for the edit needs 2 to 8 values (to take one out of the edit, remove its clips "
                             "with editor_apply)")
    asset, background = str(asset or "").strip(), str(background or "").strip()
    low, high = chart.CHART_CLIP
    if isinstance(length, bool) or not isinstance(length, (int, float)) or not math.isfinite(length) or (
            length and not low <= length <= high):
        raise AssistantError(f"A chart's clip is {low:g} to {high:g} seconds long (0 for {chart.CHART_CLIP_SECONDS:g})")
    ed = host.call("GET", f"/api/projects/{name}/editor")
    doc = ed.get("doc")
    if not doc:
        raise AssistantError(f"{name} has no edit yet: import_to_editor or the Editor tab starts one")
    if asset and asset not in (ed.get("charts") or []):
        raise AssistantError(f"{asset!r} is not a chart made for this edit (editor_summary lists them under charts)")
    behind, folder = background, config.PROJECTS_DIR / name
    if chart.CHART_PICTURE.fullmatch(background):
        if not chart.chart_picture_path(folder, background):
            raise AssistantError(f"This video keeps no picture {background} for its charts: give a picture of the "
                                 "edit, a colour, or leave the background empty")
    elif background and not chart.CHART_COLOUR.fullmatch(background):
        if background not in doc["assets"]:
            raise AssistantError("A chart's background is empty, a colour as #rrggbb, the id of a picture or a clip of "
                                 "this edit, or the name of a picture kept for this video's charts (bg_….jpg)")
        behind = host.call("POST", f"/api/projects/{name}/chart/background", {"asset": background})["background"]
    before = json.loads(json.dumps(doc))
    out = host.call("POST", f"/api/projects/{name}/editor/chart", {"replace": asset or None, "length": length or None, "chart": {
        "title": title, "unit": unit, "items": items, "type": kind, "theme": look,
        "animate": {"on": True, "off": False}.get(build), "seconds": seconds or None, "background": behind}})
    made = out["doc"]["assets"][out["asset"]]
    kept = chart.read_chart(folder, out["asset"]) or {}
    clip = made["kind"] == "video"
    what = (f"the edit: chart “{made['name']}” {'drawn again' if asset else 'made'} ({chart.chart_words(kept['chart'])}; "
            + (f"a clip of {kept['length']:g} s" if clip else "a picture") + ")")
    cid = record_change(name, "editor", what, before=before, after_rev=out["doc"]["rev"])
    res = {"change": cid, "done": what, "editor_changed": name, "asset": out["asset"], "kind": made["kind"]}
    if clip:
        res["seconds"] = kept["length"]
    if asset and build and (build == "on") != clip:   # (its clips on the timeline are of the kind it was made as)
        res["note"] = (f"It stays a {'clip' if clip else 'picture'}, as it was made: for a chart that "
                       f"{'is still' if clip else 'builds up'}, make a new one (asset empty) and place it instead")
    if asset:
        res["next"] = "Its clips on the timeline show the new chart; look_at_edit shows a frame of it."
    else:
        res["next"] = ("Place it with editor_apply {op: add, track: bg, start, " + ("" if clip else "length, ")
                       + f"asset: {out['asset']}}}; look_at_edit then shows a frame of it.")
    return res


@assist_tool("editor_apply", "Change the edit in the Editor with a list of operations, saved as one change (the "
             "Editor reloads; Undo and the Editor's History both bring back the edit before it). Clip ids, assets and "
             "tracks as editor_summary gives them; times in seconds. Operations: {op: time, clip, start?, length?, "
             "in?} moves, trims or retimes; {op: pose, clip, x?, y?, scale?, rot?, opacity?} (percent of the frame; "
             "not for a clip with keyframes); {op: preset, clip, preset: slide_in|bounce|fade|walk|''}; {op: effects, "
             "clip, flip?, face?, orient?, tint?, shadow?, fade_in?, fade_out?, volume?}; {op: text, clip, text}; "
             "{op: forward|back, clip} (the layer order); {op: add, track, start, length?, asset?, text?}; {op: "
             "remove, clip} or {op: remove, clips: [ids]} (a narration takes its captions with it); {op: clear, "
             "tracks: [track ids], from?, to?} (every clip on those tracks starting in that time, in one step); {op: "
             "duck, db} (how far the music dips under the narration); {op: transition, clip, "
             "effect: fade|fadeblack|fadewhite|wipeleft|wiperight|slideleft|slideright|'', seconds}; {op: talk, clip, "
             "follows: own|narration|none} (a drawn character's mouth: its own lines only, the narrator's lines, or "
             "still; another character's line never moves it); {op: poses, clip, poses, every?} (a drawn character's "
             "poses on its clip: a list of names, one held or several cycled every `every` seconds (0.5), or of "
             "{pose, at} each from `at` seconds into the clip, easing into the next; [] for none); {op: recast, "
             "asset, to} (every clip of one character, and the lines it says, go to another: a drawn character in "
             "place of a picture keeps the places, times and voice clips, its mouth moving with those lines; free).",
             {"project": PROJECT_PROP,
              "ops": {"type": "array", "items": {"type": "object", "required": ["op"], "properties": {
                  "op": {"type": "string", "enum": list(ASSIST_OPS)}, "clip": {"type": "string"}}}}},
             kind="edit", says=lambda a: f"Changing the edit ({len(a.get('ops') or [])} step(s))")
def tool_editor_apply(host, slug, project, ops):
    name = tool_project(host, slug, project)
    edit_guard(name, editor=True)
    for attempt in (1, 2):
        ed = host.call("GET", f"/api/projects/{name}/editor")
        doc = ed.get("doc")
        if not doc:
            raise AssistantError(f"{name} has no edit yet: the Editor tab starts one")
        before = json.loads(json.dumps(doc))
        done = apply_ops(doc, json.loads(json.dumps(ops)))
        try:
            saved = host.call("PUT", f"/api/projects/{name}/editor", {"doc": doc, "rev": before["rev"], "keep": "assistant"})
        except AssistantError as e:
            if getattr(e, "status", None) == 409 and attempt == 1:
                continue   # the Editor saved meanwhile: the same operations on its document
            raise
        shown = done if len(done) <= DONE_SHOWN else done[:DONE_SHOWN - 2] + [f"and {len(done) - DONE_SHOWN + 2} more changes"]
        what = "the edit: " + "; ".join(shown)
        cid = record_change(name, "editor", what, before=before, after_rev=saved["doc"]["rev"])
        return {"change": cid, "done": what, "editor_changed": name}
    raise AssistantError("The edit kept changing while it was being saved: try again in a moment")


MARK_PROP = {"type": "array", "items": {"type": "string"},
             "description": "A mark: [across, depth]. across: " + ", ".join(scene3d.ACROSS) + "; depth: " + ", ".join(scene3d.DEPTHS)}
MARK_OFF = dict(MARK_PROP, description=MARK_PROP["description"] + ". Also across " + " or ".join(scene3d.OFF)
                + ": outside the frame, to enter from or leave to")


# A 3D shot's fields, as scene3d (the Editor) and set_scene3d (a scene of the script) take them
SHOT_PROPS = {"name": {"type": "string", "description": "The shot's name, as the media list shows it"},
 "stage": {"type": "object", "description": "The set", "properties": {
     "kit": {"type": "string", "description": "One of " + ", ".join(scene3d.KITS) + " (plain: a floor and a backdrop; none: no place at all, for a layer over the edit's own Background). "
             "Each is a whole place: city has shops, far towers, a road and a bus stop; school, its building and yard; classroom, a board, desks "
             "and shelves; playground, a slide, a swing and a seesaw; space_station, a window on the Earth and consoles; farm, a barn, a "
             "silo and hay; bedroom, a bed, a window and toys; street, houses along a road; room, an empty room"},
     "seed": {"type": "integer", "description": "0 to 9999: the same seed places the kit's own pieces the same way, so shots of one place share it"},
     "items": {"type": "array", "description": f"Up to {scene3d.MAX_ITEMS} things that stand at marks",
               "items": {"type": "object", "properties": {
                   "kind": {"type": "string", "description": "One of " + ", ".join(scene3d.ITEMS) + ". It stands just behind its "
                            "mark, so a character at that mark is in front of it (at a desk, by a rocket), and one who sits there sits on a "
                            "chair, a bench, a sofa or a bed put at the same mark"},
                   "model": {"type": "string", "description": "In place of kind: a 3D model of the edit by its asset id (one "
                             "you built with build_object, or any 3D character or item editor_summary lists). It stands still, "
                             "just behind its mark, its front to the camera"},
                   "size": {"type": "number", "description": f"For a model: how tall it stands, in units, {scene3d.ITEM_TALL[0]:g} to "
                            f"{scene3d.ITEM_TALL[1]:g} (a grown character is 2). Left out, a built one stands as tall as it was built, "
                            "any other 2 units"},
                   "turn": {"type": "number", "description": "For a model: degrees it is turned, as seen from above (0: its front to the camera)"},
                   "at": MARK_PROP}}},
     "ground": {"type": "string", "description": "The ground's colour as #rrggbb, or '' for the kit's"},
     "sky": {"type": "string", "description": "The sky's or backdrop's colour as #rrggbb, or '' for the kit's"},
     "time": {"type": "string", "description": "One of " + ", ".join(scene3d.TIMES) + " ('' = day): the light, "
              "the sky's colour and, at night, stars"},
     "backdrop": {"type": "string", "description": "A still picture of the edit that stands behind the "
                  "stage in place of the kit's own scenery, filling the view (its id, from "
                  "editor_summary's pictures), or '' for none"}}},
 "cast": {"type": "array", "description": f"Up to {scene3d.MAX_CAST} characters",
          "items": {"type": "object", "properties": {
              "name": {"type": "string", "description": "Its name in this shot (acts and camera.on use it)"},
              "model": {"type": "string", "description": "A 3D character: its asset id in this edit "
                        "(editor_summary), or a library 3D character's id (library_items; it is copied "
                        "into the edit). One model may be cast more than once, under different names"},
              "colour": {"type": "string", "description": "#rrggbb to tint it, or '' for its own colours"},
              "at": dict(MARK_OFF, description="Where it starts. " + MARK_OFF["description"]),
              "faces": {"type": "string", "description": "Which way it faces at the start: camera "
                        "(default), left, right, away, or another character's name"},
              "holds": {"type": "object", "description": "A small thing in its hand for the whole shot "
                        "(it stays upright and goes where the hand goes), or {} for none; its model "
                        "needs that hand (editor_summary: hands)",
                        "properties": {
                            "thing": {"type": "string", "description": "One of " + ", ".join(scene3d.THINGS)},
                            "hand": {"type": "string", "description": "left or right (default right)"},
                            "colour": {"type": "string", "description": "#rrggbb, or '' for its own"}}}}}},
 "seconds": {"type": "number", "description": f"The shot's length, {scene3d.MIN_SECONDS:g} to {scene3d.MAX_SECONDS:g}"},
 "camera": {"type": "object", "properties": {
     "frame": {"type": "string", "description": "far (the place, with those it frames small in it: a shot that shows where the story "
               "is), wide (the whole body), medium (from the waist up) or close (head and shoulders)"},
     "on": {"type": "array", "items": {"type": "string"},
            "description": "The characters it frames, by name; [] for the whole stage"},
     "angle": {"type": "string", "description": "One of " + ", ".join(scene3d.ANGLES)},
     "move": {"type": "string", "description": "One of " + ", ".join(scene3d.MOVES) + " (follow keeps on the first character of on; "
              "an orbit goes a little way around what it frames, a crane rises over it or comes down to it, fly_in comes from far away and "
              "above to the framing asked for and fly_out leaves it the same way: the first and the last shot of a place)"},
     "focus": {"type": "string", "description": "deep (all of it sharp, the default) or shallow (what it frames is sharp and what is "
               "behind it is soft: for a medium or close shot of someone, with on naming them)"}}},
 "acts": {"type": "array", "description": f"Up to {scene3d.MAX_ACTS} things that happen: each has who and at, "
          "and one or more of clip, to, faces and feels",
          "items": {"type": "object", "properties": {
              "who": {"type": "string", "description": "The character's name in the cast"},
              "at": {"type": "number", "description": "When it starts, in seconds from the shot's start"},
              "clip": {"type": "string", "description": "One of its model's clips, by its exact name, or ''"},
              "to": dict(MARK_OFF, description="The mark it walks to, or []. " + MARK_OFF["description"]),
              "faces": {"type": "string", "description": "camera, left, right, away or a character's name, or ''"},
              "feels": {"type": "string", "description": "One of its model's expressions, by its exact "
                        "name; none ends one; '' for no change"},
              "for": {"type": "number", "description": "Seconds the clip or the feeling lasts; 0 for its own length"}}}},
 "look": {"type": "string", "description": "One of " + ", ".join(scene3d.LOOKS) + " (toon: flat colours "
          "with dark outlines); '' for soft"}}


@assist_tool("scene3d", "Write a 3D shot for the edit in the Editor as data: its set, its cast, its camera and what "
             "happens in time. Free and undoable, and nothing is rendered: the app checks it (an unknown character, "
             "clip, expression or mark is refused with what is wrong, and nothing is kept), works out where everything "
             "is and answers with what the shot will show: each character at the start, the middle and the end (its "
             "box in the frame as [left, top, right, bottom] from 0 to 1, and how much of it is inside), its walks "
             "with their times, warnings in words, and how long a draft and the final would take to render. With "
             "asset, the scene is written again in place (every field again: what is left out goes back to its "
             "default); once rendered it then says stale until it is rendered again.",
             {"project": PROJECT_PROP,
              "asset": {"type": "string", "description": "The 3D scene to write again (its id, from editor_summary), or '' for a new one"},
              **SHOT_PROPS},
             kind="edit", says=lambda a: f"Writing the 3D shot “{' '.join(str(a.get('name') or '').split())[:40]}”")
def tool_scene3d(host, slug, project, asset, name, stage, cast, seconds, camera, acts, look=""):
    video = tool_project(host, slug, project)
    ed = host.call("GET", f"/api/projects/{video}/editor")
    doc = ed.get("doc")
    if not doc:
        raise AssistantError(f"{video} has no edit yet: import_to_editor or the Editor tab starts one")
    folder, asset = config.PROJECTS_DIR / video, str(asset or "").strip()
    kept = scene3d.read_scene3d(folder, asset) if asset else None
    if asset and not kept:
        raise AssistantError(f"{asset!r} is not a 3D scene of this edit (editor_summary lists them under scenes3d)")
    cast, copied = [dict(m) if isinstance(m, dict) else m for m in cast or []], {}
    wanted = {str(m.get("model") or "") for m in cast if isinstance(m, dict)} - set(ed.get("models") or {}) - {""}
    if wanted:   # a library 3D character joins the edit once (a new revision), and is found there the next time
        library = {it["id"]: it for it in host.call("GET", "/api/library").get("items") or [] if it.get("kind") == "model"}
        for ref in sorted(wanted & set(library)):
            had = next((aid for aid, a in doc["assets"].items()
                        if a.get("kind") == "model" and (a.get("prov") or {}).get("library") == ref), None)
            if not had:
                edit_guard(video, editor=True)
                had = host.call("POST", f"/api/projects/{video}/editor/library", {"item": ref})["asset"]
                copied[had] = library[ref].get("name") or ref
            for m in cast:
                if isinstance(m, dict) and m.get("model") == ref:
                    m["model"] = had
    shot = {"name": name, "stage": stage, "cast": cast, "seconds": seconds, "camera": camera, "acts": acts, "look": look}
    out = host.call("POST", f"/api/projects/{video}/editor/scene3d", {"shot": shot, "asset": asset or None})
    sid, scene, report = out["asset"], out["scene"], out["report"]
    what = (f"the edit: 3D shot “{scene['name'] or sid}” {'written again' if asset else 'written'} "
            f"({scene['seconds']:g} s, with {', '.join(scene['cast']) or 'no one'})")
    cid = record_change(video, "scene3d", what, asset=sid, before=kept["shot"] if kept else None,
                        after=scene3d.read_scene3d(folder, sid)["shot"])
    res = {"change": cid, "done": what, "editor_changed": video, "asset": sid, "state": scene["state"],
           **({"why": scene["why"]} if scene.get("why") else {}), "characters": report["characters"],
           "warnings": report["warnings"], **({"layer": report["layer"]} if report.get("layer") else {})}
    if scene.get("blend"):   # (TASK-127: the creator's hand changes are in the file, not in this data)
        res["blender_file"] = ("This scene has a Blender file, which still shows the shot as it was. A render from "
                               "this data leaves out what the creator changed there by hand; to carry the new data "
                               "into the file they use Write it again in the Inspector, which replaces their changes.")
    if copied:
        res["added_to_the_edit"] = [f"{called} (3D character {aid}, from the library)" for aid, called in copied.items()]
    problems = (ed.get("setup") or {}).get("scene3d") or []
    if problems:
        res["cannot_render_yet"] = " ".join(problems)
    else:
        res["render_takes"] = {}
        for quality in ("draft", "final"):
            est = host.call("POST", f"/api/projects/{video}/estimate", {"action": "editor_scene3d", "asset": sid, "quality": quality})
            res["render_takes"][quality] = "nothing: it is rendered already" if not est["frames"] else \
                est["time"] + (", and waits on a card for the creator's Confirm" if est.get("confirm") else "")
    res["next"] = ("look_at_scene3d shows frames of it before a render; run_action editor_scene3d renders it "
                   "(options.asset, options.quality, and options.place_at when it is not on the timeline yet).")
    return res


@assist_tool("look_at_scene3d", "See a 3D shot before it is rendered, for your own judgement; free, and nothing "
             f"changes: up to {scene3d.LOOK_FRAMES} moments of it as small rough frames (Blender draws them in some "
             "seconds: fewer passes than a render, the same placing and framing), with what the app worked out the "
             "shot shows. Look after scene3d and before a render, and fix what is wrong (a character cut off, hidden, "
             "too small, facing the wrong way) instead of asking the creator to check what you can see.",
             {"project": PROJECT_PROP,
              "asset": {"type": "string", "description": "The 3D scene's id (from scene3d or editor_summary); '' with scene"},
              "seconds": {"type": "array", "items": {"type": "number"},
                          "description": f"Up to {scene3d.LOOK_FRAMES} times in the shot, in seconds from its start; "
                          "[] for its start, middle and end"},
              "scene": {"type": "integer", "description": "For a scene's own 3D shot (set_scene3d): the scene's "
                                                          "number from 1; else 0"}},
             says="Looking at the 3D shot")
def tool_look_at_scene3d(host, slug, project, asset, seconds=None, scene=0):
    video = tool_project(host, slug, project)
    if not config.ASSISTANT_LOOK:
        raise AssistantError("Settings → Assistant does not allow pictures to be sent to Claude (ASSISTANT_LOOK): go by "
                             "what scene3d answered, say what you could not check, and offer the creator a draft to "
                             "look at.")
    if scene:   # (TASK-128) the shot a scene of the script keeps
        return look_at_scene_shot(host, video, scene, seconds)
    ed = host.call("GET", f"/api/projects/{video}/editor")
    problems = (ed.get("setup") or {}).get("scene3d") or []
    if problems:
        raise AssistantError("A 3D shot cannot be drawn yet: " + " ".join(problems))
    if any(isinstance(s, bool) or not isinstance(s, (int, float)) or s < 0 for s in seconds or []):
        raise AssistantError("seconds are times in the shot, from 0")
    try:
        asset = str(asset or "").strip()
        report, frames = scene3d.scene3d_look(config.PROJECTS_DIR / video, ed.get("doc"), asset, seconds)
    except (ValueError, RuntimeError) as e:   # (not a scene of this edit; Blender failed or was ended)
        raise AssistantError(str(e)) from None
    called = ((ed.get("scenes3d") or {}).get(asset) or {}).get("name") or "The 3D shot"
    rough = "a rough draft frame; white is where the layer is clear" if report.get("layer") else "a rough draft frame"
    return ToolImages(dict(report, asset=asset, frames=[t for t, _ in frames]),
                      [(f"{called} at {t:g} s of {report['seconds']:g} s ({rough})", small_jpeg(f, ASSIST_LOOK_EDIT))
                       for t, f in frames])


def look_at_scene_shot(host, video: str, scene: int, seconds) -> "ToolImages":
    """look_at_scene3d for the 3D shot a scene of the script keeps."""
    scenes = (host.call("GET", f"/api/projects/{video}").get("script") or {}).get("scenes") or []
    i = assist_scene(scenes, scene)
    if not scenes[i].get("scene3d"):
        raise AssistantError(f"Scene {i + 1} has no 3D shot yet: set_scene3d writes one")
    status = scene3d.blender_status()
    if not status["ready"]:
        raise AssistantError("A 3D shot cannot be drawn yet: " + status["problem"] + ".")
    if any(isinstance(s, bool) or not isinstance(s, (int, float)) or s < 0 for s in seconds or []):
        raise AssistantError("seconds are times in the shot, from 0")
    try:
        report, frames = scene3d.scene_shot_look(config.PROJECTS_DIR / video, scenes[i]["scene3d"], seconds)
    except (ValueError, RuntimeError) as e:   # (a character that left the library; Blender failed or was ended)
        raise AssistantError(str(e)) from None
    called = scenes[i]["scene3d"].get("name") or f"Scene {i + 1}'s 3D shot"
    return ToolImages(dict(report, scene=i + 1, frames=[t for t, _ in frames]),
                      [(f"{called} at {t:g} s of {report['seconds']:g} s (a rough draft frame)", small_jpeg(f, ASSIST_LOOK_EDIT))
                       for t, f in frames])


# A scene's own 3D shot (TASK-128): the same fields, without what belongs to an edit (a layer, a backdrop picture)
SCENE_SHOT_PROPS = json.loads(json.dumps(SHOT_PROPS))
SCENE_SHOT_PROPS["stage"]["properties"].pop("backdrop")
SCENE_SHOT_PROPS["stage"]["properties"]["kit"]["description"] = (
    "One of " + ", ".join(k for k in scene3d.KITS if k != scene3d.NO_PLACE) + " (plain: a floor and a backdrop)")
SCENE_SHOT_PROPS["cast"]["description"] = f"Up to {scene3d.MAX_CAST} characters; [] removes the scene's 3D shot"
SCENE_SHOT_PROPS["cast"]["items"]["properties"]["model"]["description"] = (
    "A 3D character of the library, by its library id (library_items lists them with their clips and expressions), "
    f"or {scene3d.SAMPLE_MODEL!r}: the built-in sample robot. One model may be cast more than once, under different names")
SCENE_SHOT_PROPS["cast"]["items"]["properties"]["holds"]["description"] = (
    "A small thing in its hand for the whole shot (it stays upright and goes where the hand goes), or {} for none")


def shot_fit(scene: int, seconds: float, placement: dict | None) -> str:
    """How a scene's 3D shot fills its scene, in words: a shorter clip plays again, a longer one is cut."""
    if not placement or not placement.get("shots"):
        return ""
    on = placement["shots"][0]["seconds"]
    if on > seconds + 0.25:
        return (f"Scene {scene} shows it for {on:g} s and the shot lasts {seconds:g} s: its clip starts again after "
                f"{seconds:g} s, so make the shot as long as it is shown (up to {scene3d.MAX_SECONDS:g} s), or end it as it starts")
    if on < seconds - 0.25:
        return f"Scene {scene} shows it for {on:g} s of its {seconds:g} s: what happens after {on:g} s is not seen"
    return f"Scene {scene} shows it once, whole ({on:g} s)"


@assist_tool("set_scene3d", "Write a 3D shot as the visual of one scene of the script (a video made of narrated "
             "scenes; for the Editor's timeline use scene3d). The same data as scene3d, kept with the script; free "
             "and undoable, and nothing is rendered: the app checks it (what is wrong is said, and nothing is kept) "
             "and answers with what the shot will show, as scene3d does, how it fills its scene, and how long its "
             "render takes. Its cast is the library's 3D characters and the built-in robot (clips: "
             + ", ".join(scene3d.sample_model()["clips"]) + "; expressions: " + ", ".join(scene3d.sample_model()["expressions"])
             + "; both hands); nothing is said in it (the scene's narration is the sound). It needs a place: no "
             "layer, and no backdrop picture. run_action use_scene3d then renders it in the video's size and makes "
             "its clip the scene's visual. An empty cast removes the scene's 3D shot (its visual stays).",
             {"project": PROJECT_PROP, "scene": SCENE_PROP, **SCENE_SHOT_PROPS},
             kind="edit", says=lambda a: f"Writing scene {a.get('scene')}'s 3D shot")
def tool_set_scene3d(host, slug, project, scene, name, stage, cast, seconds, camera, acts, look=""):
    shot = models = None
    if cast:
        try:
            models = scene3d.library_models()[0]
            shot = scene3d.clean_scene_shot({"name": name, "stage": stage, "cast": cast, "seconds": seconds,
                                             "camera": camera, "acts": acts, "look": look}, models)
        except ValueError as e:
            raise AssistantError(str(e)) from None

    at = []

    def edit(s, origin):
        i = assist_scene(s["scenes"], scene)
        at.append(i)
        old = s["scenes"][i].get("scene3d")
        if shot is None:
            if not old:
                raise AssistantError(f"Scene {i + 1} has no 3D shot to remove")
            s["scenes"][i].pop("scene3d")
            return f"scene {i + 1}'s 3D shot “{old.get('name') or '3D shot'}” removed"
        s["scenes"][i]["scene3d"] = shot
        return (f"scene {i + 1}'s 3D shot set to “{shot.get('name') or '3D shot'}” ({shot['seconds']:g} s, with "
                f"{', '.join(m['name'] for m in shot['cast'])})"
                + (f" in place of “{old.get('name') or '3D shot'}”" if old else ""))
    out = script_change(host, slug, project, edit)
    if shot is None:
        return out
    report = scene3d.shot_report(scene3d.plan_shot(shot, models, (config.W, config.H)))
    out.update(characters=report["characters"], warnings=report["warnings"])
    status = scene3d.blender_status()
    est = host.call("POST", f"/api/projects/{out['project_changed']}/estimate", {"action": "use_scene3d", "scene": at[0]})
    fit = shot_fit(at[0] + 1, shot["seconds"], est.get("placement"))
    if fit:
        out["in_its_scene"] = fit
    if not status["ready"]:
        out["cannot_render_yet"] = status["problem"] + "."
    else:
        out["render_takes"] = "nothing: it is rendered already" if not est["frames"] else \
            est["time"] + (", and waits on a card for the creator's Confirm" if est.get("confirm") else "")
    out["next"] = ("look_at_scene3d with this scene's number shows frames of it before a render; run_action "
                   "use_scene3d for this scene renders it (free; it takes that long) and makes it the scene's visual")
    asset = (common.load_manifest(config.PROJECTS_DIR / out["project_changed"]) + [None] * (at[0] + 1))[at[0]] or {}
    shown = [k for k, v in enumerate([asset] + list(asset.get("shots") or []), 1) if v and v.get("source") == "scene3d"]
    if shown and est["frames"]:   # (the clip the scene shows was made from the shot as it was)
        out["next"] += (". The scene still shows the clip made before this change"
                        + (f" (as shot {shown[0]}: options.shot {shown[0]})" if shown[0] > 1 else ""))
    return out


SOLID_HELP = ("Each shape is {shape, at, size, colour}: shape is ball, box, tube (it stands along y) or cone (its "
              "point up); at is [x, y, z], its middle; size is [across, tall, deep] before it is turned; colour is "
              "#rrggbb; turn is [x, y, z], degrees about each axis in turn ([90, 0, 0] points a cone to the front, "
              "[0, 0, 90] lays a tube across); mouth: true marks the mouth, a flat dark ball on the front of the face, "
              "which opens with its lines.")


@assist_tool("build_character", "Build a 3D character yourself out of basic shapes, into the video's Editor as a 3D "
             "character to cast in 3D shots (free; Blender on the creator's computer makes it in some seconds, and "
             "you get its picture back). Write it standing and facing you, its arms hanging at its sides: x is to "
             "the right of the picture (its own left), y is up from the ground at 0, z is towards you (its front). "
             "It has a body, and may have a head, an arm, a hand, a leg and a foot: write each of those four for one "
             "side only, and the app makes the other side as its mirror. Each part is a few shapes that turn "
             "together about its joint (the neck, a shoulder, a wrist, a hip, an ankle). Eyes, a nose, ears, hair, a "
             "hat and the mouth are shapes of the head; a tail or a pocket, of the body. The app makes its clips: "
             "Idle, Walking (its legs step; without legs its feet do; without either it rocks), Talk, Yes (a nod) "
             "and, with an arm, Wave. It stands on the stage as tall as you build it: a grown character is about 2 "
             "units tall, a small one less (0.5 to 4). " + SOLID_HELP,
             {"project": PROJECT_PROP,
              "name": {"type": "string", "description": "The character's name"},
              "parts": {"type": "object", "description": "Its parts by name: body (needed), head, arm, hand, leg, foot",
                        "properties": {part: {"type": "object", "properties": {
                            "shapes": {"type": "array", "items": {"type": "object"},
                                       "description": f"1 to {scene3d.MAX_SOLIDS} shapes. " + SOLID_HELP},
                            "joint": {"type": "array", "items": {"type": "number"},
                                      "description": "[x, y, z] it turns about; leave it out for the middle of its top "
                                      "(a head: of its bottom; a body: where its legs begin)"}},
                            "required": ["shapes"]} for part in scene3d.SHAPED_PARTS},
                        "required": ["body"]}},
             kind="edit", says=lambda a: f"Building {' '.join(str(a.get('name') or 'a character').split())[:40]} in 3D")
def tool_build_character(host, slug, project, name, parts):
    video = tool_project(host, slug, project)
    edit_guard(video, editor=True)
    doc = host.call("GET", f"/api/projects/{video}/editor").get("doc")
    if not doc:
        raise AssistantError(f"{video} has no edit yet: import_to_editor or the Editor tab starts one")
    before = json.loads(json.dumps(doc))
    out = host.call("POST", f"/api/projects/{video}/editor/build", {"character": {"name": name, "parts": parts}})
    aid = out["asset"]
    made, asset = out["models"][aid], out["doc"]["assets"][aid]
    clips = [c["name"] for c in made["clips"]]
    what = f"the edit: {asset['name']} built in 3D ({len(clips)} clips: {', '.join(clips)})"
    cid = record_change(video, "editor", what, before=before, after_rev=out["doc"]["rev"])
    res = {"change": cid, "done": what, "editor_changed": video, "asset": aid, "clips": clips, "speaks": made["speaks"],
           "holds_in": made["hands"] or "nothing: it has no arms",
           "next": "Cast it in scene3d or a storyboard's 3D beat by its asset id (model). Not as you meant it? undo "
                   "this change, then build it again."}
    portrait = scene3d.model_files(config.PROJECTS_DIR / video, asset)[2]
    if config.ASSISTANT_LOOK and portrait.is_file():
        return ToolImages(res, [(f"{asset['name']} as built, from the front, a little above and to its left",
                                 small_jpeg(portrait, ASSIST_LOOK_EDIT))])
    return res


OBJECT_HELP = SOLID_HELP.split("; mouth:")[0] + "."


@assist_tool("build_object", "Build a thing for a 3D set yourself out of basic shapes, when the place lacks it (a "
             "fountain, a snowman, a cake, a boat, a signpost, a castle): into the video's Editor as a 3D item (free; "
             "Blender on the creator's computer makes it in some seconds, and you get its picture back). It is one "
             "piece that stands still. Write it as it is seen from its front: x is to the right, y is up from the "
             "ground at 0, z is towards you. It stands on the stage as tall as you build it, in units: a grown "
             f"character is about 2 ({scene3d.OBJECT_TALL[0]:g} to {scene3d.OBJECT_TALL[1]:g}). Give it the parts and "
             "colours that make it that thing: several small shapes read better than a few large ones. " + OBJECT_HELP,
             {"project": PROJECT_PROP,
              "name": {"type": "string", "description": "What it is called"},
              "shapes": {"type": "array", "items": {"type": "object"},
                         "description": f"1 to {scene3d.MAX_OBJECT_SOLIDS} shapes. " + OBJECT_HELP}},
             kind="edit", says=lambda a: f"Building {' '.join(str(a.get('name') or 'a thing').split())[:40]} in 3D")
def tool_build_object(host, slug, project, name, shapes):
    video = tool_project(host, slug, project)
    edit_guard(video, editor=True)
    doc = host.call("GET", f"/api/projects/{video}/editor").get("doc")
    if not doc:
        raise AssistantError(f"{video} has no edit yet: import_to_editor or the Editor tab starts one")
    before = json.loads(json.dumps(doc))
    out = host.call("POST", f"/api/projects/{video}/editor/build", {"object": {"name": name, "shapes": shapes}})
    aid = out["asset"]
    asset = out["doc"]["assets"][aid]
    tall = (scene3d.project_models(config.PROJECTS_DIR / video, out["doc"]).get(aid) or {}).get("height")
    what = f"the edit: {asset['name']} built in 3D, a thing for a set"
    cid = record_change(video, "editor", what, before=before, after_rev=out["doc"]["rev"])
    res = {"change": cid, "done": what, "editor_changed": video, "asset": aid,
           "stands": f"{tall:g} units tall" if tall else "as tall as it was built",
           "next": "Stand it in a 3D shot's set by its asset id: stage.items takes {model: this id, at: [across, depth]}, "
                   "with size and turn when it needs them. Not as you meant it? undo this change, then build it again."}
    portrait = scene3d.model_files(config.PROJECTS_DIR / video, asset)[2]
    if config.ASSISTANT_LOOK and portrait.is_file():
        return ToolImages(res, [(f"{asset['name']} as built, from the front, a little above and to its left",
                                 small_jpeg(portrait, ASSIST_LOOK_EDIT))])
    return res


@assist_tool("undo", "Undo one of your changes (by the change id its result gave), through the same save. Refused "
             "when the script or the edit changed since.",
             {"project": PROJECT_PROP, "change": {"type": "string", "description": "The change's id"}},
             kind="edit", says="Undoing a change")
def tool_undo(host, slug, project, change):
    name = tool_project(host, slug, project)
    out = undo_change(host, name, str(change or "").strip())
    turn = _assist_turn.get() or {}
    if turn.get("tid"):
        mark_undone(turn.get("slug"), turn["tid"], out["undone"])
    return out


# ----------------------------------------------------------------------------
# The loop
# ----------------------------------------------------------------------------
def live_blocks(content) -> list[dict]:
    """The blocks of an answer that count: after a fallback block, only what the answering model wrote."""
    if not isinstance(content, list):
        return []
    last = max((k for k, b in enumerate(content) if b.get("type") == "fallback"), default=-1)
    return content[last + 1:] if last >= 0 else content


THINKING = ("thinking", "redacted_thinking")


def outgoing(messages: list[dict], system_role: bool, since: int = 0) -> list[dict]:
    """The thread as it is sent: unchanged, but for the API's rule for an answer that fell back midway (the declined
    model's thinking and tool calls before the last fallback block are left out), the thinking of the answers before
    message `since` (made with another system prompt or other tools: see rebind), and, for a model without
    mid-conversation system messages, each such message folded into the user message before it. A system note that
    no answer followed (its turn failed or was cut off by a restart) is left out: the API wants one followed by an
    answer or last."""
    out: list[dict] = []
    for k, m in enumerate(messages):
        role, content = m["role"], m["content"]
        if role == "system" and k + 1 < len(messages) and messages[k + 1]["role"] != "assistant":
            continue
        if role == "assistant" and not content:   # a bare refusal stored by an older version: nothing to send back
            continue
        if role == "assistant" and isinstance(content, list):
            last = max((j for j, b in enumerate(content) if b.get("type") == "fallback"), default=-1)
            if last >= 0:
                content = [b for j, b in enumerate(content)
                           if j >= last or b.get("type") not in (*THINKING, "tool_use")]
            if k < since:   # (removing every block before a point keeps the later ones valid)
                content = [b for b in content if b.get("type") not in THINKING]
                if not content:
                    continue
        elif role == "system" and not system_role:
            note = {"type": "text", "text": f"{ASSIST_NOTE}{content}</app-note>"}
            if out and out[-1]["role"] == "user":
                prev = out[-1]["content"]
                out[-1] = {"role": "user", "content": ([{"type": "text", "text": prev}] if isinstance(prev, str) else list(prev)) + [note]}
                continue
            role, content = "user", [note]
        out.append({"role": role, "content": content})
    return out


def settle(messages: list[dict]) -> None:
    """Make the thread ready for a new message after a turn that did not finish: tool calls left without results
    get one each (the thread is only ever appended to)."""
    if messages and messages[-1]["role"] == "assistant":
        uses = [b for b in live_blocks(messages[-1]["content"]) if b.get("type") == "tool_use"]
        if uses:
            messages.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": b["id"], "is_error": True,
                 "content": "Not run: the turn ended before this tool ran."} for b in uses]})


# ----------------------------------------------------------------------------
# Pictures the creator attaches, and the notes the Assistant keeps (FR-A37, FR-A38)
# ----------------------------------------------------------------------------
ASSIST_ATTACH_MAX = 10 * 1024 * 1024   # bytes of one picture
ASSIST_ATTACH_COUNT = 4                # pictures with one message
ASSIST_ATTACH_SIDE = 1024              # the longest side of the copy Claude is sent (the original is kept)
ASSIST_ATTACH_TYPES = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}
ASSIST_TEXT_TYPES = {".md": "Markdown", ".markdown": "Markdown", ".txt": "text", ".json": "JSON", ".csv": "CSV",
                     ".tsv": "TSV"}   # files whose text Claude reads with the message (FR-A53)
ASSIST_ATTACH_ID = re.compile(r"^a[0-9a-f]{10}$")
ASSIST_NOTES_MAX = 4000                # characters of one set of notes


def attachment_folder(slug: str | None) -> Path:
    return assist_folder(slug) / "files"


def assist_attach(slug: str | None, tid: str, name, data) -> dict:
    """A picture the creator dropped into the dock (base64), kept with its thread as they sent it, or a text file
    (attach_text); what the thread records of it."""
    from PIL import Image
    thread_path(slug, tid)   # (an unknown thread id is refused before anything is written)
    shown = " ".join(Path(str(name or "")).name.split())[:80] or "picture"
    try:
        raw = base64.b64decode(str(data or ""), validate=True)
    except ValueError:
        raise AssistantError(f"{shown} did not arrive whole: attach it again") from None
    if not raw:
        raise AssistantError(f"{shown} is empty")
    if len(raw) > ASSIST_ATTACH_MAX:
        raise AssistantError(f"{shown} is larger than {ASSIST_ATTACH_MAX // (1024 * 1024)} MB")
    if Path(shown).suffix.lower() in ASSIST_TEXT_TYPES:
        return attach_text(slug, tid, shown, raw)
    try:
        with Image.open(io.BytesIO(raw)) as im:
            kind, (w, h) = im.format, im.size
            im.verify()
    except Exception:   # (Pillow raises many kinds of error for a file that is not a picture)
        kind = None
    if kind not in ASSIST_ATTACH_TYPES:
        raise AssistantError(f"{shown} is not a PNG, JPG or WebP picture, or a .md, .txt, .json or .csv file")
    aid = "a" + uuid.uuid4().hex[:10]
    folder = attachment_folder(slug)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{tid}-{aid}{ASSIST_ATTACH_TYPES[kind]}"
    path.write_bytes(raw)
    return {"id": aid, "name": shown, "file": path.name, "w": w, "h": h}


def text_about(text: str, suffix: str) -> str:
    """What a text file holds, in a few words for the note before its text: a table's rows and columns, a JSON file's
    parts, a document's lines. Raises json.JSONDecodeError or csv.Error for a file that does not read as its kind."""
    label = ASSIST_TEXT_TYPES[suffix]
    if suffix in (".csv", ".tsv"):
        rows = [r for r in csv.reader(io.StringIO(text), delimiter="\t" if suffix == ".tsv" else ",", strict=True)
                if any(c.strip() for c in r)]
        head = [c.strip() for c in rows[0]] if rows else []
        return (f"{label}, {max(len(rows) - 1, 0)} rows under a header of {len(head)} columns: "
                + ", ".join(head[:12]) + (", …" if len(head) > 12 else ""))
    if suffix == ".json":
        data = json.loads(text)
        if isinstance(data, list):
            return f"{label}: a list of {len(data)} items"
        if isinstance(data, dict):
            parts = [f"{k} ({len(v)} items)" if isinstance(v, list) else str(k) for k, v in list(data.items())[:10]]
            return f"{label}: an object with {', '.join(parts)}" + (", …" if len(data) > 10 else "")
        return f"{label}: a single value"
    return f"{label}, {text.count(chr(10)) + 1:,} lines"


def attach_text(slug: str | None, tid: str, shown: str, raw: bytes) -> dict:
    """A text file the creator attached (a script, a storyboard, notes), kept with its thread; what the thread records
    of it. It must be text (UTF-8, or Windows' Western encoding as spreadsheets save it), within ASSISTANT_FILE_CHARS,
    and a JSON or CSV file must read as one. Its line endings are kept as \\n."""
    suffix = Path(shown).suffix.lower()
    if b"\x00" in raw:
        raise AssistantError(f"{shown} is not a text file")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = raw.decode("cp1252")
        except UnicodeDecodeError:
            raise AssistantError(f"{shown} is not UTF-8 text: save it as UTF-8 and attach it again") from None
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        raise AssistantError(f"{shown} is empty")
    if len(text) > config.ASSISTANT_FILE_CHARS:
        raise AssistantError(f"{shown} has {len(text):,} characters, more than the {config.ASSISTANT_FILE_CHARS:,} "
                             "Settings → Assistant allow (ASSISTANT_FILE_CHARS)")
    try:
        about = text_about(text, suffix)
    except json.JSONDecodeError as e:
        raise AssistantError(f"{shown} is not valid JSON ({e.msg} at line {e.lineno}, column {e.colno}): fix it, or "
                             "attach it as a .txt file") from None
    except csv.Error as e:
        raise AssistantError(f"{shown} does not read as {ASSIST_TEXT_TYPES[suffix]} ({e})") from None
    aid = "a" + uuid.uuid4().hex[:10]
    folder = attachment_folder(slug)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{tid}-{aid}{suffix}"
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return {"id": aid, "name": shown, "file": path.name, "kind": "text", "format": ASSIST_TEXT_TYPES[suffix],
            "chars": len(text), "about": about}


def attachment_text(slug: str | None, a: dict) -> str:
    """The text of a file attached in a thread."""
    return (attachment_folder(slug) / a["file"]).read_text(encoding="utf-8")


def attachment_file(slug: str | None, tid: str | None, aid) -> tuple[dict, Path]:
    """A picture or a text file attached in this thread, and its file."""
    aid = str(aid or "").strip()
    a = (thread_load(slug, tid).get("attachments") or {}).get(aid) if tid and ASSIST_ATTACH_ID.match(aid) else None
    path = attachment_folder(slug) / a["file"] if a else None
    if not a or not path.exists():
        raise AssistantError(f"There is no attachment {aid!r} in this thread: the creator can attach the picture again")
    return a, path


def attachment_block(path: Path) -> dict:
    """The copy of a picture Claude is sent: at most ASSIST_ATTACH_SIDE pixels a side, JPEG, transparency on white."""
    from PIL import Image
    with Image.open(path) as src:
        im = src.convert("RGBA")
    flat = Image.new("RGB", im.size, "white")
    flat.paste(im, mask=im.getchannel("A"))
    flat.thumbnail((ASSIST_ATTACH_SIDE, ASSIST_ATTACH_SIDE))
    buf = io.BytesIO()
    flat.save(buf, "JPEG", quality=85)
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                        "data": base64.b64encode(buf.getvalue()).decode("ascii")}}


@assist_tool("save_attachment", "Keep a picture the creator attached in this thread (its id is in the note before it): "
             "as a scene's visual (place visual: shot 1 is the scene's main visual, 2 to 4 its extra shots; it "
             "replaces what that shot shows), or in the Editor's media (place editor: in the bin, not yet on the "
             "timeline; editor_apply can then place it, Undo removes it). Its provenance reads “Your file via the "
             "Assistant”. Free.",
             {"project": PROJECT_PROP, "attachment": {"type": "string", "description": "The attachment's id (a…)"},
              "place": {"type": "string", "enum": ["visual", "editor"]},
              "scene": {"type": "integer", "description": "place visual: the scene's number from 1; else 0"},
              "shot": {"type": "integer", "description": "place visual: 1 (the main visual) to 4; else 0"}},
             kind="edit", says=lambda a: "Adding the picture to the Editor's media" if a.get("place") == "editor"
             else f"Using the picture for scene {a.get('scene')}")
def tool_save_attachment(host, slug, project, attachment, place, scene, shot):
    name = tool_project(host, slug, project)
    turn = _assist_turn.get() or {}
    a, path = attachment_file(turn.get("slug"), turn.get("tid"), attachment)
    if a.get("kind") == "text":
        raise AssistantError(f"{a['name']} is a text file, not a picture: its text is in the creator's message")
    upload = {"file": (path, f"{Path(a['name']).stem or 'picture'}{path.suffix}")}
    edit_guard(name, editor=place == "editor")
    if place == "editor":
        ed = host.call("GET", f"/api/projects/{name}/editor")
        if not ed.get("doc"):
            raise AssistantError(f"{name} has no edit yet: import_to_editor (or the Editor tab) starts one")
        r = host.call("POST", f"/api/projects/{name}/editor/media", {"name": a["name"], "via": "assistant"}, files=upload)
        what = f"the picture {a['name']} added to the Editor's media"
        cid = record_change(name, "editor", what, before=ed["doc"], after_rev=r["doc"]["rev"])
        return {"change": cid, "done": what, "editor_changed": name, "asset": r.get("asset")}
    if place != "visual":
        raise AssistantError("place is visual or editor")
    scenes = (host.call("GET", f"/api/projects/{name}").get("script") or {}).get("scenes") or []
    i = assist_scene(scenes, scene)
    shot = shot if isinstance(shot, int) and not isinstance(shot, bool) and shot > 0 else 1
    host.call("POST", f"/api/projects/{name}/scenes/{i}/visual", {"shot": shot, "via": "assistant"}, files=upload)
    what = f"the picture {a['name']} used for scene {i + 1}" + (f" (shot {shot})" if shot > 1 else "")
    assist_activity(name, what)
    return {"done": what, "project_changed": name}


def notes_path(slug: str | None) -> Path:
    return assist_folder(slug) / "notes.md"


def notes_load(slug: str | None) -> str:
    path = notes_path(slug)
    return path.read_text(encoding="utf-8").strip() if path.exists() else ""


def notes_save(slug: str | None, text) -> str:
    """The notes as the creator edited them in the dock (or with a note added); empty removes them."""
    text = "\n".join(line.rstrip() for line in str(text or "").replace("\r\n", "\n").split("\n")).strip()
    if len(text) > ASSIST_NOTES_MAX:
        raise AssistantError(f"The notes are longer than {ASSIST_NOTES_MAX:,} characters: shorten them first")
    path = notes_path(slug)
    if not text:
        path.unlink(missing_ok=True)
        return ""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text + "\n", encoding="utf-8")
    return text


@assist_tool("remember", "Keep a short note the creator asks you to remember (a preference, a decision, a fact about "
             "their channel or this video). In a video's thread with project empty it is kept for that video; in a "
             "general thread with project empty, for all their videos. Your notes are part of your instructions in "
             "every later conversation, and the creator reads and edits them from the dock's Notes.",
             {"project": PROJECT_PROP, "note": {"type": "string", "description": "The note, in one sentence"}},
             kind="edit", says="Noting that")
def tool_remember(host, slug, project, note):
    name = str(project or "").strip() or slug
    if name and not (ASSIST_SLUG.match(name) and (config.PROJECTS_DIR / name).is_dir()):
        raise AssistantError(f"There is no video {name!r}: call list_projects for the slugs")
    note = " ".join(str(note or "").split())
    if not note:
        raise AssistantError("The note is empty")
    if len(note) > 300:
        raise AssistantError("Keep a note to one sentence (300 characters at most)")
    notes = notes_load(name)
    notes_save(name, (notes + "\n" if notes else "") + f"- {note}")
    if name:
        assist_activity(name, f"noted “{note}”")
    return {"done": f"noted for {name if name else 'all videos'}: {note}", "where": "the dock's Notes"}


def context_text(context, slug: str | None) -> str:
    """The system note after the creator's message: the time and what they are looking at."""
    c = context if isinstance(context, dict) else {}
    parts = [f"Now: {datetime.now():%Y-%m-%d %H:%M}."]
    route = str(c.get("route") or "")[:120]
    where = str(c.get("where") or "")[:160]
    if route or where:
        parts.append(f"The creator is on {where or 'the page'}" + (f" ({route})" if route else "") + ".")
    if isinstance(c.get("scene"), int) and c["scene"] > 0:
        parts.append(f"Scene {c['scene']} is selected.")
    frame = c.get("frame")
    if c.get("tab") == "editor" and isinstance(frame, (int, float)) and not isinstance(frame, bool) and frame >= 0:
        parts.append(f"In the Editor the playhead is at {assist_seconds(frame)} s.")
    clip = c.get("clip") if isinstance(c.get("clip"), dict) else {}
    if clip.get("id"):
        parts.append(f"The selected clip is “{str(clip.get('name') or '')[:80]}” (id {str(clip['id'])[:40]}, on the "
                     f"{str(clip.get('track') or '?')[:20]} track).")
    if c.get("dirty"):
        parts.append("They have unsaved script changes on the page.")
    if c.get("editor_dirty"):
        parts.append("They have unsaved changes in the Editor.")
    if slug:
        parts.append(f"This thread is about the video {slug}.")
    return " ".join(parts)


def binding_print(system: list[dict], tools: list[dict]) -> str:
    """What the API ties a thinking block to besides the messages before it: the system prompt and the set of tools
    (their order does not count)."""
    import hashlib
    tools_set = sorted(json.dumps(t, sort_keys=True) for t in tools)
    return hashlib.sha256(json.dumps([system, tools_set], sort_keys=True).encode()).hexdigest()[:20]


def rebind(binding: dict, print_: str, messages: list[dict], why: str = "") -> None:
    """A thread's `binding`: the print of the system prompt and tools its thinking was made with, and the message
    from which that thinking is sent back (`since`). When the print changes (the app was updated; the video's brief
    or the notes changed), the thinking made before is left out from then on: a block replayed under another system
    prompt or other tools is refused by the API ("bound to a different conversation"). The messages stay as they
    are, and so do the tool calls and results."""
    if binding.get("print") == print_ and not why:
        return
    stale = any(b.get("type") in THINKING for m in messages[binding.get("since", 0):]
                if m["role"] == "assistant" and isinstance(m["content"], list) for b in m["content"])
    if stale:
        common.log(f"Assistant: {why or 'the instructions or tools changed since this thread last ran'}: its earlier "
                   "thinking is no longer sent back (its messages are)")
    binding.update(print=print_, since=max(int(binding.get("since") or 0), len(messages)))


def binding_drops(resp) -> int:
    """How many thinking blocks the API left out of a request because the thread had changed before them."""
    out = 0
    for t in getattr(resp, "input_transformations", None) or []:
        get = t.get if isinstance(t, dict) else (lambda k, t=t: getattr(t, k, None))
        out += get("type") == "thinking_dropped" and get("reason") == "prefix_binding_mismatch"
    return out


def bound_elsewhere(error) -> bool:
    """A 400 for a thinking block that no longer matches its conversation."""
    return getattr(error, "status_code", None) == 400 and "bound to a different conversation" in str(error)


def system_text() -> str:
    """The instructions, with the numbers Settings give them."""
    return ASSIST_SYSTEM.replace("{max_chips}", str(config.ASSISTANT_MAX_CHIPS)) + (ASSIST_SYSTEM_3D if config.SCENES_3D else "")


def system_blocks(slug: str | None, host) -> list[dict]:
    blocks = [{"type": "text", "text": system_text()}]
    if slug:
        blocks.append({"type": "text", "text": f"This thread belongs to the video with the slug {slug}; tools whose "
                       "`project` is left empty work on it."})
        brief = brief_text(common.load_meta(config.PROJECTS_DIR / slug).get("brief"),
                           channels.project_channel(config.PROJECTS_DIR / slug)["age"])
        if brief:
            blocks.append({"type": "text", "text": f"This video's brief: {brief}. Keep your suggestions to it."})
        notes = notes_load(slug)
        if notes:
            blocks.append({"type": "text", "text": f"Your notes about this video (the creator asked you to remember "
                           f"them):\n{notes}"})
    else:
        blocks.append({"type": "text", "text": "This is a general thread, not about one video: pass a slug from "
                       "list_projects to the tools that work on a video."})
    notes = notes_load(None)
    if notes:
        blocks.append({"type": "text", "text": f"Your notes about all the creator's videos (they asked you to "
                       f"remember them):\n{notes}"})
    return blocks


def assist_request(host, slug: str | None, messages: list[dict], last_input: int, final: bool,
                   binding: dict | None = None):
    """One request to Claude for this thread (see docs/ASSISTANT_PLAN.md, D4), streamed when ASSISTANT_STREAM is on
    (streamed()). An optional part of the request the API refuses with a 400 (the server-side fallback, automatic
    caching or its hour-long lifetime, compaction, the mid-conversation system note, the thinking binding control) is left out from then on
    for this model, and the request is sent again without it. `binding` (the thread's, updated here) says from which
    message thinking is sent back; a block the API still finds bound elsewhere is dropped by the API
    (prefix_mismatch_behavior "drop_block"), or, where that control is refused, all of it before now is left out
    and the request sent once more."""
    model = config.ASSISTANT_MODEL
    client = claude.anthropic_client()
    binding = {} if binding is None else binding
    system, tools = system_blocks(slug, host), assist_definitions()
    rebind(binding, binding_print(system, tools), messages)
    for _ in range(6):
        off = {feature for m, feature in _assist_unsupported if m == model}
        betas = []
        call = {"model": model, "max_tokens": ASSIST_MAX_TOKENS, "system": system,
                "tools": tools, "output_config": {"effort": config.ASSISTANT_EFFORT},
                "messages": outgoing(messages, "system_role" not in off, int(binding.get("since") or 0))}
        if "cache_control" not in off:   # (an hour: a creator who comes back within it is read from the cache)
            call["cache_control"] = {"type": "ephemeral",
                                     **({"ttl": "1h"} if config.ASSISTANT_CACHE_HOUR and "cache_ttl" not in off else {})}
        if config.ASSISTANT_FALLBACK and "fallbacks" not in off:
            betas.append(ASSIST_FALLBACK_BETA)
            call["fallbacks"] = "default"
        if "thinking_binding" not in off:   # (a stale thinking block is dropped instead of failing the request)
            betas.append(ASSIST_BINDING_BETA)
            call["thinking"] = {"type": "adaptive", "block_binding": {"prefix_mismatch_behavior": "drop_block"}}
        # (a thread Claude has summarised asks from then on: the API takes its compaction block back only so, and
        # after a summary the prompt is short again)
        # shortcut: a model that refuses compaction cannot go on with a thread already summarised (the API's 400 is
        # the turn's error); put the summary in as text for it if such a model is ever chosen
        summarised = any(b.get("type") == "compaction" for m in call["messages"] if isinstance(m["content"], list)
                         for b in m["content"])
        if (last_input > ASSIST_COMPACT_AT or summarised) and "context_management" not in off:
            betas.append(ASSIST_COMPACT_BETA)
            call["context_management"] = {"edits": [{"type": "compact_20260112"}]}
        if final:
            call["tool_choice"] = {"type": "none"}
        if betas:
            call["betas"] = betas
        try:
            return streamed(client, call) if config.ASSISTANT_STREAM else client.beta.messages.create(**call)
        except Exception as e:   # noqa: BLE001 - only a refused optional part is retried; the rest is the turn's error
            if unfetched_picture(e) and drop_linked_pictures(messages):
                common.log("Claude could not fetch a picture by its link; asking again with a note in its place")
                continue
            if bound_elsewhere(e) and int(binding.get("since") or 0) < len(messages):
                rebind(binding, binding["print"], messages, "Claude found its earlier thinking bound to another "
                       "version of this thread")
                continue
            feature = refused_feature(e, call)
            if feature is None:
                raise
            common.log(f"Claude refused {feature} for {model}; asking again without it")
            _assist_unsupported.add((model, feature))
    raise AssistantError("Claude refused the request's shape")


def streamed(client, call: dict):
    """The request streamed: the answer's text goes to the turn's `live(text so far, request)` as it arrives (it
    starts again when a fallback model takes over midway: what the declined model wrote does not count), and the
    creator's Stop ends the request where it is (stopped_answer). Returns the message as the API sent it."""
    turn = _assist_turn.get() or {}
    live, stopped, request = turn.get("live"), turn.get("stopped") or (lambda: False), turn.get("request", 0)
    show = (lambda text: live(text, request)) if live else (lambda text: None)
    text, received = "", 0
    show(text)
    with client.beta.messages.stream(**call) as stream:
        for event in stream:
            kind = getattr(event, "type", None)
            if kind == "content_block_start":
                block = getattr(getattr(event, "content_block", None), "type", None)
                if block == "fallback":
                    text = ""
                    show(text)
                elif block == "text" and text:
                    text += "\n\n"   # (each text block is an answer of its own in the thread)
            elif kind == "content_block_delta":
                delta = event.delta
                piece = (getattr(delta, "text", None) or getattr(delta, "partial_json", None)
                         or getattr(delta, "thinking", None) or "")
                received += len(piece)
                if getattr(delta, "type", None) == "text_delta" and piece:
                    text += piece
                    show(text)
            if stopped():
                return stopped_answer(stream, received)
        return stream.get_final_message()


def stopped_answer(stream, received: int):
    """What had arrived when the creator pressed Stop, as the request's answer (stop_reason "stopped"): its text after
    any fallback (a tool call or thinking cut off midway could not be sent back), and its usage, the output counted
    as at least a token for every four characters received (thinking that is not shown cannot be counted)."""
    try:
        snap = stream.current_message_snapshot
    except AssertionError:   # (Stop before the answer began: nothing to keep, and no usage was reported)
        snap = None
    if snap is None:
        return SimpleNamespace(content=[], stop_reason="stopped", usage=None, model=config.ASSISTANT_MODEL)
    content = [b if isinstance(b, dict) else b.to_dict() for b in snap.content]
    usage = getattr(snap, "usage", None)
    if usage is not None:
        usage.output_tokens = max(int(getattr(usage, "output_tokens", 0) or 0), -(-received // 4))
    kept = [b for b in live_blocks(content) if b.get("type") == "text" and str(b.get("text") or "").strip()]
    return SimpleNamespace(content=kept, stop_reason="stopped", usage=usage,
                           model=getattr(snap, "model", None) or config.ASSISTANT_MODEL)


def unfetched_picture(error) -> bool:
    """A 400 about a picture the API was to fetch by its link (a search result's, seen with look_at_visuals)."""
    text = str(error).lower()
    return getattr(error, "status_code", None) == 400 and "url" in text and any(
        w in text for w in ("image", "download", "fetch", "retriev"))


def drop_linked_pictures(messages: list[dict]) -> bool:
    """Put a note in place of every picture of the thread sent by its link (kept so: the thread is sent again with
    each request). Whether there was one."""
    found = False
    for m in messages:
        if m["role"] != "user" or not isinstance(m["content"], list):
            continue
        for block in m["content"]:
            inner = block.get("content") if block.get("type") == "tool_result" else None
            for k, b in enumerate(inner if isinstance(inner, list) else []):
                if b.get("type") == "image" and (b.get("source") or {}).get("type") == "url":
                    inner[k] = {"type": "text", "text": f"[The picture at {b['source'].get('url')} could not be "
                                                        "fetched, so it is not shown.]"}
                    found = True
    return found


def refused_feature(error, call: dict) -> str | None:
    """Which optional part of this request a 400 is about, if any."""
    if getattr(error, "status_code", None) != 400:
        return None
    text = str(error).lower()
    system_note = any(m["role"] == "system" for m in call["messages"])
    for feature, words, sent in (("system_role", ("role 'system'", "role \"system\"", "system role"), system_note),
                                 ("thinking_binding", ("block_binding", "thinking-binding", "adaptive"), "thinking" in call),
                                 ("fallbacks", ("fallback",), "fallbacks" in call),
                                 ("context_management", ("context_management", "compact"), "context_management" in call),
                                 ("cache_ttl", ("ttl",), "ttl" in (call.get("cache_control") or {})),
                                 ("cache_control", ("cache_control",), "cache_control" in call)):
        if sent and any(w in text for w in words):
            return feature
    return None


def answered_by(resp) -> tuple[str, bool]:
    """The model that answered and whether a fallback model served the answer."""
    iterations = getattr(getattr(resp, "usage", None), "iterations", None) or []
    served = [it for it in iterations if getattr(it, "type", "") == "fallback_message"]
    model = getattr(resp, "model", None) or config.ASSISTANT_MODEL
    return (getattr(served[-1], "model", None) or model, True) if served else (model, False)


def refusal_text(resp) -> str:
    details = getattr(resp, "stop_details", None)
    return getattr(details, "explanation", None) or "no reason given"


def run_turn(host, slug: str | None, tid: str, text: str = "", context=None, turn_id: str | None = None,
             stopped=lambda: False, decision: dict | None = None, waiting=None, attachments=None,
             live=None) -> None:
    """One turn of a thread: the creator's message (or their decision on the card the last turn ended with), then
    requests and tool calls until Claude answers, a paid action waits on its card, the turn reaches
    ASSISTANT_MAX_STEPS tool calls (then Claude is asked to say what it did and what is left), or the creator stops
    it. Everything is saved as it happens, so a restart loses at most the step that was running. `waiting` is told
    which job the turn waits for (and None when it stops waiting). `attachments`: the pictures sent with the
    message (assist_attach), each given to Claude after a note naming it. `live` is told the answer's text so far as
    it streams (ASSISTANT_STREAM), with the number of the turn's request it belongs to."""
    t = thread_load(slug, tid)
    messages = t["messages"]
    turns = t["turns"]
    cards = dict(t.get("cards") or {})
    pending = t.get("pending") or None
    state = {"slug": slug, "tid": tid, "context": context if isinstance(context, dict) else {}, "stopped": stopped,
             "waiting": waiting, "live": live, "request": 0}
    token = _assist_turn.set(state)
    text = str(text or "").strip()
    if decision is None and not text and not attachments:
        _assist_turn.reset(token)
        raise AssistantError("Type a message first")
    if decision is not None and not pending:
        _assist_turn.reset(token)
        raise AssistantError("No card is waiting in this thread")
    turn = {"id": turn_id, "at": datetime.now().isoformat(timespec="seconds"), "start": len(messages),
            "end": None, "usd": 0.0, "priced": True, "model": None, "fallback": False, "steps": 0,
            "status": "running", "note": None}
    turns.append(turn)
    resumed = decision is not None   # (the turn goes on from the card, with no message of the creator's)
    if pending and decision is None:   # a new message while a card waits declines the card first (FR-A24)
        decision = {"status": "declined", "why": "the creator sent a new message instead of deciding"}
    if pending:
        cid = pending["tool_use_id"]
        cards[cid] = dict(cards[cid], status=decision["status"], job=(decision.get("job") or {}).get("id"),
                          job_label=(decision.get("job") or {}).get("label"), error=decision.get("error"),
                          project=decision.get("project") or cards[cid].get("project"))
    title = t.get("title") or " ".join(text.split()[:8])[:80] or \
        ((attachments[0]["name"] if attachments[0].get("kind") == "text" else "A picture") if attachments else "")
    marks = unmark_asked(t, text) if text else None   # (a suggestion asked for again: what happens now shows)
    thread_update(slug, tid, messages=messages, turns=turns, title=title, cards=cards, pending=None,
                  **({"marks": marks} if marks is not None else {}))
    binding = dict(t.get("binding") or {})   # (from which message thinking is sent back: rebind)
    last_input = int((turns[-2] if len(turns) > 1 else {}).get("input") or 0)
    max_steps = max(1, int(config.ASSISTANT_MAX_STEPS))
    status, note = "done", None
    requests = 0
    try:
        if pending:   # the card's result: the job's outcome once it finishes, or why it did not start
            try:
                out, bad = card_outcome(host, cards[cid], decision, cid)
            except AssistantError as e:   # (the job vanished: the web interface restarted while it ran)
                out, bad = f"The job's outcome is not known: {e}", True
            messages.append({"role": "user", "content": card_results(t, {
                "type": "tool_result", "tool_use_id": cid, "content": out, **({"is_error": True} if bad else {})})})
            cards = dict(thread_load(slug, tid).get("cards") or {})   # (a plan kept its steps' states there)
        settle(messages)
        if not resumed:
            # (after the tool results settle() added, or a message whose turn failed, this is a second user message
            # in a row: the API combines consecutive user turns, and the dock shows each with its own turn)
            content, kept = [], dict(t.get("attachments") or {})
            for a in attachments or []:
                if a.get("kind") == "text":   # (its text, whole, in the note the dock does not show)
                    content.append({"type": "text", "text": f"{ASSIST_NOTE}The creator attached a file: {a['name']} "
                                    f"({a['about']}; {a['chars']:,} characters), attachment {a['id']}. Its text "
                                    f"follows.</app-note>\n<file name=\"{a['name']}\">\n{attachment_text(slug, a)}\n"
                                    "</file>"})
                else:
                    content += [{"type": "text", "text": f"{ASSIST_NOTE}The creator attached a picture: {a['name']} "
                                 f"({a['w']}×{a['h']}), attachment {a['id']}.</app-note>"},
                                attachment_block(attachment_folder(slug) / a["file"])]
                kept[a["id"]] = dict(a, msg=len(messages))
            if text:
                content.append({"type": "text", "text": text})
            messages.append({"role": "user", "content": content})
            listed = suggestions_note(dict(t, cards=cards, pending=None, marks=t.get("marks") if marks is None else marks))
            messages.append({"role": "system", "content": context_text(context, slug) + listed})
            if attachments:
                thread_update(slug, tid, attachments=kept)
        thread_update(slug, tid, messages=messages, turns=turns)
        while True:
            if stopped():
                status = "stopped"
                break
            requests += 1
            state["request"] = requests
            final = turn["steps"] >= max_steps or requests > max_steps + 4   # (pause_turn answers count too)
            if final:
                messages.append({"role": "system", "content": f"This turn has used its {max_steps} tool calls. "
                                 "Without calling tools, say what you did and what is left to do."})
            answered = any(m["role"] == "assistant" for m in messages)
            resp = assist_request(host, slug, messages, last_input, final, binding)
            if binding_drops(resp):   # (the API dropped thinking bound to another version of the thread: not sent again)
                common.log(f"Assistant: Claude left out {binding_drops(resp)} thinking block(s) bound to another "
                           "version of this thread; they are not sent again")
                binding["since"] = max(int(binding.get("since") or 0), len(messages))
            usd = claude.record_usage(config.ASSISTANT_MODEL, "assistant", [resp])
            usage = getattr(resp, "usage", None)
            if usage is not None:   # (none when Stop came before the answer began)
                last_input = sum(int(getattr(usage, k, 0) or 0) for k in
                                 ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
                turn["input"] = last_input
                turn["priced"] = turn["priced"] and usd is not None
                written = int(getattr(usage, "cache_creation_input_tokens", 0) or 0)
                if answered and written >= ASSIST_REREAD and not int(getattr(usage, "cache_read_input_tokens", 0) or 0):
                    turn["reread"] = max(int(turn.get("reread") or 0), written)   # (its cached copy had expired)
            turn["usd"] = round(turn["usd"] + (usd or 0), 6)
            turn["model"], fell_back = answered_by(resp)
            turn["fallback"] = turn["fallback"] or fell_back
            reason = resp.stop_reason
            content = [b if isinstance(b, dict) else b.to_dict() for b in resp.content]
            if content and reason != "refusal":   # (what a declined answer had begun is neither kept nor sent back)
                messages.append({"role": "assistant", "content": content})
            thread_update(slug, tid, messages=messages, turns=turns, binding=binding)
            if reason == "stopped":   # (Stop while the answer streamed: what it had written is kept)
                status = "stopped"
                break
            if reason == "refusal":
                status, note = "refusal", refusal_text(resp)
                break
            if reason == "max_tokens":
                status = "max_tokens"
                break
            if reason == "pause_turn":
                continue
            uses = [b for b in live_blocks(content) if b.get("type") == "tool_use"]
            if reason != "tool_use" or not uses or final:
                status = "max_steps" if final else "done"
                break
            results, hold = [], None
            for b in uses:
                if stopped():
                    out, bad = "Not run: the creator pressed Stop.", True
                elif turn["steps"] >= max_steps:
                    out, bad = f"Not run: this turn has reached its limit of {max_steps} tool calls.", True
                else:
                    turn["steps"] += 1
                    try:
                        out, bad = run_tool(host, slug, b.get("name"), b.get("input"))
                    except CardNeeded as c:
                        if hold is None:
                            hold = (b["id"], dict(c.card, status="waiting"), len(results))
                            continue
                        out, bad = "Not started: one card at a time. Ask for this again once the creator has " \
                                   "decided on the first.", True
                results.append({"type": "tool_result", "tool_use_id": b["id"], "content": out,
                                **({"is_error": True} if bad else {})})
            if hold:   # the turn ends with the card shown; the creator's decision resumes it (FR-A24)
                cards[hold[0]] = hold[1]
                thread_update(slug, tid, messages=messages, turns=turns, cards=cards,
                              pending={"tool_use_id": hold[0], "results": results, "at": hold[2]})
                status = "waiting"
                break
            messages.append({"role": "user", "content": results})
            thread_update(slug, tid, messages=messages, turns=turns)
    except Exception as e:
        status, note = "failed", str(e) or type(e).__name__
        raise AssistantError(f"The Assistant's request failed: {note}") from e
    finally:
        _assist_turn.reset(token)
        turn["status"], turn["note"], turn["end"] = status, note, len(messages)
        thread_update(slug, tid, messages=messages, turns=turns)


# ----------------------------------------------------------------------------
# What the dock shows
# ----------------------------------------------------------------------------
def tool_data(result: str) -> dict:
    try:
        data = json.loads(result)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def tool_open(name: str, result: str, bad: bool) -> dict | None:
    """The chip under a tool line that opens a page: the page open_page opened, or the Settings section read."""
    if bad:
        return None
    data = tool_data(result)
    if name == "open_page" and data.get("opened"):
        return {"route": data["opened"], "label": data.get("label") or data["opened"]}
    sections = data.get("sections") if name == "settings_values" else None
    if sections and len(sections) == 1:
        return {"route": sections[0]["route"], "label": f"Settings → {sections[0]['title'].split(' (')[0]}"}
    return None


def tool_change(result: str, bad: bool, undone: set) -> dict | None:
    """The change card of an edit tool's result: what changed, which page shows it, and whether it was undone."""
    data = {} if bad else tool_data(result)
    if not data.get("change"):
        return None
    editor = bool(data.get("editor_changed"))
    return {"id": data["change"], "what": data.get("done") or "", "kind": "editor" if editor else "script",
            "project": data.get("editor_changed") or data.get("project_changed"), "undone": data["change"] in undone,
            "to_voice": data.get("narration_to_voice") or []}


def tool_refresh(result: str, bad: bool, editor_only: bool = False) -> dict | None:
    """The page an edit without an Undo changed (a picture used for a scene, the scenes put into the Editor, a job's
    result placed on the timeline), for the dock to reload once the turn ends. After a job only the Editor's
    placements count: the pages follow their own jobs."""
    data = {} if bad else tool_data(result)
    if data.get("editor_changed"):
        return {"kind": "editor", "project": data["editor_changed"]}
    if data.get("project_changed") and not editor_only:
        return {"kind": "project", "project": data["project_changed"]}
    return None


def tool_job(result: str, bad: bool) -> dict | None:
    """The job a run_action result reports: which, its state, and the video."""
    data = tool_data(result)
    if not data.get("job") or not data.get("label"):
        return None
    return {"id": data["job"], "label": data["label"], "status": data.get("status"), "error": data.get("error"),
            "project": data.get("project_changed")}


def tool_picker(use: dict, result: str, bad: bool, picks: dict) -> dict | None:
    """The picker card of a search_visuals result: its candidates, and the one the creator picked."""
    if use.get("name") != "search_visuals" or bad:
        return None
    data = tool_data(result)
    if not data.get("results"):
        return None
    keys = ("id", "kind", "provider", "title", "thumb", "seconds", "credit", "current")
    return {"tool": use.get("id"), "scene": data.get("scene"), "query": data.get("query"),
            "results": [{k: r[k] for k in keys if r.get(k) is not None} for r in data["results"][:12]],
            "picked": picks.get(use.get("id"))}


# ----------------------------------------------------------------------------
# Suggestions (FR-A47): every fix chip of the thread's answers, in the order offered, with what became of it: open
# until the creator asks for it (a click on the chip, the list's Ask, or one line of a message asking for several),
# then done (something changed: an edit that was not undone, a job that finished or was confirmed, a result placed, a
# candidate the creator picked), answered (the reply changed nothing), failed (a tool or its job failed and nothing
# changed, or the turn failed), declined (its card was answered Not now) or, until that turn ends, asked. A turn cut
# short (Stop, the limit of tool calls, a restart) goes on with the next message unless that asks for another item.
# A mark by the creator (the list's Skip, Done, Reopen, one or several at once) or by Claude (the suggestions tool)
# stands until the item is asked for again. What is not done is named to Claude with each message (FR-A63).
# ----------------------------------------------------------------------------
FIX_CHIP = re.compile(r"\[([^\]]+)\]\(#fix\)")
SUGGESTION_MARKS = ("done", "skipped", "open")
SUGGESTION_NOTE = 200
SUGGESTION_OPEN = ("open", "answered", "failed", "declined")   # not done and not set aside: what a message's note names
SUGGESTION_TOLD = 25   # how many of them one note names
SUGGESTION_CUT = ("card", "waiting", "max_steps", "max_tokens", "stopped", "interrupted")   # a turn that may go on


def suggestion_key(label) -> str:
    """How a chip is told apart: its words, in lower case, without the full stop at the end."""
    return " ".join(str(label or "").lower().split()).rstrip(" .!?:;")


def asked_keys(text: str) -> list[str]:
    """The suggestions a message asks for: the whole message, or each line of a list in it."""
    whole = suggestion_key(text)
    lines = [suggestion_key(re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", line)) for line in str(text or "").splitlines()
             if re.match(r"^\s*(?:[-*•]|\d+[.)])\s+", line)]
    return [whole] + [k for k in lines if k and k != whole]


def suggestion_outcome(outcome: dict, status: str | None = None, note: str | None = None) -> tuple[str, str | None]:
    """What became of the suggestions a turn was asked for, and why: from what its tools did and how it ended."""
    if outcome["declined"]:
        return "declined", "nothing was started"
    if status in ("failed", "refusal"):
        return "failed", note or "the answer failed"
    if outcome["acted"]:
        return "done", None
    if outcome["error"]:
        return "failed", outcome["error"]
    return "answered", "its change was undone" if outcome["undone"] else "nothing was changed"


def suggestion_list(t: dict, items: list[dict]) -> list[dict]:
    """The thread's suggestions from its view's items (see above), with the marks in `t["marks"]` on top."""
    entries: dict[str, dict] = {}
    asked: list[dict] = []
    outcome: dict = {}

    def close(state: str, note: str | None) -> None:
        for e in asked:
            e["state"] = state
            e.pop("note", None)
            if note:
                e["note"] = note[:SUGGESTION_NOTE]

    for it in items:
        kind = it.get("type")
        if kind == "assistant":
            for label in FIX_CHIP.findall(it.get("text") or ""):
                key = suggestion_key(label)
                if key and key not in entries:
                    entries[key] = {"key": key, "label": " ".join(label.split()), "state": "open"}
        elif kind == "user":
            now = [entries[k] for k in asked_keys(it.get("text")) if k in entries]
            if asked and now:   # (a turn cut short, and something else is asked: what it did by then stands)
                close(*suggestion_outcome(outcome))
            if now or not asked:   # (words that name none of them go on with a turn cut short: "Continue.")
                asked, outcome = now, {"error": None, "acted": False, "declined": False, "undone": False}
            for e in now:
                e["state"] = "asked"
                e.pop("note", None)
        elif kind == "tool" and asked:
            card, job, change = it.get("card") or {}, it.get("job") or {}, it.get("change") or {}
            if it.get("error") and not card:
                outcome["error"] = outcome["error"] or str(it["error"])
            if job.get("status") == "failed":
                outcome["error"] = outcome["error"] or (f"{job.get('label') or 'its job'} failed"
                                                        + (f": {job['error']}" if job.get("error") else ""))
            if change.get("undone"):
                outcome["undone"] = True
            if ((change and not change.get("undone")) or it.get("refresh") or (it.get("picker") or {}).get("picked")
                    or job.get("status") == "done"
                    or (card.get("status") == "confirmed" and job.get("status") != "failed")):
                outcome["acted"] = True
            if card.get("status") == "declined":
                outcome["declined"] = True
        elif kind == "turn" and asked:
            status = it.get("status")
            if status in SUGGESTION_CUT and not outcome["declined"]:
                continue   # (it goes on after the card, or with the next message: still asked)
            close(*suggestion_outcome(outcome, status, it.get("note")))
            asked = []
    for key, mark in (t.get("marks") or {}).items():
        if key in entries and mark.get("state") in SUGGESTION_MARKS:
            e = entries[key]
            e.pop("note", None)
            e.update(state=mark["state"], by=mark.get("by") or "creator")
            if mark.get("note"):
                e["note"] = str(mark["note"])[:SUGGESTION_NOTE]
    return list(entries.values())


def mark_suggestions(slug: str | None, tid: str, marks, by: str = "creator", lenient: bool = False) -> list[dict]:
    """Mark several of the thread's suggestions done, skipped (with why) or open again, in one step: all of them, or
    none when one names nothing of the thread. With `lenient` (Claude's marks) a mark that names nothing of the
    thread is left out and the others are kept: one label retyped a little differently does not undo the rest."""
    if not isinstance(marks, list) or not marks:
        raise AssistantError("Name the suggestions to mark")
    t = thread_load(slug, tid)
    known = {e["key"]: e for e in suggestion_list(t, thread_view(t)["items"])}
    kept, done = dict(t.get("marks") or {}), []
    for m in marks:
        m = m if isinstance(m, dict) else {}
        label, state, note = m.get("label"), str(m.get("state") or ""), str(m.get("note") or "")
        if state not in SUGGESTION_MARKS:
            raise AssistantError(f"A suggestion is marked {', '.join(SUGGESTION_MARKS[:-1])} or {SUGGESTION_MARKS[-1]}, "
                                 f"not “{state}”")
        key = suggestion_key(label)
        if key not in known:
            if lenient:
                continue
            raise AssistantError(f"There is no suggestion “{' '.join(str(label or '').split())}” in this thread")
        kept[key] = {"state": state, "by": by, **({"note": assist_words(note)[:SUGGESTION_NOTE]} if note.strip() else {})}
        done.append(dict(known[key], **kept[key]))
    if done:
        thread_update(slug, tid, marks=kept)
    return done


def mark_suggestion(slug: str | None, tid: str, label: str, state: str, note: str = "", by: str = "creator") -> dict:
    """Mark one of the thread's suggestions done, skipped (with why) or open again."""
    return mark_suggestions(slug, tid, [{"label": label, "state": state, "note": note}], by)[0]


def suggestions_note(t: dict) -> str:
    """What a message's system note says about the list (FR-A63): the suggestions that are not done, so that Claude
    ticks off the ones this turn's work settles however they were asked for. The ones the message asks for by their
    label are the app's to follow, and are left out (they are "asked" in `t`, which holds the message already).
    Empty when nothing is left, or when the list or ASSISTANT_SUGGESTIONS_AUTO is switched off."""
    if not (config.ASSISTANT_SUGGESTIONS and config.ASSISTANT_SUGGESTIONS_AUTO):
        return ""
    rows = [e for e in suggestion_list(t, thread_view(t)["items"]) if e["state"] in SUGGESTION_OPEN]
    if not rows:
        return ""
    words = {"answered": "asked, nothing changed", "failed": "failed", "declined": "not now"}
    lines = [f"- {e['label']}" + (f" ({words[e['state']]})" if e["state"] in words else "") for e in rows[:SUGGESTION_TOLD]]
    more = len(rows) - len(lines)
    return (f"\nNot done on the creator's list of suggestions ({len(rows)}):\n" + "\n".join(lines)
            + (f"\n- and {more} more: call suggestions to read them" if more else "")
            + "\nWhen what you do in this turn settles one of them, however it was asked for, mark it done with "
            "suggestions before you answer.")


def unmark_asked(t: dict, text: str) -> dict | None:
    """The marks left once these words ask for some of the suggestions again (None when nothing changes)."""
    marks = t.get("marks") or {}
    keys = set(asked_keys(text)) & set(marks)
    return {k: v for k, v in marks.items() if k not in keys} if keys else None


@assist_tool("suggestions", "The fix chips you offered in this thread, as the creator's list of suggestions, in "
             "order, each with its state: open (not asked for yet), asked, done, answered (your reply changed "
             "nothing), failed (with why), declined (Not now) or skipped. Read it when the creator asks what is left, before suggesting more, and after a fix fails. "
             "`marks` sets states: done (your work in this turn settled it however it was asked for, the project "
             "already shows it, or the creator did it by hand), skipped (it cannot be done, or is no longer "
             "needed: say why in the note) or open (worth asking for again); [] only reads. Copy each label as the "
             "list or the app's note gives it: a label that is not on the list is left out and named in the result.",
             {"marks": {"type": "array", "description": "The states to set; [] to read only",
                        "items": {"type": "object", "additionalProperties": False, "required": ["label", "state", "note"],
                                  "properties": {"label": {"type": "string", "description": "The chip's label"},
                                                 "state": {"type": "string", "enum": list(SUGGESTION_MARKS)},
                                                 "note": {"type": "string", "description": "Why, in a few words; may be empty"}}}}},
             kind="read", says=lambda a: "Updating the list of suggestions" if a.get("marks") else "Reading the list of suggestions")
def tool_suggestions(host, slug, marks):
    turn = _assist_turn.get() or {}
    if not turn.get("tid"):
        raise AssistantError("The list of suggestions belongs to a thread")
    if not config.ASSISTANT_SUGGESTIONS:
        return "The list of suggestions is switched off in Settings → Assistant: the creator sees only the chips."
    marked = mark_suggestions(turn["slug"], turn["tid"], marks, by="assistant", lenient=True) if marks else []
    missed = [" ".join(str(m.get("label") or "").split()) for m in marks or []
              if suggestion_key(m.get("label")) not in {e["key"] for e in marked}]
    t = thread_load(turn["slug"], turn["tid"])
    rows = suggestion_list(t, thread_view(t)["items"])
    if not rows:
        return "No fix chips in this thread yet."
    counts = {}
    for r in rows:
        counts[r["state"]] = counts.get(r["state"], 0) + 1
    return {"counts": counts, "suggestions": [{k: r[k] for k in ("label", "state", "note", "by") if k in r} for r in rows],
            **({"not_marked": missed, "why": "not on the list: copy a label as it is listed here"} if missed else {})}


def thread_view(t: dict, running: str | None = None) -> dict:
    """The thread as the dock shows it: the creator's messages, Claude's texts, a line per tool call, notices, and a
    footer per turn with its cost and how it ended. `running` is the job id of the turn now running, if any."""
    messages = t.get("messages") or []
    results = {}
    for m in messages:
        if m["role"] == "user" and isinstance(m["content"], list):
            for b in m["content"]:
                if b.get("type") == "tool_result":
                    content = b.get("content")
                    if isinstance(content, list):   # (with pictures: its data comes first, then each picture after its caption)
                        content = next((c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"), "")
                    results[b.get("tool_use_id")] = (str(content or ""), bool(b.get("is_error")))
    undone = set(t.get("undone") or [])
    cards, picks = t.get("cards") or {}, t.get("picks") or {}
    pictures: dict[int, list] = {}
    for a in (t.get("attachments") or {}).values():
        pictures.setdefault(a.get("msg"), []).append({"id": a["id"], "name": a["name"], **(
            {"kind": "text", "format": a.get("format")} if a.get("kind") == "text" else {})})
    waiting = (t.get("pending") or {}).get("tool_use_id")
    ends: dict[int, list[dict]] = {}
    for turn in t.get("turns") or []:
        end = turn.get("end")
        ends.setdefault(len(messages) if end is None else end, []).append(turn)
    items: list[dict] = []
    for k, m in enumerate(messages + [None]):
        for turn in ends.get(k, []):
            status = turn.get("status")
            if status == "running" and turn.get("id") != running:
                status = "interrupted"
            if status == "waiting" and not waiting:
                status = "card"   # (it ended on a card the creator has decided on since)
            if status == "running":
                continue
            items.append({"type": "turn", "status": status, "note": turn.get("note"), "usd": turn.get("usd") or 0,
                          "priced": turn.get("priced", True), "model": turn.get("model"),
                          "fallback": bool(turn.get("fallback")), "steps": turn.get("steps", 0),
                          "reread": int(turn.get("reread") or 0)})
        if m is None:
            break
        role, content = m["role"], m["content"]
        if role == "user":
            blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
            texts = [b["text"] for b in blocks if b.get("type") == "text" and not b["text"].startswith(ASSIST_NOTE)]
            if texts or pictures.get(k):
                items.append({"type": "user", "text": "\n\n".join(texts),
                              **({"attachments": pictures[k]} if pictures.get(k) else {})})
        elif role == "assistant" and isinstance(content, list):
            for b in content:
                if b.get("type") == "fallback":
                    items.append({"type": "notice", "text": f"{(b.get('to') or {}).get('model', 'Another model')} answered: "
                                  f"{(b.get('from') or {}).get('model', 'the model')} declined this request."})
                elif b.get("type") == "compaction":
                    items.append({"type": "notice", "text": "Earlier messages were summarised to keep the thread short."})
            for b in live_blocks(content):
                if b.get("type") == "text" and b.get("text", "").strip():
                    items.append({"type": "assistant", "text": b["text"]})
                elif b.get("type") == "tool_use":
                    tool = ASSIST_TOOLS.get(b.get("name"))
                    out, bad = results.get(b.get("id"), (None, False))
                    item = {"type": "tool", "name": b.get("name"), "says": tool.says(b.get("input") or {}) if tool else b.get("name"),
                            "error": out if bad else None, "done": out is not None}
                    opened = tool_open(b.get("name"), out or "", bad)
                    if opened:
                        item["open"] = opened
                    change = tool_change(out or "", bad, undone)
                    if change:
                        item["change"] = change
                    elif tool:
                        refresh = tool_refresh(out or "", bad, editor_only=tool.kind != "edit")
                        if refresh:
                            item["refresh"] = refresh
                    if b.get("id") in cards:
                        card = dict(cards[b["id"]])
                        card.pop("data", None)
                        card["waiting"] = b["id"] == waiting
                        item["card"] = card
                    job = tool_job(out or "", bad)
                    if job:
                        item["job"] = job
                    picker = tool_picker(b, out or "", bad, picks)
                    if picker:
                        item["picker"] = picker
                    items.append(item)
    return {"id": t["id"], "project": t.get("project"), "title": t.get("title") or "New thread",
            "created": t.get("created"), "usd": thread_usd(t), "running": running, "items": items,
            "waiting": cards[waiting]["id"] if waiting in cards else None,
            "suggestions": suggestion_list(t, items) if config.ASSISTANT_SUGGESTIONS else []}
