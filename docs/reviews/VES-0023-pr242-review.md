# Review of PR 242: fewer doubts and better places for shared volume

Task VES-0023, independent Claude review. PR 242, head `e8f3f6c075ffb60162d1632aa8dbea796186ce90`, base `739e16b`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict at `e8f3f6c`: not passed yet** because of P242-1. **At `3d47d92`: PASS** once CI is green, see the retest below.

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

## Retest at `3d47d92`

PASS once CI is green. P242-1 is closed: the hollow ball and the box are "not met" with an empty cut too.

- 1,276 random pairs of balls, tubes, cones, bent sheets and boxes, hollow, thin and solid, with fresh solids for each call. The reference counts 3 million
  points with plain geometry, without the kernel. All 1,154 with more than about 30 mm3 are "not met", and all 95 without a shared volume are "met", with
  the kernel's cut and with an empty one. Of the other 27, 13 share 0.02 to 6.9 mm3 and are "met", 14 share 12.5 to 30 mm3 and are "not met"; the rule
  allows 10 mm3. The volume of the 1,154 is 0.82 to 1.1 of the true one, but once 135 instead of 79 mm3.
- Curved skins of 1 mm that lie 0.03 to 0.5 mm deep in each other are all "not met". The rear door of a generated car is judged right in 7 positions.
- 125 rule tests and the contract check pass on Linux.

A first repeat of the random pairs was wrong: the test itself cut the solids in a way that spoils them, and the rule then saw spoiled solids. A finding
that came from it was withdrawn. The program does not cut in this way, because it asks the kernel to leave its input alone.
