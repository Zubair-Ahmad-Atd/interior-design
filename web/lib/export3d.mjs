// Small rules for the 3D downloads (Phase 7). Plain code, tested with `npm test`.

export const FT_TO_M = 0.3048;          // 1 foot in metres: GLB viewers expect metres

const two = (n) => String(n).padStart(2, "0");

// "2026-12-02" from the computer's own calendar date (not UTC), so the name matches what the person sees.
export function dateStamp(date = new Date()) {
  return `${date.getFullYear()}-${two(date.getMonth() + 1)}-${two(date.getDate())}`;
}

// interior-3d-2026-12-02.glb
export function exportFileName(extension, date = new Date()) {
  return `interior-3d-${dateStamp(date)}.${extension}`;
}

// The size of the room in metres, from its size in feet.
export const feetToMetres = (ft) => Math.round(ft * FT_TO_M * 1000) / 1000;
