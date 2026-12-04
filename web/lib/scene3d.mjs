// Turns the shared layout into 3D shapes (Phase 6). Plain code: no React, no three.js, so `npm test` can check it.
//
// Coordinates: the room's (x, y) in feet becomes the scene's (x, z); "up" is y. Every box is described by
// its centre (cx, cy, cz), its size, and `angle`, a turn about the up axis in radians (three.js convention).

import { inwardNormal, signedArea, wallEnds, wallLength } from "./room.mjs";

export const WALL_HEIGHT_FT = 9;
export const WALL_THICK_FT = 0.5;
export const DOOR_HEIGHT_FT = 7;
export const WINDOW_SILL_FT = 3;
export const WINDOW_HEAD_FT = 7;
export const GLASS_THICK_FT = 0.08;
export const CUTAWAY_HEIGHT_FT = 2.5;
export const EYE_HEIGHT_FT = 5.5;

// The same colours as the 2D drawing, so a desk is blue in both views.
export const ITEM_COLORS = {
  team_desk: "#8ecae6", manager_cabin: "#b8a1d9", reception_desk: "#f4b860", meeting_table: "#90be6d", sofa: "#f4a6c1",
};

const r6 = (v) => Math.round(v * 1e6) / 1e6 + 0;
const closed = (room) => ({ ...room, closed: true });

// ---------- floor ----------

export function buildFloor(room) {
  return { outline: room.corners.map(([x, y]) => [x, y]), area: r6(Math.abs(signedArea(room.corners))) };
}

// ---------- walls ----------

// Is the corner that starts wall n a convex (outward-pointing) corner?
function startIsConvex(room, n) {
  const count = room.corners.length;
  const prev = (n + count - 1) % count;
  const [pa, pb] = wallEnds(room, prev), [na, nb] = wallEnds(room, n);
  const u = [pb[0] - pa[0], pb[1] - pa[1]], v = [nb[0] - na[0], nb[1] - na[1]];
  return (u[0] * v[1] - u[1] * v[0]) * signedArea(room.corners) > 0;
}

// One wall as a list of boxes: solid pieces between openings, a lintel over each door,
// and a sill, a head and a glass pane for each window.
export function wallBoxes(room, n) {
  const r = closed(room);
  const [a, b] = wallEnds(r, n);
  const length = wallLength(r, n);
  if (length === 0) return [];
  const u = [(b[0] - a[0]) / length, (b[1] - a[1]) / length];
  const inward = inwardNormal(r, n);
  const out = [-inward[0], -inward[1]];
  const angle = r6(-Math.atan2(u[1], u[0]));
  const count = room.corners.length;
  const nextConvex = startIsConvex(r, (n + 1) % count);
  const t = WALL_THICK_FT;

  const openings = [
    ...room.doors.filter((d) => d.wall === n).map((d) => ({ kind: "door", o0: d.offset, o1: d.offset + d.width })),
    ...room.windows.filter((w) => w.wall === n).map((w) => ({ kind: "window", o0: w.offset, o1: w.offset + w.width })),
  ].sort((p, q) => p.o0 - q.o0);

  const boxes = [];
  const add = (kind, t0, t1, y0, y1, thick = t) => {
    if (t1 - t0 < 1e-6 || y1 - y0 < 1e-6) return;
    const mid = (t0 + t1) / 2, off = thick / 2 + (thick === t ? 0 : (t - thick) / 2);   // thin glass sits in the wall's middle
    boxes.push({
      wall: n, kind, t0: r6(t0), t1: r6(t1), y0: r6(y0), y1: r6(y1),
      cx: r6(a[0] + u[0] * mid + out[0] * off), cz: r6(a[1] + u[1] * mid + out[1] * off), cy: r6((y0 + y1) / 2),
      length: r6(t1 - t0), height: r6(y1 - y0), thickness: thick, angle,
    });
  };

  let cursor = 0;
  const startExtra = startIsConvex(r, n) ? t : 0, endExtra = nextConvex ? t : 0;   // fill the outer corner notch
  for (const op of openings) {
    const o0 = Math.max(cursor, Math.min(length, op.o0)), o1 = Math.max(o0, Math.min(length, op.o1));
    add("wall", cursor === 0 ? -startExtra : cursor, o0, 0, WALL_HEIGHT_FT);
    if (op.kind === "door") {
      add("lintel", o0, o1, DOOR_HEIGHT_FT, WALL_HEIGHT_FT);
    } else {
      add("sill", o0, o1, 0, WINDOW_SILL_FT);
      add("lintel", o0, o1, WINDOW_HEAD_FT, WALL_HEIGHT_FT);
      add("glass", o0, o1, WINDOW_SILL_FT, WINDOW_HEAD_FT, GLASS_THICK_FT);
    }
    cursor = Math.max(cursor, o1);
  }
  add("wall", cursor === 0 ? -startExtra : cursor, length + endExtra, 0, WALL_HEIGHT_FT);
  return boxes;
}

// Lower walls for the cutaway: nothing above maxY stays.
export function lowerBoxes(boxes, maxY = CUTAWAY_HEIGHT_FT) {
  const out = [];
  for (const b of boxes) {
    if (b.y0 >= maxY - 1e-9) continue;
    if (b.y1 <= maxY) { out.push(b); continue; }
    out.push({ ...b, y1: maxY, height: r6(maxY - b.y0), cy: r6((b.y0 + maxY) / 2) });
  }
  return out;
}

// The walls the camera is outside of (the near walls that block the view).
export function nearWalls(room, camera) {
  const r = closed(room);
  const result = [];
  for (let n = 0; n < room.corners.length; n++) {
    const [a, b] = wallEnds(r, n);
    const inward = inwardNormal(r, n);
    const mid = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
    const side = (camera[0] - mid[0]) * -inward[0] + (camera[2] - mid[1]) * -inward[1];
    if (side > 0) result.push(n);
  }
  return result;
}

// ---------- pillars ----------

export function buildPillars(room) {
  return room.pillars.map((p) => ({ id: p.id, cx: p.x, cz: p.y, cy: r6(p.height / 2), w: p.width, d: p.depth, h: p.height }));
}

// ---------- furniture ----------

// Small groups of boxes in the item's own frame: centre of the footprint at (0, 0), x along its width,
// z along its depth. `front` is +z, the back is -z. Nothing sticks out past the catalog footprint.
function part(role, ox, oz, sx, sy, sz, oy, shade = "main") {
  return { role, ox: r6(ox), oz: r6(oz), sx: r6(sx), sy: r6(sy), sz: r6(sz), oy: r6(oy), shade };
}

function legsAndTop(w, d, topY = 2.5) {
  return [
    part("top", 0, 0, w, 0.15, d, topY - 0.15, "dark"),
    part("leg", -(w / 2 - 0.1), 0, 0.15, topY - 0.15, d - 0.2, 0, "main"),
    part("leg", w / 2 - 0.1, 0, 0.15, topY - 0.15, d - 0.2, 0, "main"),
  ];
}

export function itemParts(type, w, d) {
  switch (type) {
    case "team_desk":
      return [...legsAndTop(w, d), part("panel", 0, -(d / 2 - 0.15), w - 0.4, 1.2, 0.1, 1.0, "light")];
    case "manager_cabin": {
      const h = 7, gap = 3;
      const south = (d / 2 - 0.05), side = (w - gap) / 2;
      return [
        part("glass", 0, -south, w, h, 0.1, 0),
        part("glass", -(w / 2 - 0.05), 0, 0.1, h, d, 0),
        part("glass", w / 2 - 0.05, 0, 0.1, h, d, 0),
        part("glass", -(gap / 2 + side / 2), south, side, h, 0.1, 0),
        part("glass", gap / 2 + side / 2, south, side, h, 0.1, 0),
        ...legsAndTop(Math.min(5, w - 1), 2.5).map((p) => ({ ...p, oz: r6(p.oz - d / 2 + 2.2) })),
      ];
    }
    case "reception_desk":
      return [part("body", 0, 0, w, 3.4, d, 0), part("top", 0, 0, w, 0.15, d, 3.4, "dark")];
    case "meeting_table":
      return [
        part("top", 0, 0, w, 0.2, d, 2.3, "dark"),
        part("leg", 0, -d * 0.28, w * 0.15, 2.3, d * 0.25, 0),
        part("leg", 0, d * 0.28, w * 0.15, 2.3, d * 0.25, 0),
      ];
    case "sofa":
      return [
        part("body", 0, 0.4, w - 1.2, 1.2, d - 0.8, 0.25),
        part("back", 0, -(d / 2 - 0.4), w, 2.0, 0.8, 0.25, "dark"),
        part("arm", -(w / 2 - 0.3), 0.4, 0.6, 1.5, d - 0.8, 0.25, "dark"),
        part("arm", w / 2 - 0.3, 0.4, 0.6, 1.5, d - 0.8, 0.25, "dark"),
      ];
    default:
      return [part("body", 0, 0, w, 2, d, 0)];
  }
}

export function buildItems(items, catalogItems) {
  return items.map((item) => {
    const entry = catalogItems.find((c) => c.type === item.type);
    const baseW = entry ? entry.width_ft : 2, baseD = entry ? entry.depth_ft : 2;
    const turned = (item.rotation || 0) % 180 === 90;
    const parts = itemParts(item.type, baseW, baseD);
    return {
      id: item.id, type: item.type, label: entry ? entry.label : item.type,
      x: item.x, z: item.y, rotation: item.rotation || 0,
      angle: r6((-(item.rotation || 0) * Math.PI) / 180),       // shapely turns counter-clockwise in x, y; this is the same turn in three.js
      baseW, baseD, w: turned ? baseD : baseW, d: turned ? baseW : baseD,
      height: r6(Math.max(...parts.map((p) => p.oy + p.sy))),
      color: ITEM_COLORS[item.type] || "#cccccc", parts,
    };
  });
}

// ---------- the whole scene ----------

export function buildScene(room, items, catalogItems) {
  const xs = room.corners.map((c) => c[0]), ys = room.corners.map((c) => c[1]);
  const bounds = { minX: Math.min(...xs), maxX: Math.max(...xs), minZ: Math.min(...ys), maxZ: Math.max(...ys) };
  const walls = room.corners.map((_, n) => wallBoxes(room, n));
  return {
    floor: buildFloor(room), walls, pillars: buildPillars(room), items: buildItems(items, catalogItems), bounds,
    centre: [(bounds.minX + bounds.maxX) / 2, (bounds.minZ + bounds.maxZ) / 2],
    span: Math.max(bounds.maxX - bounds.minX, bounds.maxZ - bounds.minZ),
  };
}

// ---------- camera presets ----------

export function cameraPresets(room, scene) {
  const [cx, cz] = scene.centre;
  const { span, bounds } = scene;
  const presets = {
    top: { position: [cx, span * 1.5, cz + 0.01], target: [cx, 0, cz] },
    front: { position: [cx, span * 0.5, bounds.maxZ + span * 0.85], target: [cx, 0, cz] },
    corner: { position: [bounds.maxX + span * 0.5, span * 0.75, bounds.maxZ + span * 0.6], target: [cx, 0, cz] },
  };
  // Walkthrough: stand just inside the first door (or the first corner), eye at 5.5 ft, looking across the room.
  const r = closed(room);
  let stand;
  if (room.doors.length > 0) {
    const d = room.doors[0];
    const [a, b] = wallEnds(r, d.wall), len = wallLength(r, d.wall), inward = inwardNormal(r, d.wall);
    const m = d.offset + d.width / 2;
    stand = [a[0] + ((b[0] - a[0]) / len) * m + inward[0] * 3, a[1] + ((b[1] - a[1]) / len) * m + inward[1] * 3];
  } else {
    stand = [room.corners[0][0] + 3, room.corners[0][1] + 3];
  }
  let dir = [cx - stand[0], cz - stand[1]];
  const dl = Math.hypot(dir[0], dir[1]) || 1;
  dir = [dir[0] / dl, dir[1] / dl];
  presets.walkthrough = {
    position: [r6(stand[0]), EYE_HEIGHT_FT, r6(stand[1])],
    target: [r6(stand[0] + dir[0] * 6), EYE_HEIGHT_FT, r6(stand[1] + dir[1] * 6)],
  };
  return presets;
}
