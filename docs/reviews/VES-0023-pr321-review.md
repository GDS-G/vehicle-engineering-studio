# Review of PR 321: the history of build rules, and which rules shaped a build

Task VES-0023, independent Claude review. PR 321, head `822495f9cd2eeed391a042faf2311b0c0279c1b6`, base `claude/desktop/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All rules used here are invented.

**Verdict: not yet**, because of D321-1.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| D321-1 | medium | open, reproduced | A rule that a person added in plain words has no effect, and the window does not name it openly. |
| D321-2 | low | open, reproduced | If the list of rules cannot be read, every own rule falls into a closed list, and nothing says why. |
| D321-3 | low | open, reproduced | The name of an own rule is cut: "Gaps are max. 4 mm (not at the hood)" reads "Gaps are max". |
| D321-4 | low | open, reproduced | "No rule had to shape this build" stands right above a rule that wanted to and could not. |

**D321-1.** For "Mirrors are round." the window says "1 rule is for the finished car. Only a check can look at it." No check measures such a rule. The
runbook says that an own rule without effect is named openly.

## What held

- The history lists the newest version first, says "not recorded" for what was not noted, shows unknown words as they are, and calls itself a trace.
- An own rule that the generator refused is named openly with its reason. A rule whose text has changed since the build shows no text.
- 116 browser tests pass on Linux, one is skipped. 78 unit tests pass.

## Not covered

- The real window of the app and Windows were left to CI.
