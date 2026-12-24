# Review of PR 134: the gap of a door along its whole outline

Task VES-0023, independent Claude review. PR 134 (VES-0022), head `df8c3e69bb6574f685d436d529b55d02edaa4de8`, base `claude/cad/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All parts here are invented.

**Verdict: PASS** once CI is green. Three low findings, none holds the merge.

**Findings**

- **K134-1, low:** a burr on the body between two places is missed at the default step of 10 mm. A tab that left 0.5 of 3 mm was missed without a
  fault at widths up to 9 mm. With a step of 2 mm, tabs of 9, 4 and 2 mm were found at each of three positions. The guide says so, but an empty list
  of faults reads as good.
- **K134-2, low:** where the skin bends by design at the gap, flush parts are reported as not flush. A bend of 30 degrees from the door's edge gives
  0.13 mm at a radius of 300 mm, 0.40 mm at 100 mm and 1.02 mm at 40 mm.
- **K134-3, low:** walls that lean 60 degrees give a false fault of 0.61 mm at a depth of 2 mm. 30 and 45 degrees are right.

**What held**

- A gap of 3 mm reads 3.000 mm on flat, curved, leaning, turned and mirrored pairs, and on sheets with flanges. Walls that lean by 20, 30 and
  45 degrees give the exact smaller gap.
- A door lifted by 0.3, 0.6 or 1 mm reads exactly that. An overlap is a fault.
- Kinks of 0.6, 5 and 9.5 degrees and corners of 10.5 and 30 degrees are told apart. Hollows 1 to 10 mm deep and 200 to 400 mm long are found.
- The 45 fit tests of the author pass here.
