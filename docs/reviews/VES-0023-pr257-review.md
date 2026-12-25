# Review of PR 257: flaws inside a round, and creases at a slant

Task VES-0023, independent Claude review. PR 257, head `cb9976489f6afcf9d2e7afb04729601b7f46ec42`,
base `df74a56efe929c407a7b88974814c70a30a81361`. An earlier head, `62c90bf`, did not pass.

The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass once CI is green.** Three findings stay open for the next change.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| K257-1 | high | closed at `cb99764` | No word about a flaw in the round of an edge that is mostly sharp |
| K257-2 | medium | open, also in `main` | A real step beside a crease at 30 to 60 degrees is missed |
| K257-3 | medium | open, new | False `uneven_round` on skins that lean 30 degrees or more |
| K257-4 | low | open, also in `main` | Two creases close together read as not flush |

### K257-1, reproduced, closed

A door of 300 x 300 mm had a round of 2 mm on one side only and a scoop of 1 mm in it. At `62c90bf` the
result had no fault and no unread length. It was first reported by VES_Depth_From_Images. At `cb99764`
the scoop reads 0.8 mm, the same as with two, three or four rounded sides.

### K257-2, reproduced

The way over the gap turns along the crease. From 30 degrees on it turns at once, not gradually, so a
stretch of the neighbour is never looked at. A pad 1.5 mm high there gives no fault and a flush of 0.

| Crease to the gap | Pad along the gap, from the end of the crease |
| --- | --- |
| 30.5 degrees | -29 to -6 mm |
| 35 degrees | -29 to -10 mm |
| 40 degrees | -29 to -13 mm |
| 45 degrees | -29 to -16 mm |
| 50 degrees | -29 to -18 mm |

Below 30 degrees the way turns gradually, and every pad tried there was found.

### K257-3, reproduced

A perfect pair with an even round and a straight cut, walls read at 8 mm depth:

| Lean of the skin | False `uneven_round` |
| --- | --- |
| 20 and 25 degrees | none |
| 30 degrees | 0.10 to 0.11 mm with rounds of 0.5 and 1 mm |
| 35 degrees | 0.06 to 0.11 mm with rounds of 0.5 to 2 mm |
| 45 degrees | 0.17 to 0.20 mm with rounds of 0.5 to 2 mm |

The places are the ends of the corner arcs. At 5 mm depth only a lean of 45 degrees shows it. It hides no flaw.

### K257-4, reproduced

With creases of 8 degrees bend at 15 and 60 degrees to the gap, 15 mm apart, a perfect pair reads 1.67 mm
out of flush. `main` gives the same value.

## What held

- K253-1 is closed. Of 45 random perfect pairs with one crease, each one that `main` reads 1.4 to 13 mm
  out of flush now reads 0.
- A pad of 1.5 mm beside a crease at 10 to 20 degrees was found at all places tried.
- Rounds of 0.5, 1 and 2 mm on one or two of four sides show a scoop of 0.3 mm, and nothing without it.
- An even chamfer is no fault, and a scoop in it is found.
- 103 fit tests pass on Linux at `cb99764`.

## Not covered

- Corners just above or below 30 degrees at a crease.
- Windows, except through CI.
