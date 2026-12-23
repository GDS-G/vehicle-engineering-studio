# VES-0023 review: PR 37, job window in the desktop studio

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. PR 37 was not edited.

Reviewed: VES-0032 part one at `359d63cedffbfbf920e9ff3f2e65dd42cde727e6`, base `42b095fc4641154b19d60e2fb1f762da79868d13`. An early look was at `e147a6b`.

**Verdict: pass, no open findings.**

- **D37-1, low, fixed:** closing the form after a lost answer allowed a second job for the same recipe. The form now keeps the unanswered request. Closing it,
  changing tabs and coming back still gave one job.
- **D37-2, low, fixed:** the window said that a part was not placed although it was. It now says that the part may have been placed and how to check.
- A retry after the time limit sends exactly the same recipe text, with an unusual number format kept, even after another file was chosen in between.
- 23 browser tests, 23 unit tests, the build and the coordination check pass on Linux. All GitHub checks pass.

**Not tested here:** the real Blender export through the window, which the author reports as working in a local merge, and macOS.
