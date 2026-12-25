# Review of PR 241: gaps with a crease across them, areas of simple faces

Task VES-0023, independent Claude review. PR 241, head `a0aeb068ef1fe33b03cb3a25ed264874d2775c75`, base `477485a`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict at `a0aeb06`: not passed yet** because of K241-1.

**Findings**

- **K241-1, medium, new, reproduced: a flaw in the visible edge that ends above the measured depth is not reported any more.** A scoop of 0.2 to 2 mm,
  1 to 4.5 mm high, in the edge of a flat door with a depth of 5 mm: 12 of 12 without a fault. At the base all 12 were faults. Rule S2 uses this reading.
- **K241-2, low, new, reproduced: a kink that is followed by a tight curve back is reported too small.** 6 degrees give 1.9, at a skin of 45 degrees 1.0;
  5.1 degrees with a curve of 5 mm there give no fault. 9 of 70 random outlines lost their fault this way, all less than 0.03 mm deep.

**What held**

- K237-1 is closed by the author's test of the steep spike.
- Dents of 0.12 to 1 mm, bumps, V shapes and steps through the whole wall, on flat, leaning and round skins and with draft: all that could be built
  still have a fault, some with a smaller depth than before.
- Volumes: 75 random cylinders, cones, tubes and blocks, each cut by a wavy sheet and placed anywhere. Both halves together are the whole within 3e-9,
  the middle within 0.000001 mm. The area of 25 cut cylinder walls is right within 7e-9. No face of 416 fell back to the old way.
- CAD tests on Linux: 352 passed.

**Not covered**

- Windows, except by CI. The real parts.
