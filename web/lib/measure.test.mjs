import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { distanceLabel, fmtFt, measureItems, rectGap, sizeLabel, MIN_GAP_FT } from "./measure.mjs";
import { itemSize } from "./layout.mjs";

const fixture = JSON.parse(readFileSync(new URL("./measure.fixture.json", import.meta.url), "utf8"));

test("distance equals the Shapely distance the checker uses (all fixture cases)", () => {
  for (const c of fixture.cases) {
    const m = measureItems([c.a, c.b], "a", "b", fixture.catalog);
    assert.ok(Math.abs(m.distance - c.distance) < 1e-6, `${JSON.stringify(c)} gave ${m.distance}`);
  }
});

test("touching items give 0.0 ft", () => {
  const items = [{ id: "a", type: "team_desk", x: 5, y: 5, rotation: 0 }, { id: "b", type: "team_desk", x: 9.5, y: 5, rotation: 0 }];
  const m = measureItems(items, "a", "b", fixture.catalog);
  assert.equal(m.distance, 0);
  assert.equal(distanceLabel(m.distance), "0.0 ft");
  assert.equal(m.enough, false);
});

test("two clicks always give a distance, and the points lie on the item edges", () => {
  const m = rectGap({ x0: 0, y0: 0, x1: 2, y1: 2 }, { x0: 5, y0: 6, x1: 7, y1: 8 });
  assert.deepEqual(m.from, [2, 2]);
  assert.deepEqual(m.to, [5, 6]);
  assert.equal(m.distance, 5);
});

test("side by side with overlap on one axis gives a straight line", () => {
  const m = rectGap({ x0: 0, y0: 0, x1: 4, y1: 2 }, { x0: 7, y0: 1, x1: 9, y1: 5 });
  assert.equal(m.distance, 3);
  assert.equal(m.from[1], m.to[1]);
});

test("red/green rule: 3 ft is enough, under 3 ft is not", () => {
  const mk = (gap) => [{ id: "a", type: "team_desk", x: 0, y: 0, rotation: 0 }, { id: "b", type: "team_desk", x: 4.5 + gap, y: 0, rotation: 0 }];
  assert.equal(measureItems(mk(3), "a", "b", fixture.catalog).enough, true);
  assert.equal(measureItems(mk(2.5), "a", "b", fixture.catalog).enough, false);
  assert.equal(MIN_GAP_FT, 3);
});

test("a missing item gives null", () => {
  assert.equal(measureItems([], "a", "b", fixture.catalog), null);
});

test("size labels swap when an item is rotated", () => {
  const item = { id: "a", type: "team_desk", x: 0, y: 0, rotation: 0 };
  const flat = itemSize(item, fixture.catalog), turned = itemSize({ ...item, rotation: 90 }, fixture.catalog);
  assert.equal(sizeLabel(flat.w, flat.h), "4.5 x 2.5 ft");
  assert.equal(sizeLabel(turned.w, turned.h), "2.5 x 4.5 ft");
  assert.equal(fmtFt(12), "12");
  assert.equal(fmtFt(12.345), "12.35");
});
