# Review of PR 309: who changed a rule, and an hour for a vehicle build

Task VES-0023, independent Claude review. PR 309, head `a1c7939be45a830443fdcb0baf9d4ea785f3adaa`, base `4cd76a6` of
`claude/core/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All data are invented.

**Verdict: pass** once CI is green.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| J309-1 | low | closed at a1c7939 | One damaged note about who changed a rule made the whole list of rules answer 500. |

**J309-1**, found at 9c2b710. A note with half a character (`"\ud800"`) or with 200000 nested brackets broke `GET /v1/build-rules`, which
reads such a store without a fault at 4cd76a6. A name of 3 million characters was given out in full. Now only short words count, one reader
serves all three places, and a repeated request against a damaged note is a conflict and no fault of the service.

## What held

- 17 kinds of notes, sound and damaged, through the store and the API at a1c7939: always 200, and what cannot be read is null.
- Damaged times, and versions or IDs of another type, hide no rule.
- 3600 s stands the same in the job type, the schema text, the decision record and the tests.
- 172 tests of the rule store, the jobs and the vehicle job pass on Linux; contracts, lint and format pass.

## Not covered

- Windows, and a build that needs more than half an hour.
