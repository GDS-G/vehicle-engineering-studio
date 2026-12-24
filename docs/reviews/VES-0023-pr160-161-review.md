# Review of PR 160 and PR 161: generators into main, and register

Task VES-0023, independent Claude review. The reviewer shares a model with the author. Owner acceptance is open.

## PR 160 at `8f9fd94ae13625b1bee352bf712e5469050240f3`, base `main` at `eccf3c4`

**Verdict: PASS** once CI is green.

- It holds the reviewed heads of PR 144, 146, 152 and 154. The merges of PR 144, 152 and 154 and the merge of `main` are exactly what git makes by
  itself. The only commit after them adds one checkpoint.
- **Not covered:** the reviewer did not run the full suite on this head. CI does.

## PR 161 at `4db3f7550258c377da5f3c250fce2460400b6e29`, base `main` at `eccf3c4`

**Verdict: PASS** once CI is green.

- The paragraph about schema 1.5 matches `contracts.py`: tyre sizes, a length more than 1 mm off, and a track wider than the vehicle. The vehicle
  build reports the last two as conflicts. **C136-1 is closed.**
- `outline.py` and its test now belong to VES-0036 only. PR 157 and PR 159 change none of the moved paths.
- **Remark:** a graph node that depends on a tyre size needs version 1.5 too. The guide says so only for 1.4.

**At `b24b2d200bebd059aae1fb754c035a9ba99e69c2`: PASS** once CI is green. This head only adds the merge of `main`, exactly as git makes it, and one
checkpoint.
