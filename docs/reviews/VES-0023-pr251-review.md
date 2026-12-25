# Review of PR 251: rule S5 on faces that their triangles do not cover well

Task VES-0023, independent Claude review. PR 251, head `7f648f5e488bf37bc24cc656a157f10c4eab071f`,
base `67c8731055bcd8fe42629c7dd8480527c57cfefc` (`claude/generators/parent`). Earlier heads: `ed2a70c`, `e2f2230`, `8869c59`.

The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: PASS** once CI is green. One low finding is open. Two wrong "met" answers of earlier heads are closed.

## Findings

**N251-5, low, reproduced.** Next to a dent that the mesher misses, the shared volume can be three times too large: 1,748 mm3
where the exact surface and the kernel give 573. The lines win because they find more. The verdict, "not met", is right.

## Closed

- **N251-1, high, at `ed2a70c`.** Where the mesher missed a bump, small balls held the surface, but the depth that can hide from
  the lines was taken from them. With an empty cut of the kernel, S5 said "met" for 612 mm3 and 6.7 mm of depth. Now not checked.
- **N251-2, low.** Missing triangles inside a closed edge within a face counted as covered. They are seen now.
- **N251-3, medium, older than this pull request.** The tight box of the CAD library cuts off narrow bumps, 6 of 63 here, and S5
  skipped the pair. They are found now, up to the depth and width that the answer names.
- **N251-4, high, at `8869c59`.** The box taken instead was too small on tilted rings. S5 said "met" for a ring and a plate that
  share about 7,700 mm3. The box is now proven, or endless where nothing is proven. Four rings are found.
- **D247-1, low.** A reason of 2,000 characters no longer ends the check without a report.

## What held

- **Balls and holes.** 225 random faces, whole, cut, mirrored and scaled, with 0 to 100% of their triangles called unclear: each
  sampled place is held (at `ed2a70c`). 1,000 patches of triangles taken away were all seen as holes. Lines in portions give the
  same answer as in one go, for 60 pairs (both also at `e2f2230`).
- **Bumps and dents.** 83 random skins at `e2f2230`, more at the two later heads, each with and without the kernel's cut, against
  the exact surface: no wrong "met" beyond the limit the answer names, and no wrong "not met".
- **Plain shapes.** 244 random pairs at `e2f2230`: none wrong, volumes 0.88 to 1.06 of the truth.
- **The box.** 250 tilted round shapes and 290 revolved, extruded and offset faces, moved, mirrored, scaled and cut: no point lies
  outside. The spline form of the kernel is exact at all sampled points.
- **Tests.** 205 rule tests pass and Ruff is clean.

## Not covered

A bump between the places where the distance is measured can be missed; the answer says so. Real parts were not available.
`_box` in `src/ves/generators/measure.py` still uses the tight box.
