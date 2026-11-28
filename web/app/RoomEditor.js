"use client";

// Room canvas (Phase 7). Loaded with next/dynamic and ssr: false, because Konva needs the browser.
// All geometry lives in ../lib/room.mjs (tested with `npm test`); this file only draws and handles clicks.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Circle, Label, Layer, Line, Rect, Shape, Stage, Tag, Text } from "react-konva";
import {
  DEFAULTS, dist, emptyRoom, fromRoomText, inwardNormal, nextId, normalizeRoom, openingAt,
  round6, selfIntersections, setWallLength, snap, toRoomText, wallCount, wallEnds, wallLength,
} from "../lib/room.mjs";

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
const PAD = 36;                      // blank border around the drawing, in pixels
const ZOOMS = [6, 8, 10, 12, 14, 16, 20, 24, 28];
const BASE_WORLD = { w: 60, h: 40 };  // the drawing area is at least this many feet
const CLOSE_DISTANCE_FT = 0.75;      // clicking this close to the first corner closes the shape
const C = {                          // canvas colours (the canvas is always light)
  bg: "#ffffff", gridMinor: "#eef0f4", gridMajor: "#d3d8e0", ink: "#1d2330", muted: "#5d6677",
  accent: "#2456d6", bad: "#c62828", floor: "rgba(36, 86, 214, 0.07)", pillar: "#6b7280",
  door: "#d98a00", window: "#1e9bd7",
};
const fmt = (v) => String(Math.round(v * 100) / 100);

// ---------- small pieces ----------

function NumberField({ label, value, onCommit, unit = "ft", id }) {
  const [text, setText] = useState(String(value));
  useEffect(() => setText(String(value)), [value]);
  const commit = () => {
    const v = Number(text);
    if (text.trim() !== "" && Number.isFinite(v)) {
      if (v !== value) onCommit(v);
    } else {
      setText(String(value));
    }
  };
  return (
    <label className="field" htmlFor={id}>
      <span>{label}{unit ? ` (${unit})` : ""}</span>
      <input id={id} inputMode="decimal" value={text} onChange={(e) => setText(e.target.value)}
        onBlur={commit} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); commit(); } }} />
    </label>
  );
}

function ToolButton({ active, onClick, children, ...rest }) {
  return (
    <button type="button" className={active ? "tool active" : "tool"} aria-pressed={!!active} onClick={onClick} {...rest}>
      {children}
    </button>
  );
}

// ---------- the editor ----------

export default function RoomEditor({ onRoomReady }) {
  const [room, setRoom] = useState(emptyRoom());
  const [history, setHistory] = useState([]);
  const [tool, setTool] = useState("draw");
  const [selection, setSelection] = useState(null);      // { kind, index }
  const [cursor, setCursor] = useState(null);             // snapped pointer position in feet
  const [manualScale, setManualScale] = useState(null); // pixels per foot chosen with + / -; null = fit the width
  const [boxWidth, setBoxWidth] = useState(720);          // width of the canvas area, measured
  const [keepRight, setKeepRight] = useState(true);
  const [status, setStatus] = useState({ state: "idle", errors: [], text: null, area: null });
  const [notice, setNotice] = useState("");               // small message under the toolbar
  const [wallError, setWallError] = useState("");
  const stageRef = useRef(null);
  const fileRef = useRef(null);
  const wrapRef = useRef(null);

  // measure the canvas area so the drawing fits it
  useEffect(() => {
    const el = wrapRef.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver(() => setBoxWidth(el.clientWidth));
    ro.observe(el);
    setBoxWidth(el.clientWidth);
    return () => ro.disconnect();
  }, []);

  // ----- derived -----
  const world = useMemo(() => {
    const xs = room.corners.map((c) => c[0]), ys = room.corners.map((c) => c[1]);
    const w = Math.max(BASE_WORLD.w, Math.ceil((Math.max(0, ...xs) + 10) / 5) * 5);
    const h = Math.max(BASE_WORLD.h, Math.ceil((Math.max(0, ...ys) + 10) / 5) * 5);
    return { w, h };
  }, [room.corners]);
  const fitScale = (worldWidth) => {
    const fits = ZOOMS.filter((z) => PAD * 2 + worldWidth * z <= boxWidth);
    return fits.length ? fits[fits.length - 1] : ZOOMS[0];
  };
  const scale = manualScale ?? fitScale(BASE_WORLD.w);
  const zoomBy = (step) => {
    const i = ZOOMS.indexOf(scale);
    const at = i === -1 ? ZOOMS.findIndex((z) => z >= scale) : i;
    setManualScale(ZOOMS[Math.min(ZOOMS.length - 1, Math.max(0, at + step))]);
  };
  const px = (ft) => PAD + ft * scale;
  const toFt = (p) => (p - PAD) / scale;
  const crossings = useMemo(() => (room.corners.length >= 3 ? selfIntersections(room.corners, room.closed) : []), [room]);
  const crossingWalls = useMemo(() => new Set(crossings.flat()), [crossings]);
  const currentText = useMemo(() => (room.closed ? toRoomText(room) : null), [room]);
  const validNow = status.state === "valid" && status.text === currentText;
  const walls = wallCount(room);

  // ----- changing the room -----
  const commit = useCallback((next, keepSelection = true) => {
    setHistory((h) => [...h.slice(-49), room]);
    setRoom(next);
    setNotice("");
    setWallError("");
    if (!keepSelection) setSelection(null);
  }, [room]);

  const undo = useCallback(() => {
    if (history.length === 0) return;
    setRoom(history[history.length - 1]);
    setHistory(history.slice(0, -1));
    setSelection(null);
    setNotice("");
  }, [history]);

  const clearAll = () => { commit(emptyRoom(), false); setTool("draw"); };

  const closeShape = useCallback((corners) => {
    if (corners.length < 3) return;
    const closed = normalizeRoom({ ...room, corners, closed: true });
    commit(closed, false);
    setTool("select");
    setNotice("Shape closed. Click a wall to type its length, or add pillars, doors and windows.");
  }, [room, commit]);

  const removeSelected = useCallback(() => {
    if (!selection) return;
    const { kind, index } = selection;
    if (kind === "corner") {
      if (room.corners.length <= 3 && room.closed) { setNotice("A room needs at least 3 corners."); return; }
      const corners = room.corners.filter((_, i) => i !== index);
      commit({ ...room, corners, doors: [], windows: [] }, false);
      if (room.doors.length || room.windows.length) setNotice("Doors and windows were removed because the walls changed. Add them again.");
      return;
    }
    const key = kind === "pillar" ? "pillars" : kind === "door" ? "doors" : kind === "window" ? "windows" : null;
    if (key) commit({ ...room, [key]: room[key].filter((_, i) => i !== index) }, false);
  }, [selection, room, commit]);

  const updateItem = (kind, index, patch) => {
    const key = kind === "pillar" ? "pillars" : kind === "door" ? "doors" : "windows";
    commit({ ...room, [key]: room[key].map((it, i) => (i === index ? { ...it, ...patch } : it)) });
  };

  // ----- keyboard -----
  useEffect(() => {
    const onKey = (e) => {
      const tag = (e.target && e.target.tagName) || "";
      if (["INPUT", "TEXTAREA", "SELECT"].includes(tag)) return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") { e.preventDefault(); undo(); }
      else if (e.key === "Delete" || e.key === "Backspace") { if (selection) { e.preventDefault(); removeSelected(); } }
      else if (e.key === "Escape") { setSelection(null); if (room.closed) setTool("select"); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [undo, removeSelected, selection, room.closed]);

  // ----- pointer -----
  const pointerFt = () => {
    const pos = stageRef.current && stageRef.current.getPointerPosition();
    return pos ? [toFt(pos.x), toFt(pos.y)] : null;
  };
  const clampSnap = (p) => [snap(Math.min(Math.max(p[0], 0), world.w)), snap(Math.min(Math.max(p[1], 0), world.h))];

  const onMove = () => { const p = pointerFt(); if (p) setCursor(clampSnap(p)); };

  const onStageClick = () => {
    const raw = pointerFt();
    if (!raw) return;
    const at = clampSnap(raw);
    setNotice("");
    if (tool === "draw" && !room.closed) {
      const first = room.corners[0], last = room.corners[room.corners.length - 1];
      if (room.corners.length >= 3 && dist(at, first) <= CLOSE_DISTANCE_FT) return closeShape(room.corners);
      if (last && last[0] === at[0] && last[1] === at[1]) return;
      commit({ ...room, corners: [...room.corners, at] });
      setSelection(null);
    } else if (tool === "pillar") {
      if (!room.closed) return setNotice("Draw and close the outline first.");
      const pillar = { id: nextId("P", room.pillars), x: at[0], y: at[1], ...DEFAULTS.pillar };
      commit({ ...room, pillars: [...room.pillars, pillar] });
      setSelection({ kind: "pillar", index: room.pillars.length });
      setTool("select");
    } else if (tool === "door" || tool === "window") {
      if (!room.closed) return setNotice("Draw and close the outline first.");
      const opening = openingAt(room, tool, raw, 14 / scale + 0.5);
      if (!opening) return setNotice(`Click on a wall to attach the ${tool}.`);
      const key = tool === "door" ? "doors" : "windows";
      commit({ ...room, [key]: [...room[key], opening] });
      setSelection({ kind: tool, index: room[key].length });
      setTool("select");
    } else if (tool === "select") {
      setSelection(null);
    }
  };

  const select = (e, sel) => {
    if (tool !== "select") return;
    e.cancelBubble = true;
    setSelection(sel);
    setWallError("");
  };

  // dragging snaps to the grid
  const snapDrag = (pos) => ({
    x: px(Math.min(Math.max(snap(toFt(pos.x)), 0), world.w)),
    y: px(Math.min(Math.max(snap(toFt(pos.y)), 0), world.h)),
  });
  const dragCorner = (i) => (e) => {
    const p = [round6(toFt(e.target.x())), round6(toFt(e.target.y()))];
    setRoom((r) => ({ ...r, corners: r.corners.map((c, k) => (k === i ? p : c)) }));
  };
  const dragPillar = (i) => (e) => {
    const p = [round6(toFt(e.target.x())), round6(toFt(e.target.y()))];
    setRoom((r) => ({ ...r, pillars: r.pillars.map((q, k) => (k === i ? { ...q, x: p[0], y: p[1] } : q)) }));
  };
  const startDrag = () => setHistory((h) => [...h.slice(-49), room]);

  // ----- Done / export / import -----
  const runDone = useCallback(async (candidate) => {
    if (!candidate.closed || candidate.corners.length < 3) {
      setStatus({ state: "invalid", text: null, area: null,
        errors: ["Finish the outline first: click the first corner again (or press Close shape)."] });
      return;
    }
    const normalized = normalizeRoom(candidate);
    const text = toRoomText(normalized);
    setStatus({ state: "checking", errors: [], text: null, area: null });
    let data;
    try {
      const response = await fetch(`${API}/room/validate`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ room_json: text }),
      });
      data = await response.json();
    } catch {
      setStatus({ state: "invalid", text: null, area: null,
        errors: [`Cannot reach the backend at ${API}. Start it first (see the README).`] });
      return;
    }
    if (JSON.stringify(normalized) !== JSON.stringify(candidate)) { setHistory((h) => [...h.slice(-49), candidate]); setRoom(normalized); }
    if (data.valid) {
      setStatus({ state: "valid", errors: [], text, area: data.area_sqft });
      if (onRoomReady) onRoomReady(text, data);
    } else {
      setStatus({ state: "invalid", errors: data.errors || ["The room did not pass validation."], text: null, area: null });
    }
  }, [onRoomReady]);

  const download = () => {
    if (!validNow) return;
    const url = URL.createObjectURL(new Blob([currentText], { type: "application/json" }));
    const link = document.createElement("a");
    link.href = url; link.download = "room.json"; link.click();
    URL.revokeObjectURL(url);
  };

  const importFile = async (e) => {
    const file = e.target.files && e.target.files[0];
    e.target.value = "";
    if (!file) return;
    const result = fromRoomText(await file.text());
    if (result.errors) { setStatus({ state: "invalid", text: null, area: null, errors: result.errors }); return; }
    commit(result.room, false);
    setTool("select");
    const maxX = Math.max(...result.room.corners.map((c) => c[0]));
    setManualScale(fitScale(Math.max(BASE_WORLD.w, Math.ceil((maxX + 10) / 5) * 5)));
    setNotice(`Loaded ${file.name}.`);
    runDone(result.room);
  };

  // ----- what the side panel edits -----
  const selected = selection && (
    selection.kind === "corner" ? room.corners[selection.index]
    : selection.kind === "wall" ? (selection.index < walls ? true : null)
    : selection.kind === "pillar" ? room.pillars[selection.index]
    : selection.kind === "door" ? room.doors[selection.index]
    : room.windows[selection.index]);

  const applyWallLength = (n, length) => {
    const result = setWallLength(room, n, length, keepRight);
    if (result.error) { setWallError(result.error); return; }
    commit(result.room);
  };

  // ----- drawing helpers -----
  const wallPoints = (n) => {
    const [a, b] = wallEnds(room, n);
    return [px(a[0]), px(a[1]), px(b[0]), px(b[1])];
  };
  const labelFor = (n) => {
    const [a, b] = wallEnds(room, n);
    const len = dist(a, b);
    if (len === 0) return null;
    const u = [(b[0] - a[0]) / len, (b[1] - a[1]) / len];
    const out = room.closed ? inwardNormal(room, n).map((v) => -v) : [-u[1], u[0]];
    const text = `${fmt(len)} ft`;
    return { x: px((a[0] + b[0]) / 2) + out[0] * 19, y: px((a[1] + b[1]) / 2) + out[1] * 19, text, w: text.length * 6.6 + 6 };
  };
  const openingGeometry = (o, isDoor) => {
    if (!room.closed || o.wall < 0 || o.wall >= walls) return null;
    const [a, b] = wallEnds(room, o.wall);
    const len = dist(a, b);
    if (len === 0) return null;
    const u = [(b[0] - a[0]) / len, (b[1] - a[1]) / len];
    const p0 = [a[0] + u[0] * o.offset, a[1] + u[1] * o.offset];
    const p1 = [a[0] + u[0] * (o.offset + o.width), a[1] + u[1] * (o.offset + o.width)];
    const geo = { p0, p1, mid: [(p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2] };
    if (isDoor) {
      const sign = o.opens === "outside" ? -1 : 1;
      const n = inwardNormal(room, o.wall).map((v) => v * sign);
      geo.swing = [];
      for (let k = 0; k <= 12; k++) {
        const t = (Math.PI / 2) * (k / 12);
        const x = p0[0] + o.width * (Math.cos(t) * u[0] + Math.sin(t) * n[0]);
        const y = p0[1] + o.width * (Math.cos(t) * u[1] + Math.sin(t) * n[1]);
        geo.swing.push(px(x), px(y));
      }
      geo.leaf = [px(p0[0]), px(p0[1]), px(p0[0] + n[0] * o.width), px(p0[1] + n[1] * o.width)];
    }
    return geo;
  };

  const stageW = PAD * 2 + world.w * scale, stageH = PAD * 2 + world.h * scale;
  const interactive = tool === "select";
  const drawing = tool === "draw" && !room.closed;
  const lastCorner = room.corners[room.corners.length - 1];
  const nearFirst = drawing && room.corners.length >= 3 && cursor && dist(cursor, room.corners[0]) <= CLOSE_DISTANCE_FT;
  const hasShape = room.corners.length >= 3;

  const selectedWall = selection && selection.kind === "wall" && selection.index < walls ? selection.index : null;

  return (
    <div className="editor">
      <div className="toolbar" role="toolbar" aria-label="Room drawing tools">
        <ToolButton active={tool === "draw"} onClick={() => setTool("draw")} disabled={room.closed} data-testid="tool-draw">Draw outline</ToolButton>
        <ToolButton active={tool === "select"} onClick={() => setTool("select")} data-testid="tool-select">Select / edit</ToolButton>
        <ToolButton active={tool === "pillar"} onClick={() => setTool("pillar")} disabled={!room.closed} data-testid="tool-pillar">Pillar</ToolButton>
        <ToolButton active={tool === "door"} onClick={() => setTool("door")} disabled={!room.closed} data-testid="tool-door">Door</ToolButton>
        <ToolButton active={tool === "window"} onClick={() => setTool("window")} disabled={!room.closed} data-testid="tool-window">Window</ToolButton>
        <span className="sep" aria-hidden="true" />
        <button type="button" onClick={() => closeShape(room.corners)} disabled={room.closed || room.corners.length < 3} data-testid="close-shape">Close shape</button>
        <button type="button" onClick={undo} disabled={history.length === 0} data-testid="undo">Undo</button>
        <button type="button" onClick={clearAll} disabled={room.corners.length === 0} data-testid="clear">Clear</button>
        <span className="sep" aria-hidden="true" />
        <button type="button" onClick={() => zoomBy(-1)} aria-label="Zoom out" data-testid="zoom-out">−</button>
        <button type="button" onClick={() => zoomBy(1)} aria-label="Zoom in" data-testid="zoom-in">+</button>
        <button type="button" onClick={() => setManualScale(null)} disabled={manualScale === null} data-testid="zoom-fit">Fit</button>
        <span className="sep" aria-hidden="true" />
        <button type="button" className="primary" onClick={() => runDone(room)} disabled={status.state === "checking"} data-testid="done">
          {status.state === "checking" ? "Checking…" : "Done"}
        </button>
        <button type="button" onClick={download} disabled={!validNow} data-testid="export"
          title={validNow ? "Save room.json" : "Press Done first. The room must pass validation before it can be exported."}>
          Export JSON
        </button>
        <button type="button" onClick={() => fileRef.current && fileRef.current.click()} data-testid="import">Import room file</button>
        <input ref={fileRef} type="file" accept=".json,application/json" onChange={importFile} hidden data-testid="import-input" />
      </div>

      <p className="hint" role="status" data-testid="hint">
        {notice || (
          tool === "draw" && !room.closed
            ? (room.corners.length < 3
              ? "Click on the grid to add corners, clockwise or not. Corners snap to a 0.5 ft grid."
              : "Keep clicking to add corners. Click the first corner again, or press Close shape, to finish.")
            : tool === "pillar" ? "Click inside the room to place a pillar."
            : tool === "door" ? "Click a wall to attach a door."
            : tool === "window" ? "Click a wall to attach a window."
            : "Click a wall, corner, pillar, door or window to edit it. Drag corners and pillars to move them."
        )}
      </p>

      <div className="editor-body">
        <div ref={wrapRef} className="canvas-wrap" data-testid="room-canvas" data-scale={scale} data-pad={PAD}
          data-corners={room.corners.length} data-closed={room.closed ? "yes" : "no"}>
          <Stage ref={stageRef} width={stageW} height={stageH} onMouseMove={onMove} onMouseLeave={() => setCursor(null)}
            onClick={onStageClick} onTap={onStageClick} style={{ cursor: tool === "select" ? "default" : "crosshair" }}>
            <Layer listening={false}>
              <Rect x={0} y={0} width={stageW} height={stageH} fill={C.bg} />
              <Shape sceneFunc={(ctx, shape) => {
                ctx.beginPath();
                for (let x = 0; x <= world.w; x++) if (x % 5) { ctx.moveTo(px(x), px(0)); ctx.lineTo(px(x), px(world.h)); }
                for (let y = 0; y <= world.h; y++) if (y % 5) { ctx.moveTo(px(0), px(y)); ctx.lineTo(px(world.w), px(y)); }
                ctx.fillStrokeShape(shape);
              }} stroke={C.gridMinor} strokeWidth={1} />
              <Shape sceneFunc={(ctx, shape) => {
                ctx.beginPath();
                for (let x = 0; x <= world.w; x += 5) { ctx.moveTo(px(x), px(0)); ctx.lineTo(px(x), px(world.h)); }
                for (let y = 0; y <= world.h; y += 5) { ctx.moveTo(px(0), px(y)); ctx.lineTo(px(world.w), px(y)); }
                ctx.fillStrokeShape(shape);
              }} stroke={C.gridMajor} strokeWidth={1} />
              {Array.from({ length: Math.floor(world.w / 5) + 1 }, (_, k) => (
                <Text key={`gx${k}`} x={px(k * 5) - 8} y={0} width={16} align="center" text={String(k * 5)} fontSize={10} fill={C.muted} />
              ))}
              {Array.from({ length: Math.floor(world.h / 5) }, (_, k) => (
                <Text key={`gy${k + 1}`} x={2} y={px((k + 1) * 5) - 5} text={String((k + 1) * 5)} fontSize={10} fill={C.muted} />
              ))}
              {room.closed && hasShape && (
                <Line points={room.corners.flatMap((c) => [px(c[0]), px(c[1])])} closed fill={C.floor} />
              )}
            </Layer>

            <Layer>
              {/* walls */}
              {Array.from({ length: walls }, (_, n) => (
                <Line key={`w${n}`} points={wallPoints(n)} lineCap="round"
                  stroke={crossingWalls.has(n) ? C.bad : selectedWall === n ? C.accent : C.ink}
                  strokeWidth={selectedWall === n ? 6 : 4} hitStrokeWidth={16} listening={interactive}
                  onClick={(e) => select(e, { kind: "wall", index: n })} onTap={(e) => select(e, { kind: "wall", index: n })} />
              ))}

              {/* windows and doors sit on their walls */}
              {room.windows.map((w, i) => {
                const g = openingGeometry(w, false);
                if (!g) return null;
                const on = selection && selection.kind === "window" && selection.index === i;
                return (
                  <Line key={`win${i}`} points={[px(g.p0[0]), px(g.p0[1]), px(g.p1[0]), px(g.p1[1])]} stroke={on ? C.accent : C.window}
                    strokeWidth={on ? 9 : 7} lineCap="butt" hitStrokeWidth={16} listening={interactive}
                    onClick={(e) => select(e, { kind: "window", index: i })} onTap={(e) => select(e, { kind: "window", index: i })} />
                );
              })}
              {room.doors.map((d, i) => {
                const g = openingGeometry(d, true);
                if (!g) return null;
                const on = selection && selection.kind === "door" && selection.index === i;
                return (
                  <Line key={`door${i}`} points={[px(g.p0[0]), px(g.p0[1]), px(g.p1[0]), px(g.p1[1])]} stroke={on ? C.accent : C.door}
                    strokeWidth={on ? 9 : 7} lineCap="butt" hitStrokeWidth={16} listening={interactive}
                    onClick={(e) => select(e, { kind: "door", index: i })} onTap={(e) => select(e, { kind: "door", index: i })} />
                );
              })}
              {room.doors.map((d, i) => {
                const g = openingGeometry(d, true);
                return g ? (
                  <Line key={`swing${i}`} points={g.swing} stroke={C.door} strokeWidth={1} dash={[4, 3]} listening={false} />
                ) : null;
              })}
              {room.doors.map((d, i) => {
                const g = openingGeometry(d, true);
                return g ? <Line key={`leaf${i}`} points={g.leaf} stroke={C.door} strokeWidth={2} listening={false} /> : null;
              })}

              {/* pillars */}
              {room.pillars.map((p, i) => {
                const on = selection && selection.kind === "pillar" && selection.index === i;
                return (
                  <Rect key={`pil${i}`} x={px(p.x)} y={px(p.y)} width={p.width * scale} height={p.depth * scale}
                    offsetX={(p.width * scale) / 2} offsetY={(p.depth * scale) / 2} fill={C.pillar}
                    stroke={on ? C.accent : C.ink} strokeWidth={on ? 3 : 1} listening={interactive}
                    draggable={interactive} dragBoundFunc={snapDrag} onDragStart={startDrag} onDragMove={dragPillar(i)}
                    onClick={(e) => select(e, { kind: "pillar", index: i })} onTap={(e) => select(e, { kind: "pillar", index: i })} />
                );
              })}
              {room.pillars.map((p, i) => (
                <Text key={`pl${i}`} x={px(p.x) - 12} y={px(p.y) - 6} width={24} align="center" text={p.id} fontSize={10} fill="#ffffff" listening={false} />
              ))}

              {/* wall lengths */}
              {Array.from({ length: walls }, (_, n) => {
                const l = labelFor(n);
                return l ? (
                  <Label key={`len${n}`} x={l.x - l.w / 2} y={l.y - 9} listening={false}>
                    <Tag fill="#ffffff" opacity={0.9} cornerRadius={3} />
                    <Text text={l.text} fontSize={12} padding={2} fontStyle={selectedWall === n ? "bold" : "normal"}
                      fill={crossingWalls.has(n) ? C.bad : C.ink} />
                  </Label>
                ) : null;
              })}

              {/* the line being drawn */}
              {drawing && lastCorner && cursor && (
                <>
                  <Line points={[px(lastCorner[0]), px(lastCorner[1]), px(cursor[0]), px(cursor[1])]} stroke={C.accent}
                    dash={[6, 4]} strokeWidth={2} listening={false} />
                  <Text x={px(cursor[0]) + 10} y={px(cursor[1]) + 8} fontSize={12} fill={C.accent} listening={false}
                    text={nearFirst ? "click to close" : `${fmt(dist(lastCorner, cursor))} ft`} />
                </>
              )}
              {tool === "pillar" && cursor && (
                <Rect x={px(cursor[0])} y={px(cursor[1])} width={DEFAULTS.pillar.width * scale} height={DEFAULTS.pillar.depth * scale}
                  offsetX={(DEFAULTS.pillar.width * scale) / 2} offsetY={(DEFAULTS.pillar.depth * scale) / 2}
                  fill={C.pillar} opacity={0.4} listening={false} />
              )}
              {drawing && cursor && <Circle x={px(cursor[0])} y={px(cursor[1])} radius={3} fill={C.accent} listening={false} />}

              {/* corner handles on top */}
              {room.corners.map((c, i) => {
                const on = selection && selection.kind === "corner" && selection.index === i;
                return (
                  <Circle key={`c${i}`} x={px(c[0])} y={px(c[1])} radius={on ? 8 : 6}
                    fill={on ? C.accent : i === 0 && drawing ? (nearFirst ? C.accent : "#ffd54a") : "#ffffff"}
                    stroke={C.ink} strokeWidth={2} hitStrokeWidth={10} listening={interactive}
                    draggable={interactive} dragBoundFunc={snapDrag} onDragStart={startDrag} onDragMove={dragCorner(i)}
                    onClick={(e) => select(e, { kind: "corner", index: i })} onTap={(e) => select(e, { kind: "corner", index: i })} />
                );
              })}
            </Layer>
          </Stage>
        </div>

        <aside className="panel" aria-label="Details" data-testid="panel">
          {/* ----- results of Done ----- */}
          {status.state === "valid" && (
            <div className="box ok" role="status" data-testid="status-valid">
              <strong>The room is valid.</strong> Floor area {status.area} sq ft. It is now the room used in step 2
              {validNow ? ", and you can export it." : ". You changed it since; press Done again to export."}
            </div>
          )}
          {status.state === "invalid" && (
            <div className="box error" role="alert" data-testid="status-errors">
              <strong>Fix this before the room can be used:</strong>
              <ul>{status.errors.map((m, i) => <li key={i}>{m}</li>)}</ul>
            </div>
          )}
          {crossings.length > 0 && (
            <div className="box error" role="alert" data-testid="crossing-warning">
              <strong>The outline crosses itself.</strong> Walls {crossings.map(([a, b]) => `${a} and ${b}`).join("; ")} cross
              (drawn in red). Move a corner, or press Undo.
            </div>
          )}

          {/* ----- the selected thing ----- */}
          {selection && selected && selection.kind === "wall" && (
            <section data-testid="panel-wall">
              <h3>Wall {selection.index}</h3>
              <p className="sub">From corner {selection.index} to corner {(selection.index + 1) % room.corners.length}.</p>
              <NumberField id="wall-length" label="Length" value={round6(wallLength(room, selection.index))}
                onCommit={(v) => applyWallLength(selection.index, v)} />
              <label className="check">
                <input type="checkbox" checked={keepRight} onChange={(e) => setKeepRight(e.target.checked)} />
                Keep right angles (move the next wall along)
              </label>
              {wallError && <p className="error-text" role="alert">{wallError}</p>}
              <p className="sub">Type a number and press Enter. The far end of the wall moves; the other end stays.</p>
            </section>
          )}
          {selection && selected && selection.kind === "corner" && (
            <section data-testid="panel-corner">
              <h3>Corner {selection.index}</h3>
              <NumberField id="corner-x" label="x" value={room.corners[selection.index][0]}
                onCommit={(v) => commit({ ...room, corners: room.corners.map((c, i) => (i === selection.index ? [v, c[1]] : c)) })} />
              <NumberField id="corner-y" label="y" value={room.corners[selection.index][1]}
                onCommit={(v) => commit({ ...room, corners: room.corners.map((c, i) => (i === selection.index ? [c[0], v] : c)) })} />
              <button type="button" onClick={removeSelected} data-testid="delete-selected">Delete corner</button>
            </section>
          )}
          {selection && selected && selection.kind === "pillar" && (
            <section data-testid="panel-pillar">
              <h3>Pillar {room.pillars[selection.index].id}</h3>
              {["x", "y", "width", "depth", "height"].map((f) => (
                <NumberField key={f} id={`pillar-${f}`} label={f === "x" || f === "y" ? `${f} (centre)` : f}
                  value={room.pillars[selection.index][f]} onCommit={(v) => updateItem("pillar", selection.index, { [f]: v })} />
              ))}
              <button type="button" onClick={removeSelected} data-testid="delete-selected">Delete pillar</button>
            </section>
          )}
          {selection && selected && (selection.kind === "door" || selection.kind === "window") && (() => {
            const item = (selection.kind === "door" ? room.doors : room.windows)[selection.index];
            return (
              <section data-testid={`panel-${selection.kind}`}>
                <h3>{selection.kind === "door" ? "Door" : "Window"} {item.id}</h3>
                <label className="field" htmlFor="open-wall">
                  <span>Wall</span>
                  <select id="open-wall" value={item.wall} onChange={(e) => updateItem(selection.kind, selection.index, { wall: Number(e.target.value) })}>
                    {Array.from({ length: walls }, (_, n) => <option key={n} value={n}>Wall {n} ({fmt(wallLength(room, n))} ft)</option>)}
                  </select>
                </label>
                <NumberField id="open-offset" label="Offset from the wall's start" value={item.offset}
                  onCommit={(v) => updateItem(selection.kind, selection.index, { offset: v })} />
                <NumberField id="open-width" label="Width" value={item.width}
                  onCommit={(v) => updateItem(selection.kind, selection.index, { width: v })} />
                {selection.kind === "door" && (
                  <label className="field" htmlFor="open-opens">
                    <span>Opens</span>
                    <select id="open-opens" value={item.opens} onChange={(e) => updateItem("door", selection.index, { opens: e.target.value })}>
                      <option value="inside">Inside the room</option>
                      <option value="outside">Outside the room</option>
                    </select>
                  </label>
                )}
                <button type="button" onClick={removeSelected} data-testid="delete-selected">Delete {selection.kind}</button>
              </section>
            );
          })()}
          {!selection && (
            <section>
              <h3>{hasShape ? "Room" : "Start here"}</h3>
              <p className="sub">
                {room.closed
                  ? `${room.corners.length} corners, ${room.pillars.length} pillars, ${room.doors.length} doors, ${room.windows.length} windows. `
                  : "Draw the outline of the room: one click per corner. "}
                Press <strong>Done</strong> when you are finished; it checks the room with the same rules as the backend.
              </p>
              <p className="sub">Delete removes the selected item. Ctrl+Z undoes. Wall numbers matter for doors and windows: wall n runs from corner n to corner n+1.</p>
            </section>
          )}
        </aside>
      </div>
    </div>
  );
}
