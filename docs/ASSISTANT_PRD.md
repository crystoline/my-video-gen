# MyVideoGen Assistant — Product Requirements Document

Last updated: 2026-12-06 · Status: approved 2026-12-04 (decisions at the end); TASK-066 to TASK-072 done (the first release), TASK-073, TASK-074, TASK-080 and TASK-081 done · Implementation: [ASSISTANT_PLAN.md](ASSISTANT_PLAN.md) · Builds on [PRD.md](PRD.md) and [EDITOR_PRD.md](EDITOR_PRD.md)

Where this document goes beyond what was asked for ("a chat that performs most tasks, stays open across pages, and talks about the current video") it says so with "(addition)".

## Overview

The Assistant is a chat panel that stays open while the creator moves between the Videos page, a project's tabs, the Editor, the topic queue and Settings. The creator types what they want in plain words ("find suitable videos for scene 11", "the clip on scene 1 is shorter than the narration, fix it", "make an animated video for kids about what gravity is, in the Editor") and Claude does it with the app's own functions, or explains what it found. Everything the Assistant does goes through the same code the buttons use: the same validation, the same job queue, the same cost estimates, the same revision history, the same activity log. Anything that costs money shows the estimate first and waits for a click.

**Problem.** The app has about sixty actions spread over five pages and the Editor's dialogs. A creator who knows what they want ("more shots on scene 11", "re-voice the scenes I changed", "why is the render outdated?") still has to know where the button is, and has nowhere to ask "is this video any good?" and get an answer grounded in the project's actual state: its script, its visuals' lengths, its retention curve, what it has cost so far.

**What stays the same.** Every page and button keeps working as it does. The Assistant is a second way in, not a replacement: it is off until switched on in Settings, it never spends money or publishes without the creator's click, and it never changes Settings.

**Status.** Approved; being built. TASK-066 (the dock, threads and the first answer: FR-A1 to FR-A8, FR-A10 to FR-A14, and of the tools `list_projects`, `project_brief`, `scene_details`, `open_page`), TASK-067 (the read tools of FR-A15 and FR-A17, `settings_values` for FR-A20, and the health check of FR-A16 and FR-A31), TASK-068 (the edit tools of FR-A18 and FR-A19, FR-A20 to FR-A22: undo, the change cards, the refresh, unsaved work first), TASK-069 (FR-A23 to FR-A27: `run_action`, the estimate and publishing cards, the wait for a job's outcome, the picker), TASK-070 (the review of FR-A29 and FR-A30: stills of the render, fix chips), TASK-071 (FR-A32 to FR-A35: plans, a new video from the chat with its brief, the Editor) and TASK-072 (FR-A9 and FR-A36 to FR-A38: the Editor's context, quick-action chips, pictures, notes) are done, which completes the first release. TASK-073 (FR-A39 and FR-A40: an animation composed from a brief) followed it, and TASK-074 (FR-A41: the answer streamed word by word) the first real use. TASK-080 (FR-A42 and FR-A43: characters Claude draws, and storyboards that animate them) answers the creator's wish for children's cartoons. TASK-081 (FR-A44: a voice of its own for each character, and lines said by the character they belong to) followed the first cartoon made with it, in which every character spoke in the narrator's voice.

## Goals and non-goals

The Assistant optimises for getting an outcome in one place with the app's own safeguards, not for a general chatbot.

**Goals**

1. **One place to ask for anything the app can do.** A request in plain words becomes the right action with the right parameters, on the right scene, with the same checks the button would make.
2. **Persistent across navigation.** The panel, its thread and its in-progress work survive every route change; the creator can keep reading an answer while the page under it changes.
3. **Grounded in the current state.** Answers draw on the project as it is now (script, narration lengths, shots and their lengths, provenance, render record, costs, retention), never on what Claude remembers from earlier in the thread.
4. **Spend is shown first.** A paid action appears as a card with the provider, what it will do and the estimated cost, and starts only when the creator clicks, whatever the amount. A publishing card also shows the channel, privacy and disclosure.
5. **Edits are recoverable.** A script or Editor change made by the Assistant is undoable from the chat and listed in the activity log like any other change.
6. **A reviewer, not only a doer.** "How is this video?" gets a structured answer: measurable problems first (a visual shorter than its narration, a silent scene with no picture, an outdated render), then judgement on the script, pacing and visuals, each with the fix it can make.
7. **Multi-step work with checkpoints.** "Make a video about X for kids" becomes a plan the creator approves, runs step by step with the existing jobs, and stops at the script for review the way the pipeline already does.

**Non-goals (first release)**

- Voice input, or the Assistant speaking.
- Several creators sharing a thread; a hosted service. Threads are files in the project folder like everything else.
- Access to the shell, the filesystem outside the project folders, or arbitrary code. The Assistant has only the typed tools listed here.
- Running paid work on its own schedule or in the background without a thread ("every night, make a video"). The topic queue and `--auto` keep that role.
- Composing a whole Editor timeline from a brief (characters placed, backgrounds generated, titles timed). This is the later TASK-073 (done: FR-A39, FR-A40); the first release gets a kids' video through the scene pipeline and imports it into the Editor.
- A general-knowledge chatbot. Questions unrelated to the creator's videos are answered briefly and steered back.

## Target users and use cases

The same solo faceless-channel creator. The use cases are the ones they wrote down, plus what completes them.

| Use case | What they type | What happens |
| --- | --- | --- |
| Find visuals for a scene | "find suitable videos for scene 11" | The Assistant reads scene 11's narration and current shots, searches the configured providers (free), shows the candidates as a picker card with thumbnails, and uses the one the creator picks (or picks itself when asked, with the vision call priced first) |
| Fix a timing problem | "the video on scene 1 is shorter than the audio, fix this" | It reads the scene's narration length and its clips' lengths, explains what the render does today (a short clip plays once and the other shots take the rest; clips loop only when all of them together are too short), and offers the fixes: another shot, a longer clip or a still, fewer words, or leave the loop. The creator picks; the fix runs |
| Make a whole video | "generate an animated video for kids about 'What is gravity' in the video editor" | It proposes a plan card: create the project with the brief (audience: children, tone, length), write and fact-check the script, narrate, fetch or generate visuals, render, import into the Editor and open it. Each paid step has its estimate; the creator confirms the plan or step by step; the plan stops at the script for review |
| Review the current video | "how is this video? what would make it better?" | A review: the measurable problems, then judgement on hook, structure, pacing, visuals and the title and thumbnail, with retention per scene when YouTube has reported it, each point with a fix chip |
| Ask about state | "why is the render outdated?", "what has this video cost?", "what is still not set up for upload?" | Read tools answer from the render record, the cost ledger and the setup checks |
| Find a setting | "turn off AI videos", "where do I set the pause after scenes?" | The Assistant never changes Settings: it says the current value, what it does and which section of the Settings page holds it, with a chip that opens that section |
| Work in the Editor | "put the walking character behind the title", "add a 2 second fade at the end of the music" | Editor operations through the document's revision system; the open Editor refreshes; Restore undoes (addition) |

## Screens

The Assistant has no page of its own. It is a dock and a few cards.

**The dock.** A panel on the right that opens as a bottom sheet on narrow screens. The top-bar **Assistant** button shows unread answers. **Ask Assistant** in the Editor opens the dock and focuses the composer. The thread picker and **New** stay visible, with Notes, Rename, Pin and Delete under **Thread options**. The context area identifies the current page, selected scene or clip, and playhead. The transcript keeps its scroll position while the creator reads earlier messages, and **Jump to latest** returns to the newest reply. A failed send keeps the draft and attachments, and only one message can be submitted at a time per open dock. The open state, width and active thread follow the creator between pages and restarts through localStorage.

**Cards inside the thread.**

- *Estimate card*: provider, what the job will do, estimated cost, the project's spend so far, **Confirm** and **Not now**. The same facts the Upload panel and the Editor's dialogs show, in the same words, built by the same `estimate_costs`.
- *Picker card*: candidates with thumbnails, source and licence, one click to use one (or "pick for me", priced).
- *Plan card*: numbered steps with each step's estimate and the total, **Confirm all**, **Step by step**, **Not now**; steps tick off as their jobs finish; a checkpoint step waits.
- *Change card*: what was changed (a scene's narration before and after, a clip moved) with **Undo**.
- *Job row*: a confirmed job's label, stage and last log line, like the project page's job bar.
- *Open chip*: a link that navigates ("Open scene 11 on the Visuals tab", "Open the Editor").

**Settings → Assistant.** On or off; the model; the effort; the tool calls allowed per turn; whether a review may send frames of the render to Claude; whether a declined request is answered by a fallback model; the folder for general threads (addition).

## Creator workflow and priorities

| Priority | Requirement | Acceptance criteria |
| --- | --- | --- |
| P0 | A persistent dock with threads | The dock stays open and keeps its thread across every hash route; a turn started on one page finishes while another is shown; threads are saved per project and reopen after a restart |
| P0 | Read the project, answer from it | Questions about the script, scenes, visuals, sound, render, setup and costs are answered from the current files; the Assistant names what it read |
| P0 | Paid work behind a card | No fal.ai, ElevenLabs, YouTube or Instagram call and no Claude call other than the chat's own starts without a card confirmed, whatever the amount; a publishing card also shows the channel, privacy and disclosure |
| P0 | The app's own validation | Every action the Assistant starts goes through the same code as the button (`api_start_job`'s checks, `setup_problems`, `clean_script`, `save_document`); the Assistant can never do what a button cannot |
| P1 | Edits with undo | Script and Editor changes made in the chat show a change card with Undo, and appear in the activity log; Settings are pointed to, never changed |
| P1 | The review | "Review this video" lists measurable problems first with a fix each, then judgement; frames are sent only when the setting allows |
| P1 | Plans with checkpoints | A multi-step request becomes a plan card; confirmed steps run in order as ordinary jobs; the plan stops at the script and before any publish |
| P1 | Context from the page | What the creator is looking at (tab, scene, Editor selection, playhead) goes with each message, and the Assistant may use it ("this scene") |
| P2 | Chips, attachments, notes | Quick-action chips per page; an image dropped into the chat for a question or as a visual; per-project notes the Assistant keeps ("the channel's voice is warm and slow") |

## Functional requirements

FR-A1 to FR-A41 are new.

### The dock

- **FR-A1** The dock is rendered outside the routed view (`#app`), so `route()` never replaces it; it opens and closes from a top-bar button that shows the number of unread assistant messages.
- **FR-A2** Open state, width and the active thread per project are kept in the browser (localStorage) and restored on load.
- **FR-A3** The thread shown follows the page: a project's pages show that project's active thread; the Videos page, the topic queue and Settings show the general thread. The creator can pin a thread so it stays while they navigate.
- **FR-A4** A running turn keeps running when the page changes; its working row and the answer appear wherever the dock is.
- **FR-A5** Threads can be created, renamed, switched and deleted from the dock; deleting asks once.
- **FR-A6** Messages render a safe subset of Markdown (paragraphs, lists, bold, inline code, links to app routes); never raw HTML.
- **FR-A7** Enter sends, Shift+Enter adds a line, Escape closes the dock; a Stop button ends the turn after the tool that is running.
- **FR-A8** The Assistant is off until `ASSISTANT=on` in Settings; when off, the top-bar button is hidden and the routes answer 404.

### Conversation

- **FR-A9** Each message goes with a context object: the route, the project slug, the tab, the selected scene, and in the Editor the selected clip, the playhead frame and whether there are unsaved changes. The Assistant resolves "this scene", "the selected clip", "here" from it.
- **FR-A10** A turn is a job of its own kind (`assistant`) on its own worker, so it never waits behind a render and never blocks a video's jobs; its log lines are the tool calls in plain words and are shown as the working row.
- **FR-A11** The thread is append-only: every request and response, tool call and tool result is kept as the API saw it, so the conversation can continue after a restart and long threads can be compacted server-side. A thread Claude has summarised asks for compaction in every request from then on, since the API takes the summary back only so (TASK-134).
- **FR-A12** Each turn's Claude usage is recorded in the project's `costs.json` (task `assistant`) as every other Claude call is; the dock shows the turn's cost under the answer and the thread's total in its menu.
- **FR-A13** Requests carry Anthropic's server-side fallback (`ASSISTANT_FALLBACK`, on): a request the model's safety classifiers decline is answered by the model Anthropic routes it to, and the answer says which model answered. A decline by the whole chain (`stop_reason` refusal) is shown as the Assistant declining, with the reason; an answer cut off by `max_tokens` says so and offers to continue.
- **FR-A14** A turn stops after `ASSISTANT_MAX_STEPS` tool calls (default 12) and says what it did and what is left.
- **FR-A41** The answer appears word by word as Claude writes it (`ASSISTANT_STREAM`, on): the request is streamed, the dock shows the text so far under the thread, and the thread's own answer replaces it when the turn ends. Text a declined model wrote before a fallback model took over is replaced by the new model's. Stop ends a streamed answer where it is and keeps what it wrote; a decline by the whole chain keeps nothing. Off, the answer appears when the turn ends. (Addition, TASK-074: the creator's request after the first real use, replacing decision 8.)

### Tools: reading

- **FR-A15** `list_projects` (stage, title, last change, spend), `project_brief` (title, target length, channel, scenes with narration, word count and seconds, visual source and query, shots with kind, length and provenance, silent scenes, pauses, music cues, render record and what changed since, thumbnail state, Short state, translations, setup problems per stage, recent jobs, spend), `scene_details(scene)`, `editor_summary` (tracks, clips with names, times and assets, rigs, exports), `costs_summary`, `setup_status`, `job_status(job)` with the log tail, `activity_tail`, `settings_values` (never keys), `retention` (per scene, when YouTube has reported it).
- **FR-A16** `health_check` runs the deterministic checks of the fix catalogue (below) and returns each finding with the fix tools that would address it.
- **FR-A17** `search_visuals(scene, query?)` searches the configured providers as the Visuals tab does (free), or lists the creator's own uploads (source `mine`, TASK-075), and returns candidates by id; only ids the server found can be used afterwards (as `pick_visual` already requires).

### Tools: editing (free, undoable)

- **FR-A18** Script: `set_narration`, `set_visual(source, query)`, `set_shots`, `set_transition`, `set_pause`, `set_music_cue`, `move_scene`, `split_scene`, `join_scenes`, `delete_scene`, `add_scene`, `set_title_description_tags`, `apply_factcheck_fix`. Each goes through `clean_script` and `remap_scenes` exactly as `PUT /api/projects/<slug>/script` does, keeps the previous `script.json` for Undo, and writes the activity log.
- **FR-A19** Editor: `editor_apply(ops)` with typed operations (move, trim, retime, set a pose value, set a preset, set effects, set text, bring forward, send back, add a clip from an asset of the document, remove a clip, set the ducking depth, set a transition). The ops are applied to the current document and saved through `save_document` with its `rev`; the previous revision is kept as "assistant" so **Restore** and the change card's Undo both work; the open Editor is told to reload (its autosave would otherwise meet 409).
- **FR-A20** Settings are never changed by the Assistant. Asked to change one, it reads the current value with `settings_values`, says what it does and which section of the Settings page holds it, and offers a chip that opens that section; keys and tokens are never read.
- **FR-A21** An edit tool refuses, with the reason, while the page reports unsaved script edits or unsaved Editor changes, so the creator's own work is never overwritten.
- **FR-A22** `undo(change)` reverts a change the Assistant made in this thread; the dock also shows Undo on the change card.

### Tools: jobs and cards

- **FR-A23** `run_action(action, params)` covers every action of `api_start_job` and `start_editor_job` (factcheck, rewrite, voiceover, revoice, visuals, find_visual, pick_visual, generate_visual, animate_visual, write_prompt, use_chart, render, build, thumbnail, preview, extras, direction, chapters, short, translate, dub, upload, upload_short, editor_export, editor_generate, editor_remove_bg, editor_cut_sheet, editor_narrate, editor_align, editor_publish, editor_instagram) through one shared `start_job` that keeps every check the routes make.
- **FR-A24** When the action's estimate has items, or the action publishes, the tool does not start it: the turn pauses with an estimate card. **Confirm** starts the job and resumes the turn with the job's outcome; **Not now** resumes it with "declined". A new message while a card waits declines the card first.
- **FR-A25** A confirmed job's outcome returns to the Assistant when the job finishes (its last lines, or its error), so the answer can say what changed; the working row shows "Waiting for: Find another visual for scene 11".
- **FR-A26** An action whose estimate has no items (a free search, picking a found candidate, a render that needs nothing paid) starts at once and appears as a job row; the project's own job bar shows it too.
- **FR-A27** There is no amount under which paid work starts without a card. A publishing action (upload, upload_short, editor_publish, editor_instagram) shows the card even when it costs nothing, with the channel, privacy and disclosure the Upload panel shows.
- **FR-A28** `open_page(route)` and `navigate` chips move the browser to a route (`#/p/<slug>/visuals`, scene anchors, the Editor); the dock stays. The Library page (`#/library`, TASK-133) is one of the routes: the Assistant knows what the creator does there and takes them to it; it does not change the library itself.

### The review

- **FR-A29** `review_video` gathers the brief, the health findings, the retention per scene when present and, when `ASSISTANT_FRAMES=on`, up to eight stills of the latest render at low resolution (FFmpeg, no paid call) sent as images; Claude's judgement follows the findings and is specific to scenes.
- **FR-A30** A review ends with fix chips ("Add a second shot to scene 1", "Re-voice scene 4", "Shorten scene 7's narration") that run the matching tool when clicked.

### The fix catalogue

- **FR-A31** Deterministic checks, each with its fixes: a scene whose clips together are shorter than its narration (fix: more shots, a still for the rest, fewer words); a silent scene with no visual; a scene with no visual or a fallback visual; an unresolved fact-check issue; narration far over or under the target length; a render or thumbnail outdated with the recorded reasons; a Short longer than a minute; a visual whose provenance is "not recorded"; AI visuals used without the disclosure set; translations missing for the configured caption languages; a project with a failed or interrupted job; a stage not set up (voice, FFmpeg, sign-in). Since TASK-114 also a scene whose narration was read much faster than the video's other scenes (`narration_rushed`; fixes: narrate it again for another take, or put a `[pause]` after a short sentence of its line).

### Plans

- **FR-A32** A request that needs several jobs becomes a plan card: steps in order with each step's estimate and the total; **Confirm all** runs them as their jobs finish, **Step by step** asks before each paid one; checkpoints (the script written, before any publish) always wait.
- **FR-A33** `create_project(mode, topic|script, minutes, channel, brief)` creates a project as the Videos page does; `brief` (audience, tone, style notes) is saved in the project's `meta.json` and given to the writer, the fact-checker's tone, the image-prompt writer and the Assistant's own system prompt (addition).
- **FR-A34** `import_to_editor` runs the Editor import and `open_page` opens it, so "in the video editor" ends with the edit open.
- **FR-A35** A plan stops when a step fails, says what failed and what to fix, and offers to retry that step, as the build does.

### Context, chips, attachments, notes

- **FR-A36** Quick-action chips above the input depend on the page: the Videos page ("What should I make next?", "Which videos need attention?"), a project ("Review this video", "What is left before upload?", "Fix the health findings"), the Editor ("Describe this edit", "What is at the playhead?").
- **FR-A37** An image dropped into the dock is sent to Claude with the message (a question about it) or, on request, saved into the project as a scene's visual or an Editor asset with provenance "your file via the Assistant".
- **FR-A38** `remember(note)` keeps per-project notes in `assistant/notes.md`, shown in the thread menu, editable there, and included in every turn's system prompt for that project.

### Composing an edit (TASK-073)

- **FR-A39** `storyboard(project, beats, music, style, start)` lays out an animation from a brief in the Editor, beat by beat: a title, a background (a picture or clip of the edit, a library item, or a prompt to generate), characters from the edit or the library placed with a preset or a path across the beat, the narration, and one library music track under it all. What is free is saved at once as one change with one Undo; a mistake anywhere changes nothing. `library_items` lists what the library holds. The paid parts (each narration, each background to generate) are returned for one plan card.
- **FR-A40** `editor_narrate` and `editor_generate`, started from a card or a plan, may say where their result goes (`place_at`, `place_len`, `captions`); the card shows it, and when the job finishes the result is put there: a narration on Narration with caption clips from its word timings, a still on Background for its beat. A result that cannot be placed stays in the Editor's media and the outcome says so.

### Characters Claude draws (TASK-080)

- **FR-A42** `draw_character(project, name, width, height, parts, poses)` draws a character into the open animation as a rig, and into the library. Claude writes the drawing: a box in its own units and the parts from back to front, each made of simple shapes (ellipses, circles, rounded rectangles, polygons, lines; filled, outlined, smoothed, turned), with the point it turns about, the part it follows and, for one part, the mouth's small, open and round shapes. The drawing also gives named poses. The app draws it ([EDITOR_PRD.md](EDITOR_PRD.md) FR-E65); it is an edit with Undo and costs nothing beyond the turn. A mistake is refused with the part and shape it is in.
- **FR-A43** `storyboard` animates a rig: a `pose` held, or `poses` cycled every `pose_seconds`, each easing into the next (a walk from step_a and step_b, a wave from rest and wave); `speaks` gives its clip the mouth part, which follows the narration's word timings. A beat's `transition` brings its background in from the last one's (fade, dips, wipes and slides, over half a second). The system prompt makes a children's cartoon with characters of its own: one `draw_character` for each, then the storyboard, then the narration as one plan.

### Voices for characters (TASK-081)

- **FR-A44** A storyboard beat's `lines` are what is said in it, in order (up to 8): each `{speaker, text}`, the speaker a character's name (placed in that beat, in another beat, or in the edit) or empty for the narrator; the beat's `narration` is the narrator's words before them. Each line becomes a narration step of its own in its speaker's voice ("Beat 2 · Sunny"), whose result is placed after any line already there, 0.3 s apart, and a speaking character's mouth follows its own lines only. A speaker without a voice is given one from `CHARACTER_VOICES` that neither the narrator nor another character uses, and keeps it. The answer lists the voices and those given, and warns when a beat's lines take longer to say than it lasts; an unknown speaker is refused with the names there are. `draw_character` takes a `voice` (MiniMax's voices are described for it) and says the one the character got. A plan step says its voice ("Narrate “Beat 1 · Sunny” in Lively Girl (MiniMax)"), and a plan holds up to 40 steps. The system prompt asks for a voice per character and for dialogue as lines; the children's narrator ([PRD.md](PRD.md) FR-7c) is the app's, not Claude's, to choose.

### Threads that outlive an update (TASK-082)

- **FR-A45** A thread keeps working when the app's instructions or tools change (an update of the app) or the video's brief, age or notes do. Claude's earlier thinking, which the API accepts only with the instructions and tools it was made with, is no longer sent back from then on; the messages, tool calls and results always are, and the thread's file is not changed. A thinking block the API still finds bound elsewhere is dropped by the API (`prefix_mismatch_behavior: "drop_block"`) instead of failing the turn, and is not sent again; where the model refuses that control, the request is sent once more without the earlier thinking. The log says when earlier thinking is left out. *Added on 2026-12-06: the first turn in a thread begun before TASK-081 failed with "Invalid `signature` in `thinking` block. The block is bound to a different conversation."*

### On-screen text and charts (TASK-083)

- **FR-A46** `set_on_screen_text(project, scene, text, anchor)` sets a scene's on-screen text, as the Script tab's fields do: at most 32 characters, shown for about 3 s from its anchor, one word of the scene's narration (or, left empty, a quarter of the way in). Empty text removes it. `set_chart(project, scene, title, unit, bars)` sets a scene's bar chart, as **Make a chart** does: a title (up to 60 characters), a unit (up to 12) and 2 to 8 bars, each a label (up to 24) and a number of 0 or more; empty bars remove it. Then `run_action use_chart` (free) draws it as the scene's picture. Both are free, undoable edits; a value out of bounds is refused with what is wrong, never cut short. The brief lists each scene's on-screen text with its anchor, and its chart with whether it is shown. The system prompt names both edits, so the Assistant no longer sends the creator to the Script tab for them, and a chart chip names something it can do. Since TASK-108 (2026-12-11) `set_chart` also takes what the chart's dialog offers: `kind` (bar, column, line, pie or donut; bars when empty), `look` (dark or light), `build` (on: a clip in which it builds up; off: a still picture), `seconds` (0.5 to 6) and `background` (a colour as `#rrggbb`, `scene` for the picture the scene shows now, which the app keeps for the chart as the dialog's **Use this scene's picture** does, or the name of a picture a chart already has). Each one left empty follows Settings → Charts, or means none. A pie or a ring whose parts add up to 0 is refused, as is a scene whose own visual is a chart when `scene` is asked for. The change card says what the chart is ("a ring of 3 parts, over a picture, building up in 1.5 s"), and the result says what to do next: `run_action use_chart` draws it, as the scene's visual or with `options.shot` beside its other visuals; when the scene already shows its chart, that it shows the chart as it was until it is drawn again, and in which shot. The brief says where each chart is shown ("shown", "shown as shot 2", "not shown yet"). *Added on 2026-12-08: in a review of "Earth Is Closest to the Sun in January, So Why Is It Winter?" the Assistant could not change on-screen text ("I can't edit on-screen text myself"), and "Use a chart for scene 22, 25 and 26" failed four times with "Scene N has no chart yet", since only the video's preparation wrote charts.*

### Suggestions kept as a list (TASK-084)

- **FR-A47** Every fix chip in a thread's answers is also an item of the thread's list of suggestions, in the order offered (a chip offered again stays one item; case, spacing and a closing full stop do not count). An item is **open** until the creator asks for it: by clicking the chip, with the list's **Ask**, or as one line of a message asking for several. It is **asked** while that turn runs, waits on a card or stops short. When the turn ends it becomes **done** if something changed (an edit, a job that finished or was confirmed); **failed** if a tool or its job failed and nothing changed, or the turn failed, with the reason; **declined** if its card was answered Not now; or **answered** if the reply changed nothing. The creator marks an item **done**, **skipped** or open again (**Done**, **Skip**, **Reopen**). Claude reads the list and marks items done, skipped (with why) or open with the `suggestions` tool. A mark stands until the item is asked for again. In the dock the list sits above the input, folded to a count ("Suggestions: 3 of 12 done · 7 open · 2 failed"). Each item has its state and buttons, and ticked items go as one message ("Please do these, one after another:" and a line each). The chips in the answers show their state (✓ done, ✗ failed with the reason, – declined or skipped) and still ask when clicked. `ASSISTANT_SUGGESTIONS` (Settings → Assistant, on by default) switches the list off, leaving the chips as they were. FR-A63 adds what else counts as done, what Claude is told about the list with each message, and marking many items at once. *Added on 2026-12-08: after a review offered 15 chips, the creator found it hard to keep track of them as they worked through them one by one, and clicked a chart chip that had already failed twice more.*

### A made visual goes where it was asked for (TASK-085)

- **FR-A48** `run_action generate_visual` takes `options.shot`: 1 for the scene's main visual, 2 or more for an extra shot. When the job finishes, the first result is placed there, through the same route as picking it, and the scene is set to show that shot if its own number of visuals, or Automatic, would stop before it. (Since FR-A50, every result is placed, in the shots after it.) Without a shot, the results are only kept in the AI visuals, as before. `run_action use_chart` takes `options.shot` too, so a chart can sit beside a scene's picture. An extra shot needs the scene's main visual: the estimate refuses it before a card is shown, so nothing is paid for that could not be placed. If placing fails after generating, the job fails with the new item's id and says it was kept. The card's title names what is made ("Generate 2 AI images for scene 26", "Generate an AI clip for scene 7"), and a line under it says where the result goes ("Then used as shot 2 of scene 26, beside its main visual"), or that nothing in the video changes until one is picked. The system prompt asks for `options.shot` and forbids edits in preparation for paid work: no `set_shots` before a card, so that declining changes nothing. *Added on 2026-12-08: in a review of "Earth Is Closest to the Sun in January, So Why Is It Winter?", an AI clip for scene 7 was made but never used, and scene 26 was set to show 2 visuals before a card for its second picture, which the creator declined. That left the scene with an empty second shot.*

### Looking at visuals (TASK-086)

- **FR-A49** `look_at_visuals(project, scene, candidates)` lets Claude see pictures for its own judgement. It is free and changes nothing. With `candidates` empty, it shows what the scene shows now: each visual on screen, in order, with its shot, kind, provider, how long it is on screen, and for a clip how long it lasts and whether it plays again to fill its time. Each picture is sent as a small copy made on this computer (at most 320 pixels a side, JPEG). A clip is sent as one strip of three frames from near its start, its middle and near its end, which is enough to judge its motion and its physics. With ids from a `search_visuals` result (up to 6), it shows how those results look: a result on the web is sent as its link, which the API fetches, so nothing is uploaded for it. A result of the video's own files (AI visuals, the creator's own) is sent as a small copy. An id the Assistant was not given for this video is refused with a note to search again. If the API cannot fetch a link, the request is sent again with a note in that picture's place, and the thread keeps the note, so the turn goes on. The system prompt asks Claude to look before it judges or replaces a scene's visual, before it picks or recommends a search result (never by its title alone), and after an AI picture or clip is made, instead of asking the creator to check what it can see. `ASSISTANT_LOOK` (Settings → Assistant, on by default) allows it. *Added on 2026-12-08: in a review of "Earth Is Closest to the Sun in January, So Why Is It Winter?", the Assistant said "I can't see it until there's a render", picked NASA pictures by their titles, and asked the creator to check an AI clip's physics.*

### The whole scene in one card (TASK-087)

- **FR-A50** One card can cover a scene. `generate_visual` makes up to 3 clips of 5 s, one request each, as well as up to 4 images. With `options.shot`, every result is placed: the first in that shot, the next ones in the shots after it, up to the last shot, and the scene is set to show them all. Any result beyond the last shot is kept in the AI visuals. With a shot, the estimate also says what the scene would show with what it has now: its length, and for each new visual its shot and seconds on screen, and for a clip how many times it plays. The card turns that into a line: "Then used as scene 2's main visual. Scene 2 lasts 10.4 s: with what it has now, the 5-second clip would play about 2 times to fill it; more shots would cover it without repeats". Three clips are "on screen about 3.5 s of its 5 s" each, and pictures are "on screen 3.5 s" each. The system prompt asks Claude to compare a scene's length with what is made and ask for enough in that one card, and never to offer a clip that would repeat without saying so. The Visuals tab's own dialog still makes one clip at a time. *Added on 2026-12-08: in a review of "Earth Is Closest to the Sun in January, So Why Is It Winter?", the Assistant offered one 5-second clip for a 14.7-second scene, and only noticed that it would repeat after the creator had paid for it.*

### Fewer chips, the most important first (TASK-088)

- **FR-A51** One answer offers at most `ASSISTANT_MAX_CHIPS` fix chips (Settings → Assistant, 1 to 15, 5 by default), the most important first: what viewers notice most (a wrong fact, a missing or broken visual, a clip that repeats, narration that no longer matches) before polish. The answer says how many more fixes it found, without chips, and offers them when the creator asks what else. The number is in the system prompt, and `review_video`'s result repeats it where the chips are written. *Added on 2026-12-08: a review of "Earth Is Closest to the Sun in January, So Why Is It Winter?" offered 15 chips at once.*

### A thread cached for an hour (TASK-089)

- **FR-A52** A thread is kept in Claude's prompt cache for an hour, not five minutes (`ASSISTANT_CACHE_HOUR` in Settings → Assistant, on by default). The request's automatic `cache_control` carries `"ttl": "1h"`. Writing to that cache costs twice the input rate instead of 1.25 times, so a creator who comes back to a thread within the hour reads it for about a cent instead of writing it all again. If the API refuses the hour, the request is sent again with the five-minute cache, and later requests to that model keep it until the app restarts. An answer that wrote 4,000 tokens or more to the cache and read none, in a thread that already had an answer, says so under it: "it read the whole thread again (36k tokens): Claude's cached copy had expired or changed". *Added on 2026-12-08: in "Earth Is Closest to the Sun in January, So Why Is It Winter?", fix chips clicked after gaps of 26, 50 and 74 minutes cost $0.19 to $0.21 each, about four times a cached follow-up. Each one wrote the thread's 28,000 to 38,000 tokens to the cache again, because the five-minute copy had expired. The brief was not read again. An hour would have kept two of those three gaps, about $0.05 of that thread; the saving grows with threads that are come back to within the hour.*

### Text files and long messages (TASK-090)

- **FR-A53** Besides pictures, the dock takes text files: `.md`, `.txt`, `.json`, `.csv` and `.tsv` (a script, a storyboard, notes), through 📎, a drop or a paste, up to 4 attachments in one message. Each is sent to Claude whole, as its text, after a note the dock does not show: its name, what it holds (a CSV's rows and header, a JSON file's parts, a document's lines), its length and its attachment id. The thread keeps the file, and the dock shows it in the message as a link to its text, served as plain text. A file must be text (UTF-8, or Windows' Western encoding as spreadsheets save it), and a JSON or CSV file must read as one: a broken one is refused before the turn, with the parser's line and column. `save_attachment` refuses a text file. One message, and one file, may be up to `ASSISTANT_FILE_CHARS` characters (Settings → Assistant, 5,000 to 500,000, 100,000 by default; it was a fixed 20,000 for a message). In the dock, a message over 1,500 characters shows its start, with **Show all**. *Added on 2026-12-08: the brief of "Why Do Stars Twinkle?" for FavScienceKids (ages 4 to 10), with its storyboard table and its scene and character prompts, was refused as a message of more than 20,000 characters, and its script.json and storyboard CSV could not be attached.*

### A storyboard from a file (TASK-091)

- **FR-A54** `storyboard_file(project, attachment, show_speakers, cast, voices, backgrounds, share_backgrounds, titles, music, style, start)` lays out a storyboard the creator attached (a `.csv` or `.tsv` table, a `.json` list of scenes or an object holding one, or a Markdown table) as `storyboard` does, without Claude retyping it: each row is a beat, up to 40. Columns are read by their names, plainly written (`Duration (s)` is `duration_s`, `aiPrompt` is `ai_prompt`):
  - **Length:** `duration_seconds`, `duration` or `seconds` (15, "15 s" or "0:15"); else up to the next row's `start_seconds`; else as long as the beat's words take.
  - **What is said:** `narration`, `dialogue` or `script`, as "Name: words" lines. A line without a name goes on with the one before it, "Narrator:" (or no name) is the narrator's, and in JSON it may be a list of `{speaker, text}`.
  - **Background:** a picture or clip of the edit named as the row's place (`reference_asset`, `location`, `background`), else generated from `ai_prompt` or `prompt`, else from `visual`. Rows with the same place share one background, made once, unless `share_backgrounds` is false. `backgrounds` gives another prompt, picture or library item for a place or a beat.
  - **Camera:** `camera_motion` becomes a move (push in, pull back, pan, tilt, or none for "static").
  - **Title:** `title`, shown on screen only with `titles`.

  A speaker is a character of the edit by its name: a picture's name without its extension, so Leo.png is Leo. With `show_speakers`, a library character counts too, and each beat shows its speakers, and the characters its `visual` names, in front of its background. Each character keeps a place of its own across the frame, in the order they first speak, and `cast` moves one or gives it another picture. A speaker with no character is refused before anything changes, with what to do: attach its picture and keep it in the Editor's media, draw it, or name a picture in `cast`. The result is `storyboard`'s, with `read`: the columns used, the speakers, the places shared, the lengths estimated and the columns not used. *Added on 2026-12-08: the storyboard of "Why Do Stars Twinkle?" for FavScienceKids (ages 4 to 10) (12 rows: narration in "Leo: …" lines, a place, a camera note and an AI prompt per row) could only be laid out by Claude retyping it, beat by beat.*
- **FR-A55** `storyboard` lays out up to 40 beats of up to 12 lines.
  - **Speakers:** a speaker's name matches whatever its case, underscores and picture extension. Any transparent picture of the edit can speak by its name, except a rig's part and a flip-book's page. A line said by "All" (everyone, together) is read by the narrator, and the result says so.
  - **Pauses:** a pause mark in a line ("[Pause 3 seconds.]", "(pause)", 2 s when it gives no number) is not read: it splits the line, and the words after it are placed that long after the words before. A line's `pause` does the same from the line before.
  - **Voices:** `voices` chooses a voice per speaker (`minimax:Lively_Girl`, `kokoro:af_heart`, an ElevenLabs ID, or a MiniMax or Kokoro voice named alone), kept on the character and checked before anything changes. A voice whose provider has no key is warned about.
  - **Backgrounds:** beats whose `background` is a `{prompt, key}` with the same key share one picture, generated once and placed behind each of them (`place_also`). A beat's `camera` (push_in, pull_back, pan_left, pan_right, tilt_up, tilt_down) moves slowly over a still behind it, easing, whether it is the edit's picture or one generated.
  - **Placement:** each narration step carries its beat's length (`place_len`), and the result goes after the last line already said in that beat. A pause is kept free, so no later line falls into it.
  - **Plan:** the change keeps `to_make`, so `plan` takes a storyboard's change id (`storyboard`, with `part` for more than 40 steps) instead of steps typed again, and the system prompt asks for that. The plan card says where each result goes, a pause and the other beats of a shared background included.
  - **Style:** `custom` sends the prompts as written, or with the edit's own style notes.

### A character from its description (TASK-092)

- **FR-A56** A character described in words is made with AI. In the Editor it is the Generate dialog's **Character** output; for the Assistant it is `editor_generate` with `options.kind` `character`, one plan step per character. The request names it (`name`, up to 40 characters: the name its lines use in a script or storyboard), describes it (`prompt`), and may give it a voice (`voice`, as `draw_character`'s: a MiniMax or Kokoro voice named alone is one) and keep it out of the library (`library` false).
  - **Made:** the description, then `AI_CHARACTER_PROMPT` (Settings → Editor: one character alone, full body, facing the viewer, centred, on a plain white background, no shadow), then the style. Each take (1 by default, up to 3) is then cut out of its background with the matting model (`AI_REMOVE_BG_MODEL`) and cropped to the figure with a small margin.
  - **Kept:** each cut-out joins Project media as a transparent picture called by the name ("Leo", then "Leo 2"), with the voice as its own and, unless asked not to, in the library with it. The pictures on white stay in Project media as "Leo · AI still", so a take that did not cut out well can be cut again. A take that fails to cut out stops the job with what to do, and what was cut out before it keeps its voice.
  - **Priced:** the estimate is the pictures (`AI_IMAGE_COST`) plus their cut-outs (`AI_REMOVE_BG_COST`), and the plan card shows each step's total with its parts named. It needs fal.ai and AI images, not AI video.
  - **Assistant:** the card says "Make the character Leo with AI". A step without a name, or with a voice that is not one, is refused before the card, and so is a placement (`place_at`): once made, `storyboard` or `storyboard_file` places the character by its name. ~~The system prompt asks for this whenever the creator describes a character, or wants one richer than simple shapes.~~ Since FR-A60, the system prompt asks for it only when the creator asks for AI pictures, or for a look shapes cannot give in a part where the character does not speak, saying first that its mouth will not move and it has no poses.

  *Added on 2026-12-08: the brief of "Why Do Stars Twinkle?" for FavScienceKids came with a description of each of Leo, Luna, Pixel and Twinkle to generate. The app could only draw characters in simple shapes, or make a 16:9 still with a background that then had to be removed and cropped by hand before the storyboard could find it by name.*

### Only the speaker's mouth moves (TASK-093)

- **FR-A57** A line said by a character moves that character's mouth only.
  - **Any mouth:** a mouth that follows "the narration playing" skips a narration whose speaker is another character, so it moves with the narrator's lines and its own. A mouth set to follow one narration clip still follows that clip. The Editor's preview and the export agree, from the shared vectors, and cached chunks are made again (`COMPOSE_VERSION` 2).
  - **Storyboards:** a drawn character with lines, in the storyboard or already voiced in the edit (a narration names it as its speaker), speaks its own lines only, whether or not the beat says `speaks`. A character placed again after its lines were made, to give it poses, keeps its mouth on those lines.
  - **Assistant:** `editor_apply` takes `{op: talk, clip, follows: own|narration|none}` to set who a drawn character's mouth follows, and refuses a clip without a mouth part. `editor_summary` says it ("speaks its own lines only", "speaks with the narrator's lines (…)", or the narration clip it follows), and names who says each narration (`said_by`).

  *Added on 2026-12-09: in "Why do stars twinkle - FavScienceKids", the creator saw every character's mouth move whenever anyone spoke. The characters had been placed again with poses after their lines were voiced, with `speaks`, which then meant any narration. The fix the Assistant could make was to cut the characters into 46 pieces, one per line, so that each pose started again at each line.*

### Characters changed where they are (TASK-094)

- **FR-A58** The Assistant changes characters already in the edit where they are, without laying them out again or voicing their lines again. `editor_apply` takes:
  - **`poses`** `{op: poses, clip, poses, every?}`: a drawn character's poses on its clip. A list of names is one pose held, or several cycled every `every` seconds (0.5 by default). A list of `{pose, at}` holds each pose from `at` seconds into the clip, then eases into the next over 0.4 s (`POSE_CHANGE`). `[]` takes the poses off. A pose the character does not have, a list mixing the two forms, or two poses at one moment is refused.
  - **`recast`** `{op: recast, asset, to}`: every clip of one character goes to another, in the same places and times, and the narrations it says name the new one as their speaker. A drawn character in place of a picture thus speaks the lines already voiced, its mouth moving with them, for nothing. It takes the old one's voice when it has none of its own. Poses the new character does not have are dropped, and a drawn character cannot go on a track other than Characters.
  - **`remove`** `{op: remove, clips: [ids]}` removes several clips, and **`clear`** `{op: clear, tracks, from?, to?}` removes every clip on those tracks that starts in that time. A narration takes its captions with it, and a mouth that followed it follows the narration playing.
  - **The note:** a change that removes more than 6 clips counts them by track, naming characters, pictures and music ("160 clips removed: 31 on Characters (Leo ×9, Luna ×9, …); 12 on Background (…); 2 on Music (…); 33 on Narration; 82 on Captions"). A change of more than 12 steps names the first 10 and counts the rest.
  - **Storyboards:** a beat's character may take `poses` as `[{pose, at}]` (think, then cheer at 4.5 s), and `pose_seconds` may be up to 60.
  - **System prompt:** characters already in the edit are changed with `poses`, `talk` and `recast`, never laid out again, and a line already made is never voiced again.

  *Added on 2026-12-09: in "Why do stars twinkle - FavScienceKids", the AI pictures of Leo, Luna, Pixel and Twinkle were drawn again as characters whose mouths move. The Assistant then removed the whole layout (a note listing 160 clips, captions included, one by one), laid it out again and voiced the 33 lines again for about $0.38, because the voice clips belonged to the pictures. To give the characters poses it placed them all again and removed the old ones, after a storyboard refused a pose held for more than 10 s.*

### A storyboard that plays to its end (TASK-095)

- **FR-A59** A laid-out storyboard plays to its end.
  - **Music:** when the layout is longer than its music track, the track plays again from its start as often as it takes, each copy crossfading into the next over 2 s (`MUSIC_CROSSFADE`; a track of 6 s or less plays again without a crossfade), and the last one fades out. The result says so ("music “Swans In Flight.mp3” played 2 times to fill it").
  - **The last line:** a line placed by the storyboard that runs past the end of the edit's pictures lengthens the clips that end there (the background, the characters and the title of the last beat, and the music) to 0.5 s after it ends (`END_TAIL`). A video background stops at its source's end, and the music plays again from its start, crossfading. The placed result says so: "…; it ran past the end, so the pictures and music there now last to 233.5 s". A line that starts after the pictures end is left alone.
  - **Names:** a background to make is named after its place (the storyboard's key, from the file's `reference_asset`), else after its beat's title: "Backyard night" in Project media. The card says "Make the background “Backyard night” with AI" (or "Make a background with AI"), not "Generate in the Editor". The Editor's Generate job takes a `name` for a still. Without one, a still is named after its prompt cut at a word, with "…". A placed line reads "with 1 caption".

  *Added on 2026-12-09: in "Why do stars twinkle - FavScienceKids", twice the last line ran about 2 s past the pictures and the 2:13 music track stopped at 2:13 in a 3:53 animation. Both times the Assistant fixed it by hand afterwards. The seven backgrounds were named after the first 60 characters of their prompts ("A cosy backyard at night: a picnic blanket on soft grass, a "), and every card read "Generate in the Editor".*

### Seeing the edit, and drawing the characters that talk (TASK-096)

- **FR-A60** The Assistant sees what it made in the Editor, and draws the characters that talk.
  - **`look_at_edit(project, seconds, assets)`:** free, and changes nothing. It shows up to 6 frames of the edit at the times given, drawn as the export draws them (captions included) at 400 px on the longer side (`ASSIST_LOOK_EDIT`). Each comes with what it holds: "background “Night sky”; characters Sunny (wave); title “Hello”". A time past the end is the last frame. It also shows up to 4 assets of the media: a drawn character in each of its poses side by side (at most 8, from rest), a picture on white, or a clip as three frames. An unknown id says so. It is refused when `ASSISTANT_LOOK` is off, like `look_at_visuals`.
  - **System prompt:** look after drawing a character, laying out a storyboard (a frame of each place) or moving characters, and fix what is wrong (a character too small or off the frame, two on top of each other, a background that does not match) before saying it is done.
  - **Characters that talk are drawn:** the system prompt asks for `draw_character` for characters that talk, also when the creator describes them in words or wrote the description for an image model, drawn from that description (colours, hair, clothes, what it carries). It explains that only a drawn character's mouth moves with its lines, and only it has poses. A character made with AI (FR-A56) is for when the creator asks for AI pictures, or for a look shapes cannot give in a part where it does not speak; the Assistant says first that its mouth will not move. `storyboard_file`'s speakers list drawn characters first.
  - **Editor:** the Generate dialog's **Character** note adds: "It is one picture: its mouth does not move and it has no poses. For a character that talks, ask the Assistant to draw it."

  *Added on 2026-12-09: in "Why do stars twinkle - FavScienceKids", the creator asked for Leo, Luna, Pixel and Twinkle "in 2D" and got AI pictures, as FR-A56's prompt asked. After the whole video was voiced they said: "I thought these characters would be created using vectors, and we could get their mouths to move". Drawing them again and voicing the lines again cost about $0.86 more, with the Assistant's answers. The Assistant also said three times that it could not see what it had made, and asked the creator to check the characters, the backgrounds and the layout.*

### A chart in the Editor (TASK-109)

- **FR-A61** `editor_chart(project, asset, title, unit, bars, kind, look, build, seconds, length, background)` makes a chart for the edit as the bin's **Chart** does (EDITOR_PRD FR-E65). It is free and shows as a change card with **Undo**; it asks nothing.
  - **A new chart** (`asset` empty): 2 to 8 values, with `kind`, `look`, `build` and `seconds` as `set_chart` takes them (each left empty follows Settings → Charts), and `length` (2 to 60 s, 0 for 8) for the clip of a chart that builds up. `background` is empty (the chart fills the frame), a colour as `#rrggbb`, the id of a picture or a clip of the edit (kept softened and dimmed), or the name of a picture already kept for this video's charts. The result gives the asset, its kind (a picture or a clip), the clip's seconds, and what to do next: `editor_apply {op: add, track: bg, start, asset}` places it, and `look_at_edit` then shows a frame of it.
  - **A chart made before** (`asset` its id): drawn again in place, so its clips on the timeline show the new chart. It stays the picture or the clip it was made as; a `build` that says otherwise is answered with a note to make a new chart instead.
  - **`editor_summary`** lists the charts made for the edit under `charts`: the id, the name, what the chart is in the Visuals tab's words ("4 columns, building up in 1.5 s"), and its clip's seconds or that it is a picture.
  - **Refused, nothing changed:** fewer than 2 values or more than 8 (to take a chart out of the edit, its clips are removed with `editor_apply`); no title; an unknown kind or look; a pie or a ring whose parts add up to 0; a build that is not on or off; seconds outside 0.5 to 6; a length outside 2 to 60; an `asset` that is not a chart of this edit; a background that is none of the four; a kept picture this video does not have; a chart given as a background; a video without an edit; unsaved edits on the open page.
  - **System prompt:** "A chart in the Editor is editor_chart (free: a picture, or a clip in which it builds up, in the edit's own size), which editor_apply add then places (the bg track for a full frame); one made before is drawn again in place by its id."

  *Added on 2026-12-11: the creator asked for charts in the Editor and for the Assistant to work with the new charts.*

### A YouTube description (TASK-110)

- **FR-A62** The Assistant starts the two description jobs, each from a card.
  - **`run_action description`** writes the video's description as YouTube shows one, from the narration (PRD FR-20); it takes the place of the description the video has. **`run_action editor_describe`** with `options.export` (a finished export's id) writes that export's (EDITOR_PRD FR-E66).
  - **Both are paid**, so each is a card with the estimate ("Claude: write the description (about $0.01)") and what the video has spent; **Confirm** starts the job, **Not now** changes nothing.
  - **Settings:** `settings_values` lists the section **Description** (`DESCRIPTION_CLOSING`, `DESCRIPTION_HASHTAGS`). As with every setting, the Assistant says where it is and links the section; it does not change it.
  - **System prompt:** "A description as YouTube shows one (a first line that says what the video is about, what it covers, its points, the creator's closing line, hashtags) is run_action description, written from the narration; for an export of the Editor it is run_action editor_describe. Both are paid, so each shows its card. set_video_details is for wording the creator gives you, or a small change to the description that is there."

  *Added on 2026-12-11: the creator asked "Gemerating youtube kind of description should also be available". Tried with a fake Claude only.*

- **FR-A63** The list of suggestions keeps itself, and many items are dealt with at once.
  - **What the app follows on its own.** An item asked for by its label is done when its turn changed something: an edit that has not been undone since, a job that finished or was confirmed, a result placed in the Editor, a candidate the creator picked from the turn's search. When the creator undoes the only change, the item is answered again ("its change was undone"). A turn cut short (Stop, the limit of tool calls, an answer cut off, a restart) keeps its items asked, and the next message goes on with it unless that message asks for another item: after "Continue." they become what the next turn makes of them. An item left asked once nothing runs can be ticked, asked for again, marked done or skipped ("Asked: its turn stopped before the end").
  - **What Claude is told.** The system note after each message names the items that are not done (open, answered, failed, declined), at most 25 and then how many more, without those the message asks for by their label: "Not done on the creator's list of suggestions (3):", a line each ("- Use the chart for scene 3 (failed)"), then "When what you do in this turn settles one of them, however it was asked for, mark it done with suggestions before you answer." The instructions say that the app ticks off a chip asked for by its label and the rest is Claude's to tick, on a tool result's word only, and that a fix already on the list is offered under the label it has there. `ASSISTANT_SUGGESTIONS_AUTO` (Settings → Assistant, on by default) switches the note off; the list then moves as in FR-A47.
  - **`suggestions` takes Claude's marks leniently.** A label that is not on the list is left out and named in the result (`not_marked`); the marks beside it are kept.
  - **Many at once in the dock.** **All** ticks every item that is not done and not set aside, and unticked it clears every tick; it shows a dash while only some are ticked. **Mark done** and **Skip** mark the ticked items in one request (`POST /api/assistant/threads/<id>/suggestions` with `marks`: all are kept, or none when one is not on the list), beside **Ask for the ticked**. Every item that is not done has **Done**, also one that failed or was answered Not now. An item Claude ticked off says "Done (marked by the Assistant)".
  - **Check what is done** sends "Check the list of suggestions against the video as it is now, and mark the ones that are already done." It is a message like any other and costs what a message costs. It is for a list that fell behind: fixes made by hand on the pages, or a thread from before this.

  *Added on 2026-12-11: the creator: "in the assistant. Some task are listed but already completed automaically. I had to manually mark them as done. That is not a problem, except they are like amuch". Tried with a fake Claude only.*

- **FR-A64** The Assistant writes a 3D shot, looks at it, and renders it (TASK-119; while 3D scenes are on, EDITOR_PRD FR-E68 to FR-E70).
  - **A shot is data it writes:** `scene3d(project, asset, name, stage, cast, seconds, camera, acts, look)` saves a set, a cast of the edit's 3D characters on marks, a camera as a framing, and acts in time; new, or in place of a scene by its id. It is free, renders nothing and has its Undo. A character from the library is cast by its library id and copied into the edit once.
  - **The app answers with what the shot will show,** by arithmetic: each character's box in the frame at the start, the middle and the end and how much of it is inside, its walks with their times, and warnings in words (out of the frame, too small, hidden behind another, walking through another). It also says how long a draft and the final would take on this computer. What cannot be built is refused with what is wrong and where, and nothing is kept.
  - **It looks before a render:** `look_at_scene3d(project, asset, seconds)` shows it up to three moments of the shot as small rough frames, free, kept so that asking again draws nothing. It follows `ASSISTANT_LOOK`, as the other looks do.
  - **Time is a render's price, and the creator decides on a long one:** `run_action editor_scene3d` starts a render under `SCENE3D_CARD_MINUTES` at once; a longer one waits on a card that says "Nothing is paid for", how many frames, at what size and about how long, with **Confirm** and **Not now**. It tells the creator a render's time before starting it, renders a draft first when they have not seen the shot, and never renders again a shot that did not change.
  - **The clip is placed:** with `options.place_at` the finished clip goes on Background at that second, as long as the shot. A scene already on the timeline is rendered again in place.
  - **A render the creator stops** is told to it as stopped, with its frames kept; it does not start it again unless asked.
  - **What it reads:** `editor_summary` lists each 3D character with its clips and expressions and each 3D scene with its state (not rendered yet, rendered, or out of date and why); `library_items` lists the library's 3D characters with theirs.
  - **Only while 3D scenes are on:** with `SCENES_3D` off the Assistant has neither the tools nor their instructions, and makes nothing in 3D.

- **FR-A65** A cartoon in 3D is a storyboard whose beats are 3D shots (TASK-120; while 3D scenes are on).
  - **A beat's shot:** `storyboard` takes `scene3d` in a beat (a set, a cast, a camera and acts, as the `scene3d` tool takes them) in place of its background, characters, transition and camera; the shot lasts the beat. `stages` holds sets by key, so beats that name one key are shots of one place.
  - **Checked first, one change:** every shot is checked before anything changes, and a mistake is refused with its beat. The layout and its shots are one change, and its Undo takes the shots out again.
  - **Lines:** a line's speaker may be one of the shot's cast, by name, and reads in its 3D character's voice. Two cast names on one 3D character share its voice, and the result says so.
  - **Warnings:** the app's own about each shot, by beat; and a character that ends one beat on a mark and starts the next on another, on the same set.
  - **The plan:** `to_make` lists a beat's lines, then its render, placed at the beat. The plan card says each render's time and the renders' total beside what is paid; a render the creator stops ends the plan, and the Assistant is told who stopped it.
  - **It looks before it plans:** the result gives each 3D beat's scene id; the Assistant looks at each shot and corrects it, says how long the renders take, and then proposes the plan.
  - **With 3D scenes off** a 3D beat is refused with the reason, and the storyboard is offered without its 3D inputs.

  *Added on 2026-12-17. Tried with a fake Claude only; no cartoon was confirmed (a plan's Confirm is the creator's).*

- **FR-A66** The Assistant knows how a 3D character speaks, and when a 3D scene's lines have changed (TASK-121; while 3D scenes are on).
  - **`editor_summary`** gives each 3D character `speaks` (a mouth, a jaw, its talk clip, a nod, or nothing), and each 3D scene's state with why it is out of date.
  - **The health check** lists each 3D scene of the edit whose clip is out of date, with its reason and **Render “name” again** as its fix (free; a long render still waits for Confirm on its own card).
  - **A plan's render** is told where its clip will go, so the lines laid out there are read before the scene is on the timeline. A shot lengthened by its line ends where the next beat's shot starts.
  - **The instructions** say that a character speaks as its model allows, to say so when asked for a mouth it does not have, and to render a shot again once, when its lines are settled.

  *Added on 2026-12-17. Tried with pytest's stand-ins; no request went to Claude.*
- **FR-A67** The Assistant directs a 3D character's acting (TASK-122; while 3D scenes are on).
  - **`scene3d`** takes `holds` on a cast member: one small thing (ball, balloon, flower, flag, cup) in its left or right hand. A model without that hand is refused with what it has.
  - **`editor_summary`** gives each 3D character its `hands`, and the clips that sit it down and get it up (`roles.sit`, `roles.stand`).
  - **Warnings** in `scene3d`'s answer: a walk that must step much faster than its clip, or whose feet would slide, with what to change; a sitting character that walks or plays another clip without getting up first.
  - **The instructions** say that a walk goes at its clip's pace, that a clip eases into the next by itself, that a character stays sat until its stand clip, and that a cast member may hold one thing when its model has hands.

  *Added on 2026-12-17. Tried with pytest's stand-ins and through the tool itself; no request went to Claude.*
- **FR-A69** `build_character(project, name, parts)` builds a 3D character out of basic shapes into the open edit (TASK-124; while 3D scenes are on).
  - **`parts`:** `body` (needed), `head`, `arm`, `hand`, `leg`, `foot`. Each is `{shapes, joint}`: 1 to 24 shapes, and the point the part turns about (by default the middle of its top; a head, of its bottom; the body, where its legs begin). A limb is written for one side and made for both.
  - **A shape:** `{shape, at, size, colour, turn, mouth}`: ball, box, tube or cone; its middle; across, tall and deep; `#rrggbb`; degrees about x, y and z; `mouth: true` for the mouth. The character is written standing and facing the viewer, its arms down: x to the right, y up from the ground, z to the front.
  - **The app makes** the skeleton, the other side of each limb and the clips (Idle, Walking, Talk, Yes, and Wave with an arm). Claude writes no movement.
  - **The answer:** the change's id, the character's asset id, its clips, how it speaks, the hands it can hold a thing in, and its picture (when pictures may be sent to Claude). It is an edit with Undo, and its card shows in the dock.
  - **Refused with what is wrong and where:** a character without a body, an unknown part or shape, a size of nothing, a colour that is not `#rrggbb`, more than 24 shapes in a part; and Blender missing or failing. Nothing is added then.
  - **The instructions:** build one when the creator describes a character for 3D, or wants a 3D cartoon with its own characters and the edit has none that fit; look at the picture; when it is wrong, undo it and build it again before casting it.
- **FR-A70** `run_action editor_model_ai` makes a 3D character from a picture of the edit through fal.ai (TASK-125).
- **FR-A71** A 3D shot with no place (`stage.kit: none`) is a layer over the edit's Background (TASK-126). `scene3d` and a storyboard's `stages` take the kit; what the app works out says it is a layer, and a look says that white is where it is clear. Its render's `place_at` puts its clip on Characters at the size of the canvas, and cards and outcomes say so. A storyboard beat whose shot is a layer keeps its `background`, `transition` and `camera`, in place of its `characters` only. The instructions say when to use it and that it needs something on Background.
- **FR-A72** A 3D scene the creator opened in Blender has a Blender file (TASK-127). `editor_summary` says so in words (`blender_file`: whether it was changed by hand, whether it was last rendered from the file, whether the shot's data is newer). `run_action editor_scene3d` takes `options.source: blend` to render from the file, and the health check's fix for a scene rendered from its file does so. A change to such a scene's data answers with what that means for the file. The Assistant asks before it changes or renders such a shot from its data, and cannot open Blender or change the file.
- **FR-A73** A 3D shot as a scene's visual (TASK-128, with `SCENES_3D`). `set_scene3d` writes a shot for one scene of the script: `scene3d`'s fields without a layer and without a backdrop picture, its cast from the library's 3D characters by their library ids (`library_items`) and `robot`, the built-in sample. It is checked, kept with the script (undoable; an empty cast removes it), and answered with what the shot will show (as `scene3d` answers), how it fills its scene (its clip plays again when the scene is longer, and is cut when shorter) and how long its render takes. `look_at_scene3d` takes a scene's number for it. `run_action use_scene3d` (free) renders it and makes it the scene's visual, or an extra shot (`options.shot`); a render longer than the creator's limit waits on a card that says its time, and a plan's step says its time. `project_brief` names a scene's 3D shot and whether the scene shows it. The Assistant is told that such a shot is cast from the library (a character it built lives in an edit until the creator saves it to the library), that nobody speaks in it, and that a changed shot shows only after `use_scene3d` runs again.
  - **Options:** `source` (a still picture's asset id: the character alone, whole and facing the viewer) and `name`.
  - **Paid:** it waits on a card with the price (`AI_MODEL3D_COST`), and can be a step of a plan. Nothing is sent before Confirm.
  - **The outcome:** the character's asset id, its clips (a walk and a run when the model gave a skeleton; none when it did not), how it speaks and the hands it can hold a thing in.
  - **The instructions:** it is paid and takes a few minutes; offer it when the creator asks for a character that looks like a picture; `build_character` is the free way.
- **FR-A75** The Assistant chooses among sixteen 3D places (TASK-136; while 3D scenes are on). `scene3d`'s `stage.kit` takes city, school, classroom, playground, space_station, farm and bedroom beside the older kits, and its description says what each place has; `stage.items` takes twenty more kinds. An unknown kit or item is refused with the list.
- **FR-A76** The Assistant stages a 3D shot as a place (TASK-137; while 3D scenes are on). Its instructions say that a shot must look like a place one could walk into: the place first (a `far` frame or a `fly_in`), then nearer; another frame and angle from shot to shot; the cast at different depths, walking, turning to one another and sitting; a camera move when the moment has a reason; never a run of shots that are all wide, from the front and still, with one character at the centre. `scene3d`'s `camera` takes the frame `far` and the moves `fly_in` and `fly_out`. *Not yet asked of the real Claude.*
- **FR-A77** The Assistant builds things for a 3D set (TASK-139; while 3D scenes are on). `build_object` takes a name and 1 to 60 basic shapes and adds a 3D item to the edit, free, with Undo; its picture comes back, and the result says how tall it stands and how to stand it in a set. `scene3d`'s `stage.items` (and a storyboard's and `set_scene3d`'s) takes `model`, `size` and `turn` beside `kind`. The instructions say to build what the story names and the kit lacks, and to say that a built thing is simple shapes when the creator expects a detailed model. *Not yet asked of the real Claude.*
- **FR-A78** The Assistant uses what a 3D character can do (TASK-138). Its instructions for 3D say what "hold", "then" and "up" say of a clip (a posture, the clip it goes on in, the clip that gets it up); how to seat a character on a chair, a bench, a sofa or a bed; that a cast that only stands and waves is dull, and to let it point, shrug, think, clap, crouch, look around, skip or sneak to a mark, and feel what its lines say; and that a clip may bring a face of its own. `editor_summary` gives each clip's `then` and `up` and how a model speaks, with its talk clip. *Not yet asked of the real Claude.*
- **FR-A74** The Assistant moves a 3D shot's camera around its cast and sets its focus (TASK-131; while 3D scenes are on). The `camera` of `scene3d` (and of a storyboard's beat and of `set_scene3d`) takes the moves `orbit_left`, `orbit_right`, `crane_up` and `crane_down`, and `focus` (`deep` or `shallow`); the tool says what each does, and that a shallow focus is for a medium or close shot of someone named in `on`. It writes no number for the lens: the app works out the opening (EDITOR_PRD FR-E78). A draft from `look_at_scene3d` shows the move at its moments and the blur.
- **FR-A68** The Assistant chooses a 3D scene's place, time of day and look (TASK-123; while 3D scenes are on).
  - **`scene3d`** takes four more kits and seven more items, `stage.time` (day, sunset, night), `stage.backdrop` (a still picture of the edit, by its id) and `look` (soft or toon). A storyboard's set takes the same.
  - **`editor_summary`** lists the edit's still pictures with their ids (`pictures`), placed or not, and says each 3D scene's set in words ("street at night, toon look").
  - **Refused with what is wrong:** an unknown kit, item, time or look, and a backdrop that is not a still picture of the edit.
  - **The instructions** say what each is, and to keep one look through a cartoon and one time of day in one place unless the story changes it.

  *Added on 2026-12-17. Tried with pytest's stand-ins and through the tool itself; no request went to Claude.*

## Non-functional requirements

- **Safety of spend.** No tool makes a paid call directly. Paid work is started only through `start_job` after a confirmed card. The chat's own Claude calls are the only spend a turn makes on its own, and they are recorded.
- **Least authority.** Tools receive a project slug and typed arguments; paths never come from the model; candidate ids must be ones the server found; settings go through the registry; there is no shell, file or code tool.
- **Determinism where it matters.** Health findings are computed in Python, not asked of Claude; the review's judgement is clearly separated from them.
- **Latency.** A read-only question answers in one Claude call (a few seconds). A turn's tool calls are shown as they happen, and its answer word by word as it is written (FR-A41). Threads are cached by prefix (the system prompt and the tool definitions first, the per-turn context after the last cache breakpoint) so a long thread's turns cost little more than the new text. The cache lasts an hour (FR-A52).
- **Robustness.** A turn interrupted by a restart is marked interrupted in the thread, like a job in `jobs.json`; the thread continues from its last complete message.
- **Tests.** No real Claude, fal.ai, ElevenLabs, YouTube or Meta call in any test: the Anthropic client is faked with scripted responses (text and `tool_use` blocks), and the tools' effects are checked on the project files.

## System architecture

- `videogen/assistant.py`: the system prompt; the tool registry (name, description, `input_schema` with `additionalProperties: false`, `strict`, the Python function, and whether it is read, edit or job); the loop (`run_turn(thread, message, context)`: Claude call, tool execution, pause on a card, resume on a decision, compaction); thread files; the health checks; the per-project brief and notes.
- `webui.py`: the thread routes, the `assistant` worker thread, `start_job` shared with `api_start_job`, the card decisions, the context flag for unsaved changes.
- `webui/assistant.js` (an ES module like `editor.js`), `webui/assistant.css`: the dock, cards, chips, the safe Markdown renderer, polling of the turn job, refresh of the view under it when a tool changed the project.
- `index.html`: the `<aside id="assistant">` beside `<main id="app">` and the top-bar button.
- Storage: `projects/<slug>/assistant/<thread>.json` (messages in API form, cards, costs, undo snapshots' names) and `projects/<slug>/assistant/notes.md`; general threads in `assistant/` beside `projects/` (`ASSISTANT_DIR`).
- Claude: the official `anthropic` SDK already in use (`videogen/claude.py`), through `client.beta.messages.stream` (`.create` with `ASSISTANT_STREAM` off) with the `server-side-fallback-2026-07-01` beta and `fallbacks: "default"`; model `ASSISTANT_MODEL` (default `claude-opus-5-5`), adaptive thinking (the default on that model; its earlier thinking sent back only with the instructions and tools it was made with, FR-A45), `output_config.effort` from `ASSISTANT_EFFORT` (default `medium`), `max_tokens` 16000, tools without `strict` (the API refused the grammar of these tools' strict schemas as too large), each call checked by the app against its tool's schema before it runs and answered with what the tool takes when it does not fit, `tool_choice` left `auto` (forcing a tool is rejected on this model), prompt caching on the system block and the tools, the per-turn context as a mid-conversation `system` message, `response.content` stored unchanged (thinking and `fallback` blocks included), server-side compaction when a thread grows past the trigger and, once it holds a summary, in every request. Usage is recorded with `record_usage`, per attempt from `usage.iterations`, at the rates of the model that ran it.

## Success measures

- A creator can get each use case in the table above done from the dock without opening the matching dialog, on a copy of a real project, in a browser walkthrough.
- No paid call in any test run or browser walkthrough; every paid action in a walkthrough stops at its card.
- The health check finds the planted problems in a test project (a short clip under long narration, a silent scene without a picture, an outdated render) and each fix chip runs the matching action.
- A thread of thirty turns reopens after a restart and continues.

## Risks and decisions

**Risks**

- *The Assistant does the wrong scene.* Scenes are numbered from 1 in the interface and from 0 in the files; every tool takes and reports the interface's numbering, and the brief lists each scene with its first words so Claude can check.
- *Edits collide with the creator's.* FR-A21 refuses while there are unsaved changes; the Editor's `rev` rejects a stale save; the page refreshes after a tool changes the project.
- *Cost of long threads.* Caching and compaction keep it bounded; the per-turn cost is shown; a new thread is one click.
- *Claude declines a harmless request* (a safety classifier on a children's science topic, say). The server-side fallback answers it with another model; only a decline by the whole chain is shown, plainly, with its reason.
- *The dock squeezes the Editor.* The dock collapses to a rail at narrow widths and the Editor's canvas scales; the Editor can also be used with the dock closed.

**Decisions (2026-12-04)**

The creator answered the open questions of the first draft:

1. Spend: every paid action waits for the creator's click, whatever the amount. There is no threshold setting.
2. Model: `claude-opus-5-5` at `medium` effort, both changeable in Settings.
3. Frames: a review sends up to eight low-resolution stills of the render by default (`ASSISTANT_FRAMES` on).
4. Fallback: on. A declined request is answered server-side by the model Anthropic routes it to (`fallbacks: "default"`), and the answer says which model answered.
5. General threads live in `assistant/` beside `projects/`.
6. Settings: the Assistant never changes them. It says where each one is and offers a chip that opens the section.
7. The dock sits on the right and pushes the page.
8. Answers appear when the turn finishes, with the tool calls shown meanwhile. Word-by-word streaming of the answer may be a later task. *Revised the same day, after the first real use:* the creator asked for word-by-word streaming. It is FR-A41 (TASK-074), on by default and switchable in Settings → Assistant.
