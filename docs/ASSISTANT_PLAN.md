# Assistant implementation plan

Last updated: 2026-12-04 · Status: approved 2026-12-04; TASK-066 to TASK-072 done (the first release), TASK-073 and TASK-074 done · For [ASSISTANT_PRD.md](ASSISTANT_PRD.md) · Tasks TASK-066 to TASK-074 for [BACKLOG.md](BACKLOG.md)

This plan turns the Assistant PRD into tasks the way the Editor's plan did: one task, one commit on `improvements`, the full suite passing first, the task's section written into BACKLOG.md when it is done. Points are the backlog's (1 is a small change; 8 is the size of TASK-027).

## Summary

| Milestone | Tasks | Points | What it proves |
| --- | --- | --- | --- |
| 1. The dock answers | TASK-066, TASK-067 | 8 | The dock stays open across pages and restarts; a question about a project is answered from its files; the turn's cost is recorded; the health check finds planted problems |
| 2. The dock acts | TASK-068, TASK-069 | 9 | A script edit and an Editor edit from the chat, each undone; a paid action stops at its card and starts on Confirm through the same checks as the button; a free search shows a picker |
| 3. The dock reviews and plans (first release with 1 and 2) | TASK-070, TASK-071, TASK-072 | 11 | A review with fix chips; "a video for kids about gravity" as a plan that stops at the script and ends in the Editor; context, chips, an attached image and notes |
| 4. Later | TASK-073 | 8 | A whole Editor timeline composed from a brief |
| 5. After the first real use | TASK-074 | 2 | The answer appears word by word as it is written; Stop ends it there |

The first release is milestones 1 to 3, 28 points: four to five working sessions at the pace of TASK-047 to TASK-065.

**Decisions.** The creator answered the PRD's open questions on 2026-12-04: every paid action waits for a click, whatever the amount; `claude-opus-5-5` at `medium` effort; frames in reviews on; Anthropic's server-side fallback on; general threads in `assistant/`; Settings never changed by the Assistant, only pointed to; a dock on the right that pushes the page; answers shown when the turn finishes.

**Order.** TASK-066 (dock, threads, loop, first tools) → TASK-067 (read tools, health check) → TASK-068 (edit tools, undo) → TASK-069 (job tools, cards) → TASK-070 (review) → TASK-071 (plans, create project, brief) → TASK-072 (context, chips, attachments, notes). TASK-067 and TASK-068 only need TASK-066; TASK-070 needs TASK-067 and TASK-069; TASK-071 needs TASK-069.

## Design decisions

**D1. The app hosts the loop; Claude is called through the SDK already in use.** `videogen/claude.py` already calls Claude with the official `anthropic` SDK (structured outputs, web search, cost recording). The Assistant adds a tool-use loop in `videogen/assistant.py` on the same client. *Considered and not chosen:* Anthropic's Managed Agents (Anthropic hosts the loop and a sandbox; in beta; bills session time on top of tokens and keeps session history until deleted). Every tool here acts on files in the creator's project folders and on the local Flask process's job queue, so a hosted loop would only round-trip each call back to this machine; and the card protocol below needs the loop to pause for a click and survive a restart, which is simplest when the app owns the loop and its state. The SDK's beta tool runner was considered too: it drives the loop for tools you define, but pausing for a click across HTTP requests and restarts is a manual loop's job.

**D2. A turn is a job in a thread of its own.** `Job` stays; a turn is `Job(project=None, action="assistant", label="Assistant: <first words>")` charged to the thread's video (`job.charge`) and run by the same `run_job` as the queue's worker, in a thread of its own (as built in TASK-066: a second queue would make one thread's turn wait for another's), so a turn never waits behind a render, never blocks a video's jobs, and two threads can answer at once. `project=None` skips the busy check. The dock polls `/api/jobs/<id>?since=` like the project page does and shows the lines as the working row ("Reading the brief of this video"). A turn is kept out of the top bar's activity and the video's `jobs.json`; the thread records each turn's state, so a turn cut off by a restart shows as interrupted.

**D3. The thread is an append-only file of what the API saw.** `projects/<slug>/assistant/<id>.json` holds `{"id", "title", "created", "messages": [...API messages...], "cards": {...}, "costs": [...], "pending": null | {"tool_use_id", "card"}, "binding": {"print", "since"}}`. Every `response.content` is stored unchanged (`to_dict()`), thinking blocks included, and sent back unchanged: the model ties thinking blocks to the conversation that produced them, so the harness never edits history. The one exception is the API's own rule for a turn that fell back in the middle of an answer: the declined model's thinking and tool-use blocks before the last `fallback` block are left out when the thread is sent again, and the `fallback` block stays where it appeared. The second (TASK-082): the API ties a thinking block to the `system` prompt and the set of tools it was made with as well as to the messages before it, and refuses one replayed under others with a 400 ("Invalid `signature` in `thinking` block. The block is bound to a different conversation", first met on 2026-12-06 in a thread begun before TASK-081 changed the instructions and tools). The system prompt changes with the app's instructions and with the video's brief, age and notes; the tools change with the app. So the thread keeps a `binding`: `print`, a hash of the system prompt and the tools sorted (their order does not count), and `since`, the message from which thinking is sent back. When the print differs from the last request's, the thinking of every message before now is left out from then on, while the messages, tool calls and results are still sent (removing every thinking block before a point keeps the later ones valid). A thread from before TASK-082 has no binding, so its earlier thinking is left out once. Each request also sets `thinking.block_binding.prefix_mismatch_behavior: "drop_block"` (beta `thinking-binding-controls-2026-08-01`), so a block the API still finds bound elsewhere is dropped instead of failing the turn; a drop reported in the response's `input_transformations` (`thinking_dropped`, `prefix_binding_mismatch`) moves `since` past it. For a model that refuses that control it is left out like the other optional parts, and a 400 "bound to a different conversation" then leaves out all earlier thinking and sends the request once more. When a thread passes the compaction trigger, the request goes through the beta endpoint with `context_management={"edits": [{"type": "compact_20260112"}]}` (beta `compact-2026-01-12`) and the returned compaction block is stored like any content. From then on every request of that thread asks for compaction, whatever its size (TASK-134): the API takes a `compaction` block back only in a request with that beta, and after a summary the prompt is short again. The dock's view (text, cards, tool summaries, costs) is derived from the messages, never stored separately.

**D4. The request shape.** `client.beta.messages.create(model=ASSISTANT_MODEL, betas=["server-side-fallback-2026-07-01", "thinking-binding-controls-2026-08-01"], fallbacks="default", thinking={"type": "adaptive", "block_binding": {"prefix_mismatch_behavior": "drop_block"}}, max_tokens=16000, system=[{"type": "text", "text": SYSTEM + brief, "cache_control": {"type": "ephemeral"}}], tools=TOOLS (each with "additionalProperties": False and every property required, none strict: on 2026-12-04 the API refused 33 strict tools (it takes at most 20) and then 18 ("the compiled grammar is too large"), so the app now checks each call against its tool's schema before running it, and `python pipeline.py --smoke --yes` sends one real request of this shape), messages=thread + [{"role": "user", "content": text}, {"role": "system", "content": context_line}], output_config={"effort": ASSISTANT_EFFORT})`. Thinking is adaptive, the default on `claude-opus-5-5`, sent explicitly since TASK-082 for its `block_binding` (D3); `tool_choice` stays `auto` (forcing a tool is a 400 on this model); the per-turn context (route, tab, scene, selection, time) is the mid-conversation `system` message after the user's text, so the cached prefix (system prompt and tools) is untouched. `stop_reason` is checked before any tool runs: `refusal` (the whole fallback chain declined) ends the turn with the decline shown, `max_tokens` with "cut off; continue?", `pause_turn` is sent back, `tool_use` runs the tools and appends all results in one user message, `end_turn` ends it. Usage of every request of the turn goes to `record_usage(model, "assistant", responses)` under the project (`costs.TASK_LABELS["assistant"] = "Assistant"`); `record_usage` learns to read `usage.iterations`, so a declined attempt and the fallback model's answer are each priced at the rates of the model that ran them, and the dock says when another model answered (`response.model`). `fallbacks` is left out when `ASSISTANT_FALLBACK` is off. With `ASSISTANT_STREAM` on (TASK-074) the same request goes through `client.beta.messages.stream(**call)` and `get_final_message()` gives the message to store, unchanged; the text deltas go to the turn's job as the text so far (started again at a `fallback` block), and the creator's Stop, checked at every event, closes the stream and keeps the text written (the usage from `message_start`, the output counted from the characters received). A `refusal` keeps nothing of what the declined answer wrote. TASK-066 checks against the live documentation that the fallback and compaction betas combine on one request; if they do not, a long thread offers "Start a new thread from a summary" instead of compaction.

**D5. Three kinds of tool, one registry.** Each tool is `Tool(name, description, schema, fn, kind)` with `kind` in `read`, `edit`, `job`. Read tools return compact JSON built from the same functions the pages use (`project_state`, `editor_payload`, `all_costs`, `setup_problems`, `job_history`). Edit tools call the same functions the PUT routes call (`clean_script` and `remap_scenes`, `save_document` with `rev`), snapshot before, write the activity log, and return a change id. Job tools call one `start_job(p, slug, data)` lifted out of `api_start_job` and `start_editor_job`, so the Assistant cannot start what a button cannot. Scene numbers in every tool are the interface's (from 1); the brief lists each scene as "Scene 3 (0:41, 29 words): 'Light from the sun…'".

**D6. The card protocol.** A job tool asks `estimate_costs` first. With items, or for a publishing action, it does not start the job: it writes `pending = {tool_use_id, card}` into the thread, appends nothing, and the turn ends with the card shown. `POST .../cards/<id>` with `confirm` runs `start_job`, waits for the job (polling `JOBS`, with the job's lines as the turn's), appends the `tool_result` (the outcome and the log tail) and continues the loop in a new turn job; `decline` appends a `tool_result` saying the creator declined and continues. A new message while a card waits declines it first. There is no threshold: every action whose estimate has items waits for its card, whatever the amount. Publishing actions (`upload`, `upload_short`, `editor_publish`, `editor_instagram`) show the card even when free, with the same channel, privacy and disclosure facts the Upload panel shows. (As built in TASK-069: `start_job` was not lifted out. Every tool already calls the web interface's routes in-process, so `run_action` and the card's Confirm post to `POST /api/projects/<slug>/jobs`, which has every check the button has. The job is started by the decision route itself, so a refusal is the card's outcome at once and the page can follow the job; the resumed turn only waits for it.)

**D7. Edits never overwrite the creator's work.** The context carries `dirty` (unsaved script edits on the project page) and `editor_dirty` (unsaved Editor changes); an edit tool refuses with the reason while either is set. An Editor edit saves through `save_document(p, doc, rev, keep="assistant")`, which keeps the previous document as a revision; the dock, when a turn's result lists `editor_changed`, calls the Editor's reload (the Editor already handles a 409 stale save by taking the server's copy; the reload uses that path without waiting for the autosave). A script edit keeps the previous `script.json` as `assistant/undo/<change>.json` and the dock reloads the project view (`loadProject`) when the turn ends with `project_changed`. `undo(change)` restores the snapshot through the same save path, so it is validated and logged too.

**D8. The health check is Python.** `assistant.health_check(p, slug)` returns findings `{code, scene, text, fixes: [{tool, args, label}]}` from the project's files and the existing helpers (`timeline.json` for scene seconds, `clip_info` for clip lengths, `voice.silent_seconds`, the render record's changes, `setup_problems`, `untranslated`, `uses_ai`). The review hands the findings to Claude as data; Claude adds judgement and never recomputes them. (As built in TASK-067: `assistant.health_findings(state)` reads the project's state as `GET /api/projects/<slug>` gives it, which carries all of these, so the checks use the numbers the pages show.)

**D9. The dock is its own module.** `webui/assistant.js` (an ES module imported by `app.js` at start when `/api/status` says the Assistant is on), `webui/assistant.css`, an `<aside id="assistant">` and a top-bar button in `index.html`. `app.js` exposes what the dock needs (`api`, `h`, `toast`, `S` for the context, `loadProject`, the Editor instance for reload and selection) through a small `ctx` object, as `editor.js` gets its `ctx`. The dock never reaches into `#app`. Markdown is rendered by a small safe renderer in the module (no library, no raw HTML).

**D10. Tests.** `tests/test_assistant.py` with `FakeAnthropic` in `tests/helpers.py`: `messages.create` returns scripted responses (text, `tool_use` blocks with ids, `stop_reason`, `usage`) in order and records every request, so a test can assert what Claude was sent (the brief's scene numbering, the context line, the tool results) and what happened to the files. Node: `webui/tests/assistant.test.mjs` on the stand-in DOM (the dock mounts outside the routed view, survives a route change, renders a card and sends the decision). Browser: a walkthrough on copies (w18 onwards) that opens the dock, asks a question, gets a card and clicks **Not now**; nothing paid is confirmed.

## The tool registry

| Tool | Kind | Through |
| --- | --- | --- |
| `list_projects`, `project_brief`, `scene_details`, `editor_summary`, `costs_summary`, `setup_status`, `job_status`, `activity_tail`, `settings_values`, `retention`, `health_check`, `search_visuals` | read | `project_state`, `editor_payload`, `all_costs`/`cost_summary`, `setup_problems`, `JOBS`/`job_history`, `activity.log`, `current_settings`, `scene_retention`, `assistant.health_check`, the candidates search of `api_candidates` |
| `set_narration`, `set_visual`, `set_shots`, `set_transition`, `set_pause`, `set_music_cue`, `move_scene`, `split_scene`, `join_scenes`, `delete_scene`, `add_scene`, `set_video_details`, `apply_factcheck_fix` | edit | `clean_script`, `remap_scenes`, `write_review` (as `api_save_script`) |
| `editor_apply` | edit | `save_document` with `rev`, `keep="assistant"` |
| `undo` | edit | the change's snapshot through the same save path |
| `run_action` | job | `start_job` (lifted from `api_start_job` and `start_editor_job`), `estimate_costs` |
| `create_project` | job | the create routes' functions (`api_create_project`'s body lifted into `create_project`) |
| `import_to_editor` | job | `api_editor_import`'s function |
| `review_video` | read | the brief, `health_check`, `retention`, stills by FFmpeg when `ASSISTANT_FRAMES` |
| `library_items`, `storyboard` | read, edit | the library and music routes; the Editor's library, media and save routes, one revision (TASK-073) |
| `open_page`, `remember` | client / notes | the dock navigates; `assistant/notes.md` |

About twenty-five tools with compact schemas: small enough to send whole on every turn (cached), so no tool search.

## Settings

| Setting | Kind | Default | Meaning |
| --- | --- | --- | --- |
| `ASSISTANT` | choice | `off` | `on` shows the dock and its routes |
| `ASSISTANT_MODEL` | text | `claude-opus-5-5` | the chat's model (priced in `CLAUDE_PRICES`) |
| `ASSISTANT_EFFORT` | choice | `medium` | `low`, `medium`, `high` |
| `ASSISTANT_MAX_STEPS` | float | 12 | tool calls per turn before it stops and reports |
| `ASSISTANT_FALLBACK` | bool | on | a request the model declines is answered by the model Anthropic routes it to (server-side fallback) |
| `ASSISTANT_STREAM` | bool | on | the answer appears word by word as Claude writes it, and Stop ends it there (addition, TASK-074) |
| `ASSISTANT_FRAMES` | bool | on | a review may send up to eight low-resolution stills of the render |
| `ASSISTANT_CHIPS` | bool | on | quick-action chips above the input, by page (addition, TASK-072) |
| `ASSISTANT_DIR` | folder | `assistant` | general threads (a project's threads live in its folder) |

The Settings page gets an **Assistant** section; `api_status` reports `assistant: {"on", "model", "chips"}` so the dock knows whether to mount and whether to show its chips.

## Tasks

### TASK-066: The dock, threads and the first answer (5 points)

- [x] `videogen/assistant.py`: the system prompt (who the creator is, what the app does, the tools' rules, scene numbering from 1, "say what you read", never claim a job finished before its result), `Thread` load/save/list (D3), `run_turn` (D4) with `max_steps` and the fallback, `record_usage` under `assistant` reading `usage.iterations`, `TASK_LABELS["assistant"]`; the registry (D5) with `list_projects`, `project_brief`, `scene_details`, `open_page`.
- [x] `webui.py`: the `assistant` worker and queue (D2); `GET/POST /api/assistant/threads` (`?project=`), `GET/DELETE/PATCH /api/assistant/threads/<id>`, `POST .../messages` (starts the turn job, returns it), `POST .../stop`; `api_status.assistant`; `SETTINGS` and `current_settings` for the seven settings; `config.configure` reads them; 404 when off.
- [x] `index.html`: `<aside id="assistant" hidden>` after `<main>`, the top-bar button with the badge; `app.js` imports `assistant.js` when on and passes `ctx`; `route()` untouched except for the context it exposes.
- [x] `webui/assistant.js` and `assistant.css`: the dock (open/close, width drag, localStorage), the thread menu (switch, new, rename, delete), messages with the safe Markdown renderer, the working row from the turn job's lines, Stop, the input (Enter, Shift+Enter, Escape), unread badge, the per-turn cost line, the context chip.
- [x] Settings → Assistant section; README's web interface section gets "The Assistant"; `PROJECT_STATE`, `BACKLOG`, PRD numbering.
- [x] Tests: `FakeAnthropic`; thread routes; a turn that calls `project_brief` and answers, with the brief's scene lines and the context `system` message asserted in the recorded request; cost recorded under `assistant`; `max_steps` stops a looping fake; a fake fallback answer (a `fallback` block, two `usage.iterations`) priced per attempt and labelled with the answering model; a `refusal` and a `max_tokens` fake shown as such; 404 when off. Node: the dock mounts outside `#app`, survives `route()` replacing `#app`, renders a message.

Verification: the browser walkthrough asks "what is this video about?" on a copy and reads the answer; no paid call (the fake server has no key, so the turn fails before Claude: the walkthrough checks the dock, the thread and the failure's display, and the Python tests check the turn).

### TASK-067: Read tools and the health check (3 points)

- [x] `editor_summary`, `costs_summary`, `setup_status`, `job_status`, `activity_tail`, `settings_values` (keys and tokens never), `retention`, `search_visuals` (the candidates search as a tool; results held in `CANDIDATES` as today, returned by id with thumbnail URLs for the dock's picker in TASK-069).
- [x] `health_check` (D8) with the catalogue of FR-A31; each finding names its fixes as tool calls.
- [x] Tests: a planted project (a 3 s clip under 12 s of narration, a silent scene without a picture, an outdated render, an unresolved issue, a missing translation, a stage not set up) yields exactly those findings with the expected fixes; the summaries' shapes; `settings_values` has no key.

Verification: VERIFIED by `tests/test_assistant.py`.

### TASK-068: Edit tools, undo and the refresh (4 points)

- [x] Script edit tools of FR-A18 through `clean_script`/`remap_scenes`/`write_review`, snapshot to `assistant/undo/`, activity log line "Assistant: scene 3's narration changed".
- [x] `editor_apply(ops)` with the typed operations of FR-A19, validated by the pydantic document, saved with `keep="assistant"`; the result lists `editor_changed`.
- [x] No tool changes Settings: the system prompt says so, and a request to change one is answered from `settings_values` with what it does, its section, and a chip that opens it.
- [x] `undo(change)`; the dock's change cards with Undo; the dock reloads the project view or the Editor when a turn's result says so (D7); the context's `dirty` and `editor_dirty` refuse edits (FR-A21).
- [x] Tests: each script tool's effect on `script.json` and the narration files' remap; an Editor op saved with a new `rev` and the previous document as a revision; a stale `rev` (the Editor saved meanwhile) refused and retried on the fresh document; a request to change a setting answered with its section and `.env` untouched; an edit refused while `dirty`; the activity log lines. Node: a change card's Undo posts the decision; the dock calls `ctx.reload` on `project_changed`.

Verification: a browser walkthrough asks "shorten scene 2's narration to one sentence" on a copy (against a local fake Claude endpoint, as TASK-066's walkthroughs do) and sees the Script tab update and Undo restore it. Done: see BACKLOG.md.

### TASK-069: Job tools and the cards (5 points)

- [x] `start_job(p, slug, data)` lifted from `api_start_job` and `start_editor_job`; both routes call it; `run_action` calls it after `estimate_costs` (D6).
- [x] The card protocol: `pending` in the thread, `POST .../cards/<id>` with `confirm`/`decline`, the wait for the job and its outcome as the `tool_result`, the resumed turn; a new message declines a waiting card; publishing carded even when free, with channel, privacy and disclosure.
- [x] The dock's estimate card, picker card (from `search_visuals` results; a pick runs `pick_visual` through `run_action`), job row (label, stage, last line) and the Stop that also stops a waiting turn.
- [x] Tests: a fake turn calling `run_action("find_visual", scene=11)` ends with a card and no job started; `confirm` starts the job through `start_job` (the same 409 and `setup_problems` as the route), the job's outcome reaches the next request as the `tool_result`; `decline`; a free action starts at once; a paid action of a fraction of a cent is still carded; `upload` carded even when free; a message during a pending card declines it; the picker's candidate must be a server-found id.

Verification: the browser walkthrough asks for another visual for a scene on a copy (against the fake Claude endpoint), sees the picker and the estimate card, clicks **Not now**; nothing paid is confirmed. Done: see BACKLOG.md.

### TASK-070: The review (3 points)

- [x] `review_video` (FR-A29): the brief, the findings, retention, and when `ASSISTANT_FRAMES` is on, up to eight stills of `final.mp4` at 320 px wide extracted with FFmpeg at evenly spaced times and sent as `image` blocks (base64 JPEG) with the scene each falls in.
- [x] The system prompt's review structure: findings first, then hook, structure, pacing, visuals, title and thumbnail, each point specific to a scene and ending in a fix chip (FR-A30); the dock renders fix chips that call the tool.
- [x] Tests: the review's request carries the findings as data and the stills when on (none when off or without a render); a fix chip's call runs the matching tool.

Verification: VERIFIED by `tests/test_assistant.py`; the walkthrough shows a review with its chips (against the fake Claude endpoint). Done: see BACKLOG.md. (As built: a fix chip sends its label as the creator's message, so Claude runs the matching tool with the conversation in view, and paid fixes still go through their card.)

### TASK-071: Plans, a new project from the chat, the brief (5 points)

- [x] `create_project(mode, topic|script, minutes, channel, brief)` through the create routes' functions; `brief` saved in `meta.json` (`audience`, `tone`, `style`) and given to `write_script`, `fact_check`'s tone, `write_image_prompts` and the Assistant's system prompt; the project page shows the brief under the title (addition).
- [x] The plan card (FR-A32): the Assistant proposes steps with `run_action` calls and their estimates (a `plan` tool returns the card; **Confirm all** runs the steps in order, each as a confirmed card whose job is awaited; **Step by step** cards each paid one); checkpoints at the script (the plan stops and says "read the script on the Script tab; tell me to go on") and before any publish; a failed step stops the plan with the fix (FR-A35).
- [x] `import_to_editor` and `open_page` end "in the video editor" with the edit open.
- [x] Tests: "a video for kids about gravity" as a scripted turn: `create_project` with the brief, a plan card with the right steps and total, **Confirm all** running create → prepare → the checkpoint, the writer receiving the brief; a failed step stops the plan.

Verification: the walkthrough shows a plan card and a new video's card with its brief on copies; nothing paid is confirmed. Done: see BACKLOG.md. (As built: the brief is kept in `project.json`, where the app keeps a video's other details; a new video is a card of its own rather than a plan's first step, since the plan's other steps need the script it writes, and the script is the checkpoint after which Claude proposes the plan.)

### TASK-072: Context, chips, attachments and notes (3 points)

- [x] The context object (FR-A9) built by the dock from `S` and the Editor (route, slug, tab, selected scene, clip id and name, playhead frame, dirty flags), shown in the context chip; the system message carries it.
- [x] Quick-action chips per page (FR-A36).
- [x] An image dropped or pasted into the dock (FR-A37): sent as an `image` block with the message, or saved through the upload-visual and Editor media routes' functions with the provenance line.
- [x] `remember(note)` and `assistant/notes.md` in the thread menu and the system prompt (FR-A38).
- [x] Tests: the context line in the request; chips per page in the Node test; an attached image in the request and saved as a visual; notes read into the prompt.

Verification: a walkthrough drops a picture into the dock on the Editor page of a copy and sees it in the bin. Done: see BACKLOG.md. (As built: a picture always goes to Claude with the message, at most 1024 px a side, and is saved into the project only when the creator asks; the chips can be switched off in Settings.)

### TASK-073: Composing an edit from a brief (later, 8 points)

A storyboard tool that turns a brief into a timeline: titles, library characters placed with presets and paths, backgrounds generated (each a card), narration through `editor_narrate` (carded) and captions from its words, music from the library, laid out on the Editor's tracks through `editor_apply`; the creator watches the preview and asks for changes in the same thread. Needs TASK-071 and a browser walkthrough of its own.

- [x] `library_items` and `storyboard(project, beats, music, style, start)`: titles, backgrounds, characters with presets or paths, and a music track laid out beat by beat as one change with one Undo.
- [x] The paid parts (each beat's narration, each background to generate) returned as `to_make`, for one plan card; `place_at` on `editor_narrate` and `editor_generate` puts each result at its beat when its job finishes, a narration with captions from its word timings.
- [x] Tests: a storyboard's layout, refusals and Undo; a plan of its paid parts confirmed with the services faked and each result placed; the dock's "Then placed" lines and the Editor's reload.

Verification: a walkthrough lays out a cartoon on a copy of an animation and shows the plan card of its paid parts; Not now only. Done: see BACKLOG.md. (As built: the layout is saved in one revision through the Editor's save path rather than as `editor_apply` operations, so a mistake anywhere changes nothing and one Undo takes it all back; the paid parts are one plan rather than a card each, with where each result goes shown on its step.)

### TASK-074: The answer streamed word by word (2 points)

The creator's request after the first real use, replacing decision 8: the answer appears as Claude writes it. The request is streamed (`client.beta.messages.stream`), the text so far rides on the turn's job, and the dock polls faster while it streams and reveals the text a few words at a time; Stop ends a streamed answer at once.

- [x] `ASSISTANT_STREAM` (on); the request streamed, the message stored exactly as the API sent it; the text so far on the job, started again after a fallback block.
- [x] Stop at any event: the text written kept, the stream closed, the usage recorded; a declined answer keeps nothing.
- [x] The dock: the live bubble, the reveal, held-back marks, the thread fetched again between requests, "Writing the answer…", `aria-busy`.

Verification: a walkthrough watches an answer grow in the dock against a fake endpoint that streams server-sent events, and stops a long one midway. Done: see BACKLOG.md.

## What the first release does not do

Voice; a thread shared across projects; any tool beyond the registry. See the PRD's non-goals. (Streaming of the answer text, left out of the first release, came with TASK-074.)
