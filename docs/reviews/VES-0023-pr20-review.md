# VES-0023 review: PR 20, CAD Boolean fix

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. PR 20 was not edited.

Reviewed: VES-0022 at `561584361b57cfce88f92ccef1b01bfacc7d9c94`, base `claude/cad/parent` at
`ad83a52555bf610d08c04497fbb947a71c9a92df`.

**Verdict at this head: changes requested, both small. The retest below passes.** The fix works: C23-1 and C23-2 did not come back in any test. K20-1 should
be closed before the merge, because it leaves a gap in the new check. K20-2 is low.

## What was tested, on Linux

- **The 11 reported recipes, through the full worker:** the five wrong ring results are refused with
  `boolean_mismatch`. Five of the six refused cuts now give the right volume, and the sixth (13_1) is refused.
- **New random recipes:** 477 cases with new seeds and eight shape types: random sizes, tools of 2 to 30% of the size
  of parts up to 400 mm, and pairs of equal shapes. True volumes came from formulas and sampling without the kernel.
  **No wrong shape was accepted.** No correct result was refused with `boolean_mismatch`: all 7 of those were wrong
  in the kernel.
- **Control:** the same generator and seeds caught the old kernel accepting 10 wrong shapes in 214 cases of equal
  shapes, so the test can find this fault.
- **Other tests:** 141 CAD, 90 Blender and 205 remaining tests pass. Lint, format, contracts and the coordination
  check pass. GitHub CI passes on Linux and Windows, with the native window.
- **Time:** 32 separate hole tools in one cut took 3.2 s. The slowest pair of equal curved shapes took 17 s with four
  runs at once, sometimes counting repeated builds. The limit is 120 s.

## K20-1, medium: stray material outside the inputs is not noticed

Sample points come only from the inputs' bounds and faces, never from the result. Extra material elsewhere passes,
whatever its size. The runbook says only regions under about 1% of an input's bounds can pass.

To repeat it, call `_check_boolean` with 10 mm boxes `a` at the origin and `b` 5 mm along X, and add an 8 mm box
at X 40 to the correct result. Union, cut and intersect all accept it. The kernel was not seen to do this by itself;
the fault was planted.

**Suggested fix:** refuse a result whose bounds leave the inputs' bounds: all inputs for a union, the target for a cut,
and both for an intersection. Also sample the result's own faces. Add the case to the planted-fault test.

## K20-2, low: volumes of elliptical shapes became less accurate

The runbook says volumes are integrated to 1e-9 relative. Three extruded ellipses were each 4.0e-7 too small; the
default integration was exact for them. This is inside the 1e-6 file tolerance and breaks nothing. Either use the more accurate
method for each case, or correct the stated precision.

## Confirmed limit

A small error in a large part can still pass, as the runbook says. In a 2000 × 1000 × 100 mm plate, a wrongly removed
cube was missed in 12 of 12 tries at 20 mm, 8 of 12 at 40 mm and 3 of 12 at 80 mm. This will matter for body panels, so
it should become a task before real geometry. Sampling the result's faces, as suggested for K20-1, should help here too.

Not tested: chains of many Boolean steps, lofts and sweeps as inputs, and random recipes on Windows.

## Retest at `bf5db851b3ec1be4db9463c264a09c3fc69a201f`: pass

**K20-1 and K20-2 are fixed, so C23-1 and C23-2 are closed when this reaches `main`.** The check now samples the result's
own faces too.

- **Stray and missing material:** a far 8 mm block, a 0.2 mm speck, a 1 mm bump and a 1 mm pit were all refused for union,
  cut and intersect. The three correct results were accepted.
- **Thin panel:** in a 3000 × 1400 × 2 mm panel, wrong holes of 3, 20 and 80 mm and 40 mm wide dents of 0.2, 0.02 and
  0.005 mm were found in 12 of 12 tries each. The earlier limit for large parts no longer applies to these faults.
- **Random recipes:** 294 more cases with new seeds. No wrong shape was accepted. All 6 `boolean_mismatch` refusals were
  wrong in the kernel; two valid unions were refused as `self_intersection`, which is a documented limit.
- **The 11 reported recipes** behave as before. Elliptical volumes are now within 6e-11.
- **Suites:** the full sweep gives 354 passed, 21 skipped, 0 failed. The other 120 CAD tests and 295 remaining tests pass,
  including Blender. Lint, format and the coordination check pass. All 8 GitHub checks pass.
- **Time:** 32 separate hole tools in one cut now take 6.2 s instead of 3.2 s.

**Bounds comparison left out:** the author's reason is accepted. The kernel's box can be too large for some cut curved
shapes. **Correction:** the first version of this retest said that the reviewer could not reproduce this. That was wrong;
the reviewer had misread the output. A ball of radius 5 mm at the origin, cut by an equal ball 7 mm along Z, can reach only
Z 3.5, but VES reports 5.0. The same cut along X or Y is right. The fault is older than this PR, is now in the runbook, and
is the next step in VES-0022. Until then, do not use reported bounds to compare a part with a drawing.
