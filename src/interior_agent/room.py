"""Room models, loading, geometry and validation (Phase 1)."""

import math
from pathlib import Path
from typing import Literal

from pydantic import BaseModel
from shapely.geometry import Polygon, box
from shapely.validation import explain_validity

EPS = 1e-9  # tiny tolerance for floating point comparisons


# ---------- 1. Models: the shape of the data ----------

class Pillar(BaseModel):
    id: str
    x: float        # centre of the pillar
    y: float
    width: float    # size along x
    depth: float    # size along y
    height: float


class Door(BaseModel):
    id: str
    wall: int       # wall n runs from corner n to corner n+1
    offset: float   # distance from the wall's start corner
    width: float
    opens: Literal["inside", "outside"] = "inside"


class Window(BaseModel):
    id: str
    wall: int
    offset: float
    width: float


class Room(BaseModel):
    unit: Literal["ft", "m"] = "ft"
    corners: list[tuple[float, float]]
    pillars: list[Pillar] = []
    doors: list[Door] = []
    windows: list[Window] = []


# ---------- 2. Loading ----------

def load_room(path: str | Path) -> Room:
    """Read a room JSON file into a Room object.

    Raises pydantic.ValidationError if a key is missing or has the wrong type.
    """
    text = Path(path).read_text(encoding="utf-8")
    return Room.model_validate_json(text)


# ---------- 3. Geometry ----------

def floor_polygon(room: Room) -> Polygon:
    return Polygon(room.corners)


def pillar_box(p: Pillar) -> Polygon:
    return box(p.x - p.width / 2, p.y - p.depth / 2,
               p.x + p.width / 2, p.y + p.depth / 2)


def wall_length(room: Room, wall: int) -> float:
    start = room.corners[wall]
    end = room.corners[(wall + 1) % len(room.corners)]
    return math.dist(start, end)


# ---------- 4. Validation: returns a list of messages ----------

def _check_openings(room: Room, kind: str, items: list, errors: list[str]) -> None:
    n_walls = len(room.corners)
    for item in items:
        label = f"{kind} {item.id}"
        if item.width <= 0:
            errors.append(f"{label}: width must be above zero (got {item.width}).")
        if item.offset < 0:
            errors.append(f"{label}: offset must not be negative (got {item.offset}).")
        if not 0 <= item.wall < n_walls:
            errors.append(
                f"{label} refers to wall {item.wall}, which does not exist "
                f"(this room has walls 0 to {n_walls - 1})."
            )
            continue
        length = wall_length(room, item.wall)
        if item.width > 0 and item.offset >= 0 and item.offset + item.width > length + EPS:
            errors.append(
                f"{label} does not fit on wall {item.wall}: offset {item.offset} + "
                f"width {item.width} = {item.offset + item.width:g}, but the wall is "
                f"only {length:g} long."
            )


def validate_room(room: Room) -> list[str]:
    """Return a list of problems. An empty list means the room is fine."""
    errors: list[str] = []

    # Outline checks first: later checks need a usable floor shape.
    if len(room.corners) < 3:
        return [f"Outline needs at least 3 corners, found {len(room.corners)}."]

    floor = floor_polygon(room)
    if not floor.is_valid:
        errors.append(
            f"Outline crosses itself or is not a valid shape ({explain_validity(floor)})."
        )
    if floor.area <= 0:
        errors.append("Floor area must be above zero.")
    if errors:
        return errors

    # Pillar sizes, then pillar position.
    sizes_ok: list[Pillar] = []
    for p in room.pillars:
        bad = False
        for name in ("width", "depth", "height"):
            value = getattr(p, name)
            if value <= 0:
                errors.append(f"Pillar {p.id}: {name} must be above zero (got {value}).")
                bad = True
        if not bad:
            sizes_ok.append(p)

    for p in sizes_ok:
        if not floor.contains(pillar_box(p)):
            errors.append(f"Pillar {p.id} is not fully inside the room.")

    for i, a in enumerate(sizes_ok):
        for b in sizes_ok[i + 1:]:
            if pillar_box(a).intersection(pillar_box(b)).area > EPS:
                errors.append(f"Pillars {a.id} and {b.id} overlap.")

    # Doors and windows.
    _check_openings(room, "Door", room.doors, errors)
    _check_openings(room, "Window", room.windows, errors)

    return errors