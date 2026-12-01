"""What the user asks for (Phase 4). Phase 5 and 6 will fill this from text."""

import math

from pydantic import BaseModel, Field

SEATS_PER_TABLE = 6     # one catalog meeting table seats 6
LOUNGE_SOFAS = 2        # a lounge is two sofas
MAX_COUNT = 200         # no request asks for more than this of anything
AREA_WARNING_RATIO = 0.6   # warn when the furniture would fill more than 60% of the floor


class Requirements(BaseModel):
    staff: int = Field(0, ge=0, le=MAX_COUNT)            # team desks for ordinary staff
    managers: int = Field(0, ge=0, le=MAX_COUNT)         # one manager cabin each
    team_leads: int = Field(0, ge=0, le=MAX_COUNT)       # one desk each, placed along walls or windows
    meeting_seats: int = Field(0, ge=0, le=MAX_COUNT)    # seats needed in the meeting area
    reception: bool = False
    lounge: bool = False


def people_count(req: Requirements) -> int:
    """People who need a place to sit: staff, managers and team leads."""
    return req.staff + req.managers + req.team_leads


def required_counts(req: Requirements) -> dict[str, int]:
    """How many items of each catalog type the request calls for."""
    return {
        "reception_desk": 1 if req.reception else 0,
        "meeting_table": math.ceil(req.meeting_seats / SEATS_PER_TABLE) if req.meeting_seats else 0,
        "manager_cabin": req.managers,
        "sofa": LOUNGE_SOFAS if req.lounge else 0,
        "team_desk": req.staff + req.team_leads,
    }


def requirement_fields() -> list[dict]:
    """The rows of the input form, in order. The form is drawn from this list, so it can never
    disagree with Requirements (a test checks that every field here is a Requirements field)."""
    return [
        {"key": "staff", "label": "Staff desks", "kind": "count", "min": 0, "max": MAX_COUNT,
         "item": "team_desk", "help": "One team desk for each ordinary staff member."},
        {"key": "managers", "label": "Managers", "kind": "count", "min": 0, "max": MAX_COUNT,
         "item": "manager_cabin", "help": "One private cabin for each manager."},
        {"key": "team_leads", "label": "Team leads", "kind": "count", "min": 0, "max": MAX_COUNT,
         "item": "team_desk", "help": "One desk each, placed along a wall or window."},
        {"key": "meeting_seats", "label": "Meeting seats", "kind": "count", "min": 0, "max": MAX_COUNT,
         "item": "meeting_table", "help": f"One meeting table seats {SEATS_PER_TABLE}."},
        {"key": "reception", "label": "Reception desk", "kind": "toggle", "item": "reception_desk",
         "help": "One reception desk."},
        {"key": "lounge", "label": "Lounge", "kind": "toggle", "item": "sofa",
         "help": f"A lounge is {LOUNGE_SOFAS} sofas."},
    ]
