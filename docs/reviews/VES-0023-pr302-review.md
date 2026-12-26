# Review of PR 302: steadier desktop tests

Task VES-0023, independent Claude review. PR 302, head `00c51138fed3ee18694e001ebeb9f1b7b90da657`, base `claude/desktop/parent`.
The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: pass** once CI is green. No finding. Only tests change. This review is by reading; the reviewer ran nothing.

## What held

- The browser test of the unfinished sample car follows the project that its own page made. It still demands revision 5, no sizes and the
  steps after it. Before, it counted unfinished cars of all tests that run at the same time.
- The test of the real window uses the shared helpers for file dialogs and settings. They are the removed copy line for line, except for the
  folder of the script file.

## Not covered

- That the count was the cause of the one failure on Windows was found by reading, by the author and the reviewer. Nobody reproduced it.
