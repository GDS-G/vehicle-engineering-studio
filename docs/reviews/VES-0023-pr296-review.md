# Review of PR 296: a slanted rim is no thin sheet (S4)

Task VES-0023, independent Claude review. PR 296, first head `2688b6d`, reviewed heads `ad6a472` and
`1343f1f0720ad4d77532f1733df036a717cba780`, base `770bb54`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes and data are invented.

**Verdict: pass, once CI is green.** The first head needed changes.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| T296-1 | medium | closed | On the first head a sharp nick across a sheet was taken for a slanted rim. It went from "not met" to "met". |

| V nick, 1 m long, in a sheet of 1 mm | Base | First head | Reviewed heads |
| --- | --- | --- | --- |
| 4 mm wide, 0.9 mm deep | 0.39 mm, not met | 0.90 mm, met | 0.14 mm, not met |
| 3 mm wide, 0.8 mm deep | 0.54 mm, not met | 0.91 mm, met | 0.25 mm, not met |
| 4 mm wide, 0.6 mm deep | 0.59 mm, not met | 0.91 mm, met | 0.44 mm, not met |
| 2 mm wide, 0.6 mm deep | 0.79 mm, not met | 0.94 mm, met | 0.49 mm, not met |

## What held

- Nicks turned by 10 to 71 degrees, 3 to 15 mm from a rim, seven side by side, and on a curved panel are all "not met".
- A nick 300 mm long inside the sheet, missed before, is found now.
- Good flat and curved sheets, a chamfered hole and a slanted rim stay "met".
- Six skin parts of a built hatchback: no status changed against the base. Both front doors read 0.84 mm now, 0.86 and 0.87 mm before.
- 28 thickness tests, ruff and the contract check passed on the last head.

## Not covered

- A nick with less than 4 mm of sheet between it and a rim can still be taken for the rim, as the author says.
