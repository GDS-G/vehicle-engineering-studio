# Review of PR 290: no hollow in the outer skin (S10)

Task VES-0023, independent Claude review. PR 290, first head `2be9bd1`, reviewed head `a43cebf0cfc248de085cfd742ddc25c7bbc95953`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes and data are invented.

**Verdict: pass.** Merged with green CI. The first head needed changes.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| H290-1 | medium | closed | On the first head deep, narrow folds read "met", because what lay deep behind its own walls was dropped without a word. |

## What held

- V, round and U folds, 15 to 250 mm wide and 4 to 70 mm deep, level and tilted by 35 degrees: none reads "met".
- Closed folds with a narrow strip lying in them: 29 of 30 are "not met" or "not checked". The last one is less than 3 mm deep beside the
  strip, so its "met" is right.
- A built sedan with 7 parts: all other rules give the same findings as before. S10 reports 22 hollows, up to 31 mm deep, at the front of
  the doors and the cowl. That is work for the generator.
- 279 tests of the build rules, ruff and the contract check passed.

## Not covered

- A fold narrower than the 10 mm between two places can be missed. The result says so.
