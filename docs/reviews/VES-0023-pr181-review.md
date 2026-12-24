# Review of PR 181: panel lines, picture size and tilt in the window

Task VES-0023, independent Claude review. PR 181, head `37f2d8010a0caa49192642daca5db9706f03a23c`, base `claude/desktop/parent` at `67e145a`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: PASS** once CI is green.

**Findings**

None that needs a change. The panel and the runbook say that a build does not use panel lines yet. PR 175 makes parts from them, but only from its own
blueprint file. The sentence has to change when builds from a project use the lines; the lead decided so.

**What held**

- What another tool saved stays: 3,000 random openings and panel lines with and without part, picture size, tilt, accuracy and corners. Unchanged ones come back
  exactly the same. With one point moved only the points and the accuracy differ, as intended. A tilt of 0 stays 0 and is not taken as unknown.
- The schema version that the window sends is the one the server asks for, in all 3,000 (709 with 1.3, 2,291 with 1.6).
- 6,000 random panel lines, open and closed, in all four planes: the server accepted every line that the window allows. In 2 cases the window is stricter.
- 67 unit tests and the type check pass.
- All 70 browser tests pass on a fresh build, and 1 is skipped.

**Not covered:** the native window, and a person using it.
