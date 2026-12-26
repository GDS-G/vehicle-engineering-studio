# Review of PR 298: the middle of a gap and how tight a bend is

Task VES-0023, independent Claude review. PR 298, head `3065c44bd60dc75faedd4f48e4fd03397be4c807`, base `e91f0a8` of `claude/cad/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass.** No finding.

## What held

- No existing value or kind changed: 371 random edge pairs, and the front door and hood outlines of a built hatchback at depths 0.4 and 5 mm.
- `middle_mm` is None exactly where `gap_mm` is, and lies `depth_mm` below the line. In 5,134 places looked at it never lies inside metal.
- `turn_within_300_degrees`: 190 random lines of 4 to 16 straight pieces, read at steps of 5, 10 and 20 mm. All agree within 0.6 degrees with
  the sum of the kinks, with 300 mm read as 280 to 320 mm. None is more than the whole turn.
- 183 fit tests passed with main and the parent of the generators merged.
- 785 tests of the generators and the build rules passed on that merge, whole cars included.

## Not covered

- Where the edge of a sinking skin lies deeper than `depth_mm`, `middle_mm` is halfway to that edge, not between two walls. The author says so.
- No rule uses the new values yet.
