import copy
from pathlib import Path

import pytest
from pydantic import ValidationError

from interior_agent.room import Room, floor_polygon, load_room, validate_room

ROOMS = Path(__file__).parent.parent / "rooms"
GOOD_FILES = ["rect.json", "l_shape.json", "pillars.json"]

# A small good room used as the starting point for broken rooms.
BASE = {
    "unit": "ft",
    "corners": [[0, 0], [30, 0], [30, 20], [0, 20]],
    "pillars": [{"id": "P1", "x": 10, "y": 10, "width": 1.5, "depth": 1.5, "height": 10}],
    "doors": [{"id": "D1", "wall": 2, "offset": 4, "width": 3, "opens": "inside"}],
    "windows": [{"id": "W1", "wall": 0, "offset": 10, "width": 8}],
}


def broken(change):
    """Copy BASE, let `change` edit it, and return a Room."""
    data = copy.deepcopy(BASE)
    change(data)
    return Room.model_validate(data)


# ---------- good rooms ----------

@pytest.mark.parametrize("name", GOOD_FILES)
def test_good_rooms_have_no_errors(name):
    room = load_room(ROOMS / name)
    assert validate_room(room) == []


def test_base_room_is_good():
    assert validate_room(Room.model_validate(BASE)) == []


def test_rectangle_area_is_600():
    room = load_room(ROOMS / "rect.json")
    assert floor_polygon(room).area == pytest.approx(600)


def test_l_shape_area_is_650():
    room = load_room(ROOMS / "l_shape.json")
    assert floor_polygon(room).area == pytest.approx(650)


# ---------- broken rooms: each fails with the right message ----------

def test_self_crossing_outline():
    room = broken(lambda d: d.update(corners=[[0, 0], [10, 10], [10, 0], [0, 10]]))
    errors = validate_room(room)
    assert any("crosses itself" in e for e in errors)


def test_pillar_outside_room():
    def change(d):
        d["pillars"][0].update(x=50, y=10)
    errors = validate_room(broken(change))
    assert any("Pillar P1 is not fully inside" in e for e in errors)


def test_door_wider_than_wall():
    def change(d):
        d["doors"][0].update(offset=4, width=40)
    errors = validate_room(broken(change))
    assert any("Door D1 does not fit on wall 2" in e for e in errors)


def test_wall_number_does_not_exist():
    def change(d):
        d["windows"][0].update(wall=9)
    errors = validate_room(broken(change))
    assert any("Window W1 refers to wall 9, which does not exist" in e for e in errors)


def test_negative_pillar_size():
    def change(d):
        d["pillars"][0].update(width=-1)
    errors = validate_room(broken(change))
    assert any("Pillar P1: width must be above zero" in e for e in errors)


def test_two_pillars_overlap():
    def change(d):
        d["pillars"].append({"id": "P2", "x": 10.5, "y": 10, "width": 1.5,
                             "depth": 1.5, "height": 10})
    errors = validate_room(broken(change))
    assert any("Pillars P1 and P2 overlap" in e for e in errors)


def test_too_few_corners():
    room = broken(lambda d: d.update(corners=[[0, 0], [10, 0]]))
    errors = validate_room(room)
    assert any("at least 3 corners" in e for e in errors)


def test_zero_area_outline():
    room = broken(lambda d: d.update(corners=[[0, 0], [5, 0], [10, 0]]))
    errors = validate_room(room)
    assert any("area" in e or "not a valid shape" in e for e in errors)


def test_negative_door_width_is_reported():
    def change(d):
        d["doors"][0].update(width=-3)
    errors = validate_room(broken(change))
    assert any("Door D1: width must be above zero" in e for e in errors)


# ---------- wrong data types are caught by the model itself ----------

def test_missing_corners_key_raises():
    with pytest.raises(ValidationError):
        Room.model_validate({"unit": "ft"})