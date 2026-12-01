// Edge-to-edge distance between two items (Phase 4). Pure functions, tested with `npm test`.
// Items are axis-aligned boxes (rotation is 0/90/180/270), so the nearest points have a simple formula.
// The unit test compares this with the Shapely distance the backend checker uses.

import { itemSize } from "./layout.mjs";

export const MIN_GAP_FT = 3.0;          // same number as MIN_GAP_FT in checker.py

const round6 = (v) => Math.round(v * 1e6) / 1e6 + 0;

// The box an item covers: { x0, y0, x1, y1 } in feet.
export function rectOf(item, catalogItems) {
  const { w, h } = itemSize(item, catalogItems);
  return { x0: item.x - w / 2, y0: item.y - h / 2, x1: item.x + w / 2, y1: item.y + h / 2 };
}

// Along one axis: the nearest pair of coordinates between [a0,a1] and [b0,b1].
function nearestOnAxis(a0, a1, b0, b1) {
  if (a1 < b0) return [a1, b0];            // a is before b
  if (b1 < a0) return [a0, b1];            // b is before a
  const lo = Math.max(a0, b0), hi = Math.min(a1, b1);   // they overlap: any shared coordinate works
  const mid = (lo + hi) / 2;
  return [mid, mid];
}

// Distance between two boxes, edge to edge, with the two nearest points.
// Touching boxes give 0; overlapping boxes also give 0 (the checker reports the overlap separately).
export function rectGap(a, b) {
  const [ax, bx] = nearestOnAxis(a.x0, a.x1, b.x0, b.x1);
  const [ay, by] = nearestOnAxis(a.y0, a.y1, b.y0, b.y1);
  return { distance: round6(Math.hypot(bx - ax, by - ay)), from: [ax, ay], to: [bx, by] };
}

// Measure two placed items. Returns { distance, from, to, enough } or null when an item is missing.
export function measureItems(items, idA, idB, catalogItems) {
  const a = items.find((i) => i.id === idA), b = items.find((i) => i.id === idB);
  if (!a || !b) return null;
  const gap = rectGap(rectOf(a, catalogItems), rectOf(b, catalogItems));
  return { ...gap, enough: gap.distance >= MIN_GAP_FT - 1e-9 };
}

// "6 x 3 ft": whole numbers stay whole, others keep one or two decimals.
export function fmtFt(v) {
  return Number.isInteger(v) ? String(v) : String(Math.round(v * 100) / 100);
}
export const sizeLabel = (w, h) => `${fmtFt(w)} x ${fmtFt(h)} ft`;
export const distanceLabel = (d) => `${d.toFixed(1)} ft`;
