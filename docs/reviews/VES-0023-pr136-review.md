# Review of PR 136: tyre sizes and sizes that do not fit together, schema 1.5

Task VES-0023, independent Claude review. PR 136 (VES-0036), head `81a4d8469ba9aa8d9227f88b392b466ef3b864a7`, base `claude/core/parent`
at `4ca441e`. The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: PASS** once CI is green. Two findings, none holds the merge.

**Findings**

- **C136-1, low:** the operator guide still says that the length may differ by up to 1 mm, and names neither schema 1.5 nor the tyre sizes.
- **C136-2, medium, in the desktop, not in this PR:** the form still refuses to save sizes that do not fit together and has no tyre fields. It sends
  schema 1.1 for a project that has tyre sizes, which the service refuses, and it does not notice a changed tyre size.

**What held**

- 40,000 random requests with schema 1.0 to 1.4 or none: the base and this head accept the same 7,650, with identical content and version.
- A rollback or checkpoint sent with an older version keeps a project with such sizes at 1.5. Without them it shows 1.0 again.
- On a trial merge with PR 123, a length 100 or 3000 mm off, an overhang of 5000 mm and tracks of 1900 and 9000 mm are saved, planned and named as
  conflicts with both numbers.
- 149 tests of core, graph and vehicle job pass here, and 64 of the generator and the vehicle job on the trial merge. The four merges in the branch
  are automatic. The contract snapshot matches.

**Not covered:** a tyre of 3000 mm, or one 1700 mm wide, is planned without a conflict. That belongs to the generator.
