// The Editor's pose maths: the JavaScript twin of videogen/compose.py (pose_at, layout, preset_keyframes).
// tests/vectors/pose.json holds cases both must answer the same way; `node --test webui/tests` runs them here.
// Units are the design's: X and Y in percent of the canvas (the layer's centre), scale in percent, rotation
// in degrees, opacity in percent; times are frames at 30 fps.

export const POSE = { x: 50, y: 50, scale: 100, rot: 0, op: 100 };
export const CANVASES = { "9:16": [1080, 1920], "16:9": [1920, 1080] };
export const PRESETS = ["slide_in", "bounce", "fade", "walk"];
export const CHAR_WIDTH = 0.36;   // a character's width at scale 100, as a share of the canvas width
export const TITLE_SIZE = 0.065;  // a title's text size at scale 100, as a share of the canvas's smaller side

export function poseOf(src) {
  const out = {};
  for (const k of Object.keys(POSE)) out[k] = Number(src[k] ?? POSE[k]);
  return out;
}

// How far along (0 to 1) a blend is at time t (0 to 1) on a key's curve (as compose.ease): linear (none), ease_in,
// ease_out, ease_in_out, overshoot (past the next key and back) or hold (the key's own value until the next key).
export const EASES = [["linear", "Linear"], ["ease_in", "Ease in"], ["ease_out", "Ease out"], ["ease_in_out", "Ease in and out"],
  ["overshoot", "Overshoot"], ["hold", "Hold"]];
export const OVERSHOOT = 1.70158;
export function ease(t, kind) {
  if (kind === "ease_in") return t * t * t;
  if (kind === "ease_out") { const u = 1 - t; return 1 - u * u * u; }
  if (kind === "ease_in_out") { if (t < 0.5) return 4 * t * t * t; const u = 1 - t; return 1 - 4 * u * u * u; }
  if (kind === "overshoot") { const u = t - 1; return 1 + (OVERSHOOT + 1) * u * u * u + OVERSHOOT * u * u; }
  if (kind === "hold") return t >= 1 ? 1 : 0;
  return t;
}

// x, y, scale, rot and op at a timeline frame: the clip's own pose when it has no keyframes; with them, the
// first keyframe's pose before it, the last's after it, and a blend between neighbours along the earlier one's
// curve. An overshoot keeps the opacity within 0 to 100 and the scale above 0.
export function poseAt(clip, frame) {
  const kfs = clip.kfs || [];
  if (!kfs.length) return poseOf(clip);
  const lf = frame - clip.start;
  if (lf <= kfs[0].f) return poseOf(kfs[0]);
  if (lf >= kfs[kfs.length - 1].f) return poseOf(kfs[kfs.length - 1]);
  for (let i = 0; i < kfs.length - 1; i++) {
    const a = kfs[i], b = kfs[i + 1];
    if (a.f <= lf && lf <= b.f) {
      const t = ease((lf - a.f) / (b.f - a.f), a.ease), pa = poseOf(a), pb = poseOf(b), out = {};
      for (const k of Object.keys(POSE)) out[k] = pa[k] + (pb[k] - pa[k]) * t;
      if (a.ease === "overshoot") { out.op = Math.min(100, Math.max(0, out.op)); out.scale = Math.max(out.scale, 0.01); }
      return out;
    }
  }
  return poseOf(clip);
}

// Where a layer goes on a W × H canvas, in pixels: its centre (cx, cy), its drawn width and height (a title:
// its text size `font` instead), rotation in degrees and opacity 0 to 1. w and h are the source picture's size.
export function layout(track, pose, W, H, w, h) {
  const s = pose.scale / 100;
  const out = { cx: pose.x / 100 * W, cy: pose.y / 100 * H, rot: pose.rot, op: pose.op / 100 };
  if (track === "title") {
    out.font = TITLE_SIZE * Math.min(W, H) * s;
  } else if (track === "char") {
    const dw = CHAR_WIDTH * W * s;
    out.w = dw;
    out.h = dw * h / w;
  } else {
    const base = Math.max(W / w, H / h);
    out.w = w * base * s;
    out.h = h * base * s;
  }
  return out;
}

// The direction a clip travels at a timeline frame, as [dx, dy] in canvas pixels (as compose.heading_at): the
// displacement of the keyframe segment the frame is in (the first before the first key, the last after the last,
// the next one from a key on); a segment that stands still keeps the heading of the last one that moved, or takes
// the next one's. [0, 0] without two keyframes, or with none that move.
export function headingAt(clip, frame, W, H) {
  const kfs = clip.kfs || [];
  if (kfs.length < 2) return [0, 0];
  const segs = kfs.slice(1).map((b, j) => { const a = kfs[j]; return [(Number(b.x ?? 50) - Number(a.x ?? 50)) / 100 * W, (Number(b.y ?? 50) - Number(a.y ?? 50)) / 100 * H]; });
  const lf = frame - clip.start;
  let i = 0;
  for (let j = 0; j < segs.length; j++) if (lf >= kfs[j].f) i = j;
  const order = [];
  for (let j = i; j >= 0; j--) order.push(j);
  for (let j = i + 1; j < segs.length; j++) order.push(j);
  for (const j of order) if (segs[j][0] || segs[j][1]) return segs[j];
  return [0, 0];
}

// How a clip is drawn at a frame given its heading (as compose.facing_at): rot is the pose's rotation, plus the turn
// to the heading when the clip has `orient`; flip is the clip's flip, the other way while it heads left when it has
// `face`. With `face` the turn is measured from the way it faces (a walker leans into a slope); without it the turn
// follows the path round.
export function facingAt(clip, frame, W, H) {
  let rot = poseAt(clip, frame).rot, flip = !!clip.flip;
  if (!clip.face && !clip.orient) return { rot, flip };
  const [dx, dy] = headingAt(clip, frame, W, H);
  const left = !!clip.face && dx < 0;
  if (left) flip = !flip;
  if (clip.orient && (dx || dy)) {
    let ang = Math.atan2(dy, dx) * (180 / Math.PI);
    if (left) ang -= 180;
    rot += ((ang + 180) % 360 + 360) % 360 - 180;
  }
  return { rot, flip };
}

// The keyframes a motion preset writes on a clip (replacing its own): from the clip's current position (its
// last keyframe's, if it has keyframes) at scale 100, upright and opaque.
export function presetKeyframes(name, clip) {
  const kfs = clip.kfs || [];
  const last = kfs.length ? kfs[kfs.length - 1] : clip;
  const base = { x: Number(last.x ?? 50), y: Number(last.y ?? 50), scale: 100, rot: 0, op: 100 };
  const end = Math.trunc(clip.len);
  const k = (f, changes = {}) => ({ f, ...base, ...changes });
  let frames;
  if (name === "slide_in") {   // slows into place
    frames = [k(0, { x: -30, ease: "ease_out" }), k(Math.min(20, end))];
  } else if (name === "bounce") {   // falls faster and faster, rises slower and slower
    const s = Math.min(1, end / 28);
    frames = [[0, -40, "ease_in"], [8, 0, "ease_out"], [14, -14, "ease_in"], [20, 0, "ease_out"], [24, -4, "ease_in"], [28, 0, null]]
      .map(([f, dy, curve]) => k(Math.round(f * s), curve ? { y: base.y + dy, ease: curve } : { y: base.y + dy }));
  } else if (name === "fade") {
    const fadeIn = Math.min(15, Math.trunc(end / 2));
    const fadeOut = Math.max(end - 15, fadeIn);
    frames = [k(0, { op: 0 }), k(fadeIn), k(fadeOut), k(end, { op: 0 })];
  } else if (name === "walk") {   // across the canvas over the whole clip, from the side it is nearer to (the Editor sets face with it)
    const [a, b] = base.x > 50 ? [125, -25] : [-25, 125];
    frames = [k(0, { x: a }), k(end, { x: b })];
  } else {
    throw new Error(`Unknown motion preset ${name}; use ${PRESETS.join(", ")}`);
  }
  const out = [];
  for (const kf of frames) {   // a short clip can put two on one frame: the first wins
    if (!out.length || out[out.length - 1].f !== kf.f) out.push(kf);
  }
  return out;
}

// ---------------------------------------------------------------- character rigs (compose.part_pose_at, rig_layouts)
export const PART_POSE = { rot: 0, dx: 0, dy: 0 };   // a part's pose when a saved pose leaves it out
export const REST_POSE = "rest";                       // every part as placed; always there, never saved over

// Every part's (rot, dx, dy) at a timeline frame from the clip's pose keys: rest with none, the first key's pose
// before it, the last's after it, a blend between neighbours along the earlier key's curve. A part a pose leaves
// out is at rest.
export function partPoseAt(rig, clip, frame) {
  const saved = rig.poses || {}, parts = (rig.parts || []).map(p => p.id);
  const of = name => {
    const pose = saved[name] || {}, out = {};
    for (const pid of parts) { out[pid] = {}; for (const k of Object.keys(PART_POSE)) out[pid][k] = Number((pose[pid] || {})[k] ?? PART_POSE[k]); }
    return out;
  };
  const keys = clip.poses || [];
  if (!keys.length) return of(REST_POSE);
  const lf = frame - clip.start;
  if (lf <= keys[0].f) return of(keys[0].pose);
  if (lf >= keys[keys.length - 1].f) return of(keys[keys.length - 1].pose);
  for (let i = 0; i < keys.length - 1; i++) {
    const a = keys[i], b = keys[i + 1];
    if (a.f <= lf && lf <= b.f) {
      const t = ease((lf - a.f) / (b.f - a.f), a.ease), pa = of(a.pose), pb = of(b.pose), out = {};
      for (const pid of parts) { out[pid] = {}; for (const k of Object.keys(PART_POSE)) out[pid][k] = pa[pid][k] + (pb[pid][k] - pa[pid][k]) * t; }
      return out;
    }
  }
  return of(REST_POSE);
}

// Where each part of a character rig goes on the canvas at a frame, in drawing order (the rig's parts list):
// the rig's box is laid out as a character; a part sits at its centre (x, y in percent of the box) at w percent
// of the box's width, turns about its pivot (px, py in percent of the picture) by its pose and follows its
// parent's turn and move; then the whole box is turned, scaled and placed by the clip's pose. sizes maps a
// part's asset to [width, height]. Each layout carries the part's id with cx, cy, w, h, rot and op.
export function rigLayouts(rig, clip, frame, W, H, sizes) {
  const facing = facingAt(clip, frame, W, H);   // the clip's flip and turn, with its heading (face, orient)
  const L = layout("char", { ...poseAt(clip, frame), rot: facing.rot }, W, H, rig.width, rig.height);
  const poses = partPoseAt(rig, clip, frame);
  const ux = L.w / 100, uy = L.h / 100;
  const m = facing.flip ? -1 : 1;   // a flipped clip mirrors the parts across the box's centre (as compose.rig_layouts)
  const byId = Object.fromEntries(rig.parts.map(p => [p.id, p]));
  const rad = d => d * Math.PI / 180;
  const rest = p => {
    const [sw, sh] = sizes[p.asset], pw = p.w / 100 * L.w, ph = pw * sh / sw;
    const cx = m * (p.x - 50) * ux, cy = (p.y - 50) * uy;
    return { cx, cy, pw, ph, qx: cx + m * (p.px - 50) / 100 * pw, qy: cy + (p.py - 50) / 100 * ph };
  };
  const world = {};
  const place = pid => {
    if (world[pid]) return world[pid];
    const p = byId[pid], { qx, qy } = rest(p), d = poses[pid];
    if (p.parent) {
      const [px, py, pa, pqx, pqy] = place(p.parent);
      const ox = qx + m * d.dx * ux - pqx, oy = qy + d.dy * uy - pqy, ca = Math.cos(rad(pa)), sa = Math.sin(rad(pa));
      world[pid] = [px + ca * ox - sa * oy, py + sa * ox + ca * oy, pa + m * d.rot, qx, qy];
    } else world[pid] = [qx + m * d.dx * ux, qy + d.dy * uy, m * d.rot, qx, qy];
    return world[pid];
  };
  const cr = Math.cos(rad(L.rot)), sr = Math.sin(rad(L.rot));
  return rig.parts.map(p => {
    const { cx, cy, pw, ph, qx, qy } = rest(p), [pivx, pivy, ang] = place(p.id);
    const ca = Math.cos(rad(ang)), sa = Math.sin(rad(ang)), ox = cx - qx, oy = cy - qy;
    const lx = pivx + ca * ox - sa * oy, ly = pivy + sa * ox + ca * oy;
    return { part: p.id, cx: L.cx + cr * lx - sr * ly, cy: L.cy + sr * lx + cr * ly, w: pw, h: ph, rot: L.rot + ang, op: L.op };
  });
}

export const MOUTH_SHAPES = ["small", "open", "round"];   // a mouth part's other pictures; its own picture is the closed mouth
export const MOUTH_LETTERS = { c: "closed", s: "small", o: "open", r: "round" };   // a mouth track: one letter per frame

// Which mouth a speaking rig shows at a frame (as compose.mouth_shape_at): the letter at the frame's offset into the
// mouth track of the narration playing (the clip it follows, or else the first narration clip with word timings under
// the frame that is not another character's line; with `own`, only a narration whose speaker is the clip's rig;
// speakers: narration asset -> the character who says it), as a shape name. Closed when the clip has no mouth,
// nothing with timings is playing, or narration is muted.
export function mouthShapeAt(clips, clip, frame, tracks, muted = false, speakers = null) {
  const m = clip.mouth;
  if (!m || muted) return "closed";
  for (const c of clips) {
    if (c.track !== "nar" || (m.nar && c.id !== m.nar) || typeof tracks[c.asset] !== "string") continue;
    const saidBy = (speakers || {})[c.asset];
    if (m.own && saidBy !== clip.asset) continue;
    if (!m.nar && saidBy && saidBy !== clip.asset) continue;   // another character's line never moves this mouth (TASK-093)
    if (c.start <= frame && frame < c.start + c.len) {
      const i = (c.in || 0) + frame - c.start, track = tracks[c.asset];
      return MOUTH_LETTERS[i >= 0 && i < track.length ? track[i] : "c"] || "closed";
    }
  }
  return "closed";
}

// The music's gain (1 = as set) at each frame first..last-1 (as compose.duck_envelope): down by `depth` dB while a
// narration clip speaks. A frame speaks when the clip's waveform peak there reaches a tenth of the sound's loudest;
// the dip starts 3 frames early, holds 10 frames over the gaps between words, takes 4 frames down and 15 back up.
// A narration whose peaks are unknown speaks for its whole length; a muted or silent one never does.
export const DUCK = { threshold: 0.1, lead: 3, hold: 10, attack: 4, release: 15, max: 24 };
export function duckEnvelope(clips, peaks, depth, first, last, muted = false) {
  if (last <= first) return [];
  if (!(depth > 0) || muted) return new Array(last - first).fill(1);
  const n = last + DUCK.lead, active = new Array(n).fill(false);
  for (const c of clips) {
    if (c.track !== "nar" || (c.vol ?? 80) <= 0) continue;
    const p = peaks[c.asset] && peaks[c.asset].length ? peaks[c.asset] : null;
    let top = 0;
    if (p) for (const v of p) if (v > top) top = v;
    for (let f = Math.max(c.start, 0); f < Math.min(c.start + c.len, n); f++) {
      const i = (c.in || 0) + f - c.start;
      if (!p || (top > 0 && i >= 0 && i < p.length && p[i] >= DUCK.threshold * top)) active[f] = true;
    }
  }
  const speak = new Array(last).fill(false);
  let on = -1e9;
  for (let f = 0; f < last; f++) { if (active[f]) on = f; speak[f] = f - on <= DUCK.hold; }
  let upcoming = 1e9;
  for (let f = n - 1; f >= 0; f--) { if (active[f]) upcoming = f; if (f < last && upcoming - f <= DUCK.lead) speak[f] = true; }
  const low = Math.pow(10, -Math.min(depth, DUCK.max) / 20), down = (1 - low) / DUCK.attack, up = (1 - low) / DUCK.release;
  const out = [];
  let g = 1;
  for (let f = 0; f < last; f++) {
    const target = speak[f] ? low : 1;
    if (f === 0) g = target;
    else if (target < g) g = Math.max(target, g - down);
    else if (target > g) g = Math.min(target, g + up);
    if (f >= first) out.push(g);
  }
  return out;
}
