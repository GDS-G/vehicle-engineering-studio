# Review of PR 274: the tests in four parts

Task VES-0023, independent Claude review. PR 274, head `6813548c83d7b7584b9c90b42af072c94ea2ff35`, base `main` (`f00e5b1`).
The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: pass, once its own two Foundation checks are green.** No test is lost with the list as it is.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| T274-1 | low | open, not in use today | A folder in the list is lost without a sound. With `tests/cad`, 389 tests are gone and all is green, reproduced |

## What held

- The shell text of the step, run with `--collect-only`: 235 + 14 + 368 + 1612 = 2229 of 2229 tests, none twice.
- A named file that was renamed runs in part 4. A list without any existing file fails.
- Only success of both groups is green; failure, cancelled, skipped and empty are not. The job always runs, and `needs` covers both systems.
- The two names that `main` requires are the same, and every step of the old job is still there.

## Not covered

A run that is really cancelled on GitHub.
