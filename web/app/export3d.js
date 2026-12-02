"use client";

// Builds the room as a clean three.js model and saves it as a GLB file (Phase 7).
// It is built from the scene data (lib/scene3d.mjs), not copied from what is on screen, so the file holds only
// the room: no ground, lights, grid, selection outline, red tint or cutaway. Every wall is full height.
// The feet-to-metres conversion happens here: the whole room hangs under one node scaled by 0.3048.

import * as THREE from "three";
import { FT_TO_M } from "../lib/export3d.mjs";

export const WALL_COLOR = "#e8e4dc", FLOOR_COLOR = "#cdbfa6", PILLAR_COLOR = "#8b929c";

export function shade(color, kind) {
  const c = new THREE.Color(color);
  if (kind === "dark") c.offsetHSL(0, 0, -0.13);
  if (kind === "light") c.offsetHSL(0, 0, 0.1);
  return c;
}

// One material per colour, so the file does not hold dozens of copies of the same one.
const cache = new Map();
const standard = (color, extra = {}) => {
  const c = new THREE.Color(color);
  const key = `${c.getHexString()}:${extra.side || 0}`;
  if (!cache.has(key)) cache.set(key, new THREE.MeshStandardMaterial({ color: c, roughness: 0.85, ...extra }));
  return cache.get(key);
};
const glassCache = new Map();
const glass = (color) => {
  if (!glassCache.has(color)) glassCache.set(color, new THREE.MeshStandardMaterial({ color, transparent: true, opacity: 0.35, roughness: 0.2 }));
  return glassCache.get(color);
};

function box(name, sx, sy, sz, material) {
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(sx, sy, sz), material);
  mesh.name = name;
  return mesh;
}

export function buildExportGroup(scene) {
  const room = new THREE.Group();
  room.name = "Room (feet)";

  const floorShape = new THREE.Shape(scene.floor.outline.map(([x, y]) => new THREE.Vector2(x, y)));
  const floor = new THREE.Mesh(new THREE.ShapeGeometry(floorShape), standard(FLOOR_COLOR, { side: THREE.DoubleSide }));
  floor.name = "Floor";
  floor.rotation.x = Math.PI / 2;                       // room (x, y) lies flat as scene (x, z)
  room.add(floor);

  const wallMat = standard(WALL_COLOR), glassMat = glass("#9fd3ff");
  scene.walls.forEach((boxes, n) => boxes.forEach((b, i) => {
    const mesh = box(`Wall ${n + 1} ${b.kind} ${i + 1}`, b.length, b.height, b.thickness, b.kind === "glass" ? glassMat : wallMat);
    mesh.position.set(b.cx, b.cy, b.cz);
    mesh.rotation.y = b.angle;
    room.add(mesh);
  }));

  const pillarMat = standard(PILLAR_COLOR);
  for (const p of scene.pillars) {
    const mesh = box(`Pillar ${p.id}`, p.w, p.h, p.d, pillarMat);
    mesh.position.set(p.cx, p.cy, p.cz);
    room.add(mesh);
  }

  for (const item of scene.items) {
    const group = new THREE.Group();
    group.name = `${item.id} (${item.label}, ${item.w} x ${item.d} ft)`;
    group.position.set(item.x, 0, item.z);
    group.rotation.y = item.angle;
    item.parts.forEach((p, i) => {
      const material = p.role === "glass" ? glass("#b9d9f2") : standard(shade(item.color, p.shade));
      const mesh = box(`${item.id} ${p.role} ${i + 1}`, p.sx, p.sy, p.sz, material);
      mesh.position.set(p.ox, p.oy + p.sy / 2, p.oz);
      group.add(mesh);
    });
    room.add(group);
  }

  const model = new THREE.Group();
  model.name = "Interior layout (metres)";
  model.scale.setScalar(FT_TO_M);                       // feet to metres
  model.add(room);
  const root = new THREE.Scene();
  root.name = "Interior layout";
  root.add(model);
  return root;
}

// Saves the room as a binary glTF (.glb). Returns a Blob.
export async function makeGlb(scene) {
  const { GLTFExporter } = await import("three/examples/jsm/exporters/GLTFExporter.js");
  const root = buildExportGroup(scene);
  const data = await new GLTFExporter().parseAsync(root, { binary: true, onlyVisible: true });
  return new Blob([data], { type: "model/gltf-binary" });
}

export function saveBlob(blob, fileName) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = fileName;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}
