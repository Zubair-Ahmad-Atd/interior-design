import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  snap, signedArea, selfIntersections, setWallLength, normalizeRoom, toRoomJson, toRoomText,
  fromRoomText, openingAt, nearestWall, inwardNormal, nextId, emptyRoom,
} from "./room.mjs";

const sample = (name) => readFileSync(new URL(`../public/samples/${name}.json`, import.meta.url), "utf8");
const rect = () => ({ ...emptyRoom(), closed: true, corners: [[0, 0], [40, 0], [40, 25], [0, 25]] });

test("snap rounds to the 0.5 ft grid", () => {
  assert.equal(snap(3.2), 3);
  assert.equal(snap(3.3), 3.5);
  assert.equal(snap(3.75), 4);
  assert.equal(snap(-0.2), 0);
});

test("clockwise on screen has positive area", () => {
  assert.ok(signedArea([[0, 0], [10, 0], [10, 5], [0, 5]]) > 0);
  assert.ok(signedArea([[0, 0], [0, 5], [10, 5], [10, 0]]) < 0);
});

test("a bow-tie shape is reported as crossing itself, a rectangle and an L are not", () => {
  assert.deepEqual(selfIntersections([[0, 0], [10, 10], [10, 0], [0, 10]]), [[0, 2]]);
  assert.deepEqual(selfIntersections([[0, 0], [10, 0], [10, 5], [0, 5]]), []);
  assert.deepEqual(selfIntersections([[0, 0], [20, 0], [20, 10], [30, 10], [30, 25], [0, 25]]), []);
});

test("a wall folded back on its neighbour counts as crossing", () => {
  assert.equal(selfIntersections([[0, 0], [10, 0], [5, 0]], true).length > 0, true);
});

test("an unfinished outline is checked without the closing wall", () => {
  assert.deepEqual(selfIntersections([[0, 0], [10, 0], [10, 10]], false), []);
  assert.equal(selfIntersections([[0, 0], [10, 0], [10, 10], [5, -5]], false).length, 1);
});

test("typing a longer top wall of a rectangle gives a bigger rectangle", () => {
  const { room } = setWallLength(rect(), 0, 50);
  assert.deepEqual(room.corners, [[0, 0], [50, 0], [50, 25], [0, 25]]);
});

test("typing a side wall length moves the next wall too", () => {
  const { room } = setWallLength(rect(), 1, 30);
  assert.deepEqual(room.corners, [[0, 0], [40, 0], [40, 30], [0, 30]]);
});

test("without keep-right-angles only the end corner moves", () => {
  const { room } = setWallLength(rect(), 0, 50, false);
  assert.deepEqual(room.corners, [[0, 0], [50, 0], [40, 25], [0, 25]]);
});

test("shortening works too, and the L shape stays an L", () => {
  const l = fromRoomText(sample("l_shape")).room;
  const { room } = setWallLength(l, 0, 15);
  assert.deepEqual(room.corners, [[0, 0], [15, 0], [15, 10], [30, 10], [30, 25], [0, 25]]);
  assert.deepEqual(selfIntersections(room.corners), []);
});

test("bad wall lengths are refused with a sentence", () => {
  assert.match(setWallLength(rect(), 0, 0).error, /above zero/);
  assert.match(setWallLength(rect(), 0, NaN).error, /above zero/);
  assert.match(setWallLength(rect(), 0, -3).error, /above zero/);
});

test("a counter-clockwise drawing is turned clockwise, and openings follow their walls", () => {
  const room = { ...emptyRoom(), closed: true, corners: [[0, 0], [0, 25], [40, 25], [40, 0]],
    doors: [{ id: "D1", wall: 0, offset: 2, width: 3, opens: "inside" }], windows: [] };   // left wall, 2 ft from the top... drawn going down
  const out = normalizeRoom(room);
  assert.ok(signedArea(out.corners) > 0);
  assert.deepEqual(out.corners, [[0, 0], [40, 0], [40, 25], [0, 25]]);
  // the old wall 0 ran (0,0)->(0,25); it is now the left wall (0,25)->(0,0) = wall 3, measured from the bottom
  assert.equal(out.doors[0].wall, 3);
  assert.equal(out.doors[0].offset, 25 - 2 - 3);
});

test("the first corner becomes the top-left one", () => {
  const room = { ...emptyRoom(), closed: true, corners: [[40, 25], [0, 25], [0, 0], [40, 0]],
    doors: [{ id: "D1", wall: 1, offset: 4, width: 3, opens: "inside" }], windows: [{ id: "W1", wall: 3, offset: 6, width: 8 }] };
  const out = normalizeRoom(room);
  assert.deepEqual(out.corners[0], [0, 0]);
  assert.deepEqual(out.corners, [[0, 0], [40, 0], [40, 25], [0, 25]]);
  assert.equal(out.doors[0].wall, 3);          // old wall 1 (bottom-left to bottom... now left wall)
  assert.equal(out.windows[0].wall, 1);
});

test("a room that is already in the right order is left alone", () => {
  const room = fromRoomText(sample("pillars")).room;
  assert.deepEqual(normalizeRoom(room), room);
});

for (const name of ["rect", "l_shape", "pillars"]) {
  test(`export then import gives back the same ${name} room`, () => {
    const original = JSON.parse(sample(name));
    const loaded = fromRoomText(sample(name));
    assert.ok(loaded.room, JSON.stringify(loaded.errors));
    const exported = toRoomText(loaded.room);
    assert.deepEqual(JSON.parse(exported), original);
    const again = fromRoomText(exported).room;
    assert.deepEqual(toRoomJson(again), original);
  });
}

test("export uses the Phase 0 key order and no editor-only fields", () => {
  const json = toRoomJson(rect());
  assert.deepEqual(Object.keys(json), ["unit", "corners", "pillars", "doors", "windows"]);
});

test("import explains problems in plain words", () => {
  assert.match(fromRoomText("{nope").errors[0], /not valid JSON/);
  assert.match(fromRoomText("[]").errors[0], /one room object/);
  assert.match(fromRoomText('{"corners": [[0,0],[1,1]]}').errors[0], /at least 3/);
  assert.match(fromRoomText('{"unit":"m","corners":[[0,0],[1,0],[1,1]]}').errors[0], /feet/);
  assert.match(fromRoomText('{"corners":[[0,0],[9,0],[9,9]],"doors":[{"id":"D1","wall":"x"}]}').errors[0], /"doors"/);
});

test("a door lands on the clicked wall, centred, on the grid, and fully on the wall", () => {
  const room = rect();
  const door = openingAt(room, "door", [20.3, 0.4], 2);
  assert.deepEqual(door, { id: "D1", wall: 0, offset: 19, width: 3, opens: "inside" });
  const nearEnd = openingAt(room, "window", [39.9, 0], 2);
  assert.equal(nearEnd.offset, 34);                       // 40 - width 6, never sticking out
  assert.equal(openingAt(room, "door", [20, 12], 2), null);   // too far from any wall
});

test("ids count up and skip used ones", () => {
  assert.equal(nextId("P", []), "P1");
  assert.equal(nextId("P", [{ id: "P1" }, { id: "P3" }]), "P2");
});

test("the inward direction points into the room whichever way the corners run", () => {
  const cw = rect();
  assert.deepEqual(inwardNormal(cw, 0).map(Math.round), [0, 1]);       // top wall: inwards is down
  const ccw = { ...cw, corners: [[0, 0], [0, 25], [40, 25], [40, 0]] };
  assert.deepEqual(inwardNormal(ccw, 0).map(Math.round), [1, 0]);
});

test("nearestWall measures along the wall", () => {
  const hit = nearestWall(rect(), [10, 24.8]);
  assert.equal(hit.wall, 2);
  assert.equal(Math.round(hit.along), 30);                 // bottom wall runs right to left
});
