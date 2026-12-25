# Review of PR 270: borders drawn anew, and no scrap read in place of an outline

Task VES-0023, independent Claude review. PR 270, head `dbdeee1bfe9fbe784c5e2bce31da202493c3a80d`, base `claude/cad/parent` (`f00e5b1`).
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass, once Foundation is green on Linux and Windows.** It cures the high finding G267-1 of PR 267.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| K270-1 | low | cured | With several solids the cure was lost as soon as one of them had nothing to draw, reproduced |
| K270-2 | medium | cured, for S2 together with PR 268 | S1 and S2 could say "met" for a skin in two patches, of which only one was read, reproduced |
| K268-1 | medium | open, later | A crease that runs along the seam gives a wrong step and slope, reproduced. See the review of PR 268 |

K270-2: with a trim strip between the patches S1 said "met" beside a gap of 8 mm. Now S1, S2 and S7 say "not checked" there.

## What held

- 12 invented shapes with spoiled borders came back to their volume within 3.3e-9, all valid.
- A file with another shape is still refused: moved by 0.0002 mm, scaled by 1.000001, a 1 mm hole, a side shaved by 0.001 mm, mirrored.
- Four real bodies of the hatchback build with PR 267 (`3f42d30`) and `376a232`: 5 and 4.2 mm at the front doors, 7 mm at the rear doors, 2 mm all round.
- Merged with PR 268: 181 tests of rule lines, rule checks and CAD fit, 7 border tests, 53 tests of replaced rules and rule checks.

## Not covered

Windows by hand. The redrawn copy is not compared with the first solid by the program; no case was found where it differed.
