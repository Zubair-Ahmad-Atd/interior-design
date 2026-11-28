// Pure room-editing helpers (Phase 7). No React, no canvas: easy to test with `npm test`.
// Room shape = the Phase 0 JSON: { unit, corners, pillars, doors, windows }.
// Corners run clockwise from the top-left (y grows downward). Wall n runs from corner n to corner n+1.

export const GRID_FT = 0.5;
export const DEFAULTS = {
  pillar: { width: 1.5, depth: 1.5, height: 10 },
  door: { width: 3, opens: "inside" },
  window: { width: 6 },
};

export const round6 = (v) => Math.round(v * 1e6) / 1e6 + 0;   // "+ 0" turns -0 into 0
export const snap = (v, step = GRID_FT) => round6(Math.round(v / step) * step);
export const dist = (a, b) => Math.hypot(b[0] - a[0], b[1] - a[1]);

export function emptyRoom() {
  return { unit: "ft", corners: [], closed: false, pillars: [], doors: [], windows: [] };
}

export function wallCount(room) {
  return room.closed ? room.corners.length : Math.max(0, room.corners.length - 1);
}

export function wallEnds(room, n) {
  const c = room.corners;
  return [c[n], c[(n + 1) % c.length]];
}

export function wallLength(room, n) {
  const [a, b] = wallEnds(room, n);
  return dist(a, b);
}

// ---------- geometry ----------

/** Positive when the corners run clockwise on screen (y grows downward). */
export function signedArea(corners) {
  let sum = 0;
  for (let i = 0; i < corners.length; i++) {
    const [x1, y1] = corners[i];
    const [x2, y2] = corners[(i + 1) % corners.length];
    sum += x1 * y2 - x2 * y1;
  }
  return sum / 2;
}

export function pointInPolygon(p, corners) {
  let inside = false;
  for (let i = 0, j = corners.length - 1; i < corners.length; j = i++) {
    const [xi, yi] = corners[i];
    const [xj, yj] = corners[j];
    if (yi > p[1] !== yj > p[1] && p[0] < ((xj - xi) * (p[1] - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

/** Unit vector pointing into the room for wall n (works whichever way the corners run). */
export function inwardNormal(room, n) {
  const [a, b] = wallEnds(room, n);
  const len = dist(a, b);
  if (len === 0) return [0, 0];
  const u = [(b[0] - a[0]) / len, (b[1] - a[1]) / len];
  let normal = [-u[1], u[0]];
  const probe = [(a[0] + b[0]) / 2 + normal[0] * 1e-3, (a[1] + b[1]) / 2 + normal[1] * 1e-3];
  if (!pointInPolygon(probe, room.corners)) normal = [-normal[0], -normal[1]];
  return [normal[0] + 0, normal[1] + 0];          // "+ 0" turns -0 into 0
}

function orient(a, b, c) {
  const v = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
  return Math.abs(v) < 1e-9 ? 0 : v > 0 ? 1 : -1;
}
function onSegment(a, b, p) {
  return (
    Math.min(a[0], b[0]) - 1e-9 <= p[0] && p[0] <= Math.max(a[0], b[0]) + 1e-9 &&
    Math.min(a[1], b[1]) - 1e-9 <= p[1] && p[1] <= Math.max(a[1], b[1]) + 1e-9
  );
}
function segmentsTouch(a, b, c, d) {
  const o1 = orient(a, b, c), o2 = orient(a, b, d), o3 = orient(c, d, a), o4 = orient(c, d, b);
  if (o1 !== o2 && o3 !== o4) return true;
  if (o1 === 0 && onSegment(a, b, c)) return true;
  if (o2 === 0 && onSegment(a, b, d)) return true;
  if (o3 === 0 && onSegment(c, d, a)) return true;
  if (o4 === 0 && onSegment(c, d, b)) return true;
  return false;
}

/** Pairs of walls that cross or touch each other (not counting neighbours that only share a corner). */
export function selfIntersections(corners, closed = true) {
  const n = corners.length;
  const walls = closed ? n : n - 1;
  const pairs = [];
  for (let i = 0; i < walls; i++) {
    for (let j = i + 1; j < walls; j++) {
      const adjacent = j === i + 1 || (closed && i === 0 && j === walls - 1);
      const [a, b] = [corners[i], corners[(i + 1) % n]];
      const [c, d] = [corners[j], corners[(j + 1) % n]];
      if (adjacent) {
        // neighbours share one corner; they only conflict if they overlap along a line
        const shared = j === i + 1 ? b : a;
        const other1 = j === i + 1 ? a : b;
        const other2 = j === i + 1 ? d : c;
        const overlap =
          orient(shared, other1, other2) === 0 &&
          (other1[0] - shared[0]) * (other2[0] - shared[0]) + (other1[1] - shared[1]) * (other2[1] - shared[1]) > 0;
        if (overlap) pairs.push([i, j]);
      } else if (segmentsTouch(a, b, c, d)) {
        pairs.push([i, j]);
      }
    }
  }
  return pairs;
}

// ---------- editing ----------

/**
 * Change the length of wall n. The wall's end corner slides along the wall.
 * With keepRightAngles, a next wall that meets this one at 90 degrees moves along with it,
 * so a rectangle stays a rectangle.
 * Returns { room } or { error }.
 */
export function setWallLength(room, n, length, keepRightAngles = true) {
  if (!Number.isFinite(length) || length <= 0) return { error: "A wall length must be a number above zero." };
  const count = room.corners.length;
  const [a, b] = wallEnds(room, n);
  const old = dist(a, b);
  if (old === 0) return { error: "This wall has no length yet. Move one of its corners first." };
  const u = [(b[0] - a[0]) / old, (b[1] - a[1]) / old];
  const delta = [u[0] * (length - old), u[1] * (length - old)];
  const corners = room.corners.map((c) => [...c]);
  const end = (n + 1) % count;
  const shift = (i) => { corners[i] = [round6(corners[i][0] + delta[0]), round6(corners[i][1] + delta[1])]; };
  shift(end);
  if (keepRightAngles && room.closed && count >= 4) {
    const nextEnd = (n + 2) % count;
    const next = [room.corners[nextEnd][0] - b[0], room.corners[nextEnd][1] - b[1]];
    const nextLen = Math.hypot(next[0], next[1]);
    if (nextLen > 0 && Math.abs(u[0] * next[0] + u[1] * next[1]) / nextLen < 1e-6) shift(nextEnd);
  }
  return { room: { ...room, corners } };
}

/** Next free id like P1, P2... (never reuses a live id). */
export function nextId(prefix, items) {
  const used = new Set(items.map((i) => i.id));
  let k = 1;
  while (used.has(`${prefix}${k}`)) k++;
  return `${prefix}${k}`;
}

/** Closest wall to a point, with the distance along it. Returns null if there are no walls. */
export function nearestWall(room, point, maxDist = Infinity) {
  let best = null;
  for (let n = 0; n < wallCount(room); n++) {
    const [a, b] = wallEnds(room, n);
    const len = dist(a, b);
    if (len === 0) continue;
    const t = ((point[0] - a[0]) * (b[0] - a[0]) + (point[1] - a[1]) * (b[1] - a[1])) / len;
    const clamped = Math.max(0, Math.min(len, t));
    const q = [a[0] + ((b[0] - a[0]) * clamped) / len, a[1] + ((b[1] - a[1]) * clamped) / len];
    const d = dist(point, q);
    if (d <= maxDist && (!best || d < best.distance)) best = { wall: n, along: clamped, distance: d, length: len };
  }
  return best;
}

/** A door or window centred where the user clicked, snapped to the grid and kept on its wall. */
export function openingAt(room, kind, point, maxDist) {
  const hit = nearestWall(room, point, maxDist);
  if (!hit) return null;
  const width = DEFAULTS[kind].width;
  const offset = Math.max(0, Math.min(hit.length - width, snap(hit.along - width / 2)));
  const list = kind === "door" ? room.doors : room.windows;
  const opening = { id: nextId(kind === "door" ? "D" : "W", list), wall: hit.wall, offset: round6(Math.max(0, offset)), width };
  if (kind === "door") opening.opens = DEFAULTS.door.opens;
  return opening;
}

// ---------- export / import ----------

/**
 * Put corners in the Phase 0 order (clockwise on screen, first corner top-left) and renumber
 * the walls of every door and window to match. Offsets are re-measured from each wall's new start.
 */
export function normalizeRoom(room) {
  const n = room.corners.length;
  if (n < 3) return room;
  let corners = room.corners.map((c) => [...c]);
  let doors = room.doors.map((d) => ({ ...d }));
  let windows = room.windows.map((w) => ({ ...w }));
  const lengths = (cs) => cs.map((_, i) => dist(cs[i], cs[(i + 1) % cs.length]));

  if (signedArea(corners) < 0) {                       // counter-clockwise: reverse, keeping corner 0 first
    const len = lengths(corners);
    const flip = (o) => ({ ...o, wall: (n - 1 - o.wall + n) % n, offset: round6(len[o.wall] - o.offset - o.width) });
    corners = [corners[0], ...corners.slice(1).reverse()];
    doors = doors.map(flip);
    windows = windows.map(flip);
  }
  let start = 0;                                       // top-left corner: smallest y, then smallest x
  corners.forEach((c, i) => {
    const s = corners[start];
    if (c[1] < s[1] - 1e-9 || (Math.abs(c[1] - s[1]) <= 1e-9 && c[0] < s[0] - 1e-9)) start = i;
  });
  if (start !== 0) {
    corners = [...corners.slice(start), ...corners.slice(0, start)];
    const move = (o) => ({ ...o, wall: (o.wall - start + n) % n });
    doors = doors.map(move);
    windows = windows.map(move);
  }
  return { ...room, corners, doors, windows };
}

const clean = (v) => round6(v);

/** The exact Phase 0 JSON object (key order unit, corners, pillars, doors, windows). */
export function toRoomJson(room) {
  const r = normalizeRoom(room);
  return {
    unit: "ft",
    corners: r.corners.map(([x, y]) => [clean(x), clean(y)]),
    pillars: r.pillars.map((p) => ({ id: p.id, x: clean(p.x), y: clean(p.y), width: clean(p.width), depth: clean(p.depth), height: clean(p.height) })),
    doors: r.doors.map((d) => ({ id: d.id, wall: d.wall, offset: clean(d.offset), width: clean(d.width), opens: d.opens === "outside" ? "outside" : "inside" })),
    windows: r.windows.map((w) => ({ id: w.id, wall: w.wall, offset: clean(w.offset), width: clean(w.width) })),
  };
}

export function toRoomText(room) {
  return JSON.stringify(toRoomJson(room), null, 2) + "\n";
}

const isNum = (v) => typeof v === "number" && Number.isFinite(v);

/** Read a room file's text. Returns { room } or { errors: [plain sentences] }. */
export function fromRoomText(text) {
  let data;
  try {
    data = JSON.parse(text);
  } catch (e) {
    return { errors: [`That file is not valid JSON (${e.message}).`] };
  }
  const errors = [];
  if (!data || typeof data !== "object" || Array.isArray(data)) return { errors: ["The file must contain one room object."] };
  if (data.unit && data.unit !== "ft") errors.push(`The editor works in feet, but this room uses "${data.unit}".`);
  if (!Array.isArray(data.corners) || data.corners.length < 3 ||
      !data.corners.every((c) => Array.isArray(c) && c.length === 2 && c.every(isNum))) {
    errors.push('The file needs "corners": a list of at least 3 [x, y] pairs.');
  }
  const list = (key, fields) => {
    const items = data[key] ?? [];
    if (!Array.isArray(items)) { errors.push(`"${key}" must be a list.`); return []; }
    items.forEach((it, i) => {
      if (!it || typeof it.id !== "string" || !fields.every((f) => isNum(it[f]))) {
        errors.push(`Entry ${i + 1} of "${key}" needs an id and numbers for ${fields.join(", ")}.`);
      }
    });
    return items;
  };
  const pillars = list("pillars", ["x", "y", "width", "depth", "height"]);
  const doors = list("doors", ["wall", "offset", "width"]);
  const windows = list("windows", ["wall", "offset", "width"]);
  if (errors.length) return { errors };
  return {
    room: {
      unit: "ft", closed: true,
      corners: data.corners.map(([x, y]) => [x, y]),
      pillars: pillars.map((p) => ({ id: p.id, x: p.x, y: p.y, width: p.width, depth: p.depth, height: p.height })),
      doors: doors.map((d) => ({ id: d.id, wall: d.wall, offset: d.offset, width: d.width, opens: d.opens === "outside" ? "outside" : "inside" })),
      windows: windows.map((w) => ({ id: w.id, wall: w.wall, offset: w.offset, width: w.width })),
    },
  };
}
