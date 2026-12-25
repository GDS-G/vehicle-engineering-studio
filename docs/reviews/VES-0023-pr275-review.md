# Review of PR 275: the parts are measured in up to four processes

Task VES-0023, independent Claude review. PR 275, head `dc3ff8563d0039c13608ffcc85580f1b382ebcd8`, base `claude/generators/parent` (`ca78225`).
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass, once CI is green on Linux and Windows.** Two earlier heads, `ebcc8e5` and `8ddc778`, crashed on computers with many cores.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| M275-1 | high | closed, was new here | Linux, 12 or more cores: the measuring crashed. Memory is reserved per core, and each process has 2 GiB, reproduced |
| K275-1 | high | closed by PR 277, older | `cad/worker.py` had the same fault with 4 GiB: a body with 24 cores crashed after 5 s, reproduced |

The cores were simulated with a preload library; this computer has 4. OpenBLAS reserves about 80 MB per core, and glibc about 64 MB for each
thread of the CAD kernel. One thread for the maths libraries was enough for 16 cores; 20 and more also need `MALLOC_ARENA_MAX=2`.

## What held

- A whole hatchback: every reading is in one share only, all values equal to one process, 577 s down to 201 s on a busy machine.
- The same with 24 simulated cores at `dc3ff85`: 135 s, all values equal.
- Time limit, killed parent and unreadable part: the step ends, the text is right and no process stays.

## Not covered

Windows by hand, where the 5 GiB of the build job count for all its processes together. A real computer with many cores.
