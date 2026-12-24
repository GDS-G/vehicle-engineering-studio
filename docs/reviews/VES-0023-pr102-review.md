# Review of PR 102: heights from pictures

Task VES-0023, independent Claude review. PR 102 (VES-0037), first head tested `0b91e528a1b0f2253f468fbb33dc00c5325f2726`, base
`claude/generators/parent`. The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: changes needed.** P102-1 (medium). The review goes on at the next head, because the lead found an error on real art.

## What holds

- All pictures here come from a drawing program of the reviewer, not from the test code of the pull request.
- 40 random layouts of boxes, some stacked, in three sets of views: over 1,700 heights, none wrong.
- Marks up to 4 pixels off on visible edges: 172 of 173 heights found, 1.6 mm off at most.
- Marks up to 20 pixels off: 1 of 119 settled heights lay on a neighbouring edge, 29.5 mm off. The ADR names this limit.
- Every height says how it was found, and what is not settled is listed as open. 38 depth tests pass.

## P102-1, medium: parts in rows get wrong heights with confidence 1.0

60 layouts with boxes in a grid of 4 by 3, with equal ranges along X in a column. With top, front and left view, 13 of 300 inside heights are
wrong, by up to 105 mm; with a rear view 14 of 359. All have confidence 1.0.

A box that is hidden in both views gets the left edge of one neighbour and the front edge of another, if those are equally high. In
`resolve` the branch for two directions does not look at `owners`, and the confidence assumes parts at random places. Vehicles have many
aligned and mirrored parts.

Trial: leaving a pair open when both edges also fit other lines removed all 27 wrong heights, and also about 40% of the right ones in these
grids.

## Retest at `2879a83a28f6f7402de46dc29b2a440fa7665d1d`

**Verdict: changes needed.** P102-1 is still open, P102-2 (medium) and P102-3 (low) are new. All pictures were drawn by the reviewer and
saved as JPEG.

- The lead's case, a dark part beside white or off-white paper, is fixed: 72 of 72 right, 1.3 mm off at most.
- With a rim nearly as bright as the paper the edge lies 3 to 7 mm further in, about the width of the 6 mm rim. The author names this limit.
- Curves: 100 of 120 right, 20 left open, none wrong.
- 30 new random layouts for the automatic search: no wrong height. 57 depth tests pass.

**P102-2, medium.** `pick` with `upper` or `lower` answers even when only one edge is listed. Two edges 20 mm apart, the lower one with 0 to 4
grey levels of contrast, `pick: lower`: 48 of 48 give the upper edge, 20 mm off, as `snapped`, with no other edge listed. The same happened
in 2 of 24 pictures with 8 or 30 levels.

**P102-3, low.** A clear mark settles its open twin wrongly if the two sides really differ by 10 to 14 mm and the open side also has an edge at
the twin's height: 14 of 36. The result says `chosen_by: mirror` and lists the other edge, but `mirror_difference_mm` is then near 0 without
being an independent check.

## Retest at `b013d88a0bdb07c1d31249e3e7effa95cef94acc`

**Verdict: PASS when CI is green.** P102-1 and P102-2 are closed. Two low limits stay.

- **P102-1:** the same 60 layouts in rows give 255 inside heights with three views and 309 with four, none wrong (measured at `654840b`,
  the search is unchanged since). A height is now left open unless one of its two edges can belong to no other line.
- **P102-2:** `pick` with one listed edge stays open, 48 of 48.
- Paper, off-white paper, soft shadow and rims: 180 of 180 lower edges right. Curves: none wrong in 72.
- **P102-3, low:** twins that really differ by 10 to 14 mm can still be settled wrongly. The result says so, and the runbook asks to check it.
- **P102-4, low, new:** a slanted line that runs from one edge to the next can count as an edge. With `pick` that gave 2 wrong heights in 24
  pictures, 10 mm off.
