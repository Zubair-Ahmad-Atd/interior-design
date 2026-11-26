from pathlib import Path

import pytest

from interior_agent.catalog import PlacedItem
from interior_agent.checker import (
    check_bounds_and_overlap,
    check_door_swing,
    check_layout,
    check_walking_gap,
)
from interior_agent.examples import EXAMPLES, VALID, changed
from interior_agent.room import Room, load_room

ROOMS = Path(__file__).parent.parent / "rooms"


@pytest.fixture
def room():
    return load_room(ROOMS / "pillars.json")   # 40 x 25 ft, pillars P1 and P2, door D1 on wall 3


def two_desks(gap):
    """Two team desks side by side with `gap` feet between them."""
    return [
        PlacedItem(id="desk1", type="team_desk", x=10, y=5),
        PlacedItem(id="desk2", type="team_desk", x=10 + 4.5 + gap, y=5),
    ]


# ---------- check 1: the valid layout passes ----------

def test_valid_layout_has_no_problems(room):
    result = check_layout(room, VALID)
    assert result.passed
    assert result.problems == []


def test_empty_layout_passes(room):
    assert check_layout(room, []).passed


# ---------- check 2: desk on a pillar ----------

def test_desk_on_pillar_names_both_objects(room):
    result = check_layout(room, EXAMPLES["overlap"])
    assert not result.passed
    (problem,) = result.problems
    assert problem.rule == "Overlap"
    assert "desk1" in problem.message and "pillar P1" in problem.message


def test_two_items_overlapping_names_both(room):
    items = [
        PlacedItem(id="desk1", type="team_desk", x=10, y=5),
        PlacedItem(id="desk2", type="team_desk", x=11, y=5),
    ]
    messages = [p.message for p in check_bounds_and_overlap(room, items)]
    assert messages == ["Overlap: desk1 (Team desk) overlaps desk2 (Team desk)."]


# ---------- check 3: sofa in the door swing ----------

def test_sofa_in_door_swing(room):
    result = check_layout(room, EXAMPLES["door_swing"])
    (problem,) = result.problems
    assert problem.rule == "Door swing"
    assert "sofa1" in problem.message and "door D1" in problem.message


def test_item_just_outside_the_swing_is_fine(room):
    # the swing covers x 0..3, y 17..20; this sofa (6 ft tall) ends at y = 16.9
    items = [PlacedItem(id="sofa1", type="sofa", x=1.5, y=13.9, rotation=90)]
    assert check_door_swing(room, items) == []


def test_door_that_opens_outside_does_not_block_inside_items():
    room = Room.model_validate({
        "unit": "ft", "corners": [[0, 0], [30, 0], [30, 20], [0, 20]],
        "doors": [{"id": "D1", "wall": 2, "offset": 4, "width": 3, "opens": "outside"}],
    })
    items = [PlacedItem(id="desk1", type="team_desk", x=24.5, y=18.5)]  # right at the door
    assert check_door_swing(room, items) == []


# ---------- check 4: walking gap ----------

def test_desks_2_ft_apart_fail(room):
    problems = check_walking_gap(two_desks(2.0))
    assert len(problems) == 1
    assert problems[0].rule == "Walking gap"
    assert "desk1" in problems[0].message and "desk2" in problems[0].message
    assert "2.0 ft apart" in problems[0].message


def test_desks_3_1_ft_apart_pass(room):
    assert check_layout(room, two_desks(3.1)).passed


def test_desks_exactly_3_ft_apart_pass(room):
    assert check_walking_gap(two_desks(3.0)) == []


def test_touching_desks_fail_the_gap_rule_not_overlap(room):
    result = check_layout(room, two_desks(0))
    assert [p.rule for p in result.problems] == ["Walking gap"]


def test_overlapping_items_are_reported_once_not_twice(room):
    result = check_layout(room, two_desks(-1))      # overlapping by 1 ft
    assert [p.rule for p in result.problems] == ["Overlap"]


def test_gap_works_after_rotation(room):
    items = [
        PlacedItem(id="s1", type="sofa", x=10, y=10, rotation=90),   # 3 wide, 6 tall
        PlacedItem(id="s2", type="sofa", x=10 + 3 + 2, y=10, rotation=90),
    ]
    (problem,) = check_walking_gap(items)
    assert "2.0 ft apart" in problem.message


# ---------- check 5: item partly outside the wall ----------

def test_item_partly_outside_gives_bounds_problem(room):
    result = check_layout(room, EXAMPLES["bounds"])
    (problem,) = result.problems
    assert problem.rule == "Bounds"
    assert "cabin1" in problem.message and "not fully inside" in problem.message


def test_item_touching_a_wall_is_inside(room):
    items = [PlacedItem(id="cabin1", type="manager_cabin", x=35, y=21)]   # flush to two walls
    assert check_bounds_and_overlap(room, items) == []


def test_item_completely_outside(room):
    items = [PlacedItem(id="desk1", type="team_desk", x=100, y=100)]
    (problem,) = check_bounds_and_overlap(room, items)
    assert problem.rule == "Bounds"


def test_item_in_the_notch_of_an_l_shaped_room():
    room = load_room(ROOMS / "l_shape.json")      # empty notch at the top-right
    items = [PlacedItem(id="desk1", type="team_desk", x=25, y=5)]
    (problem,) = check_bounds_and_overlap(room, items)
    assert problem.rule == "Bounds"


# ---------- check 6: every message names the item and the rule ----------

BROKEN = [name for name in EXAMPLES if name != "valid"]


@pytest.mark.parametrize("name", BROKEN)
def test_every_broken_layout_fails(room, name):
    assert not check_layout(room, EXAMPLES[name]).passed


@pytest.mark.parametrize("name", BROKEN)
def test_every_message_names_the_rule_and_the_items(room, name):
    for problem in check_layout(room, EXAMPLES[name]).problems:
        assert problem.message.startswith(problem.rule + ":")
        for item_id in problem.item_ids:
            assert item_id in problem.message


def test_each_broken_example_breaks_exactly_one_rule(room):
    expected = {"overlap": "Overlap", "door_swing": "Door swing",
                "walking_gap": "Walking gap", "bounds": "Bounds"}
    for name, rule in expected.items():
        rules = {p.rule for p in check_layout(room, EXAMPLES[name]).problems}
        assert rules == {rule}, name


# ---------- result object and input errors ----------

def test_result_lists_every_problem(room):
    items = changed(changed(VALID, "desk1", x=14, y=12.5), "cabin1", x=37)
    result = check_layout(room, items)
    assert len(result.problems) == 2
    assert result.failing_ids == {"desk1", "cabin1"}
    assert len(result.messages) == 2


def test_duplicate_ids_are_reported(room):
    items = [
        PlacedItem(id="desk1", type="team_desk", x=10, y=5),
        PlacedItem(id="desk1", type="team_desk", x=25, y=5),
    ]
    (problem,) = check_layout(room, items).problems
    assert problem.rule == "Ids"


def test_invalid_room_is_refused():
    bad = Room.model_validate({"unit": "ft", "corners": [[0, 0], [10, 10], [10, 0], [0, 10]]})
    with pytest.raises(ValueError, match="invalid room"):
        check_layout(bad, [])


def test_room_in_metres_is_refused():
    metric = Room.model_validate({"unit": "m", "corners": [[0, 0], [10, 0], [10, 10], [0, 10]]})
    with pytest.raises(ValueError, match="feet"):
        check_layout(metric, [])