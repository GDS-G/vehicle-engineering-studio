# Review of PR 92: claim for depth from pictures

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. The pull request was not edited.

Reviewed: VES-0014 at `f367e4e184167fbc1416f0255c9dadb712db62b3`, compared with `94f7fcf`.

**Verdict: changes needed.** R92-1 is a small change in the register.

- No path has two open claims among the 15 open ones, and no claim protects its own paths.
- The paths of VES-0037 fit its scope. ADR number 010 is free. 38 coordination and document tests pass.

## R92-1, medium: the parents cannot integrate the new tasks

VES-0025 does not list VES-0037 in `integrates`. With a file in `src/ves/depth/` on `claude/generators/parent`, `coordination.py check`
answers "Changes outside the declared task scope". VES-0015 does not list VES-0036 either. That came in with PR 88, and the review of
PR 88 missed it.

## R92-2, low: two dependencies are missing

The next step of VES-0037 needs VES-0027 and VES-0028. Only VES-0025 is named.

## Retest at `9d48eb5`

**Pass.** R92-1 and R92-2 are closed. Foundation on Windows was still running at this retest and must be green before the merge.

- With a file of VES-0037 on `claude/generators/parent`, and one of VES-0036 on `claude/core/parent`, `check` no longer refuses the scope.
  It asks only for the checkpoint, which the trial did not have.
- VES-0037 now depends on VES-0025, VES-0027 and VES-0028.
