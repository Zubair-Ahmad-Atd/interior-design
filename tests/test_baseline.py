from pathlib import Path

import pytest
from pydantic import ValidationError
from shapely.geometry import Point

from interior_agent.baseline import STANDARD_REQUEST, generate_baseline
from interior_agent.catalog import footprint
from interior_agent.checker import check_layout
from interior_agent.geometry import at, door_geometry
from interior_agent.requirements import Requirements
from interior_agent.room import Room, floor_polygon, load_room

ROOMS = Path(__file__).parent.parent / "rooms"
ROOM_FILES = ["rect.json", "l_shape.json", "pillars.json"]


def box_room(width, height, door_wall=2, door_offset=1):
    """A plain rectangle with one door and no windows."""
    return Room.model_validate({
        "unit": "ft", "corners": [[0, 0], [width, 0], [width, height], [0, height]],
        "doors": [{"id": "D1", "wall": door_wall, "offset": door_offset, "width": 3}],
    })


def door_point(room):
    geom = door_geometry(room, floor_polygon(room), room.doors[0])
    return Point(at(geom.hinge, geom.along, room.doors[0].width / 2))


def shapes(result, prefix):
    return [footprint(i) for i in result.items if i.id.startswith(prefix)]


# ---------- check 1: every layout it returns passes check_layout ----------

@pytest.mark.parametrize("name", ROOM_FILES)
def test_standard_request_gives_a_layout_that_passes(name):
    room = load_room(ROOMS / name)
    result = generate_baseline(room, STANDARD_REQUEST)
    assert result.ok
    assert check_layout(room, result.items).passed


@pytest.mark.parametrize("name", ROOM_FILES)
def test_standard_request_places_everything_asked_for(name):
    room = load_room(ROOMS / name)
    ids = [i.id for i in generate_baseline(room, STANDARD_REQUEST).items]
    assert sorted(ids) == sorted(
        ["reception1", "meeting1", "cabin1", "lead1"] + [f"desk{n}" for n in range(1, 7)]
    )


def test_partial_layout_still_passes_the_checker():
    room = load_room(ROOMS / "rect.json")
    big = Requirements(staff=12, managers=1, team_leads=2, meeting_seats=6, reception=True)
    result = generate_baseline(room, big)
    assert not result.ok
    assert check_layout(room, result.items).passed      # what it did place is still valid


def test_layouts_are_repeatable():
    room = load_room(ROOMS / "pillars.json")
    first = generate_baseline(room, STANDARD_REQUEST).items
    second = generate_baseline(room, STANDARD_REQUEST).items
    assert first == second


# ---------- check 2: reception is closer to the door than any desk ----------

@pytest.mark.parametrize("name", ROOM_FILES)
def test_reception_is_closer_to_the_door_than_any_desk(name):
    room = load_room(ROOMS / name)
    result = generate_baseline(room, STANDARD_REQUEST)
    door = door_point(room)
    reception = shapes(result, "reception")[0].distance(door)
    desks = shapes(result, "desk") + shapes(result, "lead")
    assert desks and all(reception < d.distance(door) for d in desks)


@pytest.mark.parametrize("name", ROOM_FILES)
def test_meeting_table_is_closer_to_reception_than_any_desk(name):
    room = load_room(ROOMS / name)
    result = generate_baseline(room, STANDARD_REQUEST)
    reception = shapes(result, "reception")[0]
    meeting = shapes(result, "meeting")[0].distance(reception)
    desks = shapes(result, "desk") + shapes(result, "lead")
    assert all(meeting < d.distance(reception) for d in desks)


@pytest.mark.parametrize("name", ROOM_FILES)
def test_cabin_and_team_lead_sit_against_a_wall(name):
    room = load_room(ROOMS / name)
    result = generate_baseline(room, STANDARD_REQUEST)
    wall = floor_polygon(room).exterior
    for shape in shapes(result, "cabin") + shapes(result, "lead"):
        assert shape.distance(wall) == pytest.approx(0, abs=1e-6)


def test_lounge_is_further_from_the_door_than_reception():
    room = load_room(ROOMS / "pillars.json")
    result = generate_baseline(room, Requirements(reception=True, lounge=True))
    door = door_point(room)
    sofas = shapes(result, "sofa")
    assert len(sofas) == 2
    reception = shapes(result, "reception")[0].distance(door)
    assert all(s.distance(door) > reception for s in sofas)


def test_team_desks_are_unrotated_when_there_is_room():
    room = load_room(ROOMS / "pillars.json")
    result = generate_baseline(room, Requirements(staff=3))
    assert [i.rotation for i in result.items] == [0, 0, 0]


# ---------- how many things get placed ----------

@pytest.mark.parametrize("seats, tables", [(0, 0), (1, 1), (6, 1), (7, 2), (12, 2)])
def test_meeting_tables_are_one_per_six_seats(seats, tables):
    room = load_room(ROOMS / "pillars.json")
    result = generate_baseline(room, Requirements(meeting_seats=seats))
    assert len(shapes(result, "meeting")) == tables


def test_empty_request_gives_an_empty_layout():
    room = load_room(ROOMS / "rect.json")
    result = generate_baseline(room, Requirements())
    assert result.ok and result.items == []


# ---------- check 3: a request that cannot fit returns a clear message ----------

def test_200_staff_in_a_20_by_15_room_gives_a_clear_message():
    result = generate_baseline(box_room(20, 15), Requirements(staff=200))
    assert not result.ok
    assert result.items == []
    (message,) = result.messages
    assert "Not enough floor area" in message
    assert "300 sq ft" in message


def test_one_item_that_does_not_fit_is_named():
    result = generate_baseline(box_room(10, 6), Requirements(reception=True, meeting_seats=6))
    assert result.messages == ["No space for the meeting table."]
    assert [i.id for i in result.items] == ["reception1"]      # reception was still placed


def test_some_desks_fit_and_the_rest_are_counted():
    result = generate_baseline(box_room(20, 15), Requirements(staff=20))
    (message,) = result.messages
    assert message.startswith("No space for ") and "team desks" in message
    placed = len(result.items)
    assert 0 < placed < 20
    assert f"({placed} placed)" in message


# ---------- bad input ----------

def test_negative_numbers_are_rejected():
    with pytest.raises(ValidationError):
        Requirements(staff=-1)


def test_room_without_a_door_gives_a_message():
    room = Room.model_validate({"unit": "ft", "corners": [[0, 0], [20, 0], [20, 15], [0, 15]]})
    result = generate_baseline(room, Requirements(staff=2))
    assert result.items == []
    assert "no door" in result.messages[0]


def test_invalid_room_is_refused():
    bad = Room.model_validate({"unit": "ft", "corners": [[0, 0], [10, 10], [10, 0], [0, 10]]})
    with pytest.raises(ValueError, match="invalid room"):
        generate_baseline(bad, Requirements(staff=1))