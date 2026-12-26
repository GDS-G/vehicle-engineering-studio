# Review of PR 308: outlines from the front and the rear in the window

Task VES-0023, independent Claude review. PR 308, head `343793f8cf0314dc237018fcaffeb9a2078485d3`, base `9016ed9` of
`claude/desktop/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass** at `4240ab1b750258f7b0b0e97a188422c32b567502` once CI is green. The sections below describe 343793f, where the findings were made.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| D308-1 | low | closed at 4240ab1 | The warning about a flat underside comes too late, and not at all for one that rises gently. |
| G308-1 | low | open, reproduced, older than this change | A front outline that includes the underside costs the body, and the message does not name that outline. |
| T305-1 | medium | closed at 4240ab1, not from this change | A browser test on the base branch fails since main came in. |

**T305-1.** `build-rules.spec.ts`, "a build that lost its body never looks better for it", looks for the row of rule S1 by the text "S1". Since
`d8e46de` the base also has rule S10, whose row matches too, and the test stops. It fails the same on `d8e46de` without this change, and passes
at 343793f alone. The window itself shows both rows correctly. With `${rule}(?!\d)` as the text to look for,
all 10 tests of that file pass on the merge.

**D308-1.** Asked of the real `plan()` with a corner at the edge of the side:

| Car | Flat underside, body kept / lost | Underside rising from the middle by 30, 45, 60, 90, 130 mm |
| --- | --- | --- |
| Sedan without a roof section | 130 / 135 mm | all lost |
| Hatchback | 140 / 150 mm | 30 to 60 lost, 90 and 130 kept |
| Sedan with its sections | 150 / 170 mm | 30 to 60 lost, 90 and 130 kept |

The window warns from 150 mm on. For the rising ones `underside()` says 125 mm and less, so there is no warning. A unit test calls the case
of 45 mm usable. The check before a build names the missing body on both cases tried, so nobody waits for a long build in vain. Therefore low.

**G308-1.** `Traced.section` gives up, and the message speaks of "a section outline without sharp bends".

**At 4240ab1** the window warns from 100 mm on and counts a gentle rise too. Of the lines that lost the body, all get the warning but one: on the
sedan without a roof section, a middle 130 mm below the edge. The same lines without their underside get none. 39 browser tests of outlines and
rules and 78 unit tests pass on Linux.

## What held

- Left and right in both views; lines traced upward and downward are saved upward, with their corners.
- What the window says a build does with the line agrees with `outlines.read`: the front one stands above the rear one.
- The texts for a build that ran out of time: a job that the service stops stores no file.
- The sentence of the service with the code `checked_in_build` is shown once and not as an assumption.
- A sedan with 120 mm of flat underside was planned and built whole, body included.
- On Linux: 29 browser tests of outlines (at 2f99894), 14 of builds and 78 unit tests (at 343793f).

## Not covered

- Windows, and a real build of a line traced in the window by hand.
