# Review of PR 318: the eleventh combined run into main

Task VES-0023, independent Claude review. PR 318, head `3ff81922bce7a56d25a56415a1292f20eb015da3`, tree `8ea7d61c`, base `4cd76a63` of
`main`. It holds PR 302, 303, 305 to 311, 313 and the register of 312.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass** once CI is green.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| E318-1 | low | open, stated as a limit in PR 311 | Neither the vehicle report nor `subject.json` says that a body needed the second try of the CAD kernel. |

## What held

- **Nothing was slipped in.** The merges of the five parents, and of PR 308, 309 and 311, have no edits by hand. All nine reviewed heads are in it.
- **The same cars.** An invented hatchback and a sedan, built whole on this head: all nine parts have the volume, number of faces and centre that they
  had with PR 310 alone.
- **PR 311 with PR 313.** On the hatchback S10 finds 14 places where it found 18. The four that went are the walls of the wheel arches. The other 14 are
  the same in place and depth. Each arch says how many places it left out.
- **A part that is not built.** The tailgate stands in `missing`, S6 is `not_met` for it, and S5 is `not_checked`. The sedan lacks no part and meets
  both.
- 116 browser tests pass, one is skipped. 78 unit tests of the window pass. Contracts, ruff and format pass.

## Not covered

- The whole Python suite was left to CI and the lead.
- No whole car with a rescued body was built: no blueprint here needs the second try with the current generator.
- The van was not built on this head. Windows was not tried by hand.
