# Review of PR 233: seams read with `ves.cad`, wrong faces and the log of a check

Task VES-0023, independent Claude review. PR 233, head `906fda6a1a60ba46bb55001c514797e59500cd51`, base `5431c74`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: PASS** once CI is green, with one low finding that is older than the change. R210-6 is closed.

**Findings**, reproduced

- **F233-1, low, older than this change: a false gap at a sharp corner on a leaning skin.** S1 reports 16.37 mm over a length of 2 mm where the skin
  leans by 27 degrees. The kernel measures 3.00 mm from that corner to the body. It comes from the line measure of `ves.cad`, whose author has confirmed it.
- Small, by reading: of more than 20 wrong faces S6 shows 20. Once those are accepted, the rule counts as accepted, although the others were not shown.

**What held**

- Eleven invented panels, flat and on a ball of 1.5 m radius, straight and turned, with dents of 0.1 to 0.8 mm and wrong gaps: S1 and S2 give the
  same findings as the base. On flat panels, dents and gaps have the size that was built in. One panel could not be measured, and both say so.
- A straight cut through a curved skin has no dent, and a true dent there is "not met".
- The log is kept at the place that was asked for.
- 102 rule tests pass on Linux.

**Not covered**

- Windows, except by CI. An edge without a wall was tested only by the author's own test.
