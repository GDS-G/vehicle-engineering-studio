# VES-0023 review: PR 27, exact bounds, area and centroid

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. PR 27 was not edited.

Reviewed: commit `bfa26357cc9ebcbe86e5e5f844f1a8502189fd66` in PR 27, head `b3fa39284101ab7ddde8bf1a60cead153e4045b7`. The
[preliminary test purpose](VES-0023-pr27-review.md) in the same pull request keeps its pass.

**The retest at `be3bddf`, at the end, passes.**

**Verdict on `b3fa392`: changes requested, for K27-1.** The new bounds fix the reported cases, but smooth lofts can now come out too small, with
no error. The change to area and centroid passes.

## K27-1, medium: bounds of smooth lofts can be too small

The kernel's distance search can miss the farthest point inside a curved face. The run-time check looks only at edge points, so
it does not notice. Both recipes below are allowed today.

| Case | Shape | Fault |
| --- | --- | --- |
| A, `rec3_3` | Five arc sections, 1,370 mm long | A full `run_recipe` passes with maximum Y 236.209. Cutting the part shows solid material at least 4.8 mm beyond that |
| B, `rec4_19` | Ellipse sections, 109 mm long | Maximum Y 35.099 is too small by at least 0.1 mm |

In 131 random smooth lofts, half with a round hole, these two were too small. In both, the kernel's own box was slightly too
large instead (by 4.9 mm and 0.12 mm more than the new bounds). A too-small size is worse for fit checks, because
a part that collides can look as if it fits. The author's sweep did not find this. In 166 random Booleans of simple solids the
reviewer found no wrong bounds either, so the fault seems to need smooth lofts.

**The opposite fault, once.** On a loft through closed splines with a hole, built directly in build123d, the kernel returned
distance 0 to a plane that lies 10 mm outside the part. The minimum was then exactly 10 mm too low. The answer changed with the
size of the plane. Another such loft was 188 mm too small, confirmed by cutting it.

**Suggested fix:**

1. Refuse any distance below the margin of 10 mm, less a small tolerance. The planes lie outside the kernel's box, so a smaller
   distance is impossible.
2. Check points inside faces too. Vertices of a mesh lie on the surface, and a mesh with 0.05 mm deflection finds both cases. A coarse
   grid is not enough: 33 by 33 points per face missed case B. The mesh itself can have stray vertices (seen once on an extruded
   ellipse cut by a torus), so confirm a point before trusting it.
3. If a point lies outside, search again from that point, or stop with an error. Do not return the smaller size.

## K27-2, low: slow on parts with many faces

`cad.md` says that measuring takes up to about 0.6 s per solid. A 3000 x 1400 mm panel took 2.5 s with 600 holes and 17.9 s with
1,800 holes, and a run measures the part more than once. Please correct the text, or skip faces that cannot hold an extreme.

## What passed, on Linux

- **Suites:** 157 CAD, 97 Blender and 205 other tests. Lint, format, contracts and coordination pass. All 10 GitHub checks pass.
- **Bounds:** the reviewer's ball case now gives 3.5. A ball at the coordinate limit, a turned panel and a turned filleted block are
  right.
- **Area and centroid:** they use the same adaptive method that passed for volume in PR 20. The author's test
  refuses 5 mm and 20 mm cavities in a 5.3 m body. The reviewer read this part and ran its tests, but made no separate probe.

## Recipes

Put each list in `steps` of the box fixture, with `expected_solids` 1 and no sockets. They are rounded versions of the cases above;
the bounds are 5.5 mm (A) and 0.21 mm (B) inside a fine mesh.

Case A:

```json
[{"op":"loft","id":"body","ruled":false,"sections":[{"profile":{"kind":"curve","start":[239.0,0.0],"segments":[{"kind":"arc","through":[110.0,128.0],"to":[-100.0,125.0]},{"kind":"arc","through":[-244.0,0.0],"to":[-101.0,-136.0]},{"kind":"arc","through":[115.0,-139.0],"to":[239.0,0.0]}]},"placement":{"translation_mm":[0,-10.0,0.0],"rotation_xyzw":[-0.011009522184432253,0,0,0.9999393933740537]}},{"profile":{"kind":"curve","start":[283.0,0.0],"segments":[{"kind":"arc","through":[145.0,175.0],"to":[-159.0,156.0]},{"kind":"arc","through":[-246.0,0.0],"to":[-144.0,-167.0]},{"kind":"arc","through":[132.0,-146.0],"to":[283.0,0.0]}]},"placement":{"translation_mm":[0,24.0,342.0],"rotation_xyzw":[0.0058315926354771085,0,0,0.9999829961191009]}},{"profile":{"kind":"curve","start":[293.0,0.0],"segments":[{"kind":"arc","through":[133.0,188.0],"to":[-162.0,175.0]},{"kind":"arc","through":[-308.0,0.0],"to":[-169.0,-170.0]},{"kind":"arc","through":[138.0,-157.0],"to":[293.0,0.0]}]},"placement":{"translation_mm":[0,-30.0,685.0],"rotation_xyzw":[-0.06695301758784064,0,0,0.9977561292399473]}},{"profile":{"kind":"curve","start":[280.0,0.0],"segments":[{"kind":"arc","through":[158.0,157.0],"to":[-129.0,178.0]},{"kind":"arc","through":[-317.0,0.0],"to":[-133.0,-150.0]},{"kind":"arc","through":[154.0,-162.0],"to":[280.0,0.0]}]},"placement":{"translation_mm":[0,22.0,1027.0],"rotation_xyzw":[-0.05468956804510743,0,0,0.9985034056762349]}},{"profile":{"kind":"curve","start":[241.0,0.0],"segments":[{"kind":"arc","through":[96.0,150.0],"to":[-119.0,123.0]},{"kind":"arc","through":[-226.0,0.0],"to":[-123.0,-129.0]},{"kind":"arc","through":[101.0,-124.0],"to":[241.0,0.0]}]},"placement":{"translation_mm":[0,-10.0,1370.0],"rotation_xyzw":[-0.015889793844571034,0,0,0.9998737492561633]}}]}]
```

Case B:

```json
[{"op":"loft","id":"body","ruled":false,"sections":[{"profile":{"kind":"ellipse","center":[0,0],"x_radius":36.0,"y_radius":30.0},"placement":{"translation_mm":[0,4.0,0.0],"rotation_xyzw":[-0.05035899925621778,0,0,0.9987311806456792]}},{"profile":{"kind":"ellipse","center":[0,0],"x_radius":46.0,"y_radius":33.0},"placement":{"translation_mm":[0,0.0,27.0],"rotation_xyzw":[0.06487728144375207,0,0,0.9978932499784073]}},{"profile":{"kind":"ellipse","center":[0,0],"x_radius":50.0,"y_radius":30.0},"placement":{"translation_mm":[0,1.0,55.0],"rotation_xyzw":[0.023037486695021703,0,0,0.9997346018853087]}},{"profile":{"kind":"ellipse","center":[0,0],"x_radius":46.0,"y_radius":34.0},"placement":{"translation_mm":[0,1.0,82.0],"rotation_xyzw":[0.011176749202164443,0,0,0.999937538187897]}},{"profile":{"kind":"ellipse","center":[0,0],"x_radius":36.0,"y_radius":21.0},"placement":{"translation_mm":[0,-2.0,109.0],"rotation_xyzw":[-0.06904215816782919,0,0,0.9976137430867362]}}]}]
```

## Retest at `be3bddf80d075feec43f96a8e4b3e3c11de5cbb6`

**Verdict: pass. K27-1 is fixed. K27-2 is better, but its number needs a correction.** Commit `d2f1f80` replaces the distance search with points on the part,
each moved to its peak.

- **Old failures:** cases A and B are right. In three of the four odd shapes saved from the first review, cutting found nothing beyond the
  bounds. Those cuts failed on the fourth, which agrees with a very fine mesh within 0.0001 mm.
- **New random shapes:** 39 smooth loft recipes and 53 other curved solids, none too small. One was flagged as 0.2 mm too large; cutting showed
  material within 0.02 mm of all six sides, so the flag was wrong.
- **Known answers:** 40 turned spheres, tori, cylinders and cones, up to 3 m from the origin, are right within 1e-12 mm.
- **Suites:** 160 CAD tests, lint and coordination pass. All 10 GitHub checks pass. The merge from the parent adds nothing else, and there is no
  conflict with `main`.
- **K27-2, still low:** the 1,800-hole panel takes 11.4 s here (17.4 s before), and 600 holes take 3.9 s (3.0 s before). `cad.md` says 3.4 s for 1,800. Please
  correct the number in the next CAD change. The cause is that `extreme` searches for a peak on level edges, such as the rim of each hole. On the
  600-hole panel all 32,400 edge searches were of this kind. Skip a start whose neighbours have the same height and whose edge is level.

The stated limit is accepted: a bump lower than 0.05 mm, or 0.01% of the size of a part over 500 mm, can be missed.
