# Review of PR 199: finished parts checked against the build rules

Task VES-0023, independent Claude review. PR 199, first head `a75821e974219b82961803ce35f8e54862bdaa0e`, base `claude/generators/parent` at `d0ba145`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: not passed at `a75821e`** because of B199-1 to B199-3. **At `fde940d`: PASS** once CI is green.

**Findings at `a75821e`**, all reproduced with invented parts through `check_build`

- **B199-1, medium: more than 32 parts in an opening lose the whole report.** 40 small boxes end in an error, and no rule has a result.
- **B199-2, medium: a sound pillar can read as 100 % hole.** With a range that begins and ends inside the metal, 2500 of 2500 lines "go through".
- **B199-3, medium: an accepted overlap can hide a new one.** The old overlap shrinks, a new one appears 700 mm away, and one finding with the smaller sum is
  covered by the old acceptance.
- **B199-4, low:** a solid that is inside out counts as valid, and an overlap is reported with a neighbour that only touches it.
- **B199-5, low:** a door may stand among the parts of a pillar and close its hole.

## Retest at `fde940d8ae810cf8c053821cbfc844238894af11`

All five are closed; every probe was repeated.

- 40 parts in the opening: one finding with the 32 highest and the number. The solid pillar is met; a hole of 60 mm is still found.
- Each place of an overlap has its own finding: 50000 and 40000 mm³. 40 overlaps of 0.5 mm³ make one finding of 20 mm³.
- The inside-out solid fails S6. A door in a pillar is refused. 200 parts in a row take 5 seconds. 61 tests pass.

**Not covered**

- A real vehicle, and Windows. Things smaller than the stated spacing of the lines can be missed; a rod of 1 mm was.
