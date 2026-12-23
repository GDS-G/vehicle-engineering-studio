# VES-0005 review: PR 11, durable jobs, graph, rollback and store version 3

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author, and **owner acceptance is
open**. PR 11 was not edited.

Reviewed: PR 11 at `04b3cec595112bf172736c277db22ad1ed4adcd9`, base `e697b868585c4026f4fa86980226d0e3b4422775`.
Most probes ran at `f2ca8d4`. The later commit changes one test, one ADR note and a checkpoint, not `src/`.
Tests ran on Linux.

**Verdict: pass with follow-ups.** No probe lost data or gave a part number a second meaning. Fix J11-1 to
J11-4 before real CAD jobs or real project stores depend on this.

## Findings

**J11-1, medium. A queued node job can run a newer generator and count as the old one.**
`src/ves/jobs.py:257`, `632-668`.
- The generator version is checked at submission only. The job row does not store it.
- A node job was queued at `mock` version 1 and run after the registry moved to version 2. It succeeded, and
  the version 1 node became clean. The build record then credits version 1 with version 2 output.
- Fix: store the job type version at submission, and fail the job when the runner's version differs.

**J11-2, medium. A node stays clean when its output files are gone.** `jobs.py:291-305`, `service.py:319-334`.
- After a node's only output artifact was deleted, `graph_status` still listed nothing dirty, `inspect`
  reported nothing, and a dependent job was accepted. It succeeded because the mock worker never reads its
  inputs. A real worker would fail when it runs.
- Fix: check that input artifacts exist at submission, and report missing build outputs.

**J11-3, medium. Restoring the backup as documented can corrupt the store.** `docs/adr/007-durable-jobs.md`,
"To go back, restore the backup file".
- A version 3 process was killed, which left `projects.sqlite-wal`. The backup was copied over
  `projects.sqlite`. SQLite then applied the old log to it: the version read 3, the integrity check failed,
  and the PR 6 build refused the store.
- With `-wal` and `-shm` removed first, the restored store is version 2 and passes the integrity check. The
  backup file itself was never harmed.
- Fix: document the steps: stop every VES process, remove both files, then copy the backup.

**J11-4, medium. One damaged old revision blocks the whole store from upgrading.** `service.py:226-251`.
- With one old snapshot damaged, or one revision row missing, PR 11 cannot open any project in the store.
  PR 6 opens the damaged one and reads its latest revision.
- The damaged snapshot gives a raw `JSONDecodeError`, which names no project or revision. The old store is
  left unchanged.
- Fix: raise a structured error that names the project and revision. Consider migrating the damaged row as it
  is, so that it reports `revision_corrupt` when read.

**J11-5, low. Some common credential names reach workers.** `jobs.py:336-339`.
- `AWS_ACCESS_KEY_ID`, `GH_PAT` and `DATABASE_URL` are passed on. ADR-007 says filtering is by name only.
- Fix: pass a short list of allowed variables, as PRs 8 and 10 do.

**J11-6, low. A full disk during backup leaves a file behind.** `service.py:210-223`.
- `.backup-<id>-journal` remains after the error. ADR-007 says only an operating system crash leaves files.
- Fix: remove the journal together with the staging file.

## Checked and sound
- **Migration:** version 1 and 2 stores written by the real PR 5 and PR 6 builds migrate. All 84 and 404
  revisions are byte-identical, and all 82 and 402 old commands replay.
- **Interrupted migration:** 17 of 20 timed kills landed before it finished: 2 during the backup, 12 after
  the backup with version 2 still live, and 3 after the commit. Every store then opened complete.
- **Full disk:** simulated with a file size limit, 4 times in the backup and 3 times in the transaction. Each
  gave `store_error`, left version 2 live, and migrated on retry.
- **Simultaneous opens:** 32 opens, eight at a time on four version 2 stores, all succeeded.
- **Old builds:** PR 5 and PR 6 refuse the migrated store. PR 6 opens the restored backup and replays.
- **Rollback:** used part numbers 1 and 2 are refused after a rollback, and 3 is accepted. Redo, dry run,
  rollback to revision 0 and invalid targets behave as documented. Missing artifacts are reported.
- **Worker input:** module names, paths, unknown parameters, NaN and invalid Unicode are refused. A key and a
  text value containing path and shell characters stay plain text.

## Earlier findings
- **R2-1 fixed:** NaN, infinity, invalid Unicode and a huge revision return 422.
- **R2-2 fixed:** 200 of 200 first opens succeeded.
- **R2-3 fixed:** the CLI gives structured errors for a corrupt store and a huge revision. REST gives 503 for a
  locked store.
- **R2-4 fixed:** a new part revision with a missing artifact is refused.
- **R6-8 fixed:** a version 3 store opens and reads with no wait while another process holds the write lock.

## Test runs
- All 138 tests, lint, format and the contract check pass. GitHub CI passed on Linux and Windows.
- PRs 6, 8, 10, 11 and 12 merge without conflicts. All 295 Python tests pass there, with Blender required.

## Not checked
- **Killing the job runner repeatedly around a commit.** My combined probe was blocked by this session's
  permission check and was not rerun. The author's figure of 37 kills is not independently confirmed. The
  author's own tests for a killed service, a lost lease and two runners do pass here.
- Whether a worker's child processes survive a worker crash. This was in the same blocked probe.
- Windows by hand, and the 220 MB timing.
