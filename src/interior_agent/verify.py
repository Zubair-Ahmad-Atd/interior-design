"""Our own checks on the agent's final answer (Phase 5).

Whatever the model says, this code decides. It re-runs check_layout, compares the
layout with the request, and checks that the explanation covers the main zones and
only quotes distances that were measured.
"""

import re
from dataclasses import dataclass, field

from interior_agent.catalog import CATALOG, PlacedItem
from interior_agent.checker import MIN_GAP_FT, check_layout
from interior_agent.measure import measure_layout
from interior_agent.requirements import Requirements, required_counts
from interior_agent.room import Room, floor_polygon, wall_length

DISTANCE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:ft|feet|foot)\b", re.IGNORECASE)
TOLERANCE = 0.11     # measurements are rounded to 0.1 ft


@dataclass
class Verdict:
    layout_problems: list[str] = field(default_factory=list)    # from check_layout
    missing: list[str] = field(default_factory=list)            # layout vs the request
    explanation_issues: list[str] = field(default_factory=list)

    @property
    def blocking(self) -> list[str]:
        """Problems that always reject the answer."""
        return self.layout_problems + self.missing


def area_message(room: Room, req: Requirements) -> str | None:
    """A clear message when the request cannot possibly fit by floor area alone."""
    need = sum(n * CATALOG[kind].width * CATALOG[kind].depth
               for kind, n in required_counts(req).items())
    area = floor_polygon(room).area
    if need > area:
        return (f"Not enough floor area: the furniture needs about {need:.0f} sq ft but the room "
                f"has {area:.0f} sq ft. Reduce the request or use a bigger room.")
    return None


def missing_items(req: Requirements, items: list[PlacedItem]) -> list[str]:
    """Compare what was placed with what was asked for."""
    problems = []
    for kind, wanted in required_counts(req).items():
        have = sum(1 for i in items if i.type == kind)
        if have != wanted:
            label = CATALOG[kind].label.lower()
            problems.append(f"The request needs exactly {wanted} {label}(s) but the layout has {have}.")
    return problems


def unverified_distances(text: str, room: Room, items: list[PlacedItem]) -> list[str]:
    """Distances in the text (like '3.5 ft') that match no measurement or known size."""
    allowed = set(measure_layout(room, items).values()) | {MIN_GAP_FT}
    for size in CATALOG.values():
        allowed |= {size.width, size.depth}
    allowed |= {round(wall_length(room, n), 1) for n in range(len(room.corners))}
    allowed |= {d.width for d in room.doors} | {w.width for w in room.windows}
    allowed |= {v for p in room.pillars for v in (p.width, p.depth, p.height)}
    bad = []
    for match in DISTANCE.finditer(text):
        number = float(match.group(1))
        if not any(abs(number - a) <= TOLERANCE for a in allowed):
            bad.append(match.group(0))
    return bad


def explanation_gaps(req: Requirements, text: str) -> list[str]:
    """Zones the request asked for that the explanation never mentions."""
    lower = text.lower()
    wanted = [
        (req.reception, ("reception",), "the reception"),
        (req.managers > 0, ("cabin", "manager"), "the manager cabins"),
        (req.meeting_seats > 0, ("meeting",), "the meeting area"),
        (req.lounge, ("lounge", "sofa"), "the lounge"),
        (req.staff + req.team_leads > 0, ("desk", "team"), "the team desks"),
    ]
    return [f"The explanation does not mention {name}."
            for asked, words, name in wanted if asked and not any(w in lower for w in words)]


def verify_final(room: Room, req: Requirements | None, items: list[PlacedItem],
                 text: str) -> Verdict:
    """Everything our code checks about a final answer.

    req is None for edits: the change text may add or remove furniture, so counts
    and zone coverage are not enforced, but the checker and the distances still are.
    """
    verdict = Verdict()
    verdict.layout_problems = check_layout(room, items).messages
    if req is not None:
        verdict.missing = missing_items(req, items)
    if not text.strip():
        verdict.explanation_issues.append("The final answer has no explanation.")
        return verdict
    if req is not None:
        verdict.explanation_issues += explanation_gaps(req, text)
    for quoted in unverified_distances(text, room, items):
        verdict.explanation_issues.append(
            f"The distance '{quoted}' is not in the latest check_layout measurements.")
    return verdict
