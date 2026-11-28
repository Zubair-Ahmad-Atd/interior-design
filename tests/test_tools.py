import json
from pathlib import Path

import pytest

from interior_agent.catalog import PlacedItem
from interior_agent.room import load_room
from interior_agent.tools import TOOL_SPECS, Workspace

ROOMS = Path(__file__).parent.parent / "rooms"


@pytest.fixture
def ws():
    return Workspace(load_room(ROOMS / "pillars.json"))


def run(ws, name, **args):
    return json.loads(ws.call(name, args))


def test_the_tools_have_plain_names_and_descriptions():
    names = [t.name for t in TOOL_SPECS]
    assert names == ["get_room_summary", "place_item", "move_item", "remove_item",
                     "check_layout", "fix_problems", "render_layout"]
    assert all(len(t.description) > 20 for t in TOOL_SPECS)


def test_room_summary_describes_everything_the_model_needs(ws):
    summary = run(ws, "get_room_summary")
    assert summary["floor_area_sqft"] == 1000
    assert len(summary["walls"]) == 4
    assert summary["doors"][0]["id"] == "D1" and summary["doors"][0]["swing_area_bounds"]
    assert [w["id"] for w in summary["windows"]] == ["W1", "W2"]
    assert [p["id"] for p in summary["pillars"]] == ["P1", "P2"]
    assert summary["furniture_catalog"]["team_desk"]["width_ft"] == 4.5
    assert summary["rules"]["min_walking_gap_ft"] == 3
    assert summary["main_door_middle"] == [0.0, 18.5]


def test_place_item_gives_an_id_and_no_problems_for_a_good_spot(ws):
    result = run(ws, "place_item", type="team_desk", x=20, y=5)
    assert result["placed"] == "desk1"
    assert result["covers"] == [17.75, 3.75, 22.25, 6.25]
    assert result["problems"] == []


def test_ids_count_up_per_type(ws):
    run(ws, "place_item", type="team_desk", x=20, y=5)
    second = run(ws, "place_item", type="team_desk", x=30, y=5)
    sofa = run(ws, "place_item", type="sofa", x=35, y=20)
    assert second["placed"] == "desk2" and sofa["placed"] == "sofa1"


def test_place_item_reports_the_checkers_complaint(ws):
    result = run(ws, "place_item", type="team_desk", x=14, y=12.5)
    assert result["problems"] == ["Overlap: desk1 (Team desk) overlaps pillar P1."]


def test_move_item_fixes_the_problem(ws):
    run(ws, "place_item", type="team_desk", x=14, y=12.5)
    moved = run(ws, "move_item", id="desk1", x=20, y=5)
    assert moved["moved"] == "desk1" and moved["problems"] == []


def test_move_item_keeps_rotation_unless_told_otherwise(ws):
    run(ws, "place_item", type="sofa", x=35, y=20, rotation=90)
    assert run(ws, "move_item", id="sofa1", x=35, y=18)["rotation"] == 90
    assert run(ws, "move_item", id="sofa1", x=35, y=18, rotation=0)["rotation"] == 0


def test_remove_item(ws):
    run(ws, "place_item", type="sofa", x=35, y=20)
    assert run(ws, "remove_item", id="sofa1") == {"removed": "sofa1", "items_left": 0}


def test_check_layout_returns_pass_problems_and_measurements(ws):
    run(ws, "place_item", type="reception_desk", x=3, y=16)
    run(ws, "place_item", type="team_desk", x=14, y=12.5)
    result = run(ws, "check_layout")
    assert result["passed"] is False
    assert result["item_count"] == 2
    assert any("pillar P1" in p for p in result["problems"])
    assert "reception1 to main door (ft)" in result["measurements"]


def test_check_layout_on_a_good_layout_passes(ws):
    run(ws, "place_item", type="team_desk", x=20, y=5)
    assert run(ws, "check_layout")["passed"] is True


def test_render_layout_saves_a_picture_and_lists_items(tmp_path):
    ws = Workspace(load_room(ROOMS / "pillars.json"), render_stem=tmp_path / "pic")
    run(ws, "place_item", type="team_desk", x=20, y=5)
    result = run(ws, "render_layout")
    assert Path(result["saved_picture"]).exists()
    assert result["items"][0]["id"] == "desk1"


# ---------- mistakes by the model come back as messages, never as crashes ----------

@pytest.mark.parametrize("name, args, expected", [
    ("place_item", {"type": "piano", "x": 1, "y": 1}, "Unknown type"),
    ("place_item", {"type": "sofa", "x": 1, "y": 1, "rotation": 45}, "rotation must be"),
    ("place_item", {"type": "sofa", "x": "left", "y": 1}, "must be a number"),
    ("place_item", {"type": "sofa"}, "Wrong arguments"),
    ("move_item", {"id": "ghost", "x": 1, "y": 1}, "No item with id"),
    ("remove_item", {"id": "ghost"}, "No item with id"),
    ("fly_to_moon", {}, "Unknown tool"),
])
def test_bad_calls_return_an_error(ws, name, args, expected):
    result = run(ws, name, **args)
    assert expected in result["error"]


def test_a_failed_call_changes_nothing(ws):
    run(ws, "place_item", type="sofa", x=1, y=1, rotation=45)
    assert ws.item_list() == []


def test_workspace_can_start_from_an_existing_layout():
    items = [PlacedItem(id="desk1", type="team_desk", x=20, y=5)]
    ws = Workspace(load_room(ROOMS / "pillars.json"), items)
    assert run(ws, "check_layout")["item_count"] == 1
    assert run(ws, "place_item", type="team_desk", x=30, y=5)["placed"] == "desk2"


# ---------- suggestions: the tools hand the model a spot that works ----------

def test_a_bad_placement_comes_with_a_suggestion_that_really_works(ws):
    run(ws, "place_item", type="team_desk", x=20, y=12)
    bad = run(ws, "place_item", type="team_desk", x=22, y=12)           # overlaps desk1
    assert bad["problems"] and bad["suggestion"]
    s = bad["suggestion"]
    moved = run(ws, "move_item", id="desk2", x=s["x"], y=s["y"], rotation=s["rotation"])
    assert moved["problems"] == []
    assert run(ws, "check_layout")["passed"]


def test_a_good_placement_has_no_suggestion(ws):
    good = run(ws, "place_item", type="team_desk", x=20, y=12)
    assert good["problems"] == [] and "suggestion" not in good


def test_the_suggestion_is_the_nearest_free_spot(ws):
    run(ws, "place_item", type="team_desk", x=20, y=12)
    s = run(ws, "place_item", type="team_desk", x=22, y=12)["suggestion"]
    # a desk is 2.5 deep: straight above or below desk1 the nearest legal centre is 2.5 + 3 = 5.5 ft away
    distance = ((s["x"] - 22) ** 2 + (s["y"] - 12) ** 2) ** 0.5
    assert distance == pytest.approx(5.5, abs=0.6)


def test_a_failing_check_lists_moves_that_together_make_it_pass(ws):
    run(ws, "place_item", type="reception_desk", x=3, y=16)
    run(ws, "place_item", type="meeting_table", x=4, y=10)
    for i in range(5):
        run(ws, "place_item", type="team_desk", x=18 + 2 * i, y=14)    # crowded on purpose
    result = run(ws, "check_layout")
    assert not result["passed"] and result["suggested_moves"]
    for m in result["suggested_moves"]:
        run(ws, "move_item", id=m["move_item"], x=m["x"], y=m["y"], rotation=m["rotation"])
    assert run(ws, "check_layout")["passed"]


def test_a_passing_check_has_no_suggested_moves(ws):
    run(ws, "place_item", type="team_desk", x=20, y=12)
    assert "suggested_moves" not in run(ws, "check_layout")


def test_no_suggestion_when_the_room_is_full():
    from interior_agent.room import Room
    small = Workspace(Room(corners=[(0, 0), (11, 0), (11, 9), (0, 9)], pillars=[],
                           doors=[{"id": "D1", "wall": 1, "offset": 1, "width": 3, "opens": "inside"}],
                           windows=[]))
    run(small, "place_item", type="manager_cabin", x=5.5, y=4.5)
    result = run(small, "place_item", type="team_desk", x=5.5, y=4.5)
    assert result["problems"] and result["suggestion"] is None


def test_the_search_is_fast(ws):
    import time
    for i in range(6):
        run(ws, "place_item", type="team_desk", x=20 + i, y=12)
    start = time.perf_counter()
    run(ws, "check_layout")
    assert time.perf_counter() - start < 3


# ---------- fix_problems: repair in one step ----------

def test_fix_problems_repairs_a_crowded_layout_in_one_call(ws):
    run(ws, "place_item", type="reception_desk", x=3, y=16)
    run(ws, "place_item", type="meeting_table", x=4, y=10)
    for i in range(6):
        run(ws, "place_item", type="team_desk", x=18 + 2 * i, y=14)       # 6 desks only 2 ft apart
    assert not run(ws, "check_layout")["passed"]
    fixed = run(ws, "fix_problems")
    assert fixed["passed"] and fixed["problems"] == []
    assert fixed["moves_applied"] and all({"id", "x", "y", "rotation", "because"} <= set(m) for m in fixed["moves_applied"])
    assert fixed["item_count"] == 8 and "measurements" in fixed              # nothing lost, measurements ready to quote


def test_fix_problems_moves_desks_and_leaves_the_fixed_pieces_alone(ws):
    run(ws, "place_item", type="reception_desk", x=3, y=16)
    run(ws, "place_item", type="meeting_table", x=4, y=10)
    for i in range(4):
        run(ws, "place_item", type="team_desk", x=20 + i, y=14)
    fixed = run(ws, "fix_problems")
    moved = {m["id"] for m in fixed["moves_applied"]}
    assert moved and all(i.startswith("desk") for i in moved)


def test_fix_problems_on_a_good_layout_changes_nothing(ws):
    run(ws, "place_item", type="team_desk", x=20, y=12)
    fixed = run(ws, "fix_problems")
    assert fixed["passed"] and fixed["moves_applied"] == []
    assert (ws.items["desk1"].x, ws.items["desk1"].y) == (20, 12)


def test_fix_problems_says_so_when_it_cannot_help():
    from interior_agent.room import Room
    small = Workspace(Room(corners=[(0, 0), (11, 0), (11, 9), (0, 9)], pillars=[],
                           doors=[{"id": "D1", "wall": 1, "offset": 1, "width": 3, "opens": "inside"}], windows=[]))
    run(small, "place_item", type="manager_cabin", x=5.5, y=4.5)
    run(small, "place_item", type="team_desk", x=5.5, y=4.5)
    fixed = run(small, "fix_problems")
    assert not fixed["passed"] and fixed["problems"]           # honest: still failing, nothing hidden
