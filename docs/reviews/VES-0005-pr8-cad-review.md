# VES-0005 review: PR 8, CAD recipes

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author, and **owner acceptance is
open**. PR 8 was not edited.

Reviewed: `claude/cad/ves-0006-cad-operations` at `a591d27dc1a56861f274bce6f9809df897f136f3`. Tests ran on
Linux with Python 3.12 and build123d 0.14.0.

**Verdict: pass with follow-ups.** Units, axes, placement and the process boundary are correct. No wrong
geometry was accepted. Fix C8-1 before a job service calls this worker.

## Findings

**C8-1, medium. Some failures escape `CadError`.** `src/ves/cad/worker.py:109-129`, `169-190`,
`src/ves/cad/report.py:75`.
The runbook says every failure raises `CadError` with evidence. These raise something else. The first three
leave a hidden `.<output>.<id>.partial` folder that no error names:
- On the PR 9 head `42199a8`, which includes the PR 6 fixes, a recipe with a 600-character text parameter
  builds fully and then raises a Pydantic `ValidationError`. PR 6 now limits text parameters to 500
  characters. The recipe contract has no limit. PR 8 alone accepts the same recipe.
- The worker exits 0 but an artifact file is missing: `FileNotFoundError`.
- The `cancelled` function raises: its own exception. The worker is killed correctly.
- The output's parent is a file, or the name is too long: `NotADirectoryError` or `OSError`.
- The command line catches only `CadError`, so it would print a traceback for those that can reach it.
- Fix: use the shared parameter type in `Recipe`, and convert `OSError` and `ValidationError` in
  `run_recipe` to `CadError` with the evidence folder.

**C8-2, medium. Long provenance is cut without notice.** `src/ves/cad/report.py:90`.
- A recipe with 1,812 characters of provenance passes. `part.json` keeps the first 1,800, so a licence or
  credit at the end is lost. The recipe contract allows 2,000.
- `recipe.json` keeps the full text, but `part.json` is what the assembly stores.
- Fix: limit recipe provenance to the space available, or reject it with a clear reason.

**C8-3, medium. Three safety checks have no test that fails without them.** `tests/cad/`.
- Each of these was disabled in a separate copy, and all 49 CAD tests still passed: the tolerance comparison
  after STEP and BREP read-back, the solid and face count comparison, and the Linux memory limit.
- The checks do work today. Called directly, the comparison rejects a 25.4 scale, a 2e-6 scale, a 0.001 mm
  shift, a mirror, a 90 degree turn and a missing hole.
- Disabling the self-intersection check does fail a test.
- Fix: test `compare` with altered measurements, and check that a run over the memory limit fails.

**C8-4, low. A valid recipe can fail the size limit after it is accepted.** `worker.py:155`, `recipe.py:26`.
- A 976,020-byte file with accented text passes validation. The parent rewrites it with indentation and
  escapes as 2,923,109 bytes, and the child rejects it as larger than 1 MiB.
- Fix: apply the limit to input only, or write compact UTF-8.

**C8-5, low. Two failures get a misleading code.** `kernel.py:309`, `worker.py:214`.
- With a very small file limit, STEP writing raises `RuntimeError` and is reported as `worker_crashed`, not
  `export_failed`.
- With a 300 MiB memory limit, the kernel cannot load and the message says the CAD extra is not installed.
- Both are still reported as failures.

## Checked and sound
- **Scale:** STEP declares millimetres. Its raw coordinates match positions calculated without the kernel.
  Boxes from 0.01 mm to 50,000 mm keep their size.
- **Axes:** a box turned about a skew axis and moved lands where the assembly `rotate` function puts it, by
  placement and by the `place` step. A quarter-turn revolve goes the right-handed way.
- **Identity:** `part.json` keeps the recipe's part ID and revision, and names both artifacts by digest.
- **Isolation:** timeout, cancellation, a segmentation fault, an empty report and a memory failure all raise
  `CadError` and leave no output folder.
- **Volumes:** the committed fixtures match the independent values in the tests.

## Suggestions
- STEP files carry only the slug, not the part ID or revision. State that identity lives in `part.json`.
- A union tool that lies wholly inside its target has no effect and no warning. A cut that misses is an error.
- The same part ID and revision can be built from different recipes. The job service must prevent that.

## Test runs
- All 127 tests, lint and format pass at the PR head. GitHub CI passed on Linux and Windows.
- PRs 8 and 10 merge onto `42199a8` without conflicts. All 204 tests pass there. C8-1 is not covered by them.

## Not checked
- Windows by hand. The runbook states that Windows has no memory limit.
- Vehicle geometry, which this PR correctly refuses.
