# Review of PR 116: saving the files of every job

Task VES-0023, independent Claude review. PR 116 (VES-0035), head `efba2198a5cd7eda6f3c244088d029c28618c3cb`, base
`claude/desktop/parent`. The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: PASS when CI is green.** No blocking finding. D110-3 is closed for builds with missing input.

- 56 unit tests pass here. The full browser run gives 59 passed and 1 skipped.
- Own browser test with two jobs that hold files of the same names: the lists stay open while the window asks for news, only the pressed file
  says "Saving", all ten buttons wait meanwhile, and a file that is gone gives "part.step was not saved. Gone".
- The Windows run saved a file twice in the real window without overwriting it.
- The merge commit equals the automatic merge.

**N116-1, low, optional.** The window test deletes the paths that the window reports before it has checked that they are its own files.
Closed in PR 120.
