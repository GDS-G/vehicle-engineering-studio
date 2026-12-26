# Review of PR 287: skins that sink towards the gap (K273-3, K280-1, K282-1)

Task VES-0023, independent Claude review. PR 287, first head `cda7a51`, reviewed head
`116a9f1eae7c25cac14acb9a0de0b8c29b27ff68`, base `07fe62a14ea0d010ed1984e04098f55923c1e3a2`. Old and new code ran in one process on the
same shapes. The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass.** CI is green. The first head needed changes.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| K287-3 | medium | closed | On the first head, sinking edges that read "not met" before read "met". |
| K287-1 | low | closed | A flat strip up to 2 mm wide before a falling skin read "met". It is "no skin" now, except on its last 20 mm. |
| K287-2 | low | closed | A small chamfer in the chosen skin made a step read up to 1.4 times too large. It is "no skin" again. |

The reviewer first told the author and the lead that the first head made nothing worse. A wider scan showed that this was wrong, and both
were told. Examples of K287-3, a slope at the edge of the neighbour:

| Depth | Slope | Base | First head | Reviewed head |
| --- | --- | --- | --- | --- |
| 0.4 mm | 4 mm wide, 3.24 mm deep | gap 4.09, not met | met | flush -3.14, 39 degrees, not met |
| 0.4 mm | 2.2 mm wide, 1.03 mm deep | gap 1.84, not met | met | flush -0.99, 25 degrees, not met |
| 2 mm | 3 mm wide, 2.43 mm deep | gap 2.22, not met | met | flush -2.35, 39 degrees, not met |

## What held

- 1,145 random pairs with a strip or slope of 0.02 to 8 mm at either edge, 2 to 55 degrees, sinking or rising, tapered or round, at depths
  of 0.4 to 5 mm: no place goes from "not met" or unread to "met".
- Slopes of 2.2 to 4 mm that the base read as "met" are "not met" now, with the right gap of 3.00 mm.
- The five outlines of a built hatchback at two depths: the same readings in every place.
- K273-3, K280-1 and K282-1 are closed.
- 179 fit tests passed.
- Six files of whole-car tests on main with this PR and #290: 107 passed. With #288 as well, the three files that it touches: 36 passed.

## Not covered

- Reading at a depth of 0.4 mm takes up to twice as long, 40 instead of 18 seconds for one door on a busy machine.
