"""Measurements of a layout, worked out by code (Phase 5).

The agent may only quote distances that come from here, so every number it says
can be traced to the same shapes the checker uses.
"""

from itertools import combinations

from shapely.geometry import LineString, Point

from interior_agent.catalog import PlacedItem, footprint
from interior_agent.geometry import at, door_geometry, wall_frame
from interior_agent.room import Room, floor_polygon


def main_door_point(room: Room) -> Point | None:
    """The middle of the first door in the list (the main door)."""
    if not room.doors:
        return None
    geom = door_geometry(room, floor_polygon(room), room.doors[0])
    if geom is None:
        return None
    x, y = at(geom.hinge, geom.along, room.doors[0].width / 2)
    return Point(x, y)


def window_segments(room: Room) -> list[LineString]:
    floor = floor_polygon(room)
    lines = []
    for w in room.windows:
        if 0 <= w.wall < len(room.corners):
            frame = wall_frame(room, floor, w.wall)
            if frame:
                start, u, _, _ = frame
                lines.append(LineString([at(start, u, w.offset), at(start, u, w.offset + w.width)]))
    return lines


def measure_layout(room: Room, items: list[PlacedItem]) -> dict[str, float]:
    """Distances in feet, rounded to 0.1, keyed by a plain-words label."""
    floor = floor_polygon(room)
    door = main_door_point(room)
    windows = window_segments(room)
    shapes = {i.id: footprint(i) for i in items}
    out: dict[str, float] = {}

    def feet(value: float) -> float:
        return round(float(value), 1)

    receptions = [i for i in items if i.type == "reception_desk"]
    for item in receptions:
        if door is not None:
            out[f"{item.id} to main door (ft)"] = feet(shapes[item.id].distance(door))

    for item in items:
        shape = shapes[item.id]
        if item.type == "meeting_table":
            if receptions:
                nearest = min(receptions, key=lambda r: shape.distance(shapes[r.id]))
                out[f"{item.id} to {nearest.id} (ft)"] = feet(shape.distance(shapes[nearest.id]))
            elif door is not None:
                out[f"{item.id} to main door (ft)"] = feet(shape.distance(door))
        elif item.type == "manager_cabin":
            out[f"{item.id} to nearest wall (ft)"] = feet(shape.distance(floor.exterior))
            if windows:
                out[f"{item.id} to nearest window (ft)"] = feet(min(shape.distance(w) for w in windows))
        elif item.type == "sofa" and door is not None:
            out[f"{item.id} to main door (ft)"] = feet(shape.distance(door))

    desks = [i for i in items if i.type == "team_desk"]
    if desks and door is not None:
        out["closest team desk to main door (ft)"] = feet(min(shapes[d.id].distance(door) for d in desks))
    if len(items) > 1:
        out["smallest gap between items (ft)"] = feet(
            min(shapes[a.id].distance(shapes[b.id]) for a, b in combinations(items, 2))
        )
    return out


def layout_metrics(room: Room, items: list[PlacedItem]) -> dict[str, object]:
    """A few numbers for comparing two layouts of the same room (agent vs baseline)."""
    measured = measure_layout(room, items)
    windows = window_segments(room)
    shapes = {i.id: footprint(i) for i in items}
    desks = [i for i in items if i.type == "team_desk"]
    reception = [v for k, v in measured.items() if k.startswith("reception") and "main door" in k]
    meeting = [v for k, v in measured.items() if k.startswith("meeting")]
    return {
        "items placed": len(items),
        "smallest gap (ft)": measured.get("smallest gap between items (ft)"),
        "reception to door (ft)": min(reception) if reception else None,
        "closest desk to door (ft)": measured.get("closest team desk to main door (ft)"),
        "meeting to reception (ft)": min(meeting) if meeting else None,
        "rotated desks": sum(1 for d in desks if d.rotation in (90, 270)),
        "desk rows": len({round(d.y) for d in desks if d.rotation in (0, 180)}),
        "items within 1 ft of a window": sum(
            1 for i in items if any(shapes[i.id].distance(w) < 1.0 for w in windows)
        ),
    }
