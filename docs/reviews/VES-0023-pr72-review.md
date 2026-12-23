# Review of PR 72: outlines of a project and their smooth line

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. PR 72 was not edited.

Reviewed: VES-0026 at `ff3a91a0d7441869124138b29c758c0878b865c3`, compared with `5fa81b3`.

**Verdict: changes needed.** O72-1 holds the merge. The curve itself is right.

- `curve` agrees with a second version, written from its rule, on 20,000 random lines. The largest gap is 1e-10 mm.
- The blueprint accepts and refuses the same 40,000 random outlines as before (8,576 accepted).
- 500 points are checked in at most 0.14 s.
- The frame of reference is the one in ADR-002, midway between the axles.
- 63 generator tests with the CAD builds and 54 outline and blueprint tests pass.

## O72-1, medium: ordinary plan silhouettes are refused

The slopes at the open ends make the smooth line bulge past the first and last point. The plan rule then says that the line turns
back, although the points do not. Test shape: `|x/2300|^p + |y/900|^p = 1`, p from 2 to 5, with 9 to 60 points. 19 of 30 lines are
refused, always in the first and last piece. The step forward is 0.01 to 16 mm, and under 1 mm in 10 of them. The line `PLAN` of the
author's own tests is refused as a plan silhouette without corners.

## O72-2, low: the smooth line may cross the centre plane

Only the points are tested against the left half. The plan panel (2000,700) (2150,10) (2160,0) (1500,0) (900,600) is accepted and
reaches y = -85 mm.

## O72-3, low: the drawing may show another view

A side outline traced on a top or front drawing is accepted.
