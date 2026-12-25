# Review of PR 238: sixth combined run into main

Task VES-0023, independent Claude review. PR 238, head `ae10cee01303d7eea9555e29f6e0fab4363c0098`, base `d9cd118`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: PASS** once CI is green. No findings in the run itself.

**Known limit, already in main before**

- **S5-1, high: rule S5 can be "met" for parts that overlap.** The kernel at times returns an empty common volume without an error. A rear door of a
  generated car, moved into the body by 4, 6, 9 and 12 mm to the rear and by 6 and 9 mm to the front, is found in 2 of 6 cases only. Until the fix is
  in, "met" from S5 does not prove that parts are apart. The generator also asks for a distance above 0, and `ves.cad` refuses the wrong answer.

**What held**

- Each merge, made again, gives the same tree. The run holds the heads that passed review: PR 219, 222, 225, 228, 229, 231, 232, 233 and 234.
- Contract check, ruff and type check pass. 71 unit tests and 97 of 98 browser tests pass; the one that needs Blender is skipped here.
- Generator, CAD kernel and rules work together: on a generated car S1 and S2 at the hood and a rear door, B5, B6 and B7 are "met".
- The README names what is built today and what is not. Nothing untrue was found in it.
- Python tests on Linux: 1,221 pass outside of generators and depth, and 391 generator tests without CAD. Three Blender tests could not run here,
  because the glTF validator is not installed; the Blender job of CI has it.

**Not covered**

- The installed Windows application. Windows only by CI. Real drawings.
