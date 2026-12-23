# Combined base handoff

Claude leads VES by owner instruction dated 22 December 2026. `claude/tooling/ves-0011-integration` combines the
reviewed PR 6, 8, 9, 10 and 11 as a base for further tasks. Nothing is merged to main or accepted by the owner.
Review reports are on PR 7. The PR 11 upgrade change after 0cf1133 awaits retest. Schema 1.2 and store version 3 are current; see ADR-006 and ADR-007.
PR 12 (desktop) is separate and must regenerate its types on this base.
Next: worker limits and child process cleanup on Windows, CAD and Blender job types, project and revision lists.
Real vehicle geometry waits for approved source art, a first vehicle and tolerances from the owner.
Tasks and paths are in `docs/development/register.json`. The first contracts record is
`handoffs/VES-0004/2026-12-22-source-64b0f6c.json`.

# VES-0002 review handoff

Verified implementation: `95e7292f260fe811288cbf91298515d98b21d059`. Draft PR4: https://github.com/GDS-G/vehicle-engineering-studio/pull/4
Windows and Linux CI passed: https://github.com/GDS-G/vehicle-engineering-studio/actions/runs/49196492806
Immutable transfer: `handoffs/VES-0002/2026-12-13-source-95e7292.json`.
No full milestone accepted or source merged/deployed. Reviewer/next contributor is unassigned.
Current task state is review_pending; reconcile the live claim and actual source before further edits.
Every meaningful action/result/halt is logged immediately before the next action, not monthly.

# VES-0002 coordination continuation

Task issue3; branch codex/tooling/ves-0002-development-coordination. Current source dependency is
55ee30325b1e921ae8231fa02a6177303c92307e, unmerged foundation PR2. Resolve actual HEAD/dirty state.
Codex through ChatGPT is the sole current writer; independent Claude/human review is unassigned.

Read AGENTS and docs/runbooks/development-coordination.md. Log changes and results immediately,
before the next action. The shared live tracker/log and versioned register distinguish milestones,
branches, contributor roles and evidence. No actual two-provider connection/takeover is claimed.
The coordination helper/tests are locally verified: 48 tests pass with lint/format/record/schema checks.
See docs/development/verification-VES-0002.md. Source publication/CI and independent review are separate.
The transient Docs429 checkpoint is preserved and synchronized/read back; its note retains the failure history.
The foundation handoff below is preserved; its source is not this task's accepted main or release.

# VES-0001 continuation

Current work: first bounded production foundation on codex/tooling/ves-0001-production-foundation.
Baseline: c0cad12ff13e66a2d2a64591412d3dcc50af6577. Resolve actual head and dirty state locally.
Codex through ChatGPT is implementing; independent Claude/human review is unassigned.

Read AGENTS.md, P17/P17.1 mirrors, ADRs and issue 1. Implemented scope and missing milestone gates
are in docs/roadmap.md. No game integration, approved vehicle geometry or client takeover is claimed.
Local implementation is verified: 32 tests passed, plus the strengthened real stdio MCP output-schema
regression passed separately (1 pass, 5 deselected). Ruff lint/format and committed schema checks
pass. Real synthetic STEP/BREP roundtrip and CLI CAD smoke pass. Exact versions, dimensions,
artifact hashes and retained earlier failures are in docs/verification-ves-0001.md.

Next: independent Claude/human review of source and fixture evidence, reproduce the commands in
README on a clean checkout, and inspect the draft PR's actual CI. Actual ChatGPT/Claude client
configuration and bidirectional takeover remain untested. Blender/GLB and the remaining M00–M03
gates are outstanding. Do not approve a vehicle or merge on the basis of a smoke box. No background
server remains. Artifact bytes are local ignored Build data; other machines must reproduce them or
receive an explicitly authorized artifact transfer. Source mirrors preserve pre-implementation design;
live P17/P17.1 production notes and the December log record later evidence.

Publication record: verified implementation source `90f989fd15b72e5dce64b18725fc1f93a7c7698d`. Draft PR2:
https://github.com/GDS-G/vehicle-engineering-studio/pull/2
Both Windows and Linux CI passed for that source:
https://github.com/GDS-G/vehicle-engineering-studio/actions/runs/48867144676
Main protection was independently read back with strict checks/PR/admin/conversation enforcement,
no force pushes/deletions and zero GitHub approval-count reviews. Independent Claude/human review
and owner acceptance remain required. Main stays at the bootstrap commit; nothing merged/deployed.

Immutable transfer: `handoffs/VES-0001/2026-12-11-source-90f989f.json`. WORK_STATE.json points to the same source/evidence.
This documentation follow-up fixes the two retained trailing-blank-line findings in the requirement
mirrors. It changes no application/test/dependency code. Full source and artifact access must be
verified by the incoming service; no Claude session or actual provider takeover has been executed.
