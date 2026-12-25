# Review of PR 268: rules for flush seams, joints and sheet thickness

Task VES-0023, independent Claude review. PR 268, head `6e073b933135aceb135ea6676674f7d22c6aa382`, base `claude/generators/parent` (`f00e5b1`).
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass, once Foundation is green on Linux and Windows.**

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| D268-1 | low | open | A rule that replaces S4 for one part is refused: "S4 looks at several parts together", but it looks at one at a time, reproduced |
| K268-1 | medium | open, in the CAD kernel | S7 says "not met" for a flush edge when a crease runs along the seam within about 10 mm, reproduced |

K268-1: with a 20 degree crease 5 mm inside the edge of an invented flush pair, 4.37 mm and 39 degrees are read; 0 and 0 are true. On the
built hatchback S7 reports 3.16 mm and 52 degrees at the front doors, where rays show a flush skin within 0.01 mm. `read_line` carries a
parabola across the crease. Until this is cured, a "not met" of S7 can be wrong. No wrong "met" was found.

## What held

- 333 tests at `cd996f8`; the 53 affected by the last commit again at `6e073b9`. Ruff and the contract snapshot. An older data folder opens.
- S4 was right on 13 of 14 invented sheets. A 2 x 2 mm bar is not called too thick, which does not matter for a vehicle.
- Two doors in one opening with built-in faults: S1, S2 and S7 found each fault or left it open.
- The whole built hatchback was checked; the 17 mm that S4 reports at the body is there.

## Not covered

Windows by hand, real pictures, and joints on a built vehicle: the build states none yet.
