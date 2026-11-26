"""Wall and door geometry shared by the checker and the drawing."""

import math
from dataclasses import dataclass

from shapely.geometry import Point, Polygon

from interior_agent.room import Door, Room


def at(start, u, t):
    """Point at distance t from `start` along unit direction u."""
    return (start[0] + u[0] * t, start[1] + u[1] * t)


def wall_frame(room: Room, floor, n: int):
    """Return (start, u, inward_normal, length) for wall n, or None if it has no length.

    u is the unit direction from corner n to corner n+1.
    The inward normal points into the room whichever way the corners are listed.
    """
    start = room.corners[n]
    end = room.corners[(n + 1) % len(room.corners)]
    length = math.dist(start, end)
    if length == 0:
        return None
    u = ((end[0] - start[0]) / length, (end[1] - start[1]) / length)
    normal = (-u[1], u[0])
    mid = at(start, u, length / 2)
    probe = Point(mid[0] + normal[0] * 1e-3, mid[1] + normal[1] * 1e-3)
    if not floor.contains(probe):
        normal = (-normal[0], -normal[1])
    return start, u, normal, length


@dataclass(frozen=True)
class DoorGeometry:
    hinge: tuple[float, float]
    arc: list[tuple[float, float]]       # closed position -> fully open
    leaf_tip: tuple[float, float]        # end of the door when fully open
    along: tuple[float, float]           # unit vector along the wall
    swing_dir: tuple[float, float]       # unit vector the door swings toward


def door_geometry(room: Room, floor, door: Door, steps: int = 30) -> DoorGeometry | None:
    """Hinge, swing arc and open position of a door (hinge at the start of the gap)."""
    if not 0 <= door.wall < len(room.corners):
        return None
    frame = wall_frame(room, floor, door.wall)
    if frame is None:
        return None
    start, u, normal, _ = frame
    side = 1 if door.opens == "inside" else -1
    nx, ny = normal[0] * side, normal[1] * side
    hinge = at(start, u, door.offset)
    arc = [
        (hinge[0] + door.width * (math.cos(t) * u[0] + math.sin(t) * nx),
         hinge[1] + door.width * (math.cos(t) * u[1] + math.sin(t) * ny))
        for t in (i * math.pi / 2 / steps for i in range(steps + 1))
    ]
    tip = (hinge[0] + nx * door.width, hinge[1] + ny * door.width)
    return DoorGeometry(hinge, arc, tip, u, (nx, ny))


def door_swing_polygon(geom: DoorGeometry) -> Polygon:
    """The quarter circle the door sweeps through."""
    return Polygon([geom.hinge, *geom.arc])