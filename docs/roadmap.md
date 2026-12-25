# Production roadmap

P17/P17.1 define the complete gates. This table is current implementation scope, not a claim of
full milestone completion. Michael owns acceptance, which is open for all of this work.

| Gate | Implemented, not accepted | Remaining acceptance |
| --- | --- | --- |
| M00 governance | Public repo, task/branch, instructions, source mirrors, ADRs, Kaito planning record | Reference inventory, unresolved measurements, both services read shared state, baseline review |
| M01 environment | Python 3.12 lock, doctor, Windows/Linux CI passed, optional CAD fixture, pinned Blender | Second-service reproduction; clean install on a second machine |
| M02 core | UUID/schema/spec/checkpoint, part/socket/joint/material/mate contracts, generation graph, jobs, cancel, restart, rollback, local revisions/receipts, backup and restore, blobs, CLI/REST/MCP | Blender job type, project authorization |
| M03 CAD/mesh | Synthetic box, rim and loft recipes; Blender GLB bridge with hierarchy, scale and validator checks; Blender job type; fit checks between solids | Exact bounds, tire, CAD rim and loft through the bridge |
| M04 intake/platform | Planning dimensions of the first car; blueprint import; tracing and calibration of drawings; heights from two views and from shading; generated frames, unibody and ladder | Approved image and CAD bytes, full hardpoints, wheels, tires and suspension, rolling chassis with the approved size |
| M05 surfaces | Generated master body from six named lines; outlines stored in the project; panel split along outlines; quality concerns | Creases, curve and section editing, surface continuity, jambs and closures, glass, lamps; approved shape with measured fit and human review |
| M06 components | Not implemented | Mechanical/interior/body packs, BOM, joints, swept fit, shared part locks |
| M07 desktop | Window with project picker, revision history, 3D view, job list, starting jobs and builds, drawing overlay, outline editor, kept files | Assembly tree, material editor, exploded view, measuring, approval, complete manual build and export; installer |
| M08 export | Not implemented | Materials, UV/LOD/collision, neutral export and validation |
| M09 providers | Protocol fixture only | Actual ChatGPT→Claude and reverse takeover, image delivery, interrupted job recovery |
| M10 engines | Not implemented | Independently qualified engine versions/imports |
| M11 Common World | Not implemented | Pinned actual consumer schema, reference identity reconciliation, one admitted vehicle before batch |
| M12 release | Not implemented | Installers, security, licenses/SBOM, restore, OS matrix and human release approval |

What a finished vehicle must look like is in docs/vehicle-build-rules.md. VES-0038 makes the studio
store those rules and check every build against them.

Provisional, not accepted: a generated model as a shape guide, tested on one car after the ninth combined
run. docs/adr/013-shape-guide.md holds the test and the way back.

Next bounded tasks: VES-0022, VES-0026, VES-0028 and VES-0035 to VES-0038 in docs/development/register.json. Work that
needs real vehicles or concept art waits for the owner's files, expected in early January 2027.
Do not mass-generate the 98-entry vehicle library before the first accepted fixture.

Current shared milestone/branch status: docs/development/register.json and the live status board
linked from AGENTS.md. The table above summarizes the combined base; consult the live board
before claiming work. Status is updated with each meaningful action, not monthly. No whole milestone
is accepted by a partial implementation or a passing subtest.
