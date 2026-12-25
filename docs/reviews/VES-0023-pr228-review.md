# Review of PR 228: checking a build against the build rules

Task VES-0023, independent Claude review. PR 228, head `c26477f4cb38b5e8a975a8136f61545c4dec3c6c`, base `3c623e9`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict at `c26477f`: not passed yet** because of D228-1. **At `9094c5f`: PASS** once CI is green, see the retest below.

**Findings**, reproduced in the browser unless stated

- **D228-1, medium: a person can confirm a proposal that they never read.** The list of rules is loaded again when the window gets the focus, and
  the click that brings the window to the front also hits the button. The window showed "Door gaps are 4 mm."; it was changed outside to 9 mm;
  then came focus, press, 90 ms, release on "Confirm". The rule with 9 mm applied, without a warning, because the new version had arrived before the
  release. An AI may change its open proposals. Remedy: show a changed version as changed, and take no decision on it before it is acknowledged.
- **D228-2, low: a withdrawn acceptance still counts in the report.** The rule stays under "Not met, but accepted" until the next check.
- **D228-3, low: places have no status word.** Inside a rule that is not met, a place that was not checked and one that is met look alike.
- Small, read and not tried: when the places of a rule could not be read, they are not asked for again.

**What held**

- 96 browser tests pass and 1 is skipped, 71 unit tests pass, types are clean, on Linux.
- A lost answer makes no second rule and no second acceptance. A version that changed before the click without a new list is refused.
- A rule with an unchecked place is never listed as met. The place is offered only while the view shows that build, and the mark goes with it (read).

**Not covered**

- Windows, the installed app, and a real build that breaks a rule.

## Retest at `9094c5fe21fc7a30f1d254ebfd7333a44d4231df`

- **D228-1 is closed.** A rule that is new or has changed offers no decision before "I have read it", and the buttons rest for 0.7 s when the list moves.
  Press and release 5, 90, 400 and 900 ms after the focus, with a changed and a new proposal arriving and a second click right after, decided nothing.
- **D228-2 and D228-3 are closed**, by the author's tests and by reading. Places that could not be read can be asked for again.
- 97 browser tests pass and 1 is skipped, 71 unit tests pass, types are clean, on Linux.
- Not covered: Windows. The same guard on deviations that an AI proposes was only read.
