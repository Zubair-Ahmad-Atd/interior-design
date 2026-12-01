// Pure helpers for editing a layout by hand (Phase 3). No React, no canvas: tested with `npm test`.
// An item is { id, type, x, y, rotation }. x and y are the CENTRE of the item, in feet.
// The checker on the backend decides whether a layout is valid; nothing here tries to.

export const STEP_FT = 0.5;          // items snap to half a foot while dragging
export const MAX_HISTORY = 50;       // undo steps kept

const round6 = (v) => Math.round(v * 1e6) / 1e6 + 0;
export const snapFt = (v, step = STEP_FT) => round6(Math.round(v / step) * step);

// The prefix used for new ids, the same words the planner uses (desk1, cabin1, ...).
export const ID_PREFIX = {
  team_desk: "desk", manager_cabin: "cabin", reception_desk: "reception", meeting_table: "meeting", sofa: "sofa",
};

export function nextItemId(type, items) {
  const prefix = ID_PREFIX[type] || "item";
  const used = new Set(items.map((i) => i.id));
  let k = 1;
  while (used.has(`${prefix}${k}`)) k++;
  return `${prefix}${k}`;
}

// ---------- history (undo and redo) ----------

export function newHistory(items = []) {
  return { past: [], present: items, future: [] };
}

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// Record a new layout. Nothing is recorded when nothing changed. Redo is cleared.
export function commitHistory(history, items) {
  if (same(history.present, items)) return history;
  return { past: [...history.past, history.present].slice(-MAX_HISTORY), present: items, future: [] };
}

export function undoHistory(history) {
  if (history.past.length === 0) return history;
  const past = history.past.slice(0, -1);
  return { past, present: history.past[history.past.length - 1], future: [history.present, ...history.future] };
}

export function redoHistory(history) {
  if (history.future.length === 0) return history;
  const [next, ...future] = history.future;
  return { past: [...history.past, history.present].slice(-MAX_HISTORY), present: next, future };
}

// ---------- editing ----------

export function moveItem(items, id, x, y) {
  return items.map((i) => (i.id === id ? { ...i, x: snapFt(x), y: snapFt(y) } : i));
}

export function rotateItem(items, id) {
  return items.map((i) => (i.id === id ? { ...i, rotation: ((i.rotation || 0) + 90) % 360 } : i));
}

export function removeItem(items, id) {
  return items.filter((i) => i.id !== id);
}

export function replaceItem(items, item) {
  return items.map((i) => (i.id === item.id ? item : i));
}

// Add a new item at (x, y). Returns { items, id }.
export function addItem(items, type, x, y) {
  const id = nextItemId(type, items);
  return { items: [...items, { id, type, x: snapFt(x), y: snapFt(y), rotation: 0 }], id };
}

// ---------- sizes ----------

// The size an item covers on the floor: width and depth swap at 90 and 270 degrees.
export function itemSize(item, catalogItems) {
  const entry = catalogItems.find((c) => c.type === item.type);
  if (!entry) return { w: 2, h: 2 };
  const turned = (item.rotation || 0) % 180 === 90;
  return turned ? { w: entry.depth_ft, h: entry.width_ft } : { w: entry.width_ft, h: entry.depth_ft };
}

// ---------- problems ----------

// Messages that mention one item, for the side panel.
export function problemsFor(check, id) {
  return check ? check.problems.filter((p) => p.item_ids.includes(id)).map((p) => p.message) : [];
}

// Centre of the room's bounding box, snapped: where a newly added item first appears.
export function roomCentre(corners) {
  const xs = corners.map((c) => c[0]), ys = corners.map((c) => c[1]);
  return [snapFt((Math.min(...xs) + Math.max(...xs)) / 2), snapFt((Math.min(...ys) + Math.max(...ys)) / 2)];
}
