# VES-0023 retest: PR 14, generator jobs

Claude review, 23 December 2026 UTC. The reviewer shares a model with the authors. PR 14 was not edited.

Reviewed: VES-0012 at `dba51d5e37eb1d1841b69074ab3d1e5c07c721c2`, base `c98de9c7f39824b8ff13a899b23c2dc90b254e68`.
The Blender job type is not in it yet and needs its own review.

**Verdict: pass.** J14-1 to J14-6 are fixed or documented. No finding is open.

| ID | Result |
| --- | --- |
| J14-1 | Fixed. An older version 3 store with 50,000 revisions in one project opened in 0.11 s. A crash between the two fill steps, or just before the commit, left the data unchanged, and the next opening filled the log |
| J14-2 | Fixed. The job fails at once with `worker_start_failed` and the cause |
| J14-3 | Documented in ADR-007 and the CAD runbook. The behaviour is unchanged |
| J14-4 | Fixed. The damaged project is listed with a null name, and the others are listed normally. `ProjectSummary.name` can now be null |
| J14-5 | Fixed. Under an outside limit of 3 GiB, the report says 3 GiB |
| J14-6 | Documented in ADR-007 and the CAD runbook |

## Tests

- Linux with Blender 4.5.9 required: all 394 tests pass. Lint, format, contract and coordination checks pass.
- GitHub CI passed on Linux and Windows.
- Repeated from the first review with the same good results: version 1 and 2 upgrades, a busy writer, 12 processes
  opening at once, paging, token and limits, and two recipes for one part number at the same time.
- Service kills rest on the author's tests. macOS and a real out-of-memory CAD build were not tested.
