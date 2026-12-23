# ADR-008: Outlines in the project, schema 1.3

Status: implemented for VES-0034; independent review pending.

## Decisions

- The snapshot holds `outlines`: lines that a person traces in the studio. `src/ves/outline.py` owns
  the fields, their checks and the smooth line between the points. No other code repeats them.
- `define_outline` adds an outline, or replaces the one with the same `outline_id`.
  `remove_outline` deletes it. Slugs are unique in a project.
- An outline has no revision number of its own. The project revision keeps every earlier state, and
  `rollback` restores the outlines of the earlier revision.
- A project holds at most 128 outlines with 32,000 points together, because each revision stores
  all of them.
- A drawing is only named by its digest, with its place and scale. The picture and its file name are
  not stored, and the contract refuses both.
- An outline that breaks a rule of the project, such as a used slug, gives `invalid_outline`.

## Compatibility

`outlines` is left out of the snapshot until the first `define_outline`, so older projects open and
are saved as before. From then on the snapshot has version 1.3 and keeps the list, also when it is
empty. Older builds cannot open such a revision. Rolling back to an earlier revision also restores
its version.

A stored project is checked again whenever it is read. So a later rule must not refuse outlines that
an earlier build accepted.

## Privacy

An outline traced from a private drawing is private too. Do not commit such project stores or
backups to this public repository. Tests use invented shapes.
