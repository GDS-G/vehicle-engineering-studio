# Review of PR 286: the rule check in several processes

Task VES-0023, independent Claude review. PR 286, head `e06e37a69fe78defc8f72f18754d20c13107319c`, base
`01c2b8f9b6ce7f1734e3d4e27102acecf34f73b7`. Tried merged with PR 284 (`e69e23c`).

The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass**, once CI is green on Linux and Windows. No finding.

## What held

- **The same report.** A whole built hatchback gives a byte-identical report with the old code, with one and with four processes, and with
  16 and 24 simulated cores. So does the car with one part file missing and one changed.
- **30 invented parts**, some broken, cut into three shares: the same findings and results in S4, S5 and S6 as before, listed in another order.
  One and four processes are byte-identical.
- **A process that dies, is late or has no memory** always ends the check with an error (`worker_crashed`, `timeout`), never with a report.
  No process was left over. After a kill the other shares still finish first, so the error came after 68 s.
- **Memory** of all four processes together: 2.0 GiB, and 2.3 GiB with 16 and 24 simulated cores.
- **Time** on four cores: 84 s with four processes. One process took 221 to 261 s with other work beside it.
- 60 tests (shares, near, rule job), ruff and the contract check passed.

## Not covered

- Windows was not tried here. There the 5 GiB of the job count for all processes together. A much larger vehicle could reach them,
  which ends in an error; the author was asked to name this as a known limit.
