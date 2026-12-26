# Review of PR 310: a second try when the self-crossing check refuses a cut

Task VES-0023, independent Claude review. PR 310, head `1ce62c27a759c2004060fc8a0fa0dba81a559dbd`, base `claude/cad/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass.** CI is green on this head.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| K310-1 | low | open, the author adds it to the runbook | The join closes every real wall or gap under 0.01 mm of that step. Only `retries` tells. |

**K310-1.** A wall of 0.005 mm vanishes, and a gap of 0.005 mm makes two bodies one. Nothing on a vehicle is meant to be that thin.

## What held

- **The refused bodies build.** The two trial bodies "nosection" and "asbuilt" give the author's recipes `89638d28120a4437` and
  `32b4e8513eeeb099`, and both pass with one second try each, at the last cut.
- **The result of that cut is right.** For "nosection" the inputs and the result of the step were captured. At 2301 random points about 0.03, 0.3
  and 3 mm from its faces and edges, the result holds exactly what the target holds without the six tools.
- **Real crossings stay refused.** Of 302 random real crossings between 0.0001 and 1 mm, none was accepted.
- **Crossings born in the cut.** A cylinder cut away and a ball of the same radius on its axis, moved by up to 0.005 mm or tilted by up to
  0.001 degrees: the first result was wrong by up to 3166 mm³, the accepted second one lies within 0.01 mm³ of the volume worked out by hand.
- **Clean inputs at bad angles.** About 85 random cases with flat angles, tools that touch, and a tool face almost in the skin: no wrong shape
  was accepted.
- **Whole cars before and after.** Hatchback, sedan and van: all 16 parts have the same volume, number of faces and centre. None used the second
  try. Two more hatchbacks build whole, also without it.
- 35 selected tests of `test_cad_operations.py`, ruff, format and contracts pass.

## Not covered

- The point check was made for one of the two rescued bodies.
- The recipe of a trial car depends on the generator: with PR 299 merged the same blueprint gives another one. The old recipes were made again
  from the generator before that merge.
- Windows was not tried by hand.
