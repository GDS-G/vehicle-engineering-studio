# Review of PR 258: the invented hatchback, whole-edge gaps and safe boxes

Task VES-0023, independent Claude review. PR 258, head `5cd4ca98e9071914cbcec9c4f64541cd5208c3ba`,
base `claude/generators/parent`. An earlier head, `7280cf3`, did not pass.

The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass once CI is green.**

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| G258-1 | medium | closed at `5cd4ca9` | A gap was good although most of the edge could not be read |
| G258-2 | low | open | A good car with neighbouring panels stays `incomplete` |

### G258-1, reproduced, closed

A plate of 600 x 400 mm lay in a body with a gap of 3 mm, and the body was taken away on some sides.

| Sides without a neighbour | Places read | At `7280cf3` | At `5cd4ca9` |
| --- | --- | --- | --- |
| 0 | 1000 of 1000 | pass | pass |
| 1 | 700 of 1000 | pass | not measured |
| 2 | 500 of 1000 | pass | not measured |
| 3 | 200 of 1000 | pass | not measured |

### G258-2, stated by the author, not measured here

Where three gaps meet, 8 to 18 places per panel cannot be read. So the gap checks of such panels are
`not_measured`, and the car is `incomplete` even if nothing is wrong. This hides nothing.

## What held

- N251-3 is closed in `measure.py`. Of 63 bumps, 6 reach out of the kernel's tight box. For each of them
  the generator now sees that a part in that place touches.
- Length, width and height still come from the mesh, so the looser box does not change them.
- A doubt of the second look at two parts that touch gives `not_measured` (read in the code).
- 420 tests without CAD and all 14 of the hatchback, with the full car, pass on Linux at `7280cf3`. At
  `5cd4ca9` the three tests that name the gap pass.

## Known faults of the cars, stated by the pull request

Uneven gaps at the hood and doors are reported as failures. The square cut is to follow.

## Not covered

- The other full cars, and Windows, except through CI.
- The full hatchback at the last head.
