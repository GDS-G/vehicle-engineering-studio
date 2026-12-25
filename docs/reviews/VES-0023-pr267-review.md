# Review of PR 267: confirmed rules shape the vehicle, and gaps are cut square to the skin

Task VES-0023, independent Claude review. PR 267, head `063fd6ab99ba98fc0249ce31fcfd2ffed960d2f9`, base `claude/generators/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass, once CI is green, and together with or after PR 270.** The first head, `3f42d30`, was held back.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| G267-1 | high | cured by PR 270 | Hatchback with the rule "front-door 5 mm": no body. `centroid_mm deviates by 0.000176; limit 0.0001`, reproduced |
| G267-2 | medium, now low | open | Planning took 25 to 30 s of CPU time, now 14 to 16 s on the same loaded machine. The window waits 20 s, reproduced |
| G267-3 | low | cured | Neighbours with rules more than 1 mm apart failed both, without the reason, reproduced |
| G267-4 | low | cured | A sheet thicker than 1.5 mm got no check of its thickness, and no word about it, reproduced |
| G267-5 | low | cured | A rule that another one outranks was reported as "No part of this vehicle needs it", reproduced |
| G267-6 | low | cured | Where two rules meet, the quality concern advised to move the panel line, reproduced |

## What held

- The recipes of 7 cars, with doors moved by up to 8 mm and gaps from 1.5 to 8 mm, are the same byte by byte at `3f42d30` and `e1547db`.
- A whole hatchback with 5 mm at the front doors, built from `e1547db` with PR 268 and PR 270: all parts, no overlap. Rule S1 measures
  the same gaps as the report of the build. Between the doors the mean of both rules was planned, and the report says so.
- Two rules that contradict each other end the build with a clear text. A gap out of range is named, and 3 mm is used.
- The sheet check was tried on 14 invented sheets. One that is 2 mm everywhere reads "not measured".
- At `e1547db` 77 tests passed: rules, concerns, square cut, export, and two whole sedans. At `063fd6a`: ruff, format and contracts, and the new
  advice on the stored checks of the real car.

## Known faults of the invented car, which the report shows

Door sheets from 0.86 to 1.12 mm, and gaps from 3.9 to 5.8 mm at the front doors where 5 mm is wanted.

## Not covered

Windows by hand, real pictures, and a whole car at `063fd6a`: its last changes touch checks and texts, not shapes.
