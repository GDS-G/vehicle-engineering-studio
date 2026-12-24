# Review of PR 121 and PR 122: core and desktop parents into main

Task VES-0023, independent Claude review. The reviewer shares a model with the authors. Owner acceptance is open.

**PR 121: PASS, merged. PR 122: the merge is right, but CI is not green at this head.** Every merge equals the automatic one, and the last commit of each adds only a checkpoint.

| PR | Head | Content |
|---|---|---|
| 121 | `73ed4933fcc9b56e26efb75f4e8b56d86e0e5bd8` | PR 107, 111 and 115, each with its own review |
| 122 | `c1ff36d3123ade3523bf24c2c38be39040f191dd` | PR 110 and 116, each with its own review |

CI of PR 122 failed at this head: two browser tests did not fit the merged service, one of them because of a real fault in the start value of the
time limit. The fix is in PR 120, and PR 122 gets a new head.

## Retest of PR 122 at `4322ae3`, and PR 125 at `e3f7a41`

**Both PASS when CI is green.** PR 122 `4322ae3d8f9722741142d698cba523eb475ed28a` adds only PR 120 and one checkpoint.
PR 125 `e3f7a410ab18a2e9ad1034302048fa7dbd0f0bd7` (CAD parent into main) adds only PR 119 and one checkpoint.
All merges in both equal the automatic merge, and the two merge with each other without a conflict.
