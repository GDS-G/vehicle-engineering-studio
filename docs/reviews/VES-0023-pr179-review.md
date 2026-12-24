# Review of PR 179: cut corners, and the mark chooses the edge

Task VES-0023, independent Claude review. PR 179, head `2599903def500516865325a010bf519a8e80bc6c`, base `6b97aa2`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict at the first head: not passed** because of G179-1. **At `f229a55`: PASS** once CI is green.

**Findings**

- **G179-1, medium: following an edge past a cut corner can drop most of the outline.** `followed` may meet the ring anywhere. When it goes over to a seal it can
  turn round, run back beside its own start and meet the far end of the ring. `round_corners` then skips all points in between. A window of 440 x 300 px with a
  corner radius of 106 px, corners cut with 2 points and a dark seal 6.7 px outside: 23 px off before this step, 146 px in the result. In 144 more outlines
  of this kind the far end was met 3 times, and 2 of them were ruined (110 and 141 px). All were named. Wanted: a meeting counts only near the gap.
- **G179-2, low: `at_mark` can still end on the other edge without a word.** With the mark on a faint edge and a black line 4.8 px beside it, 2 of 30 outlines
  lie about 6 px from the mark all round, and nothing says so. The merged version was silently wrong in 12 of 30.

**What held**

- All 303 depth tests pass.
- Corners cut with 2 points and no second edge: 18 of 20 were wrong without a word, now 20 of 20 are right. With a faint line beside the edge: 1 before, 13 now.
- 120 outlines with sharp corners and notches: none is worse.
- `at_mark` with the mark 0, 1 and 2 px off: right in 28, 28 and 18 of 30, before in none.
- Without `at_mark` and without a cut corner no result went from right to wrong.
- 600 cases with a seal beside the edge: 231 right (merged version 228), 255 named (258), 1 silent as before, 113 without a result as before.

**Not covered:** real drawings.

## Retest at `f229a5587872a29ef7e84e88f3469c93b35703d8`

**PASS** once CI is green.

- G179-1 closed: the edge is only met near the gap and in the same direction. 500 random outlines of the kind that failed, with the 144 of the first test
  among them: none loses a side.
- G179-2 closed: with `at_mark`, a marked point more than 3 px from the outline is named. In 150 outlines nothing is silently wrong any more.
- All other comparisons were run again. No right result became wrong, and the 600 seal cases give the same numbers as at the first head.
- 311 depth tests pass.
