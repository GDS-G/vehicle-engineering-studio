# Review of PR 187: the start page lists and deletes files left by failed jobs

Task VES-0023, independent Claude review. PR 187, head `008ecde8f1f2d4e6e901ed0c86d1a9e7a00342f6`, base `claude/desktop/parent` at `718e4de`.
The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: PASS** once CI is green, with one low finding.

**Findings**

- **G187-1, low: the list can get stuck.** A person clicks **Delete** on one entry, and that entry leaves the list before the answer, because another
  window or client deleted it. The question goes with its row, but all other **Delete** buttons stay disabled and **Delete all** stays hidden until the page
  is left or loaded again. Reproduced with three entries. Nothing wrong is deleted.

**What held**

- Only the entries named in the question are deleted, also when new ones arrive or the order changes while it is open. A double click deletes each once.
- The desktop shell passes a delete only for the files that one job left (read, not run here).
- 67 unit tests and the 5 browser tests of the change pass.

**Not covered**

- The desktop shell itself, and a file that Windows holds open.
- A folder so large that deleting takes longer than the 20 seconds that the shell waits for an answer.
