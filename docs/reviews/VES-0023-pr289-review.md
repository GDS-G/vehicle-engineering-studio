# Review of PR 289: a new version installed over an older one

Task VES-0023, independent Claude review. PR 289, head `6ba8f66e843f70dd5639e98d4cdba4268477d227`, base
`39ab016b9bd6db2547c49c066a0a30e8d28ef784`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass, once CI is green on Linux and Windows.**

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| U289-1 | low | open, by reading | After uninstalling, only the existence of the database is checked. An emptied one would pass there. |

## What held

- **Rights:** `actions: read` stands in the new job only. The log of the run shows the same.
- **Inputs:** run IDs and SHA-256 are passed as variables, never as script text, and must fit a strict pattern. The hash is compared before
  an installer starts.
- **A loss is red.** The comparison was taken out of the script and tried with 12 changes: a project, a revision, a drawing or a build gone,
  one number changed, a list shorter or longer, a value emptied. All fail. Only additions pass, as meant.
- **Windows run 51850727692** on this head passed every step with two real installers: older version, project, new version over it, a second
  build, uninstalling. An earlier run failed at the comparison, because the page was not loaded yet, and the job went red.

## Not covered

- Uninstalling with **Delete the application data** ticked. The test uninstalls without a window.
