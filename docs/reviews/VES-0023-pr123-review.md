# Review of PR 123: from a studio project to a vehicle

Task VES-0023, independent Claude review. PR 123 (VES-0026), head `18a52d266a097a5c897ad142045524fd788be960`, base `claude/generators/parent`.
Tested on a trial merge with main `ea200d4`, which has the build job. The reviewer shares a model with the author. Owner acceptance is open.

**Verdict at the first head: not passed.** One high finding, G123-1. The outlines used here are invented.

**Findings**

- **G123-1, high:** a side outline clicked by hand is refused. The invented one was thinned to between 8 and 30 points, and 12 of 12 were refused with
  a validation message. The name of an assumption holds a negative number, which is no valid name. With the name changed, all 12 plan.
- **G123-2, medium:** a side outline that is much too short ends in a `ValueError` instead of a refusal with a sentence.
- **G123-3, medium:** likely mistakes give messages such as "list index out of range": an outline at half scale, or with its origin at an axle.
  A windshield outline above the car refuses the whole car.
- **G123-4, medium:** a written front or rear overhang is dropped without a word when the other one is unknown and a side outline exists. An outline
  that lies 230 mm too far forward is no conflict.
- **G123-5, medium, older than this PR:** sizes are compared with the outline, not with the written size. A body that meets the written length can
  fail because the outline is 7 mm shorter. The lead decides.
- **G123-6, low:** the job stops the worker before the generator's own time limit comes, so finished parts are lost. The summary can exceed the
  limit of the job if its sentences hold many special letters. The progress total changes from 5 to 4.

**What is right**

- **As a real job:** 220 seconds against a limit of 1800. All named files exist, no process and no work folder stay behind, and no path is in the report.
- **Cancelling** after 40 seconds ends the job in one second, without a result. A time limit of 60 seconds ends as failed, without a result.
- **Missing tyre sizes** make the result incomplete, never passed. The specification cannot hold tyre sizes yet, so the studio builds only the body.
- **Windshield and rear window** are found within 10 mm of where they were drawn if the corners are marked, with 14 to 66 points. Without marked
  corners they are up to 180 mm off with 15 to 60 points.
- 197 tests of the generators and the jobs pass on the trial merge, without the CAD tests.

## Retest at `e4309d2cdff8d62c3b0281b35d031715478c4aa7`

**Verdict: PASS**, to merge after PR 132 and once CI is green with it. G123-1 to G123-6 are closed. Everything here is invented; no real drawing was used.

- **Hand-clicked outlines:** side outlines of 8 to 60 points plan, with and without corners. A wrong scale or place gives a sentence.
- **Written sizes:** finished bodies are 4780.0 to 4780.4 mm long for 4780 mm, with the side outline 60 mm off, 7% too tall, or its overhangs 130 mm off.
  A width of 1750 mm gives 1750.02 mm. A front overhang of 700 mm without a written length gives 4550.6 mm, as wheelbase and overhangs ask for.
- **Conflicts:** written overhangs of 700 and 1290 mm, and an outline 230 mm too far forward, are both named. The contract refuses overhangs that
  do not add up to the length.
- **Real job:** complete in 74 s. With a limit of 64 s it ended by itself, kept the finished body and named the two steps that were cut off.

**New findings, none holds the merge**

- **G123-7, medium:** with outlines clicked without corners, the body is often left out: at 20 points in 4 of 8 plans, because the cavity inside the
  skin folds over itself. The sentence names the place. At 12, 15, 30 and 45 points, and always with corners marked, all plan.
- **G123-8, low:** with all outlines thinned evenly to 15 points, the body was 4737.8 mm long instead of 4780 mm, and its lowest point was 144.8 mm
  instead of 92.5 mm. Both are reported as failed. The cause is not known.

**K127-6, medium, in the CAD kernel and older than PR 127.** The check of a cut or union refuses correct bodies. 2 of 7 cars from invented
hand-clicked outlines had no body because of it, on a trial merge with PR 127. A test point 0.0137 mm outside lay beside an edge. The ray counted a
hit on the neighbouring surface 0.0015 mm away, although that face ends 0.028 mm away. So 144 of 300 rays gave the wrong side, and a vote of 15 rays
is chance. The kernel's exact test gives outside for inputs and result, and all solids are valid.

The outlines behind G123-7, G123-8 and K127-6 are in [VES-0023-hand-clicked-outlines.json](VES-0023-hand-clicked-outlines.json): `dp_20_n_3`,
`hand15`, and `dp_15_n_3` with `dp_30_n_3`. They replace the points and corners of the invented project in `tests/generators/project.py`, with a tyre
of 670 by 225 mm. All are invented.
