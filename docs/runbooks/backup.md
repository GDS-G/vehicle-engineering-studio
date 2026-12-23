# Back up and restore

Work M12-02-a / VES-0024. A damaged revision can only come back from a backup, because each revision is
stored once. Make backups regularly, keep more than one, and keep them on another disk.

## Commands

```powershell
uv run ves --data-dir Build/projects backup E:/ves/2026-12-23.zip
uv run ves verify-backup E:/ves/2026-12-23.zip
uv run ves restore E:/ves/2026-12-23.zip Build/projects-restored
uv run ves --data-dir Build/projects-restored list-projects
```

VES can keep running and saving during `backup`. The backup holds the store as it was at one moment near
the start. Each command prints a JSON result and exits 0, or prints a JSON error to stderr and exits 1.

| | `backup` | `verify-backup` | `restore` |
| --- | --- | --- | --- |
| Writes | One new file | Nothing permanent | One new or empty folder |
| Refuses | An existing file, or a place inside the data directory | | A folder with files in it, or a place inside an existing store |
| Free space | Up to twice the store, beside the new file | Size of the database, in the temporary folder | Size of the store, beside the new folder |

The folder that will hold the new file or folder must exist. `restore` never uses `--data-dir`.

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
| `projects.sqlite` | All projects, revisions, receipts and jobs |
| `artifacts/<SHA-256>` | Each file that a part revision or a job refers to |
| `manifest.json` | Versions, counts, known damage, and the size and SHA-256 of every file |

Not included: files that nothing refers to, work folders of running jobs, and upgrade backups named
`projects.v<version>.backup.sqlite`.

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
- Settings, credentials and environment variables are not part of a store.

Checking every revision takes most of the time. On Linux, a store with 3,300 revisions of up to 300 parts
and 400 MB of files took 26 s to back up, 17 s to verify and 19 s to restore, with about 53 MB of memory.
