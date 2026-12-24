# Review of PR 88: claim for the vehicle build

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. The pull request was not edited.

Reviewed: VES-0014 at `7f72684a26fc05f14d91b36efa242da234745546`, compared with `07822f7`.

**Verdict: pass, when CI is green.**

- No path has two open claims among the 14 open ones, checked with an own script, also for files inside a claimed folder.
- The paths of VES-0036 fit its scope. The generators, the CAD kernel and `outline.py` are protected.
- `coordination.py check --base` and 38 coordination and document tests pass.
- Schema 1.3 and the two command names in the documents are right.

## Notes for VES-0036

- The desktop app keeps its projects in its own app data folder (`main.rs`). The command line, API, MCP and `studio.mjs` use
  `Build/projects`. One default folder for all needs either the app's folder or a change in `main.rs`, which no task owns now.
- Projects that are already in `Build/projects` must not seem lost after the change.
- `docs/runbooks/desktop.md` names `Build/projects` and belongs to VES-0035. It must change at the same time.

## Missed in this review

VES-0015 does not list VES-0036 in `integrates`, so `claude/core/parent` cannot integrate it. Found in the review of PR 92, as R92-1.
