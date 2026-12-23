# Manual recovery of a damaged version 1 or 2 store

Written for VES-0005 on 23 December 2026 UTC, after the owner accepted manual recovery. Tested on synthetic
stores with PR 11 at `0b6ea4f`. It is not yet part of the operator runbook.

Use this when an upgrade stops with `revision_corrupt`. The message names the project and the revision or receipt.
Version 1 and 2 stores hold each revision twice: in `revisions`, and inside the receipt of the command that made
it. One good copy can replace the other.

## Steps

1. Stop every VES process. Copy the whole data directory, and work only on the copy.
2. If a revision is damaged or missing, run the script below on the copy.
3. Open the copy with the new build. If another record is damaged, the error names it. Repeat step 2.
4. Compare the projects with what you expect. Then replace the original directory, and keep the damaged one.

```python
import json, sqlite3, sys
from ves.contracts import Snapshot

store, project, revision = sys.argv[1], sys.argv[2], int(sys.argv[3])
db = sqlite3.connect(store)
found = None
for (text,) in db.execute("SELECT result FROM receipts WHERE project_id=?", (project,)):
    try:
        result = json.loads(text)
        if result["new_revision"] == revision:
            found = Snapshot.model_validate(result["snapshot"])
    except (ValueError, KeyError, TypeError):
        continue  # A damaged receipt cannot help.
if not found or (str(found.project_id), found.revision) != (project, revision):
    sys.exit("No good copy of this revision was found. Nothing was changed.")
with db:
    db.execute("DELETE FROM revisions WHERE project_id=? AND revision=?", (project, revision))
    db.execute(
        "INSERT INTO revisions(project_id,revision,snapshot) VALUES(?,?,?)",
        (project, revision, found.model_dump_json()),
    )
print("Revision restored from its receipt.")
```

Run it as `python recover.py <copy>/projects.sqlite <project-uuid> <revision>` with the new build's Python.

## Results

| Damage | Recovered? |
| --- | --- |
| An old or the latest revision is broken or missing | Yes. All 242 revisions rebuilt from receipts in two test projects matched the originals byte for byte |
| A receipt is broken | Yes, by rebuilding it from its revision. This needs a hand-written edit, not the script above |
| Revision 0 is broken | Yes, with the same content. It has no receipt, so it was rebuilt by hand from revision 1 and the project row |
| Both copies of a revision are lost | No. Removing that project from the copy lets all others upgrade. Keep the original store for it |

## Limits

- After the upgrade, version 3 holds each revision **once**. This method then no longer works. The only other
  copy is a backup, so keep regular copies of the data directory while VES is stopped.
- A damaged database file that SQLite itself cannot read was not tested.
- Damage in real project data was not tested, because none exists yet.
