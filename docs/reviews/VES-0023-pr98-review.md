# Review of PR 98: the form for the vehicle sizes

Task VES-0023, independent Claude review. PR 98 (VES-0035), head `6037dcb58b10c53bd2937bca823fb3938c061a09`, base
`claude/desktop/parent`. The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: changes needed.** D98-1 and D98-2 (medium), D98-3 and D98-4 (low).

## What holds

- `specProblems` against `VehicleSpec` on 40,000 random entries with values at the limits: the same verdict every time. What the form
  sends keeps every value. One rule of the service lies outside `VehicleSpec`, see D98-4.
- A written size is never replaced or offered for replacement, as the owner decided. Traced sizes are offered only for empty fields.
- Somebody else's change is noticed before and after a refused save, and their sizes stay with "Put my changes on them".
- After a good save with a failed refresh, the form shows the new size, and the next edit reaches the project.
- 44 unit tests pass. The author's browser tests were left to CI, which was still running.

## D98-1, medium: no sizes can be saved after a rollback to before the first ones

The service keeps the vehicle ID of a project for good. If somebody rolls back to a revision without sizes, `vehicle_spec` is empty,
and the form makes a new ID. Every save is then refused with "A vehicle ID cannot be replaced", also after the window is opened
again. The person cannot solve this in the form. Reproduced: set sizes by command, roll back to revision 0, **Set sizes**, save.

## D98-2, medium: the source of somebody else's sizes is lost

**Put my changes on them** treats the source as one text, and mine wins as a whole. **Use** adds a sentence there, so it often counts as
changed. Reproduced: they added a width and "Width from data sheet 7.", I had used the calculated rear overhang. Saved were their width
and "Test Rear overhang calculated from the other lengths." Their source is gone without a word, while the runbook says that their
other changes are kept.

## D98-3, low: a value that was put back is changed again

Track 1400 in the project. I type 1500, and both the answer and the refresh are lost. I put 1400 back and change the height. The next
save is refused, finds my own 1500 in the project, and turns the track in the form into 1500. Saving again stores 1500. The own save
becomes the new base, but 1400 equals the old base and so counts as unchanged.

## D98-4, low: one rule of the service is missing in the form

Length 4000, wheelbase 3000, front overhang 1200, rear overhang unknown: the form allows the save, and the service answers "Wheelbase
and known overhang leave no length" (`service.py`, `_candidate`). Nothing wrong is stored, but the message does not stand at its field.

## Not covered

A real vehicle, the real desktop window, macOS.

## Retest at `ebee756401e54d3a27b3f82d1d888399b7ef184d`

D98-1 (also with 522 revisions), D98-2 and D98-4 closed. D98-3 was closed for sizes but not for the source text: after a lost save
the text that this window had sent was stored twice, or came back although it had been put back.

## Retest at `1ccbabebc9f7c5ce701f0880696bebe0e9bdeffa`

**Verdict: PASS.** All findings closed. 47 unit tests pass here, and ten source-text cases of my own give the expected text. CI is green.
Not run again in the browser at this head.

For the time when schema 1.4 (PR 101) is in the same branch: `toCommand` sends version 1.1, so sizes of a project with construction,
body type, separate tracks or a rounded length are refused. The form also asks for a reason for `track_mm` when both separate tracks
are known, allows a length difference of 0.01 mm where the service allows 1 mm, and `sameSpec` ignores the new fields.
