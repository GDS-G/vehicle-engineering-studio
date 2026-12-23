# Review of PR 50: frame rails, frame checks and outline fields

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. PR 50 was not edited.

Reviewed: VES-0026 at `5b78a59e67efbb4e2fa8ef60c2e9e02f60c8a368`, compared with main `94dbf25`.

**Verdict: pass, with three low findings.** G35-6 is fixed.

## What was checked

- Four invented vehicles build and pass 58, 59, 52 and 49 checks.
- 1,500 random rails stay within 0.5 mm of the smoothed line.
- Every tube bore was left out in turn, and each time the check noticed it. The metal grows by 19% to 143%.
- All six crossmembers were cut out in turn, and each time the check noticed it.
- The change limit fails at 100.4 mm and passes at 100.0 mm.
- 1,482 varied plans ran without a crash. `crossing()` agrees with brute force on 20,000 lines.
- 63 generator tests, ruff, contracts, the coordination check and all GitHub checks pass.

## G50-1, low: a technical message for a short floor

If no station lies between the rear edge of the front door and the firewall, `_floor` in `body.py` stops with
"max() iterable argument is empty". Example: the pickup with `floor_height` 480 and the firewall at x = -1700.

## G50-2, low: missing side pans pass

A unibody frame without its `side-pan-*` parts (2.5% less metal) passes. So does one with 400 mm holes in the middle of the floor.

## G50-3, low: a check with no points does not say so

For a sedan with a hood of 800 to 1000 mm, no `hood_edge` point near the extra line is checked. The report does not mention it.

## Not a finding

A real sideways jog in a rail, up to 400 mm long and 100 mm deep, is smoothed away. The report lists the change.

## Missed by this review: the vehicle origin

ADR-002 puts the vehicle origin midway between the axles. The generators put it below the front axle, although `blueprint.py` says
that it follows the ADR. The lead found this later. The reviews of PR 35 and PR 50 did not check it. Later geometry reviews will.
