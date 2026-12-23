# VES-0023 review: PR 21, project picker and revision history

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. PR 21 was not edited.

Reviewed: VES-0021 at `48130582bf444fb3242db3de87da5cdeabbd97bb`, base `claude/desktop/parent` at
`ad83a52555bf610d08c04497fbb947a71c9a92df`.

**Verdict: pass.** Two low findings do not block the merge.

## What was tested, on Linux

- **Suites:** the desktop build, 17 unit tests and 9 browser tests pass. The coordination check passes. All six GitHub
  checks pass, including the native window on both systems. No Python file changed, so the Python suites ran only there.
- **Large real store:** 1,203 projects made through the API were listed in about 0.3 s, and search found the last one.
  A project with 615 revisions listed all of them, 614 to 0, with no gap or repeat.
- **Unsaved move while another client saves:** the typed value stays, nothing is saved, and the window shows the conflict
  with "Apply to revision 95" and "Discard my move".
- **Old revision open while another client saves:** it stays open and read-only, and the list still adds the new revision.
- **Slow "Show older revisions" and a stopped service:** the list stays visible, says it is not current, and recovers.

## D21-1, low: a missing file marks instances that do not use it

A missing-file finding names a part, but not its revision in a separate field. The window therefore marks every
instance of that part. With one wheel on revision 2 and three on revision 1, a file missing only from revision 2 marked
all four as errors. The finding was simulated in the browser, in the form the service returns. The message does name
the revision. A proper fix needs the core finding to carry the part revision, so this is for a later core task.

## D21-2, low: a late answer can replace a newer project list

Two refreshes can overlap. When the first answer arrived last, the older list replaced the newer one and a new project
vanished until the next refresh. Ignore any answer that is not from the latest request.

Not tested: macOS, or Windows outside GitHub.
