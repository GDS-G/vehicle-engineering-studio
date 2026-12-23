# Production roadmap

P17/P17.1 define the complete gates. This table is current implementation scope, not a claim of
full milestone completion. Michael owns acceptance, which is open for all of this work.

| Gate | Implemented, not accepted | Remaining acceptance |
| --- | --- | --- |
| M00 governance | Public repo, task/branch, instructions, source mirrors, ADRs, Kaito planning record | Reference inventory, unresolved measurements, both services read shared state, baseline review |
| M01 environment | Python 3.12 lock, doctor, Windows/Linux CI passed, optional CAD fixture, pinned Blender | Second-service reproduction; clean install on a second machine |
| M02 core | UUID/schema/spec/checkpoint, part/socket/joint/material/mate contracts, generation graph, jobs, cancel, restart, rollback, local revisions/receipts, backup and restore, blobs, CLI/REST/MCP | Blender job type, project authorization |
| M03 CAD/mesh | Synthetic box, rim and loft recipes; Blender GLB bridge with hierarchy, scale and validator checks | Exact bounds, fit checks, tire, Blender job type, CAD rim and loft through the bridge |
| M04 intake/platform | Kaito dimensions recorded as planning data | Approved image/CAD bytes, provenance/calibration/conflicts, full hardpoints, rolling chassis |
| M05 surfaces | Not implemented | Curve editor, surface network/continuity, panel splitting, measured silhouette and human review |
| M06 components | Not implemented | Mechanical/interior/body packs, BOM, joints, swept fit, shared part locks |
| M07 desktop | Window with a project picker, revision history, 3D view, job list and position edits | Drawing overlay, Tauri editor and manual workflow using common commands |
| M08 export | Not implemented | Materials, UV/LOD/collision, neutral export and validation |
| M09 providers | Protocol fixture only | Actual ChatGPT→Claude and reverse takeover, image delivery, interrupted job recovery |
| M10 engines | Not implemented | Independently qualified engine versions/imports |
| M11 Common World | Not implemented | Pinned actual consumer schema, reference identity reconciliation, one admitted vehicle before batch |
| M12 release | Not implemented | Installers, security, licenses/SBOM, restore, OS matrix and human release approval |

Next bounded tasks: VES-0020, VES-0022 and VES-0025 to VES-0030 in docs/development/register.json. Work that
needs real vehicles or concept art waits for the owner's files, expected in early January 2027.
Do not mass-generate the 98-entry vehicle library before the first accepted fixture.

Current shared milestone/branch status: docs/development/register.json and the live status board
linked from AGENTS.md. The table above summarizes the combined base; consult the live board
before claiming work. Status is updated with each meaningful action, not monthly. No whole milestone
is accepted by a partial implementation or a passing subtest.
