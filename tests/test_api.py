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
