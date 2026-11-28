"""The tools the agent can call (Phase 5, plus fix_problems).

A Workspace holds the room and the layout being built. Every tool takes plain
arguments and returns JSON text. Mistakes by the model (a wrong id, a bad
rotation) come back as {"error": ...} so the model can correct itself; they
never crash the program.
"""

import json
from pathlib import Path

import numpy as np
import shapely

from interior_agent.catalog import CATALOG, PlacedItem, footprint
from interior_agent.checker import EPS, MIN_GAP_FT, check_layout
from interior_agent.draw import draw_room
from interior_agent.geometry import at, door_geometry, door_swing_polygon, wall_frame
from interior_agent.llm import ToolSpec
from interior_agent.measure import main_door_point, measure_layout
from interior_agent.room import Room, floor_polygon, pillar_box

ID_PREFIX = {
    "team_desk": "desk",
    "manager_cabin": "cabin",
    "reception_desk": "reception",
    "meeting_table": "meeting",
    "sofa": "sofa",
}
ROTATIONS = (0, 90, 180, 270)
SEARCH_RADIUS_FT = 14.0       # how far from the wanted spot we look for a free one
SEARCH_STEP_FT = 0.5
MAX_SUGGESTED_MOVES = 25     # rounds of "fix the first problem, check again"


class ToolError(Exception):
    """A mistake in the model's arguments; its text goes back to the model."""


def _number(value, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ToolError(f"{name} must be a number, got {value!r}.")
    return float(value)


def _rotation(value) -> int:
    number = _number(value, "rotation")
    if number not in ROTATIONS:
        raise ToolError(f"rotation must be one of 0, 90, 180, 270, got {value!r}.")
    return int(number)


def _bounds(shape) -> list[float]:
    minx, miny, maxx, maxy = shape.bounds
    return [round(minx, 2), round(miny, 2), round(maxx, 2), round(maxy, 2)]


# ---------- tool descriptions the model reads ----------

TOOL_SPECS = [
    ToolSpec(
        "get_room_summary",
        "Describe the room: corners, walls, doors (with the area their swing needs), windows, "
        "pillars, the furniture catalog and the rules. Call this first.",
    ),
    ToolSpec(
        "place_item",
        "Place one new item. x and y are the CENTRE of the item in feet. rotation 90 or 270 "
        "swaps its width and depth. Returns the new item's id, the area it covers, and any "
        "checker problems involving it (an empty list means it is fine so far). If there are "
        "problems, 'suggestion' is the closest spot that has none: use move_item with it.",
        {
            "type": "object",
            "properties": {
                "type": {"type": "string", "enum": list(CATALOG),
                         "description": "Catalog type of the item."},
                "x": {"type": "number", "description": "Centre x in feet."},
                "y": {"type": "number", "description": "Centre y in feet."},
                "rotation": {"type": "integer", "enum": list(ROTATIONS),
                             "description": "Degrees. Default 0."},
            },
            "required": ["type", "x", "y"],
        },
    ),
    ToolSpec(
        "move_item",
        "Move an item that is already placed to a new centre (and optionally a new rotation). "
        "Returns the checker problems involving it.",
        {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "Id returned by place_item, e.g. desk1."},
                "x": {"type": "number", "description": "New centre x in feet."},
                "y": {"type": "number", "description": "New centre y in feet."},
                "rotation": {"type": "integer", "enum": list(ROTATIONS),
                             "description": "New rotation. Leave out to keep the current one."},
            },
            "required": ["id", "x", "y"],
        },
    ),
    ToolSpec(
        "remove_item",
        "Remove a placed item by id.",
        {
            "type": "object",
            "properties": {"id": {"type": "string", "description": "Id of the item to remove."}},
            "required": ["id"],
        },
    ),
    ToolSpec(
        "check_layout",
        "Run the official checker on the whole layout. Returns passed (true or false), every "
        "problem, 'suggested_moves' (ready-made move_item fixes that do not collide with each "
        "other, apply them all and check again), and measurements (distances in feet worked out by code). Only distances "
        "from these measurements may be quoted in the final answer.",
    ),
    ToolSpec(
        "fix_problems",
        "Let the program repair the layout: it moves the colliding items (team desks first) to "
        "the nearest spots that satisfy every rule, then runs the checker again. Returns "
        "moves_applied plus the same result as check_layout. Use it when check_layout reports "
        "problems; it is much faster than moving items one by one. Call it again if problems "
        "remain.",
    ),
    ToolSpec(
        "render_layout",
        "Draw the current layout to a picture file and list every placed item with its "
        "position and the area it covers.",
    ),
]


# ---------- the workspace ----------

class Workspace:
    def __init__(self, room: Room, items: list[PlacedItem] | None = None,
                 render_stem: str | Path | None = None):
        self.room = room
        self.items: dict[str, PlacedItem] = {i.id: i for i in (items or [])}
        self.render_stem = Path(render_stem) if render_stem else None

    def item_list(self) -> list[PlacedItem]:
        return list(self.items.values())

    # --- the tools ---

    def get_room_summary(self) -> dict:
        room, floor = self.room, floor_polygon(self.room)
        minx, miny, maxx, maxy = floor.bounds
        walls = []
        for n in range(len(room.corners)):
            frame = wall_frame(room, floor, n)
            start, u, normal, length = frame
            end = room.corners[(n + 1) % len(room.corners)]
            walls.append({"wall": n, "from": list(start), "to": list(end),
                          "length_ft": round(length, 2),
                          "inward_direction": [round(normal[0], 3) + 0.0, round(normal[1], 3) + 0.0]})
        doors = []
        for d in room.doors:
            geom = door_geometry(room, floor, d)
            doors.append({
                "id": d.id, "wall": d.wall, "opens": d.opens, "width_ft": d.width,
                "hinge": [round(geom.hinge[0], 2), round(geom.hinge[1], 2)],
                "swing_area_bounds": _bounds(door_swing_polygon(geom)),
            })
        windows = []
        for w in room.windows:
            start, u, _, _ = wall_frame(room, floor, w.wall)
            a, b = at(start, u, w.offset), at(start, u, w.offset + w.width)
            windows.append({"id": w.id, "wall": w.wall, "from": [round(a[0], 2), round(a[1], 2)],
                            "to": [round(b[0], 2), round(b[1], 2)]})
        door = main_door_point(room)
        return {
            "unit": room.unit,
            "coordinates": "x grows to the right, y grows downward, (0,0) is the top-left.",
            "floor_area_sqft": round(floor.area, 1),
            "bounds": {"min_x": minx, "min_y": miny, "max_x": maxx, "max_y": maxy},
            "walls": walls,
            "doors": doors,
            "main_door_middle": [round(door.x, 2), round(door.y, 2)] if door else None,
            "windows": windows,
            "pillars": [{"id": p.id, "centre": [p.x, p.y], "width": p.width, "depth": p.depth,
                         "bounds": _bounds(pillar_box(p))} for p in room.pillars],
            "furniture_catalog": {k: {"label": v.label, "width_ft": v.width, "depth_ft": v.depth}
                                  for k, v in CATALOG.items()},
            "rules": {
                "min_walking_gap_ft": MIN_GAP_FT,
                "item_position": "x, y is the centre; rotation 90 or 270 swaps width and depth.",
                "must_stay_inside_room": True,
                "must_not_touch_pillars_or_other_items": True,
                "door_swing_must_stay_free": True,
            },
        }

    def place_item(self, type: str, x, y, rotation=0) -> dict:
        if type not in CATALOG:
            raise ToolError(f"Unknown type {type!r}. Use one of: {', '.join(CATALOG)}.")
        number = 1
        while f"{ID_PREFIX[type]}{number}" in self.items:
            number += 1
        item = PlacedItem(id=f"{ID_PREFIX[type]}{number}", type=type, x=_number(x, "x"),
                          y=_number(y, "y"), rotation=_rotation(rotation))
        self.items[item.id] = item
        return self._report(item, "placed")

    def move_item(self, id: str, x, y, rotation=None) -> dict:
        item = self._get(id)
        moved = item.model_copy(update={
            "x": _number(x, "x"), "y": _number(y, "y"),
            "rotation": item.rotation if rotation is None else _rotation(rotation),
        })
        self.items[id] = moved
        return self._report(moved, "moved")

    def remove_item(self, id: str) -> dict:
        self._get(id)
        del self.items[id]
        return {"removed": id, "items_left": len(self.items)}

    def check_layout(self) -> dict:
        items = self.item_list()
        result = check_layout(self.room, items)
        answer = {
            "passed": result.passed,
            "item_count": len(items),
            "problems": result.messages,
            "measurements": measure_layout(self.room, items),
        }
        if not result.passed:
            answer["suggested_moves"] = self._suggested_moves(result)
        return answer

    def fix_problems(self) -> dict:
        """Apply the suggested moves, then check again. The checker has the final word."""
        first = check_layout(self.room, self.item_list())
        applied = []
        if not first.passed:
            for move in self._suggested_moves(first):
                item = self.items[move["move_item"]]
                self.items[item.id] = item.model_copy(update={
                    "x": move["x"], "y": move["y"], "rotation": move["rotation"]})
                applied.append({"id": item.id, "x": move["x"], "y": move["y"],
                                "rotation": move["rotation"], "because": move["because"]})
        answer = self.check_layout()
        answer["moves_applied"] = applied
        return answer

    def render_layout(self) -> dict:
        saved = None
        if self.render_stem is not None:
            png, _ = draw_room(self.room, self.render_stem, items=self.item_list())
            saved = str(png)
        return {
            "saved_picture": saved,
            "items": [{"id": i.id, "type": i.type, "x": i.x, "y": i.y, "rotation": i.rotation,
                       "covers": _bounds(footprint(i))} for i in self.item_list()],
        }

    # --- helpers ---

    def nearest_free_spot(self, item: PlacedItem, others: list[PlacedItem]) -> dict | None:
        """The closest spot (same rotation first, then turned 90 degrees) where `item` has no
        checker problem against `others`.

        All candidate spots are screened at once with the same rules as the checker (inside
        the room, off pillars and door swings, at least the walking gap from every other
        item). The best survivor is then confirmed by the real check_layout, which has the
        final say.
        """
        floor = floor_polygon(self.room).buffer(EPS)
        keep_clear = [pillar_box(p) for p in self.room.pillars]
        for door in self.room.doors:
            geom = door_geometry(self.room, floor_polygon(self.room), door)
            if geom is not None:
                keep_clear.append(door_swing_polygon(geom))
        others_shapes = [footprint(o) for o in others]
        minx, miny, maxx, maxy = floor.bounds
        steps = np.arange(-SEARCH_RADIUS_FT, SEARCH_RADIUS_FT + 1e-9, SEARCH_STEP_FT)
        dx, dy = np.meshgrid(steps, steps)
        dx, dy = dx.ravel(), dy.ravel()
        near = dx * dx + dy * dy <= SEARCH_RADIUS_FT ** 2
        dx, dy = dx[near], dy[near]
        order = np.argsort(dx * dx + dy * dy, kind="stable")           # closest first
        dx, dy = dx[order], dy[order]
        xs, ys = np.round(item.x + dx, 2), np.round(item.y + dy, 2)

        for rotation in (item.rotation, (item.rotation + 90) % 180):
            b = footprint(item.model_copy(update={"rotation": rotation})).bounds
            half_w, half_d = (b[2] - b[0]) / 2, (b[3] - b[1]) / 2
            boxes = shapely.box(xs - half_w, ys - half_d, xs + half_w, ys + half_d)
            ok = shapely.contains(floor, boxes)
            for blocked in keep_clear:
                idx = np.flatnonzero(ok)
                ok[idx] = shapely.area(shapely.intersection(blocked, boxes[idx])) <= EPS
            for other in others_shapes:
                idx = np.flatnonzero(ok)
                ok[idx] = shapely.distance(other, boxes[idx]) >= MIN_GAP_FT - EPS
            for k in np.flatnonzero(ok)[:5]:                            # confirm with the real checker
                candidate = item.model_copy(update={"x": float(xs[k]), "y": float(ys[k]),
                                                    "rotation": rotation})
                result = check_layout(self.room, others + [candidate])
                if not any(item.id in p.item_ids for p in result.problems):
                    return {"x": candidate.x, "y": candidate.y, "rotation": rotation}
        return None

    def _suggested_moves(self, result) -> list[dict]:
        """Ready-made moves that should make the layout pass.

        Worked out on a scratch copy, one problem at a time, re-checking after each move, so
        the moves do not collide with each other. A team desk is moved before anything else.
        The model may apply them all and then call check_layout again.
        """
        scratch = dict(self.items)
        moves: dict[str, dict] = {}
        unfixable: set[str] = set()
        for _ in range(MAX_SUGGESTED_MOVES):
            problems = [p for p in check_layout(self.room, list(scratch.values())).problems
                        if p.message not in unfixable]
            if not problems:
                break
            problem = problems[0]
            ids = [i for i in problem.item_ids if i in scratch]
            ids.sort(key=lambda i: (scratch[i].type != "team_desk", -problem.item_ids.index(i)))
            for mover in ids:
                others = [v for k, v in scratch.items() if k != mover]
                spot = self.nearest_free_spot(scratch[mover], others)
                if spot:
                    scratch[mover] = scratch[mover].model_copy(update=spot)
                    moves[mover] = {"move_item": mover, **spot, "because": problem.message}
                    break
            else:
                unfixable.add(problem.message)
        return list(moves.values())

    def _get(self, item_id: str) -> PlacedItem:
        if item_id not in self.items:
            raise ToolError(f"No item with id {item_id!r}. Placed ids: {', '.join(self.items) or 'none'}.")
        return self.items[item_id]

    def _report(self, item: PlacedItem, verb: str) -> dict:
        result = check_layout(self.room, self.item_list())
        report = {
            verb: item.id, "type": item.type, "x": item.x, "y": item.y, "rotation": item.rotation,
            "covers": _bounds(footprint(item)),
            "problems": [p.message for p in result.problems if item.id in p.item_ids],
        }
        if report["problems"]:
            others = [i for i in self.item_list() if i.id != item.id]
            report["suggestion"] = self.nearest_free_spot(item, others)   # None if nothing is free nearby
        return report

    def call(self, name: str, args: dict | None) -> str:
        """Run a tool by name and return JSON text. Never raises for the model's mistakes."""
        tools = {
            "get_room_summary": self.get_room_summary, "place_item": self.place_item,
            "move_item": self.move_item, "remove_item": self.remove_item,
            "check_layout": self.check_layout, "fix_problems": self.fix_problems,
            "render_layout": self.render_layout,
        }
        if name not in tools:
            return json.dumps({"error": f"Unknown tool {name!r}. Tools: {', '.join(tools)}."})
        try:
            return json.dumps(tools[name](**(args or {})), ensure_ascii=False)
        except ToolError as error:
            return json.dumps({"error": str(error)})
        except TypeError as error:
            return json.dumps({"error": f"Wrong arguments for {name}: {error}"})
