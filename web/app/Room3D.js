"use client";

// The 3D view (Phase 6). It only draws what lib/scene3d.mjs describes, from the same shared items as the 2D editor.
// This file is loaded only when the 3D tab is opened (see page.js), so the 2D page stays light.

import { Component, useEffect, useMemo, useRef, useState } from "react";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { OrbitControls } from "@react-three/drei";
import * as THREE from "three";
import { buildScene, cameraPresets, lowerBoxes, nearWalls } from "../lib/scene3d.mjs";
import { problemsFor } from "../lib/layout.mjs";
import { exportFileName } from "../lib/export3d.mjs";
import { buildIfc } from "../lib/ifc.mjs";
import { FLOOR_COLOR, PILLAR_COLOR, WALL_COLOR, makeGlb, saveBlob, shade } from "./export3d";

const PRESETS = [["top", "Top"], ["front", "Front"], ["corner", "Corner"], ["walkthrough", "Walkthrough"]];
const GROUND_COLOR = "#eef1f5";
const ACCENT = "#2456d6", BAD = "#c62828";

class Boundary extends Component {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    if (this.state.failed) {
      return (
        <div className="box error" role="alert">
          The 3D view could not start. It needs WebGL, which this browser or computer is not offering. The 2D editor still works.
        </div>
      );
    }
    return this.props.children;
  }
}

function Floor({ scene }) {
  const geometry = useMemo(() => new THREE.ShapeGeometry(new THREE.Shape(scene.floor.outline.map(([x, y]) => new THREE.Vector2(x, y)))), [scene.floor]);
  return (
    <mesh geometry={geometry} rotation={[Math.PI / 2, 0, 0]} position={[0, 0.01, 0]} receiveShadow>
      <meshStandardMaterial color={FLOOR_COLOR} side={THREE.DoubleSide} roughness={0.9} />
    </mesh>
  );
}

function Walls({ room, scene, cutaway }) {
  const [lowered, setLowered] = useState("");
  useFrame(({ camera }) => {
    const key = cutaway ? nearWalls(room, [camera.position.x, camera.position.y, camera.position.z]).join(",") : "";
    if (key !== lowered) setLowered(key);
  });
  const low = new Set(lowered ? lowered.split(",").map(Number) : []);
  return (
    <group>
      {scene.walls.map((boxes, n) => (low.has(n) ? lowerBoxes(boxes) : boxes).map((b, i) => (
        <mesh key={`${n}-${i}`} position={[b.cx, b.cy, b.cz]} rotation={[0, b.angle, 0]}
          castShadow={b.kind !== "glass"} receiveShadow userData={{ kind: b.kind, wall: n }}>
          <boxGeometry args={[b.length, b.height, b.thickness]} />
          {b.kind === "glass"
            ? <meshStandardMaterial color="#9fd3ff" transparent opacity={0.35} depthWrite={false} />
            : <meshStandardMaterial color={WALL_COLOR} roughness={0.95} />}
        </mesh>
      )))}
    </group>
  );
}

function Pillars({ scene }) {
  return scene.pillars.map((p) => (
    <mesh key={p.id} position={[p.cx, p.cy, p.cz]} castShadow receiveShadow userData={{ pillar: p.id }}>
      <boxGeometry args={[p.w, p.h, p.d]} />
      <meshStandardMaterial color={PILLAR_COLOR} roughness={0.8} />
    </mesh>
  ));
}

function Furniture({ item, selected, bad, onSelect }) {
  const outline = useMemo(
    () => new THREE.EdgesGeometry(new THREE.BoxGeometry(item.baseW + 0.25, item.height + 0.25, item.baseD + 0.25)),
    [item.baseW, item.baseD, item.height],
  );
  const emissive = selected ? ACCENT : bad ? BAD : "#000000";
  return (
    <group position={[item.x, 0, item.z]} rotation={[0, item.angle, 0]} userData={{ itemId: item.id }}
      onClick={(e) => { e.stopPropagation(); onSelect(item.id); }}
      onPointerOver={(e) => { e.stopPropagation(); document.body.style.cursor = "pointer"; }}
      onPointerOut={() => { document.body.style.cursor = ""; }}>
      {item.parts.map((p, i) => (
        <mesh key={i} position={[p.ox, p.oy + p.sy / 2, p.oz]} castShadow={p.role !== "glass"} receiveShadow>
          <boxGeometry args={[p.sx, p.sy, p.sz]} />
          {p.role === "glass"
            ? <meshStandardMaterial color="#b9d9f2" transparent opacity={0.35} depthWrite={false} emissive={emissive} emissiveIntensity={selected || bad ? 0.5 : 0} />
            : <meshStandardMaterial color={bad ? shade("#e06666", p.shade) : shade(item.color, p.shade)} roughness={0.7}
                emissive={emissive} emissiveIntensity={selected ? 0.55 : bad ? 0.35 : 0} />}
        </mesh>
      ))}
      {selected && (
        <lineSegments geometry={outline} position={[0, item.height / 2, 0]}>
          <lineBasicMaterial color={ACCENT} />
        </lineSegments>
      )}
    </group>
  );
}

// Moves the camera smoothly when a preset button is pressed, and jumps to the first view when the room changes.
function CameraRig({ presets, request }) {
  const { camera, controls } = useThree();
  const anim = useRef(null);
  const first = useRef(true);

  useEffect(() => {
    if (!controls) return;
    const p = presets[request.name] || presets.corner;
    if (first.current) {                                   // no animation for the first picture
      first.current = false;
      camera.position.set(...p.position);
      controls.target.set(...p.target);
      controls.update();
      return;
    }
    anim.current = {
      t: 0, fromPos: camera.position.clone(), fromTarget: controls.target.clone(),
      toPos: new THREE.Vector3(...p.position), toTarget: new THREE.Vector3(...p.target),
    };
  }, [request, presets, controls, camera]);

  useFrame((_, delta) => {
    const a = anim.current;
    if (!a || !controls) return;
    a.t = Math.min(1, a.t + delta / 0.7);
    const k = a.t * a.t * (3 - 2 * a.t);                   // smooth start and stop
    camera.position.lerpVectors(a.fromPos, a.toPos, k);
    controls.target.lerpVectors(a.fromTarget, a.toTarget, k);
    controls.update();
    if (a.t >= 1) anim.current = null;
  });
  return null;
}

// Gives the buttons outside the Canvas a way to take a picture of what is on screen.
function PictureTaker({ takeRef }) {
  const { gl, scene, camera } = useThree();
  useEffect(() => {
    takeRef.current = () => new Promise((resolve, reject) => {
      gl.render(scene, camera);                           // draw the current frame, then read it back
      gl.domElement.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("no picture"))), "image/png");
    });
    return () => { takeRef.current = null; };
  }, [gl, scene, camera, takeRef]);
  return null;
}

function Lights({ scene }) {
  const target = useMemo(() => new THREE.Object3D(), []);
  const [cx, cz] = scene.centre, s = scene.span;
  return (
    <>
      <ambientLight intensity={0.5} />
      <hemisphereLight args={["#ffffff", "#9aa3b2", 0.5]} />
      <primitive object={target} position={[cx, 0, cz]} />
      <directionalLight position={[cx + s * 0.5, s * 1.1, cz + s * 0.35]} intensity={1.6} target={target} castShadow
        shadow-mapSize-width={2048} shadow-mapSize-height={2048} shadow-radius={5} shadow-bias={-0.0004}
        shadow-camera-left={-s} shadow-camera-right={s} shadow-camera-top={s} shadow-camera-bottom={-s}
        shadow-camera-near={1} shadow-camera-far={s * 4} />
    </>
  );
}

export default function Room3D({ room, items, catalogItems, check, selectedId, onSelect }) {
  const baseScene = useMemo(() => buildScene(room, [], catalogItems), [room, catalogItems]);
  const scene = useMemo(() => buildScene(room, items, catalogItems), [room, items, catalogItems]);
  const presets = useMemo(() => cameraPresets(room, baseScene), [room, baseScene]);
  const [request, setRequest] = useState({ name: "corner", nonce: 0 });
  const [cutaway, setCutaway] = useState(false);
  const takeRef = useRef(null);
  const [saving, setSaving] = useState("");
  const [saveNote, setSaveNote] = useState("");

  async function savePng() {
    setSaving("png"); setSaveNote("");
    try {
      saveBlob(await takeRef.current(), exportFileName("png"));
    } catch {
      setSaveNote("Could not save the picture. Please try again.");
    } finally {
      setSaving("");
    }
  }

  function saveIfc() {                                    // for Revit: File > Open > IFC
    setSaving("ifc"); setSaveNote("");
    try {
      const name = exportFileName("ifc");
      saveBlob(new Blob([buildIfc(scene, { fileName: name }).text], { type: "application/x-step" }), name);
    } catch {
      setSaveNote("Could not make the Revit file. Please try again.");
    } finally {
      setSaving("");
    }
  }

  async function saveGlb() {
    setSaving("glb"); setSaveNote("");
    try {
      saveBlob(await makeGlb(scene), exportFileName("glb"));
    } catch {
      setSaveNote("Could not make the 3D file. Please try again.");
    } finally {
      setSaving("");
    }
  }
  const failing = new Set(check ? check.failing_ids : []);
  const selected = scene.items.find((i) => i.id === selectedId) || null;
  const cx = scene.centre[0], cz = scene.centre[1];

  return (
    <div className="view3d" data-testid="view3d">
      <div className="view3d-bar">
        {PRESETS.map(([name, label]) => (
          <button key={name} type="button" className="tool" onClick={() => setRequest({ name, nonce: request.nonce + 1 })}
            data-testid={`preset-${name}`}>{label}</button>
        ))}
        <label className="view3d-toggle">
          <input type="checkbox" checked={cutaway} onChange={(e) => setCutaway(e.target.checked)} data-testid="cutaway" />
          {" "}Cutaway walls
        </label>
        <span className="view3d-spacer" />
        <button type="button" className="tool" onClick={savePng} disabled={!!saving} data-testid="download-png">
          {saving === "png" ? "Saving…" : "Download PNG"}
        </button>
        <button type="button" className="tool" onClick={saveGlb} disabled={!!saving} data-testid="download-glb">
          {saving === "glb" ? "Making…" : "Download GLB"}
        </button>
        <button type="button" className="tool" onClick={saveIfc} disabled={!!saving} data-testid="download-ifc"
          title="IFC file: open it in Revit with File > Open > IFC">
          {saving === "ifc" ? "Making…" : "Download IFC (Revit)"}
        </button>
        {saveNote && <span className="view3d-note" role="alert">{saveNote}</span>}
      </div>
      <Boundary>
        <Canvas shadows camera={{ fov: 45, near: 0.1, far: 1000, position: presets.corner.position }} dpr={[1, 2]}
          onPointerMissed={() => onSelect(null)} gl={{ antialias: true, preserveDrawingBuffer: true }}>
          <color attach="background" args={[GROUND_COLOR]} />
          <Lights scene={scene} />
          <mesh rotation={[-Math.PI / 2, 0, 0]} position={[cx, -0.02, cz]} receiveShadow>
            <planeGeometry args={[scene.span * 6, scene.span * 6]} />
            <meshStandardMaterial color={GROUND_COLOR} roughness={1} />
          </mesh>
          <Floor scene={scene} />
          <Walls room={room} scene={scene} cutaway={cutaway} />
          <Pillars scene={scene} />
          {scene.items.map((item) => (
            <Furniture key={item.id} item={item} selected={item.id === selectedId} bad={failing.has(item.id)} onSelect={onSelect} />
          ))}
          <OrbitControls makeDefault enableDamping dampingFactor={0.1} minDistance={2} maxDistance={scene.span * 4}
            maxPolarAngle={Math.PI / 2 - 0.02} zoomSpeed={0.9} />
          <CameraRig presets={presets} request={request} />
          <PictureTaker takeRef={takeRef} />
        </Canvas>
      </Boundary>
      <p className="view3d-help">Drag to orbit, wheel or pinch to zoom, right-drag to pan. Click a piece of furniture to select it.</p>
      {selected && (
        <div className="view3d-card" data-testid="view3d-card">
          <strong>{selected.id}</strong> ({selected.label})<br />
          {selected.w} x {selected.d} ft, {selected.height} ft high<br />
          centre at x {selected.x} ft, y {selected.z} ft, turned {selected.rotation}°
          {problemsFor(check, selected.id).length > 0 && (
            <ul className="view3d-problems">{problemsFor(check, selected.id).map((m, i) => <li key={i}>{m}</li>)}</ul>
          )}
        </div>
      )}
    </div>
  );
}
