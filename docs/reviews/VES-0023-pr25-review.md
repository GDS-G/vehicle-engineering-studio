# VES-0023 review: PR 25, backup and restore

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. PR 25 was not edited.

Reviewed: VES-0024 at `03b5aa3aad6dd294a8da09cdeb584b925aa374cb`, base `claude/core/parent` at
`1b85d154d0b400f91c4973cc99e64d09fddeb1b7`.

**Verdict: pass, once CI is green.** One low finding does not block the merge.

## What was tested, on Linux

- **Suites:** 99 CAD, 90 Blender and 237 other tests pass. Lint, format, contracts and the coordination check pass.
- **A store with real CAD jobs:** backup, verify and restore kept the project, its findings and all 10 files. The restored
  store then built a new part.
- **After a crash:** a store whose newest saves were only in SQLite's side file was saved with all 8 revisions.
- **Four backups to one name at once, while another client saved:** one succeeded, three were refused, and the winner passes
  its check. No temporary folder was left.
- **Unsafe targets:** links to a folder, broken links, and a path into the store through a link were all refused. A missing
  file, a folder and an empty file end with an error.
- **What refers to files:** in the contracts, only part revisions and jobs hold file IDs, and the backup reads both.
- **Read, and covered by the author's tests:** hostile zips, full disks and interrupted runs.

GitHub's Windows Foundation check passes, which covers the Windows rename path. The desktop checks were still running.

## J25-1, low: some damaged records are reported as good

`backup` and `verify-backup` answer `ok` when a job's settings or status are unreadable, although listing the jobs then
fails. They also say nothing about garbled receipts or creation requests, or an emptied identity table. SQLite's own
check passes in all these cases, so a disk fault is unlikely to cause them; the reviewer edited the rows by hand.

**Suggested fix:** read each job row the way the job list does and name the bad ones. State in the runbook what is not
checked: receipts, creation requests, identities and the revision log.

Not tested: macOS, Windows outside GitHub, or a real disk without hard links.
