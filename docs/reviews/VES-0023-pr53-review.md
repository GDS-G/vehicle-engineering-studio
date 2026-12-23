# Review of PR 53: faster cuts and gap search, larger boxes

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. PR 53 was not edited.

Reviewed: VES-0022 at `25d7892b08c175435e7074ee098d246cfc875b98`, compared with `50291d5`.

**Verdict: fail. One high finding.** A pass was first given at about 11:18 UTC and withdrawn at about 11:38 UTC. That review
tested cuts with a dropped tool, but not whether the new box really holds the part. The author found that right cuts could be refused.
This review then showed that wrong results can also be accepted.

## K53-1, high: the outer box is too small for turned rings, so wrong results pass

`_outer_box` is meant to surely hold a part. It was compared with dense surface points of random turned shapes.

| Shapes | Solids | Box too small | Worst |
| --- | --- | --- | --- |
| Round rings and part rings | 56 | 15 | 1.6 mm (2.8 mm for a single face) |
| Round rings trimmed by a cut | 36 | 3 | 0.22 mm (1.3 mm for a single face) |
| Balls, cones, tubes, lofts, sweeps, rounded boxes, oval and spline rings | 323 | 0 | |

The kernel's own Boolean skips shallow contacts in the strip that the box leaves out. The point check calls every point there
outside, for the inputs and the result alike, so it sees no difference. Results of one step, with a block in that strip:

| 54 trials each | PR 53 | Before PR 53 |
| --- | --- | --- |
| Union of ring and block | 54 accepted, as two overlapping bodies | 54 refused |
| Cut that only grazes | 54 refused | 54 refused |
| Cut that grazes and also cuts elsewhere | 54 accepted, graze left standing | 47 refused, 7 accepted |

A complete recipe with one ring and one cut is also accepted, with material left that the tool covers. The kernel before PR 53
refuses it. In a complete run the wrong union is still stopped by the body count, if the recipe expects one body.

On these rings `Shape.bounding_box` was right to about 0.01 mm.

## What holds

- 427 cuts with one tool silently dropped and 463 with one tool only partly applied were all refused.
- 263 of 264 faults planted in lofts were refused. The other was 0.04 mm3 on a 900 mm part.
- 50 gaps of large nested balls: none too large. K42-1 is closed. In two cases where the kernel missed a bump, VES refused.
- The four invented vehicle bodies keep their volume and build in 62 to 93 s.
- 195 CAD tests and all GitHub checks pass.

Notes: cuts of small simple parts became slower (104 s against 57 s for 101 random cuts). Overlaps of nearly equal smooth bodies
can still be refused although they are right (5 of 26).
