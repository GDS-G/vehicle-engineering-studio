# Review of PR 131: heights of rear views

Task VES-0023, independent Claude review. PR 131 (VES-0037), head `17bad5a04ddd2c9551b61d02f5a78d6b046f9328`, base `claude/generators/parent`
at `e862b7e`. The reviewer shares a model with the author. Owner acceptance is open. All drawings and numbers here are invented.

**Verdict at the first head: not passed.** One high finding, G131-1.

**Findings**

- **G131-1, high:** a step marked in the rear view ends the whole request with a `ValidationError` for `tilt_error_mm`, which must be above 0 and
  is 0.0. It happens when the shift was not checked and no shared detail differs: with 0, 1 and 2 shared details on a straight view, and with 0 on a
  view tilted by 3 degrees. The base gives a result for the same drawings. Ridges take the same way in the code; they were not run.
- **G131-2, low:** a rear drawing with perspective can count as checked. Calculated with a camera 12 m from the middle, 6 details over the length are
  checked in 42% of cases, and then 5% of the heights are more than 7 times the stated error off. At 25 m it is 4 times. The runbook should say so.

**What held**

- A low part far ahead was drawn at 0, +3 and -3 degrees. A height that only the rear view shows is within 3 mm; steps, where they are measured, too.
- A straight view with 4 to 12 details was corrected wrongly in 1 to 2% of 1500 calculated cases each, and by little.
- One wrong detail among 4 or 5: 95% of the heights stay within about 2.5 times the stated error. Two wrong ones that agree among 4 are accepted in
  28% of cases, up to 17 times over. The runbook asks for six details to recognise a wrong one.
- A stated tilt with 0, 1 or 3 marks on eight outlines: 95% of the heights are within 2.4 times the stated error. Only a lowest line on the far side
  reaches 3.7 times.
- The 127 depth tests of the author pass here.

## Retest at `20dcc6e02edebc013cf08c77ba6174c821fffeb5`

**Verdict: PASS** once CI is green.

- G131-1 is closed. Seven drawings with steps in the rear view, six of which failed before, give a result. Heights that nothing checks are listed as
  `unchecked`. The author's new test covers ridges too.
- G131-2 is closed by the runbook: perspective is not covered, and it says which details still help.
- 27 tests of rear and tilted views pass here.
