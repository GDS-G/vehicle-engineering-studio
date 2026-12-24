# Review of PR 167: a second edge beside an outline

Task VES-0023, independent Claude review. PR 167, head `b77ef6d251057298aac398a2750cdb9bcd3396cf`, base `claude/generators/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict at the first head: not passed** because of G167-1. **At `839eb9a`: PASS** once CI is green. D159-2 and D159-3 are closed.

**Findings**

- **G167-1, medium: a long label ends the whole run.** If a label does not fit into the check picture, `free_box` can find no place at all and raises an
  error. A picture 300 px wide with a description of 120 characters is enough. The version before draws all of these.
- **G167-2, low, older:** an outline of less than about 72 px around is not looked at. An opening of 28 x 20 px with a dark line 5 px inside is off by
  6 px without a word.

**What held**

- 600 cases with a second edge 4 to 7 px within or outside the outline, along 20 to 100 % of it, with exact and shifted marks, old against new. All around:
  11 cases were more than 3 px off without a word, now none. With an exact mark 19 of 20 found outlines are right; before, none was.
- A second edge along 40 to 60 % and marks off to one side: no group is worse than before, and what is still off is named.
- Small outlines from 40 x 28 px up are right in all found cases. Before, they were 6 to 7 px off.
- Drawn lines on white and on light grey paper get no needless note.
- 225 depth tests pass here.

**Not covered:** real drawings.

## Retest at `839eb9ab839e34b3deb48ee4a510b8fe0822e8e2`

**PASS** once CI is green.

- G167-1 is closed: 24 combinations of picture width and label length are all drawn.
- G167-2 is closed as far as intended: openings of 28 x 20 px with a dark line inside are at most 2.4 px off and named, before 6 to 7 px without a word.
  A thick line close outside a very faint edge can still pull a small opening out; the runbook says so.
- The 600 larger cases give the same results as at `b77ef6d`. 232 depth tests pass here.
