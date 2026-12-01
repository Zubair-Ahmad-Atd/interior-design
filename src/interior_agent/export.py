"""Download files for a layout (Phase 5): SVG, PDF and TXT.

Each file holds the drawing of the layout AS IT IS NOW, the AI's written explanation, and a
"Details" section written by code (not by the AI). The Details list what changed since the first
version and the current distances, so the text never claims something that is no longer true.
"""

import io
import textwrap
from itertools import combinations

import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages

from interior_agent.catalog import CATALOG, PlacedItem, footprint
from interior_agent.checker import check_layout
from interior_agent.draw import build_figure
from interior_agent.room import Room

FORMATS = {"svg": "image/svg+xml", "pdf": "application/pdf", "txt": "text/plain; charset=utf-8"}
WRAP = 100            # characters per line under the drawing
PDF_LINES_PER_PAGE = 62


def _num(v: float) -> str:
    v = round(v + 0.0, 2)
    return str(int(v)) if v == int(v) else f"{v:g}"


def item_size(item: PlacedItem) -> tuple[float, float]:
    """Width and depth in feet as the item sits (they swap at 90 and 270 degrees)."""
    minx, miny, maxx, maxy = footprint(item).bounds
    return round(maxx - minx, 2), round(maxy - miny, 2)


def size_text(item: PlacedItem) -> str:
    w, h = item_size(item)
    return f"{_num(w)} x {_num(h)} ft"


# ---------- the Details section ----------

def changes_since_first(original: list[PlacedItem] | None, items: list[PlacedItem]) -> list[str]:
    """Plain sentences: what is different from the first layout."""
    if original is None:
        return ["The first version was not supplied, so changes cannot be listed."]
    before = {i.id: i for i in original}
    now = {i.id: i for i in items}
    lines = []
    for item_id in sorted(now.keys() - before.keys()):
        lines.append(f"{item_id} ({CATALOG[now[item_id].type].label}) was added at x {_num(now[item_id].x)}, y {_num(now[item_id].y)}.")
    for item_id in sorted(before.keys() - now.keys()):
        lines.append(f"{item_id} ({CATALOG[before[item_id].type].label}) was removed.")
    for item_id in sorted(now.keys() & before.keys()):
        a, b = before[item_id], now[item_id]
        if (a.x, a.y) != (b.x, b.y):
            lines.append(f"{item_id} was moved from x {_num(a.x)}, y {_num(a.y)} to x {_num(b.x)}, y {_num(b.y)}.")
        if a.rotation != b.rotation:
            lines.append(f"{item_id} was turned from {a.rotation} to {b.rotation} degrees.")
        if a.type != b.type:
            lines.append(f"{item_id} changed type from {CATALOG[a.type].label} to {CATALOG[b.type].label}.")
    return lines or ["Nothing has changed since the first version."]


def closest_gaps(items: list[PlacedItem]) -> list[str]:
    """For every item: its nearest neighbour and the edge-to-edge gap (the distance the checker uses).
    A pair is listed once, even when each item is the other's nearest."""
    shapes = {i.id: footprint(i) for i in items}
    seen: set[frozenset[str]] = set()
    lines = []
    for item in items:
        others = [(shapes[item.id].distance(shapes[o.id]), o.id) for o in items if o.id != item.id]
        if not others:
            continue
        gap, other = min(others)
        pair = frozenset((item.id, other))
        if pair not in seen:
            seen.add(pair)
            lines.append(f"{item.id} to {other}: {gap:.1f} ft")
    return lines


def tightest_pair(items: list[PlacedItem]) -> str | None:
    pairs = [(footprint(a).distance(footprint(b)), a.id, b.id) for a, b in combinations(items, 2)]
    if not pairs:
        return None
    gap, a, b = min(pairs)
    return f"The tightest gap is {a} to {b}: {gap:.1f} ft."


def build_details(room: Room, items: list[PlacedItem], original: list[PlacedItem] | None) -> list[str]:
    """The Details section as lines of text."""
    result = check_layout(room, items)
    lines = ["DETAILS (written by code from the layout as it is now)", ""]
    if result.passed:
        lines.append("Checker result: PASS. The layout follows every rule.")
    else:
        lines.append(f"Checker result: {len(result.problems)} problem(s):")
        lines += [f"  - {p.message}" for p in result.problems]
    lines += ["", "Changes since the first version:"]
    lines += [f"  - {c}" for c in changes_since_first(original, items)]
    lines += ["", f"Items ({len(items)}), sizes in {room.unit}:"]
    width = max((len(i.id) for i in items), default=2)
    for item in sorted(items, key=lambda i: i.id):
        lines.append(f"  {item.id:<{width}}  {CATALOG[item.type].label:<15} {size_text(item):<14} "
                     f"centre x {_num(item.x)}, y {_num(item.y)}, turned {item.rotation} degrees")
    lines += ["", "Distances, edge to edge:"]
    gaps = closest_gaps(items)
    lines += [f"  {g}" for g in gaps] or ["  (only one item, nothing to measure)"]
    tight = tightest_pair(items)
    if tight:
        lines.append(f"  {tight}")
    return lines


def build_text(room: Room, items: list[PlacedItem], original: list[PlacedItem] | None, explanation: str) -> str:
    """The whole written part: explanation, a note when it is out of date, then the Details."""
    lines = ["WHY IT IS LAID OUT THIS WAY", ""]
    explanation = explanation.strip()
    lines += textwrap.wrap(explanation, WRAP) if explanation else ["(No written explanation was supplied.)"]
    if original is not None and original != items:
        lines += ["", *textwrap.wrap(
            "Note: the explanation above was written for the first layout. The layout has been edited since, "
            "so the Details below describe the layout as it is now.", WRAP)]
    lines += ["", *build_details(room, items, original)]
    return "\n".join(lines) + "\n"


# ---------- the three files ----------

def _drawing_with_text(room: Room, items: list[PlacedItem], text: str):
    """The 2D drawing with the written part wrapped underneath, as one figure."""
    fig, ax = build_figure(room, None, items, show_sizes=True)
    wrapped = [w for line in text.splitlines() for w in (textwrap.wrap(line, WRAP, subsequent_indent="    ") or [""])]
    top = 7.0
    extra = 0.7 + 0.165 * len(wrapped)
    fig.set_size_inches(9, top + extra)
    frac = extra / (top + extra)
    ax.set_position([0.09, frac + 0.07 * top / (top + extra), 0.62, (1 - frac) - 0.14 * top / (top + extra)])
    fig.text(0.04, frac - 0.2 / (top + extra), "\n".join(wrapped), va="top", ha="left", fontsize=8.5, family="DejaVu Sans Mono")
    return fig


def export_svg(room: Room, items: list[PlacedItem], text: str) -> bytes:
    fig = _drawing_with_text(room, items, text)
    buffer = io.StringIO()
    with plt.rc_context({"svg.fonttype": "none"}):
        fig.savefig(buffer, format="svg", bbox_inches="tight")
    plt.close(fig)
    return buffer.getvalue().encode("utf-8")


def export_pdf(room: Room, items: list[PlacedItem], original: list[PlacedItem] | None, explanation: str) -> bytes:
    """Page 1: the drawing and the explanation. Next pages: the Details (every item with its size in feet)."""
    buffer = io.BytesIO()
    with plt.rc_context({"pdf.fonttype": 42}):
        with PdfPages(buffer) as pdf:
            note = build_text(room, items, original, explanation).split("\nDETAILS")[0]
            fig = _drawing_with_text(room, items, note)
            pdf.savefig(fig, bbox_inches="tight")
            plt.close(fig)
            details = build_details(room, items, original)
            lines = [w for line in details for w in (textwrap.wrap(line, WRAP, subsequent_indent="    ") or [""])]
            for start in range(0, len(lines), PDF_LINES_PER_PAGE):
                page = plt.figure(figsize=(8.5, 11))
                page.text(0.06, 0.96, "\n".join(lines[start:start + PDF_LINES_PER_PAGE]), va="top", ha="left",
                          fontsize=8.5, family="DejaVu Sans Mono")
                pdf.savefig(page)
                plt.close(page)
    return buffer.getvalue()


def export_layout(room: Room, items: list[PlacedItem], original: list[PlacedItem] | None,
                  explanation: str, fmt: str) -> bytes:
    if fmt == "txt":
        return build_text(room, items, original, explanation).encode("utf-8")
    if fmt == "svg":
        return export_svg(room, items, build_text(room, items, original, explanation))
    if fmt == "pdf":
        return export_pdf(room, items, original, explanation)
    raise ValueError(f"Unknown format: {fmt}")
