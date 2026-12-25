# Review of PR 224: record of deletions, and builds with a damaged part file

Task VES-0023, independent Claude review. PR 224, head `63329e17d958f9a09fc446c6f0eacc89469f7e5f`, base `34eb6b4`.
The reviewer shares a model with the author. Owner acceptance is open. All data are invented.

**Verdict: PASS** once CI is green. No finding. R216-1, R216-2 and the order of record and deletion are closed.

**What held**

- 10,500 mixed entries, then 11,000 reads, then 8,000 deletions: reads and deletions each keep their own newest 10,000, so reads push out no
  deletion. One more entry takes 2 ms with a full record.
- Job files are recorded before they are deleted; without a record nothing goes. A folder that is held open counts once (read in the code).
- A check of a build with a damaged part file goes on and names the part.
- 113 tests of jobs, drawings and the rule check pass on Linux. The contract files match.

**Not covered**

- Windows, where another program can really hold a folder open.
