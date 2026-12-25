# Review of PR 247: which rule counts, and which places were measured

Task VES-0023, independent Claude review. PR 247, head `8436bf6ad6de3b2ee73359d9c42074ef81f843c7`,
base `75b901ceedc313797dd0e209d920d495c1f6f197` (`claude/generators/parent`).

The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: PASS** once CI is green. One low finding.

## Findings

**D247-1, low, reproduced.** `LeftOut.reason` and `MissingPart.reason` may have 2,000 characters, as many as
`Finding.reason`. `check_build` puts words in front of them, so a reason near that limit no longer fits.

- A place left out with a reason of 1,970 characters: `check_build` raises `ValidationError` from `_unseen`. There is
  no report at all, although 1,940 characters work. In a job this is not one of the errors that `rule_job.check` names.
- A missing part with a reason of 2,000 characters: S5 and S6 become `not_checked`, "The result of the check does not fit
  a report". S6 should be `not_met`.

A shorter limit for the two new fields, such as `Reason` with 500, or cutting the text closes it.

## What held

- **One rule for each part.** 15,000 random rule books, made with the real add, change, confirm and withdraw calls, with
  random parts, missing parts, seams and left out places. The kernel was replaced by random answers. For each of 48,722
  pairs of rule and seam, and for each part under S6, exactly the expected rule was asked. The expectation was written
  apart from `counting`. With a fault put into `counting` on purpose the same probe reported it.
- **No place is lost.** In the same runs each planned place stood in exactly one of the three lists, no rule was `met` with
  an open place, a missing part was always `not_met` under S6 or its replacement, and each report was read back unchanged.
- **Older data.** A rule book, a subject and a report written by the base version load. The digest of the rule is the same.
- **A real car body.** The generated car without its hood, with a rule for the front doors and one for this vehicle: the
  seam of the hood is not measured, the trunk opening is partly measured, both with the reason, and the two rules count
  instead of S1 and S6.
- **`joint_width`**: 60 random pairs of bars, tilted against each other and turned in space, agree with the calculated gap
  within 0.1 mm. **`thickness.py`**: a ball, a tube, a sheet with a thin patch, with a rib and with a block come out right.
- 161 rule tests pass, and the tests of the rule job and the rule store. Ruff and the contract check are clean.

## Not covered

`thickness.py` and `joint_width` are not connected to a rule yet, so only the functions were measured. The window does not
show the new fields yet. Real vehicle pictures were not used.
