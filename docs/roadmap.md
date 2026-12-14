# Production roadmap

P17/P17.1 define the complete gates. This table is current implementation scope, not a claim of
full milestone completion. Michael owns acceptance; independent review is pending.

| Gate | First slice | Remaining acceptance |
| --- | --- | --- |
| M00 governance | Private repo, task/branch, instructions, source mirrors, ADRs, Kaito planning record | Reference inventory, unresolved measurements, both services read shared state, baseline review |
| M01 environment | Python 3.12 lock, doctor, Windows/Linux CI passed, optional CAD fixture | Second-service reproduction, Blender cube/GLB, frontend/Rust/Tauri locks when implemented |
| M02 core | UUID/schema/spec/checkpoint contracts, local revisions/receipts, blobs, CLI/REST/MCP | Full component/socket/joint/assembly/material contracts, DAG/jobs/cancel/resume/rollback, project authorization, minimal viewport |
| M03 CAD/mesh | Synthetic box STEP/BREP proof only | Wheel/rim/loft, mesh bridge, Blender GLB, hierarchy/scale/validator evidence |
| M04 intake/platform | Kaito dimensions recorded as planning data | Approved image/CAD bytes, provenance/calibration/conflicts, full hardpoints, rolling chassis |
| M05 surfaces | Not implemented | Curve editor, surface network/continuity, panel splitting, measured silhouette and human review |
| M06 components | Not implemented | Mechanical/interior/body packs, BOM, joints, swept fit, shared part locks |
| M07 desktop | Not implemented | Tauri editor and manual workflow using common commands |
| M08 export | Not implemented | Materials, UV/LOD/collision, neutral export and validation |
| M09 providers | Protocol fixture only | Actual ChatGPT→Claude and reverse takeover, image delivery, interrupted job recovery |
| M10 engines | Not implemented | Independently qualified engine versions/imports |
| M11 Common World | Not implemented | Pinned actual consumer schema, reference identity reconciliation, one admitted vehicle before batch |
| M12 release | Not implemented | Installers, security, licenses/SBOM, restore, OS matrix and human release approval |

Next bounded task: review VES-0001 and finish its defects; then qualify Blender and the M03 mesh
bridge as a new task, while source admission and remaining M02 contracts receive explicit scope.
Do not mass-generate the 98-entry vehicle library before the first accepted fixture.

Current shared milestone/branch status: docs/development/register.json and the live status board
linked from AGENTS.md. The table above summarizes the first foundation slice; consult the live board
before claiming work. Status is updated with each meaningful action, not monthly. No whole milestone
is accepted by a partial implementation or a passing subtest.
