# Back up and restore

Work M12-02-a / VES-0024. A damaged revision can only come back from a backup, because each revision is
stored once. Make backups regularly, keep more than one, and keep them on another disk.

## Commands

```powershell
uv run ves backup E:/ves/2026-12-23.zip
uv run ves verify-backup E:/ves/2026-12-23.zip
uv run ves restore E:/ves/2026-12-23.zip E:/ves/restored
uv run ves --data-dir E:/ves/restored list-projects
```

VES can keep running and saving during `backup`. The backup holds the store as it was at one moment near
the start. Each command prints a JSON result and exits 0, or prints a JSON error to stderr and exits 1.

| | `backup` | `verify-backup` | `restore` |
| --- | --- | --- | --- |
| Writes | One new file | Nothing permanent | One new or empty folder |
| Refuses | An existing file, or a place inside the data directory | | A folder with files in it, or a place inside an existing store |
| Free space | Up to twice the store, beside the new file | Size of the database, in the temporary folder | Size of the store, beside the new folder |

The folder that will hold the new file or folder must exist. `restore` never uses `--data-dir`.

## Where the projects are

`--data-dir` names the folder, otherwise the variable `VES_DATA_DIR`. Without both, the command line, the
browser studio and the desktop window use the same folder:

| System | Folder |
| --- | --- |
| Windows | `%APPDATA%\studio.ves.desktop\projects` |
| macOS | `~/Library/Application Support/studio.ves.desktop/projects` |
| Linux | `~/.local/share/studio.ves.desktop/projects`, or below `XDG_DATA_HOME` |

Older builds used `Build/projects` inside the repository. If projects are there, the command line and the
browser studio go on using them and say so at the start. Vehicles from real drawings cannot be built inside
a Git checkout. To change over:

1. Stop every VES process.
2. In the repository root, run `uv run ves backup E:/ves/move.zip`.
3. If the message says so, rename the new folder. VES makes an empty store there when it starts, and
   `restore` never writes into an existing store.
4. Run `uv run ves restore E:/ves/move.zip "FOLDER"` with the folder that the message names.
5. Rename `Build/projects`. Until then VES keeps using it.
6. Run `uv run ves list-projects` and look at the projects. Then delete the renamed folder if you like.

If the desktop window already has projects, `restore` refuses its folder and changes nothing. Two stores
cannot be joined. Restore to another folder outside the repository and name it with `--data-dir`.

## Go back to a backup

1. Stop every VES process that uses the damaged data directory.
2. Restore to a new folder and look at the projects there.
3. Start VES with `--data-dir` or `VES_DATA_DIR` set to the new folder.
4. Keep the old folder until you are sure. Everything saved after the backup exists only there.

Jobs that were waiting come back and run when VES starts on the restored store. A job that was running
starts again after its lease ends. If the old store is still in use, both stores then run that job.

## Damaged stores

`backup` stops with `store_damaged` if a revision or a job cannot be read or a file is lost, and lists
each item.
Restore an older backup if you have one. If not, `--allow-damaged` saves the rest. The backup keeps the
list, and:

- `verify-backup` prints it with status `damaged` and exits 1;
- `restore` refuses the backup unless it also gets `--allow-damaged`.

If the database itself cannot be read, no backup can be made.

A newer build may notice damage that the build which made a backup did not. It then treats that backup
as damaged in the same way.

## What a backup holds

A zip file with exactly these entries:

| Entry | Content |
| --- | --- |
| `projects.sqlite` | All projects, revisions, receipts and jobs, the build rules and accepted deviations of this folder, and the settings |
| `artifacts/<SHA-256>` | Each file that a part revision or a job refers to |
| `drawings/<project ID>/<SHA-256>` | Each drawing that a project keeps, if there are any |
| `manifest.json` | Versions, counts, known damage, and the size and SHA-256 of every file |

Not included: files that nothing refers to, work folders of running jobs, and upgrade backups named
`projects.v<version>.backup.sqlite`.

A backup with drawings is as private as they are. `backup` and `verify-backup` say how many it holds, and
`backup --without-drawings` leaves them out. Such a backup is not restored into a Git checkout, builds
from before ADR-011 refuse it, and after a restore no drawing is shared with AI clients until a person
does so again. Deleting a drawing in the studio does not take it out of earlier backups.

`verify-backup` and `restore` compare names and sizes before they write, then check every digest, the
database, and that every revision and job can be read. Paths inside the zip are never used.

For some records only SQLite's own check is made, so a wrong value in them is not noticed:

- receipts and creation requests, which answer a repeated request;
- the original request and the frozen inputs of a job;
- part revision numbers that were already used, graph builds, and the revision log.

## Limits

- **Digests find damage, not tampering.** Anyone who can change the file can also change its manifest.
  Backups are not encrypted, so protect them like the store.
- Only version 3 stores can be saved. Open an older store once to upgrade it; see
  [ADR-007](../adr/007-durable-jobs.md). A restore needs a VES build that uses the same store version.
- A killed run can leave a `.<name>.partial-<id>` folder beside the target. It is safe to delete when no
  backup or restore is running. The final name never holds an incomplete result, with one exception: on a
  disk without hard links, such as exFAT on Linux, a kill in the last step can leave an empty file.
- A FAT32 disk refuses files over 4 GB.
- The studio settings are part of the store. Credentials and environment variables are not.

Checking every revision takes most of the time. On Linux, a store with 3,300 revisions of up to 300 parts
and 400 MB of files took 26 s to back up, 17 s to verify and 19 s to restore, with about 53 MB of memory.
