# Review of PR 281: contract files handed on, no folders in the test lists, and ADR-013

Task VES-0023, independent Claude review. PR 281, head `2ab47d21e91c3ac2de3f1eca159182aeb0163023`, base `main` (`bd1e5ff`).
The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: pass, once CI is green on Linux and Windows.** T274-1 (low) is closed.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| D281-1 | medium | closed, was new here | The way back in ADR-013 promised what the app cannot do: a revision for each build, deleting its files |

The trial of the shape guide now runs on a restored copy of the data. Its installer needs an identifier of its own, or it replaces the real app.

## What held

- The step was run by itself: with `tests/cad` or `tests/cad/` in a list, parts 1, 2 and 4 end with an error. Without a folder nothing changes.
- A listed file that is not there yet is still allowed. That is on purpose, since some come with later pull requests.
- Each contract file has one active owner. `coordination.py check` passes.

## Not covered

The step on Windows by hand.
