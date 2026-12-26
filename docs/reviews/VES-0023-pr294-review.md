# Review of PR 294: a button that restores a backup

Task VES-0023, independent Claude review. PR 294, first head `469e295`, reviewed head
`503fa69df550100af3861a222d842a702063b168`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes and data are invented.

**Verdict: pass.** The pull request is merged.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| U294-1 | medium | closed | After a cancelled check of backup A the window could show backup B and restore A. The check that ended last won. |
| U294-2 | medium | closed | With a damaged project database the button refused, because it asked that database for projects and jobs first. |
| U294-4 | medium | closed | After an interrupted restore whose old folder is held by a program, a second restore removed the note of it. |
| U294-3 | low | closed by PR 301 | `docs/runbooks/install.md` said that the window has no button for a backup. |

The medium findings were reproduced in the real window on Linux.

## What held, in the real window on Linux

- An old folder that is held: pressed twice, the button names the folder and changes nothing. Once the folder is free, the next start brings
  the project back, and the button works again.
- A home folder that cannot change: the window says so, and nothing changed.
- Two windows at once: the second touched nothing, and the first restore completed.
- 42 kills 0.1 to 4.5 seconds after **Restore**, 21 of them with a second kill at the next start. Each time either the old projects were in
  place, or the restored ones with the old folder complete beside them.
- Three kinds of damage in the project database: the backup is restored each time.
- The 16 Rust tests pass.

## Not covered

- A full disk and a large store. The Windows dialog is left to CI.
