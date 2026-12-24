# Review of PR 204: the first steps stay open, and an unfinished sample car cannot be built

Task VES-0023, independent Claude review. PR 204, head `86c80f07573aae480accabbcc3c07416a164b943`, base `claude/desktop/parent` at `6b12fab`.
The reviewer shares a model with the author. Owner acceptance is open. The car is invented.

**Verdict: PASS** once CI is green, with one low finding. D200-1 to D200-3 are closed.

**Findings**

- **D204-1, low: a project with a side outline but no sizes says "Next: build the vehicle".** The next step is the sizes. This also happens to a sample car whose
  last command failed. Found by reading; the check of the vehicle confirms that such a project cannot be built.

**What held**

- D200-1: after a failed command and a new focus, the steps, the message and the button stay.
- D200-2: the sizes are sent last. With all seven outlines and no sizes the check answers "The project has no vehicle specification yet".
- D200-3: sizes alone lead to the side view.
- 80 browser tests pass, 1 is skipped; 68 unit tests pass; the type check is clean.

**Not covered**

- Windows was left to CI.
## Second head `04861544c25e0e29fce0d7938aca0b1dc451928c`

**PASS** once CI is green. G191-1 is closed: the window and the generator use the same limits for a half opening. 31 browser tests and 68 unit tests pass.
It has to reach main together with PR 189. D204-1 is still open.
