# Review of PR 208: rules store, quality concerns, and access for the window, AI clients and the command line

Task VES-0023, independent Claude review. PR 208, head `55a9a1fe66aed86ccc546cde3bb00cdcc9145f62`, base `claude/core/parent` at `9b9bae0`.
The reviewer shares a model with the author. Owner acceptance is open. All drawings, rules and projects are invented.

**Verdict at `55a9a1f`: not passed yet** because of R208-1 and R208-2. **At `041c122`: PASS** once CI is green, see the retest below.

**Findings**, all reproduced through the app or the MCP server

- **R208-1, medium: a withdrawn rule can apply again after damage.** Damaged data is noticed, a damaged key of the row is not. With the version of the withdrawal
  changed from 2 to 0, or its kind damaged, the rule is active again and nothing is reported. With its ID damaged, only the wrong ID is named.
- **R208-2, medium: `delete_unused_drawings` with an empty project ID deletes in all projects.** It is final.
- **R208-3, low:** at 5000 entries a person can no longer withdraw or confirm anything, and an AI client can fill the list with proposals.
- **R208-4, low:** a backup with rules can be restored into a Git checkout. Only drawings prevent that.
- **R208-5, low:** with an unfinished deletion and another process writing for over 10 seconds, the app does not start.

**What held**

- No MCP tool can switch sharing on, place a drawing, or confirm, change or withdraw a rule. A rule from an AI client stays proposed.
- With sharing off, no name or type of a drawing appears in any answer. Sharing counts for one project and ends at once when it is switched off.
- The delete of an AI client left alone what lies in a view, was used in the last 24 hours, or is named by any saved revision.
- PUT of a drawing: without a valid token, digest, name and project not one block is read. It stops after 64 MiB, and a broken-off upload leaves nothing.
- The contract file only adds. 700 tests pass, 52 are skipped.

**Not covered**

- Windows. Real AI clients. Accepting a deviation, which nobody can do from outside yet.
- Whoever holds the REST token counts as a person, and the command line can delete a drawing in use. The pull request says so.

## Retest at `041c122e6ef67b845a62a6263f316b93d18a0e0c`

**PASS** once CI is green. R208-1 to R208-5 are closed.

- A rule history was damaged in 262 ways, one column at a time. A withdrawn or replaced rule never came back, and no entry was lost without a word.
- An empty project ID deletes nothing. A backup with rules is refused inside a checkout. 209 tests pass.
- The limits for new entries (100 and 4000) and the clean-up at a start were read, and are covered by the author's tests only.
- **R208-6, low, open:** if the key of version 1 is stored as a blob, the rule list answers 500 (6 of the 262 cases). A blob sorts after text, so
  the versions arrive in the wrong order. One damaged entry then hides all rules.
