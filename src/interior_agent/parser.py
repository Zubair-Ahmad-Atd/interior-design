"""Turn one sentence into Requirements, or ask a question (Phase 5).

One LLM call returns JSON, and Pydantic validates it. If the sentence asks for
something but gives no number, we return a question instead of guessing.

Try it:  uv run python -m interior_agent.parser "12 staff, 1 manager and a reception"
"""

import json
import sys
from dataclasses import dataclass

from pydantic import BaseModel, Field, ValidationError

from interior_agent.llm import LLM, LLMError
from interior_agent.requirements import Requirements

SYSTEM_PROMPT = """\
You turn one sentence about an office into numbers. Answer only with JSON.

Fields:
- staff: ordinary staff who each need a desk (not managers, not team leads).
- managers: people who each need a private manager cabin.
- team_leads: team leads (each gets a desk).
- meeting_seats: how many people the meeting area must seat.
- reception: true only if a reception or front desk is asked for.
- lounge: true only if a lounge, waiting area or sofa area is asked for.
- question: empty string, or ONE short question for the user.

Rules:
- Use only what the sentence says. Do not guess numbers.
- Number words count ("ten" = 10). Anything not mentioned at all is 0 or false.
- If the sentence asks for something but gives no usable number ("a few managers",
  "some staff", "a meeting room" with no size, "a team"), do not guess. Put a short
  question in `question` naming what is missing, for example
  "How many people should the meeting room seat?". Still fill in everything you do know.
- Ask ONLY about something the sentence itself mentions without a number. Never ask about
  something it does not mention: if there is no word about staff, staff is 0 and you do
  not ask about staff. A request does not need every field.
- A singular item with no number counts as one: "a manager cabin" = 1 manager,
  "a reception" = reception true, "a lounge" = lounge true. "no reception" = false.
- If the sentence does not describe an office request at all, ask what the office needs.

Examples (sentence -> what you answer):
- "Reception, a meeting room that seats 12, and 4 team leads" ->
  staff 0, managers 0, team_leads 4, meeting_seats 12, reception true, lounge false, question ""
- "an office with some managers and a meeting room" -> question "How many managers, and how
  many people should the meeting room seat?"
- "12 staff and a meeting room" -> staff 12, question "How many people should the meeting room seat?"
"""


class ParsedFields(BaseModel):
    """What the model must return. Defaults keep the JSON schema simple."""
    staff: int = 0
    managers: int = 0
    team_leads: int = 0
    meeting_seats: int = 0
    reception: bool = False
    lounge: bool = False
    question: str = Field("", description="Empty when nothing is missing.")


@dataclass
class ParseResult:
    requirements: Requirements | None = None
    question: str | None = None


def parse_requirements(sentence: str, llm: LLM) -> ParseResult:
    """Return the Requirements for the sentence, or a question when something is unclear.

    Raises LLMError when the model cannot be reached: that is not the user's mistake.
    """
    if not sentence.strip():
        return ParseResult(question="What should the office contain? For example: "
                                    "12 staff, 1 manager, a meeting room for 6 and a reception.")
    try:
        raw = llm.parse_json(SYSTEM_PROMPT, sentence, ParsedFields.model_json_schema())
        fields = ParsedFields.model_validate(json.loads(raw))
    except (json.JSONDecodeError, ValidationError):
        return ParseResult(question="I could not read that request. Please say how many staff, "
                                    "managers, team leads and meeting seats you need, and whether "
                                    "you want a reception or a lounge.")
    if fields.question.strip():
        return ParseResult(question=fields.question.strip())
    try:
        req = Requirements(**fields.model_dump(exclude={"question"}))
    except ValidationError:                      # for example a negative number
        return ParseResult(question="One of the numbers does not look right. "
                                    "Please give each number as zero or more.")
    if req == Requirements():
        return ParseResult(question="I did not find any furniture in that request. "
                                    "How many staff, managers and meeting seats do you need?")
    return ParseResult(requirements=req)


def main() -> None:
    from interior_agent.llm import GeminiLLM

    sentence = " ".join(sys.argv[1:]) or "12 staff, 1 manager, 2 team leads, a meeting area for 6 and a reception"
    try:
        result = parse_requirements(sentence, GeminiLLM())
    except LLMError as error:
        raise SystemExit(f"The AI model failed: {error}")
    print("QUESTION:" if result.question else "REQUIREMENTS:", result.question or result.requirements)


if __name__ == "__main__":
    main()
