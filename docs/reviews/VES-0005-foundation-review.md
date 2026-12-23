# VES-0005 foundation review

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author of PR 6, so this is not
a cross-model review. **Owner acceptance is open for all four PRs.** No source was changed.

Reviewed as stacked on `a05899bfc9ad595d89ca63735c2bdc67e3ee92f5`. Linux, Python 3.12.3, locked CAD
environment.

| PR | Head | Verdict | Reason |
| --- | --- | --- | --- |
| 2 | `55ee303` | **Pass**, with follow-ups | State handling held under load and crashes. Some bad input returns 500 |
| 4 | `d43e917` | **Fail** | The protected-path guard is easy to bypass, including by accident |
| 5 | `e97f3e1` | **Pass**, with one doc fix | Routes and links work. The README start command selects the wrong branch |
| 6 | `a05899b` | **Fail** | It breaks 1.0 stores for the PR 5 build, and a valid edit can break inspection |

Severity: **high** blocks merge; **medium** should be fixed before dependants rely on it; **low** can be
scheduled. Line numbers are at `a05899b`. Each defect below was reproduced by running the code or, for
R5-1, by checking the named branch.

## PR 2: service, adapters, CAD smoke

### Confirmed defects

**R2-1, medium. Some invalid REST input returns 500 instead of 422.** `src/ves/api.py:71-101`.
Also present at `55ee303`.
- POST a command with `"base_revision": NaN`, or with the label `"\ud800"`: 500. The same surrogate as a
  project name also gives 500. Infinity in a material colour gives 500 at `a05899b`.
- `GET .../snapshot?revision=99999999999999999999`: 500, from SQLite `OverflowError`. The PR 6
  `/findings` route does the same.
- The operator runbook promises 422 for an invalid contract. No revision was written.
- Likely cause of the first group: the default 422 body echoes the bad value, which cannot be encoded.
- Fix: add a validation-error handler that omits `input`, and bound revisions to the SQLite range.

**R2-2, medium. Opening a new store from several processes can fail.** `src/ves/service.py:93`.
- Eight processes opened one new directory together, 25 times. `database is locked` was raised in 3 of 200
  opens at `55ee303` and 9 of 200 at `a05899b`, despite the 10 s timeout.
- Starting MCP and REST together on a new data root can hit this.
- Fix: retry the first switch to WAL, or guard store creation with a lock file.

**R2-3, low. Storage errors escape the error contract.** `src/ves/cli.py:117`, `src/ves/api.py:73`.
- The CLI prints a traceback for a corrupt database and for an oversized `--revision`.
- With another writer holding the lock, REST waits 10 s and returns 500.
- Fix: map `sqlite3.Error` and `OverflowError` to a `DomainError`, using a retryable 503 for a busy store.

**R2-4, low. Impossible dimensions are accepted when one overhang is unknown.**
`src/ves/contracts.py:65-71`.
- Length 4000, wheelbase 2600, front overhang 3000 and rear overhang null passes validation.
- Fix: reject when the known parts already reach or exceed the length.

### Suggestions
- MCP errors carry only the message, so a client cannot see the `stale_revision` or
  `idempotency_conflict` code. Include the code.
- `VehicleSpec.unknown_reasons` accepts reasons for known or nonexistent fields. PR 6 parts reject this.
- A truncated blob is detected, but storing the correct bytes again cannot repair it. Add a repair path.

### Checked and sound
- Eight simultaneous retries of one command gave one write and seven replays. Eight simultaneous creates
  with one key gave one project.
- Four processes made 160 competing commits. All 160 landed, with no gaps.
- A writer was killed 40 times across 705 commits. Revisions, receipts, store version and SQLite integrity
  agreed every time. This tests process death, not power loss.
- Missing, wrong and non-bearer credentials got 403 on every registered route tried. The 64 KiB body limit
  and the default docs paths behaved as described.
- Artifact identifiers rejected traversal, uppercase and trailing newline. Eight simultaneous writes of one
  blob succeeded and left no staging files.
- CAD smoke passed from clean clones of all four heads. Output outside `Build/` was refused.

## PR 4: coordination tool

### Confirmed defects

**R4-1, high. Protected-path checks see only uncommitted changes.** `tools/coordination.py:228-235`,
`263-286`.
- Edit `uv.lock` and `src/ves/service.py` on the VES-0005 branch, commit, then run `checkpoint`: it
  succeeds. Commit the checkpoint and run `check --base <base>`: it also passes.
- The runbook says the helper "rejects protected path changes". Committing first is normal use, so this can
  happen by accident. `check`, which CI runs, never compares changed paths with the task scope.
- Fix: in `checkpoint` and `check --base`, test every path changed since the merge base against the task's
  permitted and protected paths. Allow the task's own checkpoint files.

**R4-2, medium. A rename hides a protected deletion.** `tools/coordination.py:228`.
- `git mv uv.lock docs/reviews/uv.lock`, then `checkpoint`: it succeeds, because Git lists only the new path.
- Fix: pass `--no-renames` to the diff.

**R4-3, medium. Checkpoints block each other for narrowly scoped tasks.** `tools/coordination.py:229-235`.
- Run `checkpoint` twice without a commit. The second fails because the first receipt is outside the task's
  permitted paths. VES-0005 to VES-0009 all have such scopes.
- This conflicts with the rule to record every result immediately.
- Fix: always permit new receipts belonging to the same task.

**R4-4, medium. A published receipt can be rewritten within its own PR.** `tools/coordination.py:267-271`.
- Commit a checkpoint, change its summary in a later commit, then run `check --base <PR base>`: it passes.
  The file still counts as added relative to the base.
- The runbook says changing old receipts fails.
- Fix: also fail if any commit in `base..HEAD` modifies or deletes a receipt.

**R4-5, medium. The check gives a false failure when the base has moved on.** `tools/coordination.py:267`.
- Add a receipt to the base branch after a task branch starts, then run `check --base <new base tip>` on
  the task branch. It reports rewritten history, because it compares tips and not the merge base.
- Parallel tasks make this likely in local runs. GitHub's PR merge checkout should avoid it in CI; that was
  not run.
- Fix: diff from `git merge-base <base> HEAD`.

**R4-6, low. A PR branch named `main` skips the task checks.** `tools/coordination.py:59`, `277`.
- With `GITHUB_HEAD_REF=main`, a source change with no checkpoint passes. A fork can use that name.
- Fix: exempt `main` only when there is no PR base.

**R4-7, low. Valid filenames with brackets stop checkpoints.** `tools/coordination.py:44`.
- An untracked `docs/reviews/[id].md` gives "Invalid relative scope". This could affect the desktop task.
- Fix: apply the wildcard ban to declared scopes, not to changed files.

### Suggestions
- `checkpoint` accepts `status: accepted` from the contributor doing the work. Require approval evidence.
- `local_date` is not compared with the timestamp. A 1999 date was accepted and filed under `1999-01`.
- Receipts outside a month folder are ignored. An invalid `checkpoints/junk.json` still passed `check`.

### Checked and sound
- A direct uncommitted edit to `uv.lock` was refused.
- PR 4, 5 and 6 heads pass `check --base` against their own bases when the branch name is supplied.
- `status --live` listed the five remote branches present at that time.

## PR 5: instructions and entry points

### Confirmed defects

**R5-1, medium. The README start command selects a branch without the build guide.** `README.md:22`.
- The README first tells the reader to use `codex.md`, then runs
  `git switch codex/tooling/ves-0001-production-foundation`. That branch has no `codex.md` and no
  `tools/coordination.py`.
- Fix: remove the switch after integration. Until then, name the current integration branch.

### Suggestions
- `codex.md` reaches the index only through the live board. Link the index directly as well.
- The live index still says PRs 2 and 4 are drafts and does not mention PRs 5 or 6.

### Checked and sound
- Every relative Markdown link in the repository resolves.
- The board, log, index and tracker opened from this session. The index links guides 01 to 07, and the
  names match `codex.md`. This session wrote to the board and log using required revisions.

## PR 6: schema 1.1 and ADR-006

### Confirmed defects

**R6-1, high. The new build makes 1.0-only stores unreadable to the PR 5 build.**
`src/ves/contracts.py:157`, `src/ves/service.py:147`, `231`, `241`.
- With `a05899b`, create a project and submit only `set_vehicle_spec` and `create_checkpoint`. The store
  version stays 1.
- Open it with the actual `e97f3e1` build. The store is accepted, then replaying project creation raises a
  raw `ValidationError`: `assembly: Extra inputs are not permitted`. The new build had stored
  `"assembly": null`.
- ADR-006 says older builds are locked out by the first 1.1 write and then refuse the store. In fact any
  write by the new build is enough, and the failure is not a clean refusal.
- Fix: leave `assembly` out of stored 1.0 snapshots and receipts. Test with a frozen copy of the 1.0 models.
  Leaving it out of 1.0 responses would also remove the strict-client break that ADR-006 discloses.

**R6-2, high. An accepted assembly can make inspection fail.** `src/ves/assembly.py:300`.
- Attach an instance at x = 600,000 mm and a child at x = 600,000 mm. Both are accepted. `inspect` then
  raises `ValidationError`, and REST `/findings` returns 500 for the project's current revision.
- `compose` builds a `Transform`, which applies the 1,000,000 mm input limit to a computed position.
- Fix: use a type without that limit for computed poses, or reject the edit with a clear reason.

**R6-3, medium. Mates and joints cannot be removed.** `src/ves/contracts.py:92-101`,
`src/ves/service.py:46-76`.
- With two mates in place, exchanging their partners is rejected as already mated. A jointed instance cannot
  be moved to the root. A mated instance cannot move to a part revision that drops the mated socket.
- The only route is to detach the instance, after moving or detaching all its children.
- Fix: add `disconnect_sockets` and `remove_joint`.

**R6-4, medium. A valid part can be too large for REST and the CLI.** `src/ves/assembly.py:116`,
`src/ves/api.py:33`, `src/ves/cli.py:110`.
- A part with the permitted 256 sockets is 79,123 bytes. The service accepts it. REST returns 413 and the
  CLI returns `command_limit`.
- Fix: raise the transport limit to cover the contract, or lower the contract limits.

**R6-5, low. A slow first open can lower the store version.** `src/ves/service.py:94-111`.
- Pause one opener after it reads version 0. Let another process create the store and make a 1.1 write,
  which sets version 2. When the first resumes, it sets version 1, and older builds no longer refuse the
  store. This was forced with an instrumented connection, not seen by chance.
- Fix: read and set the version inside one `BEGIN IMMEDIATE` transaction.

**R6-6, low. The quaternion tolerance allows small scaling.** `src/ves/assembly.py:47`, `273-281`.
- A quaternion with norm 1 + 0.99e-6 is accepted but not normalised before `rotate`. The error is 0.02 mm at
  5 m and 3.96 mm at the 1 km coordinate limit.
- Fix: normalise in `rotate` or when the transform is accepted.

**R6-7, low. Reference documents still describe 1.0.** `docs/architecture.md:9`, `14`, `22`,
`docs/runbooks/operators.md:43`, `docs/system-register.json:15`.
- They state schema 1.0 only, four MCP tools and store version 1. The code has schema 1.1, five tools and
  store version 2.
- Fix: update them with the PR.

### Suggestions
- A PR 5 process already running when the store moves to version 2 gets raw validation errors until it
  restarts. The store was not damaged. Mention this in ADR-006.
- One 1.1 write locks older builds out of every project in the store. ADR-006 could say so plainly.
- Editing a material changes every part revision that uses it, although part revisions are immutable.
- Two parts can share a slug. Materials, instances and joints cannot.
- Numeric fields accept `true` and `"5"` as numbers, for example in `mass_kg`. Parameters are strict.
- Store growth is quadratic. With 300 eight-socket parts, one instance each, the store reached 512 MB and
  42 ms per command. ADR-006 discloses the cause; this measurement may help VES-0008.

### Checked and sound
- PR 5 data opens in PR 6. Old revisions read back and identical 1.0 retries replay.
- `compose` and `rotate` matched an independent matrix calculation over 5,000 random cases, to 1e-11 mm.
  Mate angles matched over 500 cases to 1e-15 rad, including negated quaternions.
- A 4,096-deep transform chain resolved in either instance order. Cycles, unknown parents, repeated or skipped
  part revisions, and 1.1 operations sent as 1.0 were rejected.
- Dry runs wrote nothing, and replay after later edits returned the original result.

## Test runs

| Head | Tests from a clean clone | Lint, format, contract check, CAD smoke | GitHub Linux and Windows |
| --- | --- | --- | --- |
| `55ee303` | 32 pass | pass | pass |
| `d43e917` | 48 pass | pass | pass |
| `e97f3e1` | 48 pass | pass | pass |
| `a05899b` | 78 pass | pass | pass |

The existing tests pass at every head, so none of them covers the defects above.

## Not checked
- Windows and macOS behaviour, beyond reading the GitHub results. Network filesystems and power loss.
- Real ChatGPT, Claude Desktop or local-model clients. MCP was tested with the SDK client only.
- Dependency vulnerabilities, licences and the contents of `uv.lock`.
- Whether joint semantics suit animation, and anything ADR-006 defers: solids, clearance and motion.
- The text of guides 01 to 07, P17 and P17.1 against the code, and the vehicle rows of the tracker.
- Whether past checkpoints and log entries describe what actually happened.
- Branch protection settings, and the CI workflow beyond reading it and its results.
