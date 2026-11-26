# Baseline weaknesses (Phase 4)

These are the things the rule-based baseline does badly. The AI agent in Phase 5 has to improve on them.

1. **Awkward spacing and no real rows.**
   The desks are only pulled towards the middle by a score, so the leftovers end up scattered.
   In the 30 x 20 ft room, `desk6` is turned sideways against the left wall, and `desk3` and `desk5` sit at different heights from each other.

2. **Wasted space and no balance.**
   In the pillars room, the whole bottom third and the right side are empty while items cluster at the top and left.
   The baseline also never checks that a person can walk from the door to every desk, because the checker has no route check yet.

3. **Windows are blocked.**
   The team lead desk (`lead1`) sits directly in front of window W1 in the 30 x 20 ft room and in the pillars room.
   The rule only says "near a window", not "don't block it", and it has no idea who should get the daylight.

4. **No explanation and no edits.**
   It outputs coordinates and nothing else, and it can't take an instruction like "move the meeting room next to the window".

5. **A team lead is just a desk.**
   The rules are fixed, so it can't weigh trade-offs, for example noise near reception against a quiet meeting table.