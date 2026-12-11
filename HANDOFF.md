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
