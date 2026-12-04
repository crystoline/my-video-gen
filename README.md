# MyVideoGen

Turn a topic or your own script into a narrated, captioned 1080p video for a faceless channel. Download the video or upload it to YouTube as private for review. Science & space is the built-in channel, and you can create profiles for other subjects.

**How it works**

1. Claude writes the script and a shot list.
2. A second Claude pass fact-checks the script, searching the web for primary sources.
3. You review the script.
4. ElevenLabs narrates it.
5. Visuals come from NASA's image library (space, planets, Earth from orbit) and stock footage from Pexels and/or Pixabay (Earth subjects).
6. FFmpeg renders the video with slow zooms on still images and cross-fades between scenes.
7. The script makes word-accurate captions and a thumbnail.
8. It uploads to YouTube.

Each topic gets a folder in `projects/`. If anything fails, run the same command again and it resumes where it stopped.

The product requirements (goals, requirements, architecture, metrics and roadmap) are in [docs/PRD.md](docs/PRD.md).

## 1. Install

You need Python 3.10+ and FFmpeg. FFmpeg 4.3 or newer gives you cross-fades; older versions still work, with hard cuts.

- **Windows:** `winget install ffmpeg`
- **macOS:** `brew install ffmpeg`
- **Ubuntu:** `sudo apt install ffmpeg`

Then create a virtual environment and install the Python packages:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt    # Windows: .venv\Scripts\pip install -r requirements.txt
cp .env.example .env
```

If your system Python is older than 3.10 (Ubuntu 20.04 ships 3.8), get a newer one without touching the system Python via [uv](https://docs.astral.sh/uv/): run `curl -LsSf https://astral.sh/uv/install.sh | sh`, then `uv python install 3.12`, and create the venv with `python3.12 -m venv .venv` instead.

`.env`, `client_secret.json`, `youtube_token.json`, `channels.json`, `music/` and `projects/` are listed in `.gitignore`, so they stay out of version control.

## 2. Get your keys (put them in `.env`)

- **Anthropic:** create an API key at console.anthropic.com. `ANTHROPIC_MODEL` writes the script; `ANTHROPIC_FACTCHECK_MODEL` checks it and may run up to `FACTCHECK_SEARCHES` web searches per video (set it to 0 to check from memory only).
- **ElevenLabs:** create an API key, then pick or design a voice and copy its Voice ID. Pick one voice and keep it; it becomes your channel's identity.
- **Stock footage:** set `PIXABAY_API_KEY` (free; the key is shown at pixabay.com/api/docs once you log in) and/or `PEXELS_API_KEY` (pexels.com/api, which paused issuing new keys in 2026). Pexels is tried first when both are set. With neither, every scene uses NASA imagery, which is weak for Earth-bound subjects. The NASA library needs no key.
- **More visual sources (optional):** Wikimedia Commons (history, people, places, documentary footage) and Openverse (openly licensed photos from Flickr and museums) work without a key. Add `UNSPLASH_ACCESS_KEY` (unsplash.com/developers) for high-quality photos and `SMITHSONIAN_API_KEY` (free from api.data.gov) for public-domain museum images. Only files whose licence allows use in a monetised video are offered (public domain, CC0, CC BY; CC BY-SA only if you allow it), and every one is credited in the description. In the web interface's Settings you can switch each source on or off and set the order they are tried in.
- **AI visuals (optional):** add `FAL_KEY` from fal.ai and switch AI visuals on in Settings (images only, or images and short video clips). You then generate pictures from the visual picker's **AI-generated** source, or set a scene's source to AI-generated so "Fetch visuals" makes an image for it. Every generation shows its price first, generated files stay in the project's `ai` folder so you can pick them again without paying twice, and videos that use them are always marked as containing synthetic media when uploaded.
  - **Models.** The default is FLUX.2 [pro] (`fal-ai/flux-2-pro`, about $0.045 at 1920×1080). MyVideoGen also knows how to ask Seedream 4.5 (`fal-ai/bytedance/seedream/v4.5/text-to-image`, $0.04 at 2560×1440) and Nano Banana Pro (`fal-ai/nano-banana-pro`, $0.15 at 16:9 2K, strongest on complex scenes) for 16:9 pictures; other models get FLUX's standard 16:9 size. Models that make one image per request are asked once per image. If your `.env` still names `fal-ai/flux/dev`, change it in Settings.
  - **Prompts written by Claude.** Before it makes images for scenes set to AI-generated, Claude reads the whole narration and writes each scene's prompt (what the camera sees: subject, setting, period details, shot size, light), plus one look shared by all the video's images, so they match (`CLAUDE_IMAGE_PROMPTS`, on by default; about a cent per video, in one call). Prompts never show a real person's face and never pass a scene off as a real photograph. In the picker, **Write with Claude** (or **Rewrite**) does one scene again; the prompt box shows what will be sent, and you can edit it before generating. They are saved in `script.json` (each scene's `visual.prompt`, and `image_style`). Without Claude, the visual search words are the prompt.
  - **Several takes, the best kept.** Set **Takes per scene** (`AI_TAKES`, Settings → AI-generated visuals) to 2, 3 or 4, and a scene set to AI-generated gets that many images; Claude looks at them with the narration and keeps the best, leaving out garbled lettering, extra fingers, warped faces and the like (about a cent per scene on top of the images). The log says which take it chose and why. Every take is paid for and stays in the picker's **AI-generated** results, so you can switch to another at no cost. Without Claude, or when it finds none good, the first take is used. Preparing the whole video spends its `AUTO_AI_IMAGES` budget per scene, so each scene there costs that many takes; the estimate says so.
  - **Animating a still.** With video clips on, each AI image in the picker has **Animate…**: it becomes a 5-second clip that starts from that picture (`AI_ANIMATE_MODEL`, default Kling 2.5 Turbo Pro image-to-video at $0.35), which usually looks more real than a clip made from words. You choose how it should move: Claude's suggestion for the scene (written with the script, see Transitions and motion by Claude), one of nine camera moves (slow push-in, pull-back, pan either way, tilt up, orbit, sideways glide, a still camera with only the scene moving, dramatic push-in), or your own words; with none given, the scene's suggestion is used, else the slow push-in. Kling 2.6 and 3 are asked for clips without sound, since the render drops the sound and it costs extra. fal.ai reads the picture from where it stored it when it was made, so nothing is uploaded; once fal.ai has let it expire (or for images made before this), it is uploaded once to fal.ai's storage, which can take a minute or two on a slow connection.
  - **Animating any picture.** Every picture on the Visuals tab (a stock photo, an archive or NASA picture, your own upload, or an AI image; the main visual or an extra shot) has **Animate…** too. The clip takes the picture's place in that scene, keeps its credit with "animated with AI" added and its licence, and makes the video count as AI content for YouTube. A picture fal.ai does not have yet is uploaded first (about a minute on a slow connection), and where fal.ai keeps it is remembered, so trying again does not upload it again. Clips, charts (the AI would redraw their numbers) and pictures whose licence forbids changed versions (CC "ND") cannot be animated. With video clips off, the button says how to turn them on.
  - **Reusing what you made for other videos.** In the picker's **AI-generated** source, switch **This video's** to **All my videos** to also list the images and clips generated for your other videos, each marked with the video it was made for. Using one costs nothing: it is copied into this video's `ai` folder (and recorded with where it came from), so each video keeps working on its own. It can be animated like this video's own images.
- **YouTube:** set this up in Google Cloud Console.
  1. Create a project and enable **YouTube Data API v3**. Also enable the **YouTube Analytics API** if you want watch time in the web interface's statistics.
  2. Configure the **OAuth consent screen** and add your Google account as a test user.
  3. Go to Credentials → Create **OAuth client ID** → type **Desktop app**.
  4. Download the JSON file and save it as `client_secret.json` next to `pipeline.py`.

  Sign in once with `python pipeline.py --login`, which opens a browser and saves the login token. Otherwise the first interactive upload asks you to sign in. Paths in `.env` are relative to `pipeline.py`, so the pipeline works from any working directory.
- **Instagram (optional, for Reels from the Editor):** the Editor's Publish screen can post a finished export as a Reel through Meta's Instagram Platform. You need an Instagram professional account (business or creator), a Meta app and a long-lived access token.
  1. At developers.facebook.com, create an app and add the **Instagram** product. Choose its login: **Instagram Login** (Business Login for Instagram; no Facebook Page needed; requests go to graph.instagram.com) or **Facebook Login for Business** (the account must be linked to a Facebook Page; requests go to graph.facebook.com).
  2. The publishing permissions are `instagram_business_basic` and `instagram_business_content_publish` for Instagram Login, and `instagram_basic`, `instagram_content_publish`, `pages_show_list` and `pages_read_engagement` for Facebook Login. Accounts with a role on the app (its developers, or Instagram testers added in the dashboard) can use them while the app is in development mode, without App Review.
  3. Generate a long-lived access token for your account (the Instagram product's **Generate token**, or the Graph API Explorer followed by the long-lived exchange) and note the account's id shown with it.
  4. Put them in `.env` as `INSTAGRAM_ACCESS_TOKEN` and `INSTAGRAM_USER_ID`, set `INSTAGRAM_API` to `instagram` or `facebook`, restart the web UI and press **Check the account** in **Settings → Instagram Reels (Editor)**: it names the account and its posting quota when the token works and may publish, which is the eligibility test. Tokens last 60 days; generate a new one when the check fails.

  How the video reaches Meta depends on the login: Meta documents the resumable upload from your computer for Facebook Login for Business; with Instagram Login it fetches the video from a public link, so the Editor puts the export on fal.ai's storage first (`FAL_KEY` needed). `INSTAGRAM_UPLOAD` in Settings overrides that choice. No session has posted for real: the flow follows Meta's documentation and is tested against a fake of it, so the first real post may find a detail to fix.

**Check the keys with one call each.** `python pipeline.py --smoke` lists one smallest call to each service you have set up (Claude asked for a one-word answer, fal.ai removing the background of a 16-pixel picture, ElevenLabs reading "Hello." and transcribing it, YouTube and Instagram looked up for free) with what each costs, and says what is not set up yet; `--yes` makes the calls, about a cent in all, and reports what each service answered. `--only narrate,transcribe` picks checks. The spend is recorded in `costs.json` in the projects folder. The tests never make these calls.

## 3. Run

Activate the venv first (`source .venv/bin/activate`, on Windows `.venv\Scripts\activate`) or call `.venv/bin/python` directly instead of `python` below.

```bash
# Build the video only (good for your first tries)
python pipeline.py "Why is Mars red?" --no-upload

# Build and upload as private
python pipeline.py "How do auroras form?" --minutes 8

# Build, upload and schedule
python pipeline.py "Why does Earth have seasons?" --publish-at 2026-11-05T15:00:00Z
```

The script pauses after writing. At that point:

1. Read `projects/<topic>/review.md`. It shows the narration's character count (what ElevenLabs will bill), the fact-checker's issues with their sources, and a list of claims to double-check. The fact-checker's full notes are in `factcheck_notes.md`.
2. Edit `script.json` if you want to change anything.
3. Press Enter to continue.

If you edit narration later, re-running regenerates only the changed voiceover clips and re-renders only the scenes whose length changed, so picture and sound stay in sync. To swap one scene's visual from the command line, delete its file in `assets/`; the next run fetches the next-best match and re-renders that scene. The web interface does this with one click.

**Your own script**

To narrate something you wrote, put the narration in a text file and give it a title:

```bash
python pipeline.py --script-file speech.txt --title "The day the Moon saved Earth" --no-upload
```

A blank line, or a line starting with `Scene 3:`, starts a new scene; text without any breaks is split into scenes of about two sentences. Under a scene you can add `Visual: ocean waves` (or `Visual: nasa: Saturn rings`, `Visual: photo: old map`) to choose its visual search. Your words are never changed: Claude only chooses visuals for the other scenes and writes the description and tags, then the fact-checker reports issues for you to accept or ignore.

**Other options**

- `--privacy unlisted|public` sets the upload's privacy.
- `--synthetic` ticks YouTube's AI-disclosure box. Use it if you add realistic AI-generated visuals.
- `--project projects/<folder>` resumes a project.
- `CROSSFADE` in `.env` is the length of every transition between scenes in seconds (default 0.5). Set it to 0 for hard cuts everywhere.
- `SCENE_PAUSE` (also in Settings) is the quiet after each scene's narration before the next scene starts, in seconds (default 0.75, up to 3); the transition to the next scene starts there. `END_PAUSE` is the ending: how long the last picture stays after the narration (default 2.5 s, up to 10). The picture fades to black and the sound fades out over its last 2 seconds. With 0 the video stops after the usual pause, with no fade. A Short always ends with the usual pause. Changing either re-times the scenes at the next render. A scene can set its own pause instead: **Pause after** on its card in the Script tab (0 to 3 s; empty follows the setting), or `"pause": 1.5` in `script.json`, for a line that should land without a whole silent scene.
- `TRANSITION` (also in Settings) is the transition for scenes that don't choose their own: `fade` (a cross-fade, the default), `cut`, `fadeblack` (dip to black), `fadewhite`, `wipeleft`, `wiperight`, `slideleft`, `slideright`, `smoothleft`, `smoothright`, `circleopen`, `circleclose`, `zoomin`, `hblur`, `pixelize` or `radial`. Each scene can choose how it appears after the one before it (**Transition in** on its Visuals card, or `"transition": "fadeblack"` in `script.json`). An FFmpeg too old for an effect cross-fades instead and says so.
- **Transitions and motion by Claude:** when Claude writes a script (or helps with yours, or rewrites it), it also reads the whole narration and picks a transition for the scenes whose tempo, drama or twist calls for one (a dip to black for a big turn, a zoom for a reveal, a hard cut for a shock; most scenes keep the default), writes for every scene how its picture could move if you animate it, and adds a few short silent scenes (2 to 5 s) after big moments such as a reveal, a twist or the end of a chapter, each with search words for a calm visual that echoes the scene (at most one per eight narrated scenes, never after the last one). For a striking line that needs less than a silent scene, it gives the scene a longer **Pause after** (1 to 2.5 s; at most one in five narrated scenes, never where a silent scene follows or a pause of your own is set). That is one more Claude call, about a cent; switch it off in Settings (`CLAUDE_DIRECTION`). For a script written before, **Suggest transitions, motion and pauses** on the Script tab asks for it; narration clips and visuals move with their scenes, so nothing is narrated again. Either way a scene keeps a transition or motion it already has, a script that already has silent scenes gets no more, and any suggestion can be changed or deleted.
- `RENDER_JOBS` in `.env` sets how many scenes render at the same time (default: a quarter of the CPU cores, 1 to 4).
- A scene's number of visuals is **Automatic** unless it sets its own: it gets as many as fill it without playing a clip twice, up to 6, so clips never loop while another visual can be found. Each extra one is looked for as a clip long enough for the rest of the scene, and the visuals share the scene as described below. `SHOT_SECONDS` (also in Settings) is the longest one picture stays on screen: with 10, a 25-second scene of pictures shows three. With 0 (the default) a picture can fill a whole scene. The extra visuals come from the same search; on the Visuals tab you can change each one, and each card shows how long each visual is on screen (and warns when a clip would loop).
- A scene can also set its own number of visuals, 1 to 6 (**Visuals** on its card in the Visuals tab, or `"shots": 3` in `script.json`). It then shows that many one after another, whatever its length and `SHOT_SECONDS`. Either way, each visual gets an equal share of the scene, except that a clip shorter than its share plays once, in full, and leaves the rest to the others. Missing ones are fetched from the scene's search when visuals are fetched or the video renders; scenes set to AI-generated get only the ones you generate and pick.

## 4. Web interface

For reviewing and re-working videos, a local web interface is easier than editing JSON files:

```bash
.venv/bin/python webui.py
```

Then open http://localhost:8765. From WSL, use your Windows browser. The app listens on this computer. Stop it with Ctrl+C.

Start from a topic or paste a script, then follow the current stage on the project page. For a local export, open **Video** after rendering and download the MP4 and captions. Connect YouTube when you are ready to upload.

- **Videos:** start a video from a topic (**Start with a topic**), or paste your own narration (**Paste a script**) with the same scene and `Visual:` rules as `--script-file`; you choose whether Claude picks visuals and whether it is fact-checked. Each project card shows its current stage and links to the section where you can continue. Once videos are uploaded, a table shows each one's views, watch time, average view duration and likes (plus its Short's views), so you can see which topics work. Click **Refresh statistics** to update it.
- **Prepare the whole video:** the New video form (ticked by default, also for a pasted script) and **Prepare everything with Claude** on a script under review run every step up to the review in one job: the script, the fact-check with its corrections put into the narration (each shown on the Script tab with **Undo fix**; `AUTO_APPLY_FIXES`), on-screen text and charts, transitions, motion and silent scenes, a **visual plan** (per scene: stock clip or photo, archive, NASA, an AI image only where no real footage can exist, or the scene's chart; how many visuals; which stills are worth animating), music pauses (silence for a grave passage and the track's return), then every missing visual fetched with Claude choosing from the previews, and the key stills animated. It spends on fal.ai at most `AUTO_AI_IMAGES` images (default 4) and `AUTO_AI_CLIPS` animated clips (default 2) per video, both in Settings; the estimate names them. Nothing is narrated: you review and change anything, then **Approve and build preview**. On a video that already has visuals, only the missing ones are planned and fetched.
- **Script:** use the scene outline or **Jump to scene** to find narration and its voice status. Open **Scene actions** to move, split at the cursor, join, add a pause, or delete. Narration clips and visuals follow a reordered scene. Use **Video details** for the title, description and tags, and **Visual search and on-screen text** for scene-specific search terms and cues. Fact-check findings link to the relevant scene and offer an editable fix.
- **Silent scenes:** ⏸ on a scene adds a silent scene after it: no narration, just its visual and the music for a few seconds (3 by default, 1 to 15), so viewers can take in what was just said before the next scene. It gets a visual, extra shots, a transition, a music cue and on-screen text like any other scene; the music is not ducked under it, captions skip it, and Claude's prompts (fact-check, translation, image prompts) are told it is a pause, so nothing is narrated or translated into it. In `script.json` it is a scene with empty `narration` and `"seconds": 3`.
- **On-screen text and charts:** each scene can show a short callout (its key fact, such as "4 cm a year") that pops up at a chosen word, burned into that scene only. **Suggest on-screen text and charts** on the Script tab lets Claude pick them and propose bar charts where the narration compares amounts; you can edit both, and **Use chart as visual** turns a chart into the scene's picture. `CALLOUTS` (Settings) switches the callouts off.
- **Visuals:** see shot coverage and filter scenes by missing, fallback or selected visuals. Click a shot thumbnail to see its preview, source, licence and actions. **Choose visual** or **Replace visual** opens search, **Upload file** adds your media, and **Trim clip** selects a portion of a video. **Next result** swaps the main visual, and **Use as thumbnail** chooses the thumbnail background. Claude can rank results in the picker or during automatic searches using `AUTO_PICK`. Open **Scene settings** to edit the search, shot count, transition, music cue or chart.
- **A scene's visuals on its card:** each Visuals card shows one visual large. When the scene shows more than one, a strip under it has a thumbnail for each (numbered, marked "loops" if a clip would loop, an empty slot as +); click one to show it large. The buttons below act on the selected one: **Choose…** (another search result or AI visual for that place), **Upload my own**, and **Animate…** for a picture; for the main visual also **Next result** and **Use for thumbnail**. It also shows that visual's credit, licence and how long it is on screen.
- **Using part of a clip:** **Trim…** on a selected clip opens it with a start and an end time (either can stay empty: the clip's own start or end). **Set to now** takes the player's position and **Play this part** plays just what will be used. The scene then uses only that part, and Automatic counts the clip as that long, so a short part can bring in another visual. The part is cut once into `assets/trims/` when the video renders; **Use the whole clip** undoes it. Stored in `assets.json` as the clip's `start` and `end`; a new trim marks the video out of date.
- **Video:** watch the latest render with its thumbnail, download the MP4 and captions, and review credits for selected visuals. Adjust music, sound, chapters and thumbnail text, then upload to YouTube with privacy and schedule options. Chapters are suggested by Claude when the video renders (`AUTO_CHAPTERS`) and added to the description as timestamps, as long as they meet YouTube's rules (at least 3, the first at 0:00, each at least 10 seconds).
- **Other languages (Video tab):** with caption languages chosen in Settings (`CAPTION_LANGUAGES`), uploads get translated captions, titles and descriptions, so viewers can watch with subtitles and find the video in their language; already-uploaded videos can get them with one click. **Make this version** creates a dubbed copy in another language: same visuals and music, a translated script to review, then its own voiceover (ElevenLabs characters, as for any video) and upload in that language.
- **Short:** make a vertical YouTube Short from a run of scenes (by default the opening scenes, up to about a minute), with large captions and the title at the top, then upload it. It reuses the narration and visuals, so it costs nothing extra; its description links to the full video if that is uploaded first.
- **Editor:** a layered timeline for a video, with characters, titles, keyframes, sound and captions, an export in either layout, a shared library, generation in a style and publishing a specific export. See "The Editor" below.
- **Topic queue:** reorder `topics.txt`, start a video from any topic, and send failed topics back to the queue. **Suggest topics** asks Claude for new ideas based on what the channel covers, how its uploaded videos performed and what is already queued.
- **Where viewers leave:** after **Refresh statistics**, an uploaded video's Script tab shows, for every scene, the share of viewers still watching at its start and end (YouTube's audience retention), and lists the three scenes that lose the most viewers.
- **Channels (Settings):** each video belongs to a channel: what it is about, its writing voice, accuracy rules and preferred sources, tips for visuals, YouTube category, narration language, its own ElevenLabs voice and music, and a default length. The script writer, fact-checker and visual planner follow it, so the same tool can make history, nature or finance videos, or serve several YouTube channels. The built-in "Science & space" channel is used until you add others; channels are saved in `channels.json`. On the command line, pick one with `--channel <id>`.
- **Settings:** default music (one track, or a different track per video), the music library (listen to tracks, add new ones), music level, ducking, voice tone and ElevenLabs voice settings, with a 45-second preview mixed from a real video. It also shows how many ElevenLabs characters you have left this month. Settings are saved to `.env`, so the command line uses them too.

Script generation uses Claude API credits. Every paid job shows an estimate first, and the project page shows what the video has cost so far (see "What a video has cost" below). Before voicing, review the ElevenLabs character count and remaining allowance when available. Jobs run one at a time and write to the project's `activity.log`. The project page surfaces the latest failed web job with a link to its activity. The web interface and the command line work on the same project folders, so you can mix them.

### The Editor

The **Editor** tab turns a prepared video, or a blank canvas, into a layered edit. It is specified in [docs/EDITOR_PRD.md](docs/EDITOR_PRD.md); the short version:

- **Start:** **Use prepared scenes** brings the video's narration, visuals and captions onto the timeline in 16:9 or 9:16; **Start blank** opens an empty canvas (**New animation** on the Videos page makes a video that has no script at all). An edit is saved as it changes, with its last revisions kept (**Revisions…** restores one).
- **Timeline and canvas:** tracks for the background, characters, titles, narration, music and sound effects. Drag, trim, split and delete clips; clips that overlap in time stack in lanes, front to back from the top, each with a strip in its own colour and a thumbnail; drag layers on the canvas, where each shows its name in that colour on hover and a click on the selected layer reaches the one beneath it, and the Inspector's **Layer order** brings it forward or sends it back among the layers at the playhead, or dims the others while you work on it; set keyframes for position, scale, rotation and opacity, or apply a preset such as Slide in or Bounce. Between two keyframes, **Easing** in the Inspector sets how the layer moves: Ease in, Ease out, Ease in and out, Overshoot (past the mark and back) or Hold (a jump at the next key). Captions linked to their narration move with it. **Play** paints the frame and plays the sound in the browser. Each sound track's head has **M** (mute) and **S** (solo: hear only that track; press it again to hear every track). **Flip horizontal** in a picture's Effects mirrors it, a character's parts and poses with it, so one drawing faces either way. The music dips while the narration speaks, by 6 dB unless **Duck under narration** in a music clip's Inspector says otherwise (0 turns it off), in the preview and the export alike.
- **Media:** the bin holds the video's own media, the newest first (**Import media** adds pictures, clips and sounds, one file onto the timeline at the playhead or several at once into the bin only; a sound's **♪** puts it on Music, **+** on Sound effects, and the Inspector's **Track** moves any sound between Narration, Sound effects and Music), the shared **Library** and **Generate with AI**: a still, a short clip or an animated picture in the Cartoon, Anime, Realistic or the video's Custom style, estimated first, kept as takes to tick and insert. It needs `FAL_KEY` and AI visuals switched on; the dialog says so when they are missing.
- **Characters:** **Assemble character** turns two or more imported pictures into one character made of parts (the transparent pictures that share one size, the layers of one drawing, tick themselves). In the Inspector each part has a width, a centre, a pivot and a part it follows; **Poses** turns and moves parts about their pivots and saves the result by name. Set a pose at two points of the clip and the character moves from one to the other (**Pose easing** sets how). Give a part pictures for a small, an open and a round mouth and, in **Speech**, let the character speak: the mouth follows the word timings of the narration playing (narration the pipeline made has them). A rig saves to the library with its parts, poses and mouth shapes. A picture that still has its background becomes a cut-out with **Remove background…** in the Inspector (fal.ai's matting model, `AI_REMOVE_BG_MODEL`, about a cent a picture, the price shown first); **Touch up…** opens a small brush to erase or paint over a spot. Both add a new picture in the clip's place and keep the original. A picture with several characters on it (a character sheet or pack found online) can be cut up: ✂ on it in Project media, or **Cut out characters…** in the Inspector, boxes each figure it finds on a transparent or plain background; drag on the picture to add a box, × removes one, and **Lay a grid** splits a busy sheet into rows and columns. **Add N pictures** puts each box in Project media as a picture of its own, named after the sheet and numbered, with its credit. **Background around each character** sets what happens around each figure: **Keep it**; **Clear the plain colour** (free: the colour around each figure is cleared while spots of it inside the figure, such as the whites of the eyes, stay); or **Remove with AI**, for characters on a busy background, which sends each box to fal.ai's matting model (`AI_REMOVE_BG_MODEL`, one request per box at `AI_REMOVE_BG_COST`, the total shown on the button before anything is sent). If a box fails, the pictures already paid for are kept, and trying again sends only the rest. Cheaper for a crowded sheet: **Find with AI** cuts the whole sheet out of its background in one request (a cent), after which the characters are found on the transparent sheet and cut out for free.
- **Flip-books:** **Make a flip-book** in the bin turns pictures ticked in order (the frames of a walk, a blink or a flame, cut from a sheet or drawn one by one) into one picture that shows them in turn, 8 a second by default; it lands at the playhead as a character and plays from the clip's start, the same in the preview and the export. The Inspector's **Flip-book** section says which picture is at the playhead and sets the rate. A flip-book is one picture to Assemble character and the library: it cannot be a part or be saved as a character yet (save its pictures instead), and the picture tools (Remove background, Touch up, Cut out characters, Animate with AI) work on its pictures, not on it.
- **Narration:** **Narrate with AI** in the bin reads text you type with ElevenLabs (the channel's voice, or `ELEVENLABS_VOICE_ID`), after showing its length in characters and its price when `ELEVENLABS_COST_PER_1K` is set (up to 2,500 characters a narration). The sound lands on Narration at the playhead with its word timings, so a character can speak with it in **Speech** and captions can be linked to it; the Inspector shows what it says. A sound imported from elsewhere has no word timings until **Find the word timings…** in its Inspector (on a Narration clip) sends it to ElevenLabs speech-to-text (`ELEVENLABS_STT_MODEL`, scribe_v1; the price shown first when `ELEVENLABS_STT_COST_PER_HOUR` is set): the timings move a speaking character's mouth, and, ticked, the words become captions under the clip, linked to it; the Inspector shows what was heard.
- **Templates:** **Save as template…** in the bar puts the whole edit (its clips and the media they use) into the library. A new video starts from it with **New animation** → **Template** on the Videos page, or **Start over…** → **From a template** in the editor; the new video gets its own copies, on the template's canvas.
- **Export:** renders a 1080p MP4 in either layout, of the whole timeline or one clip's range, with captions burned in or beside it as an SRT. Each export is kept under `editor/exports/`, listed on the Video tab and in the Export dialog (**Open** brings a finished one back, with Publish, Download and Save), and can be saved to the library as a reusable clip with its credits.
- **Publish to YouTube:** uploads a finished export through the saved sign-in, with the channel, title, description, visibility (private unless you choose otherwise; Public and Scheduled ask for a confirmation) and the synthetic-content disclosure, locked on when the export uses AI media. The result is recorded beside the export; if YouTube's answer never comes, the Publish screen asks you to check YouTube Studio and settle it.
- **Post to Instagram:** posts a finished export as a Reel through Meta's API (set-up above). The screen shows the account the token belongs to and its posting quota, the caption (the post text, editable, 2,200 characters), whether the Reel also shows in the Feed, and the AI label, locked on when the export uses AI media; it says beforehand what Meta would refuse (under 3 seconds, over 15 minutes, over 300 MB). A 9:16 export fills the screen; a 16:9 one is shown with bars. The post is recorded beside the export; if Instagram's answer never comes, the screen asks you to look in the Instagram app and settle it. Posting is free; Meta allows 100 API posts per account in 24 hours.
- **Settings:** the Settings page's **Editor** section holds the library folder, the preview copies' height, the revisions kept, the export chunk length, how far the music ducks in a new edit and the three style texts; `.env.example` documents the same names.

## 5. Automate

Put topics in `topics.txt`, one per line. Each run takes the top topic, builds and uploads it, then moves it to `topics_done.txt`. The `--yes` flag skips the review pause and auto-applies the fact-checker's fixes.

**Linux/macOS (cron):** this example runs Monday, Wednesday and Friday at 09:00. The PATH line matters: cron's default PATH skips `/usr/local/bin`, where a manually installed FFmpeg usually lives.
```
PATH=/usr/local/bin:/usr/bin:/bin
0 9 * * 1,3,5 cd /path/to/MyVideoGen && .venv/bin/python pipeline.py --topics-file topics.txt --yes >> pipeline.log 2>&1
```

**Windows:** use Task Scheduler to run the same command. Inside WSL, cron only fires while the distro is running and the `cron` service has been started.

A run that fails keeps its topic at the top of the queue and resumes next time. After `MAX_ATTEMPTS` failed runs (default 3) the topic is moved to `topics_failed.txt` with the error, so one bad topic cannot block the queue. Unattended runs also check the YouTube login before generating anything; if it has expired, the run stops with a message instead of spending money on narration.

In unattended mode, videos still upload as **private**. Watch each one in YouTube Studio before making it public. Use the review to check the narration, visual fit, rights and credits before publication.

## 6. Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

The tests replace Claude, ElevenLabs, the stock searches and YouTube with fakes and work in a temporary folder, so they cost nothing and never touch your `.env`, `topics.txt` or `projects/`. Rendering and sound tests use your real FFmpeg and are skipped if it is not installed. A full run takes a few minutes. The Editor's browser module has its own test on a stand-in DOM: `node --test webui/tests/editor.test.mjs` (Node 20 or later).

The code: `pipeline.py` is the command line and `webui.py` (with `webui/`) the web interface. The steps live in `videogen/`: `writer.py` (the script), `voice.py`, `visuals.py`, `render.py`, `youtube.py` and `instagram.py` (Reels from the Editor), on top of `config.py` (settings), `common.py`, `costs.py` (what each video has cost), `claude.py` and `channels.py`. Old names still work as `pipeline.<name>`, which reads and sets them on the module that defines them, so a test can replace a step there.

## Things to know

- **API audit.** Until 2 November 2026, Google locked videos uploaded through an *unverified* API project (one created after 28 July 2020 that had not passed the YouTube API compliance audit) to private. YouTube's API revision history records that this restriction was lifted on that date, and that an upload without a privacy setting now defaults to public; MyVideoGen always sets one, private unless you choose otherwise. The compliance audit still matters for a higher quota. Watch each upload in YouTube Studio before making it public.
- **Login expiry.** If your OAuth app stays in "Testing" mode, the login expires about every 7 days. Set the consent screen's publishing status to "In production" to avoid this. For personal use you can click through the "unverified app" warning. When the saved login has expired, run `python pipeline.py --login` to sign in again. Unattended runs and the web interface stop with that instruction instead of spending money on narration.
- **Upload quota.** The default daily quota is enough for a few uploads per day. Each upload, caption and thumbnail uses some of it.
- **Custom thumbnails** require a verified channel (youtube.com/verify).
- **Instagram.** A long-lived token lasts 60 days; the Settings page's **Check the account** says when it has expired. Meta processes a Reel after the upload, which can take a few minutes; the Publish screen waits and shows the stage. A caption carries at most 30 hashtags. Meta documents the resumable upload for Facebook Login for Business; if it refuses one for your login, set the Instagram upload to "through a public link" in Settings.
- **Image rights.** NASA imagery is generally free to use, but some images in the library belong to partners such as ESA or universities. Check the credit, and never imply NASA endorses your channel. Pexels and Pixabay footage is free to use under their content licences. Credits for all sources are added to the video description automatically. Standard Pixabay keys serve photos at most 1280 px wide, so Pixabay stills are upscaled to 1080p; Pexels photos, when available, come at full size.
- **Costs.** Pexels, Pixabay and NASA are free. The script costs a few cents; the fact-check costs a few cents more plus about one cent per web search. ElevenLabs is the main cost: a 6-minute video is roughly 5,000–6,000 characters, and `review.md` shows the exact count before you commit.
- **What a video has cost.** Every paid call is recorded in the project's `costs.json` as it happens: Claude calls with their tokens, priced at Anthropic's list prices (with web searches at $10 per 1,000); fal.ai generations at your prices in Settings; narration in ElevenLabs characters. The project page shows the total with a row per kind of call, each video card shows its total, the Videos page shows all videos together, every job's log ends with what it spent, and the command line says what the video has cost so far after each run. Set `ELEVENLABS_COST_PER_1K` (Settings, Voice generation) to what 1,000 characters cost on your plan to include narration in the totals and estimates. The estimates shown before a job use the average of your recent Claude calls of that kind once there are some, so they get closer to your real costs as you go. Topic ideas, which belong to no video, are recorded in `costs.json` in the projects folder. Amounts are list prices; your invoice can differ with discounts or taxes.
- **Transient errors.** Calls to ElevenLabs, Pexels, Pixabay and NASA retry automatically on rate limits and server errors before the run gives up.
- **Music.** Set `MUSIC_PATH` to an audio file and it loops under every video's narration. Set it to a folder of tracks (for example `music`) and each new video gets the track used least so far, then keeps it, so videos don't all sound the same. In the web interface any video can pick its own track or none, and any scene can change the music from that scene on (**Music from here** on its Visuals card, or `"music": "tension.mp3"` / `"music": "none"` in `script.json`): the new track, or silence, plays over the following scenes until another scene changes it, with a 2-second cross-fade centred on the change. **The video's track again** (`"music": "music"`) brings the video's own track back after silence. Each track is levelled on its own, and a Short hears the music playing where it starts. The pipeline measures the track's loudness, so `MUSIC_VOLUME` means the same thing with any track: 0.10 puts the music 20 dB below the voice, 0.05 puts it 26 dB below. With `MUSIC_DUCKING` on (the default), the music also dips about 6 dB while the narrator speaks and comes back up in pauses. A wrong path stops the run at startup rather than silently leaving the music out. Use only tracks you have the rights to, such as the YouTube Audio Library.
- **Voice sound.** `VOICE_TONE` shapes the narration in the final mix: `soft` (the default) tames harsh "s" sounds and the 3 kHz edge and adds a little body, `warm` does more of the same, and `natural` leaves the ElevenLabs audio untouched. The ElevenLabs settings `VOICE_STABILITY`, `VOICE_SIMILARITY`, `VOICE_STYLE`, `VOICE_SPEAKER_BOOST` and `VOICE_SPEED` change how new narration is generated; existing clips keep their sound until they are re-voiced.
- **Re-rendering is quick.** Scenes render several at a time. Each scene is rendered with keyframes where its transitions start and end, so joining copies the scenes as they are and encodes only the half-second transitions. Changing one scene re-renders that scene and its two transitions, and the join takes seconds; choosing another effect of the same length re-makes just that transition. Music and voice-tone changes apply when the final video is mixed, so they don't re-render anything. After updating MyVideoGen, the first render of an existing video renders every scene once.
- **Statistics.** Views and likes come from the YouTube Data API. Watch time and average view duration come from the YouTube Analytics API, which needs that API enabled in your Google Cloud project, and lag a day or two. If you signed in before statistics existed, run `python pipeline.py --login` once more to grant the extra read permission.

## Ideas for later

- Add NASA/ESA video clips, and maps for history and geography topics.
- Have Claude write the pinned comment and community posts.
- Storyblocks (paid stock library) once there is an API contract; Coverr is left out because its terms exclude commercial use.


```bash
cd ~/projects/crysto/MyVideoGen
cp .env.example .env        # then fill in your API keys
.venv/bin/python pipeline.py "Why is Mars red?" --no-upload

```


