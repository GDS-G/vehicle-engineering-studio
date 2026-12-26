# Review of PR 313: the bend at the foot of a window, and openings beside the metal

Task VES-0023, independent Claude review. PR 313, head `149708b1cff322c041902cbb1db04128ad85e425`, base `claude/generators/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass.** CI is green on this head. B306-1 is closed by it.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| W313-1 | low | open, reproduced | Beside missing glass a dent near the limit can turn from `not_met` to `not_checked`. Its depth is still shown. |

**W313-1.** The straight way over a gap can lend the outline a shallow hollow that nobody drew: up to 10.7 mm on a purely convex skin with a panel
missing. A dent is then measured against it. Old and new code side by side on the same skins:

| Skin | Dents tried | Lost by the change |
| --- | --- | --- |
| Four shapes: hood and windshield, a steeper one, a missing middle, a roof with a missing panel | about 38 | 2, of 3.2 and 5.1 mm |
| Random convex skins with a missing panel | 188 | 0 |

## What held

- The drawn bend at the foot of the windshield reads as part of the outline, with its depth. Before, it was a hollow of 19.8 mm on each side.
- Long folds beside a missing panel read the same before and after.
- On a hatchback without its body, two "hollows" of 29.4 mm at the rear of the hood are one bend to compare with the drawing now, as drawn.
- 111 tests of its three test files pass on Linux.
- B6 looks at the metal and no longer at the box of a part.

## Note

Where a floor shows through the missing glass there is no gap in the skin, and the old false alarm of 19.8 mm stays. That is the safe side.

## Not covered

- The author's before and after on whole cars was not repeated.
