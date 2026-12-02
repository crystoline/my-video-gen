// The Editor's pose maths: the JavaScript twin of videogen/compose.py (pose_at, layout, preset_keyframes).
// tests/vectors/pose.json holds cases both must answer the same way; `node --test webui/tests` runs them here.
// Units are the design's: X and Y in percent of the canvas (the layer's centre), scale in percent, rotation
// in degrees, opacity in percent; times are frames at 30 fps.

export const POSE = { x: 50, y: 50, scale: 100, rot: 0, op: 100 };
export const CANVASES = { "9:16": [1080, 1920], "16:9": [1920, 1080] };
export const PRESETS = ["slide_in", "bounce", "fade"];
export const CHAR_WIDTH = 0.36;   // a character's width at scale 100, as a share of the canvas width
export const TITLE_SIZE = 0.065;  // a title's text size at scale 100, as a share of the canvas's smaller side

export function poseOf(src) {
  const out = {};
  for (const k of Object.keys(POSE)) out[k] = Number(src[k] ?? POSE[k]);
  return out;
}

// x, y, scale, rot and op at a timeline frame: the clip's own pose when it has no keyframes; with them, the
// first keyframe's pose before it, the last's after it, and a linear blend between neighbours.
export function poseAt(clip, frame) {
  const kfs = clip.kfs || [];
  if (!kfs.length) return poseOf(clip);
  const lf = frame - clip.start;
  if (lf <= kfs[0].f) return poseOf(kfs[0]);
  if (lf >= kfs[kfs.length - 1].f) return poseOf(kfs[kfs.length - 1]);
  for (let i = 0; i < kfs.length - 1; i++) {
    const a = kfs[i], b = kfs[i + 1];
    if (a.f <= lf && lf <= b.f) {
      const t = (lf - a.f) / (b.f - a.f), pa = poseOf(a), pb = poseOf(b), out = {};
      for (const k of Object.keys(POSE)) out[k] = pa[k] + (pb[k] - pa[k]) * t;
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

// The keyframes a motion preset writes on a clip (replacing its own): from the clip's current position (its
// last keyframe's, if it has keyframes) at scale 100, upright and opaque.
export function presetKeyframes(name, clip) {
  const kfs = clip.kfs || [];
  const last = kfs.length ? kfs[kfs.length - 1] : clip;
  const base = { x: Number(last.x ?? 50), y: Number(last.y ?? 50), scale: 100, rot: 0, op: 100 };
  const end = Math.trunc(clip.len);
  const k = (f, changes = {}) => ({ f, ...base, ...changes });
  let frames;
  if (name === "slide_in") {
    frames = [k(0, { x: -30 }), k(Math.min(20, end))];
  } else if (name === "bounce") {
    const s = Math.min(1, end / 28);
    frames = [[0, -40], [8, 0], [14, -14], [20, 0], [24, -4], [28, 0]].map(([f, dy]) => k(Math.round(f * s), { y: base.y + dy }));
  } else if (name === "fade") {
    const fadeIn = Math.min(15, Math.trunc(end / 2));
    const fadeOut = Math.max(end - 15, fadeIn);
    frames = [k(0, { op: 0 }), k(fadeIn), k(fadeOut), k(end, { op: 0 })];
  } else {
    throw new Error(`Unknown motion preset ${name}; use ${PRESETS.join(", ")}`);
  }
  const out = [];
  for (const kf of frames) {   // a short clip can put two on one frame: the first wins
    if (!out.length || out[out.length - 1].f !== kf.f) out.push(kf);
  }
  return out;
}
