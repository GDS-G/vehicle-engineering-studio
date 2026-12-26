# Review of PR 301: backup and restore in the test of the installed program

Task VES-0023, independent Claude review. PR 301, head `9e27fc3d35bedbef157a694a9876ad355735f5a1`,
base `4a61504` of `claude/desktop/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All projects are invented.

**Verdict: pass.** The pull request is merged. No finding.

## What held

- U289-1 is closed: after uninstalling, the upgrade test compares the SHA-256 of the database files with those from before.
- U294-3 is closed: `install.md` names both buttons and says what older versions need.
- In the pull request's CI on Windows the installed program built the sample car, saved a backup and restored it through both file dialogs.
- Run 51870754899 on the same head: the new version over the older one, a new build, and the files after uninstalling.
- The helper for the file dialogs was read. It stops with a reason if a dialog does not open, take the name or close.

## Not covered

- That one changed byte in the database makes the last step fail rests on the author's trial.
- A large store, and the Windows PC of a person.
