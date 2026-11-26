"""Hand-placed layouts for the 40 x 25 ft room with two pillars (Phase 3).

One valid layout and four broken ones, each breaking exactly one rule.
Run:  uv run python -m interior_agent.examples
"""

from pathlib import Path

from interior_agent.catalog import PlacedItem
from interior_agent.checker import check_layout
from interior_agent.draw import draw_room
from interior_agent.room import load_room

VALID = [
    PlacedItem(id="reception1", type="reception_desk", x=8, y=22.5),
    PlacedItem(id="sofa1", type="sofa", x=1.5, y=11, rotation=90),
    PlacedItem(id="desk1", type="team_desk", x=14, y=5),
    PlacedItem(id="desk2", type="team_desk", x=22, y=5),
    PlacedItem(id="desk3", type="team_desk", x=30, y=5),
    PlacedItem(id="desk4", type="team_desk", x=20, y=19),
    PlacedItem(id="meeting1", type="meeting_table", x=33.5, y=11.5),
    PlacedItem(id="cabin1", type="manager_cabin", x=35, y=21),
]


def changed(items: list[PlacedItem], item_id: str, **fields) -> list[PlacedItem]:
    """Copy the layout with one item changed."""
    return [i.model_copy(update=fields) if i.id == item_id else i for i in items]


EXAMPLES = {
    "valid": VALID,
    "overlap": changed(VALID, "desk1", x=14, y=12.5),         # desk on pillar P1
    "door_swing": changed(VALID, "sofa1", y=15.5),            # sofa in the door's swing
    "walking_gap": changed(VALID, "desk2", x=20.5),           # desks 2 ft apart
    "bounds": changed(VALID, "cabin1", x=37),                 # cabin sticks out of the wall
}


def main() -> None:
    room = load_room(Path("rooms") / "pillars.json")
    for name, items in EXAMPLES.items():
        result = check_layout(room, items)
        print(f"{name}: {'PASS' if result.passed else 'FAIL'}")
        for message in result.messages:
            print(f"   {message}")
        draw_room(room, Path("outputs") / f"layout_{name}", title=name, items=items)


if __name__ == "__main__":
    main()