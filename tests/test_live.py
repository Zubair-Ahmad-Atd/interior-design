"""Tests that call the REAL Gemini model. They are skipped unless you opt in.

PowerShell:   $env:RUN_LIVE = "1"; uv run pytest tests/test_live.py -s
They use your API key and make a small number of calls.
"""

import os
from pathlib import Path

import pytest

from interior_agent.agent import run_agent
from interior_agent.checker import check_layout
from interior_agent.llm import GeminiLLM
from interior_agent.parser import parse_requirements
from interior_agent.requirements import Requirements
from interior_agent.room import load_room

pytestmark = pytest.mark.skipif(os.getenv("RUN_LIVE") != "1", reason="set RUN_LIVE=1 to call the real model")

ROOMS = Path(__file__).parent.parent / "rooms"


@pytest.fixture(scope="module")
def llm():
    return GeminiLLM()


# ---------- check 1: five sentences, and one with a missing number ----------

@pytest.mark.parametrize("sentence, expected", [
    ("12 staff, 1 manager, 2 team leads, a meeting area for 6 and a reception",
     Requirements(staff=12, managers=1, team_leads=2, meeting_seats=6, reception=True)),
    ("Office for 20 staff and 3 managers with a lounge",
     Requirements(staff=20, managers=3, lounge=True)),
    ("Reception, a meeting room that seats 12, and 4 team leads",
     Requirements(team_leads=4, meeting_seats=12, reception=True)),
    ("ten staff, two managers, one team lead",
     Requirements(staff=10, managers=2, team_leads=1)),
    ("6 desks for the team, a manager cabin, a sofa lounge, meeting space for 8 people, no reception",
     Requirements(staff=6, managers=1, lounge=True, meeting_seats=8)),
])
def test_the_parser_reads_five_sentences(llm, sentence, expected):
    result = parse_requirements(sentence, llm)
    assert result.question is None, result.question
    assert result.requirements == expected


@pytest.mark.parametrize("sentence", [
    "an office with some managers and a meeting room",
    "12 staff and a meeting room",
])
def test_a_missing_number_returns_a_question(llm, sentence):
    result = parse_requirements(sentence, llm)
    assert result.requirements is None
    assert result.question and "?" in result.question


# ---------- checks 2 to 5: the real agent on the three rooms ----------

@pytest.mark.parametrize("name", ["rect", "l_shape", "pillars"])
def test_the_real_agent_ends_with_a_layout_that_passes(llm, name):
    room = load_room(ROOMS / f"{name}.json")
    req = Requirements(staff=4, managers=1, meeting_seats=6, reception=True)
    result = run_agent(room, req, llm, log_path=Path("logs") / f"live_{name}.jsonl",
                       render_stem=Path("outputs") / f"live_{name}")
    print(result.message, result.explanation, sep="\n")
    assert result.ok, result.message
    assert check_layout(room, result.items).passed
