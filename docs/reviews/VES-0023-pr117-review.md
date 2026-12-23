# Review of PR 117: steps in side and end views

Task VES-0023, independent Claude review. PR 117 (VES-0037), heads `339fe5ea5745ad9fd56d2967eb42342301dca762` and
`946d68a81450e0996ce129690429b2913ef120b5`, base `claude/generators/parent` at `f892cc1`. The reviewer shares a model with the author.
Owner acceptance is open. One pixel is one unit of length below, unless a scale is given.

**Verdict at `e85ab6a`: PASS when CI is green**, see the retest below. P102-4 is closed. The first part describes the two heads above.

- **Steps:** 80 pictures of invented cars with door frame, rocker, pillar and cowl line, marks 2 and 5 pixels off, both sides, front and rear.
  Every settled line and every depth is right, also which side is meant: outside, above, below, ahead. The largest depth error is
  1.3 mm at 2 mm per pixel. Six outlines stay open, each with its reason. Both heads give the same results.
- **Outer size of clean pictures:** the ends of an ellipse are now within 0.5 pixels; before they were 0.7 to 1.4 short.
- **Marks with rough points:** 266 marks with points up to 12 pixels off: 256 right, 10 left open, none wrong. A flat line that crosses two
  edges no longer counts as one of them (P102-4).
- **Lines beside holes:** a real jog of 6 pixels is kept and reported. A line that another one crosses is 0.9 to 1.4 pixels off instead of 1.9 to 2.3.

**G117-1, medium.** Noise pushes the outer size outward, without a warning. 16 drawings of a part of 320 x 200 pixels for each case:

| Noise, share of white | Largest error, box and ellipse, now | Before this PR |
|---|---|---|
| 0.01 | 0.8 | 1.6 |
| 0.02 | 1.3 | 1.3 |
| 0.03 | 9.5 | 1.9 |
| 0.045 | 18.6 | 4.5 |

Pointed ends reach 16 pixels at 0.03 (before 6). The largest of many short pieces is taken, and noise makes the largest one larger. Taking the
second largest halves the error at 0.045 and changes nothing without noise. A wrong size of a few percent changes every measured place.

**G117-2, low.** `steady` also moves a line that really bends a little and has no other edge beside it. With a kink of 4 degrees, 5 of 6 lines
went from 0.8 to 2 pixels off, and nothing is reported below 2.5 pixels.

**Limits that are older than this PR and should be named in the runbook:** a soft shadow under the part (12 to 16 pixels at the bottom),
parts thinner than about 8 pixels that stick out (left out), and marks up to about 8 pixels beside the part (counted as part).

## Retest at `e85ab6a`

Head `e85ab6ae70313e5dc03118087d378a8b98d3ddc5`. **G117-1 is closed.** The runbook names the older limits, and the summary prints how far the found
size of each picture is from the written one.

- Noise of 0.03: box and ellipse are within 0.8 pixels, on very light parts within 3. Pointed ends are 7 pixels short at worst.
- Clean pictures: pointed ends are about 1 pixel short instead of 3.
- Off-white paper, light that falls off to one side and patchy paper are as good as before or better.
- Strongly darkened corners give a size that is far too large, before and after this change.
- Dots 2 pixels beside the part and dimension lines up to 8 pixels beside it still count as part, as the runbook says.
- The invented cars give the same right results.
- Noise of 0.045: boxes are within 1.1 pixels. Very light ellipses are 3.7 pixels too small at worst, and very light pointed ends 7.7.

**G117-2 stays open, low.**

## PR 126: warnings, at `b60b07f`

PR 117 was merged at `e85ab6a`. The two commits after it are PR 126, head `b60b07f94e143a4831d8a866fb9ac82d6f8dee88`. **PASS when CI is green.** The measuring is unchanged since `e85ab6a`. New are warnings for grainy
paper and for a part that reaches the edge of its picture.

- 384 own drawings with four paper tones and grain up to 3 pixels wide: 77 sizes were more than 3 pixels wrong, and each had a warning.
- Clean paper of all four tones gives no false warning. Evenly falling light of 2 percent gives the warning for grain although the size is right.
- 12 more invented cars give right results.
- **G117-2 is closed** as a limit written down in ADR-010. The author tried three other ways, and each made painted rims worse.
- 63 drawings with corners 2 to 30 percent darker: all 27 wrong sizes had a warning. Up to 8 percent the size is right within 1.7 pixels.
