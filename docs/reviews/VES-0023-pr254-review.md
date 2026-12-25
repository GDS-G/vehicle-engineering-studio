# Review of PR 254: a browser test waits until Windows lets go of a file

Task VES-0023, independent Claude review. PR 254, head `2595ef708cdd9abd72b2077686414ba5c123ac79`,
base `16dd3500fac470b56ab5a8256d1d03f76eb80f62` (`claude/desktop/parent`).

The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: PASS** once CI is green. No finding.

The change is one line in `apps/desktop/e2e/kept-drawings.spec.ts` and a receipt. The test deletes a folder of drawings, which
Windows refuses while the window still reads one. Node repeats the deletion only when it is recursive, which it is here. If the
folder cannot be deleted in the end, the test still fails, so it hides no fault of the app.

This was read, not run: the refusal happens by chance and only on Windows. The Windows job of CI has to show it.
