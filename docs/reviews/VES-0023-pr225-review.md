# Review of PR 225: pressed sheets, islands in a recess, flat dents and slope

Task VES-0023, independent Claude review. PR 225, head `eb345ff8402f1ccb3bc37d3d8d37803345fc72b0`, base `6213ec8`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict at `eb345ff` and at `94e0a25`: PASS** once CI is green, with one low finding. K218-1 is closed. See the retest below.

**Findings**, reproduced

- **K225-1, low: the check of a sheet misses its worst place.** It measures 400 random places and the middle of ribs and rings, but not the
  borders of panels. Of 36 random sheets, 2 were 0.345 and 0.365 mm off the stated height at a sharp panel corner, over the limit of 0.3 mm;
  the report said 0.058 and 0.082. The thickness stayed within 10%. Remedy: measure along the border of each panel too.
- Small: a dent with a flat bottom of more than 100 mm is listed twice.

**What held**

- The new sum along the border: a curved sheet has 94,229.8 mm3, by formula 94,231.7. A turned placement changes nothing.
- Islands: the volumes agree with the formula to 0.001 mm3, upright and with leaning walls. Islands that cross, lie inside each other or come
  too close to a border are refused with the reason.
- Seven flat hollows 0.10 to 0.52 mm deep and up to 295 mm long read to within 0.02 mm. At 310 mm nothing is listed, as the runbook says.
- The slope across a seam: -4, 0 and 3 degrees come back exactly.
- All 344 CAD tests pass on Linux. The contract files match.

**Not covered**

- Windows. A sheet as large as a real floor.

## CI at `eb345ff`

Both Foundation jobs are red, each through one test: `test_a_straight_edge_on_a_curved_skin_has_no_dent` accepts only "not_checked", while "met" is right.
1,847 tests pass on Ubuntu and 1,838 on Windows; the steps after the tests did not run. With the corrected test it passes here on Linux.
The change is not merged red. It waits until the corrected test is in main, and the verdict stays "PASS once CI is green".

## Retest at `94e0a258904a3dabda6ae9a39deba05aa6e86a42`

The merge of main brings the corrected test. It is an automatic merge, and nothing else of the change differs. The 22 tests of `test_build_lines` and the
contract check pass here. **PASS** once CI is green. K225-1 stays open; the author brings the fix with a later pull request.
