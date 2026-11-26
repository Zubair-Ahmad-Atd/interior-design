import math
from pathlib import Path

import matplotlib.pyplot as plt
import pytest
from shapely.geometry import Point

from interior_agent.draw import _fmt, build_figure, draw_room
from interior_agent.room import Room, floor_polygon, load_room, wall_length

ROOMS = Path(__file__).parent.parent / "rooms"
GOOD_FILES = ["rect.json", "l_shape.json", "pillars.json"]


def find(ax, gid):
    """All drawn items that carry this gid (a name we gave them in draw.py)."""
    return [a for a in ax.get_children() if a.get_gid() == gid]


def make_room(corners, pillars=(), doors=(), windows=()):
    return Room.model_validate({
        "unit": "ft", "corners": corners,
        "pillars": list(pillars), "doors": list(doors), "windows": list(windows),
    })


@pytest.fixture(autouse=True)
def close_figures():
    yield
    plt.close("all")


# ---------- files ----------

@pytest.mark.parametrize("name", GOOD_FILES)
def test_png_and_svg_are_saved(name, tmp_path):
    room = load_room(ROOMS / name)
    png, svg = draw_room(room, tmp_path / "out" / name.replace(".json", ""))
    assert png.suffix == ".png" and png.stat().st_size > 1000
    assert svg.suffix == ".svg" and "<svg" in svg.read_text(encoding="utf-8")


def test_invalid_room_is_not_drawn(tmp_path):
    bad = make_room([[0, 0], [10, 10], [10, 0], [0, 10]])
    with pytest.raises(ValueError, match="crosses itself"):
        draw_room(bad, tmp_path / "bad")


# ---------- check: 10 x 10 ft room looks square ----------

def test_ten_by_ten_room_is_square_on_screen():
    room = make_room([[0, 0], [10, 0], [10, 10], [0, 10]])
    fig, ax = build_figure(room)
    fig.canvas.draw()
    (x0, y0), (x1, y1) = ax.transData.transform([(0, 0), (10, 10)])
    assert abs(x1 - x0) == pytest.approx(abs(y1 - y0), rel=0.01)


def test_axes_are_equal_and_y_grows_downward():
    room = load_room(ROOMS / "rect.json")
    fig, ax = build_figure(room)
    assert ax.get_aspect() == 1.0
    assert ax.get_ylim()[0] > ax.get_ylim()[1]


# ---------- check: a pillar lands exactly where the JSON says ----------

def test_pillar_lands_at_known_point():
    room = make_room(
        [[0, 0], [48, 0], [48, 25], [0, 25]],
        pillars=[{"id": "P1", "x": 21, "y": 12.5, "width": 1.5, "depth": 1.5, "height": 10}],
    )
    _, ax = build_figure(room)
    (rect,) = find(ax, "pillar:P1")
    assert rect.get_x() + rect.get_width() / 2 == pytest.approx(21)
    assert rect.get_y() + rect.get_height() / 2 == pytest.approx(12.5)


# ---------- check: the door swing is visible and points into the room ----------

def test_door_arc_points_into_room():
    room = load_room(ROOMS / "rect.json")      # door D1: wall 2, offset 4, width 3
    _, ax = build_figure(room)
    (arc,) = find(ax, "door-arc:D1")
    xs, ys = list(arc.get_xdata()), list(arc.get_ydata())
    # the swing starts on the wall (closed) and ends 3 ft inside (open)
    assert (xs[0], ys[0]) == pytest.approx((23, 20))
    assert (xs[-1], ys[-1]) == pytest.approx((26, 17))
    middle = Point(xs[len(xs) // 2], ys[len(ys) // 2])
    assert floor_polygon(room).contains(middle)


def test_door_that_opens_outside_swings_out():
    room = make_room(
        [[0, 0], [30, 0], [30, 20], [0, 20]],
        doors=[{"id": "D1", "wall": 2, "offset": 4, "width": 3, "opens": "outside"}],
    )
    _, ax = build_figure(room)
    (arc,) = find(ax, "door-arc:D1")
    middle = Point(arc.get_xdata()[15], arc.get_ydata()[15])
    assert not floor_polygon(room).contains(middle)


def test_door_leaves_a_gap_in_its_wall():
    room = load_room(ROOMS / "rect.json")
    _, ax = build_figure(room)
    pieces = find(ax, "wall:2")                 # wall 2 is split around the door
    assert len(pieces) == 2
    covered = sorted(tuple(sorted(p.get_xdata())) for p in pieces)
    assert covered == [pytest.approx((0, 23)), pytest.approx((26, 30))]


# ---------- check: wall numbers in the picture match the JSON ----------

@pytest.mark.parametrize("name", GOOD_FILES)
def test_wall_labels_name_the_right_wall(name):
    room = load_room(ROOMS / name)
    _, ax = build_figure(room)
    n_walls = len(room.corners)
    mids = []
    for n in range(n_walls):
        (x0, y0), (x1, y1) = room.corners[n], room.corners[(n + 1) % n_walls]
        mids.append(((x0 + x1) / 2, (y0 + y1) / 2))

    for n in range(n_walls):
        (label,) = find(ax, f"wall-label:{n}")
        assert label.get_text() == f"wall {n}: {_fmt(wall_length(room, n))} ft"
        # the label sits closer to its own wall than to any other wall
        lx, ly = label.get_position()
        nearest = min(range(n_walls), key=lambda k: math.dist((lx, ly), mids[k]))
        assert nearest == n


def test_window_bar_sits_on_its_wall():
    room = load_room(ROOMS / "rect.json")       # window W1: wall 0, offset 10, width 8
    _, ax = build_figure(room)
    (bar,) = find(ax, "window:W1")
    assert list(bar.get_xdata()) == pytest.approx([10, 18])
    assert list(bar.get_ydata()) == pytest.approx([0, 0])


def test_rectangle_title_shows_600_sq_ft():
    room = load_room(ROOMS / "rect.json")
    _, ax = build_figure(room)
    assert "600 sq ft" in ax.get_title()




# ---------- Phase 3: items are drawn, failing items in red ----------

def test_failing_item_is_red_and_passing_item_is_not():
    from matplotlib.colors import to_rgb
    from interior_agent.draw import FAIL, TYPE_COLOR
    from interior_agent.examples import EXAMPLES

    room = load_room(ROOMS / "pillars.json")
    _, ax = build_figure(room, items=EXAMPLES["overlap"])       # desk1 sits on pillar P1
    (bad,) = find(ax, "item:desk1")
    (good,) = find(ax, "item:desk2")
    assert bad.get_facecolor()[:3] == pytest.approx(to_rgb(FAIL), abs=0.01)
    assert good.get_facecolor()[:3] == pytest.approx(to_rgb(TYPE_COLOR["team_desk"]), abs=0.01)


def test_valid_layout_is_drawn_with_pass_title():
    from interior_agent.examples import EXAMPLES

    room = load_room(ROOMS / "pillars.json")
    _, ax = build_figure(room, items=EXAMPLES["valid"])
    assert "PASS" in ax.get_title()
    assert len([a for a in ax.get_children() if (a.get_gid() or "").startswith("item:")]) == 8


def test_layout_pictures_are_saved(tmp_path):
    from interior_agent.examples import EXAMPLES

    room = load_room(ROOMS / "pillars.json")
    for name, items in EXAMPLES.items():
        png, svg = draw_room(room, tmp_path / name, title=name, items=items)
        assert png.stat().st_size > 1000 and svg.stat().st_size > 1000