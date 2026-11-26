import json
from pathlib import Path
import pytest

ROOMS = Path(__file__).parent.parent / "rooms"
FILES = ["rect.json", "l_shape.json", "pillars.json"]

def load(name):
    return json.loads((ROOMS / name).read_text())

@pytest.mark.parametrize("name", FILES)
def test_has_required_parts(name):
    room = load(name)
    assert room["unit"] == "ft"
    assert len(room["corners"]) >= 3
    assert len(room["doors"]) >= 1
    assert len(room["windows"]) >= 1
    assert "pillars" in room

@pytest.mark.parametrize("name", FILES)
def test_corners_are_clockwise(name):
    pts = load(name)["corners"]
    signed = sum(x1 * y2 - x2 * y1
                 for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]))
    assert signed > 0