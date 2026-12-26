# Review of PR 294: a button that restores a backup

Task VES-0023, independent Claude review. PR 294, first head `469e295`, reviewed head
`61e30ef6d5e3a31f394348beb5c73819d818b5f4`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes and data are invented.

**Verdict: changes needed** (U294-4).

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| U294-1 | medium | closed | After a cancelled check of backup A the window could show backup B and restore A. The check that ended last won. |
| U294-2 | medium | closed | With a damaged project database the button refused, because it asked that database for projects and jobs first. |
| U294-4 | medium | open, reproduced | After an interrupted restore whose old folder is held by a program, a second restore removes the note. See below. |
| U294-3 | low | open | `docs/runbooks/install.md` still says that the window has no button for a backup. |

**U294-4.** The next start cannot rename the old folder back and says so. **Restore a backup** then removes the work folder with the note that
names the old folder. The restore fails, the service makes an empty store, and the window says "Your projects are as before". The studio
stays empty at every later start. The old projects still exist under their other name, but the app does not find them any more.

The medium findings were reproduced in the real window on Linux.

## What held

- First head: the app was killed 13 times, 0 to 3.2 seconds after **Restore**. Each time either the old projects were in place, or the restored ones
  with the old folder complete beside them.
- The moves of the folders and their undoing were read and found right.

## Not covered

- A full disk and a large store. The Windows dialog is left to CI.
