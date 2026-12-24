# Review of PR 152: lines on a nose or tail in three directions

Task VES-0023, independent Claude review. PR 152 (VES-0037), head `372694c07b45430e55e79c56110b65549f6fb7d7`, base `claude/generators/parent`
at `dadde01`. The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: not passed** because of D152-1. The rule that joins the two views holds up well.

**Findings**

- **D152-1 (medium):** a line beside a white area inside the vehicle, such as a white lamp glass, counts as an outer edge. If the back edge of the
  glass is marked in the side view, 40, 60, 80 or 120 mm behind the nose, the lamp is 41, 61, 81 or 121 mm off, and 16 mm is stated each time.
- **D152-2 (low, the base is silent too):** a wrongly marked inner line that is not beside white gives no line in three directions, and no word why.
- **D152-3 (low, wording):** a lamp in a recess of 40 mm is placed on the outer skin, 41 mm off with 6.8 mm stated. The pictures do not show it, so
  the guide should say it.

**What held**

- 27 invented shapes between box and round, pointed, leaning, and with a tip that rises toward the corner. In 26 the error is at most twice the
  stated one. In the last, an ellipsoid whose own edge runs through the lamp, 56 mm is off and 14 stated, but the concern `corner` appears.
- A lip of 80 mm in the middle only makes the lamp 80 mm wrong, with 42 stated and `corner`. A small ornament: 56 off, 36 stated and `corner`.
- Lines marked at the wrong height, in the middle or on the other side are still `misplaced`. Pure line drawings are refused.
- The front view still gives heights and widths.
- A top view of quite another design is no longer a conflict. The base called the right case a conflict as well, so nothing useful is lost.

**Not covered:** real drawings, a mirror as the widest place of a side view. 156 depth tests pass here.
