# Review of PR 82: project origin and bodies from traced outlines

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. The pull request was not edited.

Reviewed: VES-0026 at `422efcc0bbfb00327ba672d375c246f2ffcd4e32`, compared with `d1ba079`.

**Verdict: changes needed.** A new head is expected.

- **The change of origin is right.** Every number in the recipes of the invented pickup, wagon, sedan and van differs by 0 or by half the
  wheelbase, and each step with a place along the car has moved. One other change: the van's bulkhead has fewer points.
- The traced example builds with the result `pass`.
- 37 cars with changed outlines caused no crash in planning. Two were left out with a reason.
- The new sorting in `crossing` is right and removes the slow case.

## G82-1, medium: a car without windshield pillars passes

The pillar check looks at traced windows only. If the windshield is assumed, no check appears. Example: the invented traced sedan without
its `windshield` outline and with the front of `front-window` moved 400 mm forward. The complete build says `pass`, and no skin is
left beside the windshield from z = 1000 to 1250. The rear pillars of the unchanged example are not checked either, because its rear
window is assumed. They do exist.

## G82-2, low: a skin 30 mm too far out measures as right

The distance to an outline also counts the inner side of the 30 mm wall. With the plan points moved inward by 10, 20 and 30 mm, the
average is 9.40, 9.95 and 0.35 mm. The size checks see such a fault only at the widest or highest place.

## G82-3, low: a very thin wall counts as thick

A wall of 0.01 mm or less is reported as about 200 mm, because its two sides are joined into one hit.

## G82-4, medium: the corners miss the traced plan line

First seen by the lead. On the invented traced sedan the outer edge of the built body is up to 23 mm too wide and 18 mm too narrow at
the nose corner, and up to 23 mm too wide at the tail corner. These are the smaller differences along X or Y, so the shortest distance
is somewhat less. The report says at most 2.4 mm and `pass`. It leaves 26 of 98 places unmeasured.

## Not measured, but pass

This is fine for a section. A side or plan silhouette that has lost most of its places should make the result `incomplete`.

## Retest at `a3214c1196f3104e4f716041b740466f028c511a`

**Verdict: PASS.** G82-1 to G82-4 closed, CI green. Three new points, which do not block.

- A car without windshield pillars now fails with a pillar of 0 mm.
- The finished body was damaged on purpose and measured again. Reported: moved 12 mm sideways, forward or up; front or rear corner cut
  off; left side too wide; a plate on the roof. The hood outline failed in every run, also without damage, see G82-5.
- An independent silhouette of the invented car agrees at nose and tail: 5.8 mm at most.

**G82-5, medium.** `invented-traced-sedan.json` ends in `fail`: 13.2 mm too low at the edge of the hood section, at (1695, 806, 771).
Nothing is hidden: the earlier version measured only one of 12 places there. No test builds this file; the tests build the car with
doors. It needs a fix, or a test that states the failure.

**G82-6, low.** Beside doors, arches and glass the target is the narrower section or the lowered roof. The runbook says so, the check
line does not. At x 1406 the silhouette is 15 mm narrower than the plan line, while the report says 98 of 98 places, 5.5 mm at most.

**G82-7, low.** A bump of about 25 mm on the right side only is not reported. Outlines are compared on the left, and the mirror check
has 200 points. It matters only when a part is no longer built alike on both sides.

## Closed with PR 109 at `53e650f`

G82-5 (the repository's traced car passes, and a test builds it), G82-6 (the check line counts `places_beside_openings`) and G82-7 (a large
part on one side is found) are closed. What remains of G82-7 for small parts is G109-2.
