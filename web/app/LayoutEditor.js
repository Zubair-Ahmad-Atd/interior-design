"use client";

// Layout editor (Phase 3): the 2D plan you can edit. Loaded with next/dynamic and ssr: false.
// Walls, door, windows and pillars are drawn locked. Every placed item can be dragged.
// This file only draws and handles clicks: the rules live on the backend (POST /layout/check)
// and the editing logic in ../lib/layout.mjs (tested with `npm test`).

import { useEffect, useMemo, useRef, useState } from "react";
import { Layer, Line, Rect, Stage, Text } from "react-konva";
import { inwardNormal, wallEnds } from "../lib/room.mjs";
import { itemSize, snapFt } from "../lib/layout.mjs";
import { distanceLabel, measureItems, sizeLabel } from "../lib/measure.mjs";
import { wallLength } from "../lib/room.mjs";

const PAD = 28;
const fmtLen = (v) => (Number.isInteger(v) ? String(v) : String(Math.round(v * 10) / 10));
const MARGIN_FT = 6;           // free space around the room, so items can be dragged out to see an error
const C = {
  bg: "#ffffff", grid: "#eef0f4", ink: "#1d2330", floor: "rgba(36, 86, 214, 0.07)", pillar: "#6b7280",
  door: "#d98a00", window: "#1e9bd7", accent: "#2456d6", bad: "#c62828", good: "#1b8a3a", badFill: "#f8c9c7",
};
const FILL = { team_desk: "#bfe0ef", manager_cabin: "#d9c8ec", reception_desk: "#f7d9a3", meeting_table: "#c9e8c4", sofa: "#f2c6d8" };

export default function LayoutEditor({
  room, items, catalogItems, check, selectedId, onSelect, onMove,
  showSizes = true, measuring = false, picks = [], onPick = () => {},
}) {
  const wrapRef = useRef(null);
  const [boxWidth, setBoxWidth] = useState(720);

  useEffect(() => {
    const el = wrapRef.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver(() => setBoxWidth(el.clientWidth));
    ro.observe(el);
    setBoxWidth(el.clientWidth);
    return () => ro.disconnect();
  }, []);

  const view = useMemo(() => {
    const xs = room.corners.map((c) => c[0]), ys = room.corners.map((c) => c[1]);
    const x0 = Math.min(...xs) - MARGIN_FT, y0 = Math.min(...ys) - MARGIN_FT;
    const w = Math.max(...xs) - Math.min(...xs) + MARGIN_FT * 2, h = Math.max(...ys) - Math.min(...ys) + MARGIN_FT * 2;
    const scale = Math.max(6, Math.min(24, (boxWidth - PAD * 2) / w));
    return { x0, y0, w, h, scale };
  }, [room, boxWidth]);

  const px = (x) => PAD + (x - view.x0) * view.scale;
  const py = (y) => PAD + (y - view.y0) * view.scale;
  const toFtX = (p) => (p - PAD) / view.scale + view.x0;
  const toFtY = (p) => (p - PAD) / view.scale + view.y0;
  const measurement = picks.length === 2 ? measureItems(items, picks[0], picks[1], catalogItems) : null;
  const mid = measurement
    ? [px((measurement.from[0] + measurement.to[0]) / 2), py((measurement.from[1] + measurement.to[1]) / 2)] : [0, 0];
  const failing = new Set(check ? check.failing_ids : []);

  const wallLine = (n) => {
    const [a, b] = wallEnds({ ...room, closed: true }, n);
    return [px(a[0]), py(a[1]), px(b[0]), py(b[1])];
  };

  const opening = (o, isDoor) => {
    const r = { ...room, closed: true };
    const [a, b] = wallEnds(r, o.wall);
    const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (!len) return null;
    const u = [(b[0] - a[0]) / len, (b[1] - a[1]) / len];
    const p0 = [a[0] + u[0] * o.offset, a[1] + u[1] * o.offset];
    const p1 = [a[0] + u[0] * (o.offset + o.width), a[1] + u[1] * (o.offset + o.width)];
    const geo = { line: [px(p0[0]), py(p0[1]), px(p1[0]), py(p1[1])] };
    if (isDoor) {
      const sign = o.opens === "outside" ? -1 : 1;
      const n = inwardNormal(r, o.wall).map((v) => v * sign);
      geo.swing = [];
      for (let k = 0; k <= 12; k++) {
        const t = (Math.PI / 2) * (k / 12);
        geo.swing.push(px(p0[0] + o.width * (Math.cos(t) * u[0] + Math.sin(t) * n[0])),
                       py(p0[1] + o.width * (Math.cos(t) * u[1] + Math.sin(t) * n[1])));
      }
    }
    return geo;
  };

  const stageW = PAD * 2 + view.w * view.scale, stageH = PAD * 2 + view.h * view.scale;
  const gridLines = [];
  for (let x = Math.ceil(view.x0 / 5) * 5; x <= view.x0 + view.w; x += 5) gridLines.push([px(x), py(view.y0), px(x), py(view.y0 + view.h)]);
  for (let y = Math.ceil(view.y0 / 5) * 5; y <= view.y0 + view.h; y += 5) gridLines.push([px(view.x0), py(y), px(view.x0 + view.w), py(y)]);

  return (
    <div className="canvas-wrap" ref={wrapRef} data-testid="layout-canvas">
      <Stage width={stageW} height={stageH} onMouseDown={(e) => { if (!measuring && e.target === e.target.getStage()) onSelect(null); }}
        onTap={(e) => { if (e.target === e.target.getStage()) onSelect(null); }}>
        <Layer listening={false}>
          <Rect x={0} y={0} width={stageW} height={stageH} fill={C.bg} />
          {gridLines.map((pts, i) => <Line key={i} points={pts} stroke={C.grid} strokeWidth={1} />)}
          <Line points={room.corners.flatMap((c) => [px(c[0]), py(c[1])])} closed fill={C.floor} />
          {room.corners.map((_, n) => <Line key={`w${n}`} points={wallLine(n)} stroke={C.ink} strokeWidth={4} lineCap="round" />)}
          {room.windows.map((w) => { const g = opening(w, false); return g && <Line key={w.id} points={g.line} stroke={C.window} strokeWidth={7} />; })}
          {room.doors.map((d) => { const g = opening(d, true); return g && (
            <Line key={d.id} points={g.line} stroke={C.door} strokeWidth={7} />); })}
          {room.doors.map((d) => { const g = opening(d, true); return g && (
            <Line key={`s${d.id}`} points={g.swing} stroke={C.door} strokeWidth={1} dash={[4, 3]} />); })}
          {room.pillars.map((p) => (
            <Rect key={p.id} x={px(p.x) - (p.width * view.scale) / 2} y={py(p.y) - (p.depth * view.scale) / 2}
              width={p.width * view.scale} height={p.depth * view.scale} fill={C.pillar} stroke={C.ink} strokeWidth={1} />
          ))}
          {showSizes && room.corners.map((_, n) => {
            const [a, b] = wallEnds({ ...room, closed: true }, n);
            const len = wallLength({ ...room, closed: true }, n);
            if (!len) return null;
            const nIn = inwardNormal({ ...room, closed: true }, n);
            const mx = px((a[0] + b[0]) / 2) - nIn[0] * 14, my = py((a[1] + b[1]) / 2) - nIn[1] * 14;   // just outside the wall
            const text = `${fmtLen(len)} ft`;
            return <Text key={`wl${n}`} x={mx - 30} y={my - 6} width={60} align="center" text={text}
              fontSize={11} fontStyle="bold" fill={C.accent} data-wall-label={text} />;
          })}
        </Layer>

        <Layer>
          {items.map((item) => {
            const { w, h } = itemSize(item, catalogItems);
            const bad = failing.has(item.id);
            const on = item.id === selectedId && !measuring;
            const picked = picks.includes(item.id);
            return (
              <Rect key={item.id} x={px(item.x)} y={py(item.y)} width={w * view.scale} height={h * view.scale}
                offsetX={(w * view.scale) / 2} offsetY={(h * view.scale) / 2}
                fill={bad ? C.badFill : FILL[item.type] || "#dddddd"} stroke={bad ? C.bad : on || picked ? C.accent : C.ink}
                strokeWidth={on || picked ? 3 : bad ? 2.5 : 1.25} draggable={!measuring} name={`item-${item.id}`}
                dragBoundFunc={(pos) => ({
                  x: px(snapFt(Math.max(view.x0, Math.min(view.x0 + view.w, toFtX(pos.x))))),
                  y: py(snapFt(Math.max(view.y0, Math.min(view.y0 + view.h, toFtY(pos.y))))),
                })}
                onMouseDown={() => (measuring ? onPick(item.id) : onSelect(item.id))} onTap={() => (measuring ? onPick(item.id) : onSelect(item.id))} onDragStart={() => onSelect(item.id)}
                onDragEnd={(e) => onMove(item.id, toFtX(e.target.x()), toFtY(e.target.y()))}
                onMouseEnter={(e) => { e.target.getStage().container().style.cursor = measuring ? "crosshair" : "grab"; }}
                onMouseLeave={(e) => { e.target.getStage().container().style.cursor = "default"; }} />
            );
          })}
          {items.map((item) => (
            <Text key={`t${item.id}`} x={px(item.x) - 40} y={py(item.y) - 6} width={80} align="center" text={item.id}
              fontSize={11} fill={failing.has(item.id) ? C.bad : C.ink} listening={false} />
          ))}
          {showSizes && items.map((item) => {
            const { w, h } = itemSize(item, catalogItems);
            const text = sizeLabel(w, h);
            const fits = w * view.scale >= text.length * 6 + 8 && h * view.scale >= 30;
            const cx = px(item.x), top = py(item.y) - (h * view.scale) / 2, bottom = py(item.y) + (h * view.scale) / 2;
            return <Text key={`sz${item.id}`} x={cx - 50} y={fits ? py(item.y) + 6 : bottom + 3} width={100} align="center"
              text={text} fontSize={10} fill={C.ink} listening={false} data-size-label={`${item.id}:${text}`} />;
          })}
          {measurement && (
            <>
              <Line points={[px(measurement.from[0]), py(measurement.from[1]), px(measurement.to[0]), py(measurement.to[1])]}
                stroke={measurement.enough ? C.good : C.bad} strokeWidth={3} dash={[8, 4]} listening={false} />
              <Rect x={mid[0] - 30} y={mid[1] - 10} width={60} height={20} fill="#ffffff" stroke={measurement.enough ? C.good : C.bad}
                cornerRadius={4} listening={false} />
              <Text x={mid[0] - 30} y={mid[1] - 6} width={60} align="center" text={distanceLabel(measurement.distance)}
                fontSize={12} fontStyle="bold" fill={measurement.enough ? C.good : C.bad} listening={false} />
            </>
          )}
        </Layer>
      </Stage>
    </div>
  );
}

