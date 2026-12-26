# Review of PR 316: the self-crossing check says where

Task VES-0023, independent Claude review. PR 316, head `35712631faab50a0f29da879de230d9f8760386f`, base `8e39ef9e` of
`claude/cad/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: not yet.** An earlier "pass" of this review was withdrawn: it had K316-1 only as a note, and CI on Windows then showed a case.
K310-1 is closed by its words in the runbook.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| K316-1 | medium | open, reproduced | An error while the place is looked for replaces the verdict, and the second try of PR 310 does not run. |
| K316-2 | low | open, reproduced | A box with nan, or two boxes that share no room, would still be printed as a place. |

**K316-1.** On Windows `exact_bounds` finds no point on a face of a wrong ring, and the answer is `kernel_error` instead of `self_intersection`.
On Linux the same follows from errors planted in `exact_bounds`, `_least_dimension` and `_where`, with two boxes that cross. Some come out as raw
exceptions. The bad shape is still refused, so nothing wrong gets through; but a good body that needs the second try can be lost.

**K316-2.** Seen only with planted boxes.

## What held

- 2667 random real crossings between 0.0001 and 6 mm, half of them on bodies that were turned and moved: the verdict is the same with and without
  the search for the place, and a place is given each time. On those that were not moved, the shared room reached the crossing each time.
- The trial body that the old kernel refused: four pairs, at the flanges of the front wheel arches, found in 0.2 seconds in all. The second try
  ran after it and passed.
- 35 selected tests of `test_cad_operations.py` pass on Linux.
