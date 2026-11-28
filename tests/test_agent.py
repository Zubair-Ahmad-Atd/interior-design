import json
from pathlib import Path

import pytest
from fakes import ScriptedLLM, call, calls, say

from interior_agent.agent import MAX_STEPS, edit_layout, run_agent
from interior_agent.baseline import STANDARD_REQUEST, generate_baseline
from interior_agent.checker import check_layout
from interior_agent.llm import LLMError
from interior_agent.requirements import Requirements
from interior_agent.room import Room, load_room
from interior_agent.tools import Workspace

ROOMS = Path(__file__).parent.parent / "rooms"
ROOM_FILES = ["rect.json", "l_shape.json", "pillars.json"]


def place(item):
    return ("place_item", {"type": item.type, "x": item.x, "y": item.y, "rotation": item.rotation})


def perfect_script(room, req):
    """What a perfect model would do: place the baseline layout, check it, explain it."""
    items = generate_baseline(room, req).items
    steps = [call("get_room_summary"), calls(*[place(i) for i in items]), call("check_layout")]
    ws = Workspace(room)
    for i in items:
        ws.call(*place(i))
    m = json.loads(ws.call("check_layout", {}))["measurements"]
    steps.append(say(
        f"The reception (reception1) is {m['reception1 to main door (ft)']} ft from the main door "
        f"so visitors meet it first. The meeting table (meeting1) is {m['meeting1 to reception1 (ft)']} ft "
        f"from reception. The manager cabin (cabin1) stands against a wall, "
        f"{m['cabin1 to nearest window (ft)']} ft from the nearest window. The team desks "
        f"are in the open middle with at least 3 ft between them."))
    return steps


def read_log(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines()]


def pillars():
    return load_room(ROOMS / "pillars.json")


# ---------- check 2: the final layout passes check_layout run by OUR code ----------

@pytest.mark.parametrize("name", ROOM_FILES)
def test_good_run_ends_with_a_layout_that_passes(name, tmp_path):
    room = load_room(ROOMS / name)
    llm = ScriptedLLM(perfect_script(room, STANDARD_REQUEST))
    result = run_agent(room, STANDARD_REQUEST, llm, log_path=tmp_path / "run.jsonl")
    assert result.ok, result.message
    assert check_layout(room, result.items).passed          # our own call, not the model's claim
    assert len(result.items) == 10
    assert "reception" in result.explanation
    assert result.steps == 4 and result.warnings == []


def test_system_prompt_and_tools_are_sent_to_the_model(tmp_path):
    room = pillars()
    llm = ScriptedLLM(perfect_script(room, STANDARD_REQUEST))
    run_agent(room, STANDARD_REQUEST, llm)
    assert "never say the layout is valid unless" in llm.system.lower()
    assert [t.name for t in llm.tools][:2] == ["get_room_summary", "place_item"]
    first = llm.received[0]
    assert "ROOM SUMMARY" in first and '"staff": 6' in first and "reception_desk" in first


# ---------- check 3: bad first placement -> complaint in the log -> fix later ----------

def test_log_shows_the_checkers_complaint_and_a_later_fix(tmp_path):
    room = pillars()
    script = [
        call("get_room_summary"),
        call("place_item", type="team_desk", x=14, y=12.5),           # on pillar P1
        call("check_layout"),
        call("move_item", id="desk1", x=20, y=5),
        call("check_layout"),
        say("The team desk (desk1) sits in the open middle of the room."),
    ]
    log = tmp_path / "run.jsonl"
    result = run_agent(room, Requirements(staff=1), ScriptedLLM(script), log_path=log)
    assert result.ok

    records = read_log(log)
    tools = [r for r in records if r["kind"] == "tool"]
    complaint = next(r for r in tools if r["name"] == "check_layout" and not r["result"]["passed"])
    assert any("pillar P1" in p for p in complaint["result"]["problems"])
    fix = next(r for r in tools if r["name"] == "move_item")
    assert fix["step"] > next(r for r in tools if r["name"] == "place_item")["step"]
    assert fix["step"] > complaint["step"]            # the fix comes after the complaint
    last_check = [r for r in tools if r["name"] == "check_layout"][-1]
    assert last_check["result"]["passed"] is True


def test_log_has_every_step_with_tool_name_arguments_and_result(tmp_path):
    room = pillars()
    log = tmp_path / "logs" / "run.jsonl"
    run_agent(room, Requirements(staff=1), ScriptedLLM(
        [call("place_item", type="team_desk", x=20, y=5), call("check_layout"),
         say("The team desk is in the middle.")]), log_path=log)
    kinds = [r["kind"] for r in read_log(log)]
    assert kinds == ["start", "model", "tool", "model", "tool", "model", "final_check", "end"]
    place_record = next(r for r in read_log(log) if r["kind"] == "tool")
    assert place_record["name"] == "place_item"
    assert place_record["args"] == {"type": "team_desk", "x": 20, "y": 5}
    assert place_record["result"]["placed"] == "desk1"


# ---------- our code rejects a final answer that fails the check ----------

def test_a_claim_of_success_is_rejected_when_the_layout_is_invalid(tmp_path):
    room = pillars()
    script = [
        call("place_item", type="team_desk", x=14, y=12.5),            # on a pillar
        say("All done. The layout is valid. The team desk is placed."),  # false claim
        call("move_item", id="desk1", x=20, y=5),
        call("check_layout"),
        say("The team desk is in the open middle."),
    ]
    llm = ScriptedLLM(script)
    log = tmp_path / "run.jsonl"
    result = run_agent(room, Requirements(staff=1), llm, log_path=log)
    assert result.ok and result.steps == 5
    rejection = llm.received[2]                      # what the model heard after its false claim
    assert rejection.startswith("REJECTED") and "pillar P1" in rejection
    checks = [r for r in read_log(log) if r["kind"] == "final_check"]
    assert checks[0]["layout_problems"] and not checks[1]["layout_problems"]


def test_an_answer_with_missing_furniture_is_rejected(tmp_path):
    room = pillars()
    script = [say("Done, the desks are placed."),
              call("place_item", type="team_desk", x=20, y=5),
              say("The team desk is in the open middle.")]
    llm = ScriptedLLM(script)
    result = run_agent(room, Requirements(staff=1), llm)
    assert result.ok and result.steps == 3
    assert "needs exactly 1 team desk(s) but the layout has 0" in llm.received[1]


def test_extra_furniture_is_rejected_too(tmp_path):
    room = pillars()
    script = [calls(("place_item", {"type": "team_desk", "x": 20, "y": 5}),
                    ("place_item", {"type": "team_desk", "x": 30, "y": 5})),
              say("Two team desks."),
              call("remove_item", id="desk2"),
              say("One team desk in the middle.")]
    llm = ScriptedLLM(script)
    result = run_agent(room, Requirements(staff=1), llm)
    assert result.ok
    assert "has 2" in llm.received[2]


# ---------- check 4: step limit with a clear failure message ----------

def test_stops_at_the_step_limit_with_a_clear_message(tmp_path):
    room = pillars()
    llm = ScriptedLLM([call("check_layout")], repeat_last=True)      # never finishes
    log = tmp_path / "run.jsonl"
    result = run_agent(room, Requirements(staff=1), llm, log_path=log)
    assert not result.ok
    assert llm.calls_made == MAX_STEPS == 25
    assert result.steps == 25
    assert result.message.startswith("Stopped after 25 steps without an accepted layout.")
    assert "needs exactly 1 team desk(s) but the layout has 0" in result.message
    assert read_log(log)[-1]["kind"] == "end" and read_log(log)[-1]["ok"] is False


def test_a_smaller_step_limit_can_be_set():
    llm = ScriptedLLM([call("check_layout")], repeat_last=True)
    result = run_agent(pillars(), Requirements(staff=1), llm, max_steps=3)
    assert llm.calls_made == 3 and "Stopped after 3 steps" in result.message


def test_step_limit_keeps_the_partial_layout_and_names_the_open_problems():
    llm = ScriptedLLM([call("place_item", type="team_desk", x=14, y=12.5), call("check_layout")],
                      repeat_last=True)
    result = run_agent(pillars(), Requirements(staff=1), llm, max_steps=4)
    assert not result.ok and len(result.items) == 1
    assert "pillar P1" in result.message


# ---------- failures that need no model at all ----------

def test_impossible_request_is_refused_before_calling_the_model():
    llm = ScriptedLLM([])
    room = Room.model_validate({"unit": "ft", "corners": [[0, 0], [20, 0], [20, 15], [0, 15]],
                                "doors": [{"id": "D1", "wall": 2, "offset": 1, "width": 3}]})
    result = run_agent(room, Requirements(staff=200), llm)
    assert not result.ok and "Not enough floor area" in result.message
    assert llm.calls_made == 0


def test_room_without_a_door():
    room = Room.model_validate({"unit": "ft", "corners": [[0, 0], [20, 0], [20, 15], [0, 15]]})
    result = run_agent(room, Requirements(staff=1), ScriptedLLM([]))
    assert not result.ok and "no door" in result.message


def test_a_model_that_cannot_be_reached_gives_a_message_not_a_crash():
    llm = ScriptedLLM([call("get_room_summary"), LLMError("rate limit")])
    result = run_agent(pillars(), Requirements(staff=1), llm)
    assert not result.ok and "rate limit" in result.message and result.steps == 1


def test_invalid_room_is_refused():
    bad = Room.model_validate({"unit": "ft", "corners": [[0, 0], [10, 10], [10, 0], [0, 10]]})
    with pytest.raises(ValueError, match="invalid room"):
        run_agent(bad, Requirements(staff=1), ScriptedLLM([]))


def test_tool_mistakes_by_the_model_do_not_stop_the_run(tmp_path):
    log = tmp_path / "run.jsonl"
    script = [call("place_item", type="piano", x=1, y=1),
              call("place_item", type="team_desk", x=20, y=5),
              say("The team desk is in the open middle.")]
    result = run_agent(pillars(), Requirements(staff=1), ScriptedLLM(script), log_path=log)
    assert result.ok
    first_tool = next(r for r in read_log(log) if r["kind"] == "tool")
    assert "Unknown type" in first_tool["result"]["error"]


# ---------- check 5: the explanation ----------

def test_explanation_must_cover_the_zones_that_were_asked_for():
    room = pillars()
    req = Requirements(staff=1, reception=True)
    llm = ScriptedLLM([
        calls(("place_item", {"type": "reception_desk", "x": 3, "y": 16}),
              ("place_item", {"type": "team_desk", "x": 20, "y": 5})),
        call("check_layout"),
        say("Everything fits nicely."),                                       # no reception, no desk
        say("The reception (reception1) is by the door. The team desk is in the middle."),
    ])
    result = run_agent(room, req, llm)
    assert result.ok and result.steps == 4
    assert "does not mention the reception" in llm.received[3]


def test_a_distance_that_was_not_measured_is_sent_back():
    room = pillars()
    llm = ScriptedLLM([
        call("place_item", type="team_desk", x=20, y=5),
        call("check_layout"),
        say("The team desk is 99 ft from the door."),                         # invented number
        say("The team desk is in the open middle of the room."),
    ])
    result = run_agent(room, Requirements(staff=1), llm)
    assert result.ok and result.steps == 4
    assert "'99 ft' is not in the latest check_layout measurements" in llm.received[3]


def test_a_distance_that_was_measured_is_accepted():
    room = pillars()
    ws = Workspace(room)
    ws.call("place_item", {"type": "reception_desk", "x": 3, "y": 16})
    measured = json.loads(ws.call("check_layout", {}))["measurements"]["reception1 to main door (ft)"]
    llm = ScriptedLLM([
        call("place_item", type="reception_desk", x=3, y=16),
        call("check_layout"),
        say(f"The reception is {measured} ft from the main door."),
    ])
    result = run_agent(room, Requirements(reception=True), llm)
    assert result.ok and result.warnings == [] and result.steps == 3


def test_a_stubborn_bad_explanation_is_accepted_with_a_warning_after_two_fixes():
    llm = ScriptedLLM([
        call("place_item", type="team_desk", x=20, y=5),
        say("The team desk is 99 ft away."), say("It is 98 ft away."), say("It is 97 ft away."),
    ])
    result = run_agent(pillars(), Requirements(staff=1), llm)
    assert result.ok                                  # the layout itself is valid
    assert any("97 ft" in w for w in result.warnings)
    assert "unverified" in result.message


# ---------- check 7: edits ----------

def test_edit_keeps_the_layout_and_changes_only_what_was_asked(tmp_path):
    room = pillars()
    start = generate_baseline(room, STANDARD_REQUEST).items
    spot = next((x, y) for x in range(2, 38) for y in range(2, 24)
                if check_layout(room, [i.model_copy(update={"x": x, "y": y}) if i.id == "meeting1" else i
                                       for i in start]).passed and (x, y) != (33.5, 11.5))
    llm = ScriptedLLM([
        call("move_item", id="meeting1", x=spot[0], y=spot[1]),
        call("check_layout"),
        say("I moved the meeting table (meeting1) to a free spot and left the rest as it was."),
    ])
    log = tmp_path / "edit.jsonl"
    result = edit_layout(room, STANDARD_REQUEST, start, "move the meeting room somewhere else",
                         llm, log_path=log)
    assert result.ok, result.message
    first = llm.received[0]
    assert "CHANGE REQUESTED BY THE USER" in first and "move the meeting room somewhere else" in first
    assert "meeting1: meeting_table" in first                              # the current layout was sent
    by_id = {i.id: i for i in result.items}
    assert (by_id["meeting1"].x, by_id["meeting1"].y) == spot
    old = {i.id: i for i in start}
    assert all(by_id[k] == old[k] for k in old if k != "meeting1")         # nothing else moved
    assert check_layout(room, result.items).passed
    assert read_log(log)[0]["change"] == "move the meeting room somewhere else"


def test_edit_that_breaks_the_layout_is_rejected():
    room = pillars()
    start = generate_baseline(room, STANDARD_REQUEST).items
    good_spot = (36, 21)                       # free corner in this layout
    assert check_layout(room, [i.model_copy(update={"x": 36, "y": 21}) if i.id == "desk1" else i
                               for i in start]).passed
    llm = ScriptedLLM([call("move_item", id="desk1", x=14, y=12.5),       # onto a pillar
                       say("Moved desk1 to the middle."),
                       call("move_item", id="desk1", x=good_spot[0], y=good_spot[1]),
                       say("Moved desk1 to the free corner instead.")])
    result = edit_layout(room, STANDARD_REQUEST, start, "put a desk in the middle", llm)
    assert llm.received[2].startswith("REJECTED") and "pillar P1" in llm.received[2]
    assert result.ok and check_layout(room, result.items).passed


def test_a_model_that_crowds_the_desks_recovers_with_fix_problems(tmp_path):
    room = load_room(ROOMS / "pillars.json")
    req = Requirements(staff=6)
    crowded = calls(*[("place_item", {"type": "team_desk", "x": 18 + 2 * i, "y": 14}) for i in range(6)])
    llm = ScriptedLLM([
        crowded,                                            # one turn: all six desks, far too close together
        call("check_layout"),
        call("fix_problems"),
        say("The six team desks are placed in the open middle of the room, in rows."),
    ])
    result = run_agent(room, req, llm, log_path=tmp_path / "log.jsonl")
    assert result.ok, result.message
    assert check_layout(room, result.items).passed
    log = [json.loads(line) for line in (tmp_path / "log.jsonl").read_text().splitlines()]
    assert any(r["kind"] == "tool" and r["name"] == "fix_problems" for r in log)
