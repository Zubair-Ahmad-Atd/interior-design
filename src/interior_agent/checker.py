"""The layout checker (Phase 3): decides what counts as a valid layout.

Every check returns a list of Problem objects. Each message starts with the rule
name and names the item(s), because the agent reads these messages in Phase 5.
"""

from collections import Counter
from dataclasses import dataclass
from itertools import combinations

from interior_agent.catalog import PlacedItem, describe, footprint
from interior_agent.geometry import door_geometry, door_swing_polygon
from interior_agent.room import Room, floor_polygon, pillar_box, validate_room

EPS = 1e-9
MIN_GAP_FT = 3.0   # about 0.9 m


@dataclass(frozen=True)
class Problem:
    rule: str                      # "Bounds", "Overlap", "Door swing", "Walking gap", "Ids"
    item_ids: tuple[str, ...]      # the placed items involved (used to draw them red)
    message: str

    def __str__(self) -> str:
        return self.message


@dataclass
class LayoutResult:
    problems: list[Problem]

    @property
    def passed(self) -> bool:
        return not self.problems

    @property
    def messages(self) -> list[str]:
        return [p.message for p in self.problems]

    @property
    def failing_ids(self) -> set[str]:
        return {i for p in self.problems for i in p.item_ids}


def check_ids(items: list[PlacedItem]) -> list[Problem]:
    counts = Counter(i.id for i in items)
    return [Problem("Ids", (name,), f"Ids: more than one item uses the id '{name}'.")
            for name, n in counts.items() if n > 1]


def check_bounds_and_overlap(room: Room, items: list[PlacedItem]) -> list[Problem]:
    """Each item is inside the room and touches no pillar and no other item."""
    problems: list[Problem] = []
    floor = floor_polygon(room)
    shapes = [(item, footprint(item)) for item in items]

    for item, shape in shapes:
        if not floor.buffer(EPS).contains(shape):
            outside = shape.difference(floor).area
            problems.append(Problem(
                "Bounds", (item.id,),
                f"Bounds: {describe(item)} is not fully inside the room "
                f"(about {outside:.1f} sq ft sticks out).",
            ))

    for item, shape in shapes:
        for pillar in room.pillars:
            if shape.intersection(pillar_box(pillar)).area > EPS:
                problems.append(Problem(
                    "Overlap", (item.id,),
                    f"Overlap: {describe(item)} overlaps pillar {pillar.id}.",
                ))

    for (a, sa), (b, sb) in combinations(shapes, 2):
        if sa.intersection(sb).area > EPS:
            problems.append(Problem(
                "Overlap", (a.id, b.id),
                f"Overlap: {describe(a)} overlaps {describe(b)}.",
            ))
    return problems


def check_door_swing(room: Room, items: list[PlacedItem]) -> list[Problem]:
    """The quarter circle in front of each door stays free of every item."""
    problems: list[Problem] = []
    floor = floor_polygon(room)
    for door in room.doors:
        geom = door_geometry(room, floor, door)
        if geom is None:
            continue
        swing = door_swing_polygon(geom)
        for item in items:
            if footprint(item).intersection(swing).area > EPS:
                problems.append(Problem(
                    "Door swing", (item.id,),
                    f"Door swing: {describe(item)} blocks the swing of door {door.id}.",
                ))
    return problems


def check_walking_gap(items: list[PlacedItem], min_gap: float = MIN_GAP_FT) -> list[Problem]:
    """Any two separate items are at least min_gap apart (overlaps are reported elsewhere)."""
    problems: list[Problem] = []
    shapes = [(item, footprint(item)) for item in items]
    for (a, sa), (b, sb) in combinations(shapes, 2):
        if sa.intersection(sb).area > EPS:
            continue
        gap = sa.distance(sb)
        if gap < min_gap - EPS:
            problems.append(Problem(
                "Walking gap", (a.id, b.id),
                f"Walking gap: {describe(a)} and {describe(b)} are {gap:.1f} ft apart; "
                f"at least {min_gap:g} ft is needed.",
            ))
    return problems


def check_layout(room: Room, items: list[PlacedItem]) -> LayoutResult:
    """Run every check. The layout passes when there are no problems."""
    room_errors = validate_room(room)
    if room_errors:
        raise ValueError("Cannot check a layout in an invalid room:\n- " + "\n- ".join(room_errors))
    if room.unit != "ft":
        raise ValueError("The catalog is in feet, so the room must use unit 'ft'.")

    problems = (
        check_ids(items)
        + check_bounds_and_overlap(room, items)
        + check_door_swing(room, items)
        + check_walking_gap(items)
    )
    return LayoutResult(problems)