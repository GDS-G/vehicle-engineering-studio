# Development coordination: record work as it happens

ChatGPT/Codex, Claude and local builders follow this procedure. Logs are written after every meaningful
completed or halted action, before the next action. Record starts and results of long operations.
Record source edits, environment changes, branch switches, design decisions, builds/tests, failures,
pushes, reviews and merges immediately. Never postpone records to session end, day end or month end.

`YYYY-MM` folders and `DevLog_YYYY_MM_NNNN` parts partition storage and capacity only.
The active log is a continuously updated work history, with Monday-based weeks and dated task
sections, newest checkpoints first. Contributor names are entry metadata in the same task history.
Do not create competing ChatGPT-only and Claude-only logs for a shared task.

## Shared records

- [Live status and claims](https://docs.google.com/document/d/1YjSy60aFNs8r-zTcb84ORXoNkUYKxmAJ_kuB820xUbM/edit): current work, editing claims, milestone gates, branches and next actions.
- [Active development log](https://docs.google.com/document/d/1ijW1q-Aem_y93p4rUjbQBDxuasdUtDMEt53NnKT00ek/edit): timestamped work evidence, including failures and halts, under Tooling.
- [VES log directory](https://drive.google.com/drive/folders/11fTxp8A6_decwD0Oz6q966fGxfBdDNBW): project-specific month/numbered parts. Part0000 indexes exact names, links, dates and scope; later parts link back.
- `docs/development/register.json`: versioned snapshot of all M00–M12 gates and task/branch ownership. It identifies capture time and live records. It is not a source lock or live notification.
- GitHub issues coordinate task lifecycle; PRs/Git identify source, review and integration. Reconcile a discrepancy with the live board before editing; never silently choose the more convenient status.
- `docs/development/checkpoints/`: immutable curated source-side receipts. `handoffs/<task-id>/` holds immutable transfers; WORK_STATE/HANDOFF point to current records.

The former Common World December log retains VES-0001's complete early history at its stable URL.
New VES entries go here. Continuing task IDs link back; do not move/delete or rewrite old evidence.

## Start or resume

1. Fetch Git; read AGENTS, live P17/P17.1, the live board, Read first, relevant task history,
   issue/PR and handoff. Resolve actual full SHA, branch and dirty state. Compare recorded and actual
   heads; reconcile advances, pending visibility or another writer before mutations.
2. Record the task, contributor, role/reviewer, requirements/revisions, baseline/dependencies,
   allowed/protected paths, interfaces, checks, rollback and exact next action.
3. Acquire the task's scoped claim by a fresh native board read and a requiredRevisionId update
   of only the owned claim/status section, then native readback. On conflict reread/reconcile.
   This guarded agreement is not a filesystem lock. Do not claim another session has read it.
4. Use an isolated task worktree and output root. Branch from your parent branch after bringing it
   up to date with main; see "Branch levels". One writer owns shared contracts and indexes.

## Live Drive access for every AI session

Local inference can operate without a cloud model. Production requires a live, authorized
Google Drive connection directly or through a connected host. Confirm live Docs and Sheets
reads and the scoped write and readback test for this operator in Access. Follow guides 03
and 04 in the [build index route](../../codex.md). Attribute the actual model and writer.
Never share credentials. Keep the registered Git contributor identity and authorization.

For each result or halt use the same checkpoint ID across the live task record, board and
log. For a vehicle, update the order-specific Build Steps, Side Tasks, applicable Art Review
and Vehicle Orders timestamp. Preserve TEMPLATE and formulas. Read the calculated return
point and compare it with the actual child, evidence and next test. For software, verify
Work, dependencies and branch as applicable. Confirm the live board and log by native
readback. The host must return that confirmation to the model before any further operation.

## Each action/checkpoint

Write a small request JSON in ignored Build/ containing task_id, contributor (`codex` or `claude`),
local_date (America/Chicago), status, stage, summary, design_refs, tests, risks and next_action.
Tests use result `not_run`, `pass`, `fail` or `blocked`, actual exit_code or null, and command/evidence.
Run from the claimed branch:

```powershell
uv run --locked python tools/coordination.py checkpoint --input Build/checkpoint-request.json
uv run --locked python tools/coordination.py check
uv run --locked python tools/coordination.py status
```

The helper captures actual full source SHA, branch, dirty state, changed paths, UTC timestamp,
explicit Chicago local date/Monday context, and an append-only UUID receipt. It rejects protected
or unowned path changes, committed or not, since the branch left its base, and any commit that
edits, renames or deletes an existing receipt. The base is the fetched `base_branch` in the
register, otherwise `base_sha`; use `--base` to name another. A task's own receipts are always
allowed. An integration task lists the tasks it combines under `integrates`. The guard reads the
register from the branch under test, so review any change to `register.json` itself; `check --base` prints
scope changes to tasks the base already registered. It writes `drive_sync: pending`; it does not upload, notify either model or assert a
live readback. Append the same curated result to the active live log immediately, guarded-update
your board/task/branch/milestone state, read it back, then move on. A later checkpoint may cite
the supplied verified revision; it does not mutate an older receipt. Publish authorized source
checkpoints promptly so other environments can fetch them.

Include actual functions/files/interfaces, compatibility/migrations, environment/tool versions,
tests and failures, source versus artifact/deployment identities, active jobs and next owner/action.
Unknown values remain null with reason. A halt records cause, preserved state, risks and exact
recovery step. Preserve rejected candidates and unfavorable results. No raw chat/tool dumps, private
reasoning, credentials or private vehicle/world data in Drive or source records.

If a live read, write or verification fails, pause AI production. Preserve safe job state,
the checkpoint ID, prior and intended values, evidence and already completed writes locally.
For source work retain a task-owned dated `docs/design/pending-devlog-...md` and checkpoint.
Mark pending. On reconnect verify ownership, inputs and revision, then compare each keyed
record. Reconcile stale changes with the owner. Replay only missing writes and read back
the whole checkpoint before proceeding. A proposed edit, local file or exported sheet
cannot count as a saved checkpoint. A receiver must verify the live records independently.

## Branch and milestone status

### Branch levels

There are two levels below main, by owner instruction of 23 December 2026:

| Level | Name | Created from | Merges into |
| --- | --- | --- | --- |
| Parent, one per chat | `<contributor>/<system>/parent` | `main` | `main` |
| Child, one per subtask | `<contributor>/<system>/<task-id>-<name>` | its parent | its parent |

- Never create a branch from a child. If a subtask needs another subtask's work, merge that child into
  the parent first, then create the next child from the parent.
- Open a new child only for a different piece of work. Bugs, failed tests, review findings and CI
  repairs of a subtask stay in the same child.
- Work from another chat arrives through main: its parent merges into main, then you merge main into
  your parent, and your parent into any open child.
- A child merges into its parent when CI and the independent review pass. The lead merges parents into
  main, under the owner's approval. Use merge commits. Do not reuse a merged child.
- Every child is one row in the live tracker and one task in `register.json`, with its parent as
  `base_branch`. The lead adds both; ask for a task ID before creating the branch. A parent is a task that
  lists its children under `integrates`, and its PR into main needs a checkpoint of its own.
- One exception: the lead edits the shared documents and the register directly on `claude/tooling/parent`.
  Lead work on tools or tests uses a child like any other subtask.
- When several reviewed parents are ready, the lead merges them into `claude/tooling/integration` (VES-0041) and
  brings them into main with one CI run. That branch has no edits of its own, only merges and its
  checkpoint; a failure goes back to the parent that caused it. A parent goes in only at a head whose
  pull requests all passed review and CI, and the pull request lists these heads. After a late change
  CI has to finish on the last head; a green run of an earlier head does not count.
  Two exceptions to "no edits". First: when two parents each change the contracts, only their combination shows it.
  Then the lead regenerates the files with `python tools/check_contracts.py --write` and, in `apps/desktop`,
  `npm run types`, in a commit of its own. The reviewer repeats both and compares.
  Second: when a change in one parent makes a test in another parent expect an outdated result, and the
  corrected test waits in a pull request that isn't ready, the lead may take that one commit with
  `git cherry-pick -x`. It touches tests only, comes from the owner of the test, is unchanged, and the pull request
  names it. The change that made the expectation outdated has passed review itself, and the commit changes
  nothing but that expectation. The reviewer compares it with the source and confirms that the test still
  catches the fault.
- Task branches made before this rule keep their names and history.

### Records

Branches use `<contributor>/<system>/<task>` from the registered vocabulary. Branch records state
base, prerequisite, actual published head, dirty/candidate state, PR target/status, CI evidence,
current writer/reviewer and next action. No Claude branch/session is presumed to exist.
Incoming contributors use their own dated branch or their existing branch for that task, preserving
the outgoing branch and commit. Reconcile/release claims explicitly; old age never grants takeover.

Milestones separately record not_started/partial/ready_for_review/accepted, existing evidence,
remaining gates, next owner, dependencies and acceptance/integration/deployment. No invented
percentages. A passing subtest or source commit never accepts the entire milestone. Owner approval,
independent review, source integration and deployment remain separate facts.

## Enforcement and limits

`coordination.py check` validates records, branch vocabulary, dates, declared claim overlap and gate
evidence. CI compares the PR base and requires a new branch-attributed checkpoint; changing or
deleting old receipts fails. These checks verify structure/presence, not that every action was logged,
that a human approved a gate, or that a real second client can read the records. Review verifies that.
No background watcher, monthly automation or automatic cross-provider awareness is installed.
Both systems must read/sync at kickoff and record work immediately at each action boundary.

On a contributor handoff keep the same task ID and add its outgoing branch/contributor/full source
and immutable handoff reference to `branch_history` before setting the incoming branch/contributor.
Historical checkpoints retain their original attribution and remain valid. Reconcile the live claim
and use the incoming contributor's own branch; changing a JSON binding does not grant write access.
