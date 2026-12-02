import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fromRoomText } from "./room.mjs";
import {
  CUTAWAY_HEIGHT_FT, DOOR_HEIGHT_FT, EYE_HEIGHT_FT, WALL_HEIGHT_FT, WINDOW_HEAD_FT, WINDOW_SILL_FT,
  buildFloor, buildItems, buildPillars, buildScene, cameraPresets, itemParts, lowerBoxes, nearWalls, wallBoxes,
} from "./scene3d.mjs";

const load = (name) => fromRoomText(readFileSync(new URL(`../../rooms/${name}.json`, import.meta.url), "utf8")).room;
const rect = load("rect"), lshape = load("l_shape"), pillars = load("pillars");
const catalog = JSON.parse(readFileSync(new URL("./measure.fixture.json", import.meta.url), "utf8")).catalog;
const near = (a, b, eps = 1e-6) => assert.ok(Math.abs(a - b) < eps, `${a} vs ${b}`);

// ---------- floor ----------

test("floor follows the corners and has the right area (rectangle and L shape)", () => {
  assert.deepEqual(buildFloor(rect).outline, rect.corners);
  near(buildFloor(rect).area, 30 * 20);
  near(buildFloor(lshape).area, 20 * 10 + 30 * 15);      // 20x10 top block + 30x15 lower block
  assert.equal(buildFloor(lshape).outline.length, 6);
});

// ---------- walls ----------

test("every wall is 9 ft high", () => {
  for (const room of [rect, lshape, pillars]) {
    room.corners.forEach((_, n) => {
      const top = Math.max(...wallBoxes(room, n).filter((b) => b.kind !== "glass").map((b) => b.y1));
      assert.equal(top, WALL_HEIGHT_FT);
    });
  }
});

test("a wall without openings is one box, as long as the wall (plus the corner fill)", () => {
  const boxes = wallBoxes(pillars, 1);                    // right wall, 25 ft, no door or window
  assert.equal(boxes.length, 1);
  assert.equal(boxes[0].height, 9);
  assert.ok(boxes[0].length >= 25);
});

test("the door leaves a gap with a lintel above it", () => {
  const boxes = wallBoxes(rect, 2);                       // D1: offset 4, width 3
  const solids = boxes.filter((b) => b.kind === "wall");
  assert.equal(solids.length, 2);
  const [first, second] = solids.sort((a, b) => a.t0 - b.t0);
  assert.equal(first.t1, 4);
  assert.equal(second.t0, 7);
  const lintel = boxes.find((b) => b.kind === "lintel");
  assert.deepEqual([lintel.t0, lintel.t1, lintel.y0, lintel.y1], [4, 7, DOOR_HEIGHT_FT, WALL_HEIGHT_FT]);
  assert.ok(!boxes.some((b) => b.t0 < 7 && b.t1 > 4 && b.y0 < DOOR_HEIGHT_FT && b.kind === "wall"));
});

test("a window leaves a gap between its sill and head, with a glass pane in it", () => {
  const boxes = wallBoxes(rect, 0);                       // W1: offset 10, width 8
  const sill = boxes.find((b) => b.kind === "sill"), head = boxes.find((b) => b.kind === "lintel");
  const glass = boxes.find((b) => b.kind === "glass");
  assert.deepEqual([sill.t0, sill.t1, sill.y0, sill.y1], [10, 18, 0, WINDOW_SILL_FT]);
  assert.deepEqual([head.y0, head.y1], [WINDOW_HEAD_FT, WALL_HEIGHT_FT]);
  assert.deepEqual([glass.y0, glass.y1, glass.t0, glass.t1], [WINDOW_SILL_FT, WINDOW_HEAD_FT, 10, 18]);
  assert.ok(glass.thickness < 0.2);
  assert.equal(boxes.filter((b) => b.kind === "wall").length, 2);   // solid on both sides of the window
});

test("openings in the sample rooms match the room JSON (counts of doors and windows)", () => {
  for (const room of [rect, lshape, pillars]) {
    const all = room.corners.flatMap((_, n) => wallBoxes(room, n));
    assert.equal(all.filter((b) => b.kind === "glass").length, room.windows.length);
    const doorLintels = all.filter((b) => b.kind === "lintel" && b.y0 === DOOR_HEIGHT_FT && b.y1 === WALL_HEIGHT_FT);
    assert.ok(doorLintels.length >= room.doors.length);
  }
});

test("walls stand outside the floor: the inner face lies on the wall line", () => {
  const top = wallBoxes(rect, 0).find((b) => b.kind === "wall" && b.t0 >= 0);   // wall 0 runs along y = 0
  near(top.cz, -0.25);                                    // half the thickness, outward (up the page)
  near(top.cx, (top.t0 + top.t1) / 2);
  const bottom = wallBoxes(rect, 2).find((b) => b.kind === "wall");           // wall 2 along y = 20
  near(bottom.cz, 20.25);
});

test("angle: a wall along +x is not turned, a wall along +y is turned a quarter", () => {
  near(wallBoxes(rect, 0)[0].angle, 0);
  near(wallBoxes(rect, 1)[0].angle, -Math.PI / 2);
  // three.js: local x axis (1,0,0) turned by `angle` about y lands on (cos a, 0, -sin a); it must follow the wall
  const a = wallBoxes(rect, 1)[0].angle;
  near(Math.cos(a), 0); near(-Math.sin(a), 1);            // wall 1 runs toward +z (down the 2D page)
});

test("corner notches are filled at convex corners only (the L shape's inner corner is not)", () => {
  const first = wallBoxes(rect, 0).find((b) => b.kind === "wall");
  assert.equal(first.t0, -0.5);
  // L shape: corner 2 (20,10) is reflex: the wall that ends there (wall 1) gets no extension
  const w1 = wallBoxes(lshape, 1);
  const last = w1.filter((b) => b.kind === "wall").sort((a, b) => b.t1 - a.t1)[0];
  assert.equal(last.t1, 10);                              // wall 1 is 10 ft long, ends exactly at the corner
});

// ---------- cutaway ----------

test("cutaway lowers walls to 2.5 ft and drops what is above", () => {
  const boxes = wallBoxes(rect, 0);
  const low = lowerBoxes(boxes);
  assert.ok(low.every((b) => b.y1 <= CUTAWAY_HEIGHT_FT));
  assert.ok(!low.some((b) => b.kind === "lintel"));        // heads and lintels start above 2.5 ft
  assert.ok(!low.some((b) => b.kind === "glass"));         // the glass starts at 3 ft
  const wall = low.find((b) => b.kind === "wall");
  assert.equal(wall.height, CUTAWAY_HEIGHT_FT);
  near(wall.cy, CUTAWAY_HEIGHT_FT / 2);
});

test("near walls are the ones the camera is outside of", () => {
  assert.deepEqual(nearWalls(rect, [15, 20, 10]), []);                  // above the middle of the room: none
  assert.deepEqual(nearWalls(rect, [15, 12, 40]), [2]);                // south of the room: the bottom wall
  assert.deepEqual(nearWalls(rect, [50, 12, 40]).sort(), [1, 2]);      // south-east corner view
  assert.deepEqual(nearWalls(rect, [15, 5.5, 10]), []);                // standing inside
});

// ---------- pillars ----------

test("pillars become boxes at their centre with their own size", () => {
  const p = buildPillars(pillars);
  assert.equal(p.length, 2);
  assert.deepEqual([p[0].cx, p[0].cz, p[0].w, p[0].d, p[0].h, p[0].cy], [14, 12.5, 1.5, 1.5, 10, 5]);
});

// ---------- furniture ----------

test("every item gets its catalog size; turning 90 degrees swaps width and depth", () => {
  const items = [{ id: "desk1", type: "team_desk", x: 10, y: 8, rotation: 0 }, { id: "desk2", type: "team_desk", x: 20, y: 8, rotation: 90 },
    { id: "cabin1", type: "manager_cabin", x: 5, y: 5, rotation: 270 }];
  const [a, b, c] = buildItems(items, catalog);
  assert.deepEqual([a.w, a.d], [4.5, 2.5]);
  assert.deepEqual([b.w, b.d], [2.5, 4.5]);
  assert.deepEqual([c.w, c.d], [8, 10]);
  assert.deepEqual([a.x, a.z], [10, 8]);                  // 2D y becomes scene z
  near(b.angle, -Math.PI / 2);
});

test("every furniture part stays inside the catalog footprint", () => {
  for (const entry of catalog) {
    for (const p of itemParts(entry.type, entry.width_ft, entry.depth_ft)) {
      assert.ok(Math.abs(p.ox) + p.sx / 2 <= entry.width_ft / 2 + 1e-6, `${entry.type} ${p.role} x`);
      assert.ok(Math.abs(p.oz) + p.sz / 2 <= entry.depth_ft / 2 + 1e-6, `${entry.type} ${p.role} z`);
      assert.ok(p.sy > 0 && p.oy >= 0);
    }
  }
});

test("items have a sensible height and a colour", () => {
  const [desk, sofa] = buildItems([{ id: "d", type: "team_desk", x: 0, y: 0 }, { id: "s", type: "sofa", x: 0, y: 0 }], catalog);
  assert.equal(desk.height, 2.5);
  assert.ok(sofa.height > 2 && sofa.height < 3);
  assert.match(desk.color, /^#[0-9a-f]{6}$/);
});

// ---------- whole scene and cameras ----------

test("the scene holds the same room as the 2D: floor, walls, pillars, items", () => {
  const items = [{ id: "desk1", type: "team_desk", x: 10, y: 8, rotation: 0 }];
  const s = buildScene(pillars, items, catalog);
  assert.equal(s.walls.length, pillars.corners.length);
  assert.equal(s.pillars.length, 2);
  assert.equal(s.items.length, 1);
  assert.deepEqual(s.centre, [20, 12.5]);
  assert.equal(s.span, 40);
});

test("camera presets: top looks down, front and corner look at the room, walkthrough has eye height 5.5 ft", () => {
  for (const room of [rect, lshape, pillars]) {
    const p = cameraPresets(room, buildScene(room, [], catalog));
    assert.ok(p.top.position[1] > 20);
    near(p.top.position[0], p.top.target[0], 0.1);
    assert.ok(p.front.position[1] > 0 && p.corner.position[1] > 0);
    assert.equal(p.walkthrough.position[1], EYE_HEIGHT_FT);
    assert.equal(p.walkthrough.target[1], EYE_HEIGHT_FT);
    assert.ok(Number.isFinite(p.walkthrough.position[0]) && Number.isFinite(p.walkthrough.target[2]));
  }
});

test("walkthrough starts just inside the door", () => {
  const p = cameraPresets(rect, buildScene(rect, [], catalog));      // D1 on wall 2 (y = 20), offset 4 width 3: wall 2 runs right to left, so the middle is at x = 30 - 5.5
  near(p.walkthrough.position[0], 24.5);
  near(p.walkthrough.position[2], 17);                                // 3 ft inside the bottom wall
});
