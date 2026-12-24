# ADR-008: Outlines in the project, schemas 1.3 and 1.6

Status: implemented for VES-0034; schema 1.6 for VES-0036, independent review pending.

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

## Schema 1.6

- A panel line may be closed. `panel` names its part: hood, trunk, front_door, rear_door, front_bumper,
  rear_bumper or other. Without a name it counts as other. Several lines for one panel and view are
  saved; the vehicle build reports them as a conflict.
- In the plan, front and rear view a panel line is the left half, open or closed. What ends on the
  centre plane goes on mirrored.
- A silhouette can come from the front or rear view: the left half, from bottom to top.
- `drawing.size_px` is the width and height of the picture as a program decodes it, upright by its
  orientation mark, before `quarter_turns`. These are the pixels that `mm_per_pixel` and
  `position_mm` mean.
- `drawing.tilt_degrees` says how far the drawing looks down, or up if it is below zero, and
  `tilt_error_degrees` how far off that may be. Missing means not known, never zero.

Only an outline that uses one of these needs 1.6. The fields are left out when they are not given.

## Compatibility

`outlines` is left out of the snapshot until the first `define_outline`, so older projects open and
are saved as before. From then on the snapshot has version 1.3 and keeps the list, also when it is
empty. Older builds cannot open such a revision. Rolling back to an earlier revision also restores
its version.

Builds before schema 1.6 could already save a front or rear silhouette, in a project of version 1.3 to
1.5. Such a project opens as it is, and its stored revisions do not change. The next save gives it 1.6.
This holds only if nothing else in it needs 1.6.
A command for such a silhouette that an older client sent as 1.3 and repeats after the update is refused
and not replayed. Nothing is saved twice.

A stored project is checked again whenever it is read. So a later rule must not refuse outlines that
an earlier build accepted.

## Privacy

An outline traced from a private drawing is private too. Do not commit such project stores or
backups to this public repository. Tests use invented shapes.
