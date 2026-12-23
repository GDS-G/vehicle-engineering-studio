# Review of PR 93: one default project folder

Task VES-0023, independent Claude review. PR 93 (VES-0036, first part), head `b26e56ec6969247c16c6cce4a59a814d01a1e4ec`,
base `94f7fcf`. The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: changes needed.** F93-1 (medium), F93-2 (low).

## What holds

- A store in `Build/projects` stays in use, and the note names both folders. No project was lost or changed in any trial.
- The steps of `backup.md` work with the real command line when the new folder does not exist yet.
- Order of the folders: `--data-dir`, `VES_DATA_DIR`, a store in `Build/projects`, then the new folder.
- Notes go to standard error, and standard output stays pure JSON. A user folder with an umlaut and a C locale work too.
- By reading, the folder is the one of the installed window on Linux. Windows is left to the test in CI. The window itself was not started.
- `test_data_folder.py`, `test_backup.py` and `test_adapters.py`: 70 pass, 1 is for Windows only.

## F93-1, medium: an empty store blocks the change-over

VES creates a store as soon as it opens the new folder, even for reading. After that `restore` refuses the folder:
"Restore needs a new or empty folder". Two ordinary ways lead there, both reproduced:

1. `ves list-projects` once from another working folder.
2. Starting the service on the window's folder once, as the desktop window does, without making a project.

The note then says "Other projects are in ..., the folder of the desktop window", although that store has none. The runbook offers only
a third folder, so the person never reaches the shared default. Nothing is lost, but anyone who has ever opened the window meets this.

Expected: a store without projects does not count as "other projects", and there is a safe documented way past it. A test should cover
an existing store that is empty.

## F93-2, low: `.env.example` still names the old folder

It says "Defaults to Build/projects" and sets `VES_DATA_DIR=Build/projects`. Whoever loads it stays in the checkout, and gets no note,
because the variable counts as the person's own choice.

## Known and accepted

- `docs/runbooks/desktop.md` line 21 still names `Build/projects`. The desktop task changes it; both should reach main together.
- Started from another folder than the repository root, VES says nothing about projects in `Build/projects`. The pull request says so.
