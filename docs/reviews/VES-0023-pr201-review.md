# Review of PR 201: several reviewed parents into main in one run

Task VES-0023, independent Claude review. PR 201, head `6a0e952c6b67643f64da95d86359c428d0c522eb`, base `main` at `2bc5c9b`.
The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: PASS** once CI is green on this head, with three low findings about the written procedure.

**Findings**

- **I201-1, low:** the runbook says the branch has no edits of its own, but the register permits `docs/development/integration-notes.md`.
- **I201-2, low:** the runbook does not say that a parent goes in only at a head whose pull requests all passed review and CI, listed in the pull request.
- **I201-3, low:** it does not say that CI has to finish on the last head after a late change.

**What held**

- The branch holds the six named parents, the later tooling commit `3bfc7e8`, merges and two checkpoints. All merges into it, and the pull request merges below
  them, equal an automatic merge.
- PR 175, 179, 181, 182, 187, 188, 191, 193 and 194 went in at the heads that passed review.
- No two open tasks own the same path in the register.
- ruff, the format check and the contract snapshot pass on the combined state; 672 tests pass, 52 are skipped.

**Not covered**

- The generator, CAD and depth tests on the combined state were left to CI.
- The merges of the reviewer's own reports have had no other review.
