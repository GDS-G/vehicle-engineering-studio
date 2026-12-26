# Review of PR 314: answers over MCP that could mislead an AI client

Task VES-0023, independent Claude review. PR 314, head `6cee93b9a044c34f24deab50ced47ad6492f24f3`, base `3af9efec` of `claude/core/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All data are invented.

**Verdict: not yet.** C314-1 has to be cured first.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| C314-1 | medium | open, reproduced | `compare_builds` calls a rule "better" when a part that failed it was lost or could not be looked at. |
| C314-2 | low | open, reproduced | "worse" wins over any fall in the number of places. |
| C314-3 | low | open, from reading, not reproduced | A closed panel line is marked on the left only, and with straight strokes where it is a curve. |

**C314-1.** Before: S4 is `not_met` on the body (3.0) and a door (2.0). After: the body is lost, S4 says `not_checked` for it, and the door is as
before. The answer is `"trend": "better"`, from 2 places to 1 and from 3 mm to 2 mm. Neither the entry nor the note says that nobody looked at the
body. `parts_lost` names a lost part, but not a place that merely became unread.

**C314-2.** From 20 places at 0.5 mm to one at 0.499 mm, limit 0.9 mm, reads as "worse". Both numbers stand beside it.

## What held

- 156 tests of the six touched test files pass on Linux.
- An empty list answers `[]`. No other answer was found that would get this text.
- The known kinds of part hold every one that the generator gives to a frame, a body or a panel.
- Saved outlines and the built car lie in the same frame, so a marked line is not shifted. Left and right agree with the contract.
- A rule that only the first build fails, because the second could not be checked, stands under `rules` with both states.

## Not covered

- No store with real builds was tried here. Windows was not tried by hand.
