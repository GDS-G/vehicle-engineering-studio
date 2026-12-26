# Review of PR 316: the self-crossing check says where

Task VES-0023, independent Claude review. PR 316, head `2d94b22dfa128dd368546ec5600ad1ef406309bc`, base `claude/cad/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass** once CI is green, on Windows above all. The first head, `3571263`, was passed here by mistake; that pass was withdrawn.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| K316-1 | medium | closed at 2d94b22 | An error while the place was looked for replaced the verdict, and the second try of PR 310 did not run. |
| K316-2 | low | closed at 2d94b22 | A box with nan, or two boxes that share no room, was printed as a place. |
| K310-1 | low | closed | The runbook says what a join with a tolerance can hide. |

## What held

- Five kinds of error, planted in each of four functions at every call, and in one single call from the first to the eighth: the verdict stays
  `self_intersection` with the step, and the other pairs are still named.
- Boxes with nan, inf, upside down or missing: the plain message, and `crossings` stays valid JSON.
- Boxes that take 3 seconds each: the search ends after 12 seconds with two pairs.
- 1182 random real crossings: the same verdict with and without the search, and a sensible place each time.
- The second try runs before any place is looked for. All 231 tests of `test_cad_operations.py` pass on Linux.

## Not covered

- Windows, where the fault first showed, was left to CI.
- One box cannot be stopped half way. The time limit of the part still holds.
