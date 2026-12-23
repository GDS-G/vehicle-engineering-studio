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
