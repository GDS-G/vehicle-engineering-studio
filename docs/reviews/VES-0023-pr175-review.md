# Review of PR 175: doors, hood and trunk lid as parts

Task VES-0023, independent Claude review. PR 175, head `c6748ad0a3d736c5a1ae2e766a3f0b423fec58de`, base `claude/generators/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: not passed** because of G175-1 to G175-3. The method itself holds: a car with hood, trunk lid and four doors was built and measured.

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
