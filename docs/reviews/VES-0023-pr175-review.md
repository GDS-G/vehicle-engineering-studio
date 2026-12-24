# Review of PR 175: doors, hood and trunk lid as parts

Task VES-0023, independent Claude review. PR 175, head `c6748ad0a3d736c5a1ae2e766a3f0b423fec58de`, base `claude/generators/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: not passed** at `c6748ad` (G175-1 to G175-3), at `822d946` (G175-5) and at `1e7bbef` (G175-6).
**At `267f5e4`: PASS** once CI is green.

**Findings**

- **G175-1, medium: a panel line can replace the body or the frame.** Parts are named after the line, and `plan` stores each recipe under that name. A hood
  whose line is called `body` or `frame` takes the place of that part. In the build the body was 1,232 mm long, and `openings` and widths were reported
  as failed, but nothing said why. A hood called `front-door-left` replaces the left front door without any concern. Names must be unique, or the line
  must be left out with a reason.
- **G175-2, medium: a sliver of body between two doors is reported as good.** Two people or two passes rarely trace the shared edge of two doors in the same
  place. With the lines 4 mm apart, the body keeps a strip 1.05 mm wide between the doors over the full depth of its wall; with 8 mm it is 5.05 mm. Both
  builds pass without a concern, because each door has its 3 mm gap to that strip. At 0 mm the result is right, and at 2 mm the gap of 5 mm is listed.
  Wanted: near lines count as one, or the strip is a concern.
- **G175-3, medium: the body is called too narrow when a door has the widest place.** `body_width` is measured on the body without its panels. With a rear
  door that reaches over the wheel arch the check failed with 1,805.8 mm instead of 1,810, and the body failed with it. The doors reach 905.0 mm on both
  sides, so the car has exactly 1,810 mm. On real cars the widest place often lies on a door. The same can happen to length and height with a hood.
- **G175-4, low: the measured places miss the corners.** At the upper front corner of the front door the visible gap goes from 2.67 to 3.64 mm, and the
  inner edge of the sheet is 1.91 mm from the body. The report says 2.9 to 3.1 mm for 36 of 36 places.

**What held**

- The full car: all eight parts are single solids, no pair shares volume, and the gap at the edges of hood, trunk lid and rear door is 2.8 to 3.0 mm. This was
  measured on the exported STEP files with the reviewer's own script.
- `_parts_gap` agrees with the exact distance and with the shared volume for 700 random pairs of solids, also hollow and nested ones.
- Two doors that overlap by 30 mm: overlap and uneven gap are both reported.
- Without a look at the built skin, the front door gets a gap of 1.9 mm and a step of 0.8 mm, and both are named. So the silent fallback in `looked`
  does not hide a result.
- Lines drawn clockwise, half a hood that ends on the centre plane, a door past the sill, a panel inside another and a line that crosses itself are
  handled or refused with a reason.
- 280 generator tests pass here.

**Not covered:** real drawings, tilted side views together with panels, and the desktop view of the new parts.

## Retest at `822d94680992d2c3eaf51c780e37c08fe21aa18c`

**Not passed yet** because of G175-5.

- G175-1 closed: a line called `body`, `frame` or like another part gets a name of its own, and the build passes.
- G175-2 closed for lines with room between them: 4 and 8 mm apart they become one line, and the builds pass.
- G175-3 closed: a rear door over the wheel arch no longer makes the body too narrow. G175-4 is good enough.
- **G175-5, medium: door lines that overlap by up to 12 mm are not joined, although the report says that they share the line in the middle.** With an overlap
  of 2 mm the gap between the doors is 1.1 to 1.9 mm. With 4 and 8 mm it falls to 0.1 mm and the doors share volume. The build fails with these measures, so
  nothing wrong passes, but the sentence in the report is false. The corners of one line lie on the top and bottom edge of the other, so the nearest distance
  is 0 and nothing moves. With more points along the edge only the last millimetre at the corners stays (155 of 160 random pairs).
- 480 random pairs of lines with room between them: no crossing. The new line is at most 0.8 mm off the middle, 1.7 mm with rough points.
- Not run: the generator tests at this head.

## Retest at `1e7bbef0e83cf45977213f44fd7e258795179159`

**Not passed** because of G175-6. G175-5 is closed: exact lines up to 8 mm apart or overlapping are all joined, with less than 0.5 mm left.

- **G175-6, high: joining two door lines often stops the build of the whole car.** The shared edge of the rear door was moved by up to 8 mm and its points by 1 to
  3 mm, as in tracing by hand. In 60 random cases 24 ended with a panel line that crosses itself (`invalid_recipe`), 14 with a division by zero in
  `panels.places`, and 22 were fine. Two of them were built, and both builds stopped with an exception and without any part.
  - At `822d946` the same test gives 24, 6 and 30. The reviewer missed it there, because the lines of that retest were only shifted.
  - Causes: joined lines can hold the same point twice, and points stay nearer to a moved corner than the 1.5 mm by which the line is set back.
  - Wanted: very near points are dropped after joining. If a line still crosses itself, the drawn lines stay and the report names it.
- What held: the car with all panels builds, all eight parts pass and no check fails. No line changes its direction.
- The generator tests were not finished when this was written: less than half had run, without a failure. They do not cover G175-6.

## Retest at `267f5e4ec4fc5860c2d0fe5b7e1569e761761bd2`

**PASS** once CI is green. G175-6 is closed.

- The 60 door pairs of which 38 stopped the build before: none stops. The two cars that were built before without a result now pass with every part.
  On the finished parts of one the gap at the edges is 2.1 to 3.6 mm, and no parts share volume.
- 80 cars with all four panels traced roughly (a point every 15 to 400 mm, 0.5 to 3 mm noise, doors up to 11 mm apart or overlapping): none stops.
- **G175-7, low: joined lines that still overlap are not named by the plan.** In 6 of 45 rough cars the shared line is 14 to 20 mm apart in places. Five are
  named as a narrow strip. The sixth overlaps by 14 mm, and the plan says that the doors share the line. Its build names the overlap and the uneven gaps.
- **G175-8, low: leaving out short edges adds up.** A densely traced corner with a radius of 19 mm moved by up to 2.5 mm.
- The generator tests had run to 42 % without a failure when this was written.
