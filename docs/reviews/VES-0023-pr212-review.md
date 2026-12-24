# Review of PR 212: dents of an edge are seen along the wall

Task VES-0023, independent Claude review. PR 212, head `4b42e1ac891eeb8459fc27184ffa843b823ce66d`, base `9b9bae0`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: PASS** once CI is green, with one low finding. The cause of R210-1 is closed.

**Findings**

- **K212-1, low, older than this pull request: a dent made of straight pieces with small kinks is missed.** A hollow 1.1 mm deep, made of pieces of 15 mm
  that turn 0.45 degrees each, gives no dent and no fault. Each kink counts as a stretch of its own, because the pieces between them do not turn.

**What held**

- The straight door edges of the generated sample car read 0.0 mm, before 0.098 and 0.074 mm.
- A door cut straight out of a sphere of 1500 mm reads 0.0 mm. Dents of 0.3, 1 and 3 mm on its upper and side edge are found, 12 of 12.
- A kink over the limit is still a fault when it no longer counts as a dent as well.
- 57 fit tests pass.

**Not covered**

- Windows and the whole test suite were left to CI. Doors with walls that are not flat.
