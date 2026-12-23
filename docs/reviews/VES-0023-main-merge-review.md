# VES-0023 review: branch rules and the merge to main

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author.

Reviewed: commit `9b628bb`, the last commit of PR 13, and `main` at `01b2b860532fb98d4440e3f3be523c6b6a395963`.

**Verdict: pass, with one follow-up to fix before the first parent merges to main (B13-1).**

## Findings

| ID | Severity | Finding | Suggested fix |
| --- | --- | --- | --- |
| B13-1 | Medium | A chat's parent branch cannot pass the coordination check into `main`. The check needs a checkpoint made by the parent task, as the new rules also say. The tool refuses one because VES-0015 to VES-0019 have no active claim. The chat cannot set the claim itself, because `register.json` is outside its scope | Set `active_claim` to true, with a claim ID, for the five parent tasks, and bring that through `main` into the parents. I tried this in a separate clone: the checkpoint was accepted and the check passed. Their path lists are empty, so the claims do not overlap |
| B13-2 | Low | VES-0011 still has an active claim and `in_progress` after its merge. While it does, VES-0014 cannot take a claim, because their paths overlap. `WORK_STATE.json` still points to VES-0011. The parent records give base `b45dbcc`, but the parents were created from `01b2b86` | Close VES-0011 and update the pointers in the next lead commit |
| B13-3 | Low | `docs/roadmap.md` lists "Private repo" under M00. The repository is public | Correct the text, or ask the owner if it should be private |
| B13-4 | Low | The rules say that subtask work happens in children. VES-0014, the lead's parent, holds its own paths and lists no children | Say that the lead edits shared records directly on its parent, or give that work a child |

## What was checked

- **Merged content:** source, tests, contracts, workers and lock files on `main` equal the reviewed `c98de9c`. The
  desktop app equals the reviewed `caeaeb5`. The review reports equal `e36aee7`.
- **Branch rules:** they match the owner's message of 23 December, 04:18 UTC: two levels, no child of a child,
  and fixes stay in the same child.
- **A child into its parent:** the check passes with a new checkpoint from the child.
- **Scope changes:** the commit adds nine setup files to the paths of VES-0001 and removes the protected paths of
  VES-0011. Both let the check pass for the first merge to `main`. The checkpoint mentions only the first. The
  VES-0001 setup files have not changed since `e97f3e1`, so nothing slipped through.
- **Next tasks:** VES-0014 and VES-0020 to VES-0022 can all be claimed together once VES-0011, VES-0012 and
  VES-0013 are closed. VES-0022 cannot start before VES-0012 closes, as its record says.
- **CI:** all jobs passed on `9b628bb`, and the Foundation jobs passed on `main`, on Linux and Windows.
