# Review of PR 157: windows cut once, trunk open to the sill, exact places

Task VES-0023, independent Claude review. PR 157 (VES-0026), head `9350e0cc7933f0a5497a9c710a76f8c13d29b6bf`, base `claude/generators/parent`
at `742be10`. The reviewer shares a model with the author. Owner acceptance is open. The car is invented.

**Verdict at the first head: not passed** because of G157-1. **At `2edcd76`: not passed** because of G157-5. **At `bb62946`: PASS** once CI is green.

**Findings**

- **G157-1 (medium):** where the bar between trunk and tail opening is left out, the body is also cut beside the drawn opening, straight up from its
  widest place. With an opening 1200 mm wide below and 600 mm above, 270 mm of skin is missing on each side at a height of 780 mm. This was measured on
  the finished body. The result is `pass`, and the only number named is 40 mm.
- **G157-2 (low):** a bar that is left out is not listed as a concern of its own. It also happens with a strip of lamps 60 mm high across the tail,
  160 mm below the deck.
- **G157-3 (low):** a window drawn in two views is compared only sideways. An edge 60 to 100 mm further forward or back is not named.
- **G157-4 (low):** any opening above the foot of the glass counts as the window. With a small hole for a sensor in the front view, a windshield drawn
  from above is not cut. The result is then not a pass, but the sentence is wrong.

**What held**

- A half outline that ends 0 to 10 mm from the centre becomes one window. From 30 mm on it is two.
- Lamps, plates and narrow openings keep the bar. A roof light and a vent in front of the glass are not taken for the window.
- A rear window that is also drawn from above is cut once, with and without an open trunk.
- 237 generator tests pass here. Two more cars were built.

**Not covered:** real drawings.

## Retest at `2edcd7630fac1bd4cf18dbe9f682d206a285570f`

**Not passed** because of G157-5. G157-1 to G157-4 are closed.

- **G157-5 (medium):** the bar is not left out completely. The cut ends 60 mm in front of the rear edge of the trunk at the centre plane, but that
  edge is bowed and lies up to 104 mm further forward at the sides. A tongue of skin about 110 mm wide and up to 44 mm long stays on each side, open
  in front and behind. The result is `pass`. The first head had it too; the first review missed it.
- **G157-6 (low):** the height of the skin that is left out is measured at the centre. Below a sloping upper edge more is taken away at the sides:
  more than 300 mm in one case, and 161 mm is named.

**What held:** the opening that is narrow above, and the strip of lamps, keep the bar. Round corners, an arch, a notch and a hump in the upper edge
give the right cut. A sensor hole or an outline off the body no longer takes the place of the windshield. A window drawn twice is compared in both
directions: 20 mm further back is named as 26 mm, and the same line gives no concern. Two cars were built.

**Not covered:** the generator tests had not finished here; CI runs them.

## Retest at `bb62946f4aebdd3780991ec3de58dc1ab2a1bfcf`

**PASS** once CI is green. G157-5 and G157-6 are closed.

- The car with the joined trunk was built again. No skin stays above the tail opening on the finished body, in the places from 100 to 555 mm beside the
  centre, and the skin beside the opening is still there.
- With the rear edge of the trunk bowed by up to 120 mm, to both sides or to one, the cut ends in front of the edge. With 200 mm the bar stays,
  because it is longer than 250 mm there.
- The hexagon and the openings with a notch, a hump or a deep slope keep the bar. The concern names the greatest length, 176 mm in the fixture.
- 141 tests of the plan and the concerns pass here. The full set of 245 generator tests passed here at `2edcd76`.
