# Review of PR 292: a button that backs up all projects

Task VES-0023, independent Claude review. PR 292, first head `9e8e8db82486a190fbc82c233b77983369d3e458`, second head
`90e773f436078f21514e90214e8787f4800a76c4`.
The reviewer shares a model with the author. Owner acceptance is open. All data are invented.

**Verdict: pass.** Merged with green CI. The first head needed changes.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| U292-1 | medium | closed | A backup that failed after the person opened a project or closed the settings was shown nowhere. Reproduced on the first head. |
| U292-2 | low | closed | The Windows dialog can offer to replace a file, which the backup refuses. The refusal now asks for another name. |

## What held

- The second head keeps the state outside the panel. A note says in every view how the backup ended, and the button stays off meanwhile.
  Both cases of the reviewer are a test now, and it passes.
- The page can only suggest a plain name. The dialog decides the place.
- The backup command, run as the shell runs it: a good store, an existing target, a target inside the store, a missing folder and a damaged
  store each give the right result and error, and leave no partial file.
- 5 browser tests of the backup and 75 unit tests passed on the second head. `rfd` is the only new library.
- CI on Windows, first head: the real dialog took a path, and the backup was verified.

## Not covered

- A full disk and a large store in the real window.
