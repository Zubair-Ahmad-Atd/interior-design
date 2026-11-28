import json

import pytest
from fakes import ScriptedLLM

from interior_agent.llm import LLMError
from interior_agent.parser import parse_requirements
from interior_agent.requirements import Requirements


def reply(**fields):
    base = {"staff": 0, "managers": 0, "team_leads": 0, "meeting_seats": 0,
            "reception": False, "lounge": False, "question": ""}
    return json.dumps({**base, **fields})


def parse(sentence, *replies):
    llm = ScriptedLLM([], json_replies=list(replies))
    return parse_requirements(sentence, llm), llm


# These tests check OUR code around the model (JSON handling, validation, questions).
# Whether the real model reads the sentences correctly is checked in test_live.py.

@pytest.mark.parametrize("sentence, model_reply, expected", [
    ("12 staff, 1 manager, 2 team leads, a meeting area for 6 and a reception",
     reply(staff=12, managers=1, team_leads=2, meeting_seats=6, reception=True),
     Requirements(staff=12, managers=1, team_leads=2, meeting_seats=6, reception=True)),
    ("Office for 20 staff and 3 managers with a lounge",
     reply(staff=20, managers=3, lounge=True),
     Requirements(staff=20, managers=3, lounge=True)),
    ("Reception, a meeting room that seats 12, and 4 team leads",
     reply(team_leads=4, meeting_seats=12, reception=True),
     Requirements(team_leads=4, meeting_seats=12, reception=True)),
    ("ten staff, two managers, one team lead",
     reply(staff=10, managers=2, team_leads=1),
     Requirements(staff=10, managers=2, team_leads=1)),
    ("6 desks for the team, a manager cabin, a sofa lounge, meeting space for 8, no reception",
     reply(staff=6, managers=1, lounge=True, meeting_seats=8),
     Requirements(staff=6, managers=1, lounge=True, meeting_seats=8)),
])
def test_a_clear_sentence_becomes_requirements(sentence, model_reply, expected):
    result, llm = parse(sentence, model_reply)
    assert result.requirements == expected and result.question is None
    assert llm.json_requests == [sentence]


def test_a_missing_number_returns_the_models_question_instead_of_guessing():
    result, _ = parse("an office with some managers and a meeting room",
                      reply(question="How many managers, and how many people should the meeting room seat?"))
    assert result.requirements is None
    assert result.question == "How many managers, and how many people should the meeting room seat?"


def test_a_question_wins_even_if_the_model_also_filled_numbers():
    result, _ = parse("12 staff and a meeting room",
                      reply(staff=12, question="How many people should the meeting room seat?"))
    assert result.requirements is None and "meeting room" in result.question


def test_answers_that_are_not_json_become_a_question():
    result, _ = parse("12 staff", "Sure! Here are the numbers: twelve staff")
    assert result.requirements is None and "could not read" in result.question


def test_wrong_types_become_a_question():
    result, _ = parse("12 staff", json.dumps({"staff": "many"}))
    assert result.requirements is None and result.question


def test_negative_numbers_are_caught_by_pydantic():
    result, _ = parse("minus 3 staff", reply(staff=-3))
    assert result.requirements is None and "zero or more" in result.question


def test_a_request_with_nothing_in_it_asks_what_is_needed():
    result, _ = parse("hello there", reply())
    assert result.requirements is None and "did not find any furniture" in result.question


def test_an_empty_sentence_asks_without_calling_the_model():
    result, llm = parse("   ")
    assert result.question and llm.json_requests == []


def test_a_model_failure_is_raised_not_disguised_as_a_question():
    with pytest.raises(LLMError, match="busy"):
        parse("12 staff", LLMError("busy"))


def test_the_prompt_tells_the_model_not_to_ask_about_things_nobody_mentioned():
    from interior_agent.parser import SYSTEM_PROMPT
    assert "Never ask about" in SYSTEM_PROMPT and "staff is 0" in SYSTEM_PROMPT
