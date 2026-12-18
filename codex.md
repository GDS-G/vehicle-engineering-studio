# Start here for Vehicle Engineering Studio

Use this guide for a fresh session in Codex, ChatGPT, Claude or an authorized local model.
[AGENTS.md](AGENTS.md) defines repository rules. This file maps an assignment to its live
instructions, current task and return point.

## Find the build documents

1. Open the [VES live board](https://docs.google.com/document/d/1YjSy60aFNs8r-zTcb84ORXoNkUYKxmAJ_kuB820xUbM/edit).
   Under **Build documents and task tracker**, follow **Product design and build index**.
   Read **Start here** in **00 · VES Product Design and Build Index**. Its prompt works
   without earlier chat history.
2. The same board section links **VES Production Tracker** and **Build Documents folder**.
   In Drive, the folder is **Vehicle Engineering Studio Build Documents**. Match the project
   and the index before editing. Use the index for direct links to all seven guides.
3. Check **Access**, the board's claim and the [development log](https://docs.google.com/document/d/1ijW1q-Aem_y93p4rUjbQBDxuasdUtDMEt53NnKT00ek/edit).
   Read **Read first** and the latest **Tooling** records for the task. Check **Handoffs**.
   A planned lead or an old checkpoint cannot authorize a takeover.

| Need | Guide in the index | Where to work in the tracker |
| --- | --- | --- |
| Make or resume a vehicle | **07** Concept Art Review and Vehicle Build Instructions | Vehicle Orders → Build Steps → Side Tasks |
| Follow the nine stages and verify installed parts | **05** Vehicle Production Order and Fitment Quality Control | Build Steps and the order's own part ledger |
| Choose variants and check engineering coverage | **06** Vehicle Platforms, Parts and CAD Readiness | Platform Map, Component Rules and Art Review |
| Verify ownership or transfer work | **03** Model Assignments and Handoffs | Access, Handoffs and the live board |
| Update tasks or submit an offline proposal | **04** Tracker Operations and Local Access | Work, Dependencies and Branches |
| Develop Studio itself | **01** Architecture and Feature Build, **02** Development Roadmap and Acceptance | Progress → Work → Dependencies |

## Resume one vehicle

- Match **Order ID**, variant and revision in **Vehicle Orders**. For a genuinely new
  order follow 07 §1. Copy only the 25 TEMPLATE definitions in Build Steps A–E and
  replace the new rows' order ID. Preserve the master and all prior approvals.
- Match **Return step** to **Build Steps** by order and number. Check the required
  result and checkpoint. Under that parent in **Side Tasks**, work the lowest open
  numerical priority. Verify **Waiting on** against its actual upstream record.
  If the configuration, reference approval or owner is unresolved, hold affected work.
- At intake compare every fitted part against the approved inventory, original views and
  revision. Check volume, edges, mounts and installed continuity across views. A diagram
  alone cannot define the finished shape. Reconcile **Art Review** at step 60.
  Follow 06 for approved CAD inputs and explicit decisions about hidden dimensions.
  Use the fit records for this order. The R12 example belongs to its own configuration.
- If interrupted, pause the parent. Save its last good revision, reason, dependency,
  owner, return action and test. Append a unique **Side Tasks** ID under that parent.
  Insert priority 15 between 10 and 20 if needed. Link a software defect by Work ID.
  Record evidence, reviewer and a new receipt for each resolution.
- When all children close, repeat the parent test. Follow 07 §4 to save the reviewed
  receipt as a value, reopen affected checks and confirm the next step in Vehicle Orders.
  A closed child alone never proves its parent passed.

## Develop the application

Read [design authority](docs/design/authority.md) for P17 and P17.1. Match the **Work ID**
to its milestone, parent, GitHub issue and branch. Use a **Resolution** row under a
**Roadmap** item for software follow-up. Check [HANDOFF.md](HANDOFF.md),
[WORK_STATE.json](WORK_STATE.json) and the matching record in `handoffs/<task ID>/`.
If the root files describe a prerequisite, use that task's history only as background.
Verify the actual checkout, base, full commit, dirty state and outstanding jobs.
Follow the [coordination runbook](docs/runbooks/development-coordination.md)
for scope, verified claim, checks, checkpoints and review before changing source.

## Checkpoint or hand off

Report the ID, owner, revision, parent and active child, last verified evidence, blocker,
decision owner, next action and return test. On every meaningful result or halt, update
the scoped tracker row, status and development log immediately and verify by readback.
Reread keyed rows before editing. Reconcile stale or conflicting records first.

Drive access is separate from repository access. If unavailable, ask the authorized host
for the index's read-only starter, fresh scoped rows, current claim and log, and permitted
inputs. Open `START-HERE.md` in the extracted kit. Follow 04 for a reviewed proposal.
Preserve pending checkpoints per AGENTS.md. Never treat the example as live authority,
claim an unverified write, or publish private work records in this repository.
