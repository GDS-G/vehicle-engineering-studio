# Review of PR 99: checking each round after a fillet

Task VES-0023, independent Claude review. PR 99 (VES-0022), first head `b72f56b6ffb561cdd15cb360cfefdf6e7461fa98`, base
`claude/cad/parent`. The reviewer shares a model with the author. Owner acceptance is open.

**Verdict at the first head: changes needed.** The latest verdict is at the end.

- **K99-1, medium.** The kernel continues a round along smooth edges, but only the chosen edges were checked. In the author's block with a
  crumpled patch, the bad edge was split into two smooth halves. Choosing the half away from the patch was accepted with the patch there.
- **K99-2, low to medium.** For some edges the kernel names no face, so nothing was measured. At a slanted hole, rounds built with 0.63
  and 0.77 mm passed as 0.7 mm.
- **K99-3, low.** Steep slanted holes are refused although the round is nearly right: 197 of 2,661 rounds. Against exact ball centres they
  are off by 2.2 to 5.1% of the radius at most, 0.05 to 0.13 mm in the cases listed.

## Retest at `0943961cc035d645dd8af6067df81c5b2308b11d`

**Verdict: PASS when CI is green.** It was still running. K99-1 and K99-2 are closed, K99-3 is stated in cad.md.

- The rounded rectangle and the slanted hole accept the right radius and refuse one that is 10% off either way.
- 1,451 rounds on random parts were accepted and 9 refused, all at slanted holes.
- Of the radii built 10% off, about 3% still pass. The ones looked at are obtuse edges, where the shape is off by less than 5% of the radius.
- The ball test accepts any pair of faces in the run. No wrong round was found that passes because of this. That comparison is a sample,
  because the run stopped before its final count.
- The author's CAD tests were not repeated here.
