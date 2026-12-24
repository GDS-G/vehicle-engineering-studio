# Review of PR 78: check points along edges

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. The pull request was not edited.

Reviewed: VES-0022 at `0123bbd1d943cd8a8c7b3444d4c2574a5946af44`, then `6735d4a631c4089e138e72b5e7c346920307decd`.

**Verdict at the first head: changes needed. At the second head: pass.**

## K78-1, medium: right cuts are refused (closed)

A check point beside an edge was moved along the middle direction of the two faces. When a tool's face runs exactly through that
edge, the point lies on the tool's face, where inside and outside have no answer.

- A 100 mm cube cut corner to corner, and a 45 degree gusset cut, were refused with `boolean_mismatch`. Main accepts both.
- With other seeds: a hexagon prism halved through its corners, a slot along a tube's seam, a flat along a shaft's seam.
- 2 of 2,117 random cases with shared edges or faces were refused, a rounded block and a cone. Their volumes were right.

## Retest at `6735d4a631c4089e138e72b5e7c346920307decd`

Each point now also moves a little sideways at random. The cube, the gusset, 38 hand cases with 9 seeds each and 1,463 random cases
are all accepted, among them the two refused before. The checks take about 9% longer on these small cuts.
