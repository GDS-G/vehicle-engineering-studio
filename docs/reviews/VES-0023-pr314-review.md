# Review of PR 314: answers over MCP that could mislead an AI client

Task VES-0023, independent Claude review. PR 314, head `58d1eb0c30748b7584efa62162d28007b4f4ebbf`, base `3af9efec` of
`claude/core/parent`. Looked at three times: 6cee93b, 25398ea and 58d1eb0.
The reviewer shares a model with the author. Owner acceptance is open. All data are invented.

**Verdict: pass** at 58d1eb0 once CI is green. At 6cee93b and 25398ea it was "not yet" because of C314-1.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| C314-1 | medium | closed at 58d1eb0 | `compare_builds` called a rule "better" when a part that failed it was lost or could not be looked at. |
| C314-2 | low | closed at 25398ea | "worse" won over any fall in the number of places. There is "mixed" now. |
| C314-3 | low | closed at 25398ea | A closed panel line was marked on the left only, with straight strokes where it is a curve. |
| C314-4 | low | closed at 58d1eb0 | A reason lost its value and limit if any number in it, such as a count, was equal by chance. |
| C314-5 | low | closed at 58d1eb0 | Accepted places could fill the five lines and hide an open one. |
| C314-6 | low | open, reproduced | More unread places on the same part do not count: from 7 of 90 to 80 of 90 can still read "better". |

**C314-1.** At 6cee93b: S4 `not_met` on the body (3.0) and a door (2.0), then the body lost and the door as before, gave "better". At 25398ea it
came back when the body had any unread spot before, which is the normal case for S10. With two real rule reports of an invented hatchback, whole
and without its body, S10 did not name the body. At 58d1eb0 S4 and S10 both name it.

## What held

- 167 tests of the six affected test files pass on Linux at 58d1eb0.
- An empty list answers `[]`. No other answer was found that would get this text.
- The known kinds of part hold every one that the generator gives to a frame, a body or a panel.
- Saved outlines and the built car lie in the same frame, so a marked line is not shifted. Left and right agree with the contract.
- A rule that only the first build fails, because the second could not be checked, stands under `rules` with both states.

## Not covered

- No store with real builds was tried here. Windows was not tried by hand.
