# Review of PR 170: a second try for wrong cuts

Task VES-0023, independent Claude review. PR 170, head `ca939e064602ac869cdc13224d2764ba692ccfc1`, base `claude/cad/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: PASS** once CI is green. No findings.

**Can the second try let a wrong result through?**

- The reviewer forced the second try on 64 cases with gaps, walls and steps of 0.002 to 0.05 mm. Accepted results are off by no more than the stated
  0.01 mm: a wall, gap or step of up to that size disappears, and two bodies with such a gap become one.
- Results that are really wrong are refused, such as a pocket or a bore that was not cut at all.

**Where the first try really fails**

- Four invented cars from drawings tilted by 3.5, 4.5, -4 and 5 degrees, planned without the smoothing of PR 164. In all four the cut of the openings
  needs the second try. Each gives one valid body, and all of 8,000 random points around the tools are on the right side.
- Tilted rings that a bar grazes: three of eight are now cut. Two take away what the formula says, and one is 7 to 9 % off at a contact 0.048 mm deep.
  The others are refused as before.
- `report.json` lists the step. 297 CAD tests pass here.

**Not covered:** real vehicle parts, and rounds on edges that a second try made.
