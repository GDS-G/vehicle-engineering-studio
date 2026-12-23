# Vehicle Engineering Studio contributor instructions

At the start of every session read [codex.md](codex.md) for the live build index,
the vehicle process list and the software task queue. Confirm the assigned ID,
owner, checkpoint, blocker and return test before resuming work.

This is the independent VES repository. Do not edit Common World or other game repositories as
part of a VES task. Adapters target explicit pinned consumer schemas and have their own gates.

Before substantive work read live P17/P17.1 and relevant linked design contracts. Every AI
builder, including a local or offline LLM, requires live Google Drive access directly or via
an authorized connected host. Verify scoped Docs and Sheets writes and native readback on
that route. Use dated mirrors for orientation and recovery only.
Read HANDOFF.md, WORK_STATE.json, the task issue and relevant ADRs. Resolve actual full Git SHA,
branch and dirty state. A coordination file is a pointer, never a lock or proof of ownership.

Branches have two levels below main. Each chat owns one parent, `<contributor>/<system>/parent`, and creates
one child per subtask from it, `<contributor>/<system>/<task>`, with `codex` or `claude`. Never branch from a
child. Fix, retest and troubleshoot a subtask in its own child; open a new child only for different work.
See "Branch levels" in docs/runbooks/development-coordination.md.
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

Development logging is immediate. After each meaningful source edit, environment change,
branch switch, design decision, build/test, failure, halt, publication, review or merge, update
the shared task log and status board BEFORE beginning the next action. Record starts and results
of long operations. Do not batch logs at session/day/month end. Month folders and numbered parts
organize storage and capacity only; they never define a logging frequency. This applies identically
to ChatGPT/Codex, Claude and human contributors.

Read docs/runbooks/development-coordination.md and docs/development/register.json. At kickoff/resume,
fetch Git and read the live board, Read first, relevant task history and handoff; reconcile actual
branch/full SHA/dirty state and other writers before changes. Acquire/update your scoped live claim
using a fresh required-revision write and native readback. A snapshot or branch file is not a lock,
automatic notification or evidence that another system has read it. Never take over a claim by age.

Live board: https://docs.google.com/document/d/1YjSy60aFNs8r-zTcb84ORXoNkUYKxmAJ_kuB820xUbM/edit
Active VES log: https://docs.google.com/document/d/1ijW1q-Aem_y93p4rUjbQBDxuasdUtDMEt53NnKT00ek/edit
VES log directory: https://drive.google.com/drive/folders/11fTxp8A6_decwD0Oz6q966fGxfBdDNBW
The old Common World December log preserves initial VES-0001 history at its existing stable link;
new VES task checkpoints go to the dedicated VES log. Keep contributor names as entry metadata
inside the same task history, not separate model-specific diaries. Preserve failures and earlier parts.

Use `uv run python tools/coordination.py checkpoint --input Build/checkpoint-request.json` for an
immutable curated source receipt, then append the live log, update own task/branch/milestone/claim
status and read it back immediately. Capture actual source/dirty state, requirements, changed
interfaces, tests/failures, artifacts/environment, compatibility, risks and exact next owner/action.
The helper reports Drive sync pending; it does not upload or prove the other client's access.
Run `uv run python tools/coordination.py check` before publication. CI enforces record structure,
registered branches and an added checkpoint, not complete action coverage or human approval.

Save the order's own production rows or software work record, board and log with a shared
checkpoint ID. Verify readback before advancing. If access, writing or verification fails,
pause AI production. Preserve pending evidence locally, including any partially saved changes.
For source work use a task-owned dated pending note under docs/design and a local checkpoint.
Reconcile current claims and conflicting edits before replaying missing changes. Verify the
complete live record before resuming. Never erase another pending entry. Update live design
with required revisions/readback; keep private reasoning, credentials and raw chat/tool dumps out.

At handoff stop mutations, reconcile jobs, commit scoped work, record actual head/base and dirty
state, tests, artifact IDs/hashes, remaining gates and next command. Keep immutable JSON under
handoffs/<task-id>/ and a concise HANDOFF.md. Do not claim another service was contacted/tested
unless it actually was. WORK_STATE.json tracks pointer/status only; the issue coordinates work.
