# Review of PR 299: no groove beside a drawn hood or trunk section

Task VES-0023, independent Claude review. PR 299, head `dfda82cc75dd569db497f20803ff260d66884b80`, base `8235c5d` of
`claude/generators/parent`. The reviewer tested the merge of both.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass.** Three low findings stay open.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| T299-1 | low | open, reproduced | Two test limits were loosened, and neither needs it. See below. |
| G299-1 | low | open, reproduced | Beside a hood section lower than the side view, a hollow along the car appears. The text calls it shallow. |
| G299-2 | low | open, reproduced | With an upright tail, the lower rear corner lies 17 mm inside the plan outline. It did so before as well. |

**T299-1.** The cut on the line still passes at 0.25 (it reads 0.234). The 6.4 mm at x -1725 lies about 40 mm above the skin of the trunk.
Below the skin the most is 3.8 mm, so a limit of 6 holds if the test looks only there.

**G299-1.** With the hood section 45 mm away from the side view the hollow is 28.9 mm deep at x 1090, z 800. With 27 mm it is 13.3 mm. Before
the change it was 7.8 and 6.3 mm. The contradiction itself is always named, with its place.

**G299-2.** The checks report it, so nothing is hidden. On the old code only the plan outline passed, because the roof was wider than the body
under it.

## What held

- 43 planned variants of a hatchback and a sedan: the groove of 20 to 36 mm is at most 2 mm where the drawings agree.
- The planned width is the written one with one, two and three sections.
- Whole cars, built with the old and the new code:

| Car | Width, written | Old | New | Hollows (S10), old | New |
| --- | --- | --- | --- | --- | --- |
| Hatchback | 1760 | 1750.5 | 1758.9 | 22 | 16 |
| Sedan, three sections | 1810 | 1811.7 | 1810.0 | 26 | 16 |
| Van | 1760 | 1750.4 | 1758.7 | - | - |

- Grooves of 21 to 31 mm along the side are gone. The rules for seams, edges, sheets and solids read the same on the hatchback, or slightly better.
- The side outline of the van goes from 100 mm away to 4.1 mm. Its hood section is 0.89 mm away on average, with a limit of 2 mm.

## Remarks

- The largest distance to the planned width outline grows from 2.2 to 6.4 mm on the hatchback and from 5.2 to 7.9 mm on the sedan. The limit is 10 mm.
- The sedan has a new hollow of 11.9 mm at x -1810, z 820: the smooth passage from the narrower trunk section to the written width.

## Not covered

- The rules on the old van. Its places are not compared.
- A sedan without a cabin section keeps a shoulder of about 67 mm. The author names it as a limit.
