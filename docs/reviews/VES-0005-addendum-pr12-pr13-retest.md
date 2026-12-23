# VES-0005 addendum: PR 12 and PR 13 retest

Claude review, 23 December 2026 UTC. The reviewer shares a model with the authors, and **owner acceptance is
open**. Neither branch was edited.

| PR | Head | Verdict |
| --- | --- | --- |
| 13, combined base | `c98de9c7f39824b8ff13a899b23c2dc90b254e68` | **Pass.** I13-3, I13-4 and I13-5 are fixed |
| 12, desktop studio | `673716822304da87e6285ba662cc879a1d40f146`, base `412d965b038a0b73410437f761dafd5bd129be19` | **Pass, with three low follow-ups** |

## PR 13

Only documents, the register, handoff files and a receipt changed since `412d965`. The README and roadmap now
describe this base. The new example job file was queued and ran successfully. The 409 codes and the PR text are
correct. I13-2 is still open and is assigned to VES-0012. The coordination check and CI pass.

## PR 12: earlier findings

| Finding | Result | Evidence |
| --- | --- | --- |
| D12-1 | Fixed | `types:check` reports schema 1.2 |
| D12-2 | Fixed | No Tauri core permission is granted. The CI window test checks on both systems that a core command is refused |
| D12-3 | Fixed | Rust 1.97.0 is pinned, and the CI log shows it in use |
| I13-1 | Fixed | The PR now targets the VES-0011 branch, and the coordination check passes. The merge commit has no hand edits |

## PR 12: the lead's questions about the window test

**Does the test do what it claims?** Yes. I read the script and the CI logs of both systems. It opens the real
window, creates a project, loads the sample, moves a part and reads the saved value. It closes the window, opens
the project again, reads the same value and then kills the app. Both times it first checks that the API is
running and then that it has stopped.

**Is the debugging port only in the test build?** In this repository, yes. Only `scripts/native-build.mjs` sets
it, and `tauri.conf.json` and the Rust code do not.

**Can it be switched on in a normal build?** Probably yes, but only from outside the app. See D12-4.

## PR 12: new findings

| ID | Severity | Finding | Suggested fix |
| --- | --- | --- | --- |
| D12-4 | Low | Microsoft documents that the `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS` environment variable, or a registry value, is added to an app's own browser arguments. A program already running as the user could therefore open the port in a normal Windows build. This is true of WebView2 apps in general, and `docs/architecture.md` already excludes such programs from its protection. It comes from the documentation and was not tested. The author saw the Edge driver's port ignored, which may have another cause | State this limit in `docs/runbooks/desktop.md`. Removing the variable when the app starts would close the simpler route |
| D12-5 | Low | `npm run native:build` writes to the same file as the normal debug build, `target/debug/ves-desktop`. After a window test on Windows, starting that file opens port 9222 until it is built again | Give the test build its own target directory |
| D12-6 | Low | When a job saves a revision, the Jobs tab refreshes the project once. If that request fails, the window stays on the old revision until the user refreshes it or returns to it. Reproduced with one 503 answer. No data is lost, because an edit against the old revision is refused | Try again on the next poll |

D12-4 source: Microsoft's Win32 reference for `CreateCoreWebView2EnvironmentWithOptions`.

## PR 12: tests

- Type check, build, 16 unit tests and 6 browser tests pass here on Linux.
- An unsaved move survives when a job saves a new revision. The window shows the conflict and does not overwrite.
- Status errors, missing outputs and recovery are shown correctly. Polling stops when the tab is closed.
- The Python source, tests and contracts are identical to the base, so its 339 tests were not repeated.
- PR 12 merges with `c98de9c` without conflicts.

## Not checked

- The desktop window on my own machine. The evidence is the CI logs and the test script.
- macOS.

## Second retest: PR 12 at `caeaeb525ee3e256853b54a7bd7f35b47c3b47ef`

**Verdict: pass, with no open findings.** This head also merges PR 13 at `c98de9c`, with no hand edits.

| Finding | Result | Evidence |
| --- | --- | --- |
| D12-4 | Fixed as far as the app can | The app removes the environment variable before it starts WebView2 on Windows. The runbook states that a registry policy can still open a port. I read the code; nobody has tested the effect on Windows |
| D12-5 | Fixed | The test build has its own directory, `target/window-test`. The CI logs show the window test passing from it on both systems |
| D12-6 | Fixed | The new test returns one 503. It failed twice of two runs with the old code and passed three of three with the fix |

The type check, build, 16 unit tests, 6 browser tests and coordination check pass here. All six CI jobs pass.
