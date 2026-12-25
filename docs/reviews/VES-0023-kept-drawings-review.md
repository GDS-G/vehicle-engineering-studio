# Early review of the kept drawings in the window (VES-0035)

Task VES-0023, independent Claude review before the pull request opens. Branch `claude/desktop/ves-0035-outline-editor`, first head
`8548f7b95b43069c83f7f62dfa6c868ec62e350f`, against `7962ec5`.
The reviewer shares a model with the author. Owner acceptance is open. All drawings are invented.

**Verdict at `8548f7b`: not passed yet** because of D221-1. **At `f5e5486`: PASS**, see the retest below. The later pull request needs CI and a
look at what is new in it.

**Findings**, reproduced in Chromium with a real service

- **D221-1, medium: switching the AI off waited behind a running upload.** With an upload held for 10 s, an AI could read for 10 s more. The limit is 300 s.
- **D221-2, low:** a second window went on saying "Drawings stay on this computer" after the first one had let the AI in.
- **D221-3, low:** after a lost first list, nothing offered a retry, and the next file met a false question about another window.
- **D221-4, low:** a drawing from the project that another window had deleted could not be kept again, however often one tried.
- Small, by reading: the clean-up could delete a drawing that was used after the list was shown.

**What held**

- Only the listed addresses can be deleted, and only escaped names get through, by reading. The AI switch is off at first.
- 89 browser tests and 71 unit tests pass at the first head, 1 browser test is skipped.

## Retest at `f5e54865a1d815feb0150a85845925e8eb25e23a`

- All findings are closed. AI off took 30 ms during a held upload, and answers that were 4 s old did not switch it back on the screen.
- The second window knew after 3.3 s. A deleted drawing was kept again after one question. A lost list offers "Try again".
- 93 browser tests pass, 1 is skipped. Reading the list again takes about 20 ms with 600 revisions.

**Not covered**

- Windows, the Rust tests and the real window, which the author ran on Linux.
