# Review of PR 190: build rules on a page, tests in parallel

Task VES-0023, independent Claude review. PR 190, head `f9dc8643c5e7345b8da78ac08b9ec1ab2da41675`, base `main`.
The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: PASS.** CI is green on Linux and Windows.

**Findings**, all low, closed by PR 192

- **R190-1:** T6 (within 10 mm of the drawings) and T1 (written dimensions win) can't both hold where a drawing disagrees with its dimension by more.
- **R190-2:** S5 says the shared volume is zero; the generator accepts up to 10 mm³ where parts touch.
- **R190-3:** S4 (sheet of 1 mm) does not say that bodies are still built with a wall of 30 mm.

**What held**

- No test depends on the order: all tests outside the CAD ones, in a shuffled order with 4 workers, 1224 passed and 6 skipped.
- The tests keep their files in their own folder. The CAD tests in parallel, and Windows, were judged by CI only.
- The page names no car, no drawing and no link. No two open tasks own the same path.
