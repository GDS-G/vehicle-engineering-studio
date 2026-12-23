# VES-0023 review: PR 19, Blender bridge packaging

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. PR 19 was not edited.

Reviewed: VES-0013 at `5b636557317c507b23699292260490f812a237df`, base `claude/mesh/parent` at
`ad83a52555bf610d08c04497fbb947a71c9a92df`.

**Verdict: pass.** One low finding, older than this PR, does not block the merge.

## What was tested, on Linux

- **Suites:** 97 Blender tests with Blender and the validator required, 99 CAD and 205 other tests pass. Lint, format,
  contracts and the coordination check pass. All 12 GitHub checks pass, including Blender on Windows.
- **Package:** the author's test installs the wheel in a clean environment and exports from it. A second wheel, built by
  the reviewer from the source archive, also carries an identical worker script.
- **Limits and stops:** normal output, a folder name with spaces and accents, no memory limit, 100 MB, a negative limit, an
  immediate cancel, a zero timeout and a cancel function that raises. Every failure wrote a failed `report.json` and
  left no GLB. Codes were right where one applies.
- **Child processes:** read in the code and covered by the author's two tests, which pass here and on Windows.

## M19-1, low: a relative `VES_BLENDER_PATH` fails late

The version check accepts a relative path, but Blender then starts in another folder and is not found. The run ends as
`blender_failed` with exit code 127. The base has the same fault, with a `FileNotFoundError`. Making the path
absolute in `find_blender` fixes it.

## Notes

- `docs/architecture.md` still says the bridge needs a source checkout. The author reported this; the lead owns that file.
- Not tested by the reviewer: death of the calling program, macOS, or Windows outside GitHub.
