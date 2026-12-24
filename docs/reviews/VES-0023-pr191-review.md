# Review of PR 191: halves of openings, and the stuck delete question

Task VES-0023, independent Claude review. PR 191, head `b862af80285a958cfb06d4348912d51e31e7b660`, base `claude/desktop/parent` at `2559c2d`.
The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: PASS** once CI is green, with two low findings. G187-1 is closed.

**Findings**

- **G191-1, low: the new hint will be wrong once PR 189 is merged.** It names a point up to 10 mm past the middle, and PR 189 makes a build join exactly those
  halves. Further than 10 mm a build still goes wrong (G189-1), and there the window says nothing.
- **G191-2, low:** a small whole opening from -9 to 9 mm gets the same hint, with the advice to set its Y to 0.

**What held**

- 68 unit tests and the 33 browser tests of outlines and kept files pass on a fresh build.
