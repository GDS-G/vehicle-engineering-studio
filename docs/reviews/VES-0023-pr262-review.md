# Review of PR 262: rules reach the build, pictures and concerns for AI clients

Task VES-0023, independent Claude review. PR 262, head `81a76c2175ced5b9069476953b8105e8c2996254`, base `claude/core/parent` at `8328935`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass once CI is green.** 32a5aa7 was held back for J262-1. 81a76c2 closes all three findings.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| J262-1 | medium | closed at 81a76c2 | Changing only the wording of a rule in the window ends its `replaces` without a word |
| J262-2 | low | closed at 81a76c2 | A picture is still given if the person ends the sharing while it is drawn |
| J262-3 | low | closed at 81a76c2 | `add_concern` takes a title of one space |

The descriptions below are of 32a5aa7.

**J262-1, reproduced over REST and MCP.** An AI client proposes a 4 mm seam with `replaces` S1. The person confirms it.
The window then saves a change of the wording with the fields that `RuleForm` sends, which do not include `replaces`.
The answer is 200, the rule stays active and `replaces` is null. S1 with 3 mm and the rule with 4 mm now both count.
The cause is `fields.setdefault("replaces", None)` in `RuleStore.change`. A request without the field should keep the old value.
The window also does not show `replaces` or `only_project` at the moment of confirming, so a person can switch a public rule off
without being told. The screens for it should reach `main` together with this change.

**J262-2, reproduced.** Sharing is checked before the drawing, which took 1.7 to 3.1 s here, and not again when the picture is recorded.

**J262-3, reproduced.** The concern is stored and listed with an empty line as its title.

## Retest at 81a76c2

- With the requests of today's window a change of the wording keeps `replaces` and the vehicle.
- Confirming a rule with either is refused as `not_shown`, also with a wrong value or with only one of two named. Naming both confirms it.
- A rule without them confirms as before. The same key with an explicit null is refused.
- A picture is refused if sharing ends while it is drawn. A concern without words is refused; a zero-width space still counts as a word.
- Until the window has its new screens, a person cannot confirm such rules there and is told why.

## What held

- Rules are frozen at submission. A rule for another vehicle was listed in `rules_given` at 048d611; 32a5aa7 corrects that.
- A generator that takes no rules now says so, with the reason for each confirmed rule of the data folder.
- No picture without sharing. Each picture is recorded. All five views of a whole invented car show it from the right side.
- No MCP tool closes a concern, confirms a rule or changes the sharing.
- Concerns: the same request gives the same entry, other input is refused, the 51st open one is refused, a stale or second close is refused.
- Backup, verification and restore keep all concerns and rules, and the restored folder has the sharing switched off.
- An older rule report without the new fields is still readable.
- C260-3 is closed: with one shortened report the five false losses are gone and the twelve real ones stay.
- Tests on Linux: 268 passed in the affected files without CAD at 048d611, 122 in five files at 32a5aa7,
  192 in seven files at 81a76c2.

## Not covered

The full suite and Windows, which CI runs. A generator that uses the rules, because there is none yet.
