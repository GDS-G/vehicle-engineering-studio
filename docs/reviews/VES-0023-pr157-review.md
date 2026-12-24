# Review of PR 157: windows cut once, trunk open to the sill, exact places

Task VES-0023, independent Claude review. PR 157 (VES-0026), head `9350e0cc7933f0a5497a9c710a76f8c13d29b6bf`, base `claude/generators/parent`
at `742be10`. The reviewer shares a model with the author. Owner acceptance is open. The car is invented.

**Verdict: not passed** because of G157-1.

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
