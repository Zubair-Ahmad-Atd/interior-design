"""The layout agent (Phase 5): an LLM that calls our tools until the checker is happy.

The loop is plain Python. The model proposes, the tools measure, and OUR code makes
the final decision by re-running check_layout. Every step is written to a log file.

Run:  uv run python -m interior_agent.agent "6 staff, 1 manager, a meeting room for 6, reception"
"""

import argparse
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from interior_agent.catalog import PlacedItem
from interior_agent.checker import check_layout
from interior_agent.llm import LLM, LLMError, ToolResult
from interior_agent.requirements import Requirements, required_counts
from interior_agent.room import Room, load_room, validate_room
from interior_agent.tools import TOOL_SPECS, Workspace
from interior_agent.verify import area_message, missing_items, verify_final

MAX_STEPS = 25            # one step = one model call
MAX_EXPLANATION_FIXES = 2  # how often a weak explanation is sent back

SYSTEM_PROMPT = """\
You are an interior layout planner for an EXISTING office room. You do not draw; you
place furniture with tools and let the checker judge. All sizes are in feet.

You have a limited number of turns (25). A turn is one reply from you, and in ONE turn you
can call SEVERAL tools at once. So do not place items one per turn: put every item you can
in the same turn, then check. A good plan is: turn 1, place the reception, the meeting
table(s), the cabins and any sofas together; turn 2, place ALL the team desks together; turn
3, call check_layout; then fix only what it reports.

Work like this:
1. Read the room summary. The room's walls, doors, windows and pillars are fixed.
2. Place every requested item with place_item. x and y are the item's CENTRE.
3. Call check_layout. Read every problem it reports and fix them with move_item or
   remove_item. Repeat until check_layout returns passed: true. The tools help you: when
   place_item or move_item reports problems it adds a "suggestion" (the closest spot with no
   problems), and a failing check_layout adds "suggested_moves", a list of move_item calls
   that work together. The quickest way to apply them is the fix_problems tool: it moves the
   colliding items to the nearest valid spots and checks again in one step. Use it as soon as
   check_layout reports problems, and call it again if problems remain. Do not try to fix
   many collisions by guessing coordinates yourself.
4. Only then give your final answer.

Zone rules:
- Reception goes close to the main door, but outside the door's swing area.
- The meeting area goes close to reception.
- Manager cabins and team lead desks go along the walls or windows. Do not hide a
  window behind furniture without a reason.
- Team desks go in the open middle, in neat rows, all facing the same way. A desk is 4.5
  wide and 2.5 deep, so for rows put desk centres 8 ft apart across and 6 ft apart down;
  that leaves more than the 3 ft walking gap. Keep desks 4 ft or more away from other
  furniture and from pillars.
- The lounge (sofas) goes at the back of the room, far from the door.
- Leave at least 3 ft of walking space between any two items, and never block a door's swing.
- Staff and team leads each get one team desk. Managers each get one manager cabin.
  Use one meeting table per 6 meeting seats (round up). A lounge is 2 sofas.

Hard rules:
- Never say the layout is valid unless your most recent check_layout call returned
  passed: true and you have not changed anything since.
- Quote a distance only if it appears in the "measurements" of your latest check_layout
  result, with exactly that number. Never calculate or estimate distances yourself.
- Your final answer is a short plain-words explanation of each choice: the reception,
  the manager cabins, the meeting area, the team desks, and the lounge if there is one.
  Say why each is where it is. Do not call tools in the final answer.
"""


# ---------- result and log ----------

@dataclass
class AgentResult:
    ok: bool
    items: list[PlacedItem]
    explanation: str           # the model's explanation (empty when not ok)
    message: str               # a short status line for the user
    steps: int
    warnings: list[str] = field(default_factory=list)
    log_path: Path | None = None


class RunLog:
    """One JSON object per line: easy to read, easy to load."""

    def __init__(self, path: str | Path | None):
        self.path = Path(path) if path else None
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text("", encoding="utf-8")

    def write(self, kind: str, step: int | None = None, **fields) -> None:
        if not self.path:
            return
        record = {"time": time.strftime("%H:%M:%S"), "step": step, "kind": kind, **fields}
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")


# ---------- the messages we send ----------

def _items_text(items: list[PlacedItem]) -> str:
    return "\n".join(f"- {i.id}: {i.type} at x={i.x}, y={i.y}, rotation={i.rotation}" for i in items)


def _first_message(room_summary: str, req: Requirements, start_items: list[PlacedItem],
                   change_text: str | None, notes: str = "") -> str:
    parts = [f"ROOM SUMMARY (also available from get_room_summary):\n{room_summary}"]
    if change_text:
        parts.append("CURRENT LAYOUT (it passes the checker):\n" + _items_text(start_items))
        parts.append(f"CHANGE REQUESTED BY THE USER:\n{change_text}\n"
                     "Make only this change, keep the rest as it is, run check_layout, "
                     "then explain what you changed and why.")
        return "\n\n".join(parts)
    counts = {k: v for k, v in required_counts(req).items() if v}
    parts.append("REQUIREMENTS:\n" + json.dumps(req.model_dump()) +
                 "\nItems to place (catalog type: count): " + json.dumps(counts))
    if notes.strip():
        parts.append("SPECIAL WISHES FROM THE USER (follow them when the checker rules still pass; "
                     "never let them change the counts above):\n" + notes.strip())
    parts.append("Plan the layout now. Place all items in as few turns as possible by calling "
                 "several place_item tools in the same turn, and place EVERY item listed above.")
    return "\n\n".join(parts)


def _rejection(blocking: list[str]) -> str:
    return ("REJECTED: your final answer was not accepted by the program's own check.\n- "
            + "\n- ".join(blocking)
            + "\nFix the layout with the tools, call check_layout again, then give the final answer.")


def _explanation_fix(issues: list[str]) -> str:
    return ("The layout is fine, but the explanation needs a fix:\n- " + "\n- ".join(issues)
            + "\nCall check_layout if you need the measurements. Then write the final answer again, "
              "quoting only measured distances.")


# ---------- the loop ----------

def run_agent(room: Room, req: Requirements, llm: LLM, *, log_path: str | Path | None = None,
              max_steps: int = MAX_STEPS, start_items: list[PlacedItem] | None = None,
              change_text: str | None = None, render_stem: str | Path | None = None,
              notes: str = "") -> AgentResult:
    """Plan a layout (or, with change_text, change an existing one)."""
    errors = validate_room(room)
    if errors:
        raise ValueError("Cannot plan a layout in an invalid room:\n- " + "\n- ".join(errors))
    log = RunLog(log_path)
    log.write("start", room_corners=room.corners, requirements=req.model_dump(),
              change=change_text, model_steps_allowed=max_steps)

    def finish(ok, items, explanation, message, steps, warnings=()):
        log.write("end", steps, ok=ok, message=message, warnings=list(warnings))
        return AgentResult(ok, items, explanation, message, steps, list(warnings), log.path)

    if not room.doors:
        return finish(False, [], "", "The room has no door, so the layout cannot be planned.", 0)
    if change_text is None:
        too_big = area_message(room, req)
        if too_big:
            return finish(False, [], "", too_big, 0)

    ws = Workspace(room, start_items, render_stem)
    chat = llm.new_chat(SYSTEM_PROMPT, TOOL_SPECS)
    message: str | list[ToolResult] = _first_message(
        ws.call("get_room_summary", {}), req, ws.item_list(), change_text, notes)
    explanation_fixes = 0

    for step in range(1, max_steps + 1):
        try:
            turn = chat.send(message)
        except LLMError as error:
            return finish(False, ws.item_list(), "", f"The model could not be used: {error}", step - 1)
        log.write("model", step, text=turn.text, calls=[{"name": c.name, "args": c.args} for c in turn.calls])

        if turn.calls:                                   # the model wants tools run
            results = []
            for call in turn.calls:
                output = ws.call(call.name, call.args)
                log.write("tool", step, name=call.name, args=call.args, result=json.loads(output))
                results.append(ToolResult(call, output))
            message = results
            continue

        # The model says it is done. Our code decides whether that is true.
        items = ws.item_list()
        verdict = verify_final(room, None if change_text else req, items, turn.text)
        log.write("final_check", step, layout_problems=verdict.layout_problems,
                  missing=verdict.missing, explanation_issues=verdict.explanation_issues)

        if verdict.blocking:
            message = _rejection(verdict.blocking)
            continue
        if verdict.explanation_issues and explanation_fixes < MAX_EXPLANATION_FIXES:
            explanation_fixes += 1
            message = _explanation_fix(verdict.explanation_issues)
            continue

        if not check_layout(room, items).passed:         # last safety net
            raise RuntimeError("The agent was accepted with an invalid layout; this is a bug.")
        note = "Layout passes the checker."
        if verdict.explanation_issues:
            note += " The explanation still has unverified parts (see warnings)."
        return finish(True, items, turn.text, note, step, verdict.explanation_issues)

    # Out of steps: say so plainly instead of looping.
    items = ws.item_list()
    reasons = check_layout(room, items).messages + (missing_items(req, items) if not change_text else [])
    detail = " Open problems: " + "; ".join(reasons[:5]) if reasons else ""
    return finish(False, items, "",
                  f"Stopped after {max_steps} steps without an accepted layout.{detail}", max_steps)


def edit_layout(room: Room, req: Requirements, items: list[PlacedItem], change_text: str,
                llm: LLM, **options) -> AgentResult:
    """Keep the current layout and run the loop again with the user's change."""
    return run_agent(room, req, llm, start_items=items, change_text=change_text, **options)


# ---------- command line ----------

DEFAULT_SENTENCE = "6 staff, 1 manager, 1 team lead, a meeting area for 6 people and a reception"


def main() -> None:
    from interior_agent.baseline import generate_baseline
    from interior_agent.draw import draw_room
    from interior_agent.llm import GeminiLLM
    from interior_agent.parser import parse_requirements

    cli = argparse.ArgumentParser(description="Plan layouts with the AI agent.")
    cli.add_argument("sentence", nargs="?", default=DEFAULT_SENTENCE)
    cli.add_argument("--room", help="room file name, e.g. rect (default: all three)")
    cli.add_argument("--edit", help="a change to apply to the layout just produced")
    args = cli.parse_args()

    llm = GeminiLLM()
    parsed = parse_requirements(args.sentence, llm)
    if parsed.question:
        print("QUESTION:", parsed.question)
        return
    req = parsed.requirements
    print("Requirements:", req.model_dump())

    names = [args.room] if args.room else ["rect", "l_shape", "pillars"]
    for name in names:
        room = load_room(Path("rooms") / f"{name}.json")
        stem = Path("outputs") / f"agent_{name}"
        result = run_agent(room, req, llm, log_path=Path("logs") / f"agent_{name}.jsonl",
                           render_stem=stem)
        print(f"\n=== {name}: {'OK' if result.ok else 'FAILED'} after {result.steps} steps ===")
        print(result.message)
        if result.explanation:
            print(result.explanation)
        if result.items:
            draw_room(room, stem, title=f"agent {name}", items=result.items)
        if result.ok and args.edit:
            edited = edit_layout(room, req, result.items, args.edit, llm,
                                 log_path=Path("logs") / f"agent_{name}_edit.jsonl",
                                 render_stem=Path("outputs") / f"agent_{name}_edit")
            print(f"--- edit: {'OK' if edited.ok else 'FAILED'} ---\n{edited.message}\n{edited.explanation}")
            if edited.items:
                draw_room(room, Path("outputs") / f"agent_{name}_edit", title=f"agent {name} edit",
                          items=edited.items)


if __name__ == "__main__":
    main()
