# Review of PR 242: fewer doubts and better places for shared volume

Task VES-0023, independent Claude review. PR 242, head `e8f3f6c075ffb60162d1632aa8dbea796186ce90`, base `739e16b`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict at `e8f3f6c`: not passed yet** because of P242-1.

**Findings**

- **P242-1, high, new, reproduced: a large place is dropped when only a small one is confirmed by the solids.** A hollow ball and a box share 34,273 and
  7.8 mm3. With an empty cut of the kernel S5 says "met" with 9.0; the base says "not checked". With a working cut 23 mm3 were reported instead
  of 33,134. The place asked is the middle of the thickest stretch, which in a hollow round sheet lies on its inner surface: not confirmed in 113 of
  160 random pairs of a hollow ball and a box.

**What held**

- P239-1 and P239-2 are closed: a ring in its groove is "met", and two equal places are both named when the cut finds one. The author has since seen
  P239-2 on a car, so it does occur in nature.
- 1,055 random pairs with both looks or with lines alone, and 163 on triangles made much coarser: no overlap over 40 mm3 was "met". Volumes by lines
  alone are 0.82 to 1.05 of the true ones, 0.67 to 1.07 on the coarse triangles.
- 300 random free surfaces, rational, periodic, trimmed or with repeated knots: the balls around them held each one.
- The rear door of a generated car: "met" in its place, "not met" in all six positions that overlap.
- 120 rule tests pass on Linux. None of them has two places of which one is not confirmed.

**Not covered**

- Windows, except by CI. The real parts.
