# Review of PR 311: missing parts named, wheel arches stated

Task VES-0023, independent Claude review. PR 311, head `00e2a4358546e76bc74e0fbe77f60a735f119d51`, base `ecd2e2ea` of
`claude/generators/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass** once CI is green. No finding. The checks below ran on 5860a27; the head since adds one kind of place to a test. T299-1 and G299-1 are closed by it.

## What held

- **A car that lost its body.** A real build folder of a hatchback without its body went through the rule check. S1 names all five seams that
  nobody could look at, S4 and S5 say `not_checked` for the body and the tailgate, and S6 is `not_met` for both. No rule passes for them.
- **Long reasons.** A kernel message of 3000 letters is cut to 2000, and the contract accepts it.
- **The depth beside a contradicting section.** `hollow_along` equals a separate measure that tries every pair of ends, on 16 blueprints:
  hatchback, two sedans and a van, with the hood section moved, and without sections.
- **The arches.** Four on each of four cars, with the centre and radius of the cut, mirrored left and right.
- **Numbers at a limit.** 59.96 against 60 and 1861.04 against 1861 are written so that the side of the limit shows. A value less than
  0.0005 from its limit still reads as the limit.
- With the body planned, the check before the build says on all 16 that the kernel decides only in the build.

## Not covered

- The changed test files were not run to their end here. That rests on CI.
- No whole car was built on this head. The change touches no recipe.
