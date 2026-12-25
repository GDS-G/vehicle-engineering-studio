# Review of PR 252: the seventh combined run

Task VES-0023, independent Claude review. PR 252, head `6cf0cd5edcfe54f9dd0cd3e986835ade490c2a16`, base `main` at `3f3eb8a`.

The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: PASS** once CI is green. No new finding in the run. One older finding is open in it: N251-3.

## Findings

**N251-3, medium, also in main, reproduced.** The bounding box of the CAD library can be too small on a free surface with very
narrow pieces. It is in 6 of 63 invented bumps, all of degree 2 with pieces 2.2 or 3.3 mm wide; in one the box ends at 2.5 mm
and the surface reaches 14.02 mm. Rule S5 skips pairs whose boxes do not meet, so it says "met" where the exact surface shares
32 mm3. `_box` in `src/ves/generators/measure.py` has the same gap. The author of PR 251 fixes it for S5 there. Where the CAD
kernel skips something because of a box, it uses `_outer_box`, which is proven from the poles.

## What held

- **The merges.** Each merge commit of the run is what Git makes of its two sides. The reviewed heads of PR 239, 241, 242,
  244, 245, 247, 248 and 249 are in it.
- **Older reports.** With `main` a whole invented car was built and checked against the rules twice. This head opened that data
  folder: the 26 rules of both reports read over REST and MCP, with the same answers. So do the old build, its concerns, the
  list of jobs, the rules and the accepted deviations.
- **PR 245 with PR 244 and 247.** The same car was built and checked with this head. The short answer of `get_job` has 7,598
  characters instead of 23,969. It keeps each check that did not pass and all concerns, and counts 66 passed checks and
  34 assumptions. With `whole=true` it is the answer of REST.
- **Tests.** 140 tests of the rule check, the rule store, the MCP server and the concerns pass. Ruff and the contract check
  are clean.

## Not covered

The desktop app by hand, Blender, real drawings and real vehicles. The car had only a frame and a body, so 23 of the 26 rules
say "not checked" and 3 say "met". No finding was open to accept as a deviation in it.
