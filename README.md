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
   ```
   Never commit `.env` and never share the key. It must be listed in `.gitignore`.
3. Install the web page packages:
   ```powershell
   cd web
   npm install
   cd ..
   ```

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

1. Pick a sample room (or paste your own room JSON).
2. Type what the office needs, for example: `6 staff, 1 manager, 1 team lead, a meeting area for 6 people and a reception`.
3. Press **Generate layout**. A run can take a minute because the AI places furniture and the checker runs after each step.
4. Read the drawing and the explanation. **Download SVG** saves the picture.
5. To change something, type it in the change box (for example `move the meeting room next to the window`) and press **Apply change**. The result is checked again.

If the requirements miss a number (for example "a meeting room" with no seat count), the page asks a question instead of guessing. Answer it in the requirements box and generate again.

## Errors you may see

| Message | What to do |
|---|---|
| Cannot reach the backend | Start the backend (terminal 1) and check port 8000. |
| The room text is not valid JSON | Fix the JSON. The message gives the line and column. |
| Room data problem at ... | A field is missing or has the wrong type. The message names the field. |
| The AI model is not set up | Check `.env` (see setup step 2). |
| The AI model failed | The model service is busy or your quota is used up. Wait and try again. |
| Stopped after 25 steps | The AI could not finish. The best layout so far is drawn and the checker problems are listed. |

## If the backend runs on another address

The web page calls `http://localhost:8000` by default. To change it, create `web/.env.local` containing
`NEXT_PUBLIC_API_URL=http://your-address:8000` and restart `npm run dev`. The backend allows the page
on ports 3000 only (see `FRONTEND_ORIGINS` in `src/interior_agent/api.py`).

## Tests

```powershell
uv run pytest
```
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
| `GET /health` | | `{"status": "ok"}` |

User mistakes come back as `{"errors": ["plain sentence", ...]}` with code 400 (503 or 502 if the AI model is unavailable).
Every run writes a step-by-step log to `logs/api_*.jsonl`.
