# VES-0005 addendum: PR 9 retest

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author, and **owner acceptance is
open**. PR 9 was not edited.

Reviewed: `claude/tooling/ves-0010-coordination-guard` at `2a86936844f0295fa3401e9f0b34dfa6d1fd05ca`,
against `7801ed4da3cf33d29662ca39c8459e258749211e`. Tests ran on Linux with Git 2.43.0.

**Verdict: pass.** R4-1 to R4-7 and R5-1 are fixed. Fix A9-1 before any task uses `integrates`. No task in
the register uses it yet.

## Original defects

| Finding | Result | Retest |
| --- | --- | --- |
| R4-1 | Fixed | Committed edits to `uv.lock` and `src/` are refused by `checkpoint` and `check --base` |
| R4-2 | Fixed | Moving `uv.lock` into a permitted folder is refused, committed or not |
| R4-3 | Fixed | Two checkpoints in a row succeed |
| R4-4 | Fixed | A rewritten receipt is refused, also after a later commit restores it |
| R4-5 | Fixed | A base with a newer receipt no longer causes a false failure |
| R4-6 | Fixed | A pull request branch named `main` is refused as unregistered |
| R4-7 | Fixed | `docs/reviews/[id].md` is accepted |
| R5-1 | Fixed | The README now selects a branch that contains `codex.md` and `tools/coordination.py` |

## New defects

**A9-1, medium. An integration branch is refused when the merged task has its own receipt.**
`scope_errors` in `tools/coordination.py`.
- Give VES-0005 `"integrates": ["VES-0009"]`. Commit a file and a checkpoint on the VES-0009 branch, where
  `check` passes. Merge it into the VES-0005 branch. Both `check --base` and `checkpoint` then report the
  VES-0009 receipt as outside the task scope.
- Every task branch must carry a receipt, so this affects every real use. The existing test merges no
  receipt. It fails safely: nothing unwanted is let through.
- Permitting `docs/development/checkpoints/` for the integrating task avoids it.
- Fix: accept receipts named for the task or for any task it integrates, and add that case to the test.

**A9-2, low. A receipt for one task can be added under another task's filename.** `scope_errors`, `validate`.
- On the VES-0005 branch, copy a VES-0010 receipt, change its ID and summary, and save it as
  `VES-0005-forged.json`. `check --base` passes. The history then contains a VES-0010 record that VES-0010
  did not write. The content check was already missing before PR 9.
- Fix: require each filename to match its `task_id` and `checkpoint_id`.

**A9-3, low. A path that starts with a space can pass as a permitted path.** `git`, `git_paths`.
- An added file at `" docs/reviews/x"` passes both commands, because `git()` strips the output first.
- Fix: do not strip NUL-separated output.

**A9-4, low. `"base_branch": null` causes a traceback.** `validate`.
- It raises `AttributeError` and exits non-zero, so it is not a bypass.
- Fix: report it as an invalid base branch.

## Questions from the lead

**Must the register limit be closed before merge? No.** I confirmed the limit: one commit widened VES-0005's
scope, cleared its protected paths, released VES-0010's claim and edited `uv.lock`, and `check --base` passed.
The register change is visible in the diff, and the workflow and tool can also be changed by the branch under
test, so review is needed either way. As a follow-up, have `check` compare the task's scope with the register
at the base and report any difference.

**Merge commits.** I found no bypass. The guard caught a receipt replaced through a side-branch merge, one
rewritten and restored on a side branch, and a newer base receipt dropped by an `ours` merge.

**CI base.** `HEAD^1` is right for the pull request merge commit. In a simulated merge with an advanced base,
a clean branch passed and a protected edit was refused. The PR 9 Linux log shows the expected merge commit
and a passing check. Linux and Windows both passed.

**`base_branch`.** It works when the branch has been fetched. Otherwise the tool uses `base_sha`.

## Suggestions
- `checkpoint --base HEAD` skips the check of committed changes. CI still catches them. Record the chosen
  base in the receipt.
- The workflow does not list the `edited` event, so changing a PR's target branch should not rerun the check.
  This follows from the workflow file and was not tested. It matters when this stack is retargeted.
- `integrates` adds permitted paths but not the integrated tasks' protected paths. State whether that is
  intended.

## Test runs
- All 95 tests, lint and format pass at the PR head.
- With the old tool, 17 of the 33 coordination tests fail. At least one of those fails only because the old
  function lacks the new argument.
- The new guard reports nothing on the published heads of VES-0002 to VES-0006.

## Not checked
- Windows by hand, other Git versions, and case-insensitive filesystems.
- History replaced by a force push, which a check of the resulting branch cannot see.
- Live retargeting on GitHub.
