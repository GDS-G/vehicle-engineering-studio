# Review of PR 236: depth image, light direction and missing parts

Task VES-0023, independent Claude review. PR 236, head `0940c18f757622feb0924e2763111a275ae26443`, base `3e2c6bd`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: PASS** once CI is green. No findings. B231-1 is closed.

**What held**

- An own projection of the mesh agrees with the depth image in 41 random scenes: up to three turned parts, down to 0.8 mm thick, up to 9 m from the
  origin, six scales. Of 5.9 million pixels no depth is wrong. Depth image and mask cover the same pixels.
- No correct view was refused. With one part hidden from the worker, all 56 views in which it should be in sight were caught.
- For six light directions each face has the stated brightness. A direction of zeros, of two or four numbers, or not a number is refused.
- A generated car of seven parts passes in five views at 2 mm per pixel in 11 s.
- 120 mesh tests pass on Linux with Blender 4.5.9, 1 is skipped because the glTF validator is not installed here.

**Not covered**

- Windows, except by CI.
