"""FastAPI backend (Phase 6).

POST /layout       room JSON + requirements text  ->  layout, SVG, explanation
POST /layout/edit  current layout + change text   ->  new layout
GET  /health

Every problem the user can fix comes back as {"errors": ["plain sentence", ...]} with a 4xx code.
"""

import io
import json
import time
from collections.abc import Callable
from pathlib import Path

import matplotlib.pyplot as plt
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError

from interior_agent.agent import AgentResult, edit_layout, run_agent
from interior_agent.catalog import PlacedItem
from interior_agent.checker import check_layout
from interior_agent.draw import build_figure
from interior_agent.llm import LLM, GeminiLLM, LLMError
from interior_agent.parser import parse_requirements
from interior_agent.requirements import Requirements
from interior_agent.room import Room, floor_polygon, validate_room, wall_length

LOG_DIR = Path("logs")
FRONTEND_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000"]


# ---------- request bodies ----------

class LayoutRequest(BaseModel):
    room_json: str            # the text from the room box (a string, so broken JSON gives a readable error)
    requirements_text: str


class RoomRequest(BaseModel):
    room_json: str


class EditRequest(BaseModel):
    room_json: str
    requirements: Requirements
    items: list[PlacedItem]
    change_text: str


# ---------- helpers ----------

class UserError(Exception):
    """Something the user can fix. Becomes a 4xx answer with plain sentences."""

    def __init__(self, errors: list[str], status: int = 400):
        super().__init__("; ".join(errors))
        self.errors = errors
        self.status = status


def _pydantic_sentences(error: ValidationError) -> list[str]:
    sentences = []
    for e in error.errors():
        where = " > ".join(str(p) for p in e["loc"]) or "the room"
        sentences.append(f"Room data problem at '{where}': {e['msg']}.")
    return sentences


def read_room(text: str) -> Room:
    """Turn the room box text into a valid Room, or raise UserError with readable sentences."""
    if not text.strip():
        raise UserError(["The room box is empty. Paste the room JSON first."])
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise UserError([f"The room text is not valid JSON: {e.msg} (line {e.lineno}, column {e.colno})."])
    try:
        room = Room.model_validate(data)
    except ValidationError as e:
        raise UserError(_pydantic_sentences(e))
    problems = validate_room(room)
    if problems:
        raise UserError(problems)
    if room.unit != "ft":
        raise UserError([f'The layout tools work in feet, but this room uses "{room.unit}". '
                         'Change "unit" to "ft" and give every size in feet.'])
    return room


def render_svg(room: Room, items: list[PlacedItem]) -> str:
    fig, _ = build_figure(room, None, items)
    buffer = io.StringIO()
    with plt.rc_context({"svg.fonttype": "none"}):
        fig.savefig(buffer, format="svg", bbox_inches="tight")
    plt.close(fig)
    return buffer.getvalue()


def _answer(room: Room, req: Requirements, result: AgentResult, fallback: list[PlacedItem]) -> dict:
    """The JSON the web page receives. If the run failed, show the best layout we have."""
    items = result.items if result.ok else (result.items or fallback)
    check = check_layout(room, items) if items else None
    return {
        "ok": result.ok,
        "message": result.message,
        "question": None,
        "requirements": req.model_dump(),
        "items": [i.model_dump() for i in items],
        "svg": render_svg(room, items),
        "explanation": result.explanation,
        "warnings": result.warnings,
        "steps": result.steps,
        "checker_passed": bool(check and check.passed),
        "problems": [p.message for p in check.problems] if check else [],
    }


# ---------- the app ----------

def create_app(llm_factory: Callable[[], LLM] | None = None, log_dir: Path = LOG_DIR) -> FastAPI:
    """`llm_factory` lets tests plug in a fake model. The real one is created per request."""
    make_llm = llm_factory or GeminiLLM
    app = FastAPI(title="Interior layout agent")
    app.add_middleware(CORSMiddleware, allow_origins=FRONTEND_ORIGINS,
                       allow_methods=["*"], allow_headers=["*"])

    @app.exception_handler(UserError)
    async def _user_error(_, exc: UserError):
        return JSONResponse({"errors": exc.errors}, status_code=exc.status)

    def new_llm() -> LLM:
        try:
            return make_llm()
        except LLMError as e:
            raise UserError([f"The AI model is not set up: {e}"], 503)

    def log_file(kind: str) -> Path:
        return log_dir / f"api_{kind}_{time.strftime('%Y%m%d_%H%M%S')}.jsonl"

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.post("/room/validate")
    def validate(body: RoomRequest):
        """The Phase 1 validation, for the room canvas 'Done' button. Always answers 200."""
        try:
            room = read_room(body.room_json)
        except UserError as e:
            return {"valid": False, "errors": e.errors, "area_sqft": None, "wall_lengths_ft": []}
        return {"valid": True, "errors": [], "area_sqft": round(floor_polygon(room).area, 1),
                "wall_lengths_ft": [round(wall_length(room, n), 2) for n in range(len(room.corners))]}

    @app.post("/layout")
    def layout(body: LayoutRequest):
        room = read_room(body.room_json)
        llm = new_llm()
        try:
            parsed = parse_requirements(body.requirements_text, llm)
        except LLMError as e:
            raise UserError([f"The AI model failed: {e}"], 502)
        if parsed.question:
            return {"ok": False, "message": parsed.question, "question": parsed.question,
                    "requirements": None, "items": [], "svg": render_svg(room, []),
                    "explanation": "", "warnings": [], "steps": 0, "checker_passed": False, "problems": []}
        try:
            result = run_agent(room, parsed.requirements, llm, log_path=log_file("layout"))
        except LLMError as e:
            raise UserError([f"The AI model failed: {e}"], 502)
        except Exception as e:
            raise UserError([f"Unexpected problem while planning the layout: {type(e).__name__}: {e}"], 500)
        return _answer(room, parsed.requirements, result, [])

    @app.post("/layout/edit")
    def edit(body: EditRequest):
        room = read_room(body.room_json)
        if not body.change_text.strip():
            raise UserError(["The change box is empty. Say what you want to change."])
        llm = new_llm()
        try:
            result = edit_layout(room, body.requirements, body.items, body.change_text, llm,
                                 log_path=log_file("edit"))
        except LLMError as e:
            raise UserError([f"The AI model failed: {e}"], 502)
        except Exception as e:
            raise UserError([f"Unexpected problem while changing the layout: {type(e).__name__}: {e}"], 500)
        answer = _answer(room, body.requirements, result, body.items)
        if not result.ok:                       # keep what the user already had
            answer["items"] = [i.model_dump() for i in body.items]
            answer["svg"] = render_svg(room, body.items)
            check = check_layout(room, body.items)
            answer["checker_passed"] = check.passed
            answer["problems"] = [p.message for p in check.problems]
        return answer

    return app


app = create_app()
