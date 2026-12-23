# Review of PR 53 and PR 66 together: faster CAD checks and the K53-1 fix

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. Neither pull request was edited.

Reviewed: VES-0022 at `fcf61ce52c28c7a2b1012d936ec2ce29452b4e36`, compared with main `06d630f`.

**Verdict: pass, no open findings.** K53-1 (high) from [the review of PR 53](VES-0023-pr53-review.md) is closed.

## Boxes that are still used to skip faces

Only rays decide now whether a point is inside. Boxes only skip far faces. They were compared with dense surface points for about
13 minutes of random turned shapes: whole, part and trimmed rings, trimmed cylinders, cones, balls, prisms, lofts, sweeps and
rounded boxes. About 80 solids were also written to STEP and read back, turned into splines, stretched, scaled, mirrored, hollowed
out or given loose tolerances. No box was too small. Revolved and offset faces have no proven bound and get an endless box.

## Rays alone, compared with main

| Thin ring contacts, 54 each | PR 53 and 66 | main |
| --- | --- | --- |
| Wrong union refused | 53 | 54 |
| Wrong cut that also cuts elsewhere refused | 50 | 47 |

The one union is chance: over 432 tries with 12 sets of sample points the new check catches 410 and main 408. Both can miss a
contact about 0.07 mm deep on a 30 mm block. The complete recipe that PR 53 accepted is refused.

- Of 245 cuts with one tool dropped or partly applied, 243 are refused. Main misses the same two (4.3 and 0.06 mm3) and two more.
- 180 faults planted in lofts are all refused. 182 right loft results are all accepted.
- About 320 joins, cuts and overlaps of round shapes: no wrong result is accepted. A few right ones are still refused.
- The four invented vehicle bodies keep their volume and build in 59 to 87 s.
- 201 CAD tests and all eight GitHub checks pass.

Note: 68 random cuts of small parts took 76 s against 44 s in main.
