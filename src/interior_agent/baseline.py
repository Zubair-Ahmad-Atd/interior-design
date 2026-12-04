"""A rule-based layout generator with no AI (Phase 4).

It is the result to beat in Phase 5, and a fallback that already works.
It places items one at a time: list candidate positions, rank them with a simple
score, and take the best one that passes check_layout.

Run:  uv run python -m interior_agent.baseline
"""

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np
import shapely
from shapely.geometry import LineString

from interior_agent.catalog import CATALOG, PlacedItem, footprint
from interior_agent.checker import EPS, MIN_GAP_FT, check_layout
from interior_agent.draw import draw_room
from interior_agent.geometry import at, door_geometry, door_swing_polygon, wall_frame
from interior_agent.requirements import LOUNGE_SOFAS, SEATS_PER_TABLE, Requirements
from interior_agent.room import Room, floor_polygon, load_room, pillar_box, validate_room

STANDARD_REQUEST = Requirements(
    staff=6, managers=1, team_leads=1, meeting_seats=6, reception=True, lounge=False,
)


@dataclass
class BaselineResult:
    items: list[PlacedItem]
    messages: list[str] = field(default_factory=list)   # why something could not be placed

    @property
    def ok(self) -> bool:
        return not self.messages


# ---------- the state shared by all scoring rules ----------

@dataclass
class Context:
    room: Room
    floor: object                       # shapely polygon of the floor
    door: tuple[float, float]           # middle of the main door
    window_lines: list[LineString]
    mid: tuple[float, float]            # centre of the floor
    anchor: tuple[float, float]         # what the meeting area should be close to
    row_y: float                        # y of the first row of desks
    floor_ok: object = None             # the floor, widened by a hair for rounding
    fixed: list = field(default_factory=list)       # pillars and door swings
    cache: dict = field(default_factory=dict)       # candidates per catalog type
    placed: list[tuple[PlacedItem, object]] = field(default_factory=list)


# ---------- candidate positions ----------

def _axis_values(lo: float, hi: float, size: float) -> list[float]:
    """Centres whose left/top edge OR right/bottom edge falls on a whole foot.

    That lets an item sit flush against a wall and keeps gaps to whole or half feet.
    """
    values = set()
    for g in range(math.ceil(lo), math.floor(hi) + 1):
        for centre in (g + size / 2, g - size / 2):
            if centre - size / 2 >= lo - EPS and centre + size / 2 <= hi + EPS:
                values.add(round(centre, 3))
    return sorted(values)


def _candidates(bounds, kind: str):
    """All (x, y, rotation) to try. 180 and 270 give the same footprint as 0 and 90."""
    minx, miny, maxx, maxy = bounds
    size = CATALOG[kind]
    out = []
    for rotation in (0, 90):
        w, d = (size.width, size.depth) if rotation == 0 else (size.depth, size.width)
        xs, ys = np.meshgrid(_axis_values(minx, maxx, w), _axis_values(miny, maxy, d))
        out.append(np.column_stack([xs.ravel(), ys.ravel(), np.full(xs.size, rotation)]))
    return np.vstack(out)


# ---------- the zone rules, as scores (lower is better) ----------

def _score_reception(ctx: Context, cx, cy, rot, boxes):
    """Reception: as close to the door as possible."""
    return np.hypot(cx - ctx.door[0], cy - ctx.door[1])


def _score_near_anchor(ctx: Context, cx, cy, rot, boxes):
    """Meeting area: as close to reception as possible (or the door if no reception)."""
    return np.hypot(cx - ctx.anchor[0], cy - ctx.anchor[1])


def _score_wall_window(ctx: Context, cx, cy, rot, boxes):
    """Cabins and team leads: touching a wall first, then as near a window as possible."""
    to_wall = shapely.distance(ctx.floor.exterior, boxes)
    if ctx.window_lines:
        to_window = np.min([shapely.distance(w, boxes) for w in ctx.window_lines], axis=0)
    else:
        to_window = 0
    return 10 * to_wall + 0.3 * to_window


def _score_back(ctx: Context, cx, cy, rot, boxes):
    """Lounge: against a wall and as far from the door as possible."""
    to_wall = shapely.distance(ctx.floor.exterior, boxes)
    return 3 * to_wall - np.hypot(cx - ctx.door[0], cy - ctx.door[1])


def _score_rows(ctx: Context, cx, cy, rot, boxes):
    """Team desks: rows through the middle of the room, unrotated."""
    return 4 * np.abs(cy - ctx.row_y) + np.abs(cx - ctx.mid[0]) + 20 * (rot == 90)


@dataclass
class Group:
    name: str                 # used in messages: "meeting table"
    kind: str                 # catalog type
    count: int
    prefix: str               # ids: meeting1, meeting2, ...
    score: Callable


def _plan(req: Requirements) -> list[Group]:
    """The groups to place, in the order they are placed."""
    groups = []
    if req.reception:
        groups.append(Group("reception desk", "reception_desk", 1, "reception", _score_reception))
    if req.meeting_seats > 0:
        tables = math.ceil(req.meeting_seats / SEATS_PER_TABLE)
        groups.append(Group("meeting table", "meeting_table", tables, "meeting", _score_near_anchor))
    if req.managers:
        groups.append(Group("manager cabin", "manager_cabin", req.managers, "cabin", _score_wall_window))
    if req.lounge:
        groups.append(Group("sofa", "sofa", LOUNGE_SOFAS, "sofa", _score_back))
    if req.team_leads:
        groups.append(Group("team lead desk", "team_desk", req.team_leads, "lead", _score_wall_window))
    if req.staff:
        groups.append(Group("team desk", "team_desk", req.staff, "desk", _score_rows))
    return groups


def _no_space(group: Group, placed: int) -> str:
    if group.count == 1:
        return f"No space for the {group.name}."
    return f"No space for {group.count - placed} of {group.count} {group.name}s ({placed} placed)."


# ---------- placing one item ----------

CHUNK = 128   # how many ranked candidates are tested at a time


def _static_candidates(ctx: Context, kind: str):
    """Candidates that are inside the room and clear of pillars and door swings.

    This does not depend on what is already placed, so it is worked out once per type.
    The checker still has the final say; this only saves time.
    """
    if kind not in ctx.cache:
        cand = _candidates(ctx.floor.bounds, kind)
        size = CATALOG[kind]
        cx, cy, rot = cand[:, 0], cand[:, 1], cand[:, 2]
        w = np.where(rot == 0, size.width, size.depth)
        d = np.where(rot == 0, size.depth, size.width)
        boxes = shapely.box(cx - w / 2, cy - d / 2, cx + w / 2, cy + d / 2)
        ok = shapely.contains(ctx.floor_ok, boxes)
        for blocker in ctx.fixed:
            ok &= shapely.area(shapely.intersection(boxes, blocker)) <= EPS
        keep = np.flatnonzero(ok)
        ctx.cache[kind] = (cx[keep], cy[keep], rot[keep], boxes[keep])
    return ctx.cache[kind]


def _place_one(ctx: Context, group: Group, item_id: str) -> PlacedItem | None:
    """Rank every candidate, then take the best one that passes check_layout."""
    cx, cy, rot, boxes = _static_candidates(ctx, group.kind)
    score = np.round(group.score(ctx, cx, cy, rot, boxes), 6)
    order = np.lexsort((rot, cx, cy, score))        # best score first, ties by y, x, rotation
    placed_shapes = [shape for _, shape in ctx.placed]

    for start in range(0, len(order), CHUNK):
        idx = order[start:start + CHUNK]
        # Quick prune: anything closer than the walking gap to a placed item must fail
        # (it either overlaps or breaks the gap rule), so skip it without a full check.
        free = np.ones(len(idx), dtype=bool)
        for shape in placed_shapes:
            free &= shapely.distance(boxes[idx], shape) >= MIN_GAP_FT - EPS

        for k in idx[free]:
            item = PlacedItem(id=item_id, type=group.kind, x=float(cx[k]), y=float(cy[k]),
                              rotation=int(rot[k]))
            shape = footprint(item)
            # Only items closer than the walking gap can conflict with the new one,
            # so checking those is the same as checking the whole layout.
            neighbours = [it for it, other in ctx.placed if other.distance(shape) < MIN_GAP_FT + 1]
            if check_layout(ctx.room, neighbours + [item]).passed:
                ctx.placed.append((item, shape))
                return item
    return None


# ---------- the whole layout ----------

def generate_baseline(room: Room, req: Requirements) -> BaselineResult:
    """Place everything that fits. Whatever cannot be placed is explained in `messages`."""
    errors = validate_room(room)
    if errors:
        raise ValueError("Cannot plan a layout in an invalid room:\n- " + "\n- ".join(errors))
    floor = floor_polygon(room)
    if not room.doors:
        return BaselineResult([], ["The room has no door, so the layout cannot be planned."])

    groups = _plan(req)
    need = sum(g.count * CATALOG[g.kind].width * CATALOG[g.kind].depth for g in groups)
    if need > floor.area:
        return BaselineResult([], [
            f"Not enough floor area: the furniture needs about {need:.0f} sq ft but the room "
            f"has {floor.area:.0f} sq ft. Reduce the request or use a bigger room."
        ])

    geom = door_geometry(room, floor, room.doors[0])
    door = at(geom.hinge, geom.along, room.doors[0].width / 2)
    window_lines = []
    for w in room.windows:
        frame = wall_frame(room, floor, w.wall)
        if frame:
            start, u, _, _ = frame
            window_lines.append(LineString([at(start, u, w.offset), at(start, u, w.offset + w.width)]))
    centre = floor.centroid
    ctx = Context(room, floor, door, window_lines, (centre.x, centre.y), door, centre.y)
    ctx.floor_ok = floor.buffer(EPS)
    ctx.fixed = [pillar_box(p) for p in room.pillars]
    for d in room.doors:
        g = door_geometry(room, floor, d)
        if g is not None:
            ctx.fixed.append(door_swing_polygon(g))

    messages = []
    for group in groups:
        placed = 0
        for number in range(1, group.count + 1):
            item = _place_one(ctx, group, f"{group.prefix}{number}")
            if item is None:
                messages.append(_no_space(group, placed))
                break                                   # the next one will not fit either
            placed += 1
            if group.kind == "reception_desk":
                ctx.anchor = (item.x, item.y)
            if group.prefix == "desk" and placed == 1:
                ctx.row_y = item.y

    items = [item for item, _ in ctx.placed]
    if not check_layout(room, items).passed:      # should never happen: a safety net
        raise RuntimeError("The baseline produced an invalid layout; this is a bug.")
    return BaselineResult(items, messages)


def baseline_explanation(req: Requirements, items: list[PlacedItem]) -> str:
    """The explanation for a layout made without AI. Written by code from the rules the planner
    follows, so every sentence is true by construction."""
    counts: dict[str, int] = {}
    for item in items:
        counts[item.type] = counts.get(item.type, 0) + 1
    placed = ", ".join(f"{n} {CATALOG[kind].label.lower()}" for kind, n in counts.items())
    lines = [f"This layout was made by the built-in rule-based planner, without AI. It placed: {placed}."]
    if counts.get("reception_desk"):
        lines.append("The reception desk is placed as close to the door as space allows, so visitors meet it first.")
    if counts.get("meeting_table"):
        near = "the reception desk" if counts.get("reception_desk") else "the door"
        lines.append(f"The meeting table is placed as close to {near} as space allows, "
                     "so visitors do not walk through the work area.")
    if counts.get("manager_cabin") or req.team_leads:
        lines.append("Manager cabins and team lead desks are placed against a wall where possible, and then as "
                     "near a window as possible.")
    if req.staff:
        lines.append("Staff desks are set in rows through the middle of the room.")
    if counts.get("sofa"):
        lines.append("The lounge sofas are against a wall, as far from the door as space allows.")
    lines.append(f"Everything stays inside the walls, clear of pillars and door swings, with at least "
                 f"{MIN_GAP_FT:g} ft of walking space between items. The checker verified all of this.")
    return " ".join(lines)


def main() -> None:
    """Draw the standard request in every room in rooms/ (run from the project folder)."""
    for path in sorted(Path("rooms").glob("*.json")):
        room = load_room(path)
        result = generate_baseline(room, STANDARD_REQUEST)
        print(f"{path.name}: {len(result.items)} items placed, {'OK' if result.ok else 'PROBLEMS'}")
        for message in result.messages:
            print(f"   {message}")
        draw_room(room, Path("outputs") / f"baseline_{path.stem}",
                  title=f"baseline {path.stem}", items=result.items)


if __name__ == "__main__":
    main()
