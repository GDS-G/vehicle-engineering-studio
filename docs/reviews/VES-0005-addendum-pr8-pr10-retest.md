# VES-0005 addendum: PR 8 and PR 10 retest

Claude review, 23 December 2026 UTC. The reviewer shares a model with the authors, and **owner acceptance is
open**. Neither branch was edited. Tests ran on Linux.

| PR | Head | Verdict |
| --- | --- | --- |
| 8, CAD recipes | `375cced2ceff8b652f934acc7f6726cfe9bd2ad4` | **Pass.** All five follow-ups fixed |
| 10, Blender bridge | `100cc5804ef9c9e7d87d16377bc236c69530ccd6` | **Pass.** This replaces the earlier fail |

## PR 8

| Finding | Result | Retest |
| --- | --- | --- |
| C8-1 | Fixed | A 600-character text is refused before building. A missing artifact, a failing `cancelled` function and unusable output paths all raise `CadError` |
| C8-2 | Fixed | 1,900 characters of provenance are kept in full. 1,901 are refused |
| C8-3 | Fixed | Disabling the tolerance check, the count check or the memory limit now fails a test each time |
| C8-4 | Fixed, by reading | The size limit now applies to the input file only. The old failing file is refused earlier by the text limit |
| C8-5 | Fixed, by reading and tests | Separate codes for a failed write and a kernel that cannot load |

All 154 tests pass. GitHub CI passed on Linux and Windows. Placement and scale results are unchanged.

## PR 10

| Finding | Result | Retest |
| --- | --- | --- |
| B10-1 | Fixed | On a real export, a NaN interior vertex passed 0 of 30 times, against 30 of 30 before. NaN, zero and overlong normals are all rejected by the check itself |
| B10-2 | Fixed | The report lists each part's BREP digest, or `verified: false`. A wrong shape supplied directly can still pass, and is marked unverified |
| B10-3 | Fixed | Timeout, crash and a rejected file each leave `report.json` with `fail`. The crash file is kept, and an unchecked GLB is named `assembly.unverified.glb` |
| B10-4 | Fixed | Disabling the normal, normal-length, bounds or finite-value check fails a test each time |
| B10-5 | Fixed | An extra mesh, morph target, skin, animation, unexpected extension or wrong forward axis is rejected |
| B10-6 | Fixed on Linux, by reading and tests | A memory limit and cancellation exist. Windows has no memory limit, as documented |

All 177 tests pass with Blender 4.5.9 and the validator required. GitHub CI passed on all four jobs. The 17
shape, distance and depth cases still export correctly.

## Combined
PRs 6, 8, 10, 11 and 12 merge without conflicts, and all 295 Python tests pass. The desktop types must be
regenerated. See D12-1 in `VES-0005-pr12-desktop-review.md`.
