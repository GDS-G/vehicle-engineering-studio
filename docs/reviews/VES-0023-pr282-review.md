# Review of PR 282: a face that ends in a point at the gap is read

Task VES-0023, independent Claude review. PR 282, head `31073d378cb355c063bc80b61b49224c50bc61e3`, base `claude/cad/parent` (`c8f3c6b`).
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass.** It cures a failure that came up only when PR 267 and PR 273 were together. The review of PR 273 had missed it.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| K282-1 | low | open, new here | A skin that falls away behind a flat strip of less than 0.2 mm at its edge now passes S7, before it was not checked, reproduced |
| K273-3 | low | open, older | The same with wider strips, which passed before as well. One cure should cover every width |

## What held

- With PR 275, 277, 280 and both parents merged: all 99 tests of five generator files pass, with the falling hood and both hatchbacks.
- 115 random pairs with a crease at a small angle to the gap, 34,305 places, 341 newly read: no real step passed, no false step.

## Not covered

Windows by hand.
