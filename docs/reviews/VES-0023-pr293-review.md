# Review of PR 293: who made a rule entry, and by which way

Task VES-0023, independent Claude review. PR 293, head `ac46dd0c6a46188709fa6516aeaf1426c8cac3af`, base `39ab016`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes and data are invented.

**Verdict: pass.** Merged with green CI. No finding.

## What held

- One store was used by the old version, the new one, the old one and the new one again. Nothing was lost. Old requests are repeated with
  their first answer, and nothing is filled in for old entries.
- The old version refuses to repeat a request that the new one has stored. It changes nothing.
- A client cannot set `by` or `way`. The API, MCP and the command line each set their own word.
- 116 tests of the rule store and the backups, ruff and the contract check passed.

## Not covered

- A script can name itself "api". The entry is a trace, no proof.
