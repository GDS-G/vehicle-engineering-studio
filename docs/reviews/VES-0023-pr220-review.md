# Review of PR 220: fourth combined run into main

Task VES-0023, independent Claude review. PR 220, head `9f38e470f6ae207e90e366b9e6c7a80924a289ad`, base `7f49a7d`.
The reviewer shares a model with the author. Owner acceptance is open. All cars, drawings and rules are invented.

**Verdict: PASS** once CI is green. No finding. W215-1 is closed.

**What held**

- All six merges are automatic: repeating each gives the same tree.
- Writing the contract file and the types again gives exactly the committed files. The type check and the window's unit tests run.
- 788 tests pass without generators, CAD and depth, 52 are skipped.
- The job service builds the sample car with a front door (452 s) and checks it against the rules (37 s).
- W215-1, by reading: no job is skipped by a condition any more, and a text edit after a merge cancels no run.

**Not covered**

- Windows and the generator, CAD and depth tests, which CI runs.
