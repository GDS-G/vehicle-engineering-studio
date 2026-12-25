# Review of PR 260: comparing two builds over MCP

Task VES-0023, independent Claude review. PR 260, head `bbec1ae1ff1066f3d6858d30bddac7e32e2acc9a`,
base `claude/core/parent` at `42d7ecc`. An earlier head, `f10a694`, did not pass.

The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass once CI is green.**

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| C260-1 | medium | closed at `bbec1ae` | A good check that is gone was not mentioned |
| C260-2 | medium | closed at `bbec1ae` | Checks did not pair with the new sentences of PR 258 |
| C260-3 | low | open | Different names if only one report file can be read |

### C260-1, reproduced, closed

In a copy of a real job of an invented car, 12 passed checks were taken out of the later report. At
`f10a694` the comparison showed no difference at all. At `bbec1ae` each is listed with an empty `after`.

### C260-2, reproduced, closed

PR 258 ends sentences with a reason or a place. A check that went from good to not measured then looked
like a new one. All eight changes tried between good, failed, not measured and gone now pair rightly.

### C260-3, reproduced

If only one of the two report files can be read, its checks are named by their sentence and the others by
their details. With 12 checks removed, 17 were listed as gone and 5 counted as new.

## What held

- A build compared with itself shows no difference.
- `submit_command` answers without the design, and `get_project` still reads it (read in the code).
- 109 tests of the four affected files pass on Linux.

## Not covered

- The full test suite and Windows, except through CI.
