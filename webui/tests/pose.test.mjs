// The pose maths in webui/pose.js against tests/vectors/pose.json, the same cases videogen/compose.py answers.
// Run with: node --test webui/tests/pose.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { poseAt, layout, presetKeyframes, partPoseAt, rigLayouts, mouthShapeAt, duckEnvelope, headingAt, facingAt } from "../pose.js";

const vectors = JSON.parse(fs.readFileSync(new URL("../../tests/vectors/pose.json", import.meta.url), "utf8"));

function close(got, want, where) {
  if (typeof want === "number") {
    assert.ok(typeof got === "number" && Math.abs(got - want) <= 1e-6, `${where}: got ${got}, want ${want}`);
  } else if (typeof want === "string") {
    assert.equal(got, want, where);
  } else if (Array.isArray(want)) {
    assert.equal(got.length, want.length, `${where}: ${got.length} items, want ${want.length}`);
    want.forEach((w, i) => close(got[i], w, `${where}[${i}]`));
  } else {
    assert.deepEqual(Object.keys(got).sort(), Object.keys(want).sort(), `${where}: keys`);
    for (const k of Object.keys(want)) close(got[k], want[k], `${where}.${k}`);
  }
}

test("pose_at", () => {
  for (const c of vectors.pose_at) close(poseAt(c.clip, c.frame), c.want, c.name);
});

test("layout", () => {
  for (const c of vectors.layout) close(layout(c.track, c.pose, c.W, c.H, c.w, c.h), c.want, c.name);
});

test("presets", () => {
  for (const c of vectors.presets) close(presetKeyframes(c.preset, c.clip), c.want, c.name);
  assert.throws(() => presetKeyframes("spin", { start: 0, len: 10 }), /Unknown motion preset/);
});

test("heading_at and facing_at", () => {
  for (const c of vectors.heading_at) close(headingAt(c.clip, c.frame, c.W, c.H), c.want, c.name);
  for (const c of vectors.facing_at) {
    const got = facingAt(c.clip, c.frame, c.W, c.H);
    close(got.rot, c.want.rot, c.name);
    assert.equal(got.flip, c.want.flip, c.name);
  }
});

test("part_pose_at", () => {
  for (const c of vectors.part_pose_at) close(partPoseAt(c.rig, c.clip, c.frame), c.want, c.name);
});

test("rig_layouts", () => {
  for (const c of vectors.rig_layouts) close(rigLayouts(c.rig, c.clip, c.frame, c.W, c.H, c.sizes), c.want, c.name);
});

test("duck_envelope", () => {
  for (const c of vectors.duck_envelope) close(duckEnvelope(c.clips, c.peaks, c.depth, c.first, c.last, c.muted), c.want, c.name);
});

test("mouth_shape_at", () => {
  for (const c of vectors.mouth_shape_at) assert.equal(mouthShapeAt(c.clips, c.clip, c.frame, c.tracks, c.muted, c.speakers), c.want, c.name);
});
