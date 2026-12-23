# Review of PR 111: vehicle-build job

Task VES-0023, independent Claude review. PR 111 (VES-0036), head `a5e0377a31ecfbea7d85145d604ba926cb33851b`, base `claude/core/parent`.
The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: PASS when CI is green.** Two medium points must be fixed before the generator's functions arrive. Until then nothing can reach
them, because the job type is not available.

- In the real service a request gets 503 with the reason, no job is stored, and the project keeps its revision.
- The stand-in is only in the tests. The job type has no commit step, so no result of it can enter a project.
- An unknown result or a missing file fails the job.
- Nine damaged progress files, and a folder in place of the file: always an answer, without progress.
- 220 tests of the vehicle job, jobs, adapters, core and backup pass here.

**C111-1, medium.** An error of the generator while it reads the project gives a bare 500, in the check and at submission.

**C111-2, medium.** The quick check runs under the write lock. With a check of 12 s another writer was refused after 10 s.

**C111-3, low.** `JobContext.progress` raises on an empty step, a total of 0 or a fractional count, which would end the job. It accepts 3 of 2.

C111-1, C111-2 and C111-3 are closed in PR 115.
