# Review of PR 127: beads, closed smooth outlines, volume

Task VES-0023, independent Claude review. PR 127 (VES-0022), head `5b09364e46cf5b207528d82f6d97e87703cebc47`, base `claude/cad/parent`.
The reviewer shares a model with the author. Owner acceptance is open.

**Verdict at the first head: not passed.** The new volume measurement is 37% wrong on a car body, and a test in CI fails for it.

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

## Retest at `ac785200e1ecbae5b2e4513241acaba6de1d2f19`

**Verdict: not passed**, because of one new finding. K127-1 to K127-3 are closed.

- **K127-4, high.** The new guard compares the area with a mesh and refuses above 1%. On slim parts the mesh is too
  coarse, so correct parts are refused: a circle of radius 2.4 mm swept over 2.5 or 4 m, a round closed spline of radius
  5 mm over 500 to 4000 mm, an ellipse of 300 x 5 mm; 16 cases in all. Meshing a second time with a tenth of the
  deflection before refusing lets all 16 pass. One lost face with 1.1% or more of a car body's area is still
  refused.
- K127-1: volume within 5e-5, area 4e-5 and centre 0.014 mm of fine meshes on eight shapes, two car bodies and
  the traced-doors body among them.
- K127-2: 16 of 16 bends build, with legs up to 400 mm.
- K127-3: of 19 random beads refused before, 12 build and are right by rays, 4 get a radius that fits, 3 lie
  0.0015 to 0.0042 mm off the skin. That limit is accepted.
- The 14 planted errors are still refused. CI was still running at the time of this retest.

## Retest at `23edea587f884b69dd61cd5b9341ba2068f66915`

**Verdict: pass once CI is green.** K127-1 to K127-4 are closed.

- K127-4: all 74 tubes, rods, ellipses and strips are measured, the 16 refused before among them.
- Volumes, areas and centres of eight shapes agree with fine meshes as before. 16 bends build, and the 14 planted
  errors are refused.
- Faces or pieces taken away on purpose, on the traced-doors body, three wavy plates and a skin: every loss above 1% of
  the area is refused (28 of 28; the receipt says 22 by mistake).
- **K127-5, low, open.** A loss below 1% passes, and it can weigh more in the volume. One piece with 0.55% of the area
  of the traced-doors body made the volume 12.4% too small. The kernel was not seen to lose such a piece by
  itself. Comparing face by face should show it; that was not tested.
