# Review of PR 263: way over the gap beside creases, usual round

Task VES-0023, independent Claude review. PR 263, head `4df09e01b03fce05e313f567a02187c6ed377091`, base `5b86456`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass once CI is green.** K257-2 and K257-3 are closed. K257-4 is smaller and stays open.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| K257-2 | medium | closed | A 1.5 mm step beside a crease was missed |
| K257-3 | medium | closed | False `uneven_round` on leaning skins |
| K257-4 | low | open | False `not_flush` where two creases are close together, now in fewer shapes |

**K257-4, reproduced on perfect pairs.** Most places between two close creases now say `no_skin`. Two shapes still give a false step:
creases at 30 and 150 degrees up to 15 mm apart (0.66 mm at a bend of 4 degrees, 2.5 mm at 15 degrees, unchanged), and
creases at 60 and 90 degrees 6 mm apart (0.74 to 2.86 mm, before 0.80 to 3.07 mm).

One extreme perfect pair, a lean of 45 degrees with a round of 3 mm, still shows a dent of 0.05 mm at depth 8, and `in_round` with
a dent of 0.13 mm at depth 5. Both were there before. Its false `uneven_round` is gone.

## What held

- Steps of 1.5 mm beside a crease at 25 to 60 degrees: found in all 92 cases.
- Perfect leaning pairs, 20 to 45 degrees, round 0.5 to 3 mm, depth 5 and 8: no false `uneven_round` in 50.
- Ball dents of 0.2 and 0.4 mm in the round, in a corner and on a side, at leans of 0 to 45 degrees: all found.
- Two sizes of round on one leaning edge, partly rounded edges and chamfers with a scoop: no new fault and no lost one.
- 90 random pairs with one slanted crease: no `no_skin`, and no new kind of fault against 5b86456.
- 110 fit tests passed on Linux.

## Not covered

Steps narrower than 4 mm beside a crease, a known limit in the runbook. Windows, which CI runs.
