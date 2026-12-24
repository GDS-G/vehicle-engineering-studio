# Review of PR 193: build rules as data

Task VES-0023, independent Claude review. PR 193, head `ccdb0d0ccb1b74f8541a8c51b9ae02aa22c0b24d`, base `claude/generators/parent` at `d16b7d1`.
The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: not passed yet** because of R193-1 to R193-3.

**Findings**, all reproduced with calls to the functions

- **R193-1, medium: a deviation covers what nobody accepted, if the caller hands over the wrong list.** `make_report` looks at neither vehicle nor state. A
  deviation for another car, one that an AI only proposed and one that was withdrawn all cover a finding. Only `accepted` filters.
- **R193-2, medium: a person can confirm a rule they never read.** An AI adds a rule, a person reads it, the AI changes it, the person confirms: the changed
  text becomes active. `confirm_rule` takes no version.
- **R193-3, medium: an accepted deviation covers something elsewhere or worse.** 500 mm³ shared at x = 1000 was accepted; 499 mm³ of the same pair at
  x = -2000 counts as accepted. Without a value, "one small open edge" also covers "no solid at all". The ADR says that both are reported again.
- **R193-4, low:** a rule counts as accepted when one place is accepted and another was not checked.
- **R193-5, low:** a finding may say `met` with a value beyond its limit.
- **R193-6, low:** `change_rule` refuses only the word `ai`; any other unknown caller may change a confirmed rule.
- **R193-7, low:** a store that leaves out an entry it cannot read makes the version before it count again, also after a withdrawal.
- **R193-8, low:** a public rule can change without a new version if its last digest is replaced too.
- **R193-9, low:** a confirmed rule can be replaced by one that is only proposed.

**What held**

- An AI, named as such, cannot confirm, withdraw, replace or accept. A rule cannot bring code. A new rule version ends its deviations.
- 26 tests pass with the page of PR 192 in place. No part is measured in this PR.
