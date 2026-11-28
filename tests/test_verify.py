from pathlib import Path

import pytest

from interior_agent.agent import SYSTEM_PROMPT
from interior_agent.catalog import PlacedItem
from interior_agent.measure import layout_metrics, measure_layout
from interior_agent.requirements import Requirements, required_counts
from interior_agent.room import load_room
from interior_agent.verify import (
    area_message,
    explanation_gaps,
    missing_items,
    unverified_distances,
    verify_final,
)

ROOMS = Path(__file__).parent.parent / "rooms"


@pytest.fixture
def room():
    return load_room(ROOMS / "pillars.json")


# A layout the checker accepts in pillars.json (it is what the Phase 4 baseline produces).
ITEMS = [
    PlacedItem(id="reception1", type="reception_desk", x=3, y=16),
    PlacedItem(id="meeting1", type="meeting_table", x=4, y=10),
    PlacedItem(id="cabin1", type="manager_cabin", x=16, y=4),
    PlacedItem(id="desk1", type="team_desk", x=19.75, y=12.25),
    PlacedItem(id="desk2", type="team_desk", x=29.25, y=12.25),
]


# ---------- counts ----------

def test_required_counts():
    req = Requirements(staff=6, managers=1, team_leads=2, meeting_seats=7, reception=True, lounge=True)
    assert required_counts(req) == {"reception_desk": 1, "meeting_table": 2, "manager_cabin": 1,
                                    "sofa": 2, "team_desk": 8}


def test_missing_items_names_what_is_wrong():
    assert missing_items(Requirements(managers=1, reception=True, staff=2, meeting_seats=6), ITEMS) == []
    messages = missing_items(Requirements(managers=1, reception=True, staff=3, meeting_seats=6), ITEMS)
    assert messages == ["The request needs exactly 3 team desk(s) but the layout has 2."]


def test_area_message(room):
    assert area_message(room, Requirements(staff=10)) is None
    assert "Not enough floor area" in area_message(room, Requirements(staff=200))


# ---------- distances ----------

def test_measured_distances_are_allowed(room):
    measured = measure_layout(room, ITEMS)
    gap = measured["smallest gap between items (ft)"]
    text = f"The reception is {measured['reception1 to main door (ft)']} ft from the door and gaps are {gap} feet."
    assert unverified_distances(text, room, ITEMS) == []


def test_known_sizes_and_the_walking_rule_are_allowed(room):
    text = "The desk is 4.5 ft wide, the cabin is 10 ft by 8 ft, and I kept 3 ft of walking space."
    assert unverified_distances(text, room, ITEMS) == []


def test_an_invented_distance_is_caught(room):
    text = "The reception is 12.5 ft from the door."
    assert unverified_distances(text, room, ITEMS) == ["12.5 ft"]


def test_areas_and_plain_numbers_are_not_mistaken_for_distances(room):
    assert unverified_distances("The room is 1000 sq ft with 8 desks.", room, ITEMS) == []


# ---------- explanation coverage ----------

def test_explanation_gaps():
    req = Requirements(staff=2, managers=1, meeting_seats=6, reception=True, lounge=True)
    assert explanation_gaps(req, "Reception is by the door; the manager cabin is by a window; "
                                 "the meeting table is near reception; sofas are at the back; "
                                 "team desks are in rows.") == []
    gaps = explanation_gaps(req, "Everything is fine.")
    assert len(gaps) == 5 and "the reception" in gaps[0]


def test_nothing_is_required_for_things_not_asked_for():
    assert explanation_gaps(Requirements(staff=1), "The team desk is in the middle.") == []


# ---------- the whole verdict ----------

def test_verify_final_collects_every_kind_of_problem(room):
    bad = ITEMS + [PlacedItem(id="desk3", type="team_desk", x=14, y=12.5)]      # on a pillar
    verdict = verify_final(room, Requirements(staff=3, managers=1, reception=True, meeting_seats=6),
                           bad, "All good, 77 ft.")
    assert any("pillar P1" in p for p in verdict.layout_problems)
    assert verdict.missing == []
    assert verdict.explanation_issues
    assert verdict.blocking == verdict.layout_problems


def test_verify_final_for_edits_does_not_enforce_counts(room):
    verdict = verify_final(room, None, ITEMS, "I moved the meeting table.")
    assert verdict.blocking == [] and verdict.explanation_issues == []


def test_an_empty_explanation_is_an_issue(room):
    verdict = verify_final(room, None, ITEMS, "   ")
    assert verdict.explanation_issues == ["The final answer has no explanation."]


# ---------- measurements and comparison metrics ----------

def test_measurements_are_distances_in_feet_rounded_to_one_decimal(room):
    measured = measure_layout(room, ITEMS)
    assert measured["reception1 to main door (ft)"] == pytest.approx(1.5, abs=0.05)
    assert measured["meeting1 to reception1 (ft)"] > 0
    assert measured["cabin1 to nearest wall (ft)"] == 0
    assert all(round(v, 1) == v for v in measured.values())


def test_layout_metrics_has_the_comparison_columns(room):
    metrics = layout_metrics(room, ITEMS)
    assert metrics["items placed"] == 5
    assert set(metrics) >= {"smallest gap (ft)", "reception to door (ft)", "meeting to reception (ft)",
                            "rotated desks", "desk rows", "items within 1 ft of a window"}


# ---------- the prompt carries the promises ----------

def test_system_prompt_has_the_hard_rules():
    lower = SYSTEM_PROMPT.lower()
    assert "never say the layout is valid unless" in lower
    assert "quote a distance only if" in lower
    assert "3 ft of walking space" in lower
    assert "reception goes close to the main door" in lower
