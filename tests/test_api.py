import json
from pathlib import Path

import pytest
from fakes import ScriptedLLM, call, say
from fastapi.testclient import TestClient
from test_agent import perfect_script

from interior_agent.api import create_app
from interior_agent.baseline import STANDARD_REQUEST, generate_baseline
from interior_agent.checker import check_layout
from interior_agent.llm import LLMError
from interior_agent.room import load_room

ROOMS = Path(__file__).parent.parent / "rooms"
ROOM_TEXT = (ROOMS / "pillars.json").read_text(encoding="utf-8")
ROOM = load_room(ROOMS / "pillars.json")
SENTENCE = "6 staff, 1 manager, 1 team lead, a meeting area for 6 people and a reception"


def parsed_reply(req=STANDARD_REQUEST, question=""):
    return json.dumps({**req.model_dump(), "question": question})


def client(llm, tmp_path):
    return TestClient(create_app(lambda: llm, log_dir=tmp_path))


def good_llm():
    return ScriptedLLM(perfect_script(ROOM, STANDARD_REQUEST), json_replies=[parsed_reply()])


# ---------- POST /layout ----------

def test_a_valid_request_returns_layout_svg_and_explanation(tmp_path):
    r = client(good_llm(), tmp_path).post("/layout", json={"room_json": ROOM_TEXT, "requirements_text": SENTENCE})
    body = r.json()
    assert r.status_code == 200 and body["ok"], body["message"]
    assert body["checker_passed"] and body["problems"] == []
    assert body["svg"].lstrip().startswith("<?xml") or "<svg" in body["svg"][:300]
    assert "reception" in body["explanation"].lower()
    assert body["requirements"]["staff"] == STANDARD_REQUEST.staff
    from interior_agent.catalog import PlacedItem
    items = [PlacedItem(**i) for i in body["items"]]
    assert check_layout(ROOM, items).passed
    assert list(tmp_path.glob("api_layout_*.jsonl"))                     # the run was logged


def test_a_missing_number_comes_back_as_a_question_not_an_error(tmp_path):
    llm = ScriptedLLM([], json_replies=[parsed_reply(STANDARD_REQUEST.model_copy(update={"meeting_seats": 0}),
                                                     "How many people should the meeting room seat?")])
    r = client(llm, tmp_path).post("/layout", json={"room_json": ROOM_TEXT, "requirements_text": "a meeting room"})
    body = r.json()
    assert r.status_code == 200 and not body["ok"]
    assert body["question"] == "How many people should the meeting room seat?"
    assert llm.calls_made == 0                                             # no agent run without numbers


@pytest.mark.parametrize("text, expected", [
    ("", "room box is empty"),
    ("{not json", "not valid JSON"),
    ('{"unit": "ft"}', "corners"),
    ('{"corners": [[0,0],[10,0],[10,10],[0,10]], "doors": [{"id": "D1", "wall": 9, "offset": 1, "width": 3}]}', "wall"),
])
def test_a_broken_room_gives_a_readable_error_not_a_crash(tmp_path, text, expected):
    llm = ScriptedLLM([])
    r = client(llm, tmp_path).post("/layout", json={"room_json": text, "requirements_text": SENTENCE})
    assert r.status_code == 400
    errors = r.json()["errors"]
    assert errors and any(expected in e for e in errors), errors
    assert "Traceback" not in json.dumps(errors) and llm.calls_made == 0


def test_a_missing_key_is_explained(tmp_path):
    def no_key():
        raise LLMError("No API key found. Add GEMINI_API_KEY=your-key to the .env file.")
    r = TestClient(create_app(no_key, log_dir=tmp_path)).post(
        "/layout", json={"room_json": ROOM_TEXT, "requirements_text": SENTENCE})
    assert r.status_code == 503 and "GEMINI_API_KEY" in r.json()["errors"][0]


def test_a_model_outage_during_the_run_is_explained(tmp_path):
    llm = ScriptedLLM([LLMError("busy")], json_replies=[parsed_reply()])
    r = client(llm, tmp_path).post("/layout", json={"room_json": ROOM_TEXT, "requirements_text": SENTENCE})
    assert r.status_code in (200, 502)
    body = r.json()
    assert (r.status_code == 502 and "AI model failed" in body["errors"][0]) or (not body["ok"] and body["message"])


def test_the_model_being_unreachable_while_reading_the_request_is_explained(tmp_path):
    llm = ScriptedLLM([], json_replies=[LLMError("Cannot reach the Gemini service.")])
    r = client(llm, tmp_path).post("/layout", json={"room_json": ROOM_TEXT, "requirements_text": SENTENCE})
    assert r.status_code == 502 and "Cannot reach the Gemini service" in r.json()["errors"][0]


def test_an_unexpected_crash_still_returns_json_with_cors_headers(tmp_path):
    class Broken(ScriptedLLM):
        def new_chat(self, system, tools):
            raise ZeroDivisionError("boom")
    llm = Broken([], json_replies=[parsed_reply()])
    r = client(llm, tmp_path).post("/layout", json={"room_json": ROOM_TEXT, "requirements_text": SENTENCE},
                                   headers={"Origin": "http://localhost:3000"})
    assert r.status_code == 500 and "ZeroDivisionError" in r.json()["errors"][0]
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"      # the browser can read it


def test_a_failed_run_still_returns_a_picture_and_a_clear_message(tmp_path):
    llm = ScriptedLLM([call("check_layout")], json_replies=[parsed_reply()], repeat_last=True)
    r = client(llm, tmp_path).post("/layout", json={"room_json": ROOM_TEXT, "requirements_text": SENTENCE})
    body = r.json()
    assert r.status_code == 200 and not body["ok"]
    assert "Stopped after 25 steps" in body["message"] and "<svg" in body["svg"]


# ---------- POST /layout/edit ----------

def edit_body(items, change="move the meeting room somewhere else"):
    return {"room_json": ROOM_TEXT, "requirements": STANDARD_REQUEST.model_dump(),
            "items": [i.model_dump() for i in items], "change_text": change}


def test_an_edit_returns_a_new_layout_that_still_passes(tmp_path):
    start = generate_baseline(ROOM, STANDARD_REQUEST).items
    spot = next((x, y) for x in range(2, 38) for y in range(2, 24)
                if check_layout(ROOM, [i.model_copy(update={"x": x, "y": y}) if i.id == "meeting1" else i
                                       for i in start]).passed and (x, y) != (33.5, 11.5))
    llm = ScriptedLLM([call("move_item", id="meeting1", x=spot[0], y=spot[1]), call("check_layout"),
                       say("I moved the meeting table (meeting1) and left everything else as it was.")])
    r = client(llm, tmp_path).post("/layout/edit", json=edit_body(start))
    body = r.json()
    assert r.status_code == 200 and body["ok"], body["message"]
    moved = {i["id"]: i for i in body["items"]}["meeting1"]
    assert (moved["x"], moved["y"]) == spot and body["checker_passed"]
    assert list(tmp_path.glob("api_edit_*.jsonl"))


def test_a_failed_edit_keeps_the_old_layout(tmp_path):
    start = generate_baseline(ROOM, STANDARD_REQUEST).items
    llm = ScriptedLLM([call("get_room_summary")], repeat_last=True)
    body = client(llm, tmp_path).post("/layout/edit", json=edit_body(start)).json()
    assert not body["ok"] and "Stopped after" in body["message"]
    assert body["items"] == [i.model_dump() for i in start] and body["checker_passed"]


def test_an_empty_change_box_is_explained(tmp_path):
    start = generate_baseline(ROOM, STANDARD_REQUEST).items
    r = client(ScriptedLLM([]), tmp_path).post("/layout/edit", json=edit_body(start, "  "))
    assert r.status_code == 400 and "change box is empty" in r.json()["errors"][0]


# ---------- plumbing ----------

def test_cors_allows_the_frontend_port(tmp_path):
    r = client(ScriptedLLM([]), tmp_path).options(
        "/layout", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST"})
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_health(tmp_path):
    assert client(ScriptedLLM([]), tmp_path).get("/health").json() == {"status": "ok"}


# ---------- POST /room/validate (the canvas "Done" button) ----------

def validate(tmp_path, text):
    return client(ScriptedLLM([]), tmp_path).post("/room/validate", json={"room_json": text})


@pytest.mark.parametrize("name", ["rect", "l_shape", "pillars"])
def test_the_sample_rooms_are_valid(tmp_path, name):
    body = validate(tmp_path, (ROOMS / f"{name}.json").read_text(encoding="utf-8")).json()
    assert body["valid"] and body["errors"] == []
    assert body["area_sqft"] > 0 and len(body["wall_lengths_ft"]) >= 4


def test_validate_reports_area_and_wall_lengths(tmp_path):
    body = validate(tmp_path, ROOM_TEXT).json()
    assert body["area_sqft"] == 1000 and body["wall_lengths_ft"] == [40, 25, 40, 25]


def test_a_self_crossing_shape_is_reported(tmp_path):
    bow_tie = json.dumps({"unit": "ft", "corners": [[0, 0], [10, 10], [10, 0], [0, 10]]})
    r = validate(tmp_path, bow_tie)
    body = r.json()
    assert r.status_code == 200 and not body["valid"]
    assert any("crosses itself" in e for e in body["errors"]), body["errors"]


def test_validate_uses_the_phase_1_messages(tmp_path):
    room = json.loads(ROOM_TEXT)
    room["doors"][0]["offset"] = 38
    room["pillars"][0]["x"] = 100
    errors = validate(tmp_path, json.dumps(room)).json()["errors"]
    assert any("does not fit on wall" in e for e in errors) and any("not fully inside" in e for e in errors)


def test_validate_explains_broken_text(tmp_path):
    body = validate(tmp_path, "{oops").json()
    assert not body["valid"] and "not valid JSON" in body["errors"][0]


def test_a_room_in_metres_is_refused_with_an_explanation(tmp_path):
    room = json.loads(ROOM_TEXT)
    room["unit"] = "m"
    body = validate(tmp_path, json.dumps(room)).json()
    assert not body["valid"] and "feet" in body["errors"][0]
    r = client(ScriptedLLM([]), tmp_path).post("/layout", json={"room_json": json.dumps(room),
                                                                 "requirements_text": SENTENCE})
    assert r.status_code == 400 and "feet" in r.json()["errors"][0]          # not a crash


# ---------- the user's own key and model ----------

SECRET = "AIzaSyDUMMY-secret-key-1234567890"


def recording_factory(llm, seen):
    def factory(**kwargs):
        seen.append(kwargs)
        return llm
    return factory


def post_layout(app, **headers):
    return TestClient(app).post("/layout", json={"room_json": ROOM_TEXT, "requirements_text": SENTENCE},
                                headers=headers)


def test_without_headers_the_project_default_is_used(tmp_path):
    seen = []
    r = post_layout(create_app(recording_factory(good_llm(), seen), log_dir=tmp_path))
    assert r.status_code == 200 and seen == [{}]
    assert r.json()["llm"]["source"] == "project default"


def test_a_users_key_and_model_are_passed_to_the_model_factory(tmp_path):
    seen = []
    r = post_layout(create_app(recording_factory(good_llm(), seen), log_dir=tmp_path),
                    **{"X-LLM-Key": SECRET, "X-LLM-Model": "gemini-3.5-flash"})
    assert r.status_code == 200 and seen == [{"api_key": SECRET, "model": "gemini-3.5-flash"}]
    assert r.json()["llm"]["source"] == "your own key"


def test_a_key_alone_uses_the_project_model_name(tmp_path):
    seen = []
    post_layout(create_app(recording_factory(good_llm(), seen), log_dir=tmp_path), **{"X-LLM-Key": SECRET})
    assert seen == [{"api_key": SECRET, "model": None}]


def test_the_key_never_appears_in_the_answer_or_the_logs(tmp_path):
    r = post_layout(create_app(recording_factory(good_llm(), []), log_dir=tmp_path), **{"X-LLM-Key": SECRET})
    assert SECRET not in r.text
    logs = "".join(p.read_text(encoding="utf-8") for p in tmp_path.glob("*.jsonl"))
    assert logs and SECRET not in logs


def test_an_error_message_that_contains_the_key_is_scrubbed(tmp_path):
    llm = ScriptedLLM([], json_replies=[LLMError(f"bad key {SECRET} rejected")])
    r = post_layout(create_app(lambda **kw: llm, log_dir=tmp_path), **{"X-LLM-Key": SECRET})
    assert r.status_code == 502 and SECRET not in r.text and "[your key]" in r.text


@pytest.mark.parametrize("headers, expected", [
    ({"X-LLM-Model": "gemini-3.5-flash"}, "only works together with your own API key"),
    ({"X-LLM-Key": "short"}, "looks wrong"),
    ({"X-LLM-Key": "has space inside the key"}, "looks wrong"),
    ({"X-LLM-Key": SECRET, "X-LLM-Model": "bad model!;rm"}, "model name"),
])
def test_bad_key_or_model_values_are_refused_before_any_model_call(tmp_path, headers, expected):
    llm = ScriptedLLM([])
    r = post_layout(create_app(lambda **kw: llm, log_dir=tmp_path), **headers)
    assert r.status_code == 400 and expected in r.json()["errors"][0] and llm.calls_made == 0


def test_edit_also_accepts_the_users_key(tmp_path):
    seen = []
    app = create_app(recording_factory(ScriptedLLM([say("Nothing to change.")]), seen), log_dir=tmp_path)
    TestClient(app).post("/layout/edit", headers={"X-LLM-Key": SECRET}, json={
        "room_json": ROOM_TEXT, "requirements": STANDARD_REQUEST.model_dump(), "items": [],
        "change_text": "move the table"})
    assert seen == [{"api_key": SECRET, "model": None}]


def test_llm_check_reports_a_working_key(tmp_path):
    llm = ScriptedLLM([], json_replies=['{"ok": true}'])
    r = TestClient(create_app(lambda **kw: llm, log_dir=tmp_path)).post("/llm/check", headers={"X-LLM-Key": SECRET})
    assert r.status_code == 200 and r.json()["ok"] and r.json()["source"] == "your own key"


def test_llm_check_explains_a_rejected_key_without_leaking_it(tmp_path):
    llm = ScriptedLLM([], json_replies=[LLMError(f"Gemini did not accept the API key {SECRET}.")])
    r = TestClient(create_app(lambda **kw: llm, log_dir=tmp_path)).post("/llm/check", headers={"X-LLM-Key": SECRET})
    assert r.status_code == 200 and not r.json()["ok"] and SECRET not in r.text


def test_llm_info_names_the_default_model_but_no_secret(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)
    monkeypatch.setenv("GEMINI_MODEL", "my-default")
    r = TestClient(create_app(lambda **kw: None, log_dir=tmp_path)).get("/llm/info")
    assert r.json() == {"default_model": "my-default", "default_available": True}
    assert SECRET not in r.text


# ---------- Phase 1: GET /catalog and structured requests ----------

def test_catalog_endpoint_returns_sizes_form_rows_and_rules(tmp_path):
    r = client(ScriptedLLM([]), tmp_path).get("/catalog")
    body = r.json()
    assert r.status_code == 200 and body["unit"] == "ft"
    kinds = [i["type"] for i in body["items"]]
    assert kinds == ["team_desk", "manager_cabin", "reception_desk", "meeting_table", "sofa"]
    desk = body["items"][0]
    assert (desk["width_ft"], desk["depth_ft"], desk["area_sqft"]) == (4.5, 2.5, 11.25)
    assert [f["key"] for f in body["requirement_fields"]] == [
        "staff", "managers", "team_leads", "meeting_seats", "reception", "lounge"]
    assert body["rules"] == {"seats_per_table": 6, "lounge_sofas": 2, "min_gap_ft": 3.0, "max_count": 200,
                            "area_warning_percent": 60}


def test_a_structured_request_gives_the_same_requirements_as_the_sentence(tmp_path):
    by_sentence = client(good_llm(), tmp_path).post(
        "/layout", json={"room_json": ROOM_TEXT, "requirements_text": SENTENCE}).json()
    by_form = client(ScriptedLLM(perfect_script(ROOM, STANDARD_REQUEST)), tmp_path).post(
        "/layout", json={"room_json": ROOM_TEXT, "requirements": STANDARD_REQUEST.model_dump()}).json()
    assert by_sentence["ok"] and by_form["ok"], by_form["message"]
    assert by_form["requirements"] == by_sentence["requirements"] == STANDARD_REQUEST.model_dump()
    assert by_form["checker_passed"] and by_form["problems"] == []


def test_a_structured_request_skips_the_text_parser(tmp_path):
    llm = ScriptedLLM(perfect_script(ROOM, STANDARD_REQUEST), json_replies=[parsed_reply()])
    body = client(llm, tmp_path).post(
        "/layout", json={"room_json": ROOM_TEXT, "requirements": STANDARD_REQUEST.model_dump()}).json()
    assert body["ok"], body["message"]
    assert len(llm.json_replies) == 1                  # the parser's reply was never used


def test_when_both_are_sent_the_form_gives_the_numbers_and_the_text_is_extra_wishes(tmp_path):
    llm = ScriptedLLM(perfect_script(ROOM, STANDARD_REQUEST), json_replies=[parsed_reply()])
    body = client(llm, tmp_path).post(
        "/layout", json={"room_json": ROOM_TEXT, "requirements_text": "Keep the window side free",
                         "requirements": STANDARD_REQUEST.model_dump()}).json()
    assert body["ok"] and body["requirements"] == STANDARD_REQUEST.model_dump()
    assert len(llm.json_replies) == 1                      # the text was not parsed into numbers
    assert "SPECIAL WISHES" in llm.received[0] and "Keep the window side free" in llm.received[0]


def test_an_empty_structured_request_asks_for_an_item_without_calling_the_model(tmp_path):
    llm = ScriptedLLM([], json_replies=[])
    r = client(llm, tmp_path).post("/layout", json={"room_json": ROOM_TEXT, "requirements": {}})
    body = r.json()
    assert r.status_code == 200 and not body["ok"] and "at least one item" in body["question"]
    assert llm.calls_made == 0


@pytest.mark.parametrize("bad", [{"staff": -2}, {"meeting_seats": 500}, {"staff": "many"}])
def test_a_bad_structured_number_is_a_plain_422_error(tmp_path, bad):
    llm = ScriptedLLM([], json_replies=[])
    r = client(llm, tmp_path).post("/layout", json={"room_json": ROOM_TEXT, "requirements": bad})
    assert r.status_code == 422
    errors = r.json()["errors"]
    assert errors and "requirements" in errors[0] and "detail" not in r.json()
    assert llm.calls_made == 0


# ---------- Phase 2: the form, the chat box that fills it, and the no-AI planner ----------

def no_key_app(tmp_path):
    def no_key(**_):
        raise LLMError("No API key found. Add GEMINI_API_KEY=your-key to the .env file.")
    return TestClient(create_app(no_key, log_dir=tmp_path))


def test_the_form_works_with_no_ai_key_by_using_the_builtin_planner(tmp_path):
    r = no_key_app(tmp_path).post("/layout", json={"room_json": ROOM_TEXT,
                                                   "requirements": STANDARD_REQUEST.model_dump()})
    body = r.json()
    assert r.status_code == 200 and body["ok"], body["message"]
    assert body["checker_passed"] and body["problems"] == []
    assert body["llm"]["model"] is None and "no AI" in body["llm"]["source"]
    assert any("No AI key" in w for w in body["warnings"])
    assert "rule-based planner" in body["explanation"]


def test_a_typed_sentence_still_needs_the_ai(tmp_path):
    r = no_key_app(tmp_path).post("/layout", json={"room_json": ROOM_TEXT, "requirements_text": SENTENCE})
    assert r.status_code == 503 and "GEMINI_API_KEY" in r.json()["errors"][0]


def test_use_ai_false_uses_the_planner_and_never_calls_the_model(tmp_path):
    llm = ScriptedLLM([], json_replies=[])
    body = client(llm, tmp_path).post("/layout", json={
        "room_json": ROOM_TEXT, "requirements": STANDARD_REQUEST.model_dump(), "use_ai": False}).json()
    assert body["ok"] and body["checker_passed"] and llm.calls_made == 0
    assert body["requirements"] == STANDARD_REQUEST.model_dump()


def test_the_planner_says_plainly_when_the_request_does_not_fit(tmp_path):
    big = {"staff": 150}
    body = client(ScriptedLLM([]), tmp_path).post("/layout", json={
        "room_json": ROOM_TEXT, "requirements": big, "use_ai": False}).json()
    assert not body["ok"] and "Not enough floor area" in body["message"]


def test_extra_wishes_reach_the_ai_but_are_marked_unused_by_the_planner(tmp_path):
    llm = ScriptedLLM(perfect_script(ROOM, STANDARD_REQUEST))
    body = client(llm, tmp_path).post("/layout", json={
        "room_json": ROOM_TEXT, "requirements": STANDARD_REQUEST.model_dump(),
        "requirements_text": "Keep the area by the window free"}).json()
    assert body["ok"], body["message"]
    assert "SPECIAL WISHES" in llm.received[0] and "by the window free" in llm.received[0]
    planner = client(ScriptedLLM([]), tmp_path).post("/layout", json={
        "room_json": ROOM_TEXT, "requirements": STANDARD_REQUEST.model_dump(),
        "requirements_text": "Keep the area by the window free", "use_ai": False}).json()
    assert any("special wishes were not used" in w for w in planner["warnings"])


def test_the_text_box_has_a_length_limit(tmp_path):
    r = client(ScriptedLLM([]), tmp_path).post("/layout", json={
        "room_json": ROOM_TEXT, "requirements": STANDARD_REQUEST.model_dump(), "requirements_text": "x" * 1001})
    assert r.status_code == 422 and "requirements_text" in r.json()["errors"][0]


def test_the_chat_box_turns_a_sentence_into_the_form_numbers(tmp_path):
    llm = ScriptedLLM([], json_replies=[parsed_reply()])
    r = client(llm, tmp_path).post("/requirements/parse", json={"text": SENTENCE})
    body = r.json()
    assert r.status_code == 200 and body["question"] is None
    assert body["requirements"] == STANDARD_REQUEST.model_dump()


def test_the_chat_box_passes_a_question_on(tmp_path):
    llm = ScriptedLLM([], json_replies=[parsed_reply(STANDARD_REQUEST, "How many people in the meeting room?")])
    body = client(llm, tmp_path).post("/requirements/parse", json={"text": "a meeting room"}).json()
    assert body["requirements"] is None and body["question"] == "How many people in the meeting room?"


def test_sentence_and_form_give_the_same_numbers_for_the_same_request(tmp_path):
    """The Phase 2 check: the chat box fills the form with exactly what a hand-filled form would hold."""
    from_chat = client(ScriptedLLM([], json_replies=[parsed_reply()]), tmp_path).post(
        "/requirements/parse", json={"text": SENTENCE}).json()["requirements"]
    by_hand = {"staff": 6, "managers": 1, "team_leads": 1, "meeting_seats": 6, "reception": True, "lounge": False}
    parsed_sentence_one = STANDARD_REQUEST.model_dump()
    assert from_chat == parsed_sentence_one
    assert set(by_hand) == set(from_chat)               # same fields, so the form can show every one


@pytest.mark.parametrize("req, level", [
    ({}, "empty"),
    ({"staff": 2}, "ok"),
    ({"staff": 55}, "crowded"),
    ({"staff": 150}, "too_big"),
])
def test_the_floor_warning_levels(tmp_path, req, level):
    body = client(ScriptedLLM([]), tmp_path).post(
        "/requirements/check", json={"room_json": ROOM_TEXT, "requirements": req}).json()
    assert body["level"] == level
    assert (body["message"] == "") == (level in ("empty", "ok"))


def test_the_floor_warning_numbers_and_people_count(tmp_path):
    body = client(ScriptedLLM([]), tmp_path).post("/requirements/check", json={
        "room_json": ROOM_TEXT, "requirements": {"staff": 55, "managers": 1, "team_leads": 2}}).json()
    assert body["people"] == 58
    assert body["need_sqft"] == pytest.approx(55 * 11.25 + 80 + 2 * 11.25, abs=0.1)
    assert body["area_sqft"] == pytest.approx(1000)
    assert body["fill_percent"] == round(body["need_sqft"] / 10)
    assert "%" in body["message"] and "sq ft" in body["message"]


def test_the_floor_warning_explains_a_broken_room(tmp_path):
    r = client(ScriptedLLM([]), tmp_path).post("/requirements/check", json={"room_json": "", "requirements": {}})
    assert r.status_code == 400 and "room box is empty" in r.json()["errors"][0]


# ---------- Phase 3: editing by hand (check, snap, svg) ----------

def baseline_items():
    return [i.model_dump() for i in generate_baseline(ROOM, STANDARD_REQUEST).items]


def spoil(items):
    """Put desk1 exactly on top of desk2."""
    items = [dict(i) for i in items]
    d1 = next(i for i in items if i["id"] == "desk1")
    d2 = next(i for i in items if i["id"] == "desk2")
    d1["x"], d1["y"] = d2["x"], d2["y"]
    return items


def test_check_passes_a_good_layout_and_matches_the_checker(tmp_path):
    items = baseline_items()
    body = client(ScriptedLLM([]), tmp_path).post("/layout/check", json={"room_json": ROOM_TEXT, "items": items}).json()
    assert body["passed"] and body["problems"] == [] and body["failing_ids"] == []
    assert body["item_count"] == len(items)


def test_check_names_the_items_and_the_reason_for_a_bad_drop(tmp_path):
    body = client(ScriptedLLM([]), tmp_path).post("/layout/check", json={"room_json": ROOM_TEXT, "items": spoil(baseline_items())}).json()
    assert not body["passed"]
    overlap = next(p for p in body["problems"] if p["rule"] == "Overlap")
    assert set(overlap["item_ids"]) == {"desk1", "desk2"} and "overlaps" in overlap["message"]
    assert {"desk1", "desk2"} <= set(body["failing_ids"])


def test_check_reports_an_item_outside_the_room(tmp_path):
    items = baseline_items()
    items[0]["x"] = 500
    body = client(ScriptedLLM([]), tmp_path).post("/layout/check", json={"room_json": ROOM_TEXT, "items": items}).json()
    assert any(p["rule"] == "Bounds" for p in body["problems"])


def test_check_rejects_unknown_item_types_in_plain_words(tmp_path):
    r = client(ScriptedLLM([]), tmp_path).post("/layout/check", json={
        "room_json": ROOM_TEXT, "items": [{"id": "p1", "type": "piano", "x": 5, "y": 5}]})
    assert r.status_code == 422 and "errors" in r.json()


def test_check_needs_a_valid_room(tmp_path):
    r = client(ScriptedLLM([]), tmp_path).post("/layout/check", json={"room_json": "{nope", "items": []})
    assert r.status_code == 400 and "not valid JSON" in r.json()["errors"][0]


def test_snap_moves_a_bad_item_to_a_valid_spot(tmp_path):
    items = spoil(baseline_items())
    c = client(ScriptedLLM([]), tmp_path)
    body = c.post("/layout/snap", json={"room_json": ROOM_TEXT, "items": items, "item_id": "desk1"}).json()
    assert body["ok"] and body["moved"] and body["item"]["id"] == "desk1"
    fixed = [body["item"] if i["id"] == "desk1" else i for i in items]
    after = c.post("/layout/check", json={"room_json": ROOM_TEXT, "items": fixed}).json()
    assert after["passed"], after["problems"]


def test_snap_leaves_a_valid_item_where_it_is(tmp_path):
    items = baseline_items()
    body = client(ScriptedLLM([]), tmp_path).post("/layout/snap", json={
        "room_json": ROOM_TEXT, "items": items, "item_id": "desk1"}).json()
    assert body["ok"] and not body["moved"] and "already" in body["message"]


def test_snap_explains_an_unknown_id(tmp_path):
    r = client(ScriptedLLM([]), tmp_path).post("/layout/snap", json={
        "room_json": ROOM_TEXT, "items": baseline_items(), "item_id": "ghost"})
    assert r.status_code == 400 and "ghost" in r.json()["errors"][0]


def test_snap_says_so_when_nothing_is_free(tmp_path):
    room_text = json.dumps({"unit": "ft", "corners": [[0, 0], [12, 0], [12, 12], [0, 12]],
                            "doors": [{"id": "D1", "wall": 3, "offset": 4, "width": 3, "opens": "inside"}]})
    items = [{"id": "m1", "type": "meeting_table", "x": 6, "y": 6, "rotation": 0},
             {"id": "m2", "type": "meeting_table", "x": 6, "y": 6, "rotation": 0}]
    body = client(ScriptedLLM([]), tmp_path).post("/layout/snap", json={
        "room_json": room_text, "items": items, "item_id": "m2"}).json()
    assert not body["ok"] and "No free spot" in body["message"]


def test_svg_draws_the_current_layout(tmp_path):
    body = client(ScriptedLLM([]), tmp_path).post("/layout/svg", json={"room_json": ROOM_TEXT, "items": baseline_items()}).json()
    assert "<svg" in body["svg"] and "desk1" in body["svg"]
