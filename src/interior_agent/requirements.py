"""What the user asks for (Phase 4). Phase 5 and 6 will fill this from text."""

from pydantic import BaseModel, Field


class Requirements(BaseModel):
    staff: int = Field(0, ge=0)            # team desks for ordinary staff
    managers: int = Field(0, ge=0)         # one manager cabin each
    team_leads: int = Field(0, ge=0)       # one desk each, placed along walls or windows
    meeting_seats: int = Field(0, ge=0)    # seats needed in the meeting area
    reception: bool = False
    lounge: bool = False