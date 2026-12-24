# Review of PR 189: steps and flanges round the door openings

Task VES-0023, independent Claude review. PR 189, head `9a311133ae3f173770b1011a6375aab9e9ac50e0`, base `claude/generators/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: not passed at `9a31113`** because of G189-2. **At `5363f1f`: PASS** once CI is green. The first head, `067115f`, also had pressed slots in the pillar; they were taken out before this verdict.

**Findings**

- **G189-2, medium: the new flange check fails a sound body.** Both doors of the fixture drawn with a point every 60 mm and 2 mm noise: the build says "fail".
  One ray at (771, 873, 850), below the foot of the windshield, meets metal at 20.0 and 46.9 mm. The step is cut to its full 20 mm, but the wall is thicker
  there, 8 mm inside the line up to 79 mm. The limit expects a wall of 30 mm everywhere. The message names only the thinnest value, not the cause.
- **G189-1, medium, older than this PR: a half window drawn more than 10 mm past the middle comes out far too narrow.** Ends at -12 mm: 572 mm wide in place
  of 1120; the same half drawn on the right: 24 mm. The only trace is an assumption in the table (`evened`, 548 mm); no concern names it. Up to 10 mm this PR
  repairs it. In turn an off-centre opening from -8 to 200 mm now becomes 400 mm wide, also without a word.

**What held**

- G175-7 is closed: of 40 door pairs 23 still overlap, by 13 to 59 mm, and each has a concern with a value at most 0.2 mm off.
- G175-8: a line is compared with the line as drawn. The author's tests of round corners were read here; their run was not finished.
- Built with both doors on one line, by separate rays: flange 7.3 to 13.8 mm thick, step 17.6 to 20.2 mm deep, nothing left in the hole, no volume shared
  with a door. A rear door that reaches over the arch is built and passes too.
- 60 roughly traced cars and 60 door pairs plan without a stop (at `067115f`, same door code).

**Not covered**

- The right side was not measured by rays. The full generator tests were still running at this verdict.

## Retest at `5363f1f3544a91643b160c3744b455e25850d110`

- G189-2 is closed. The depth of the flange behind the skin now says whether the step was cut. The rough doors are built and pass: 7.9 and 8.8 mm thick, 16.9 and
  20.5 mm deep. The rear door over the arch passes too. On separate test blocks an uncut wall reads 0 mm deep and a missing flange reads nothing.
- G189-1 is closed: each of 14 half windows with ends 6 to 100 mm past the middle, on both sides of the car, has its concern. The shape is not changed.
- G175-7 and G175-8 are closed with this PR.
- **G189-3, low, new:** for a right half that ends 12 mm past the middle only 24 mm are cut, but the concern says that the mean of both sides is cut.
- The reviewer's full generator tests were not finished at this verdict and had no failure so far. The Foundation jobs of CI run them as well.
