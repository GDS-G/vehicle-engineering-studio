# Review of PR 127: beads, closed smooth outlines, volume

Task VES-0023, independent Claude review. PR 127 (VES-0022), head `5b09364e46cf5b207528d82f6d97e87703cebc47`, base `claude/cad/parent`.
The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: not passed.** The new volume measurement is 37% wrong on a car body, and a test in CI fails for it.

## Findings

- **K127-1, high.** `_properties` divides the whole body at its creases and integrates the result. For the body of
  `test_build.py` `traced-doors` (122 faces) this gives 246,051,499 mm³. The old way gives 390,361,847 mm³, and a
  separate fine mesh agrees with the old one within 0.004%. Area is 4% off and the centre 1097 mm. The divided body
  is not valid, but `Status(FAIL)` is false. The CI failure `volume_relative deviates by 0.587` was repeated here.
  - What works in the reviewer's tests: divide each face alone, put all results in one compound, integrate it once.
    Six shapes agree with fine meshes: volume within 5e-5, area 4e-5, centre 0.014 mm; 14 s for a car body.
  - Summing single faces does not work, because the kernel takes another reference point for each.
- **The fault behind the change is real, and larger than stated.** The old volume of plates with closed smooth
  outlines was up to 62% off (60 points with strong waves), not 2.6%. Until a fix is in main, do not rely on
  volume, area or centre of mass of such parts. Shapes are not affected.
- **K127-2, medium.** A bead with a 90 degree bend and legs of 250 or 400 mm ends in `ValueError: max() iterable
  argument is empty` (4 of 4). The grid of `_round_places` finds no place on a narrow bent face. Legs of 100 and
  150 mm work.
- **K127-3, low.** Lines across a soft crease are often refused as "off the skin by 0.0003 mm", because the limit is
  0.0002 mm. One outline that crosses itself ends in `StdFail_NotDone` instead of the known reason.

## What was checked and is right

- About 45 random beads measured by rays on five kinds of skin: height inside the top right to 0.00001 mm, nothing
  moved beside the bead, walls at the stated angle within 0.05 mm.
- 14 planted errors with the general cut check switched off (0.01 mm too low or high, 0.1 mm sideways, 0.1% too
  small, 20 mm missing): all refused.
- 45 gently bowed spline beads and 30 with a 60 degree bend: all built.
- 400 random closed splines: the check for self-crossing agrees with an own dense test in every case.

Not checked: beads that run to the edge of a part, two beads side by side.
