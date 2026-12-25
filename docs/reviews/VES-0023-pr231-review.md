# Review of PR 231: orthographic views at a stated scale

Task VES-0023, independent Claude review. PR 231, head `356c55ac1de5fc6893814efc16327c038f21d397`, base `95febf5`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: PASS** once CI is green, with one low finding. M19-1 and B32-2 are closed.

**Findings**, reproduced

- **B231-1, low: a view with a part missing passes.** The checks look at the pixels that are drawn and at a mask that is too large, not at one that
  is too small. With a worker that leaves out the second of two parts, the mask ends 400 mm short of the mesh, and the report says "pass" without a
  finding. No input was found that causes this by itself. Remedy: also compare the mask with the mesh bounds from the inside.
- Small: next to the outline of large round shapes single pixels are marked as creases, up to 97 on a ball of 500 mm radius at 1 mm per pixel. The
  runbook speaks of curves of a few pixels only.

**What held**

- An own projection of the mesh agrees with the mask in 59 random scenes: up to three turned parts, up to 20 m from the origin, five scales, two
  views each. Of 29 million pixels none differs, apart from those whose centre lies within 0.02 pixels of a triangle's side.
- No ball, cone, ring, turned cylinder, loft or rounded box shows a step that is not there.
- Door gaps of 3 mm are drawn on both sides at 1, 2 and 3 mm per pixel. One of 2 mm can lose a side at 3 mm per pixel.
- A step of 3 mm on a face turned by up to 75 degrees is drawn.
- 114 mesh tests pass on Linux with Blender 4.5.9, 1 is skipped because the glTF validator is not installed here.

**Not covered**

- Windows, except by CI. A whole vehicle, and the time it takes.
