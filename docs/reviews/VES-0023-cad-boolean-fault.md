# VES-0023: wrong results from CAD Boolean steps

Claude review, 23 December 2026 UTC. The reviewer shares a model with the authors.

Tested: `src/ves/cad/kernel.py` as on `main` and PR 14, which are the same. build123d 0.14.0 with
cadquery-ocp-novtk 8.0.1.1.0, on Linux.

**A wrong solid can pass the CAD worker.** It gets a report that says `valid`, and STEP and BREP files.

## The reported sphere case

Reproduced. Two spheres of 5 mm radius, with centres 8 mm apart along X, should share 29.3 mm³. build123d returns
523.6 mm³, a whole sphere. Along Y and Z the result is right, and so are union and cut in all three directions.
As a recipe, the worker **refuses** this case with `invalid_solid`, so no wrong part comes out.

## C23-1, high: wrong results that are accepted

Random recipes joined, cut or intersected two simple shapes. The results were compared with volumes calculated
from the shapes' formulas by point sampling. Of about 1,370 accepted results, five were wrong. All five were
repeated through the full worker with 6 million points. Each one uses two equal rings (tori), with a 6 mm ring
radius and a 2 mm tube radius.

| Step | Second ring moved by, turned by | Worker's volume, mm³ | True volume, about |
| --- | --- | --- | --- |
| Union | X 8, 90° about Z | 473.7 | 950 |
| Union | Z 2 | 541.3 | 666 |
| Intersect | Z −2 | 423.2 | 291 |
| Cut | X −1, 90° about Y | 60.2 | 95 |
| Cut | Z −1 | 25.2 | 95 |

In the first case one whole ring is missing. It gave the same result three times. The steps to repeat it:

```json
[
  {"op": "revolve", "id": "a", "profile": {"kind": "circle", "center": [6, 0], "radius": 2},
   "axis": {"origin": [0, 0, 0], "direction": [0, 1, 0]}, "angle_rad": 6.283185307179586},
  {"op": "revolve", "id": "b0", "profile": {"kind": "circle", "center": [6, 0], "radius": 2},
   "axis": {"origin": [0, 0, 0], "direction": [0, 1, 0]}, "angle_rad": 6.283185307179586},
  {"op": "place", "id": "b", "target": "b0", "transform": {"translation_mm": [8, 0, 0],
   "rotation_xyzw": [0, 0, 0.7071067811865475, 0.7071067811865476]}},
  {"op": "union", "id": "c", "target": "a", "tools": ["b"]}
]
```

**Why the checks miss it.** They test that the solid is well formed and that the files match it. They never compare
the result with the shapes that went in.

**Suggested fix.** After each union, cut and intersect, classify a few hundred fixed sample points against the
inputs and the result, and refuse the step if they disagree. On the 5 wrong and 10 correct saved cases, 500
points found every wrong one (at least 14 points disagreed) and raised no false alarm. It took 0.04 to 2.3 s.
A volume check alone is not enough: "cut plus common equals the target" and its union form caught only two of the
five. Small errors can still slip between sample points, so keep both checks.

## C23-2, low: correct steps that are refused

- Six cuts were refused with `no_effect` although the tool overlaps the target. That check uses the same faulty
  intersection.
- About 60 other steps on overlapping shapes were refused, mostly with `invalid_solid`. Some may be fair, such as
  shapes that only touch along a curve. They fail safely, but a user would see a valid recipe rejected.

## What this affects

- No real vehicle part exists yet. The box, rim and loft fixtures have volume checks calculated without the kernel.
- Tires, seals, pipes and rounded trim use ring shapes, so C23-1 should be fixed before real geometry, and before
  VES-0022 uses the same functions to measure gaps and overlap.
- It does not block PR 14 or PR 16. The fault was already on `main`.

## Limits of this test

Two shapes at a time from sphere, ring, cone, cylinder and box, on Linux only. Errors under about 5% were not
looked for. The larger run sampled a box that cut off some shapes, so it can have missed cases. Windows, fillets,
lofts and sweeps were not tested.
