# Review of PR 200: first steps and a sample car on the start page

Task VES-0023, independent Claude review. PR 200, head `780c02dc6af1625c22d752a4790dfb3775360cfb`, base `claude/desktop/parent` at `601ae44`.
The reviewer shares a model with the author. Owner acceptance is open. The car is invented.

**Verdict: PASS** once CI is green, with three low findings.

**Findings**

- **D200-1, low: the steps close by themselves and take the error with them.** The first list is empty, a command fails, then the window gets the focus again: the
  list now has a project, and message and button are hidden.
- **D200-2, low: an unfinished sample car looks finished.** After the page was left, the button makes a second car. The first one, with 5 of 7 outlines, counts as
  ready to build, but has no windshield and no rear window.
- **D200-3, low: a project with sizes only says "Next: build the vehicle".** It cannot be built yet, because the side outline is missing.

**What held**

- A lost answer makes neither a second project nor a second outline while the page stays open.
- The sample car builds on Linux: frame and body pass, no check fails, one concern (width of the floor tunnel).
- 78 browser tests pass, 1 is skipped; 68 unit tests pass.

**Not covered**

- The build of the sample car on Windows.
