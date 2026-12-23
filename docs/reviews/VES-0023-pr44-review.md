# VES-0023 review: PR 44, download of job files

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. PR 44 was not edited.

Reviewed: VES-0031 at `8effec372650394156f6c87040b36f15fbb6997d`, base `68e9cb4a926fca11fe4745a5b057438ee17be165`.

**Verdict: pass, with one low finding.** Tested on a real running server on Linux.

- 29 path tricks, sent as raw requests, returned no file outside the job's own list, no file of another job and no changed header.
- Without the token the answer is 403.
- A stored file replaced by a link is refused with `unsafe_artifact`. The list of codes in ADR 007 does not name it.
- 96 downloads of 16 MiB, 24 at a time, were all complete. Memory peaked at 727 MB, and other requests took at most 0.34 s.
- Chromium saves the file under its name and does not open it.
- 41 adapter and job tests, the contracts check and the coordination check pass. All eight GitHub checks pass.

One token opens every project, so a job ID of another project works too. That is the present design for all job routes, not new here.

## J44-1, low: a client that does not read holds the whole file in memory

40 clients asked for 16 MiB and never read the answer. The server grew from 55 to about 930 MB. It serves only the local computer and needs the token, so this can wait
for remote access.
