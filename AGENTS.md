# Vehicle Engineering Studio contributor instructions

This is the independent VES repository. Do not edit Common World or other game repositories as
part of a VES task. Adapters target explicit pinned consumer schemas and have their own gates.

Before substantive work read live P17/P17.1 and relevant linked design contracts. Use the dated
mirrors in docs/design if Drive is unavailable; record pending live edits and never claim a sync.
Read HANDOFF.md, WORK_STATE.json, the task issue and relevant ADRs. Resolve actual full Git SHA,
branch and dirty state. A coordination file is a pointer, never a lock or proof of ownership.

Use short task branches from current main: `<contributor>/<system>/<task>` with `codex` or `claude`.
Preserve source history, uncommitted work and approved artifacts. No force pushes, direct main
feature commits or self-approved releases. One writer per task and shared contract; agree seams
before parallel edits. Independent Claude/human review and Michael's acceptance precede merge.
No model-specific hidden state or credentials may be required to resume.

Source is a versioned design graph, never generated mesh alone. Canonical authoring frame is
right-handed X forward, Y left, Z up, millimetres; mass kg and internal angles radians. Export
converts units/basis exactly once through qualified adapters. Preserve UUID identities. Unknown
dimensions remain null with reasons. Never assume tire section/aspect, track or overhang split.
Approved references are preferred; at least approved references or qualifying AI-authored CAD
with provenance are mandatory for construction. Text and a synthetic smoke box do not pass intake.
Do not execute project-supplied Python or shell commands. Use allowlisted typed operations.

One domain service owns revisions and business rules. CLI/REST/MCP/UI stay thin. Preserve
optimistic concurrency, request idempotency, immutable snapshots and digest verification.
Do not advertise planned operations as implemented or mock tests as actual client qualification.
No AI account is required for offline manual operation. No paid adapters or external asset uploads
without owner authorization. No production publication without human approval and validation.

Use `uv sync --locked --extra cad`, `uv run ruff check .`, `uv run ruff format --check .`,
`uv run pytest --basetemp=Build/test-tmp`, `uv run python tools/check_contracts.py`,
`uv run ves doctor`, and a new `uv run ves cad-smoke --output Build/<unique-run>` as appropriate.
Run meaningful affected tests; qualify geometry independently from transport tests. Store outputs
under ignored Build/, keep source in Git, and never commit credentials or private/generated assets.

After every meaningful completed or halted step update the active development log and status
index. Record actual timestamps/timezone, branch/full SHA/dirty state, interfaces, tests/failures,
artifact hashes, unresolved risks, exact next owner/action and evidence stage. Preserve failures.
December log: https://docs.google.com/document/d/1la1u2iZ5Ukqm0HShbnZi2m_RDPjhLlUNKnL4yO3KN_g/edit
Use Tooling / VES-0001 and week of Monday 7 December for the initial task. Later months use the
existing monthly index convention in the owner's Development Logs directory. If unavailable,
retain a task-owned dated pending note under docs/design. Update live specifications by guarded
revision writes and native readback. Never store private reasoning or raw chat dumps in Drive.

At handoff stop mutations, reconcile jobs, commit scoped work, record actual head/base and dirty
state, tests, artifact IDs/hashes, remaining gates and next command. Keep immutable JSON under
handoffs/<task-id>/ and a concise HANDOFF.md. Do not claim another service was contacted/tested
unless it actually was. WORK_STATE.json tracks pointer/status only; the issue coordinates work.
