# Review of PR 306: nothing to look at is never a pass

Task VES-0023, independent Claude review. PR 306, head `a6d78bb8593377b261e0f28c15e1ef52a2e99fe0`, base `ecd2e2e` of
`claude/generators/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass** once CI is green. It closes R305-1.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| B306-1 | low | open, reproduced | An opening stated beside the skin, but inside the box around a part, still reads met in B6. |

**B306-1.** In a plate of 1000 x 1000 mm with a hole of 400 x 400 mm, an opening stated wholly inside the hole reads met, although no line down
ever hits a part. A trunk without its floor would read the same.

## What held

- 12 random sets of 2 to 6 overlapping boxes, with rules for random parts, in 1, 2, 3 and 5 shares: always exactly the overlaps that the full
  check finds with a named part.
- A whole hatchback with a body: no result of any rule differs from the code before. A rule for the frame alone looks at 6 of 6 pairs.
- 94 tests of the checks, the replaced rules and the hollows pass on Linux.

## Not covered

- Thin parts in S10 were only read.
