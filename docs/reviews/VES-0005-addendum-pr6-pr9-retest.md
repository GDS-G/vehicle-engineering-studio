# VES-0005 addendum: PR 6 and PR 9 retest

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author, and **owner acceptance is
open**. Neither branch was edited. Tests ran on Linux.

| PR | Head | Verdict |
| --- | --- | --- |
| 6, assembly contracts | `e697b868585c4026f4fa86980226d0e3b4422775` | **Pass.** This replaces the earlier fail |
| 9, coordination guard | `42199a8339a7ceedf94d2ac9820a06a6847efca6` | **Pass.** Follow-ups fixed |

## PR 6

| Finding | Result | Retest |
| --- | --- | --- |
| R6-1 | Fixed | The real PR 5 build at `e97f3e1` reads, replays and writes a 1.0 store made by the new build. The reverse also works. No stored text contains an `assembly` key. After a 1.1 write, the old build refuses the store with `unsupported_store` |
| R6-2 | Fixed | Five instances nested at 600,000 mm each: `inspect` works, and REST `/findings` returns 200 |
| R6-3 | Fixed | Mate partners can be swapped after `disconnect_sockets`. An instance can move to the root after `remove_joint`. Retries replay, older revisions keep the mates, and an unknown ID gives `not_found` |
| R6-4 | Fixed | A near-maximum part, indented and escaped, is 2,419,712 bytes. REST accepts it. The CLI passes the size check. One byte over 4 MiB returns 413 |
| R6-5 | Fixed | A delayed opener leaves version 2 in place, and no other writer can act between its read and write |
| R6-6 | Fixed | A quaternion 0.99e-6 off unit length changes a 1 km vector by less than 0.000001 mm |

**R6-8, low, new. Opening a store now needs the write lock.** `src/ves/service.py:103`.
- While another process held the lock, opening the store to read a project waited 10 s and failed with
  `database is locked`. At `7801ed4` the same read took no measurable time.
- PR 5 behaves like the new code, so this is no worse than before PR 6. Normal writes are short.
- Fix: read the version first, and take the lock only when the store needs creating.

**Still open from the first review, and not claimed as fixed:**
- R2-1: NaN, infinity, an invalid Unicode character and a very large revision still return 500.
- R2-2: opening a new store from eight processes failed in 10 of 200 opens.
- R2-3: the CLI still prints a traceback for a corrupt store and for a very large revision.

**Effect on PR 8.** The new 500-character limit on text parameters is not in the PR 8 recipe contract. See
C8-1 in `VES-0005-pr8-cad-review.md`.

## PR 9

| Finding | Result | Retest |
| --- | --- | --- |
| A9-1 | Fixed | An integration branch carrying the merged task's own receipt passes `check` and `checkpoint` |
| A9-2 | Fixed | A receipt under another task's filename is refused |
| A9-3 | Fixed | A path with a leading space is refused as out of scope |
| A9-4 | Fixed | A null `base_branch` is accepted without a traceback |
| R6-7 | Fixed | The architecture, operator and system register documents match schema 1.1, five MCP tools and store version 2 |

- The retests of R4-1 to R4-7 still pass. Changing a task's own scope now prints a review note.
- The workflow now lists `edited`, which covers a changed target branch. This was read, not tested live.
- `checkpoint --base HEAD` still skips the check of committed changes. CI catches them.
- The lead reported that `452fc9a` was published before its checkpoint. `42199a8` adds it, and CI passed.

## Test runs
- PR 6: 87 tests. PR 9: 108 tests. Lint, format and the contract check pass on both.
- GitHub CI passed on Linux and Windows at both heads.

## Not checked
- Windows by hand, and live retargeting on GitHub.
