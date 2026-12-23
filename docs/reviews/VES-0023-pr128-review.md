# Review of PR 128: tilted side views, ridges, unclear places

Task VES-0023, independent Claude review. PR 128 (VES-0037), head `9e148618ab3d632d440af8af2fbb8566c3cea0a1`, base `claude/generators/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All pictures are invented.

**Verdict: not passed.** A ridge can get the wrong direction without any warning.

## Findings

- **G128-1, high.** If a ridge is marked at the width of its flat top, `direction` is turned round: raised reads as
  pressed and the reverse, with `direction_support` 1.0 and no concern. Three of three plain ridges on a rendered
  height field, both ways. In random drawings 4 of 16 without lines and 12 of 12 with lines were wrong. Marked at
  the outer width, 0 of 23 were wrong. `turned` takes the two flanks for the surface around the ridge.
- **G128-2, medium.** A tilt that is noticed but not corrected leaves small stated errors. With four marks at 3.5
  degrees one height was 27.5 mm off, stated 5.1 mm, was not open, and no concern named the tilt.
- **G128-3, low.** With five marks, one of them 60 mm wrong, a tilt of 3.5 degrees gave no warning in 57% of the cases;
  with eight marks 10%. The runbook should say so. A part that exists on the near side only and forms the
  upper outline would be refused as `far_side`; found by reading, not by a test.

## What was checked and is right

Calculation with 150 cases for each row; marks 3 mm off at random.

| Case | Result |
|---|---|
| Straight view, right marks or one wrong | corrected in 0 to 1% |
| Straight view, two marks wrong in the same way | 3 to 6% with 5 or 6 marks, at most 1% with 8 or 11 |
| 3.5 degrees, right marks | corrected in 87% with 5 marks, 99 to 100% from 8 on; worst height 21 mm off with 5 marks |
| Stated errors with right marks | never exceeded more than three times |
| Front view tilted, side view straight | never corrected |
| Both tilted by 3.5 degrees | corrected in 99% from 8 marks on, worst height 14 mm off |

Not checked: cast shadows, a wrong direction of light, real art.
