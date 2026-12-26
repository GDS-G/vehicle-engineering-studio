# Review of PR 316: the self-crossing check says where

Task VES-0023, independent Claude review. PR 316, head `35712631faab50a0f29da879de230d9f8760386f`, base `8e39ef9e` of
`claude/cad/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass** once CI is green. No finding. K310-1 is closed by its words in the runbook.

## What held

- 2667 random real crossings between 0.0001 and 6 mm, half of them on bodies that were turned and moved: the verdict is the same with and without
  the search for the place, and a place is given each time. On those that were not moved, the shared room reached the crossing each time.
- The trial body that the old kernel refused: four pairs, at the flanges of the front wheel arches, found in 0.2 seconds in all. The second try
  ran after it and passed.
- 35 selected tests of `test_cad_operations.py` pass on Linux.

## Note

The boxes are measured before the verdict is returned. If that ever raised an error, it would read `kernel_error`, and no second try would
follow. No case was found that does.
