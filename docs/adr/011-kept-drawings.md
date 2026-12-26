# ADR-011: Kept drawings, settings and disk space

Status: implemented for VES-0036; independent review pending. The owner chose the default, the second
choice and the access for AI clients on 24 December 2026.

## What is kept

- A project can keep the drawings that a person traces, so that nobody has to load them again.
- They are working material of the project and not part of a revision. A revision never changes, so a
  drawing inside one could never be removed. Outlines still store only the digest and the place.
- PNG, JPEG and WebP, at most 64 MiB. The original bytes are in `drawings/<project ID>/<digest>` below
  the data folder. The file name is stored for display only and is never used as a path.
- The service recognises the type by the first bytes and never decodes a picture.
- A view (front, rear, left, right, top, under) holds one drawing with its scale and position. Two views
  may use the same drawing. Another drawing in the view does not delete the first one.
- No drawing is kept while the data folder lies inside a Git checkout, so that none can be published
  by mistake.

## When a drawing is kept

`keep_drawings` is one setting for the whole studio:

- `on_load`, the default: as soon as a person loads it.
- `on_request`: only when the person asks for it. Until then nothing of it reaches the service.

The service stores the setting and the window acts on it. A change deletes nothing.

## In use, placed, recent, unused

- `in_use`: an outline of **any** saved revision names the drawing. A rollback can bring such an outline
  back. If a revision cannot be read, all drawings of the project count as in use.
- `placed`: it lies in a view, but nothing is traced from it yet. It stays, however long that takes.
- `recent`: neither of them, but added or taken out of a view in the last 24 hours. This protects a person
  who has just changed something by mistake.
- `unused`: none of these.

## Who can do what

| | Studio window (REST) | AI client (MCP) | Command line |
|---|---|---|---|
| Read and change `keep_drawings`, read the storage report | yes | yes | yes |
| Size, dates, digest and use of a drawing | yes | yes | yes |
| Name, views and outlines of a drawing | yes | only if shared | only if shared |
| See the picture | yes | only if shared, up to 5 MiB | no |
| See a picture of a finished build | the model itself | only if shared | no |
| Delete unused drawings | yes | yes | yes |
| Delete a drawing in use or placed | after confirming | no | with `--in-use` |
| Delete files of failed or cancelled jobs | yes | older than 24 hours | yes |
| Share the drawings of a project with AI clients | yes | no | no |

A picture of a finished build shows what the drawings show, so the same switch counts for it, and each one
that an AI client reads is recorded. It is drawn from the model and never contains the drawing. For a concern, its
place or its line of the design is marked.

Sharing is off for every project at first. A picture that an AI client reads goes to the company that
runs that AI, and the window says so beside the switch.

The switch covers the tools of VES only. An AI client that may run commands on the same computer, or
that has the token of the REST service, can read the files or set the switch itself.

## Saving and deleting safely

- The record comes before the file, so that a crash leaves no file that the store does not know. An
  upload goes to a temporary file. It is checked and gets its final name under the write lock.
- The token is checked before the first byte of the picture is read.
- Deleting marks the record, deletes the file, then removes the record. If another program holds the
  file, `delete_pending` is true and the next start tries again.
- A record whose project ID is not a UUID never leads to a file. A restore drops records of unknown projects
  and of deletions that did not finish.
- SQLite overwrites what is deleted (`secure_delete`), so the name of a deleted drawing does not stay in the
  store or in a backup.
- A start also removes uploads that stopped more than 24 hours ago. It touches only files of drawings
  that the store knows.
- Each view has a version that never comes back, so two windows cannot overwrite each other.

## Store

The tables `settings`, `drawings` and `drawing_views` belong to store version 3, like `revision_log`:
opening a store adds them and older builds ignore them.

A backup contains the drawings and says how many; see docs/runbooks/backup.md. Only then it has format
version 2, which older builds refuse with a clear message. `--without-drawings` leaves them out. A
restore turns sharing with AI clients off, and it refuses to put drawings into a Git checkout. An older
build that makes a backup leaves the pictures out without a word; a newer build then names them as lost.

## Limits

- The list compares only the size of a file. Reading the picture checks its digest.
- Deleting is final on this computer, but earlier backups still hold the drawing.
