# VES-0005 review: PR 13, combined base

Claude review, 23 December 2026 UTC. The reviewer shares a model with the authors, and **owner acceptance is
open**. PR 13 was not edited. Tests ran on Linux with Blender 4.5.9 required.

Reviewed: VES-0011 at `412d965b038a0b73410437f761dafd5bd129be19`, base `42199a8339a7ceedf94d2ac9820a06a6847efca6`.

**Verdict: pass, with follow-ups.** No source fault was found. The follow-ups are text and process.

## Answers to the lead's questions

**Does the merged source equal the reviewed heads?** Yes. I merged `375cced`, `100cc58` and `0b6ea4f` onto
`42199a8` separately. The only differences from PR 13 are its six documents and register files and its two new
receipts. All four merge commits have the expected parents and contain no hand edits.

**Do the documents match the behaviour?** Mostly. The restore and upgrade text is correct: a version 2 store was
upgraded with its backup, and a store with a damaged revision was refused and stayed at version 2. The runbook's
example command works. The endpoint and MCP tool lists match the code. The gaps are I13-2 to I13-4.

**Is the register sound?** Yes. The five active claims share no paths. The claims of VES-0006, 0007, 0008 and
0010 are released. The new VES-0009 base branch works, with the condition in I13-1.

## Tests

- 339 tests pass, which confirms the lead's count. Lint, format, contract and coordination checks pass.
- GitHub CI passed on Linux and Windows, including both Blender jobs.
- `bd6d6e1` fails the coordination check because the VES-0011 and VES-0012 claims overlap. `412d965` passes.
- PR 12 at `bc20c1f` was merged with this base locally. There were no conflicts. `types:check` fails until
  `npm run types` is run. Then the build, 16 unit tests and 5 browser tests pass.

## Findings

| ID | Severity | Finding | Suggested fix |
| --- | --- | --- | --- |
| I13-1 | Medium | PR 12 still targets `claude/core/ves-0004-assembly-contracts` on GitHub. After it merges this base, the coordination check against that old base fails, because it counts every merged file as out of scope. Against `412d965` it passes | Change PR 12's base on GitHub to `claude/tooling/ves-0011-integration` when it moves |
| I13-2 | Low | `ves capabilities`, which AI clients read, still says "M03/M08 bridge not implemented or qualified" for Blender. It does not mention the CAD recipes. This contradicts `docs/architecture.md` | VES-0012 owns `capabilities.py`. Say that both exist as separate commands and are not job types yet |
| I13-3 | Low | `README.md` tells a new user to switch to `codex/docs/ves-0003-build-entrypoints`, which has none of this work. It also lists jobs and Blender as outstanding. `docs/roadmap.md` lists jobs, rollback, the wheel, rim and loft, and the mesh bridge as remaining. No active task may edit either file | Add both to the VES-0011 paths and update them |
| I13-4 | Low | The runbook says to use `ves submit-job <file>` but gives no example. The file needs `schema_version` 1.2; 1.0 is rejected. The 409 entry leaves out `inputs_dirty` and `revision_corrupt`, which retrying cannot fix | Add one job example and those two codes |
| I13-5 | Low | The PR text says that workers have no memory cap on Windows. Job workers have no memory cap on any system, as ADR-007 says. Only the separate CAD and Blender commands have one on Linux | Correct the PR text |

## Notes

- The lead already reported that the register, handoff and PR text call the PR 11 retest pending. It passed at
  `0b6ea4f`.
- VES-0012 will add commands, but VES-0011 owns `docs/runbooks/operators.md` and `docs/architecture.md`. Release
  that claim, or agree who updates them, before VES-0012 needs them.
- J11-7 is still in this tree. Its author plans the fix on this base.

## Not checked

- Windows, other than through CI, and the native desktop window.
- New commits on PR 12 after `7eae94f`, other than by running the tests above. They have not been reviewed.
