# VES-0005 review: PR 12, desktop studio

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author, and **owner acceptance is
open**. PR 12 was not edited.

Reviewed: PR 12 at `7eae94f5d0ff389ebaf0a1f14c657a98b8de2c34`, base `e697b868585c4026f4fa86980226d0e3b4422775`.
The review began at `b04a28d`, which failed its Windows CI job. Tests ran on Linux.

**Verdict: pass with follow-ups.** The token stays out of the page, and stale or unanswered edits are safe.

## Findings

**D12-1, medium. PR 12 stops building once PR 11 merges.** `apps/desktop/src/contracts.gen.ts`.
- The branches merge without conflicts, but `npm run build` then fails because the generated types are out of
  date. This is the intended guard.
- After `npm run types`, the build and unit tests pass on the merged code. The five browser tests also passed
  with PR 11 at `f2ca8d4` and PR 12 at `b04a28d`.
- Fix: whichever PR merges second regenerates the types.

**D12-2, low. The window has more permissions than its description says.**
`apps/desktop/src-tauri/capabilities/main.json`.
- The description says the window can call only this app's own command. `core:default` also grants Tauri's
  default core commands. The page imports only `invoke` and `isTauri`.
- Fix: remove `core:default` if the app still works without it, or correct the description. Removal was not
  tried here.

**D12-3, low. The Rust compiler version is not pinned.** `Cargo.toml`, `.github/workflows/desktop.yml`.
- npm packages, Rust crates, Python packages and GitHub Actions are all locked. CI uses whatever Rust version
  the runner has. `Cargo.toml` sets a minimum only.
- Fix: add `rust-toolchain.toml`.

**Fixed during review: the studio could not start on Windows.** At `b04a28d` the API address in the log carried
colour codes, so the launcher never recognised it. The Tauri shell read the address the same way. `7eae94f`
fixes both, adds tests, and passes CI on Windows.

## Checked and sound
Both browser modes, live source and production build, were probed at the final head.
- **Token:** 64 random hexadecimal characters. It is absent from launcher output, the launcher's command line
  and the pages, scripts and API answers sampled. The API refuses calls without it.
- **Network:** the page and the API both refuse connections on the machine's outside address.
- **Origin checks:** a foreign site, a null origin, another local port and a same-site request get 403. So
  does a foreign host name pointed at the local address.
- **Files:** the live-source server refuses files outside `apps/desktop`, including the project store.
- **Shutdown:** the API stopped within 0.1 s after a normal stop and after the launcher was killed.
- **Tauri shell, by reading:** only GET and POST under `/v1/` to the fixed local address, no proxy, no
  redirects, and a content policy limited to the app itself.
- **Edits:** a stale move is refused and shown beside the current position. A lost answer resends the same
  command and key. The position fields lock while an answer is pending.

## Test runs
- 16 unit tests, the build and 5 browser tests against the real API pass. npm reports no known vulnerabilities.
- GitHub CI passed on all six jobs. The Linux job drives the real Tauri window and kills it.

## Not checked
- The Tauri window by hand. On Windows, CI builds it and runs its unit test but does not open it.
- macOS, screen readers and large assemblies.
- As the runbook says, other programs on the same computer can use the browser-mode port.
