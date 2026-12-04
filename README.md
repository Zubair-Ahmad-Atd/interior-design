# Interior layout agent

Describe an office room and what it needs, and the agent produces a 2D layout that our own
checker has verified. It has a Python backend (FastAPI) and a web page (Next.js).

## What you need installed

- Python 3.12 or newer and [uv](https://docs.astral.sh/uv/)
- Node.js 20 or newer (check with `node -v`)
- A Gemini API key

## One-time setup

Open PowerShell in the project folder (the one with `pyproject.toml`).

1. Install the Python packages:
   ```powershell
   uv sync
   uv add fastapi uvicorn google-genai python-dotenv
   uv add --dev httpx
   ```
2. Create a file named `.env` in the project folder with these two lines (no quotes, no spaces around `=`):
   ```
   GEMINI_API_KEY=your-key-here
   GEMINI_MODEL=gemini-3.5-flash-lite
   GEMINI_THINKING=medium
   GEMINI_RPM=12
   ```
   `GEMINI_THINKING` (`minimal`, `low`, `medium` or `high`) is how hard the model thinks before each step; `medium` suits the agent.
   `GEMINI_RPM` is the most model calls per minute the program allows itself. The free tier allows 15 per minute per model, and one run makes many calls, so the program spaces them out (a run then takes a few minutes). On a paid account set `GEMINI_RPM=0` to remove the spacing.
   Restart the backend after any change to `.env`.
   Never commit `.env` and never share the key. It must be listed in `.gitignore`.
3. Install the web page packages:
   ```powershell
   cd web
   npm install
   cd ..
   ```

## Bring your own model and key (optional)

On the page, click **AI settings** at the top right. Choose **Built-in AI** (the default, nothing to set up) or **My own AI account** and follow the three steps shown to get and paste a free Gemini key.

- Built-in AI: the project's own key and model from `.env` are used.
- Paste your own Gemini key (from Google AI Studio) to use your own quota. You can also type a model name; a model name needs your key too, so nobody can pick a model on the project's key.
- **Test** makes one tiny model call so a wrong key or model name shows up before a long run.
- **Clear** removes both. By default they are kept for this browser tab only. "Remember on this device" keeps them in this browser until you clear them.

How it works: the page sends the key in the `X-LLM-Key` header (and the model in `X-LLM-Model`) with `/layout`, `/layout/edit` and `/llm/check`. The backend uses it for that one request. It is never stored, written to the logs, or sent back (error messages have it removed). If you host the backend, use HTTPS so the key is protected on the way. The result shows "Made with your own key" or "Made with project default".

| Endpoint | Purpose |
|---|---|
| `GET /llm/info` | The project's default model name and whether a default key exists (no secrets) |
| `POST /llm/check` | One tiny model call with the headers above |

## Start the backend (terminal 1)

```powershell
uv run uvicorn interior_agent.api:app --port 8000
```
Check it: open http://localhost:8000/health in a browser. You should see `{"status":"ok"}`.
(The automatic API docs are at http://localhost:8000/docs.)

## Start the web page (terminal 2)

```powershell
cd web
npm run dev
```
Open http://localhost:3000.

## Use it

1. Draw the room on the canvas (see "Draw the room on the canvas" below), or choose "Paste JSON" and pick a sample room or paste your own.
2. Type what the office needs, for example: `6 staff, 1 manager, 1 team lead, a meeting area for 6 people and a reception`.
3. Press **Generate layout**. A run can take a minute because the AI places furniture and the checker runs after each step.
4. Read the drawing and the explanation. **Download SVG** saves the picture.
5. To change something, type it in the change box (for example `move the meeting room next to the window`) and press **Apply change**. The result is checked again.

If the requirements miss a number (for example "a meeting room" with no seat count), the page asks a question instead of guessing. Answer it in the requirements box and generate again.

## Draw the room on the canvas

The canvas is the "Draw on canvas" tab in step 1. The backend must be running, because **Done** checks the room with the same Phase 1 validation the agent uses.

1. **Outline.** With "Draw outline" selected, click once per corner. Corners snap to a 0.5 ft grid and each wall shows its length. Click the first corner again (or press **Close shape**) to finish. Clockwise or counter-clockwise, starting anywhere, is fine: the export puts the corners in the standard order and renumbers doors and windows to match.
2. **Wall length.** Choose "Select / edit", click a wall, type its exact length and press Enter. The far end of the wall moves. With "Keep right angles" ticked (the default) the next wall moves along if it meets this one at 90 degrees, so a rectangle stays a rectangle.
3. **Pillars, doors, windows.** Choose the tool, then click inside the room (pillar) or on a wall (door, window). A side panel opens with the numbers: pillar x, y, width, depth, height; door and window wall, offset from the wall's start corner, width, and for a door whether it opens inside or outside. Doors and windows are always attached to a wall.
4. **Move things.** In "Select / edit" you can drag corners and pillars (they snap to the grid). Delete removes the selected item, Ctrl+Z or **Undo** takes a step back, **Clear** starts again (Undo brings it back).
5. **Done.** Runs the validation. Errors appear beside the canvas in plain words. A shape that crosses itself is drawn in red straight away, and **Export JSON** stays disabled until the room passes and has not changed since.
6. **Export and import.** **Export JSON** saves `room.json` in the same format as the sample rooms. **Import room file** loads such a file back (and validates it). A valid room is also used automatically as the room for step 2.

The canvas works in feet only (the furniture catalog is in feet). A room file that says `"unit": "m"` is refused with an explanation.

### Why Konva and not Fabric.js

I did not build the page with both, so this comes from how each library is designed, not from a side-by-side test.

| | Konva (`react-konva`) | Fabric.js |
|---|---|---|
| Style | Shapes are React components, so the picture is drawn from the room data in React state. | An object model you create and change with method calls, separate from React state. |
| Built in | Layers, hit testing, dragging, drag snapping. | Selection handles, resize and rotate, grouping, text editing, free drawing, SVG import and export. |
| React | Official binding. | No official binding; you connect it yourself. |
| Fit for this page | The room is data (corners, pillars, openings) that must stay the single source of truth, and the numbers are edited in normal React panels. | Better if users should freely scale and rotate furniture with handles, or import SVG floor plans. |

We use Konva because the room JSON is the truth and the canvas just draws it. If Phase 8 or later needs handle-based editing of furniture, Fabric.js is worth trying then.

## Errors you may see

| Message | What to do |
|---|---|
| Cannot reach the backend | Start the backend (terminal 1) and check port 8000. |
| The room text is not valid JSON | Fix the JSON. The message gives the line and column. |
| Room data problem at ... | A field is missing or has the wrong type. The message names the field. |
| The AI model is not set up | Check `.env` (see setup step 2). |
| The AI model failed (code 429) | Rate limit. "Too many requests per minute": wait a minute (the program already waits and retries when Gemini says how long). "Daily quota used up": it resets at midnight Pacific time (about 13:00 in Pakistan), or switch model or enable billing. |
| The AI model failed | The model service is busy or unreachable. Wait and try again. |
| Stopped after 25 steps | The AI could not finish. The best layout so far is drawn and the checker problems are listed. |

## If the backend runs on another address

The web page calls `http://localhost:8000` by default. To change it, create `web/.env.local` containing
`NEXT_PUBLIC_API_URL=http://your-address:8000` and restart `npm run dev`. The backend allows the page
on ports 3000 only (see `FRONTEND_ORIGINS` in `src/interior_agent/api.py`).

## Tests

```powershell
uv run pytest
cd web
npm test
```
`npm test` checks the canvas geometry (snapping, wall lengths, corner order, crossing, export and import) with Node's built-in test runner.
The tests use a scripted stand-in for the AI, so they need no key and no internet.
To also test against the real model (uses your quota):
```powershell
$env:RUN_LIVE = "1"; uv run pytest tests/test_live.py -s
```

## API

| Endpoint | In | Out |
|---|---|---|
| `POST /layout` | `room_json` (text), `requirements_text` | `ok`, `message`, `question`, `requirements`, `items`, `svg`, `explanation`, `warnings`, `steps`, `checker_passed`, `problems` |
| `POST /layout/edit` | `room_json`, `requirements`, `items`, `change_text` | same as above |
| `POST /room/validate` | `room_json` | `valid`, `errors`, `area_sqft`, `wall_lengths_ft` (always code 200) |
| `GET /health` | | `{"status": "ok"}` |

User mistakes come back as `{"errors": ["plain sentence", ...]}` with code 400 (503 or 502 if the AI model is unavailable).
Every run writes a step-by-step log to `logs/api_*.jsonl`.


## Input form and text box (Phase 2)

Step 2 of the page has two ways to say what the office needs, and you can use both:

- **Form**: + and - buttons for staff desks, managers, team leads and meeting seats, and Yes/No switches for reception and lounge. A warning appears when the items would fill more than 60% of the floor.
- **Text box**: type a sentence and press *Fill the form from my text* to set the numbers (this needs the AI). Anything else you type, such as "keep the window side free", is sent to the AI planner as extra wishes.

Untick *Use the AI planner* for an instant layout from the built-in rule-based planner. The form also falls back to this planner when no AI key is set up.

Test it: `uv run pytest` and, in the `web` folder, `npm test`.

## Phase 3 - Editable 2D (drag and drop)

- Backend: `POST /layout/check` (rule problems in plain words, no AI), `POST /layout/snap` (nearest free spot), `POST /layout/svg` (draw the current items).
- Web: `web/lib/layout.mjs` (history of the last 50 states, move/rotate/add/delete), `web/app/LayoutEditor.js` (react-konva canvas), and the shared state in `web/app/page.js`.
- Walls, door, windows and pillars are locked. Items drag in 0.5 ft steps; a bad drop turns red with the reason; "Snap to nearest free spot" fixes it.
- Keys: R rotate, Delete remove, Ctrl+Z undo, Ctrl+Y redo.

## Phase 4 - Sizes in feet and click-to-click distance

- Every item shows "L x W ft" (swapped when rotated) and every wall shows its length; the **Show sizes** box turns them off.
- **Measure**: click item A then item B to draw the edge-to-edge line with its length in feet (red under 3 ft, green otherwise). A third click starts again, Esc clears.
- The distance code is `web/lib/measure.mjs`. `web/lib/measure.fixture.json` holds 123 pairs with the Shapely distance from the checker's own `footprint()`. Rewrite it with `PYTHONPATH=src python scripts/make_measure_fixture.py`.

## Phase 5 - Downloadable explanation with the 2D

- `POST /layout/export` (room, current items, first items, explanation, format `svg`/`pdf`/`txt`) re-checks the layout, redraws it with sizes in feet and returns the file.
- Every file holds the drawing, the AI's explanation and a code-written **Details** section: checker result, what changed since the first version, every item with its size, and edge-to-edge distances.
- The page has three buttons: Download SVG, PDF, TXT.

## Phase 6 - 3D view of the current 2D

- `web/lib/scene3d.mjs` turns the shared layout into shapes (floor, 9 ft walls with door and window gaps, pillars, furniture at catalog size, camera presets, cutaway). `web/lib/scene3d.test.mjs` tests it with `npm test`.
- `web/app/Room3D.js` draws them with three.js and react-three-fiber. It is loaded only when the **3D view** tab is opened.
- Controls: drag to orbit, wheel or pinch to zoom, right-drag to pan. Buttons: Top, Front, Corner, Walkthrough (eye height 5.5 ft), Cutaway walls. Click a piece of furniture to select it; the same selection shows in the 2D editor.
- After pulling this phase run `npm install` in `web/` (adds three, @react-three/fiber, @react-three/drei).

## Phase 7 - Downloadable 3D

Three buttons in the 3D tab, all built in the browser:

- **Download PNG**: the 3D view exactly as drawn (the canvas keeps its drawing buffer).
- **Download GLB**: a clean model for Blender or Windows 3D Viewer, made with `GLTFExporter` in binary mode. It holds only the room (no ground, lights, selection outline, red tint or cutaway; walls full height). The whole room hangs under one node scaled by 0.3048, so a 30 ft room is about 9.1 m.
- **Download IFC (Revit)**: an IFC2X3 text file written by `web/lib/ifc.mjs`. In Revit use File > Open > IFC (or Insert > Link IFC). The floor is an IfcSlab, wall pieces IfcWall, window glass IfcPlate, pillars IfcColumn, each furniture item one IfcFurnishingElement named with its id and size. Units are metres.

Files are named `interior-3d-YYYY-MM-DD.png` / `.glb` / `.ifc`. Rules and tests: `web/lib/export3d.mjs`, `web/lib/ifc.mjs`.
