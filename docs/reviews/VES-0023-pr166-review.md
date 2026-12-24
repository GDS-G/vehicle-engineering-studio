# Review of PR 166: schema 1.6

Task VES-0023, independent Claude review. PR 166, head `73fa0d357d558abfe3cd1117543e2b556fa6667c`, base `claude/core/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: PASS** once CI is green, also for the final head `0341b80`.

**Findings**

- **S166-1, low, no change needed:** a request for a front silhouette that an older client sent as 1.3 and repeats after the update is refused and not
  replayed. Nothing is saved twice.

**What held**

- Projects with front and rear silhouettes, written by the build before this change as 1.3 and 1.4, open with their version. All stored revisions keep
  the same bytes. The next save and a rollback give 1.6.
- Of 40,000 random outlines the older build accepts 17,305. All of them are accepted here and give the same JSON. What is new is only closed panel lines.
- Closed and named panel lines do not change the plan of the generator, which ignores panel lines so far.
- 212 tests of outlines, backup and the vehicle build pass here.

**Not covered:** the desktop window, which drops picture size and tilt when it saves an outline. The author names that gap.

## Final head `0341b80be84063d2f90d9193865c90642fa7b769`

Only the merge of the parent without hand edits, two lines in `docs/adr/008-outlines.md` and the checkpoint are new. The lines close S166-1.
