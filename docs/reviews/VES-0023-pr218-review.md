# Review of PR 218: dents in straight pieces, and one call for everything along an outline

Task VES-0023, independent Claude review. PR 218, head `8013084c087cffc92af234ad32617484d5702ae5`, base `8f27960`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: PASS** once CI is green, with one low finding. K212-1 is closed for dents with several kinks at the bottom.

**Findings**, reproduced

- **K218-1, low: a shallow hollow with a flat bottom is still missed.** The depth covers only the part that bends inwards, without its flanks.
  Kinks of 0.45 degrees and pieces of 40 mm: 0.63 mm deep over 240 mm, reported 0.031 mm, no fault. A straight bottom of 110 mm does the same; with
  95 mm the dent is found. The runbook says "with its whole depth".

**What held**

- The search for stretches gives the same as a plain walk on 20,000 random closed lines, also across the start.
- A turned part gives the same values. Hollows 40, 95 and 150 mm apart stay two. A bend of the design stays apart from a hollow 60 mm behind it.
- The left door of the sample car has no fault and no dent, four corners, and a gap of 2.935 to 2.985 mm.
- 97 fit and job tests pass on Linux.

**Not covered**

- Windows and the whole suite, which CI runs. Real vehicles.
