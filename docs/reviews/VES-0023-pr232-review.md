# Review of PR 232: where the build rules have to look on a generated vehicle

Task VES-0023, independent Claude review. PR 232, head `32e706a383ce44df54624daba5cd08799d05b072`, base `5431c74`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict at `32e706a`: not passed yet** because of P232-1. **At `5d94fb9`: PASS** once CI is green, see the retest below.

**Findings**, reproduced

- **P232-1, medium: a rule is "met" although a seam was not looked at.** A place that the generator leaves out is named with its reason only in
  `report.json`. The rule check reads `subject.json`, which says nothing about it. With one of five seams stated, S1 and S2 are "met" for the car.
- **G232-2, medium, older than this change: the gap at the top of the front doors is too narrow** where the skin leans over to the roof. The new
  places brought it to light on the car of the author's own test. S1 reports 1.65 mm over 311 mm at (215, 676, 1309), and the kernel measures 1.91 mm
  from the body to the door; the limit is 2.5 mm. The generator's own check looks at 37 places and says 2.8 to 3.1 mm. S2 reports kinks of 8.0 and
  5.8 degrees on the same edge, which looks like G222-2.
- Small, by reading: a planned panel that has no measured part gets neither a place nor an entry among those left out. The build itself fails then.

**What held**

- A real build with four doors and a hood finds eight places: five seams, the front edge of the roof and both door pillars. S1, S2, S5, B5 and B7
  are "met". Slope, ledge and trunk opening are left out with the reason, and their rules are "not checked".
- A hole of 8 mm through the left door pillar: B7 is "not met", at the right place.
- A front door moved back by 1.2 mm: S1 is "not met" at the seam of the rear door, 1.74 mm over a length of 580 mm. The seam of the moved door is
  "not checked", because the door left the box in which its skin is looked for.
- A second car with a trunk lid finds ten places. A bar that ends 17 mm above the depth of the trunk opening: B6 is "not met", at the bar. A bar
  below that depth: B6 stays "met".
- 390 generator tests without CAD pass on Linux, and the test that builds a car with doors, hood and trunk lid.

**Not covered**

- Windows, except by CI. Real drawings.

## Retest at `5d94fb9de041eb371d7505ab0f869697bcb14ed1`

- **P232-1 is closed.** A seam whose skin leans too far is stated with all its faces. A panel whose skin turns down by 60 degrees then gives
  "not checked" for S1 and S2; at 30 degrees S1 is "met". If a seam or a pillar is not known, all places of that kind are left out.
- The 8 tests of `test_places` without CAD pass. In the source only `places.py` differs from `32e706a`; the car was not built again.
