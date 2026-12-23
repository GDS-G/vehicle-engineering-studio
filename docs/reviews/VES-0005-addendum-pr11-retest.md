# VES-0005 addendum: PR 11 retest

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author, and **owner acceptance is
open**. PR 11 was not edited. Tests ran on Linux.

Retested: PR 11 at `0b6ea4f3bc46d20b0a5c46864e84d15545bf72f9`, base `e697b868585c4026f4fa86980226d0e3b4422775`.

An earlier retest at `0cf1133205f921d73a539c724187e9f01102eb9d` also passed. J11-4 has changed since then.

**Verdict: pass.** All six follow-ups from `VES-0005-pr11-jobs-review.md` are fixed.

| Finding | Result | Retest |
| --- | --- | --- |
| J11-1 | Fixed | A job queued at generator version 1 and run at version 2 now fails, and the node stays dirty |
| J11-2 | Fixed | A node with a deleted output is dirty and listed in `missing_outputs`. A dependent job is refused. Building the node again restores it |
| J11-3 | Fixed | ADR-007 now says to stop VES and move the `-wal` and `-shm` files first. The first review tested that a restore without those files is intact |
| J11-4 | Fixed | See below |
| J11-5 | Fixed | The names that leaked before no longer reach workers, which now get a fixed list |
| J11-6 | Fixed | A simulated full disk during backup leaves no extra file. Tested at `0cf1133`; that code has not changed |

**J11-4 cases.** The author changed the fix at the lead's request: damaged history now stops the whole upgrade.
Eight kinds of damage were tried on one project in a two-project store: an old revision broken, missing, not
valid text or holding another revision's content; the latest revision broken or invalid; every revision broken;
and a broken receipt. Each gave `revision_corrupt`, named the project and the revision or receipt, and left
version 2 in place.

A receipt that disagrees with its revision still upgrades and replays. An old revision that is valid JSON but
not a valid snapshot is copied without a warning, and gives an error only when it is read. The author stated
this.

**J11-7, low, new.** A receipt that is valid JSON but not an object, such as `[]`, still stops the upgrade safely,
but with a raw `TypeError` or `AttributeError` that names nothing. Fix: catch both in `_migrate_project`.

**For the owner:** one damaged project now blocks the upgrade of every project in the store, and VES has no
repair command. This is the safer choice, but recovery is manual. An older build can still open the store.

**Regression checks.** The migration code changed, so its main probes were repeated. Version 1 and 2 stores
migrate byte for byte and replay. Of 12 timed kills, 10 landed before the migration finished, and every store
then opened complete. Three simulated full disks inside the transaction left version 2 live.

**Runner kills.** The author added tests that end the runner before, inside and after the commit, and that kill
it at eight different moments. They pass here and in CI on both platforms, with exactly one revision per job.
My own probe was blocked by a permission check, so this rests on the author's tests.

**Tests.** All 161 tests, lint, format and the contract check pass. GitHub CI passed on Linux and Windows.

**Notes**
- The public contract changed again after the first review. D12-1 still applies: PR 12 must regenerate its types.
- Jobs queued by an earlier head of this branch fail with `generator_version`. Submit them again.

**Not checked**
- Child processes after a worker crash, separately from the author's test, which passes on Linux. On Windows
  they are not stopped, as documented.
- The combined merge with PRs 8, 10 and 12 at this head.
