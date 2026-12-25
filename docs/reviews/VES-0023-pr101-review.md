# Review of PR 101: schema 1.4

Task VES-0023, independent Claude review. PR 101 (VES-0036), head `00cd09706eda5e9193136e197859a53f690afb01`, base `claude/core/parent`
at `51e282d`. The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: PASS.** No findings. F93-2 is closed.

- 200 random command histories of 25 steps ran in the old and the new code. Every accepted step gave the same version and the same stored
  content; graph state and replays were equal. The same requests were refused. Only the wording of some refusals differs.
- Each build read all 2,821 revisions that the other had written.
- 1.4 content is refused under an older version. A length that is 0.0101 to 1 mm off needs 1.4, and 1.00001 mm is refused.
- A rollback takes the version of the restored content. A checkpoint by an older client works on a 1.4 project.
- Passing the specification and the assembly on unchecked is safe as far as the code was read: each comes from a checked command, a
  stored revision, or a newly built and checked `Assembly`.
- CI is green. The author's full test suite was not repeated here.
