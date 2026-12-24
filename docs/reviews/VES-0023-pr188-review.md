# Review of PR 188: outlines in the top view, such as a hood

Task VES-0023, independent Claude review. PR 188, head `33433f59d0d2aa6438db4ab5d156cc04b257ce61`, base `claude/generators/parent` at `d66b5fa`.
Measured at `6d1dd24`; the newer head only renames a test file. The reviewer shares a model with the author. Owner acceptance is open.
All shapes are invented.

**Verdict: not passed yet**, at `33433f5` (G188-1 and G188-2) and at `00e1e70` (G188-4).
**At `853d1b2`: PASS** once CI is green.

**Findings**

- **G188-1, medium: fenders that stand higher than the hood lift it without a word.** The side view then shows the fender. With fenders 15, 30 and 60 mm
  higher the heights are 17, 32 and 62 mm too high. The stated error is 5.7 mm, and the concerns are the same as without the fenders. The front view shows
  the true height of the rear edge, but only the ranges of the two views are compared.
- **G188-2, medium: a hood that curves more away from the measured line.** The crown is taken to be the same along the whole panel. With 10 mm at the rear
  edge and 50 mm at the front the heights are 22 mm off (6 stated), with 20 and 80 mm they are 35 mm off (7.5 stated). A third of the points is beyond
  twice the stated error, and nothing names it. A crown that gets smaller toward the front is covered by the stated error.
- **G188-3, low: the sides of a tapered hood come out short.** Where the hood is widest at its rear corners, 9 of 72 side ends are 10 to 16 mm short, and 6
  of them are not named. If the mark stops before the corner, it is worse.

**What held**

- 72 runs with 60 random hoods, tapered, bowed, and drawn up to 7 % and 20 mm off in the top view: heights within 4.4 mm, none beyond twice the stated
  error. Outlines within 11.4 mm, except one with an end that was not measured, which is named.
- With only one end known the other stays where the top view has it, and is named. An outline within another, with ends on one of them only, is named.
- The 311 older depth tests give 95 results, and all are the same as at the base. All 322 depth tests pass.

**Not covered**

- Stations together with ends, and side views that look down, beyond the test of the author. Real art.

## Retest at `00e1e708afcb341aea6c1ba511fe3659962d12b4`

**Not passed yet** (G188-4). G188-1 as reported, G188-2 and G188-3 are closed: a line across the panel now says where it lies, and its height counts there.

- **G188-4, medium: a third line across the panel is dropped without a word.** Only the first and the last line are used and compared. With a fender that
  rises only between the two edges, as over a wheel, the middle of the hood is 18 to 38 mm too high, with 7 to 9 mm stated, and nothing names it. That is
  so in all 6 such cases of 24. A marked line across the middle is measured to 1 to 2 mm and would show it, but the result stays the same.
  With the two edges alone the pictures cannot show such a fender, and nothing says that the height between them rests on the side view.
- Held: 24 random tapered and bowed hoods with a crown of 5 to 80 mm at each end and fenders up to 60 mm higher. With both edges marked all others are
  within 12 mm, and each fender that is higher at an edge by 14 mm or more is named as a conflict.
- Held: lines over a part of the width are named. A rear view line of the same edge changes nothing in 14 cases. All 330 depth tests pass.

## Retest at `853d1b29a31ca9244264bc753753b952a394ff8b`

**PASS** once CI is green. G188-4 is closed: all lines across the panel count, and heights far from any of them are named.

- 22 new random hoods, each with one, two and three lines across, a third of them with a fender that rises only between the edges, by up to 58 mm: in all
  66 runs every height that is more than 10 mm off comes with a concern (`side_view_only` or `conflict`).
- With the line in the middle such a fender lifts the hood by at most 22 mm instead of 54 mm, and that is named as a conflict.
- All 331 depth tests pass.
- A limit: a stretch without a line that is just under 60 % of the length is not named.
