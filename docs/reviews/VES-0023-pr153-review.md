# Review of PR 153: a cancelled job leaves no files behind

Task VES-0023, independent Claude review. PR 153 (VES-0036), head `1edc04d09b3cf8709fadb220c597a699b65c7faf`, base `claude/core/parent` at
`7b878d4`. The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: not passed** because of J153-1.

**Findings**

- **J153-1 (medium):** a cancelled job still keeps files if an earlier attempt crashed. Cancelled in the queue after the crash, or during the second
  attempt, the request, the log and the output of the first attempt stay, also after a new start. The request can hold a copy of a person's model.
- **J153-2 (low):** if the service dies after the job is stored as cancelled and before the folder is deleted, no note exists, and no later start
  deletes the folder.
- **J153-3 (low):** if the lease of a runner ran out and another runner deleted the folder, the first one ends with `FileNotFoundError` when its
  worker ends. The service only prints it. `run_until_idle` stops with it.

**What held**

- Two runners in two processes, 60 jobs, 29 hard kills of a runner and random cancels: no cancelled job kept files, no failed job lost them.
- A locked folder is named in the output, noted, and deleted at a later start. The queue goes on, with 2.6 s for each locked folder.
- The four new job tests fail with the old runner. The new backup test fails if the database cannot be read and written at the same time. The
  changed backup test is stricter than before.
- 93 tests of jobs, processes and backups pass here. The first head failed on Windows as the author says, with WinError 32.

**Remarks:** a cancel in the same moment as the time limit gives `failed` and keeps the files, as before. A file named only `.remove` in the folder
of a job stops the start of the runner; nothing in this repository writes one.

**Not covered:** the Windows part was only read. The Windows run in CI decides, and it was not finished for this head.
