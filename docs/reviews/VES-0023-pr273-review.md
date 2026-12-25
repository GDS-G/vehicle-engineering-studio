# Review of PR 273: flush beside a crease along the gap (K268-1)

Task VES-0023, independent Claude review. PR 273, head `cd7e820b68286020617148f01498ed7f166924e2`, base `claude/cad/parent` (`b77b8d0`).
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass, once Foundation is green on Linux and Windows.** K268-1 is cured. The first head, `b6c5d65`, brought a new false report; `cd7e820` cures it.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| K273-1 | high | closed, was new here | `_rise` counts the length of the way over the gap, the curve beside it does not. Hood corners read 3.72. Reproduced |
| K273-2 | medium | closed, older | A slanted way can end inside the gap: 28 mm "lower" over 8 mm at a door corner with 5 mm gaps, reproduced |
| K273-3 | low | open, older | A body skin that sinks 2.5 mm over its last 8 mm passes S1 and S7 at 0.4 mm depth, reproduced |

K273-1 also gives 14.0 mm at the 5 mm front doors, (215 to 219, 644, 1366), where the skins are flush within 0.001 mm.
Without the length in `_rise` both are gone. In a scratch copy with that line, S7 has no "not met" on the plain hatchback, and 126 fit tests pass.

## Second look, `cd7e820`

- Rule S7 on two built hatchbacks, one with 5 mm front doors: nothing is "not met", at most 0.03 mm and 0.67 degrees. 12 to 100 mm of an edge stay unread and are
  reported so.
- 90 more random pairs: no false step, no step missed. 364 fit and build rule tests pass on Linux.

## What held at the first head

- Rule S7 on the built hatchback, front doors: 0.01 mm and 0.33 degrees, before 3.16 mm and 52 degrees.
- 135 random flat pairs, crease 0.5 to 14 mm behind the edge, 0 to 12 degrees to the gap, steps of 0.6 to 1.5 mm: no false step, no step missed.
- Ledges are caught by S1, droops of the door by S7. The hood corner of 0.53 mm at 5 mm depth is not reported at 0.4 mm.

## Not covered

Windows by hand. S7 was run with pull request 268 merged in a scratch copy, since the base does not have it.
