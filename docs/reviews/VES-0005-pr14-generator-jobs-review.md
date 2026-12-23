# VES-0005 review: PR 14, generator jobs

Claude review, 23 December 2026 UTC. The reviewer shares a model with the authors, and **owner acceptance is
open**. PR 14 was not edited.

Reviewed: VES-0012 at `864dbe6f3fd2d0f7be362a70577d2323b4151fe0`, base `c98de9c7f39824b8ff13a899b23c2dc90b254e68`.
The Blender job type is not in it yet.

**Verdict: changes requested.** Fix J14-1 before merging. The rest are low.

## Findings

| ID | Severity | Finding | Suggested fix |
| --- | --- | --- | --- |
| J14-1 | Medium | Filling `revision_log` takes four times as long for twice the revisions in one project, and holds the write lock. The join finds receipts by project only, so it reads every receipt of the project for every revision. Opening took 1.8 s at 2,000 revisions, 7.2 s at 4,000 and 17.4 s at 6,000. A run at 50,000 had not finished after several minutes and was stopped. Another process opening the store meanwhile gets `store_busy` after 10 s. The upgrade from version 1 or 2 runs the same step | Insert from `receipts` first, where the revision exists. Then insert the remaining revisions. This gave the same rows at 4,000, and opened 50,000 in 0.13 s. Add a test with a few thousand revisions |
| J14-2 | Low | If a worker cannot be started, `Worker` raises `OSError` and the job stays `running` until its lease ends. After all attempts it fails with `worker_lost`, "The service stopped while this job was running". `run_until_idle` stops with the raw error. A refused Windows memory limit would take this path | Catch `OSError` around `Worker(...)` in `_run`, and fail the attempt with its own code |
| J14-3 | Low | If a PR 13 build writes to a store that already has the log, those revisions show no command for good, although their receipts name it. ADR-007 mentions only the missing time | Say so in ADR-007, or read the command from the receipt when the log has no row |
| J14-4 | Low | One project row with a damaged `create_request` makes `list-projects` fail with `store_error` for every project. The other projects still open | Guard the name with `json_valid` and return a placeholder |
| J14-5 | Low | `memory_limit_bytes` in a CAD report is always 4 GiB on Linux. Under an outside limit of 3 GiB, the worker got 3 GiB and the report still said 4 | Report the limit that is in force |
| J14-6 | Low | Recipes queued together from one base revision cannot all succeed, even for different parts. Of three, one succeeded and two were built and then failed with `stale_revision`. ADR-007 has the rule, but `docs/runbooks/cad.md` does not | Tell users to queue the next recipe after the previous one finishes |

## Answers to the lead's questions

**Worker limits.** Sound.

- *Service killed, or worker crashed with a live child:* the author's tests pass here and on Windows CI, also
  with one worker inside another. I did not write separate kill tests.
- *Process ID reuse:* not a risk while the guard exists. The guard is not reaped until its group has been
  stopped, so its ID cannot be given to another process. This is from reading the code.
- *Real CAD work:* the box, rim and loft fixtures all build as jobs under the limits. Larger models were not tried.
- *Limit cannot be set:* the program does not start without its limit. See J14-2 for how this is reported.
- Twenty workers in a row left no process or open file behind. A worker cannot raise its own limit.
- From reading only: if a Windows service is killed between starting a worker and adding it to the job object, a
  suspended process could remain. It would run nothing.

**The `revision_log` table.** No version change is needed. PR 13 builds open and write a store that has the table,
and their data is unchanged. A new version number would only lock those builds out.

- A crash before the fill or just before the commit left no table and the same data. The next opening worked.
- With another writer active for 2 s, opening waited and then worked. With a writer that never ended, it stopped
  with `store_busy` after 10 s.
- Twelve processes opening at once all succeeded, with one log row for each revision.
- Version 1 and 2 stores still upgrade byte for byte, and all old retries replay.

**Lists.** Pages of 1, 2, 3 and 500 had no gaps or repeats. A missing or wrong token gives 403, and a limit of 0 or
501 gives 422. An unknown project gives 404.

**The `cad-recipe` job.** Correct.

- Two runner processes built two recipes for one part ID and revision at the same time. One succeeded, and the
  other failed with `recipe_conflict`. The project has one part.
- A different recipe, a skipped revision number and a `vehicle` purpose are all refused at submission.
- Every `CadError` code raised in the source is in the table, and the author's test keeps it that way.
- Using it as a graph node is refused with `invalid_params`.

**J11-7 and I13-2** are fixed.

## Tests

- Linux with Blender 4.5.9 required: all 387 tests pass. Lint, format, contract and coordination checks pass.
- Windows CI: 343 passed, 44 skipped. The skipped tests need Blender or Linux-only features.
- Not tested: macOS, a real out-of-memory CAD build, and a very large recipe.
