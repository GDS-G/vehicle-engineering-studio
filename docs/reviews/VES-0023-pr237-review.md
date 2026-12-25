# Review of PR 237: sharp panel corners, gaps at corners on a leaning skin, narrow strips

Task VES-0023, independent Claude review. PR 237, head `35f8ef19527e7283b8cd889a8e4f6c28f7ef8dd9`, base `2af790c`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: PASS** once CI is green, with one low finding. K225-1 and F233-1 are closed.

**Findings**, reproduced

- **K237-1, low: a steep spike in a gap no longer has a value.** Walls that stand more than about 45 degrees across the line are not counted now. A
  spike of the body 4 mm wide that reaches 2 mm into a gap of 3 mm gave 0.63 mm and "not met" before. Now S1 says "not checked", because no part lies
  beside the edge there. It is not taken for good, but the narrow place is not named either. A spike 16 mm wide is still "not met".
- Known limit, unchanged: a spike 2 mm wide or less can stand between two measured places and is then not seen.

**What held**

- 45 random sheets, measured with an own program: the report never says less than was found. 11 sheets are more than 0.3 mm off, at most 0.53 mm, and
  the report says so. The thickness stays between 0.93 and 1.03 times the stated one.
- The false gap of 16.37 mm on a ball of 1.5 m radius is gone. The gap there reads 3.00 mm. At 4 of 535 places at the corners the edge has no wall, so
  S1 is "not checked" for that panel instead of "not met".
- True dents and wrong gaps on nine other panels are found as before.
- All 347 CAD tests pass on Linux.

**Not covered**

- Windows, except by CI. A sheet as large as a real floor.
