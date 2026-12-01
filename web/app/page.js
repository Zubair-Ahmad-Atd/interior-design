"use client";

import dynamic from "next/dynamic";
import { useEffect, useMemo, useState } from "react";
import { applyParsed, buildLayoutBody, emptyForm, isEmpty, peopleCount, setCount, stepCount, toggleField } from "../lib/form.mjs";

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
const EXAMPLE_TEXT =
  "6 staff, 1 manager, 1 team lead, a meeting area for 6 people and a reception";

// Turn anything that can go wrong into a list of plain sentences.
async function callApi(path, body, extraHeaders = {}) {
  let response;
  try {
    response = await fetch(`${API}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...extraHeaders },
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

// The user's own model and key are kept in this browser only. By default they are forgotten
// when the tab closes (sessionStorage); "remember" keeps them on this device (localStorage).
const STORE_KEY = "layout-agent-llm";
function readStored() {
  for (const store of ["sessionStorage", "localStorage"]) {
    try {
      const raw = window[store].getItem(STORE_KEY);
      if (raw) return { ...JSON.parse(raw), remember: store === "localStorage" };
    } catch {
      /* storage blocked: ignore */
    }
  }
  return { mode: "default", key: "", model: "", remember: false };
}
function writeStored({ mode, key, model, remember }) {
  try {
    window.sessionStorage.removeItem(STORE_KEY);
    window.localStorage.removeItem(STORE_KEY);
    if (mode === "default" && !key && !model) return;
    (remember ? window.localStorage : window.sessionStorage).setItem(STORE_KEY, JSON.stringify({ mode, key, model }));
  } catch {
    /* storage blocked: the settings still work until the page is closed */
  }
}

export default function Home() {
  const [roomJson, setRoomJson] = useState("");
  const [requirementsText, setRequirementsText] = useState("");   // the text box
  const [fields, setFields] = useState([]);              // the form's rows, from GET /catalog
  const [form, setForm] = useState({});                  // the form's numbers
  const [useAi, setUseAi] = useState(true);
  const [fill, setFill] = useState(null);                // how full the floor would be
  const [formNote, setFormNote] = useState("");
  const [parsing, setParsing] = useState(false);
  const [changeText, setChangeText] = useState("");
  const [result, setResult] = useState(null);
  const [errors, setErrors] = useState([]);
  const [busy, setBusy] = useState(false);
  const [sample, setSample] = useState("");
  const [roomMode, setRoomMode] = useState("draw");     // "draw" (canvas) or "json" (paste)
  const [roomNote, setRoomNote] = useState("");
  const [aiMode, setAiMode] = useState("default");   // "default" = built-in AI, "own" = the user's own account
  const [userKey, setUserKey] = useState("");
  const [userModel, setUserModel] = useState("");
  const [remember, setRemember] = useState(false);
  const [llmInfo, setLlmInfo] = useState(null);         // { default_model, default_available }
  const [keyCheck, setKeyCheck] = useState(null);       // { ok, message }
  const [checking, setChecking] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);

  useEffect(() => {
    const stored = readStored();
    setAiMode(stored.mode === "own" ? "own" : "default");
    setUserKey(stored.key || "");
    setUserModel(stored.model || "");
    setRemember(!!stored.remember);
    fetch(`${API}/llm/info`).then((r) => r.json()).then(setLlmInfo).catch(() => {});
    fetch(`${API}/catalog`).then((r) => r.json()).then((c) => {
      setFields(c.requirement_fields);
      setForm(emptyForm(c.requirement_fields));
    }).catch(() => {});
  }, []);

  // The warning under the form: how much of the floor the request would fill.
  useEffect(() => {
    if (!roomJson.trim() || !fields.length || isEmpty(form)) { setFill(null); return undefined; }
    const timer = setTimeout(async () => {
      try {
        const r = await fetch(`${API}/requirements/check`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ room_json: roomJson, requirements: form }),
        });
        setFill(r.ok ? await r.json() : null);
      } catch {
        setFill(null);
      }
    }, 350);
    return () => clearTimeout(timer);
  }, [roomJson, form, fields]);

  useEffect(() => {
    if (!settingsOpen) return undefined;
    const onKey = (e) => e.key === "Escape" && setSettingsOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [settingsOpen]);

  function saveLlm(next) {
    const merged = { mode: aiMode, key: userKey, model: userModel, remember, ...next };
    setAiMode(merged.mode);
    setUserKey(merged.key);
    setUserModel(merged.model);
    setRemember(merged.remember);
    setKeyCheck(null);
    writeStored(merged);
  }

  const usingOwn = aiMode === "own" && userKey.trim().length > 0;

  // Sent only when the user chose their own account; otherwise the app's built-in AI is used.
  function llmHeaders() {
    const headers = {};
    if (aiMode !== "own") return headers;
    if (userKey.trim()) headers["X-LLM-Key"] = userKey.trim();
    if (userModel.trim()) headers["X-LLM-Model"] = userModel.trim();
    return headers;
  }

  async function testKey() {
    setChecking(true);
    setKeyCheck(null);
    try {
      setKeyCheck(await callApi("/llm/check", {}, llmHeaders()));
    } catch (list) {
      setKeyCheck({ ok: false, message: (Array.isArray(list) ? list : ["Something unexpected went wrong."]).join(" ") });
    } finally {
      setChecking(false);
    }
  }

  // "My own AI account" without a key would silently use the built-in AI, so stop and explain.
  function ownKeyMissing() {
    if (aiMode === "own" && !userKey.trim()) {
      setErrors(["You chose “My own AI account” but no key is pasted yet. Open “AI settings” (top right) and paste your key, or switch back to the built-in AI."]);
      setSettingsOpen(true);
      return true;
    }
    return false;
  }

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

  async function run(path, body, { needsAi = true } = {}) {
    if (needsAi && ownKeyMissing()) return undefined;
    setBusy(true);
    setErrors([]);
    try {
      const data = await callApi(path, body, llmHeaders());
      setResult(data);
      return data;
    } catch (list) {
      setErrors(Array.isArray(list) ? list : ["Something unexpected went wrong."]);
    } finally {
      setBusy(false);
    }
  }

  async function generate() {
    const built = buildLayoutBody({ roomJson, form, text: requirementsText, useAi });
    if (built.error) { setErrors([built.error]); return; }
    setFormNote("");
    await run("/layout", built.body, { needsAi: useAi });
  }

  // The chat box: read the sentence and fill the form, so the numbers can be checked before generating.
  async function fillFromText() {
    if (ownKeyMissing()) return;
    setParsing(true);
    setErrors([]);
    setFormNote("");
    try {
      const data = await callApi("/requirements/parse", { text: requirementsText }, llmHeaders());
      if (data.requirements) {
        setForm(applyParsed(fields, form, data.requirements));
        setRequirementsText("");
        setFormNote("The form was filled from your text. Check the numbers, then press Generate.");
      } else {
        setFormNote(data.question || "I could not read that. Please add more detail.");
      }
    } catch (list) {
      setErrors(Array.isArray(list) ? list : ["Something unexpected went wrong."]);
    } finally {
      setParsing(false);
    }
  }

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
      <header className="topbar">
        <div>
          <h1>Interior layout agent</h1>
          <p className="sub">
            Draw a room, say what the office needs, and get a 2D layout that our own checker has verified.
          </p>
        </div>
        <div className="settings-wrap">
          <button type="button" className="chip" onClick={() => setSettingsOpen((o) => !o)}
            aria-expanded={settingsOpen} aria-haspopup="dialog" data-testid="settings-button">
            <span aria-hidden="true">⚙</span> AI settings
            <span className={usingOwn ? "chip-state own" : "chip-state"}>{usingOwn ? "Your account" : "Built-in AI"}</span>
          </button>
          {settingsOpen && (
            <div className="popover" role="dialog" aria-label="AI settings" data-testid="llm-settings">
              <h2>Which AI should do the work?</h2>
              <p className="hint">
                The AI is the helper that decides where each desk and table goes. You do not need to change
                anything: the built-in AI works straight away.
              </p>

              <label className={aiMode === "default" ? "choice picked" : "choice"}>
                <input type="radio" name="ai-mode" checked={aiMode === "default"}
                  onChange={() => saveLlm({ mode: "default" })} />
                <span>
                  <strong>Built-in AI (recommended)</strong>
                  <small>Nothing to set up{llmInfo ? ` · model: ${llmInfo.default_model}` : ""}. It is shared by everyone
                    who uses this app, so it can be slower when busy.</small>
                </span>
              </label>
              {llmInfo && !llmInfo.default_available && (
                <div className="box warn">This app has no built-in AI key set up yet. Please use your own account below.</div>
              )}

              <label className={aiMode === "own" ? "choice picked" : "choice"}>
                <input type="radio" name="ai-mode" checked={aiMode === "own"}
                  onChange={() => saveLlm({ mode: "own" })} />
                <span>
                  <strong>My own AI account</strong>
                  <small>Use your own free Google Gemini account. Your usage is separate from everyone else&apos;s.</small>
                </span>
              </label>

              {aiMode === "own" && (
                <div className="own-box">
                  <p className="hint" style={{ marginBottom: 6 }}><strong>How to get your key (about 1 minute):</strong></p>
                  <ol className="how">
                    <li>Open <a href="https://aistudio.google.com/apikey" target="_blank" rel="noreferrer">Google AI Studio</a> and sign in with your Google account.</li>
                    <li>Click <em>Create API key</em> and copy the long text it shows.</li>
                    <li>Paste it in the box below.</li>
                  </ol>
                  <label htmlFor="llm-key">Your key <span className="hint">(like a password: do not share it)</span></label>
                  <input id="llm-key" type="password" autoComplete="off" spellCheck={false} value={userKey}
                    placeholder="Paste your key here" onChange={(e) => saveLlm({ key: e.target.value })} />

                  <details>
                    <summary>Advanced: choose a different AI model</summary>
                    <p className="hint">Most people can skip this. Leave it empty to use {llmInfo ? llmInfo.default_model : "the default model"}.</p>
                    <input id="llm-model" type="text" autoComplete="off" spellCheck={false} value={userModel}
                      aria-label="AI model name" placeholder={llmInfo ? llmInfo.default_model : "gemini-3.5-flash-lite"}
                      onChange={(e) => saveLlm({ model: e.target.value })} />
                  </details>

                  <label className="check">
                    <input type="checkbox" checked={remember} onChange={(e) => saveLlm({ remember: e.target.checked })} />
                    {" "}Remember my key on this computer <span className="hint">(only tick this on your own computer)</span>
                  </label>

                  <div className="row">
                    <button type="button" onClick={testKey} disabled={checking || busy || !userKey.trim()}>
                      {checking ? "Checking…" : "Check that it works"}
                    </button>
                    <button type="button" onClick={() => saveLlm({ key: "", model: "", remember: false, mode: "default" })}>
                      Remove my key
                    </button>
                  </div>
                  {keyCheck && (
                    <div className={`box ${keyCheck.ok ? "ok" : "error"}`} role="status" data-testid="key-check">
                      {keyCheck.message}
                    </div>
                  )}
                </div>
              )}

              <p className="hint" style={{ marginTop: 12 }}>
                Privacy: your key is sent to this app&apos;s server only to make your request. It is not saved there.
              </p>
              <div className="row">
                <button type="button" className="primary" onClick={() => setSettingsOpen(false)}>Done</button>
              </div>
            </div>
          )}
        </div>
      </header>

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

        <section className="card wide">
          <h2>2. What the office needs</h2>
          <p className="hint">Use the form, the text box, or both. The form sets the numbers; the text box is for anything extra.</p>
          <div className="two-col">
            <div>
              <h3 className="col-title">Form</h3>
              {fields.length === 0 && <p className="hint">Loading the form… (is the backend running?)</p>}
              {fields.map((f) => (
                <div className="stepper-row" key={f.key}>
                  <div className="stepper-text">
                    <strong>{f.label}</strong>
                    <small>{f.help}</small>
                  </div>
                  {f.kind === "count" ? (
                    <div className="stepper" role="group" aria-label={f.label}>
                      <button type="button" aria-label={`Fewer ${f.label}`} onClick={() => setForm(stepCount(form, f, -1))}
                        disabled={form[f.key] <= f.min}>−</button>
                      <input type="text" inputMode="numeric" aria-label={`${f.label} number`} value={form[f.key] ?? 0}
                        onChange={(e) => setForm(setCount(form, f, e.target.value))} data-testid={`count-${f.key}`} />
                      <button type="button" aria-label={`More ${f.label}`} onClick={() => setForm(stepCount(form, f, 1))}
                        disabled={form[f.key] >= f.max}>+</button>
                    </div>
                  ) : (
                    <button type="button" role="switch" aria-checked={!!form[f.key]} aria-label={f.label}
                      className={form[f.key] ? "switch on" : "switch"} onClick={() => setForm(toggleField(form, f.key))}
                      data-testid={`toggle-${f.key}`}>{form[f.key] ? "Yes" : "No"}</button>
                  )}
                </div>
              ))}
              {fields.length > 0 && (
                <p className="people" data-testid="people">
                  People in the office: <strong>{peopleCount(form)}</strong> <small>(staff + managers + team leads)</small>
                </p>
              )}
              {fill && fill.level === "too_big" && <div className="box error" role="alert" data-testid="fill-warning">{fill.message}</div>}
              {fill && fill.level === "crowded" && <div className="box warn" role="status" data-testid="fill-warning">{fill.message}</div>}
              {fill && fill.level === "ok" && (
                <p className="hint" data-testid="fill-ok">The items would use about {fill.fill_percent}% of the {fill.area_sqft} sq ft floor.</p>
              )}
            </div>

            <div>
              <h3 className="col-title">Text box</h3>
              <label htmlFor="req">Extra wishes, or a sentence</label>
              <textarea id="req" value={requirementsText} placeholder={`For example: ${EXAMPLE_TEXT}`}
                onChange={(e) => setRequirementsText(e.target.value)} maxLength={1000} />
              <p className="hint">
                Type a sentence and press <em>Fill the form</em> to set the numbers. Anything else, such as
                “keep the window side free”, is sent to the AI as extra wishes when you generate.
              </p>
              <div className="row">
                <button type="button" onClick={fillFromText} disabled={parsing || busy || !requirementsText.trim()}
                  data-testid="fill-form">{parsing ? "Reading…" : "Fill the form from my text"}</button>
              </div>
              {formNote && <div className="box info" role="status" data-testid="form-note">{formNote}</div>}

              <label className="check" style={{ marginTop: 16 }}>
                <input type="checkbox" checked={useAi} onChange={(e) => setUseAi(e.target.checked)} data-testid="use-ai" />
                <span>Use the AI planner <span className="hint">(slower, explains in detail, reads your extra wishes).
                  Untick for an instant layout from the built-in planner, with no AI.</span></span>
              </label>
            </div>
          </div>

          <div className="row">
            <button className="primary" onClick={generate} disabled={busy || !roomJson.trim()} data-testid="generate">
              {busy ? (useAi ? "Working… this can take a few minutes" : "Working…") : "Generate layout"}
            </button>
          </div>
          {busy && useAi && (
            <div className="box info" role="status">
              The AI is placing furniture and running the checker after each step. On the free Gemini tier the calls are spaced out to stay under its limit of 15 per minute, so a run can take a few minutes. Please wait.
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
              <div>Add the answer to the form or the text box and press Generate again.</div>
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
            {result.llm && (
              <p className="sub" data-testid="llm-used">Made with {result.llm.source}{result.llm.model ? `, model ${result.llm.model}` : ""}.</p>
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
