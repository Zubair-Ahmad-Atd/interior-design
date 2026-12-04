import test from "node:test";
import assert from "node:assert/strict";
import {
  MAX_HISTORY, addItem, commitHistory, itemSize, moveItem, newHistory, nextItemId, problemsFor,
  redoHistory, removeItem, roomCentre, rotateItem, snapFt, undoHistory,
} from "./layout.mjs";

const catalog = [
  { type: "team_desk", width_ft: 4.5, depth_ft: 2.5 },
  { type: "sofa", width_ft: 6, depth_ft: 3 },
];
const start = [
  { id: "desk1", type: "team_desk", x: 10, y: 10, rotation: 0 },
  { id: "sofa1", type: "sofa", x: 20, y: 10, rotation: 90 },
];

test("positions snap to half a foot", () => {
  assert.equal(snapFt(10.26), 10.5);
  assert.equal(snapFt(10.24), 10);
  assert.equal(snapFt(-0.2), 0);
  assert.equal(moveItem(start, "desk1", 3.74, 8.1)[0].x, 3.5);
  assert.equal(moveItem(start, "desk1", 3.74, 8.1)[0].y, 8);
});

test("moving one item leaves the others and the original list untouched", () => {
  const moved = moveItem(start, "desk1", 1, 2);
  assert.deepEqual(moved[1], start[1]);
  assert.equal(start[0].x, 10);
});

test("rotating goes 0, 90, 180, 270 and back to 0", () => {
  let items = start;
  const seen = [];
  for (let k = 0; k < 4; k++) { items = rotateItem(items, "desk1"); seen.push(items[0].rotation); }
  assert.deepEqual(seen, [90, 180, 270, 0]);
});

test("width and depth swap at 90 and 270 degrees", () => {
  assert.deepEqual(itemSize(start[0], catalog), { w: 4.5, h: 2.5 });
  assert.deepEqual(itemSize(start[1], catalog), { w: 3, h: 6 });
  assert.deepEqual(itemSize({ ...start[1], rotation: 180 }, catalog), { w: 6, h: 3 });
});

test("new ids never reuse a live id", () => {
  assert.equal(nextItemId("team_desk", []), "desk1");
  assert.equal(nextItemId("team_desk", [{ id: "desk1" }, { id: "desk3" }]), "desk2");
  assert.equal(nextItemId("manager_cabin", [{ id: "desk1" }]), "cabin1");
  assert.equal(nextItemId("sofa", [{ id: "sofa1" }]), "sofa2");
});

test("adding places the item at the point, unrotated, with a fresh id", () => {
  const { items, id } = addItem(start, "team_desk", 5.2, 6.8);
  assert.equal(id, "desk2");
  assert.deepEqual(items[2], { id: "desk2", type: "team_desk", x: 5, y: 7, rotation: 0 });
  assert.equal(items.length, 3);
});

test("removing deletes only that item", () => {
  assert.deepEqual(removeItem(start, "desk1").map((i) => i.id), ["sofa1"]);
});

test("undo and redo walk back and forth through move, rotate, add and delete", () => {
  let h = newHistory(start);
  h = commitHistory(h, moveItem(h.present, "desk1", 1, 1));
  h = commitHistory(h, rotateItem(h.present, "desk1"));
  h = commitHistory(h, addItem(h.present, "sofa", 5, 5).items);
  h = commitHistory(h, removeItem(h.present, "sofa1"));
  assert.equal(h.past.length, 4);
  h = undoHistory(h);
  assert.ok(h.present.some((i) => i.id === "sofa1"));
  h = undoHistory(h); assert.equal(h.present.length, 2);
  h = undoHistory(h); assert.equal(h.present[0].rotation, 0);
  h = undoHistory(h); assert.deepEqual(h.present, start);
  assert.equal(undoHistory(h), h, "nothing left to undo");
  h = redoHistory(h); assert.equal(h.present[0].x, 1);
  h = redoHistory(h); h = redoHistory(h); h = redoHistory(h);
  assert.equal(h.present.some((i) => i.id === "sofa1"), false);
  assert.equal(redoHistory(h), h, "nothing left to redo");
});

test("a new edit after undo clears the redo list", () => {
  let h = newHistory(start);
  h = commitHistory(h, moveItem(h.present, "desk1", 1, 1));
  h = undoHistory(h);
  h = commitHistory(h, moveItem(h.present, "desk1", 2, 2));
  assert.equal(h.future.length, 0);
});

test("recording the same layout twice adds nothing", () => {
  const h = newHistory(start);
  assert.equal(commitHistory(h, [...start]), h);
});

test("only the last 50 steps are kept", () => {
  let h = newHistory(start);
  for (let k = 1; k <= 70; k++) h = commitHistory(h, moveItem(h.present, "desk1", k, 0));
  assert.equal(h.past.length, MAX_HISTORY);
});

test("problems for one item come from the checker's list", () => {
  const check = { problems: [
    { item_ids: ["desk1", "desk2"], message: "Overlap: desk1 overlaps desk2." },
    { item_ids: ["sofa1"], message: "Bounds: sofa1 sticks out." },
  ] };
  assert.deepEqual(problemsFor(check, "desk2"), ["Overlap: desk1 overlaps desk2."]);
  assert.deepEqual(problemsFor(check, "sofa1"), ["Bounds: sofa1 sticks out."]);
  assert.deepEqual(problemsFor(null, "desk1"), []);
});

test("the room centre is snapped to half a foot", () => {
  assert.deepEqual(roomCentre([[0, 0], [40, 0], [40, 25], [0, 25]]), [20, 12.5]);
});
