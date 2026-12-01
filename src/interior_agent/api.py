"""FastAPI backend (Phase 6).

POST /layout       room JSON + the form's numbers and/or the text box  ->  layout, SVG, explanation
                   (text only: parsed into numbers; form only: used as is;
                   both: the form gives the numbers and the text is extra wishes)
GET  /catalog      item types with sizes in feet, the form's rows, and the fixed rules
POST /layout/edit  current layout + change text   ->  new layout
POST /layout/check   room + items  ->  the checker's problems in plain words (the editor calls it after every move)
POST /layout/snap    room + items + one item id  ->  the nearest free spot for that item
POST /layout/svg     room + items  ->  the drawing of the current layout
POST /layout/export  room + items + first items + explanation + format (svg, pdf, txt)  ->  the file to download
POST /requirements/parse  a sentence  ->  the form's numbers (the chat box fills the form)
POST /requirements/check  room + form numbers  ->  how full the floor would be (the warning)
POST /llm/check    try the model (and the user's own key, if sent) with one tiny call
GET  /llm/info     which model the project uses by default
GET  /health

A user may bring their own Gemini key and model with the headers X-LLM-Key and X-LLM-Model.
Without them the project's key and model from .env are used. The key is used for that one
request only: it is never stored, logged or sent back.

Every problem the user can fix comes back as {"errors": ["plain sentence", ...]} with a 4xx code.
"""

import io
import json
import re
import time
from dataclasses import dataclass
from collections.abc import Callable
from pathlib import Path

import matplotlib.pyplot as plt
from fastapi import FastAPI, Header
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field, ValidationError

from interior_agent.agent import AgentResult, edit_layout, run_agent
from interior_agent.baseline import baseline_explanation, generate_baseline
from interior_agent.catalog import PlacedItem, catalog_listing
from interior_agent.checker import MIN_GAP_FT, check_layout
from interior_agent.draw import build_figure
from interior_agent.export import FORMATS, export_layout
from interior_agent.llm import LLM, GeminiLLM, LLMError, default_model, has_default_key
from interior_agent.parser import parse_requirements
from interior_agent.requirements import (AREA_WARNING_RATIO, LOUNGE_SOFAS, MAX_COUNT, SEATS_PER_TABLE,
                                         Requirements, requirement_fields)
from interior_agent.room import Room, floor_polygon, validate_room, wall_length
from interior_agent.tools import Workspace
from interior_agent.verify import fill_report

LOG_DIR = Path("logs")
FRONTEND_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000"]


# ---------- request bodies ----------

class LayoutRequest(BaseModel):
    room_json: str            # the text from the room box (a string, so broken JSON gives a readable error)
    requirements_text: str = Field("", max_length=1000)   # the text box
    requirements: Requirements | None = None  # the form's numbers
    # Text only: the sentence is parsed into numbers (as in the MVP).
    # Form only: the numbers are used as they are.
    # Both: the form decides the numbers and the text box is extra wishes for the AI planner.
    use_ai: bool = True                       # False: the built-in rule-based planner, instant, no AI


class ParseRequest(BaseModel):
    text: str


class FillRequest(BaseModel):
    room_json: str
    requirements: Requirements


class RoomRequest(BaseModel):
    room_json: str


class LayoutItems(BaseModel):
    room_json: str
    items: list[PlacedItem] = Field(max_length=300)


class ExportRequest(LayoutItems):
    format: str = "pdf"
    original_items: list[PlacedItem] | None = Field(default=None, max_length=300)   # the AI's first version
    explanation: str = Field(default="", max_length=6000)


class SnapRequest(LayoutItems):
    item_id: str


class EditRequest(BaseModel):
    room_json: str
    requirements: Requirements
    items: list[PlacedItem]
    change_text: str


# ---------- the user's own model and key ----------

MODEL_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,79}$")
KEY_PATTERN = re.compile(r"^[\x21-\x7e]{10,300}$")          # visible characters only, no spaces


@dataclass(frozen=True)
class LLMChoice:
    """What the user asked for. Empty means: use the project's own key and model."""
    key: str | None = None
    model: str | None = None

    @property
    def custom(self) -> bool:
        return self.key is not None


# ---------- helpers ----------

class UserError(Exception):
    """Something the user can fix. Becomes a 4xx answer with plain sentences."""

    def __init__(self, errors: list[str], status: int = 400):
        super().__init__("; ".join(errors))
        self.errors = errors
        self.status = status


def _request_sentences(error: RequestValidationError) -> list[str]:
    """Plain sentences for a bad request body (for example a negative number in the form)."""
    sentences = []
    for e in error.errors():
        where = " > ".join(str(p) for p in e["loc"] if p != "body") or "the request"
        sentences.append(f"Request problem at '{where}': {e['msg']}.")
    return sentences


def _pydantic_sentences(error: ValidationError) -> list[str]:
    sentences = []
    for e in error.errors():
        where = " > ".join(str(p) for p in e["loc"]) or "the room"
        sentences.append(f"Room data problem at '{where}': {e['msg']}.")
    return sentences


def read_llm_choice(key: str | None, model: str | None) -> LLMChoice:
    """Check the optional X-LLM-Key / X-LLM-Model headers. Raises UserError with a plain sentence."""
    key = (key or "").strip() or None
    model = (model or "").strip() or None
    if model and not key:
        raise UserError(["A model name only works together with your own API key. "
                         "Add your key too, or clear the model box to use the project's model."])
    if key and not KEY_PATTERN.match(key):
        raise UserError(["The API key looks wrong: it should be one piece of text with no spaces "
                         "(at least 10 characters). Copy it again from Google AI Studio."])
    if model and not MODEL_PATTERN.match(model):
        raise UserError([f'The model name "{model[:40]}" looks wrong. Use letters, digits and - . : / only, '
                         "for example gemini-3.5-flash-lite."])
    return LLMChoice(key, model)


def scrub(text: str, choice: LLMChoice) -> str:
    """Never let a user's key leave in a message, even by accident."""
    return text.replace(choice.key, "[your key]") if choice.key else text


def llm_info(llm: LLM, choice: LLMChoice) -> dict:
    """Which key and model this request used (no secrets)."""
    return {"source": "your own key" if choice.custom else "project default",
            "model": getattr(llm, "model", None) or choice.model or default_model()}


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


BASELINE_INFO = {"source": "the built-in rule-based planner (no AI)", "model": None}


def baseline_result(room: Room, req: Requirements, notes: str, why: str | None) -> AgentResult:
    """A layout made by code alone: instant, no AI, always checked."""
    made = generate_baseline(room, req)
    warnings = [why] if why else []
    if notes.strip():
        warnings.append("Your special wishes were not used: only the AI planner reads them.")
    if made.ok:
        return AgentResult(True, made.items, baseline_explanation(req, made.items),
                           "Layout passes the checker (made by the built-in planner, no AI).", 0, warnings)
    return AgentResult(False, made.items, "", " ".join(made.messages), 0, warnings)


def question_answer(room: Room, question: str, llm_details: dict | None) -> dict:
    """The answer shape for 'one more detail needed'."""
    return {"ok": False, "message": question, "question": question,
            "requirements": None, "items": [], "svg": render_svg(room, []),
            "explanation": "", "warnings": [], "steps": 0, "checker_passed": False, "problems": [],
            "llm": llm_details}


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

def create_app(llm_factory: Callable[..., LLM] | None = None, log_dir: Path = LOG_DIR) -> FastAPI:
    """`llm_factory` lets tests plug in a fake model. The real one is created per request."""
    make_llm = llm_factory or GeminiLLM
    app = FastAPI(title="Interior layout agent")
    app.add_middleware(CORSMiddleware, allow_origins=FRONTEND_ORIGINS,
                       allow_methods=["*"], allow_headers=["*"])

    @app.exception_handler(UserError)
    async def _user_error(_, exc: UserError):
        return JSONResponse({"errors": exc.errors}, status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def _bad_body(_, exc: RequestValidationError):
        return JSONResponse({"errors": _request_sentences(exc)}, status_code=422)

    def new_llm(choice: LLMChoice) -> LLM:
        try:
            if choice.custom:
                return make_llm(api_key=choice.key, model=choice.model)
            return make_llm()
        except LLMError as e:
            raise UserError([f"The AI model is not set up: {scrub(str(e), choice)}"], 503)

    def log_file(kind: str) -> Path:
        return log_dir / f"api_{kind}_{time.strftime('%Y%m%d_%H%M%S')}.jsonl"

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/catalog")
    def catalog():
        """One list for every screen: item sizes in feet, the form's rows, and the fixed rules."""
        return {"unit": "ft", "items": catalog_listing(), "requirement_fields": requirement_fields(),
                "rules": {"seats_per_table": SEATS_PER_TABLE, "lounge_sofas": LOUNGE_SOFAS,
                          "min_gap_ft": MIN_GAP_FT, "max_count": MAX_COUNT,
                          "area_warning_percent": round(AREA_WARNING_RATIO * 100)}}

    @app.get("/llm/info")
    def info():
        """Shown in the settings panel. Says nothing secret."""
        return {"default_model": default_model(), "default_available": has_default_key()}

    @app.post("/llm/check")
    def check(x_llm_key: str | None = Header(default=None), x_llm_model: str | None = Header(default=None)):
        """One tiny model call, so a wrong key or model name is found before a long run. Always 200."""
        choice = read_llm_choice(x_llm_key, x_llm_model)
        llm = new_llm(choice)
        details = llm_info(llm, choice)
        try:
            llm.parse_json("Answer with JSON only.", 'Reply with {"ok": true}.',
                           {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]})
        except LLMError as e:
            return {"ok": False, "message": scrub(str(e), choice), **details}
        return {"ok": True, "message": f"It works: {details['source']}, model {details['model']}.", **details}

    @app.post("/room/validate")
    def validate(body: RoomRequest):
        """The Phase 1 validation, for the room canvas 'Done' button. Always answers 200."""
        try:
            room = read_room(body.room_json)
        except UserError as e:
            return {"valid": False, "errors": e.errors, "area_sqft": None, "wall_lengths_ft": []}
        return {"valid": True, "errors": [], "area_sqft": round(floor_polygon(room).area, 1),
                "wall_lengths_ft": [round(wall_length(room, n), 2) for n in range(len(room.corners))]}

    @app.post("/layout/check")
    def check_items(body: LayoutItems):
        """The same checker as before, for a layout the user edited by hand. No AI is used."""
        room = read_room(body.room_json)
        result = check_layout(room, body.items)
        return {"passed": result.passed, "item_count": len(body.items),
                "problems": [{"rule": p.rule, "item_ids": list(p.item_ids), "message": p.message}
                             for p in result.problems],
                "failing_ids": sorted(result.failing_ids)}

    @app.post("/layout/snap")
    def snap(body: SnapRequest):
        """Move one item to the closest spot where it breaks no rule (the other items stay put)."""
        room = read_room(body.room_json)
        item = next((i for i in body.items if i.id == body.item_id), None)
        if item is None:
            raise UserError([f"There is no item with the id '{body.item_id}' in this layout."])
        others = [i for i in body.items if i.id != item.id]
        if not any(item.id in p.item_ids for p in check_layout(room, body.items).problems):
            return {"ok": True, "moved": False, "item": item.model_dump(),
                    "message": f"{item.id} is already in a valid spot."}
        spot = Workspace(room, body.items).nearest_free_spot(item, others)
        if spot is None:
            return {"ok": False, "moved": False, "item": item.model_dump(),
                    "message": f"No free spot was found for {item.id}. Try removing or moving another item first."}
        moved = item.model_copy(update=spot)
        return {"ok": True, "moved": True, "item": moved.model_dump(),
                "message": f"{item.id} was moved to the nearest free spot."}

    @app.post("/layout/svg")
    def svg(body: LayoutItems):
        """The drawing of the current layout (used by the download button, so it is never out of date)."""
        return {"svg": render_svg(read_room(body.room_json), body.items)}

    @app.post("/layout/export")
    def export(body: ExportRequest):
        """Download the current layout: the drawing, the explanation and a code-written Details section."""
        if body.format not in FORMATS:
            raise UserError([f"The format must be one of: {', '.join(FORMATS)}."], 422)
        if not body.items:
            raise UserError(["There are no items to export. Generate a layout first."])
        room = read_room(body.room_json)
        data = export_layout(room, body.items, body.original_items, body.explanation, body.format)
        return Response(data, media_type=FORMATS[body.format],
                        headers={"Content-Disposition": f'attachment; filename="layout.{body.format}"'})

    @app.post("/requirements/parse")
    def parse(body: ParseRequest, x_llm_key: str | None = Header(default=None),
              x_llm_model: str | None = Header(default=None)):
        """The chat box: turn a sentence into the form's numbers (nothing is planned yet)."""
        choice = read_llm_choice(x_llm_key, x_llm_model)
        llm = new_llm(choice)
        try:
            parsed = parse_requirements(body.text, llm)
        except LLMError as e:
            raise UserError([f"The AI model failed: {scrub(str(e), choice)}"], 502)
        return {"requirements": parsed.requirements.model_dump() if parsed.requirements else None,
                "question": parsed.question, "llm": llm_info(llm, choice)}

    @app.post("/requirements/check")
    def fill(body: FillRequest):
        """How full the floor would be, for the warning under the form. No AI is used."""
        return fill_report(read_room(body.room_json), body.requirements)

    @app.post("/layout")
    def layout(body: LayoutRequest, x_llm_key: str | None = Header(default=None),
               x_llm_model: str | None = Header(default=None)):
        choice = read_llm_choice(x_llm_key, x_llm_model)
        room = read_room(body.room_json)
        notes = body.requirements_text.strip()   # with a form request, the text is extra wishes
        if body.requirements is not None:        # the form sent the numbers: no parser needed
            req = body.requirements
            if req == Requirements():
                return question_answer(room, "Nothing is selected yet. Add at least one item, "
                                             "for example 1 staff desk.", None)
            if not body.use_ai:                  # the user chose the instant planner
                return {**_answer(room, req, baseline_result(room, req, notes, None), []),
                        "llm": BASELINE_INFO}
            try:
                llm = new_llm(choice)
            except UserError as e:
                if e.status == 503 and not choice.custom:      # no AI key is set up: do not fail
                    why = "No AI key is set up, so the built-in rule-based planner made this layout."
                    return {**_answer(room, req, baseline_result(room, req, notes, why), []),
                            "llm": BASELINE_INFO}
                raise
        else:
            llm = new_llm(choice)
            try:
                parsed = parse_requirements(body.requirements_text, llm)
            except LLMError as e:
                raise UserError([f"The AI model failed: {scrub(str(e), choice)}"], 502)
            if parsed.question:
                return question_answer(room, parsed.question, llm_info(llm, choice))
            req = parsed.requirements
        try:
            result = run_agent(room, req, llm, log_path=log_file("layout"), notes=notes)
        except LLMError as e:
            raise UserError([f"The AI model failed: {scrub(str(e), choice)}"], 502)
        except Exception as e:
            raise UserError([scrub(f"Unexpected problem while planning the layout: {type(e).__name__}: {e}",
                                   choice)], 500)
        return {**_answer(room, req, result, []), "llm": llm_info(llm, choice)}

    @app.post("/layout/edit")
    def edit(body: EditRequest, x_llm_key: str | None = Header(default=None),
             x_llm_model: str | None = Header(default=None)):
        choice = read_llm_choice(x_llm_key, x_llm_model)
        room = read_room(body.room_json)
        if not body.change_text.strip():
            raise UserError(["The change box is empty. Say what you want to change."])
        llm = new_llm(choice)
        try:
            result = edit_layout(room, body.requirements, body.items, body.change_text, llm,
                                 log_path=log_file("edit"))
        except LLMError as e:
            raise UserError([f"The AI model failed: {scrub(str(e), choice)}"], 502)
        except Exception as e:
            raise UserError([scrub(f"Unexpected problem while changing the layout: {type(e).__name__}: {e}",
                                   choice)], 500)
        answer = {**_answer(room, body.requirements, result, body.items), "llm": llm_info(llm, choice)}
        if not result.ok:                       # keep what the user already had
            answer["items"] = [i.model_dump() for i in body.items]
            answer["svg"] = render_svg(room, body.items)
            check = check_layout(room, body.items)
            answer["checker_passed"] = check.passed
            answer["problems"] = [p.message for p in check.problems]
        return answer

    return app


app = create_app()
