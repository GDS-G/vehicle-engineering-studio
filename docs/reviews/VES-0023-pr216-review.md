# Review of PR 216: a finished build is checked against the build rules

Task VES-0023, independent Claude review. PR 216, head `f8ac9f260eb372b7821c565849ef513710dfaa30`, base `838628b`.
The reviewer shares a model with the author. Owner acceptance is open. All cars, drawings and rules are invented.

**Verdict: PASS** once CI is green, with two low findings. R208-6 is closed.

**Findings**, reproduced

- **R216-1, low: an AI client can push entries out of the record.** After 10,000 entries for one drawing the older ones are gone, a person's deletion included.
  Nothing limits how often it reads.
- **R216-2, low: a stored part that is gone or changed fails the whole job.** The pull request says that such a part is "not checked". That holds only if the
  build does not list the file.
- Small: files of a job are deleted before the record is written, so a deletion can stay without an entry when the store cannot be written.

**What held**

- On this head merged with PR 215 the job service built the sample car with a front door (337 s) and checked it (34 s). S5 and S6 are met, 24 rules are
  not checked.
- Without a record no picture is read and no drawing is deleted. Names of deleted drawings disappear. Damaged entries are counted.
- A report of another vehicle and a finding that is met cannot be accepted. No MCP tool accepts one.
- 766 tests pass without generators, CAD and depth, 52 are skipped. The contract check passes, also after the merge.

**Not covered**

- Windows. Real AI clients.
