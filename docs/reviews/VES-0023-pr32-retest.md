# VES-0023 retest: PR 32, Blender export job

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. PR 32 was not edited.

Reviewed: VES-0020 at `8adf5bf28053c22866c957ef0d54755324136649`, compared with the first review at `a66706a917d7752547dd014f12956fa435a9ba82`.

**Verdict: pass.** B32-1, B32-3 and B32-4 are fixed. B32-2 is older than this PR and belongs to VES-0028.

| Finding | Retest |
| --- | --- |
| B32-1, a failed export check crashed the job | Fixed. The same part now ends after one attempt with `export_check_failed`, "cad-bounds: p13 bounds differs from the source" |
| B32-3, tiny tolerances and kernel errors were retried | Fixed. Tolerances below 0.001 mm or 0.01 rad are refused before the start. By reading the code: kernel errors give `invalid_geometry`, without a retry |
| B32-4, a relative tool path was accepted | Fixed. The message asks for the full path |

Also run on Linux with real Blender: a normal box, a box at the finest tolerance (3.6 s), and the 25 tests of the export job. Lint, format, contract
and coordination checks pass. All 10 GitHub checks pass at this head, on Windows and Linux.

Until VES-0028 fixes B32-2, some correct curved parts are refused with the message above. No wrong part is accepted because of it.

Not tested: the memory limit, and Windows outside GitHub.
