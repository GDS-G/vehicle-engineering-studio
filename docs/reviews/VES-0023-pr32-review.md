# VES-0023 review: PR 32, Blender export job

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. PR 32 was not edited.

Reviewed: VES-0020 at `a66706a917d7752547dd014f12956fa435a9ba82`, base `b43918ffb9570e3c54a7feba5a92ee09d0769068`.

**Verdict: changes requested, for B32-1.** No wrong export was reported as good. Time limits, cancelling and restarts work.

**Update:** the retest at `8adf5bf` passes. See [the retest](VES-0023-pr32-retest.md).

## B32-1, medium: a failed export check crashes the job

`summarize` in `job_type.py` reads `finding["code"]`, but a finding from `ves.mesh.check` has `rule` instead. So every failed check ends
in `KeyError`. The user sees `worker_crashed` with a Python traceback instead of `export_check_failed`, and the runner repeats the
export up to three times with the same result. The test did not find it because its findings are made up.

**Suggested fix:** use `rule`, and build the findings in the test with the real `Finding` class. Better still, make a real
export fail its check in one test.

## B32-2, medium: some correct parts are refused

This fault was in the Blender bridge before this change, and the new job makes it reachable. The check compares the mesh with "exact" bounds from
`tessellate.exact_bounds`, which uses the kernel's own box. That box can be too large. The recipe below is 110 mm wide. The box is
0.65 mm too large on one side, the limit is 0.51 mm, and so a correct GLB is refused.

In 32 random lofts, none was refused at 0.5 mm and two were at 0.05 mm, both among the 16 with a hole. In a separate run, one of 22 such parts was refused at
0.5 mm, and it stopped the export of all 35 placed parts.

**Suggested fix:** use `exact_bounds` from PR 27 in the bridge. It gives -53.428 for the wrong side, the same as a fine mesh. This does not block PR 32,
but it should come before real parts are exported. The file belongs to no active task, so the lead must assign it.

## B32-3, low: kernel errors look like crashes

A tolerance of `chordal_mm: 1e-9` is accepted, then OCP raises `Standard_NumericError`. That is not a `ValueError`, so the job ends as
`worker_crashed` after three attempts. **Suggested fix:** turn OCP's `Standard_Failure` into `invalid_geometry` without a retry, and set a
smallest tolerance, for example 0.001 mm.

## B32-4, low: a relative tool path is accepted, then fails

With a relative `VES_BLENDER_PATH`, submission succeeds because the file is found from the server's folder. The worker starts in another folder and
fails with "does not point to a file". **Suggested fix:** ask for an absolute path in `check_ready`, or pass the resolved path to the worker.

## What passed, on Linux with Blender 4.5.9

- **Suites:** 120 Blender tests, lint, format, contracts and coordination. All 8 GitHub checks pass.
- **Correct result:** 22 random curved parts, placed 35 times, nested and turned at random. A separate GLB reader found every
  instance, with every sampled corner of the CAD shapes within 0.004 mm. The count of preliminary parts was right.
- **Size:** 1,000 placed parts export in 25 s, with a short report.
- **Time limit:** a Blender that never ends was stopped at the job's limit, with nothing left running or in the system's
  temporary folder. The failed attempt keeps its files under `jobs/`, as documented.
- **Stopping the runner** during Blender puts the job back in the queue without using an attempt, and a new runner finishes it.
- **Tools:** a wrong version, or a tool that is removed after submission, gives a clear `toolchain_error` without a retry. A file that cannot be run gives
  `file_error` after three attempts.
- **Read only:** the rule against graph nodes, the use of the base revision, the 10 GiB limit around Blender's own 8 GiB, and the download retry.
  The retry stops after four attempts and still fails the check. Every attempt compares the checksum.

Not tested: reaching the memory limit, and Windows outside GitHub.

## Recipe for B32-1 and B32-2

Put this list in `steps` of the box fixture, with `expected_solids` 1 and no sockets. Place the part once and export with the default tolerance.

```json
[{"id":"body","op":"loft","ruled":false,"sections":[{"placement":{"rotation_xyzw":[0.05711740533835664,0.0,0.0,0.9983674684240337],"translation_mm":[0.0,-3.516,0.0]},"profile":{"kind":"curve","segments":[{"kind":"arc","through":[17.433,22.324],"to":[-20.586,22.12]},{"kind":"arc","through":[-37.039,0.0],"to":[-20.658,-20.237]},{"kind":"arc","through":[16.79,-19.781],"to":[37.923,0.0]}],"start":[37.923,0.0]}},{"placement":{"rotation_xyzw":[-0.04181326075807432,0.0,0.0,0.9991254431875796],"translation_mm":[0.0,-2.952,45.027]},"profile":{"kind":"curve","segments":[{"kind":"arc","through":[25.392,27.545],"to":[-25.593,30.978]},{"kind":"arc","through":[-41.58,0.0],"to":[-22.536,-24.819]},{"kind":"arc","through":[21.074,-31.178],"to":[43.564,0.0]}],"start":[43.564,0.0]}},{"placement":{"rotation_xyzw":[0.04334899349469127,0.0,0.0,0.9990599905726368],"translation_mm":[0.0,1.773,90.054]},"profile":{"kind":"curve","segments":[{"kind":"arc","through":[25.52,25.884],"to":[-23.473,31.892]},{"kind":"arc","through":[-53.365,0.0],"to":[-21.814,-29.163]},{"kind":"arc","through":[27.291,-29.74],"to":[56.06,0.0]}],"start":[56.06,0.0]}},{"placement":{"rotation_xyzw":[0.03610094960115819,0.0,0.0,0.9993481482636042],"translation_mm":[0.0,4.948,135.081]},"profile":{"kind":"curve","segments":[{"kind":"arc","through":[24.6,26.737],"to":[-23.362,26.646]},{"kind":"arc","through":[-49.382,0.0],"to":[-20.41,-31.504]},{"kind":"arc","through":[22.275,-28.473],"to":[43.738,0.0]}],"start":[43.738,0.0]}},{"placement":{"rotation_xyzw":[0.018922841321033414,0.0,0.0,0.9998209470081826],"translation_mm":[0.0,1.688,180.108]},"profile":{"kind":"curve","segments":[{"kind":"arc","through":[19.33,19.952],"to":[-20.387,22.597]},{"kind":"arc","through":[-36.364,0.0],"to":[-19.241,-25.141]},{"kind":"arc","through":[19.191,-21.6],"to":[38.593,0.0]}],"start":[38.593,0.0]}}]},{"distance":300.0,"id":"rod","op":"extrude","placement":{"rotation_xyzw":[0.0,0.7071067811865476,0.0,0.7071067811865476],"translation_mm":[-150.0,0.0,102.917]},"profile":{"center":[0.0,0.0],"kind":"circle","radius":12.893}},{"id":"c","op":"cut","target":"body","tools":["rod"]}]
```
