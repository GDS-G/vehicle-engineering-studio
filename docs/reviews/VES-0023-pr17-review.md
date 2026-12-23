# VES-0023 review: PR 17, core parent into main

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. PR 17 was not edited.

Reviewed: VES-0015 at `41d8231e9ac8c9b3e1e44fada2bc9d2273b5ca4d`, base `main` at `f48b8daacf44070ac7ba54562406c1dec8e8e650`.

**Verdict: pass, once GitHub CI is green.** No new finding. D15-1 is fixed.

- **Same code as reviewed:** `src`, `tests`, `contracts`, `tools`, `fixtures`, `workers` and the lock file equal PR 14 at
  `dba51d5e37eb1d1841b69074ab3d1e5c07c721c2`. The merge of `main` equals a clean automatic merge. After it, only the
  22 generated lines in `contracts.gen.ts` and one checkpoint were added.
- **Python:** all 394 tests pass on Linux with Blender 4.5.9 required, including the 42 the author had to skip.
  Lint, format, contracts, `ves doctor` and the coordination check pass.
- **Desktop:** the build, 16 unit tests and 6 browser tests pass. The native window is left to CI.
- **Stored projects:** one project was edited in turn by `main` and by this version, twice. It opened every time and
  kept all revisions. Revisions made by the older version after the upgrade show no operation or time. The contract
  allows this, and it does no harm.

**Known risk, not new:** C23-1 is still on `main`. With this merge, a `cad-recipe` job can also store a wrong part in a
project. The PR says so. Do not use CAD jobs for real parts until VES-0022 is merged.
