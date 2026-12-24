# Review of PR 115: fixes for the vehicle-build job

Task VES-0023, independent Claude review. PR 115 (VES-0036), head `ebd1a242e1ecfdac3bc46a7e28edf7a39e3451c0`, base
`claude/core/parent` at `741ec49`. The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: PASS when CI is green.** C111-1, C111-2 and C111-3 are closed. No new finding.

- **Two passes at submission:** no gap found, with the author's stand-in generator and a slowed check.
  - 25 rounds of 12 equal requests at once: always one job, and the same job for all 12.
  - 20 rounds of 8 requests with one key and two different inputs: always one job, the other input is refused.
  - 30 rounds with a save during five equal requests: one job or `stale_revision`, and a later repeat gives the same answer.
- **C111-2:** during a check of 12 s another person can save at once. The job is then refused as stale. Repeats, stale revisions and wrong
  parameters are answered without the check.
- **C111-1:** a refusal of the generator is a 422 with its code and message, for the check and at submission (the author's test, run here).
- **C111-3:** 13 odd progress reports: none raises. Unusable ones leave the last good progress in place.
- Without the generator: still 503, no job, and the project keeps its revision.
- 227 tests of the vehicle job, jobs, adapters, core and backup pass here. The merge commit equals the automatic merge.
