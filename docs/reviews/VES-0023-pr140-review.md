# Review of PR 140: correct bodies are no longer refused beside an edge

Task VES-0023, independent Claude review. PR 140 (VES-0022), head `723debc67919bafb3fc06eda7ba34ef3dc5ec077`, base `claude/cad/parent`
at `89616d1`. The reviewer shares a model with the author. Owner acceptance is open. An earlier head, `a81eb6e`, was replaced by its author.

**Verdict: PASS** once CI is green. No new finding. K127-6 and K134-1 to K134-3 are closed.

**What held**

- About 8,000 points 0.0137 mm above or below a face and up to 0.05 mm from an edge, on a scaled loft and on a generated body: none answered wrong.
- 48 checks of a cut, a union and an intersection on that body, with a turned box at three places: the 9 right results are accepted. The 39 wrong
  ones are refused: nothing done, not joined, nothing left, and a tool 1, 0.2 and 0.05 mm aside.
- With PR 123 at `6883fa5` merged, the invented outlines dp_15_n_3, dp_30_n_3 and hand15 get a body.
- The gap along a door: burrs of 2.5, 4 and 9 mm are found at every place tried. One of 1.5 mm is found at one of two places, as the runbook says.
- Walls that lean by 30, 45 and 60 degrees read 2.598, 2.121 and 1.500 mm, as calculated. A rib inside the door and flanges change nothing.
- 281 CAD tests pass here.

**Not covered:** the author reports an older fault for the next change: a fillet of an edge that bends by less than about 6 degrees can be skipped
without a word. It was not tried here.
