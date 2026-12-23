# VES-0005 review: PR 10, Blender bridge

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author, and **owner acceptance is
open**. PR 10 was not edited.

Reviewed: `claude/mesh/ves-0007-blender-bridge` at `bea1bc6c22c2e2a9102ec13e8aa0e37013f2d51f`. Tests ran on
Linux with the pinned Blender 4.5.9 and glTF Validator.

**Verdict: fail, for B10-1 only.** The export itself is correct: scale, axes, nesting and identity all hold.
The read-back check can report `pass` for a damaged file, which defeats its purpose.

## Findings

**B10-1, high. The GLB check passes invalid positions and normals.** `src/ves/mesh/check.py:116-118`,
`263-280`.
- Using the real Blender export of the fixture, set one interior vertex position of the arm to NaN. The check
  reports `pass` in 30 of 30 vertices tried.
- Set every normal of the arm to NaN, or to zero: `pass`, with a normal error of 0.
- `export_assembly` also returns `pass` when the worker writes zeroed normals and no validator is set. The
  validator is optional, and the report then says only `not_run`.
- With the validator set, these files do fail. CI sets it.
- No undamaged export showed this. It is a fault in the check, not in the exporter.
- Causes: `max(0.0, nan)` is 0.0, so the running maximum drops NaN before `limit` can see it. The angle
  between a zero vector and anything is computed as 0. Normal length is never checked.
- Fix: reject non-finite accessor values when they are read, and check that normals have unit length. Add
  these cases to the damage tests.

**B10-2, medium. The report does not say which CAD files were exported.** `src/ves/mesh/bridge.py:115-145`,
`tessellate.py:368`.
- A part with declared bounds was given a different shape with the same bounds, a box with a hole. The result
  is `pass`.
- A part built by PR 8 exports correctly, but its BREP digest appears in neither `job.json` nor
  `report.json`. A stale or wrong shape cannot be traced.
- Fix: load the shape from the part's BREP artifact and verify its digest, or record in the report that the
  shape was not verified.

**B10-3, medium. Failed runs leave incomplete evidence.** `bridge.py:59-100`, `124-145`.
- If the check rejects a file as unreadable, `assembly.glb` keeps its normal name and no `report.json` is
  written. This was forced by making the check raise. Nothing in the folder says that the run failed.
- On timeout, the folder holds only `job.json`. Blender's output is lost.
- On a Blender crash, `blender.crash.txt` is in the temporary profile and is deleted with it.
- A retry to the same path then raises `FileExistsError`.
- Fix: write a failure report in every case, save the log on timeout, and give the GLB its final name only
  after a pass, as PR 8 does.

**B10-4, medium. Two checks have no test that fails without them.** `tests/mesh/`.
- With the normal comparison forced to zero, or the CAD bounds limit set to 1e9 mm, all mesh tests that ran
  still pass: 46 passed, and the validator test was skipped.
- Fix: add damage cases for normals and for bounds.

**B10-5, low. The check ignores unexpected content.** `check.py:225-287`.
- An unused extra mesh, a morph target, a skin, an animation, an emissive strength of 50 and a wrong
  `ves_forward` value all report `pass`. The worker does not produce any of them today.
- Fix: refuse content outside the expected set.

**B10-6, low. Blender has a time limit but no memory limit or cancellation.** `bridge.py:38-46`.
- Inside the worker, the address-space limit is unlimited. PR 8 has both controls on Linux.
- Fix: add them before the job service runs this, or list the gap in the runbook.

## Checked and sound
- **Scale and axes:** a separate reader placed 40 sampled vertices per instance from the GLB. All lie within
  0.00015 mm of the CAD surface placed by the CAD kernel, including three nested turns. Conversion happens
  once.
- **Distance and depth:** positions hold to 0.006 mm at 400 m from the origin. A 60-deep chain holds to
  0.003 mm.
- **Shapes:** cone, torus, sphere, small fillets, 0.05 mm sheet, 0.02 mm box, mirrored, compound and
  pre-placed shapes all pass with no validator messages.
- **Identity:** IDs survive Blender's 63-byte name cut and two parts with the same slug.
- **PR 8 to PR 10:** a rotated PR 8 box, read from its BREP file, lands at the independently calculated
  position.
- **Isolation:** Blender receives no caller variables beyond the listed ones. A script error and a
  segmentation fault are both reported.
- **Download:** the pinned Blender and validator installed with matching checksums.

## Test runs
- All 125 tests pass with Blender and the validator required, so none were skipped. Lint and format pass.
- GitHub CI, including the Blender jobs, passed on Linux and Windows.

## Not checked
- Windows by hand, macOS, and a full vehicle.
- How a game engine imports the file.
