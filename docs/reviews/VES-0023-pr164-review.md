# Review of PR 164: tilted side drawings

Task VES-0023, independent Claude review. PR 164, head `3c5b4189d1cbfca2d138e0e68affa243fc463158`, base `claude/generators/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict at the first head: not passed** because of G164-1 and G164-2. **At `ac36ff1`: PASS** once CI is green.

The reviewer made tilted drawings with a projection of its own (60 lines across, 60 levels) and measured the shortest distance between the corrected
and the true line.

**Findings**

- **G164-1, medium: errors above 10 mm that nobody lists.** The test car, but with an underside that rises by 0.12 over 700 mm at the tail: 16.1 mm off at
  3.5 degrees and 22.2 mm at 5 degrees. With 0.3 over 450 mm it is 23.8 mm at 5 degrees. On the unchanged test car it is 20.5, 22.0 and 24.1 mm at
  7.5, 8 and 9 degrees. `stretches` is empty in all these cases, so there is no concern. The two readings of the underside can agree and both be wrong.
- **G164-2, medium: a correction that fails loses the tilt or the car.** At 12 degrees a pass cannot read the line. The drawing is then used as it is,
  up to 120 mm off, `side_view_tilt` is empty and no concern names the tilt. At 10 degrees the corrected line has too many bends and the car is
  left out, although the same drawing without `tilt` can be planned. `ves.depth` reports tilts up to 15 degrees.
- **G164-3, low: the passes do not always settle.** At 5 degrees each further pass moves the line by 4.4 mm, at 7 degrees by 6.7 mm. Nothing says so.
- **G164-4, low: mixed drawings.** If only the silhouette has a `tilt`, the door openings end up 53 mm off at 3.5 degrees, without a concern.

**What held**

- Test car, 2 to 7 degrees and -3.5 degrees: up to 7 degrees every place more than 10 mm off is listed. A stated angle that is 0.3 degrees off is fine.
- The front view gives the height if none is written, and a tilted front view is named.
- Cars without a tilt: one line gets two more points, and planning takes as long as before. A tilted car takes 20 s of processor time instead of 1.2 s.
- 256 generator tests pass here, CAD builds included.

**Not covered:** real drawings, and the effect of the smoothing on narrow details.

## Retest at `ac36ff1bdf6c64fff4a799c72b869169f5c2cda5`

G164-1 to G164-4 are closed.

- **G164-1:** the test car at 2 to 15 degrees (both ways at 3.5 and 12) and seven other undersides at 3.5 and 5 degrees. Every place more than 10 mm off
  lies in a listed stretch or, from 12 degrees on, under `tilt-unfinished`. The amounts given are larger than the errors measured.
- **G164-2:** all these cars can be planned, and the tilt is always named.
- **G164-3:** where the steps do not settle, `tilt-unfinished` says how far heights can still be off.
- **G164-4:** `tilt-alone` names the side lines without a tilt in all three mixes tried.
- A stated angle that is 0.3 or 0.6 degrees wrong leaves nothing above 10 mm.
- With the CAD kernel of PR 170 the car at 10 degrees is built as one body. All of 2,000 points around its openings are on the right side.
  Per the author, the kernel before it refuses the body from 7 degrees on.
- 263 generator tests pass here. Planning takes 6 s of processor time at 3.5 degrees, 22 s at 10 and 71 s at 15.
