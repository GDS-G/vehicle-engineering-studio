# Review of PR 305: a build that lost a part says so first

Task VES-0023, independent Claude review. PR 305, head `655d53dfe4b1383450cd2cb2cf7874b428371e2b`, base `claude/desktop/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass.** The pull request is merged. No finding in the change.

## Found beside it

| ID | Weight | State | What |
| --- | --- | --- | --- |
| R305-1 | medium | closed by PR 306, reproduced | An owner's own rule against shared volume, for one kind of part, always reads met. Older than this change. |

**R305-1.** Such a rule looks only at pairs among its own parts. For the frame alone it says met with "0 of 0 pairs were looked at", while frame
and body overlap. The public rule S5 beside it is not met, so the fault is told. It belongs to VES-0038.

## What held

- With the body lost, no rule that needs it stands under **Met**, whether the check of the rules noticed the loss or not.
- Read and tried: a rule list that cannot be read, another version of a rule, an unknown role, an accepted deviation, joints between parts.
- Rules for one part whose result depends on another: seam width, smooth edge and flush seam of a lid whose plate is missing are not checked.
- 23 browser tests of the build and its rules, and the unit tests, pass on Linux.

## Not covered

- Windows, and the stored case of the trial.
