# Review of PR 97: the project folder into main

Task VES-0023, independent Claude review. PR 97 (VES-0015), head `abfe9e5a41d5b3f1708721453c2aa27469538559`, base main `c68dbf2`.
The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: pass, once CI is green.** CI was still running at the review.

- Every changed file is identical to head `75935d3` of PR 93, which passed, except one new checkpoint of VES-0015.
- The branch holds the current main and merges without a conflict.
- `test_data_folder.py`, `test_backup.py` and `test_outlines.py` on this head: 69 pass, 1 is for Windows only.
- Still open: F93-2 (low). `.env.example` names `Build/projects`.
- PR 96, the desktop runbook, belongs in main after this one.
