# Review of PR 204: the first steps stay open, and an unfinished sample car cannot be built

Task VES-0023, independent Claude review. PR 204, head `86c80f07573aae480accabbcc3c07416a164b943`, base `claude/desktop/parent` at `6b12fab`.
The reviewer shares a model with the author. Owner acceptance is open. The car is invented.

**Verdict: PASS** once CI is green, with one low finding. D200-1 to D200-3 are closed.
The head to use is `1038663`, see the last section.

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

## Third and fourth head `5e34622` and `1038663a60bc6623d957f95dc6b74241d6ca6cf9`

**At `1038663`: PASS** once CI is green. D203-1, D204-1, D204-2 and D204-3 are closed.

- D203-1: the finished vehicle appears by itself, once, only in an empty view, also with failed checks and with another tab open.
- D204-2, low, found at `5e34622`: a failed build looked as if nothing had happened. The view now names it with its reason.
- D204-3, low, found at `5e34622`: a build without a 3D model offered "Show the vehicle". It no longer does.
- D204-4, low, open: while the view shows a drawing or parts, only the Build tab tells how a build ended. The author named it.
- At `5e34622` 81 browser tests pass and 1 is skipped. At `1038663` the 15 tests of the build and the first steps pass.

Not covered: the packaged program at this head. The author reports a real build in it on Linux at `5e34622`.
