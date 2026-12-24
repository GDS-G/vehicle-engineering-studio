# Review of PR 107: file and time limit for each job type

Task VES-0023, independent Claude review. PR 107 (VES-0036), head `c6b7c363f983da8d917268ea77ad3eedd6ebba19`, base `claude/core/parent` at
`3814f28`. The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: PASS when CI is green.** No findings.

- Storing: the runner passes the limit of the job type, `put` never goes above 64 MiB, and all other callers keep 16 MiB.
- A type with 900 s: a request without a value gets 900. A retry with 120 returns the same job, and 121 is refused as another request.
- 199 tests of core, jobs, adapters and backup pass here. The memory use of a 64 MiB file in the runner was read in the code, not measured.
- For the desktop app: it always sends a time limit, so the default of a job type does not reach it yet.
