# Review of PR 320: the underside in a view from the front or rear

Task VES-0023, independent Claude review. PR 320, head `3d011687be717c5ee7b06159ea0be7287ac18a6a`, base `claude/generators/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: not yet**, because of G320-1.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| G320-1 | medium | open, reproduced | A belly lower than the sill is left out when the heights are fitted, so drawings that agree are moved. |
| G320-2 | low | open, reproduced | With corners not marked, a rise close to 1 in 4 lets the side begin too far inside. |
| G320-3 | low | open, reproduced | A recessed sill 30 mm high is dropped and called the underside. |
| G308-1 | low | cured by this PR once it is merged | An underside at the start of a front or rear line cost the whole body. |

**G320-1.** Side view, front view and written clearance all say 115 mm, and the sill lies at 145 mm. The front view is then said to be drawn at 145
and is moved to 115: the sill sinks by 30 mm. If the clearance is not written, the side view is raised from 115 to 145 instead.

**G320-2.** From (500,85) to (760,145) the side begins at 669 instead of 760. With a clearance of 145 mm the sill lands at 170 mm.

## What held

- The plans of 41 trial cars without such a line are the same as before the change, to the last digit.
- 15 front and rear lines give a body each. The parent lost it for 8 of them. The plain line gives the same widths in both.
- A view that gives no body is left out and named. The rear view takes the place of the front one, and if both fail both are named.

## Not covered

- No whole car was built with the kernel for this review.
