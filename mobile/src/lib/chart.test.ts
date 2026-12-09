import assert from "node:assert/strict";
import { test } from "node:test";
import { arcPath, coverTicks, monotonePath, nearestIndex, niceTicks, paddedExtent, scale } from "./chart.ts";

test("monotonePath starts at the first point and ends at the last", () => {
  const d = monotonePath([{ x: 0, y: 10 }, { x: 10, y: 0 }, { x: 20, y: 5 }]);
  assert.ok(d.startsWith("M0,10C"));
  assert.ok(d.endsWith(",20,5"));
  assert.equal(monotonePath([]), "");
  assert.equal(monotonePath([{ x: 1, y: 2 }]), "M1,2");
});

test("scale maps linearly and survives an empty domain", () => {
  const s = scale(0, 100, 0, 200);
  assert.equal(s(50), 100);
  assert.equal(scale(5, 5, 0, 10)(5), 0);
});

test("paddedExtent never collapses", () => {
  const [a, b] = paddedExtent([3, 3]);
  assert.ok(b > a);
  assert.deepEqual(paddedExtent([]), [0, 1]);
});

test("niceTicks gives round steps", () => {
  assert.deepEqual(niceTicks(0, 1000, 4), [0, 250, 500, 750, 1000]);
  assert.deepEqual(niceTicks(-120, 80, 4), [-100, -50, 0, 50]);
});

test("arcPath is a closed path", () => {
  assert.match(arcPath(50, 50, 40, 30, 0, Math.PI / 2), /^M.*Z$/);
});

test("nearestIndex", () => {
  assert.equal(nearestIndex([0, 10, 20], 14), 1);
  assert.equal(nearestIndex([0, 10, 20], 16), 2);
});

test("coverTicks reaches max", () => {
  const t = coverTicks(3300, 3);
  assert.ok(t[t.length - 1] >= 3300);
  assert.equal(t[0], 0);
});
