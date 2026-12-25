# Review of PR 89: distances along a seam

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. The pull request was not edited.

Reviewed: VES-0022 at `0adeece030b164d8ccdaf4b44d91e3bb8ce90734`, compared with `dca6e16`.

**Verdict: changes needed.** K89-1 holds the merge.

- `reach_mm` was never too small: 63 choices of faces on 16 shapes, 3,000 places on each single face, 500 on each face of a group,
  and places on the edges. The real distance was 52 to 91% of it.
- Shafts in holes, tilted plates, a ball over a table and a plate that sticks out, turned at random, agree with the formulas.
- On all 84 faces of a generated body no measured point lies outside the box of its face.
- Overlapping parts are never within the limit. 65 fit and job tests pass.

## K89-1, medium: with many holes a large gap is within the limit

A plate of 1,400 by 650 mm with 40 holes of radius 15 lies on a block with a recess of radius 200 and depth 3 mm, far from the holes. With
a limit of 0.05 mm the result is `largest_mm` 0, `reach_mm` 810 and `within_limit` true. The first mesh already has more nodes than
`SEAM_POINTS`, so it is never refined, and all points sit at the rims. With 30 holes the recess is found.

## K89-2, low: a wrong reason for wavy faces

A sheet with waves gets "could not be meshed". The mesh is there, but has more than 4,000 triangles. No limit is confirmed, so it is safe.

## K89-3, low: no upper bound on the points

56 hole walls gave 6,720 points instead of about 1,000. 884 points against a generated body took 22 s.

## K22-F1, low to medium: a crumpled corner after a fillet passes all checks

Reported by the author about merged code, not reproduced here yet. Where a fading crease runs into the rim of a door, a corner patch of
1.4 mm2 has radii from 0.007 to 3.0 mm instead of 2, at most 0.13 mm away from the shape without the crease. The rounds along the edges
are right. A check follows in its own pull request.

## Retest at `8631b53`

**Pass.** K89-1, K89-2 and K89-3 are closed.

- K89-1: the plate over the recess gives 3.0 mm and `within_limit` false with 0, 6, 12, 18, 24, 30 and 40 holes. The reach is 32 to 34 mm.
- K89-2: the wavy sheet is measured. Largest distance 4.07 mm, reach 15.8 mm.
- K89-3: 56 hole walls give 1,000 points instead of 6,720.
- `reach_mm` was computed anew, so it was tested again on 16 shapes, face by face and together: 63 cases, never too small. The real
  value was at most 79% of the stated one.
- Dents of radius 5 to 45 mm, cut into the measured part: found 8 of 8 times. A hole of radius 5 or 10 mm in the other part was found
  only 1 or 2 of 8 times. That is within the stated reach, and the runbook says so.
- The slowest case was a frame face against a body: 26 s, as the runbook says.
- CI of this head is green on Linux and Windows.
