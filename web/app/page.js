"use client";

import dynamic from "next/dynamic";
import { useEffect, useMemo, useState } from "react";

// The canvas needs the browser, so it is loaded on the client only (no server rendering).
const RoomEditor = dynamic(() => import("./RoomEditor"), {
  ssr: false,
  loading: () => <p className="sub">Loading the canvas…</p>,
});

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
const SAMPLES = [
  { label: "Rectangle room", file: "rect.json" },
  { label: "L-shaped room", file: "l_shape.json" },
  { label: "Room with pillars", file: "pillars.json" },
];
const EXAMPLE_REQUIREMENTS =
  "6 staff, 1 manager, 1 team lead, a meeting area for 6 people and a reception";

// Turn anything that can go wrong into a list of plain sentences.
async function callApi(path, body) {
  let response;
  try {
    response = await fetch(`${API}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw [`Cannot reach the backend at ${API}. Is it running? (See the README, step "Start the backend".)`];
  }
  let data = null;
  try {
    data = await response.json();
  } catch {
    /* not JSON */
  }
  if (!response.ok) {
    if (data && Array.isArray(data.errors)) throw data.errors;
    if (data && Array.isArray(data.detail)) {
      throw data.detail.map((d) => `${(d.loc || []).slice(1).join(" > ") || "Request"}: ${d.msg}`);
    }
    throw [`The backend answered with an error (code ${response.status}).`];
  }
  return data;
}

export default function Home() {
  const [roomJson, setRoomJson] = useState("");
  const [requirementsText, setRequirementsText] = useState(EXAMPLE_REQUIREMENTS);
  const [changeText, setChangeText] = useState("");
  const [result, setResult] = useState(null);
  const [errors, setErrors] = useState([]);
  const [busy, setBusy] = useState(false);
  const [sample, setSample] = useState("");
  const [roomMode, setRoomMode] = useState("draw");     // "draw" (canvas) or "json" (paste)
  const [roomNote, setRoomNote] = useState("");

  // Show the drawing through a blob URL: the SVG is displayed as a picture, never run as page code.
  const svgUrl = useMemo(() => {
    if (!result || !result.svg) return null;
    return URL.createObjectURL(new Blob([result.svg], { type: "image/svg+xml" }));
  }, [result]);
  useEffect(() => () => svgUrl && URL.revokeObjectURL(svgUrl), [svgUrl]);

  async function loadSample(file) {
    setSample(file);
    if (!file) return;
    try {
      const text = await (await fetch(`/samples/${file}`)).text();
      setRoomJson(text);
      setRoomNote("");
      setErrors([]);
    } catch {
      setErrors(["Could not load the sample room."]);
    }
  }

  async function run(path, body) {
    setBusy(true);
    setErrors([]);
    try {
      const data = await callApi(path, body);
      setResult(data);
      return data;
    } catch (list) {
      setErrors(Array.isArray(list) ? list : ["Something unexpected went wrong."]);
    } finally {
      setBusy(false);
    }
  }

  const generate = () =>
    run("/layout", { room_json: roomJson, requirements_text: requirementsText });

  async function applyChange() {
    const data = await run("/layout/edit", {
      room_json: roomJson,
      requirements: result.requirements,
      items: result.items,
      change_text: changeText,
    });
    if (data && data.ok) setChangeText("");
  }

  function downloadSvg() {
    const url = URL.createObjectURL(new Blob([result.svg], { type: "image/svg+xml" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "layout.svg";
    link.click();
    URL.revokeObjectURL(url);
  }

  const hasLayout = result && result.items && result.items.length > 0;

  return (
    <main>
      <h1>Interior layout agent</h1>
      <p className="sub">
        Paste a room, say what the office needs, and get a 2D layout that our own checker has verified.
      </p>

      <div className="grid">
        <section className="card wide">
          <h2>1. The room</h2>
          <div className="row" role="tablist" aria-label="How to give the room" style={{ marginTop: 0 }}>
            <button type="button" role="tab" aria-selected={roomMode === "draw"} className={roomMode === "draw" ? "tool active" : "tool"}
              onClick={() => setRoomMode("draw")} data-testid="mode-draw">Draw on canvas</button>
            <button type="button" role="tab" aria-selected={roomMode === "json"} className={roomMode === "json" ? "tool active" : "tool"}
              onClick={() => setRoomMode("json")} data-testid="mode-json">Paste JSON</button>
          </div>
          <div style={{ height: 12 }} />
          {/* the canvas stays mounted while hidden, so the drawing is not lost when you switch tabs */}
          <div hidden={roomMode !== "draw"}>
            <RoomEditor onRoomReady={(text, info) => {
              setRoomJson(text);
              setSample("");
              setRoomNote(`Room from the canvas is ready (floor area ${info.area_sqft} sq ft). Go on to step 2.`);
            }} />
          </div>
          {roomMode === "json" && (
            <>
              <label htmlFor="sample">Start from a sample</label>
              <select id="sample" value={sample} onChange={(e) => loadSample(e.target.value)}>
                <option value="">Choose a sample room…</option>
                {SAMPLES.map((s) => (
                  <option key={s.file} value={s.file}>{s.label}</option>
                ))}
              </select>
              <div style={{ height: 10 }} />
              <label htmlFor="room">Room JSON</label>
              <textarea id="room" className="code" value={roomJson} spellCheck={false}
                placeholder="Paste room JSON here, or pick a sample above."
                onChange={(e) => { setRoomJson(e.target.value); setRoomNote(""); }} />
            </>
          )}
          {roomNote && roomMode === "draw" && <div className="box ok" role="status" data-testid="room-note">{roomNote}</div>}
        </section>

        <section className="card">
          <h2>2. What the office needs</h2>
          <label htmlFor="req">Requirements</label>
          <textarea id="req" value={requirementsText}
            onChange={(e) => setRequirementsText(e.target.value)} />
          <div className="row">
            <button className="primary" onClick={generate} disabled={busy || !roomJson.trim()}>
              {busy ? "Working… this can take a minute" : "Generate layout"}
            </button>
          </div>
          {busy && (
            <div className="box info" role="status">
              The AI is placing furniture and running the checker after each step. Please wait.
            </div>
          )}
          {errors.length > 0 && (
            <div className="box error" role="alert">
              <strong>Please fix this:</strong>
              <ul>{errors.map((e, i) => <li key={i}>{e}</li>)}</ul>
            </div>
          )}
          {result && result.question && (
            <div className="box warn" role="status">
              <strong>One more detail needed:</strong> {result.question}
              <div>Add the answer to the requirements box and press Generate again.</div>
            </div>
          )}
        </section>

        {result && !result.question && (
          <section className="card wide">
            <h2>3. The layout</h2>
            <div className={`box ${result.ok && result.checker_passed ? "ok" : "error"}`} role="status">
              {result.ok && result.checker_passed
                ? "Checker result: PASS. " + result.message
                : result.message}
              {result.problems.length > 0 && (
                <ul>{result.problems.map((p, i) => <li key={i}>{p}</li>)}</ul>
              )}
            </div>
            {result.warnings.length > 0 && (
              <div className="box warn">
                <strong>Notes:</strong>
                <ul>{result.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
              </div>
            )}
            <div style={{ height: 12 }} />
            {svgUrl && <img className="layout-img" src={svgUrl} alt="Drawn floor plan with the furniture layout" />}
            <div className="row">
              <button onClick={downloadSvg} disabled={!result.svg}>Download SVG</button>
            </div>

            {result.explanation && (
              <>
                <h2 style={{ marginTop: 16 }}>Why it is laid out this way</h2>
                <p className="explanation">{result.explanation}</p>
              </>
            )}

            {hasLayout && (
              <>
                <h2 style={{ marginTop: 16 }}>4. Change something</h2>
                <label htmlFor="change">Describe the change</label>
                <textarea id="change" value={changeText} placeholder="For example: move the meeting room next to the window"
                  onChange={(e) => setChangeText(e.target.value)} />
                <div className="row">
                  <button className="primary" onClick={applyChange} disabled={busy || !changeText.trim()}>
                    {busy ? "Working…" : "Apply change"}
                  </button>
                </div>
              </>
            )}
          </section>
        )}
      </div>
    </main>
  );
}
