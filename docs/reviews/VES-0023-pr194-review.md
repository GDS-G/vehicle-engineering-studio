# Review of PR 194: kept drawings, storage and backup

Task VES-0023, independent Claude review. PR 194, head `f3b6c0ee977d9cc4fb6f6b422aa63b8c56fa93b5`, base `claude/core/parent` at `fb869f4`.
The reviewer shares a model with the author. Owner acceptance is open. All pictures are invented bytes.

**Verdict: not passed at `f3b6c0e`** because of C194-1 to C194-3. **At `c62fbe7`: PASS** once CI is green, Windows included.

**Findings**, all reproduced on Linux with calls to the services

- **C194-1, medium: a start can delete outside the data folder.** A backup whose database holds a record in deletion with a path as its project ID counts as
  damaged, but is restored with `--allow-damaged`. The next clean-up at a start deletes the file named like the digest in that folder, removes the folder
  once it is empty, and stops with an error. The digest of a record is checked, its project ID is not.
- **C194-2, medium: a name over 255 characters, or an empty one, is saved but never listed.** The upload ends in an internal error; the list only counts one
  record that it cannot read.
- **C194-3, medium: the service does not check digest and view.** A digest that is a path opens a temporary file beside the data folder. An unknown view is
  saved before the error, and the drawing is missing in the list from then on.
- **C194-4, low:** names of deleted drawings can stay in free pages of a backup, also with `--without-drawings`, where SQLite does not overwrite them.
- **C194-5, low:** a file that changes while it is copied leaves half an entry, so that `--allow-damaged` gives no backup.
- **C194-6, low:** cleaning up all projects stops at one record of an unknown project.

**What held**

- Four writers in two services keep and delete the same three drawings: records and files agree at the end, no temporary files stay.
- By reading: a drawing that any saved revision names is in use, a view takes only a kept drawing, and files are deleted under the write lock.
- 257 tests of drawings, backup, jobs and core pass.

**Not covered**

- Windows, and a picture that another program holds open there. REST, MCP and the command line for drawings are not in this PR.

## Retest at `c62fbe7e3e3fa46661250c7ca2d46647996815a0`

All six findings are closed; every probe was repeated.

- C194-1: a project ID that is not a UUID never leads to a file, and a restore drops such records. The file beside the data folder stays.
- C194-2 and C194-3: digest, name and view are checked before anything is saved.
- C194-4: no deleted name is left in a backup, also where SQLite does not overwrite by itself.
- C194-5: a picture that changes during the copy counts as damaged, and the backup is still made.
- C194-6: only projects that exist are cleaned up.
- 272 tests pass, one for Windows only is skipped. Four writers still end with matching records and files.
