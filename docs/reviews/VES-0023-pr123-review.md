# Review of PR 123: from a studio project to a vehicle

Task VES-0023, independent Claude review. PR 123 (VES-0026), head `18a52d266a097a5c897ad142045524fd788be960`, base `claude/generators/parent`.
Tested on a trial merge with main `ea200d4`, which has the build job. The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: NOT PASSED.** One high finding, G123-1. The outlines used here are invented.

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
