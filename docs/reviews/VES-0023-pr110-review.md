# Review of PR 110: Build tab

Task VES-0023, independent Claude review. PR 110 (VES-0035), head `be03b892bb474afa7d12ac88a849a75f2d4cf703`, base `claude/desktop/parent`.
The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: changes needed.** D110-1 (medium).

- 55 unit tests and 59 browser tests pass here. The Rust code was read; its tests ran in CI only.
- Saving takes only a file named in the job, checks its hash, reads it back and never overwrites a file.

**D110-1, medium.** The window can say "Built, and its checks passed." although the report says otherwise. With `checks: pass` in the job, all
of these reports gave that sentence:

- a check that is not measured or has an unknown result
- a failed check without words, or a failed part without a name: both disappear while the report is read
- a part with result `fail`, `incomplete` or none, if no single check of it failed
- no parts, parts that are not a list, no report at all, or a report that says `fail` or lists something left out

**D110-2, low, from reading.** A part that the report calls built but that is missing in the 3D file is left out of the view without a word.

## Retest at `88bd70cd5e9341c7129c9a4babc0b98dd06a276b`

**Verdict: PASS when CI is green.** D110-1 and D110-2 are closed.

- 1,420 damaged reports, 20 wrong values in each of 71 places of a passing one: none crashes, and none says "passed" when a result, a part
  or a check in it is failed or unknown.
- The view names built parts that are missing in the 3D file.
- 56 unit tests and 59 browser tests pass here. The one with a real Blender export was skipped.
- Not tried: a real build, because no generator is connected, and the real desktop window.

**D110-3, low, optional.** A report that says pass but lists something under `missing` or `conflicts` still gives "Built, and its checks
passed." The lists are shown below the sentence.
