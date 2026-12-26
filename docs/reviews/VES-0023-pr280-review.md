# Review of PR 280: the outline of a part is read faster

Task VES-0023, independent Claude review. PR 280, head `dc7a7bf16dfe0e398a5e0463565190c971975bb5`, base `claude/cad/parent` (`3186acf`).
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass.**

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| K280-1 | low | open, new here | At the pole of a sphere `normal_near` can return a normal that points into the metal, reproduced |

At a pole one tangent has about no length, and not always exactly none. The test for a flat pair of tangents is relative to both lengths, so
rounding noise passes it and is taken as the normal. A round corner of three equal rounds has such a pole. No reading changed its value by it.

## What held

- Old and new code in one process: 9600 lines through 12 kinds of solid, also moved, mirrored and scaled: the same hits and normals.
- 8800 places along their edges: the same normals but for 31 poles.
- 25 random pairs of plates with creases, 7608 places: no difference.
- The outlines of two whole built hatchbacks at two depths: no difference above 0.00002 mm, in a quarter to a half of the time.
- 133 fit tests passed on Linux.

## Not covered

Windows by hand. A cone whose tip is hit exactly by a line fails in the old code as well.
