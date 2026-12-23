# VES-0023 review: PR 38, CAD point check and speed

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. PR 38 was not edited.

Reviewed: VES-0022 at `7f25555269c3a639b16ca858586f6892f00ac96f`, base `4e33858360cc3fcbd542e3453b01f67b609cc3d9`.

**Verdict: pass.** Good lofted bodies are no longer refused in any test, and every planted fault is still refused.

## The point check

154 random lofted bodies were joined with, cut by and intersected with random blocks and cylinders. Volumes gave an answer that does not depend on the
rays of the check: cut plus intersection must equal the first body.

| Test | Result |
| --- | --- |
| 460 good results on straight, smooth and spline lofts | All accepted |
| 146 with a planted 3 mm hole | All refused |
| 151 with a planted shallow pit | All refused |
| 154 with a planted bump | All refused |
| 2 mm panel, 3000 x 1400 mm, with holes from 3 mm and dents down to 0.005 mm, 72 cases | All refused |
| 316 pairs of round shapes, compared with formulas | No wrong part accepted |

Shapes of equal size placed close together are still refused at times, for example equal rings. In four of those cases the kernel's result was in fact wrong.

The invented sedan body, which stopped with `boolean_mismatch` before, builds in 90 s.

## The shorter check between steps

About 1,860 middle results, most of them deliberately bad, were given to both the short and the full check.

- The kernel's own results: both checks agree in every case.
- Moved copies and leftover tools: the short check finds all that the full check finds.
- An old copy of the target left beside the result, or one solid wholly inside another: the short check can miss these. In a second run, the point check
  refused all 170 of them. So nothing gets through, and the last step has the full check.

**K38-1, low:** `cad.md` says that no case is known which the shorter check misses. These two are known. Say that the point check catches them.

## Bounds and repeatability

- K27-2 is closed. The panel with 1,800 holes takes 3.8 s here, and 16.0 s with the old code.
- 58 new random curved parts have right bounds. One looked too large against a mesh; cutting at each side showed that the bounds were right.
- Four builds of the van frame gave identical files, although the kernel now uses several cores.
- All 165 CAD tests, lint, format and the coordination check pass. All GitHub checks pass at this head.

Not tested: Windows outside GitHub, and a computer with one core.
