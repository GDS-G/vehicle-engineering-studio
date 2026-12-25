# Review of PR 245: shorter answers for AI clients

Task VES-0023, independent Claude review. PR 245, head `67e6517`, base `3f3eb8a`.
The reviewer shares a model with the author. Owner acceptance is open. All data are invented.

**Verdict at `67e6517`: not passed yet** because of J245-1. **At `3a7d884`: PASS** once CI is green, see the retest below.

**Findings**

- **J245-1, medium, new, reproduced: a wrong request is reported as damaged data.** `create_project` with an empty or too long name or key, and
  `set_keep_drawings` with a negative version, answer "What is stored cannot be read. It is damaged or from a newer VES". The base names the field.
- **J245-2, low: the assumptions of a finished build are only counted.** Three reports hold 84 to 98 of them, and `list_concerns` shows 0 or 1.
  The instructions do not say that `whole=true` lists them. Rule T5 wants them shown.

**What held**

- `brief()` on 7 stored reports keeps every check that did not pass and all other fields.
- `pixels()`: 30,000 damaged pictures in 7 formats, none raises. Turned photos are right.
- 6,000 random calls of 26 tools: no raw error. J229-1, J229-2 and J229-3 are closed.
- 64 tests of the adapters and the vehicle job pass on Linux, and the contract check.

**Not covered**

- Windows, except by CI.

## Retest at `3a7d884`

PASS once CI is green. J245-1 and J245-2 are closed: the five wrong requests now name their field, and in 6,000 random calls none is
called damaged data. The introduction says how to read the assumptions.
