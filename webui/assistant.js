// The Assistant's dock (docs/ASSISTANT_PRD.md): a chat beside every page that answers about the creator's videos
// and works with the app's own functions. It lives outside #app, so the router never replaces it. app.js mounts it
// once when /api/status says the Assistant is on, with a small ctx:
//   dock (the <aside>), button (the top-bar button), body (document.body), api, h, toast,
//   store ({get(key), set(key, value)}, localStorage in the browser), where() (what the creator is looking at:
//   {slug, route, where, scene, dirty, editor_dirty}), navigate(route), reload(what, slug) (a change was made to
//   that video: what is "script" or "editor"; "job": a job of that video started, for its page to follow),
//   pollMs (1000 unless a test says otherwise).
// Paid work and publishing wait on a card in the thread (the estimate, and for publishing the channel, privacy and
// disclosure) until the creator clicks Confirm or Not now; a search's candidates show as a picker.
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

export function usdText(usd) {
  if (!usd) return "$0.00";
  return usd < 0.005 ? "under $0.01" : `$${usd.toFixed(2)}`;
}

// ---------------------------------------------------------------- a safe Markdown subset
// Paragraphs, bullet and numbered lists, headings shown as bold lines, **bold**, `code`, and links: to the app's
// pages (#/...) and to http(s) pages in a new tab. A link to #fix is a fix chip: a button whose label the dock sends
// as the creator's message. Everything else is text: nothing is ever parsed as HTML.
export function markdown(h, text) {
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
function inline(h, text) {
  const parts = [];
  const re = /\*\*([^*]+)\*\*|`([^`]+)`|\[([^\]]+)\]\(([^)\s]+)\)/g;
  let last = 0, m;
  while ((m = re.exec(text))) {
    if (m.index > last) parts.push(text.slice(last, m.index));
    if (m[1] != null) parts.push(h("strong", {}, m[1]));
    else if (m[2] != null) parts.push(h("code", {}, m[2]));
    else if (/^#\//.test(m[4])) parts.push(h("a", { href: m[4], "data-route": m[4] }, m[3]));
    else if (m[4] === "#fix") parts.push(h("button", { type: "button", class: "as-chip as-fix", "data-fix": m[3] }, m[3]));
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
  const saved = (ctx.store && ctx.store.get(KEY)) || {};
  const st = {
    open: !!saved.open, width: clampW(saved.width), active: saved.active || {}, pinned: null,
    scope: undefined, threads: [], tid: null, view: null, watch: null, timer: null, unread: 0, hold: false, gone: false,
    working: "",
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
  const head = h("div", { class: "as-head" }, threadSelect,
    h("button", { type: "button", class: "as-iconbtn", title: "New thread", onclick: () => newThread() }, "New"),
    renameButton, deleteButton,
    pinButton,
    h("button", { type: "button", class: "as-iconbtn as-close", "aria-label": "Close the Assistant", title: "Close (Esc)", onclick: () => toggle(false) }, "×"));
  const contextChip = h("div", { class: "as-context", "aria-live": "polite" });
  const messages = h("div", { class: "as-messages", role: "log", "aria-live": "polite", "aria-label": "Messages" });
  const workingText = h("span", { class: "as-working-text" });
  const working = h("div", { class: "as-working", hidden: true }, h("span", { class: "spinner" }), workingText,
    h("button", { type: "button", class: "as-stop", onclick: () => stopTurn() }, "Stop"));
  const input = h("textarea", { rows: 2, "aria-label": "Message to the Assistant", placeholder: "Ask about this video, or for anything the app can do…" });
  const sendButton = h("button", { type: "submit", class: "primary" }, "Send");
  const form = h("form", { class: "as-form", onsubmit: e => { e.preventDefault(); send(); } }, input, sendButton);
  const resize = h("div", { class: "as-resize", title: "Drag to resize", "aria-hidden": "true" });
  ctx.dock.replaceChildren(resize, head, contextChip, messages, working, form);
  input.addEventListener("keydown", e => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
  });
  const onKey = e => { if (e.key === "Escape" && st.open) { e.preventDefault(); toggle(false); } };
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
  function toggle(open) {
    st.open = open;
    if (open) { st.unread = 0; input.focus(); }
    layout();
    save();
  }
  function setPin(on) {
    st.pinned = on ? { scope: st.scope, tid: st.tid } : null;
    pinButton.setAttribute("aria-pressed", String(!!on));
    pinButton.classList.toggle("active", !!on);
  }

  // ----- what the creator is looking at
  function showContext() {
    const w = ctx.where();
    const shown = st.scope ? `this thread is about ${st.scope}` : "a general thread";
    input.setAttribute("placeholder", st.scope ? "Ask about this video, or for anything the app can do…" : "Ask about your videos, or for anything the app can do…");
    contextChip.textContent = `The Assistant sees: ${w.where || "this page"}${w.scene ? ` · scene ${w.scene} selected` : ""} · ${shown}`;
  }

  // ----- threads
  async function follow(scope) {
    scope = scope || null;
    if (st.gone) return;
    const busy = st.watch && st.watch.tid === st.tid && st.watch.scope === st.scope;
    if (st.scope !== undefined && (st.pinned || busy || st.hold)) { st.hold = false; showContext(); return; }
    if (scope === st.scope) { showContext(); return; }
    st.scope = scope;
    st.tid = null; st.view = null;
    showContext();
    await loadThreads();
    const want = st.active[key(scope)];
    const tid = st.threads.some(t => t.id === want) ? want : st.threads[0] && st.threads[0].id;
    if (tid) await openThread(scope, tid);
    else render();
  }
  async function loadThreads() {
    try { st.threads = (await api("GET", `/api/assistant/threads${q(st.scope)}`)).threads; }
    catch (e) { st.threads = []; ctx.toast(`The Assistant: ${e.message}`, true); }
    drawThreadMenu();
  }
  function drawThreadMenu() {
    const options = st.threads.map(t => h("option", { value: t.id, selected: t.id === st.tid ? true : null },
      `${t.title}${t.usd ? ` · ${usdText(t.usd)}` : ""}`));
    if (!st.tid) options.unshift(h("option", { value: "-", selected: true, disabled: true }, "New thread"));
    options.push(h("option", { value: "" }, "+ New thread"));
    threadSelect.replaceChildren(...options);
    renameButton.disabled = deleteButton.disabled = !st.tid;
  }
  async function openThread(scope, tid) {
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
    render();
  }
  async function newThread() {
    st.tid = null; st.view = null;
    delete st.active[key(st.scope)];
    save();
    drawThreadMenu();
    render();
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
    text = (text == null ? input.value : text).trim();
    if (!text || (st.watch && st.watch.tid === st.tid)) return;
    const scope = st.scope;
    try {
      if (!st.tid) {
        const view = await api("POST", `/api/assistant/threads${q(scope)}`, {});
        st.tid = view.id; st.view = view;
        st.active[key(scope)] = view.id;
        save();
      }
      const tid = st.tid;
      input.value = "";
      st.view.items = (st.view.items || []).concat([{ type: "user", text }]);
      render();
      const r = await api("POST", `/api/assistant/threads/${tid}/messages${q(scope)}`, { text, context: ctx.where() });
      watch(r.job, scope, tid);
      await loadThreads();
    } catch (e) {
      ctx.toast(e.message, true);
      if (st.view) await openThread(scope, st.tid);
    }
  }
  function watch(job, scope, tid) {
    st.watch = { job, scope, tid, lines: 0, user: (st.view && st.view.items || []).length };
    st.working = "Thinking…";
    render();
    clearTimeout(st.timer);
    st.timer = setTimeout(poll, pollMs);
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
        if (w.tid === st.tid) workingText.textContent = st.working;
        st.timer = setTimeout(poll, pollMs);
        return;
      }
    } catch (e) {
      if (!/Unknown job/.test(e.message)) { st.timer = setTimeout(poll, pollMs * 2.5); return; }
    }
    st.watch = null;
    finished(w);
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
    await reloadFor(fresh.filter(i => i.type === "tool" && i.change).map(i => i.change));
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
  function render() {
    const items = (st.view && st.view.items) || [];
    const nodes = items.map(item => renderItem(item));
    if (!items.length) {
      nodes.push(h("div", { class: "as-empty" },
        h("p", {}, st.scope ? "Ask about this video: what it is about, what is left before upload, what a scene shows."
          : "Ask about your videos, or for anything the app can do."),
        h("p", { class: "muted small" }, "Paid work and publishing always wait for your click. Each answer is a Claude call, recorded in the video's costs.")));
    }
    messages.replaceChildren(...nodes);
    const running = st.watch && st.watch.tid === st.tid && st.watch.scope === st.scope;
    working.hidden = !running;
    workingText.textContent = running ? st.working : "";
    sendButton.disabled = !!running;
    if (messages.scrollTo) messages.scrollTo(0, messages.scrollHeight || 0);
    layout();
  }
  function renderItem(item) {
    if (item.type === "user") return h("div", { class: "as-msg as-user" }, item.text);
    if (item.type === "assistant") {
      const el = h("div", { class: "as-msg as-answer" }, markdown(h, item.text));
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
        h("div", { class: "as-cost" }, `This answer: ${cost}${item.model ? ` · ${item.model}${item.fallback ? " (fallback)" : ""}` : ""}`),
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
        facts.push(h("div", {}, `Privacy: ${pub.publish_at ? `private, then public on ${new Date(pub.publish_at).toLocaleString()}` : pub.privacy}`));
        facts.push(h("div", {}, `AI disclosure: ${pub.disclosure ? "yes, marked as altered or synthetic content" : "no"}`
          + (pub.locked ? " (this video uses AI-generated visuals)" : "")));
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
    const mark = { done: "✓ ", failed: "✗ ", running: "… ", "not run": "– " };
    const total = [est.usd ? (est.usd < 0.005 ? "under $0.01" : `about $${est.usd.toFixed(2)}`) : "",
      est.elevenlabs_chars ? `${est.elevenlabs_chars.toLocaleString()} ElevenLabs characters` : ""].filter(Boolean).join(" + ");
    const decided = { confirmed: "Confirmed: all steps", steps: "Step by step: each paid step gets its own card",
      declined: "Not now: nothing was started" }[c.status] || c.status;
    return h("div", { class: "as-card as-plan" + (c.waiting ? "" : " decided") },
      h("div", { class: "as-card-title" }, h("strong", {}, `Plan: ${c.title}`), c.video ? h("span", { class: "muted small" }, ` · ${c.video}`) : null),
      h("ol", { class: "as-plan-steps" }, (c.steps || []).map(s => h("li", { class: `as-step ${(s.status || "todo").replace(" ", "-")}` },
        `${mark[s.status] || ""}${s.title}`,
        h("span", { class: "muted small" }, ` · ${(s.estimate && s.estimate.items || []).length ? s.estimate.items.map(amount).join(", ") : "free"}`),
        s.error ? h("div", { class: "as-step-error" }, s.error) : null))),
      h("div", {}, h("strong", {}, total ? `Total: ${total}` : "Nothing is paid for.")),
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
    ctx.button.removeEventListener("click", onButton);
    ctx.button.hidden = true;
    st.open = false;
    ctx.dock.hidden = true;
    ctx.body.classList.toggle("assistant-open", false);
  }

  layout();
  return { follow, toggle, send, unmount, undo, state: st, showContext };
}
