# Review of PR 151: a face that loses a piece while it is measured

Task VES-0023, independent Claude review. PR 151 (VES-0022), head `1cb0c1a6ac9854128dd9a49a4d2d1860c8df96b2`, base `claude/cad/parent` at
`beaead7`. The reviewer shares a model with the author. Owner acceptance is open.

**Verdict at the first head: not passed. At `3ab106a`: PASS** once CI is green.
With the generator of PR 144 at `a1ff6f9` the car dp_20_n_3 got no body at the first head.

**Findings**

- **K151-1 (medium, new):** the comparison of areas refuses a body that the base measures and whose file it accepts (volume 3.4e-9 off). One narrow
  strip along a wheel arch, 33,342 mm2, comes out 7.8e-5, 1.1e-5 or 8.8e-5 larger in the six ways; the limit is 9.9e-6. Nothing is lost, although the
  message says so. One edge of that strip has a tolerance of 0.65 mm, and the limit expects borders that are right within 0.0001 mm.
- **K151-2 (medium, older than this PR):** the union check gives a false alarm on the same car, at one of 3108 points. The point lies 0.013 mm outside
  the skin of the target and of the result alike. A neighbouring face ends 0.030 mm away, and the kernel lets about half of all rays hit it there.
- **K151-3 (low, older):** that union leaves an edge of 1653 mm whose two descriptions lie up to 0.65 mm apart. Nothing reports it.

**What held**

- The case of the author: dp_20_n_3 as planned at `ddde571` is built, and its file is accepted (volume 3.5e-9 off).
- The comparison after reading back is not weaker. Its limits are unchanged. On a body of 485 million mm3 a hole of 2 mm, a dent of 3 mm and a shift
  of 0.001 mm are refused. As before, a change below one millionth, about 490 mm3 here, passes if the number of faces stays the same.
- 223 random solids with splines, holes, lofts, spheres and rings: all 1,020 faces are cut right the first time, and none is refused.
- 282 CAD tests pass here. The invented sedan is built with all checks passed.

**Not covered:** Windows. CI covers it.

## Retest at `3ab106a91f4e29f47cd7e400e1ab81ec7c3b8956`

**PASS** once CI is green. K151-1 and K151-2 are closed. K151-3 stays open (low).

- dp_20_n_3 with the generator at `a1ff6f9` is built, and its file is accepted (volume 3.4e-9 off). A hole of 2 mm, a dent of 3 mm and a shift of
  0.001 mm are refused.
- About 22,000 points 0.0137 mm inside or outside of 256 random curved solids, 0.003 to 1 mm beside an edge, each voted twice: no wrong vote. For 95
  points the reference of the reviewer was wrong at first, because the point leaves the body through the other face of a sharp edge.
- 527 such points on the body of that car: none wrong. 284 CAD tests pass here.

**Remark:** if only 1 to 4 clear rays are found, they are not used, although clear rays were never wrong.
