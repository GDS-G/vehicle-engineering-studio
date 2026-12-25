# Review of PR 276: a project opened again waits for its last save

Task VES-0023, independent Claude review. PR 276, head `b8a56d684d7e1b363a3e21413a4cdb3daf706013`, base `claude/desktop/parent`.
The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: pass, once CI is green on Linux and Windows.**

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| D276-1 | low | open, new here | During the wait the panel shows an empty view with "Load drawing": up to 20 s for a save, 5 minutes behind an upload |

## What held

- The changed test fails 4 of 4 times without the fix and passes with it.
- With a save held for 6 s, the drawing comes back at its new place. Another project is not held up meanwhile.
- 103 browser tests passed and 1 was skipped; 75 unit tests, type check and build, on Linux.

## Not covered

Windows by hand.
