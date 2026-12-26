# Review of PR 319: which program checked the rules

Task VES-0023, independent Claude review. PR 319, head `5c359e8c21587cca857d249316d3004efa0f59c7`, base `claude/core/parent`.
The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: pass** once CI is green.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| J319-1 | medium | closed at 5c359e8 | The digest left out the code that measures the seams, so two different programs counted as the same. |
| J319-2 | medium | closed at 5c359e8 | "Only 3900 of 4000 mm" was read as 3900 unread. Less that was read could look "better", and more could not be compared. |
| C314-6 | low | closed | More unread places than before never read as better. |

**J319-1.** With an older `fit_kernel.py` in place, the first head gave the same digest. Now it covers `buildrules`, `cad` and `generators`, and
the versions of the geometry packages are recorded beside it. What is not known is not the same.

## What held

- 20 pairs of reasons in the words of the rule check: more that is unread never reads as better. Words that are not known give `not_comparable`.
- Counts of older reports are made again without proposed rules. `complete` is false without a specification.
- 107 tests of the three files concerned pass on Linux.

## Not covered

- The whole suite and Windows were left to CI.
- The amount is read from the words of a reason. A field for it would be cleaner, and is a change of the contract.
