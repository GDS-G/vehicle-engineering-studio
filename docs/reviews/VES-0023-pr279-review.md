# Review of PR 279: time limits in the schema, and edges measured only in part

Task VES-0023, independent Claude review. PR 279, head `9a502e45c6a52ecf62c04d926dd228f70d42015c`, base `claude/generators/parent` (`a109b60`).
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass.**

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| D268-1 | low | closed, older | Rule S4 can now be replaced for one part |
| D279-1 | low | open, new here | ADR-012 names a limit of S7 (K268-1) that PR 273 removes. The text is out of date once both are merged |

## What held

- S4 for the hood alone: 2 mm is met, 1 mm is not. A rule that leaves the hood out gives `not_checked`, never `met`.
- Merged with PR 273 the new limit of 99 percent is silent on two whole built hatchbacks.
- On a door with a groove through its skin it says that only 918 of 1507 mm were measured.
- 126 job and build rule tests passed in that merge; ruff and the contract snapshot are clean.

## Not covered

Windows by hand.
