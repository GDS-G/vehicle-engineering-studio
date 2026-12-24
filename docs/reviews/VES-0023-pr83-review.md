# Review of PR 83: outlines in the project, schema 1.3

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. The pull request was not edited.

Reviewed: VES-0034 at `8ba067d2a03beecd9059b4c61e140a80be0dfba7`, compared with `a573ddb`.

**Verdict: pass, no findings.**

- About 2,500 random commands agree with a simple model of the project: define, replace, remove, rollback across versions, replays,
  stale and dry-run commands, refusals. Every old revision stays as it was.
- Old commands store the same bytes as the build before. A store made by that build replays its requests in the new one.
- Extra fields, such as a picture or a file name, are refused. Only the text in `provenance` is free.
- 688 tests pass and 51 are skipped, because Blender was not set for this run.

Known and stated by the author: exactly upright lines are slow to check. Reading 8 of them with 500 points takes 4.6 s, and a command
holds the store meanwhile. With `src/ves/outline.py` from PR 82 it is 0.1 s, so that should land before the studio saves outlines.
