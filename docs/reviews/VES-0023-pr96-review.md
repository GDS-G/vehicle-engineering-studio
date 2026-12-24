# Review of PR 96: the project folder in the desktop runbook

Task VES-0023, independent Claude review. PR 96 (VES-0035), head `3fbc44196734423a28a819eddfc9aecb94d3adea`, base
`claude/desktop/parent` at `b61317a`. The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: pass, once CI is green.** CI was still running at the review.

- Only `docs/runbooks/desktop.md` and a checkpoint change.
- The order of the folders, the Windows folder, the note about older projects and the printed folder match PR 93 at `75935d3`.
- The text is wrong without PR 93. The two go to different parent branches, so they must reach main together, or PR 93 first.
- 38 coordination and document tests pass.
