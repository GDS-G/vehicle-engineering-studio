# Review of PR 288: the gap between two parts follows the higher rule

Task VES-0023, independent Claude review. PR 288, head `da914dd54eee360eb28bd4b38da51cacca4900a5`, base
`01c2b8f9b6ce7f1734e3d4e27102acecf34f73b7`. Tried merged with PR 284, 286 and 287.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass.** Two low notes.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| G288-1 | low | open, reproduced | At the corner of both doors the rear door reads 3.64 mm where 2.5 mm count, over 2 mm of edge. |
| G288-2 | low | open, reproduced | With 4 mm at the hood, S7 finds the skin at its front edge rising by 1.08 degrees (limit 1.0) over 6 mm. With 3 mm it does not. |

## What held

- 114 whole-car tests passed on the merged state.
- The plans of the hatchback and the sedan are byte-identical to before without rules, with the public rules and with 5 mm everywhere.
- A whole hatchback with 5 mm at the front doors, 2.5 mm at the rear doors and 4 mm at the hood, measured by the official check:
  between the doors 3.54 to 3.81 mm (the mean of 3.75 counts), rear doors 2.22 to 2.72 mm, hood 3.84 to 4.22 mm. No part overlaps another.
  Off are the places on the front door that the author names (4.16, 4.40 and 5.69 mm) and G288-1.
- 13 random sets of widths, plan only: no line crosses itself.

## Not covered

- The traced sedan has no panel lines, so only the hatchback shows gaps. Windows is left to CI.
