# VES-0023 review: PR 16, lead parent into main

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. PR 16 was not edited.

Reviewed: VES-0014 at `b22e9f1f6136cb8da2e6b49cae01afab00041fec`, base `main` at `01b2b860532fb98d4440e3f3be523c6b6a395963`.

**Verdict: pass.** B13-1 to B13-4 are fixed. No finding is open on this PR.

| ID | Result |
| --- | --- |
| B13-1 | Fixed. In a separate clone, each of the five chat parents took this commit, recorded its own checkpoint and passed the check against the new `main` |
| B13-2 | Fixed. VES-0011 is closed, and the pointers and base commits are correct |
| B13-3 | Fixed. The roadmap says "Public repo" |
| B13-4 | Fixed. The runbook states the exception for the lead's direct edits |

- VES-0022 may now change `src/ves/cad/kernel.py` and `tests/cad/test_cad_operations.py`. That is needed; see
  `VES-0023-cad-boolean-fault.md`. It still cannot start while VES-0012 holds `src/ves/cad/`.
- VES-0020, VES-0021 and VES-0022 can be claimed together once VES-0012 and VES-0013 are closed.
- The coordination check passes against `main`. GitHub CI passed on Linux and Windows.

## Retest at `5866ad1487ef6b1ccb33e1d395b477d3e26d52b9`

**Verdict: still a pass.** Only two things changed since `b22e9f1`: one new checkpoint, and `src/ves/cad/job.py`
added to the VES-0022 paths. The coordination check and its 37 tests pass. VES-0022 does not overlap VES-0020 or
VES-0021 once VES-0012 and VES-0013 are closed. GitHub CI was still running on this commit.

## Retest at `5cfaccc96e1ccc3f7a41235bc1451d56f3842b69`

**Verdict: pass, with D15-1 to plan for before the next merge.** The register changes are correct, the coordination
check passes, and GitHub CI passes on Linux and Windows. PR 14 was merged as reviewed: its `src`, `tests` and
`contracts` files are unchanged in the core parent at `3d217dba0c5fe8ad6acb9db355ee65a2de80cc73`.

**D15-1, medium, core parent (not a fault in PR 16):** the desktop build fails on the core parent. PR 14 added
`ProjectSummary` and `RevisionSummary` to the published contracts, and `apps/desktop/src/contracts.gen.ts` was not
regenerated. `npm run build` stops with "contracts.gen.ts is out of date". `main` alone is fine. The Desktop
workflow will fail on the pull request from the core parent into `main`.

- **Fix:** run `npm run types` in `apps/desktop`. It adds 22 lines to that one file. With it, the build and all 6
  browser tests pass.
- **Scope:** the core parent may not change that file now. Adding it to the VES-0015 paths fails the check while
  VES-0021 is claimed, because the claims overlap. In a simulation the check passed with the path added and the
  VES-0021 claim released until the core parent is merged.
- **Rest of the combination:** PR 16 plus the core parent merges without conflicts. Lint, format, contracts and all
  394 Python tests pass on Linux with Blender required. The native window was not tested.

## Retest at `e91dcfc2e633a98c742178d993a82f79f3e53695`

**Verdict: pass. No finding is open on PR 16.** The only changes are one checkpoint and
`apps/desktop/src/contracts.gen.ts` added to the VES-0012 paths. This is simpler than the change suggested above,
because VES-0015 integrates VES-0012 and VES-0021 keeps its claim. Checked in a separate clone:

- The core parent takes this commit, regenerates the file, builds the desktop app, records a checkpoint and passes.
- Changing another desktop file there is still refused.
- A VES-0021 child started after that merge can change the desktop app and passes.

D15-1 stays open until the core parent has the regenerated file. GitHub CI was still running on this commit.
