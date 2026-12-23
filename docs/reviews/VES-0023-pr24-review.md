# VES-0023 review: PR 24, new generator tasks

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. PR 24 was not edited.

Reviewed: `claude/tooling/parent` at `d4dc631319669da9301fdc32e3664556c9205616`, base `main` at
`1b85d154d0b400f91c4973cc99e64d09fddeb1b7`. Register and shared documents only.

**Verdict at this head: changes requested, in the register only. The retest below passes.** T24-1 and T24-2 give two tasks work that they are not allowed to
finish. T24-3 is low.

## What holds

- **Purpose:** the owner's message of 23 December, 06:17 UTC, in the lead's chat asks for all systems to be built now, with a
  basic frame and body test from preliminary drawings. The new tasks match that.
- **The main change in VES-0026 is possible in its files.** In a trial, a second purpose was added to `recipe.py` and
  `report.py`, and the contract file was rewritten. 141 affected tests passed, the desktop types still matched, and the CAD
  worker built a part with the new purpose.
- **`contracts/`:** VES-0020 lists it too but is not active. The coordination check refuses two active claims on it.
- **Architecture rows:** both are right once PR 22 and PR 23 are in `main`, so merge those first.
- **L18-1 is resolved.** The coordination check passes.

## T24-1, medium: VES-0022 is told to change limits it cannot edit

Its new next action is to scale the read-back limits to size. Those limits are `TOLERANCES` in `src/ves/cad/report.py`, and
`src/ves/cad/worker.py` refuses a report whose limits differ. VES-0022 may edit neither file, and VES-0026 now holds
`report.py`. Adding `report.py` to both is refused as overlapping claims.

**Fix:** move the scaling out of VES-0022 into a later CAD task that owns both files, after VES-0026 is merged.

## T24-2, medium: VES-0026 makes a contract text false and may not correct it

`src/ves/jobs.py` line 183 says "Only its synthetic_test purpose is accepted". This text is also published in
`contracts/foundation-v1.json`. The new purpose makes it false, but `jobs.py` is protected for VES-0026.

**Fix:** permit `src/ves/jobs.py` in VES-0026 for that description only. A trial with this edit passed the coordination
check. `docs/runbooks/cad.md` line 6 says the same and belongs to VES-0022, so that task should correct it.

## T24-3, low: two dependencies are missing

- VES-0026 should depend on VES-0022. Its frame and body will join and cut shapes, and `main` still has fault C23-1.
  Work can start on the purpose and the blueprint data first.
- VES-0027 should depend on VES-0028, because it measures a rendered body.

## For the VES-0026 author

- `cad-recipe` jobs accept any purpose the recipe accepts, so REST and MCP clients will get the new one at once. Decide
  this on purpose and test it.
- `part.json` does not record the purpose; only `report.json` does. A preliminary part must stay recognisable after it
  enters a project.
- This repository is public. `.gitignore` covers CAD and Blender files, but not images or archives. Keep the drawings
  under the ignored `Build/` folder.

## PR 22 and PR 23

Each merge tree equals `main` plus the head already reviewed. Both fail GitHub's Foundation check on Linux at the
coordination step: "Changed task branch needs a new contributor-attributed checkpoint". The reviewer got the same message
locally. Each needs its own new checkpoint; the application code is not the cause.

## Retest at `6573d0b82f37f2ac81b34e4d517351e691138750`: pass

T24-1, T24-2 and T24-3 are resolved. VES-0022 is now the only active writer of the CAD files, `contracts/` and the recipe text
in `jobs.py`. VES-0026 holds none of them and depends on VES-0022. VES-0027 depends on VES-0028. The coordination check
passes. The part contract needs no new field: the purpose can go in the provenance text that `report.py` writes.

One note: `tests/cad/test_cad_jobs.py` is not in VES-0022's paths. It should be added before the new purpose is tested
through jobs.

PR 22 gained only its checkpoint, passed CI and is merged. PR 23 at `ef2128afd4ffd925f7d79bae1da9e90555c95b69` equals its
reviewed code, its checkpoint and the new `main`.
