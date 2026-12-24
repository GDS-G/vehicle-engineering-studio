# Review of PR 177: list and delete the files of ended jobs

Task VES-0023, independent Claude review. PR 177, head `3a0dae015d879bdc90dd47d108b4cdb69ddb58fb`, base `claude/core/parent` at `804427d`.
The reviewer shares a model with the author. Owner acceptance is open.

**Verdict at the first head: not passed** because of J177-1. **At `c7deebd`: PASS**, and at the last head `f74c652` too, once CI is green.
Nothing outside the folders of a job was deleted in any test.

**Findings**

- **J177-1, medium: one damaged job hides the files of all others.** `all_kept_files` builds every entry from the row without a guard. If one ended job has a
  damaged `error`, `finished_at`, `job_type`, `status`, `project_id` or `base_revision`, the list ends with an exception. `GET /v1/kept-files`,
  `ves kept-files`, the MCP list and `ves delete-kept-files --all` then give nothing for any project. The damaged job cannot be deleted by its ID either. A damaged project
  name is already handled. Wanted: the other jobs stay listed, and the files of the damaged one can still be found and deleted.
- **J177-2, low: "goes at the next start" is not true without the note.** If the disk is full and a file is held open, `remove_folder` cannot write its note.
  The answer says `delete_pending: true`, the list says `false`, and the next start leaves the files. They stay listed and can be deleted again.

**What held**

- A job cannot become active again: every change to `queued` or `running` starts from `queued` or `running`.
- Links in place of `jobs`, a job, an attempt or inside one are not followed, for delete, cancel and start (tests of the pull request, run here).
- A damaged job ID names no other folder. An active job gives `job_active`, and a wrong token 403.
- Three threads listed and deleted all the time while 24 jobs ran, failed and crashed: every job ended as expected, with no error and no files left.
- 5,001 jobs with files are listed in 0.7 s.
- 73 tests in `test_jobs.py` and `test_adapters.py` pass here.

**Not covered:** Windows, where junctions and open files behave differently; CI runs those tests.

## Retest at `c7deebd7dc97a07dd0394589771f9cc30ae830e9`

J177-1 and J177-2 are closed.

- With 12 kinds of damaged rows, the other jobs stay listed, and the files of the damaged job can be deleted. Fields that cannot be read are null. Only a
  damaged job ID is left out.
- A full disk together with a file held open gives the error `files_in_use` instead of a promise that the next start does not keep.
- Listing and deleting by three threads while 24 jobs ran: every job ended as expected, no error, nothing left. 87 job and adapter tests pass here.

## Last head `f74c652ef31952a90f29f66e111f5ce0b06cbb12`

**PASS** once CI is green. Against its base `67e145a` the changes to source, tests, contract, window types and ADR are the same as those reviewed at
`c7deebd`. New are the lines for the two commands in `docs/runbooks/operators.md`, which are right, and the author's checkpoint.
