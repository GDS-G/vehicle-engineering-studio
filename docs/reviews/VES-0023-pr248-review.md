# Review of PR 248: a new kind of check no longer breaks the window

Task VES-0023, independent Claude review. PR 248, head `cacf38280d2545a0eb37a2a5d58ad62bd8dd35d0`,
base `3f3eb8a310627f04b409c3ce9ab17a044972599f` (`claude/desktop/parent`).

The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: PASS** once CI is green. One low finding.

## Findings

**W248-1, low, reproduced.** The comment at `checkInWords` says that a field without a name is never left out. A field that
holds text or an object is left out: `{kind: 'a_b', mode: 'inner', gap_mm: 3}` reads "a b, gap 3 mm". No kind of check has
such a field today, so nothing wrong is shown now. Showing text as it is, or a changed comment, closes it.

## What held

- With the contract types of PR 247 and an invented further kind added to them, the type check passes.
- Unknown kinds, unknown limits with and without a unit, yes/no values, nested lists and a missing kind are put into words
  without an error. A kind named like a built-in property is safe.
- The form in the browser: a rule with a gap of 0 accepts `0`, `0.0` and `-0`, and refuses `-1` and an empty field. A rule
  with a gap of 3 still refuses 0. After a change, the fields that the form does not show are sent back as they were.
- An unknown recorded action in the settings gets a sentence of its own instead of an empty place (read in the source).
- The type check, 74 unit tests, the build, and the browser tests for the build rules and the kept drawings and files pass.

## Not covered

The studio itself accepts a limit of zero only when the new kinds of check are connected. Here its answers were stood in for.
The Windows desktop program was left to CI.
