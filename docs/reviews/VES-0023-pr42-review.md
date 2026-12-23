# VES-0023 review: PR 42, gap and overlap between two CAD parts

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. PR 42 was not edited. All shapes are invented.

Reviewed: VES-0022 at `8b5fbaa4132cfe7ac54c1f3aee47bbf6c38c71f4`, base `22b14790068030a8421c2e80f20024732872a9b9`.

**Verdict: pass, with one low finding.**

## Random pairs

The reviewer searched each reported gap again, from up to 15 places chosen by sampling both skins and then sliding on the exact faces.

| Shapes, 8 to 40 mm | Pairs | Refused | Gaps searched again | Gap too large |
| --- | --- | --- | --- | --- |
| Smooth lofts, any position | 158 | 3 | 93 | 0 |
| A loft in a slightly larger copy of itself | 51 | 13 | 9 | 0 |
| Balls in shells, equal rings, rods and cones, 0.0005 to 3 mm apart | 250 | 0 | 250 | 0 |

The closest points were on their parts in every accepted result. Ten of the 13 nested refusals are `boolean_mismatch`, a limit that the runbook names.
The shared volume of the crossing lofts was not measured in a second way.

## Other checks

- Right: a cube in the closed hollow of a box, a hollow box in another, two cubes with one or both inside, a needle through a plate, an overlap of 0.0005 mm, and
  the limit between touching and apart.
- The invented sedan and pickup give 12.000 and 10.917 mm between frame and body, as in their generator reports.
- Build behaviour is unchanged: 190 CAD tests pass. All eight GitHub checks pass.

## K42-1, low: large round shapes nested with an even gap are very slow

A ball in a hollow ball, with a 3 mm gap all round:

| Ball radius | Time | Memory |
| --- | --- | --- |
| 40 mm | 7 s | 0.6 GB |
| 100 mm | 30 s | 1.1 GB |
| 150 mm | 71 s | 1.3 GB |
| 300 mm | 271 s | 2.3 GB |

The default limit is 120 s, so such a run stops with a timeout. It never gives a wrong number. Almost every triangle is within the allowed slack of the best
gap, so all of them are compared. A coarser mesh for large parts may help. Until then the runbook could name the limit.
