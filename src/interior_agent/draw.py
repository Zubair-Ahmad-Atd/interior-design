"""Draw a validated Room, and optionally a layout of items, as a 2D picture.

Saves a PNG (to look at) and an SVG (for the web page in Phase 6).
Coordinates match the JSON: (0, 0) is the top-left and y grows downward.
"""

import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # draw to files only; no pop-up window
import matplotlib.pyplot as plt
from matplotlib.patches import Patch, Rectangle
from matplotlib.patches import Polygon as MplPolygon

from interior_agent.catalog import CATALOG, PlacedItem, footprint
from interior_agent.checker import check_layout
from interior_agent.geometry import at, door_geometry, wall_frame
from interior_agent.room import Room, floor_polygon, load_room, validate_room, wall_length

# ---------- look and feel ----------
FLOOR = "#f3efe6"
WALL = "#3b3b3b"
WINDOW = "#2f80ed"
DOOR = "#c0392b"
PILLAR = "#1f1f1f"
FAIL = "#e63946"        # items that break a rule
WALL_LW = 7             # wall thickness in points (not to scale, just readable)
TYPE_COLOR = {
    "team_desk": "#8ecae6",
    "manager_cabin": "#b8a1d9",
    "reception_desk": "#f4b860",
    "meeting_table": "#90be6d",
    "sofa": "#f4a6c1",
}


# ---------- small helpers ----------

def _fmt(value: float) -> str:
    """30.0 -> '30', 12.0416 -> '12.04'."""
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _solid_parts(length: float, gaps: list[tuple[float, float]]):
    """Split 0..length into solid pieces, leaving out the gaps."""
    parts, pos = [], 0.0
    for a, b in sorted(gaps):
        a, b = max(a, 0.0), min(b, length)
        if a > pos:
            parts.append((pos, a))
        pos = max(pos, b)
    if pos < length:
        parts.append((pos, length))
    return parts


# ---------- the drawing ----------

def build_figure(room: Room, title: str | None = None, items: list[PlacedItem] | None = None,
                 show_sizes: bool = False):
    """Build the picture and return (fig, ax). Nothing is saved here.

    If `items` is given, the layout is checked and failing items are drawn red.
    """
    floor = floor_polygon(room)
    minx, miny, maxx, maxy = floor.bounds
    biggest = max(maxx - minx, maxy - miny)
    pad = 0.2 * biggest + 2          # same on all sides, so shapes are not stretched
    label_dist = 0.045 * biggest + 0.8

    fig, ax = plt.subplots(figsize=(9, 7))

    # floor
    xs, ys = zip(*room.corners)
    ax.fill(xs, ys, color=FLOOR, zorder=1, gid="floor")

    frames = {}
    for n in range(len(room.corners)):
        frame = wall_frame(room, floor, n)
        if frame is not None:
            frames[n] = frame

    # walls: solid pieces with a gap where each door is
    for n, (start, u, normal, length) in frames.items():
        gaps = [(d.offset, d.offset + d.width) for d in room.doors if d.wall == n]
        for a, b in _solid_parts(length, gaps):
            p, q = at(start, u, a), at(start, u, b)
            ax.plot([p[0], q[0]], [p[1], q[1]], color=WALL, lw=WALL_LW,
                    solid_capstyle="butt", zorder=3, gid=f"wall:{n}")
    ax.plot(xs, ys, "o", color=WALL, ms=WALL_LW, zorder=3, gid="corners")  # round joints

    # windows: blue bars on their wall
    for w in room.windows:
        if w.wall not in frames:
            continue
        start, u, normal, length = frames[w.wall]
        p, q = at(start, u, w.offset), at(start, u, w.offset + w.width)
        ax.plot([p[0], q[0]], [p[1], q[1]], color=WINDOW, lw=WALL_LW,
                solid_capstyle="butt", zorder=4, gid=f"window:{w.id}")
        c = at(start, u, w.offset + w.width / 2)
        ax.text(c[0] + normal[0] * 0.9, c[1] + normal[1] * 0.9, w.id, color=WINDOW,
                fontsize=8, ha="center", va="center", zorder=7)

    # doors: the hinge is at the start end of the gap; the arc shows the swing
    for d in room.doors:
        g = door_geometry(room, floor, d)
        if g is None:
            continue
        ax.plot(*zip(*g.arc), "--", color=DOOR, lw=1.3, zorder=5, gid=f"door-arc:{d.id}")
        ax.plot([g.hinge[0], g.leaf_tip[0]], [g.hinge[1], g.leaf_tip[1]],
                color=DOOR, lw=2, solid_capstyle="butt", zorder=5, gid=f"door-leaf:{d.id}")
        ax.text(g.hinge[0] + (g.along[0] + g.swing_dir[0]) * d.width * 0.5,
                g.hinge[1] + (g.along[1] + g.swing_dir[1]) * d.width * 0.5, d.id,
                color=DOOR, fontsize=8, ha="center", va="center", zorder=7)

    # pillars: dark squares centred on (x, y)
    for p in room.pillars:
        ax.add_patch(Rectangle((p.x - p.width / 2, p.y - p.depth / 2), p.width, p.depth,
                               color=PILLAR, zorder=6, gid=f"pillar:{p.id}"))
        ax.text(p.x + p.width / 2 + 0.3, p.y - p.depth / 2 - 0.3, p.id, fontsize=8,
                ha="left", va="bottom", zorder=7)

    # furniture: coloured by type, red when the checker reports a problem
    result = None
    if items is not None:
        result = check_layout(room, items)
        for item in items:
            shape = footprint(item)
            failing = item.id in result.failing_ids
            ax.add_patch(MplPolygon(
                list(shape.exterior.coords), closed=True,
                facecolor=FAIL if failing else TYPE_COLOR[item.type],
                edgecolor="#7a0f18" if failing else "#444444",
                lw=2 if failing else 1, alpha=0.9, zorder=4, gid=f"item:{item.id}"))
            label = item.id
            if show_sizes:                      # "desk1" and under it the size in feet, turned items swapped
                minx_i, miny_i, maxx_i, maxy_i = shape.bounds
                label = f"{item.id}\n{_fmt(maxx_i - minx_i)} x {_fmt(maxy_i - miny_i)} ft"
            ax.text(shape.centroid.x, shape.centroid.y, label, fontsize=7 if show_sizes else 8,
                    color="white" if failing else "#222222", fontweight="bold" if failing else None,
                    ha="center", va="center", zorder=7)
        handles = [Patch(facecolor=TYPE_COLOR[t], edgecolor="#444444", label=CATALOG[t].label)
                   for t in TYPE_COLOR if any(i.type == t for i in items)]
        if result.failing_ids:
            handles.append(Patch(facecolor=FAIL, edgecolor="#7a0f18", label="Breaks a rule"))
        if handles:
            ax.legend(handles=handles, loc="upper left", bbox_to_anchor=(1.01, 1),
                      frameon=False, fontsize=9)

    # wall numbers and lengths, placed outside the wall
    for n, (start, u, normal, length) in frames.items():
        out = (-normal[0], -normal[1])
        mid = at(start, u, length / 2)
        ha = "left" if out[0] > 0.3 else "right" if out[0] < -0.3 else "center"
        va = "top" if out[1] > 0.3 else "bottom" if out[1] < -0.3 else "center"
        ax.text(mid[0] + out[0] * label_dist, mid[1] + out[1] * label_dist,
                f"wall {n}: {_fmt(wall_length(room, n))} {room.unit}",
                fontsize=9, ha=ha, va=va, zorder=7, gid=f"wall-label:{n}")

    # equal axes, y grows downward like the JSON
    ax.set_xlim(minx - pad, maxx + pad)
    ax.set_ylim(maxy + pad, miny - pad)
    ax.set_aspect("equal", adjustable="box")
    ax.grid(True, color="#e5e7eb", lw=0.6)
    ax.set_axisbelow(True)
    ax.set_xlabel(f"x ({room.unit})")
    ax.set_ylabel(f"y ({room.unit}), grows downward")

    heading = f"{title} - " if title else ""
    heading += f"{_fmt(floor.area)} sq {room.unit}"
    colour = "black"
    if result is not None:
        n = len(result.problems)
        heading += " - PASS" if result.passed else f" - FAIL ({n} problem{'s' if n != 1 else ''})"
        colour = "#1b7f3b" if result.passed else FAIL
    ax.set_title(heading, color=colour)
    return fig, ax


def draw_room(room: Room, out_stem, title: str | None = None, check: bool = True,
              items: list[PlacedItem] | None = None):
    """Save <out_stem>.png and <out_stem>.svg. Returns (png_path, svg_path)."""
    if check:
        errors = validate_room(room)
        if errors:
            raise ValueError("Cannot draw an invalid room:\n- " + "\n- ".join(errors))
    out_stem = Path(out_stem)
    out_stem.parent.mkdir(parents=True, exist_ok=True)
    png, svg = Path(f"{out_stem}.png"), Path(f"{out_stem}.svg")

    fig, _ = build_figure(room, title, items)
    fig.savefig(png, dpi=150, bbox_inches="tight")
    with plt.rc_context({"svg.fonttype": "none"}):   # keep text as text in the SVG
        fig.savefig(svg, bbox_inches="tight")
    plt.close(fig)
    return png, svg


def main() -> None:
    """Draw every room in rooms/ into outputs/ (run from the project folder)."""
    for path in sorted(Path("rooms").glob("*.json")):
        png, svg = draw_room(load_room(path), Path("outputs") / path.stem, title=path.name)
        print(f"{path.name}: {png}  {svg}")


if __name__ == "__main__":
    main()
