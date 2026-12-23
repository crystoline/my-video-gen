// The Assistant's dock (docs/ASSISTANT_PRD.md): a chat beside every page that answers about the creator's videos
// and works with the app's own functions. It lives outside #app, so the router never replaces it. app.js mounts it
// once when /api/status says the Assistant is on, with a small ctx:
//   dock (the <aside>), button (the top-bar button), body (document.body), api, h, toast,
//   store ({get(key), set(key, value)}, localStorage in the browser), where() (what the creator is looking at:
//   {slug, route, page, tab, where, scene, clip, frame, dirty, editor_dirty}), navigate(route), reload(what, slug)
//   (a change was made to that video: what is "script", "editor" or "project"; "job": a job of that video started,
//   for its page to follow), chips() (whether the quick-action chips are on), readFile(file) (a file's base64; a
//   FileReader unless a test says otherwise), pollMs (1000 unless a test says otherwise), liveMs and revealMs (while an
//   answer streams: the poll, 250, and the pace of its word-by-word reveal, 40; a revealMs of 0 shows it at once).
// A picture dropped or pasted into the dock (or chosen with 📎) goes with the next message; Notes shows what the
// Assistant keeps in mind for this video (or, in a general thread, for all of them) and lets the creator edit it.
// Paid work and publishing wait on a card in the thread (the estimate, and for publishing the channel, privacy and
// disclosure) until the creator clicks Confirm or Not now; a search's candidates show as a picker.
// An answer that streams (ASSISTANT_STREAM) shows word by word as Claude writes it, in a bubble under the thread that
// the thread's own answer replaces when the turn ends.
// The thread shown follows the page (a video's thread on its pages, the general thread elsewhere) unless it is
// pinned, a turn is running in it, or the dock itself opened the page.
const KEY = "mvg-assistant";
const MIN_W = 320, MAX_W = 760;
const clampW = w => Math.min(MAX_W, Math.max(MIN_W, Math.round(Number(w) || 400)));
const STOPPED = {
  refusal: n => `The Assistant declined: ${n || "no reason given"}.`,
  max_tokens: () => "The answer was cut off (it reached its length limit).",
  max_steps: () => "This turn reached its limit of tool calls; ask to go on.",
  stopped: () => "Stopped.",
  waiting: () => "Waiting for your decision on the card above.",
  failed: n => `This turn failed: ${n || "unknown error"}`,
  interrupted: () => "This turn was interrupted (the web interface restarted).",
};

const PICTURE_TYPES = ["image/png", "image/jpeg", "image/webp"];
const TEXT_TYPES = [".md", ".markdown", ".txt", ".json", ".csv", ".tsv"];   // (files whose text Claude reads: FR-A53)
const isTextFile = f => TEXT_TYPES.some(x => String((f && f.name) || "").toLowerCase().endsWith(x));
const LONG_MESSAGE = 1500;   // characters of a message the dock shows before "Show all"
const MAX_FILES = 4, MAX_BYTES = 10 * 1024 * 1024;
const CHIPS = {   // the quick questions of each page (FR-A36)
  videos: ["What should I make next?", "Which videos need attention?"],
  project: ["Review this video", "What is left before upload?", "Fix the health findings"],
  editor: ["Describe this edit", "What is at the playhead?"],
};
const clockText = frames => { const s = Math.floor((Number(frames) || 0) / 30); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };

// How far a streamed answer is shown after one tick of its reveal: the next few words, enough to catch up with the
// text received within `ticks` ticks (the reveal's ticks in one poll), and at least one word.
export function revealTo(text, shown, ticks) {
  text = String(text || "");
  const rest = text.slice(shown);
  const step = Math.max(1, Math.ceil((rest.match(/\S+/g) || []).length / Math.max(1, ticks)));
  const re = /\s*\S+/g;
  let n = 0, end = shown;
  while (n < step && re.exec(rest)) { n += 1; end = shown + re.lastIndex; }
  return n < step ? text.length : end;
}

// The streamed text as it is shown: a link, a bold or a code mark not yet closed is held back (the link as its words),
// so no stray ** or half link shows while the answer is written.
export function settled(text) {
  let out = String(text || "").replace(/\[([^\]]*)(\]\([^)\s]*)?$/, "$1");
  if ((out.match(/\*\*/g) || []).length % 2) { const k = out.lastIndexOf("**"); out = out.slice(0, k) + out.slice(k + 2); }
  if ((out.replace(/\*\*/g, "").match(/`/g) || []).length % 2) { const k = out.lastIndexOf("`"); out = out.slice(0, k) + out.slice(k + 1); }
  return out;
}

export function usdText(usd) {
  if (!usd) return "$0.00";
  return usd < 0.005 ? "under $0.01" : `$${usd.toFixed(2)}`;
}

// ---------------------------------------------------------------- a safe Markdown subset
// Paragraphs, bullet and numbered lists, headings shown as bold lines, **bold**, `code`, and links: to the app's
// pages (#/...) and to http(s) pages in a new tab. A link to #fix is a fix chip: a button whose label the dock sends
// as the creator's message; `fixState(label)` gives what became of it ({state, note}), shown on the chip.
// Everything else is text: nothing is ever parsed as HTML.
export function markdown(h, text, fixState = null) {
  const inline = (h, t) => inlineParts(h, t, fixState);
  const out = [];
  let para = [], list = null;
  const flush = () => { if (para.length) { out.push(h("p", {}, inline(h, para.join(" ")))); para = []; } };
  for (const line of String(text || "").replace(/\r/g, "").split("\n")) {
    const bullet = /^\s*[-*•]\s+(.*)$/.exec(line), num = /^\s*\d+[.)]\s+(.*)$/.exec(line), head = /^\s*#{1,4}\s+(.*)$/.exec(line);
    if (bullet || num) {
      flush();
      const tag = bullet ? "ul" : "ol";
      if (!list || list.tag !== tag) { list = { tag, el: h(tag, {}) }; out.push(list.el); }
      list.el.append(h("li", {}, inline(h, (bullet || num)[1])));
    } else if (!line.trim()) { flush(); list = null; }
    else if (head) { flush(); list = null; out.push(h("p", { class: "as-heading" }, h("strong", {}, inline(h, head[1])))); }
    else if (/^\s*```/.test(line)) { /* code fences are shown as their lines */ }
    else { list = null; para.push(line.trim()); }
  }
  flush();
  return out;
}
// How a suggestion is told apart (as the server's suggestion_key): its words in lower case, without a full stop.
export function fixKey(label) {
  return String(label || "").toLowerCase().split(/\s+/).filter(Boolean).join(" ").replace(/[ .!?:;]+$/, "");
}
const FIX_WORDS = { asked: "Asked", done: "Done", answered: "Answered", failed: "Failed", declined: "Not now", skipped: "Skipped" };
function fixTitle(s) {
  return `${FIX_WORDS[s.state] || "Open"}${s.note ? `: ${s.note}` : ""}${s.by === "assistant" ? " (marked by the Assistant)" : ""}`;
}
function inlineParts(h, text, fixState) {
  const parts = [];
  const re = /\*\*([^*]+)\*\*|`([^`]+)`|\[([^\]]+)\]\(([^)\s]+)\)/g;
  let last = 0, m;
  while ((m = re.exec(text))) {
    if (m.index > last) parts.push(text.slice(last, m.index));
    if (m[1] != null) parts.push(h("strong", {}, m[1]));
    else if (m[2] != null) parts.push(h("code", {}, m[2]));
    else if (/^#\//.test(m[4])) parts.push(h("a", { href: m[4], "data-route": m[4] }, m[3]));
    else if (m[4] === "#fix") {
      const s = fixState ? fixState(m[3]) : null, shown = s && s.state !== "open";
      parts.push(h("button", { type: "button", class: "as-chip as-fix" + (shown ? ` as-fix-${s.state}` : ""), "data-fix": m[3],
        title: shown ? fixTitle(s) : null }, m[3]));
    }
    else if (/^https?:\/\//i.test(m[4])) parts.push(h("a", { href: m[4], target: "_blank", rel: "noopener noreferrer" }, m[3]));
    else parts.push(`${m[3]} (${m[4]})`);
    last = re.lastIndex;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

// ---------------------------------------------------------------- the dock
export function mountAssistant(ctx) {
  const { api, h } = ctx;
  const pollMs = ctx.pollMs || 1000;
  const liveMs = ctx.liveMs || Math.min(pollMs, 250);   // the poll while an answer streams
  const revealMs = ctx.revealMs ?? 40;   // the reveal's tick (0: the streamed text at once)
  const saved = (ctx.store && ctx.store.get(KEY)) || {};
  const st = {
    open: !!saved.open, width: clampW(saved.width), active: saved.active || {}, pinned: null,
    scope: undefined, threads: [], tid: null, view: null, watch: null, timer: null, unread: 0, hold: false, gone: false,
    working: "", files: [], notes: null, live: null, revealTimer: null, liveIn: false, sending: false,
    ticked: new Set(), todoOpen: false, todoTid: null, fixes: new Map(),
  };
  const q = scope => (scope ? `?project=${encodeURIComponent(scope)}` : "");
  const key = scope => scope || "";
  const save = () => ctx.store && ctx.store.set(KEY, { open: st.open, width: st.width, active: st.active });

  // ----- the parts of the dock
  const threadSelect = h("select", { class: "as-threads", "aria-label": "Thread", onchange: e => {
    if (e.target.value === "") newThread(); else openThread(st.scope, e.target.value);
  } });
  const pinButton = h("button", { type: "button", class: "as-iconbtn", "aria-pressed": "false",
    title: "Keep this thread while you move between pages", onclick: () => setPin(!st.pinned) }, "Pin");
  const renameButton = h("button", { type: "button", class: "as-iconbtn", title: "Rename this thread", onclick: () => renameThread() }, "Rename");
  const deleteButton = h("button", { type: "button", class: "as-iconbtn danger", title: "Delete this thread", onclick: () => deleteThread() }, "Delete");
  const notesButton = h("button", { type: "button", class: "as-iconbtn", "aria-pressed": "false",
    title: "What the Assistant keeps in mind (ask it to “remember …”)", onclick: () => toggleNotes() }, "Notes");
  const newButton = h("button", { type: "button", class: "as-iconbtn", title: "New thread", onclick: () => newThread() }, "New");
  const pinned = h("span", { class: "as-pinned", hidden: true }, "Pinned");
  const options = h("details", { class: "as-options", onfocusout: e => {
    if (!e.currentTarget.contains(e.relatedTarget)) e.currentTarget.open = false;
  } }, h("summary", {}, "Thread options"),
    h("div", { class: "as-option-list" }, renameButton, notesButton, pinButton, deleteButton));
  const head = h("header", { class: "as-head" },
    h("div", { class: "as-titlebar" }, h("h2", {}, "Assistant"), pinned,
      h("button", { type: "button", class: "as-iconbtn as-close", "aria-label": "Close the Assistant", title: "Close (Esc)", onclick: () => toggle(false) }, "×")),
    h("div", { class: "as-threadbar" }, threadSelect, newButton, options));
  const contextPage = h("div", { class: "as-context-page" });
  const contextTarget = h("div", { class: "as-context-target", hidden: true });
  const contextScope = h("div", { class: "as-context-scope", hidden: true });
  const contextChip = h("div", { class: "as-context", "aria-label": "Current context" }, contextPage, contextTarget, contextScope);
  const messages = h("div", { class: "as-messages", role: "log", "aria-live": "polite", "aria-label": "Messages" });
  const jumpButton = h("button", { type: "button", class: "as-jump", hidden: true, onclick: () => {
    messages.scrollTo?.(0, messages.scrollHeight);
    updateJump();
  } }, "↓ Jump to latest");
  const transcript = h("div", { class: "as-transcript" }, messages, jumpButton);
  messages.addEventListener("scroll", updateJump);
  const workingText = h("span", { class: "as-working-text" });
  const working = h("div", { class: "as-working", hidden: true }, h("span", { class: "spinner" }), workingText,
    h("button", { type: "button", class: "as-stop", onclick: () => stopTurn() }, "Stop"));
  const liveEl = h("div", { class: "as-msg as-answer as-live" });   // the answer as it streams in
  liveEl.addEventListener("click", e => {
    const route = e.target && e.target.getAttribute && e.target.getAttribute("data-route");
    if (route) { e.preventDefault(); go(route); }
  });
  const input = h("textarea", { rows: 2, "aria-label": "Message to the Assistant", placeholder: "Ask about this video…" });
  const sendButton = h("button", { type: "submit", class: "primary" }, "Send");
  const fileInput = h("input", { type: "file", accept: PICTURE_TYPES.concat(TEXT_TYPES).join(","), multiple: true, hidden: true,
    onchange: e => { addFiles(e.target.files); e.target.value = ""; } });
  const attachButton = h("button", { type: "button", class: "as-attach", "aria-label": "Attach a picture or a file",
    title: "Attach a picture, or a .md, .txt, .json or .csv file (or drop or paste one into the dock)", onclick: () => fileInput.click() }, "📎");
  const form = h("form", { class: "as-form", onsubmit: e => { e.preventDefault(); send(); } }, attachButton, input, sendButton, fileInput);
  const notesPanel = h("div", { class: "as-notes", hidden: true });
  const chipRow = h("div", { class: "as-chips", hidden: true, "aria-label": "Quick questions" });
  const attachRow = h("div", { class: "as-attachments", hidden: true, "aria-label": "Pictures and files to send" });
  const todoSummary = h("summary", {});
  const todoList = h("ul", { class: "as-todo-list", "aria-label": "Suggested fixes" });
  const todoAll = h("input", { type: "checkbox", "aria-label": "Tick every suggestion that is not done", onchange: e => tickAll(e.target.checked) });
  const todoAllLabel = h("label", { class: "as-todo-all", title: "Tick every suggestion that is not done or set aside" }, todoAll, "All");
  const todoCheck = h("button", { type: "button", class: "small as-todo-check",
    title: "Ask the Assistant to look at the video as it is now and tick off what is already done (a message like any other)",
    onclick: () => send(CHECK_DONE) }, "Check what is done");
  const todoDone = h("button", { type: "button", class: "small as-todo-mark-done", title: "Tick the ticked ones off: they are done",
    onclick: () => markTicked("done") }, "Mark done");
  const todoSkip = h("button", { type: "button", class: "small as-todo-mark-skip", title: "Set the ticked ones aside",
    onclick: () => markTicked("skipped") }, "Skip");
  const todoAsk = h("button", { type: "button", class: "small as-todo-ask", onclick: () => askTicked() }, "Ask for the ticked");
  const todoPick = h("div", { class: "as-todo-pick" }, todoAllLabel, todoCheck);   // (shown while something is left to do)
  const todo = h("details", { class: "as-todo", hidden: true, ontoggle: () => { st.todoOpen = !!todo.open; } },
    todoSummary, todoList, h("div", { class: "as-todo-actions" }, todoPick, h("div", { class: "as-todo-ticked" }, todoDone, todoSkip, todoAsk)));
  const resize = h("div", { class: "as-resize", title: "Drag to resize", "aria-hidden": "true" });
  ctx.dock.replaceChildren(resize, head, contextChip, notesPanel, transcript, working,
    h("div", { class: "as-composer" }, todo, chipRow, attachRow, form));
  const hasFiles = e => !!(e.dataTransfer && Array.from(e.dataTransfer.types || []).includes("Files"));
  ctx.dock.addEventListener("dragover", e => { if (hasFiles(e)) { e.preventDefault(); ctx.dock.classList.add("as-drop"); } });
  ctx.dock.addEventListener("dragleave", e => { if (e.target === ctx.dock) ctx.dock.classList.remove("as-drop"); });
  ctx.dock.addEventListener("drop", e => {
    ctx.dock.classList.remove("as-drop");
    if (!hasFiles(e)) return;
    e.preventDefault();
    addFiles(e.dataTransfer.files);
  });
  input.addEventListener("paste", e => {
    const files = e.clipboardData && e.clipboardData.files;
    if (files && files.length) { e.preventDefault(); addFiles(files); }
  });
  ctx.dock.addEventListener("focusin", () => showContext());   // (the Editor's selection and playhead move meanwhile)
  ctx.dock.addEventListener("pointerenter", () => showContext());
  input.addEventListener("input", syncComposer);
  input.addEventListener("keydown", e => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
  });
  const onKey = e => {
    if (e.key !== "Escape" || !st.open) return;
    e.preventDefault();
    e.stopPropagation();
    if (options.open) { options.open = false; options.querySelector("summary").focus(); }
    else toggle(false);
  };
  ctx.dock.addEventListener("keydown", onKey);
  const badge = ctx.button.querySelector(".badge") || h("span", { class: "badge", hidden: true });
  if (!badge.parent && !badge.parentNode) ctx.button.append(badge);
  const onButton = () => toggle(!st.open);
  ctx.button.addEventListener("click", onButton);
  ctx.button.hidden = false;
  resize.addEventListener("mousedown", e => {
    e.preventDefault();
    const move = ev => { st.width = clampW(window.innerWidth - ev.clientX); layout(); };
    const up = () => { removeEventListener("mousemove", move); removeEventListener("mouseup", up); save(); };
    addEventListener("mousemove", move);
    addEventListener("mouseup", up);
  });

  function layout() {
    ctx.dock.hidden = !st.open;
    ctx.button.setAttribute("aria-expanded", String(st.open));
    ctx.body.classList.toggle("assistant-open", st.open);
    if (ctx.body.style && ctx.body.style.setProperty) ctx.body.style.setProperty("--dock-w", `${st.width}px`);
    badge.hidden = !st.unread;
    badge.textContent = st.unread ? String(st.unread) : "";
  }
  let opener = null;
  function toggle(open, source = ctx.button) {
    st.open = open;
    if (open) { st.unread = 0; opener = source; }
    layout();
    if (open) {
      showContext();
      input.focus({ preventScroll: true });
    } else {
      options.open = false;
      (opener?.isConnected === false ? ctx.button : opener || ctx.button).focus({ preventScroll: true });
    }
    save();
  }
  function setPin(on) {
    st.pinned = on ? { scope: st.scope, tid: st.tid } : null;
    pinButton.setAttribute("aria-pressed", String(!!on));
    pinButton.classList.toggle("active", !!on);
    pinned.hidden = !on;
  }

  // ----- what the creator is looking at
  function showContext() {
    const w = ctx.where();
    const seen = [];
    if (w.scene) seen.push(`Scene ${w.scene} selected`);
    if (w.clip) seen.push(`Clip “${w.clip.name}”`);
    if (w.tab === "editor" && w.frame != null) seen.push(`Playhead ${clockText(w.frame)}`);
    if (w.dirty || w.editor_dirty) seen.push("Unsaved edits");
    const otherThread = st.scope !== undefined && (st.scope || null) !== (w.slug || null);
    const otherLabel = st.scope ? `Thread for ${st.scope.replace(/-/g, " ")}` : "General thread";
    const text = (el, value) => { if (el.textContent !== value) el.textContent = value; };
    text(contextPage, w.where || "This page");
    text(contextTarget, seen.join(" · "));
    text(contextScope, otherThread ? otherLabel : "");
    contextTarget.hidden = !seen.length;
    contextScope.hidden = !otherThread;
    input.setAttribute("placeholder", w.clip ? "Ask about this clip…" : w.slug ? "Ask about this video…" : "Ask about your videos…");
    if (st.notes && st.notes.scope !== st.scope) { st.notes = null; showNotes(); }
    showChips();
  }
  function runningHere() {
    return !!(st.watch && st.watch.tid === st.tid && st.watch.scope === st.scope);
  }
  function syncComposer() {
    sendButton.disabled = st.sending || runningHere() || (!input.value.trim() && !st.files.length);
    sendButton.textContent = st.sending ? "Sending…" : "Send";
    threadSelect.disabled = newButton.disabled = st.sending;
    renameButton.disabled = deleteButton.disabled = st.sending || !st.tid;
  }
  // Quick questions for the page (FR-A36): a click sends the chip's words.
  function showChips() {
    const w = ctx.where() || {};
    const page = w.page === "project" ? (w.tab === "editor" ? "editor" : "project") : w.page;
    const list = (ctx.chips ? ctx.chips() : true) && !st.sending && !runningHere() && !st.notes &&
      !st.view?.waiting ? CHIPS[page] || [] : [];
    const signature = list.join("\n");
    if (st.chipSignature === signature) return;
    st.chipSignature = signature;
    chipRow.hidden = !list.length;
    chipRow.replaceChildren(...list.map(label => h("button", { type: "button", class: "as-chip as-quick", onclick: () => send(label) }, label)));
  }

  // ----- the list of suggestions (FR-A47): every fix chip of the thread, with what became of it
  const ASKABLE = new Set(["open", "answered", "failed", "declined", "skipped"]);
  const TO_DO = new Set(["open", "answered", "failed", "declined", "asked"]);   // not done, not set aside: what All ticks
  const TODO_MARK = { asked: "…", done: "✓" };
  const CHECK_DONE = "Check the list of suggestions against the video as it is now, and mark the ones that are already done.";
  const todoBusy = () => st.sending || runningHere() || !!(st.view && st.view.waiting);
  // What can be ticked, asked for and marked: all but what is done, and what is asked only once its turn stopped short.
  const tickable = (s, busy) => ASKABLE.has(s.state) || (s.state === "asked" && !busy);
  function showTodo() {
    const list = (st.view && st.view.suggestions) || [];
    if (st.todoTid !== st.tid) { st.ticked.clear(); st.todoTid = st.tid; }
    const busy = todoBusy();
    for (const key of [...st.ticked]) { const s = st.fixes.get(key); if (!s || !tickable(s, busy)) st.ticked.delete(key); }
    todo.hidden = !list.length;
    if (!list.length) { todoList.replaceChildren(); return; }
    const count = state => list.filter(s => s.state === state).length;
    const parts = [`${count("done")} of ${list.length} done`];
    for (const state of ["open", "asked", "answered", "failed", "declined", "skipped"]) {
      if (count(state)) parts.push(`${count(state)} ${state === "declined" ? "not now" : state}`);
    }
    todoSummary.textContent = `Suggestions: ${parts.join(" · ")}`;
    todo.open = st.todoOpen;
    todoList.replaceChildren(...list.map(s => todoRow(s, busy)));
    const left = list.filter(s => TO_DO.has(s.state));
    const reach = left.filter(s => tickable(s, busy));
    const ticked = reach.filter(s => st.ticked.has(s.key)).length;
    todoPick.hidden = todoAllLabel.hidden = todoCheck.hidden = !left.length;
    todoAll.checked = !!reach.length && ticked === reach.length;
    todoAll.indeterminate = ticked > 0 && ticked < reach.length;
    todoAll.disabled = busy || !reach.length;
    todoCheck.disabled = busy;
    todoDone.disabled = todoSkip.disabled = todoAsk.disabled = busy || !st.ticked.size;
    todoAsk.textContent = st.ticked.size > 1 ? `Ask for the ${st.ticked.size} ticked` : "Ask for the ticked";
  }
  function todoRow(s, busy) {
    const button = (label, title, fn) => h("button", { type: "button", class: "as-todo-btn", title, disabled: busy ? true : null, onclick: fn }, label);
    const stopped = s.state === "asked" && !busy;   // (its turn stopped short, and nothing runs: it can be dealt with)
    const actions = s.state === "done" || s.state === "skipped" ? [button("Reopen", "Put it back on the list", () => mark(s, "open"))]
      : s.state === "asked" && !stopped ? []
      : [s.state === "open" ? button("Ask", "Ask the Assistant for this", () => send(s.label))
        : button("Ask again", "Ask the Assistant for this again", () => send(s.label)),
      button("Done", "Tick it off: it is done", () => mark(s, "done")), button("Skip", "Set it aside", () => mark(s, "skipped"))];
    const tick = tickable(s, busy)
      ? h("input", { type: "checkbox", checked: st.ticked.has(s.key), disabled: busy ? true : null, "aria-label": `Tick “${s.label}”`,
        onchange: e => { if (e.target.checked) st.ticked.add(s.key); else st.ticked.delete(s.key); showTodo(); } })
      : h("span", { class: "as-todo-mark", "aria-hidden": "true" }, TODO_MARK[s.state] || "");
    return h("li", { class: `as-todo-item as-todo-${s.state}` }, tick,
      h("div", { class: "as-todo-text" }, h("span", { class: "as-todo-label" }, s.label),
        s.state === "open" || (s.state === "done" && !s.note && s.by !== "assistant") ? null   // (what the Assistant ticked off says so)
          : h("span", { class: "as-todo-state" }, stopped ? "Asked: its turn stopped before the end" : fixTitle(s))),
      actions.length ? h("div", { class: "as-todo-buttons" }, actions) : null);
  }
  function askTicked() {
    const labels = ((st.view && st.view.suggestions) || []).filter(s => st.ticked.has(s.key)).map(s => s.label);
    if (!labels.length) return;
    st.ticked.clear();
    send(labels.length === 1 ? labels[0] : `Please do these, one after another:\n${labels.map(l => `- ${l}`).join("\n")}`);
  }
  // All: ticked, it adds every suggestion that is not done and not set aside; unticked, it clears every tick.
  function tickAll(on) {
    const busy = todoBusy();
    if (!on) st.ticked.clear();
    else for (const s of (st.view && st.view.suggestions) || []) if (TO_DO.has(s.state) && tickable(s, busy)) st.ticked.add(s.key);
    showTodo();
  }
  async function mark(s, state) {
    if (!st.tid) return;
    try {
      const r = await api("POST", `/api/assistant/threads/${st.tid}/suggestions${q(st.scope)}`, { label: s.label, state });
      st.view = r.thread;
      render();
    } catch (e) { ctx.toast(e.message, true); }
  }
  // The ticked ones marked done or skipped in one step: kept together by the server, or not at all.
  async function markTicked(state) {
    const marks = ((st.view && st.view.suggestions) || []).filter(s => st.ticked.has(s.key)).map(s => ({ label: s.label, state }));
    if (!st.tid || !marks.length) return;
    try {
      const r = await api("POST", `/api/assistant/threads/${st.tid}/suggestions${q(st.scope)}`, { marks });
      st.ticked.clear();
      st.view = r.thread;
      render();
    } catch (e) { ctx.toast(e.message, true); }
  }

  // ----- pictures and text files sent with a message (FR-A37, FR-A53)
  const readFile = ctx.readFile || (f => new Promise((ok, fail) => {
    const r = new FileReader();
    r.onload = () => ok(String(r.result).split(",")[1] || "");
    r.onerror = () => fail(r.error);
    r.readAsDataURL(f);
  }));
  async function addFiles(list) {
    for (const f of Array.from(list || [])) {
      if (st.files.length >= MAX_FILES) { ctx.toast(`Send at most ${MAX_FILES} pictures or files with one message`, true); break; }
      const text = isTextFile(f);
      if (!text && !PICTURE_TYPES.includes(f.type)) {
        ctx.toast(`${f.name}: attach a PNG, JPG or WebP picture, or a .md, .txt, .json or .csv file`, true);
        continue;
      }
      if (f.size > MAX_BYTES) { ctx.toast(`${f.name} is larger than 10 MB`, true); continue; }
      try { st.files.push({ name: f.name || "picture", type: f.type || (text ? "text/plain" : ""), data: await readFile(f), ...(text ? { text: true } : {}) }); }
      catch (e) { ctx.toast(`${f.name} could not be read`, true); }
    }
    showFiles();
    input.focus();
  }
  function showFiles() {
    syncComposer();
    attachRow.hidden = !st.files.length;
    attachRow.replaceChildren(...st.files.map((f, i) => h("span", { class: "as-attachment" },
      f.text ? fileChip(f.name) : h("img", { src: `data:${f.type};base64,${f.data}`, alt: f.name, title: f.name }),
      h("button", { type: "button", class: "as-unattach", "aria-label": `Remove ${f.name}`, title: `Remove ${f.name}`,
        onclick: () => { st.files.splice(i, 1); showFiles(); } }, "×"))));
  }

  function longText(text) {   // a long message (a brief pasted whole): its start, and a button that shows it all
    if (text.length <= LONG_MESSAGE) return text;
    const cut = text.slice(0, LONG_MESSAGE).trimEnd() + "…";
    const all = `Show all ${text.length.toLocaleString("en-US")} characters`;
    const body = h("span", {}, cut);
    const more = h("button", { type: "button", class: "as-more", onclick: () => {
      const open = more.textContent === all;
      body.textContent = open ? text : cut;
      more.textContent = open ? "Show less" : all;
    } }, all);
    return h("span", {}, body, more);
  }
  function fileChip(name, href) {   // (a text file: its name, a link to its text once the thread keeps it)
    return href ? h("a", { class: "as-file", href, target: "_blank", rel: "noopener", title: `Open ${name}` }, `📄 ${name}`)
      : h("span", { class: "as-file", title: name }, `📄 ${name}`);
  }

  // ----- the notes the Assistant keeps (FR-A38)
  async function toggleNotes(open = !st.notes) {
    if (!open) { st.notes = null; showNotes(); return; }
    const scope = st.scope;
    try {
      const r = await api("GET", `/api/assistant/notes${q(scope)}`);
      st.notes = { scope, text: r.text || "", max: r.max || 4000 };
    } catch (e) { ctx.toast(e.message, true); return; }
    showNotes();
  }
  function showNotes() {
    const n = st.notes;
    notesButton.setAttribute("aria-pressed", String(!!n));
    notesButton.classList.toggle("active", !!n);
    notesPanel.hidden = !n;
    messages.hidden = transcript.hidden = !!n;
    if (!n) { notesPanel.replaceChildren(); showChips(); updateJump(); return; }
    const area = h("textarea", { rows: 10, maxlength: n.max, "aria-label": "Notes" });
    area.value = n.text;
    const saveNotes = async () => {
      try {
        const r = await api("PUT", `/api/assistant/notes${q(n.scope)}`, { text: area.value });
        n.text = r.text;
        ctx.toast("Notes saved");
        toggleNotes(false);
      } catch (e) { ctx.toast(e.message, true); }
    };
    notesPanel.replaceChildren(
      h("strong", {}, n.scope ? `Notes about ${n.scope}` : "Notes about all your videos"),
      h("p", { class: "muted small" }, n.scope ? "The Assistant reads these in every conversation about this video."
        : "The Assistant reads these in every conversation."),
      area,
      h("p", { class: "muted small" }, "Ask it to “remember …” to add one, or edit them here."),
      h("div", { class: "as-card-actions" },
        h("button", { type: "button", class: "primary", onclick: saveNotes }, "Save"),
        h("button", { type: "button", onclick: () => toggleNotes(false) }, "Close")));
    showChips();
  }

  // ----- threads
  async function follow(scope) {
    scope = scope || null;
    if (st.gone) return;
    const busy = st.sending || runningHere();
    if (st.scope !== undefined && (st.pinned || busy || st.hold)) { st.hold = false; showContext(); return; }
    if (scope === st.scope) { showContext(); return; }
    st.scope = scope;
    st.tid = null; st.view = null;
    showContext();
    await loadThreads();
    if (st.gone || st.scope !== scope) return;
    const want = st.active[key(scope)];
    const tid = st.threads.some(t => t.id === want) ? want : st.threads[0] && st.threads[0].id;
    if (tid) await openThread(scope, tid);
    else render();
  }
  async function loadThreads() {
    const scope = st.scope;
    try {
      const { threads } = await api("GET", `/api/assistant/threads${q(scope)}`);
      if (scope !== st.scope || st.gone) return;
      st.threads = threads;
    } catch (e) {
      if (scope !== st.scope || st.gone) return;
      st.threads = [];
      ctx.toast(`The Assistant: ${e.message}`, true);
    }
    drawThreadMenu();
  }
  function drawThreadMenu() {
    const options = st.threads.map(t => h("option", { value: t.id, selected: t.id === st.tid ? true : null },
      `${t.title}${t.usd ? ` · ${usdText(t.usd)}` : ""}`));
    if (!st.tid) options.unshift(h("option", { value: "-", selected: true, disabled: true }, "New thread"));
    options.push(h("option", { value: "" }, "+ New thread"));
    threadSelect.replaceChildren(...options);
    syncComposer();
  }
  async function openThread(scope, tid) {
    const changedThread = st.tid !== tid;
    try {
      const view = await api("GET", `/api/assistant/threads/${tid}${q(scope)}`);
      if (scope !== st.scope) return;
      st.tid = tid; st.view = view;
      st.active[key(scope)] = tid;
      save();
      if (view.job && !st.watch) watch(view.job, scope, tid);
    } catch (e) {
      if (/Unknown thread/.test(e.message)) { delete st.active[key(scope)]; save(); st.tid = null; st.view = null; }
      else ctx.toast(e.message, true);
    }
    drawThreadMenu();
    render(changedThread);
  }
  async function newThread() {
    if (st.sending) return;
    st.tid = null; st.view = null;
    delete st.active[key(st.scope)];
    save();
    drawThreadMenu();
    render(true);
    input.focus();
  }
  async function renameThread() {
    if (!st.tid) return;
    const title = (window.prompt ? window.prompt("Name this thread", st.view ? st.view.title : "") : null);
    if (!title) return;
    try { st.view = Object.assign(st.view || {}, await api("PATCH", `/api/assistant/threads/${st.tid}${q(st.scope)}`, { title })); await loadThreads(); render(); }
    catch (e) { ctx.toast(e.message, true); }
  }
  async function deleteThread() {
    if (!st.tid || !confirm(`Delete the thread “${(st.view && st.view.title) || "New thread"}”? Its messages are removed.`)) return;
    try {
      const r = await api("DELETE", `/api/assistant/threads/${st.tid}${q(st.scope)}`);
      st.threads = r.threads;
      delete st.active[key(st.scope)];
      save();
      const next = st.threads[0];
      if (next) await openThread(st.scope, next.id);
      else { st.tid = null; st.view = null; drawThreadMenu(); render(); }
    } catch (e) { ctx.toast(e.message, true); }
  }

  // ----- the conversation
  async function send(text) {
    const fromComposer = text == null;
    const draft = input.value;
    text = (fromComposer ? draft : text).trim();
    const files = st.files.slice();
    if ((!text && !files.length) || st.sending || runningHere()) return;
    const scope = st.scope;
    const message = { text, context: ctx.where() };
    if (files.length) message.images = files.map(f => ({ name: f.name, type: f.type, data: f.data }));
    st.sending = true;
    syncComposer();
    showChips();
    try {
      if (!st.tid) {
        const view = await api("POST", `/api/assistant/threads${q(scope)}`, {});
        st.tid = view.id; st.view = view;
        st.active[key(scope)] = view.id;
        save();
      }
      const tid = st.tid;
      st.view.items = (st.view.items || []).concat([{ type: "user", text, sending: files }]);
      render(true);
      const r = await api("POST", `/api/assistant/threads/${tid}/messages${q(scope)}`, message);
      if (fromComposer && input.value === draft) input.value = "";
      st.files = st.files.filter(file => !files.includes(file));
      showFiles();
      watch(r.job, scope, tid);
      await loadThreads();
    } catch (e) {
      ctx.toast(e.message, true);
      if (!fromComposer && !input.value) input.value = text;
      if (st.view) await openThread(scope, st.tid);
    } finally {
      st.sending = false;
      syncComposer();
      showChips();
    }
  }
  function watch(job, scope, tid) {
    st.watch = { job, scope, tid, lines: 0, user: (st.view && st.view.items || []).length, request: 0 };
    st.working = "Thinking…";
    endLive();
    render();
    clearTimeout(st.timer);
    st.timer = setTimeout(poll, job && job.live ? liveMs : pollMs);
  }
  async function poll() {
    const w = st.watch;
    if (!w || st.gone) return;
    try {
      const j = await api("GET", `/api/jobs/${w.job.id}?since=${w.lines}`);
      const lines = (j.lines || []).map(l => l.replace(/^\[\d\d:\d\d:\d\d\]\s*/, ""))
        .filter(l => l && !/^(Spent on this job|Finished:|FAILED:)/.test(l));
      w.lines += (j.lines || []).length;
      if (lines.length) st.working = lines[lines.length - 1];
      if (j.waiting && j.waiting.id !== w.waited) {
        w.waited = j.waiting.id;
        if (ctx.reload) ctx.reload("job", j.waiting.project);
      }
      if (j.status === "queued" || j.status === "running") {
        if (j.live) await streamed(w, j.live);
        if (st.gone || st.watch !== w) return;
        if (w.tid === st.tid) workingText.textContent = st.working;
        st.timer = setTimeout(poll, j.live ? liveMs : pollMs);
        return;
      }
    } catch (e) {
      if (!/Unknown job/.test(e.message)) { st.timer = setTimeout(poll, pollMs * 2.5); return; }
    }
    st.watch = null;
    endLive();
    finished(w);
  }
  // An answer that streams: the text so far of the turn's current request. Once the next request starts, the last
  // one's text and tool calls are in the thread, so the thread is fetched again and the new text grows below it.
  async function streamed(w, live) {
    const text = String(live.text || ""), request = Number(live.request) || 0;
    if (request !== w.request) {
      w.request = request;
      endLive();
      if (request > 1 && w.tid === st.tid && w.scope === st.scope) {
        try {
          const view = await api("GET", `/api/assistant/threads/${w.tid}${q(w.scope)}`);
          if (st.watch === w && w.tid === st.tid && w.scope === st.scope) { st.view = view; render(); }
        } catch (e) { /* the turn's end shows the thread */ }
      }
    }
    if (text && text !== w.text) st.working = "Writing the answer…";   // (until a tool's line says otherwise)
    w.text = text;
    if (!text) { if (st.live) { endLive(); drawLive(); } return; }
    const cur = st.live && st.live.w === w ? st.live : (st.live = { w, text: "", shown: 0 });
    if (!text.startsWith(cur.text.slice(0, cur.shown))) cur.shown = 0;   // (a fallback model began again)
    cur.text = text;
    reveal();
  }
  function reveal() {
    clearTimeout(st.revealTimer);
    const live = st.live;
    if (!live) return;
    live.shown = revealMs ? revealTo(live.text, live.shown, liveMs / revealMs) : live.text.length;
    drawLive();
    if (live.shown < live.text.length) st.revealTimer = setTimeout(reveal, revealMs);
  }
  function liveShows() {
    const live = st.live, w = st.watch;
    return !!(live && live.shown && w && live.w === w && w.tid === st.tid && w.scope === st.scope);
  }
  function drawLive() {
    if (liveShows() !== st.liveIn) { render(); return; }
    if (!st.liveIn) return;
    const followLatest = atLatest();
    liveEl.replaceChildren(...markdown(h, settled(st.live.text.slice(0, st.live.shown))));
    if (followLatest) messages.scrollTo?.(0, messages.scrollHeight);
    updateJump();
  }
  function endLive() {
    clearTimeout(st.revealTimer);
    st.live = null;
  }
  async function finished(w) {
    if (w.scope !== st.scope || w.tid !== st.tid) {   // the dock shows another thread now
      st.unread += 1; layout(); return;
    }
    const before = w.user;
    await openThread(w.scope, w.tid);
    await loadThreads();
    if (!st.open) { st.unread += 1; layout(); }
    const fresh = (st.view && st.view.items || []).slice(Math.max(0, before - 1));
    await reloadFor(fresh.filter(i => i.type === "tool" && (i.change || i.refresh)).map(i => i.change || i.refresh));
    const opened = fresh.filter(i => i.type === "tool" && i.open).pop();
    if (opened) go(opened.open.route);
  }
  // The pages showing what changed take the saved copy (once per video and kind)
  async function reloadFor(changes) {
    const seen = new Set();
    for (const c of changes) {
      const k = `${c.kind}/${c.project}`;
      if (seen.has(k) || !ctx.reload) continue;
      seen.add(k);
      await ctx.reload(c.kind, c.project);
    }
  }
  async function undo(change) {
    if (!st.tid) return;
    try {
      const r = await api("POST", `/api/assistant/threads/${st.tid}/undo${q(st.scope)}`,
        { project: change.project, change: change.id, context: ctx.where() });
      st.view = r.thread;
      render();
      await reloadFor([change]);
      ctx.toast(`Undone: ${change.what}`);
    } catch (e) { ctx.toast(e.message, true); }
  }
  // A card's decision: Confirm starts the job through its button's route; either way the turn goes on
  async function decide(card, decision) {
    if (!st.tid || (st.watch && st.watch.tid === st.tid)) return;
    const scope = st.scope, tid = st.tid;
    try {
      const r = await api("POST", `/api/assistant/threads/${tid}/cards/${card.id}${q(scope)}`, { decision, context: ctx.where() });
      st.view = r.thread;
      watch(r.job, scope, tid);
      if (r.started) {
        st.watch.waited = r.started.id;   // (the page follows it from now: once is enough)
        ctx.toast(`Started: ${r.started.label}`);
        if (ctx.reload) ctx.reload("job", r.started.project);
      } else if (r.error) ctx.toast(r.error, true);
    } catch (e) {
      ctx.toast(e.message, true);
      await openThread(scope, tid);
    }
  }
  async function pick(picker, result) {
    const scope = st.scope, tid = st.tid;
    try {
      const r = await api("POST", `/api/assistant/threads/${tid}/pick${q(scope)}`, { tool: picker.tool, candidate: result.id });
      st.view = r.thread;
      render();
      ctx.toast(`Started: ${r.started.label}`);
      if (ctx.reload) await ctx.reload("job", r.started.project);
    } catch (e) { ctx.toast(e.message, true); }
  }
  // The YouTube channel uploads go to, looked up as the Upload panel does (once while the dock is open)
  function channelLine() {
    const el = h("div", {}, "YouTube channel: checking…");
    const show = c => { el.textContent = c.status === "ok" ? `YouTube channel: ${c.title}` : `YouTube channel: could not be checked (${c.message})`; };
    if (st.yt) show(st.yt);
    else api("GET", "/api/youtube/channel").catch(e => ({ status: "error", message: e.message })).then(c => { st.yt = c; show(c); });
    return el;
  }
  async function stopTurn() {
    const w = st.watch;
    if (!w) return;
    try { await api("POST", `/api/assistant/threads/${w.tid}/stop${q(w.scope)}`, {}); st.working = "Stopping after the step that is running…"; render(); }
    catch (e) { ctx.toast(e.message, true); }
  }
  function go(route) {
    st.hold = true;   // the dock opened this page: keep the thread that asked for it
    ctx.navigate(route);
  }

  // ----- drawing
  function atLatest() {
    return !messages.clientHeight || messages.scrollHeight - messages.scrollTop - messages.clientHeight <= 80;
  }
  function updateJump() { jumpButton.hidden = atLatest(); }

  function render(forceLatest = false) {
    st.fixes = new Map(((st.view && st.view.suggestions) || []).map(s => [s.key, s]));
    const followLatest = forceLatest || atLatest();
    const scroll = messages.scrollTop || 0;
    const items = (st.view && st.view.items) || [];
    const nodes = items.map(item => renderItem(item));
    if (!items.length) {
      nodes.push(h("div", { class: "as-empty" },
        h("p", {}, st.scope ? "Ask about this video: what it is about, what is left before upload, what a scene shows."
          : "Ask about your videos, or for anything the app can do."),
        h("p", { class: "muted small" }, "Paid work and publishing always wait for your click. Each answer is a Claude call, recorded in the video's costs.")));
    }
    st.liveIn = liveShows();
    if (st.liveIn) {
      liveEl.replaceChildren(...markdown(h, settled(st.live.text.slice(0, st.live.shown))));
      nodes.push(liveEl);
    }
    messages.replaceChildren(...nodes);
    messages.setAttribute("aria-busy", st.liveIn ? "true" : "false");   // (read out once the answer is whole)
    const running = runningHere();
    working.hidden = !running;
    workingText.textContent = running ? st.working : "";
    syncComposer();
    showChips();
    showTodo();
    layout();
    messages.scrollTo?.(0, followLatest ? messages.scrollHeight : scroll);
    updateJump();
  }
  function renderItem(item) {
    if (item.type === "user") {
      const pictures = (item.attachments || []).map(a => a.kind === "text"
        ? fileChip(a.name, `/api/assistant/threads/${st.tid}/files/${a.id}${q(st.scope)}`)
        : h("img", { class: "as-pic", alt: a.name, title: a.name, loading: "lazy",
          src: `/api/assistant/threads/${st.tid}/files/${a.id}${q(st.scope)}` }))
        .concat((item.sending || []).map(f => f.text ? fileChip(f.name)
          : h("img", { class: "as-pic", alt: f.name, title: f.name, src: `data:${f.type};base64,${f.data}` })));
      return h("div", { class: "as-msg as-user" }, pictures.length ? h("div", { class: "as-pics" }, pictures) : null, longText(item.text || "") || null);
    }
    if (item.type === "assistant") {
      const el = h("div", { class: "as-msg as-answer" }, markdown(h, item.text, label => st.fixes.get(fixKey(label))));
      el.addEventListener("click", e => {
        const route = e.target && e.target.getAttribute && e.target.getAttribute("data-route");
        if (route) { e.preventDefault(); go(route); }
        const fix = e.target && e.target.getAttribute && e.target.getAttribute("data-fix");
        if (fix) { e.preventDefault(); send(fix); }   // a fix chip: ask for exactly that
      });
      return el;
    }
    if (item.type === "tool" && item.card) return renderCard(item.card);
    if (item.type === "tool" && item.change) {
      const c = item.change, busy = st.watch && st.watch.tid === st.tid;
      return h("div", { class: "as-change" + (c.undone ? " undone" : "") },
        h("div", { class: "as-change-what" }, c.undone ? h("strong", {}, "Undone: ") : null, c.what),
        c.to_voice && c.to_voice.length && !c.undone
          ? h("div", { class: "muted small" }, `Narration to voice (paid, from the Script tab): scene ${c.to_voice.join(", ")}`) : null,
        c.undone ? null : h("button", { type: "button", class: "as-chip", disabled: busy ? true : null,
          title: "Put it back as it was before this change", onclick: () => undo(c) }, "Undo"));
    }
    if (item.type === "tool") {
      return h("div", { class: "as-tool" + (item.error ? " bad" : "") },
        h("span", {}, `${item.error ? "✗" : item.done ? "✓" : "…"} ${item.says}`,
          item.error ? h("span", { class: "as-tool-error" }, `: ${item.error}`) : null),
        item.open ? h("button", { type: "button", class: "as-chip", onclick: () => go(item.open.route) }, `Open ${item.open.label}`) : null,
        item.job ? h("span", { class: "as-job" + (item.job.status === "failed" ? " bad" : "") }, jobText(item.job)) : null,
        item.picker ? renderPicker(item.picker) : null);
    }
    if (item.type === "notice") return h("div", { class: "as-notice" }, item.text);
    if (item.type === "turn") {
      const note = STOPPED[item.status] ? STOPPED[item.status](item.note) : null;
      const cost = item.priced === false ? "cost not known (no price for this model)" : usdText(item.usd);
      return h("div", { class: "as-turn" + (item.status === "failed" || item.status === "refusal" ? " bad" : "") },
        note ? h("div", {}, note) : null,
        h("div", { class: "as-cost" }, `This answer: ${cost}${item.model ? ` · ${item.model}${item.fallback ? " (fallback)" : ""}` : ""}`
          + (item.reread ? ` · it read the whole thread again (${Math.round(item.reread / 1000)}k tokens): Claude's cached copy had expired or changed` : "")),
        item.status === "max_tokens" || item.status === "max_steps"
          ? h("button", { type: "button", class: "as-chip", onclick: () => send("Continue.") }, "Continue") : null);
    }
    return h("div", { class: "as-notice" }, item.text || "");
  }
  function jobText(j) {
    const word = { done: "done", failed: "failed", running: "still running", queued: "waiting to start" }[j.status] || j.status;
    return `· ${word}${j.error ? `: ${j.error}` : ""}`;
  }
  // An estimate card (FR-A24): what the job does and what it may cost, and for publishing where it goes
  function renderCard(c) {
    if (c.kind === "plan") return renderPlan(c);
    const est = c.estimate || {}, items = est.items || [], pub = c.publish;
    const busy = st.watch && st.watch.tid === st.tid;
    const amount = it => it.chars ? `${it.chars.toLocaleString()} characters${it.usd ? `, about $${it.usd.toFixed(2)}` : ""}`
      : it.usd ? `about $${it.usd.toFixed(2)}` : "no price set";
    const facts = [];
    if (pub) {
      facts.push(h("div", {}, `${pub.service}: ${pub.what}`));
      if (pub.service === "YouTube") {
        if (c.waiting) facts.push(channelLine());
        if (!pub.resume) {   // (an upload that broke off goes on with the details it was begun with: TASK-144)
          facts.push(h("div", {}, `Privacy: ${pub.publish_at ? `private, then public on ${new Date(pub.publish_at).toLocaleString()}` : pub.privacy}`));
          facts.push(h("div", {}, `AI disclosure: ${pub.disclosure ? "yes, marked as altered or synthetic content" : "no"}`
            + (pub.locked ? " (this video uses AI-generated visuals)" : "")));
        }
        if (pub.file) facts.push(h("div", { class: "as-card-file" }, `File: ${pub.file}`));   // its size, and about how long its upload takes
      } else {
        facts.push(h("div", {}, `Also in the Feed: ${pub.feed ? "yes" : "no"}`));
        facts.push(h("div", {}, `AI label: ${pub.disclosure ? "yes" : "no"}`));
      }
      if (pub.note) facts.push(h("div", { class: "muted small" }, pub.note));
    }
    const decided = c.status === "confirmed" ? `Confirmed: ${c.job_label || "started"}`
      : c.status === "failed" ? `Could not start: ${c.error || "refused"}` : "Not now: nothing was started";
    return h("div", { class: "as-card" + (c.waiting ? "" : " decided") },
      h("div", { class: "as-card-title" }, h("strong", {}, c.title), c.video ? h("span", { class: "muted small" }, ` · ${c.video}`) : null),
      items.length ? h("ul", { class: "as-card-items" }, items.map(it => h("li", {}, `${it.service}: ${it.what} (${amount(it)})`))) : null,
      est.usd ? h("div", {}, h("strong", {}, `Estimated: ${est.usd < 0.005 ? "under $0.01" : `about $${est.usd.toFixed(2)}`}`))
        : items.length ? null : h("div", {}, "Nothing is paid for."),
      facts,
      c.brief ? h("div", {}, `Brief: ${c.brief}`) : null,
      c.then ? h("div", { class: "muted small" }, c.then) : null,
      c.spent != null ? h("div", { class: "muted small" }, `Spent on this video so far: ${usdText(c.spent)}`) : null,
      c.waiting
        ? h("div", { class: "as-card-actions" },
          h("button", { type: "button", class: "primary", disabled: busy ? true : null, onclick: () => decide(c, "confirm") },
            pub ? (pub.service === "YouTube" ? "Confirm and upload" : "Confirm and post") : "Confirm"),
          h("button", { type: "button", disabled: busy ? true : null, onclick: () => decide(c, "decline") }, "Not now"))
        : h("div", { class: "as-card-state" }, decided));
  }
  // A plan card (FR-A32): the steps in order with what each may cost, the total, and three ways to decide
  function renderPlan(c) {
    const est = c.estimate || {}, busy = st.watch && st.watch.tid === st.tid;
    const amount = it => it.chars ? `${it.chars.toLocaleString()} characters${it.usd ? `, about $${it.usd.toFixed(2)}` : ""}`
      : it.usd ? `about $${it.usd.toFixed(2)}` : "no price set";
    const cost = e => {   // a step of several priced parts (a character: its picture, then its cut-out) shows one total
      const items = (e && e.items) || [];
      if (e && e.time) return e.time;   // a 3D render: free, and its time is its price
      if (!items.length) return "free";
      if (items.length > 1 && e.usd && items.every(it => it.usd && !it.chars)) return `about $${e.usd.toFixed(2)} (${items.map(it => it.what).join(" + ")})`;
      return items.map(amount).join(", ");
    };
    const mark = { done: "✓ ", failed: "✗ ", running: "… ", "not run": "– ", stopped: "■ " };
    const total = [est.usd ? (est.usd < 0.005 ? "under $0.01" : `about $${est.usd.toFixed(2)}`) : "",
      est.elevenlabs_chars ? `${est.elevenlabs_chars.toLocaleString()} ElevenLabs characters` : ""].filter(Boolean).join(" + ");
    const decided = { confirmed: "Confirmed: all steps", steps: "Step by step: each paid step gets its own card",
      declined: "Not now: nothing was started" }[c.status] || c.status;
    return h("div", { class: "as-card as-plan" + (c.waiting ? "" : " decided") },
      h("div", { class: "as-card-title" }, h("strong", {}, `Plan: ${c.title}`), c.video ? h("span", { class: "muted small" }, ` · ${c.video}`) : null),
      h("ol", { class: "as-plan-steps" }, (c.steps || []).map(s => h("li", { class: `as-step ${(s.status || "todo").replace(" ", "-")}` },
        `${mark[s.status] || ""}${s.title}`,
        h("span", { class: "muted small" }, ` · ${cost(s.estimate)}`),
        s.placed || s.not_placed || s.then ? h("div", { class: "muted small" }, s.placed || s.not_placed || s.then) : null,
        s.error ? h("div", { class: "as-step-error" }, s.error) : null))),
      h("div", {}, h("strong", {}, total ? `Total: ${total}` : "Nothing is paid for.")),
      est.render ? h("div", {}, `The 3D renders take ${est.render} on this computer in all.`) : null,
      c.checkpoint ? h("div", { class: "muted small" }, "The plan stops after the script, for you to read it.") : null,
      c.spent != null ? h("div", { class: "muted small" }, `Spent on this video so far: ${usdText(c.spent)}`) : null,
      c.waiting
        ? h("div", { class: "as-card-actions" },
          h("button", { type: "button", class: "primary", disabled: busy ? true : null, onclick: () => decide(c, "confirm") }, "Confirm all"),
          h("button", { type: "button", disabled: busy ? true : null, onclick: () => decide(c, "steps") }, "Step by step"),
          h("button", { type: "button", disabled: busy ? true : null, onclick: () => decide(c, "decline") }, "Not now"))
        : h("div", { class: "as-card-state" }, decided));
  }
  // A search's candidates: one click uses one, through the Visuals tab's own route
  function renderPicker(p) {
    const busy = (st.watch && st.watch.tid === st.tid) || (st.view && st.view.waiting);
    return h("div", { class: "as-picker" }, p.results.map(r => h("button", {
      type: "button", class: "as-pick" + (p.picked === r.id ? " picked" : ""), disabled: p.picked || busy ? true : null,
      title: [r.title, r.provider, r.credit].filter(Boolean).join(" · "), onclick: () => pick(p, r) },
    r.thumb ? h("img", { src: r.thumb, alt: "", loading: "lazy", referrerpolicy: "no-referrer" }) : h("span", { class: "as-pick-none" }, r.kind || "?"),
    h("span", { class: "as-pick-label" }, `${p.picked === r.id ? "✓ Picked · " : ""}${r.provider || r.kind || ""}${r.seconds ? ` · ${Math.round(r.seconds)} s` : ""}`))));
  }

  function unmount() {
    st.gone = true;
    clearTimeout(st.timer);
    clearTimeout(st.revealTimer);
    ctx.button.removeEventListener("click", onButton);
    ctx.button.hidden = true;
    st.open = false;
    ctx.dock.hidden = true;
    ctx.body.classList.toggle("assistant-open", false);
  }

  layout();
  syncComposer();
  return { follow, toggle, send, unmount, undo, state: st, showContext, attach: addFiles };
}
