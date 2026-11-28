"""What the user asks for (Phase 4). Phase 5 and 6 will fill this from text."""

import math

from pydantic import BaseModel, Field

SEATS_PER_TABLE = 6     # one catalog meeting table seats 6
LOUNGE_SOFAS = 2        # a lounge is two sofas


class Requirements(BaseModel):
    staff: int = Field(0, ge=0)            # team desks for ordinary staff
    managers: int = Field(0, ge=0)         # one manager cabin each
    team_leads: int = Field(0, ge=0)       # one desk each, placed along walls or windows
    meeting_seats: int = Field(0, ge=0)    # seats needed in the meeting area
    reception: bool = False
    lounge: bool = False


def required_counts(req: Requirements) -> dict[str, int]:
    """How many items of each catalog type the request calls for."""
    return {
        "reception_desk": 1 if req.reception else 0,
        "meeting_table": math.ceil(req.meeting_seats / SEATS_PER_TABLE) if req.meeting_seats else 0,
        "manager_cabin": req.managers,
        "sofa": LOUNGE_SOFAS if req.lounge else 0,
        "team_desk": req.staff + req.team_leads,
    }
