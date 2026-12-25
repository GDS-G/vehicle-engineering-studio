# Review of PR 277: a worker reserves no memory for each core

Task VES-0023, independent Claude review. PR 277, head `e7857fd89b620b81163be44870db539526dd05aa`, base `main` (`f00e5b1`).
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass, once CI is green on Linux and Windows.** No new finding. K275-1 (high) is closed.

## What held

- Every worker with a memory limit gets the four settings, over any spelling from outside. Without a limit nothing changes.
- With 24 simulated cores the CAD worker of a body reserves 1.05 GiB after a minute, and 2.58 GiB without the change.
- A whole hatchback with 24 simulated cores, PR 275 and 277 merged: all parts are built and measured, 661 s.
- The 10 process tests pass on Linux.

## Not covered

Windows by hand, a real computer with many cores, and the speed of Blender with one OpenMP thread, which the author measured.
