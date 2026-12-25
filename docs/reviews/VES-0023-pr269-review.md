# Review of PR 269: the window shows replaced rules, rules for one vehicle and notes of an AI

Task VES-0023, independent Claude review. PR 269, head `b908a50656695b22199581e715a5e90578b0c763`, base `claude/desktop/parent` (`f00e5b1`).
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass.** CI was green on this head, and it is merged.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| D269-1 | low | open | If the service cannot give the notes of an AI, the window says nothing, as if there were none, reproduced |

Remark: a build names over 20 rules that it did not follow, nearly all with the same sentence. One line per reason would be easier to read.

## What held

- 103 browser tests passed and 1 was skipped, 75 unit tests, type check and build, on Linux.
- By reading: Confirm sends only what the row showed. A public rule that changed must be read first. Places still open never stand under "Met".
- Notes of an AI have their own list. The service gives an AI no way to change or close one.

## Not covered

Windows by hand, and the window with a real build that followed rules.
