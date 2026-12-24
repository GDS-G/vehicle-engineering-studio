# Review of PR 210: rules for seams, edges, the panel below the windshield and its ledge

Task VES-0023, independent Claude review. PR 210, head `0debf052b6e2be76e6cbe06add4627666e9d8595`, base `78b2f2e`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: not passed yet** because of R210-1.

**Findings**, all reproduced

- **R210-1, medium: a straight door edge counts as dented.** S1 and S2 were run on a door of the generated sample car. S2 reports dents of 0.098 and
  0.074 mm (limit 0.05) on two edges that are straight in the side view; only the crowned skin bends them. The cause is `_smoothness` in `ves.cad`.
- **R210-2, low: a stretch of a seam can be lost.** Of two equally wide stretches, one across the start of the line, one is named twice and the other
  not at all. Shown with a stand-in line.
- **R210-3, low: an accepted wide seam comes back after a tiny change.** Moving the part by 0.01 mm moves the worst place to the other side.
- **R210-4, low: an evenly faceted edge can read as smooth.** Facets of 4 and 6 mm on a radius of 300 mm have kinks of 0.76 and 1.15 degrees; B5 reads 0.
- **R210-5, low: the ledge check measures the first metal below the cut.** A lower panel under the opening gives 10 mm instead of 25. No limit is decided yet.

**What held**

- The gap around the real door is 2.935 to 2.985 mm and meets S1. The check of body and door takes 23 to 45 seconds.
- Six equally wide places away from the start are named one by one, each with its length.
- A deviation without a length does not cover a finding with one. Growth over 50 mm is reported again.
- B3 judges only the fall, and says that no limit is decided for length and angle.
- 74 tests, lint, format and the contract check pass.

**Not covered**

- Windows was left to CI. The hood, the trunk, a real roof edge and a real ledge: the generator does not state these places yet.
