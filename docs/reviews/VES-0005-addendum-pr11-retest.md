# VES-0005 addendum: PR 11 retest

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author, and **owner acceptance is
open**. PR 11 was not edited. Tests ran on Linux.

Retested: PR 11 at `0cf1133205f921d73a539c724187e9f01102eb9d`, base `e697b868585c4026f4fa86980226d0e3b4422775`.

**Verdict: pass.** All six follow-ups from `VES-0005-pr11-jobs-review.md` are fixed.

| Finding | Result | Retest |
| --- | --- | --- |
| J11-1 | Fixed | A job queued at generator version 1 and run at version 2 now fails, and the node stays dirty |
| J11-2 | Fixed | A node with a deleted output is dirty and listed in `missing_outputs`. A dependent job is refused. Building the node again restores it |
| J11-3 | Fixed | ADR-007 now says to stop VES and move the `-wal` and `-shm` files first. The first review tested that a restore without those files is intact |
| J11-4 | Fixed | See below |
| J11-5 | Fixed | The names that leaked before no longer reach workers, which now get a fixed list |
| J11-6 | Fixed | A simulated full disk during backup leaves no extra file |

**J11-4 cases.** One project in a two-project store was damaged before the upgrade: an old revision broken,
missing, not valid text or holding another revision's content; the latest revision broken; every revision
broken. Each store upgraded. The other project stayed readable, only damaged or missing revisions gave errors,
and all 201 old commands on the damaged project replayed. If a project's last intact JSON is not a valid
snapshot, the upgrade stops, names the project and revision, and leaves version 2 in place. ADR-007 says so.

**Regression checks.** The migration code changed, so its main probes were repeated. Version 1 and 2 stores
migrate byte for byte and replay. Of 12 timed kills, 10 landed before the migration finished, and every store
then opened complete. Three simulated full disks inside the transaction left version 2 live.

**Tests.** All 155 tests, lint, format and the contract check pass. GitHub CI passed on Linux and Windows.

**Notes**
- The public contract changed again. D12-1 still applies: PR 12 must regenerate its types.
- Jobs queued by an earlier head of this branch fail with `generator_version`. Submit them again.

**Not checked**
- Repeated runner kills around a commit are still not independently confirmed.
- The author reports that child processes survived a worker crash on Linux, and that this is fixed. Its new
  test passes here. I did not test it separately. On Windows such processes are not stopped, as documented.
- The combined merge with PRs 8, 10 and 12 was not repeated at this head.
