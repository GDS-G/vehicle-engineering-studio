# Review of PR 188: outlines in the top view, such as a hood

Task VES-0023, independent Claude review. PR 188, head `33433f59d0d2aa6438db4ab5d156cc04b257ce61`, base `claude/generators/parent` at `d66b5fa`.
Measured at `6d1dd24`; the newer head only renames a test file. The reviewer shares a model with the author. Owner acceptance is open.
All shapes are invented.

**Verdict: not passed yet** (G188-1 and G188-2).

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
