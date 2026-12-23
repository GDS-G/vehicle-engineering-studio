# Review of PR 54: damage findings and field names

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. PR 54 was not edited.

Reviewed: VES-0030 at `ca13c8cb332f9c7b89a215dcc5d6c375faddd6ab`, compared with main. A first look was at `4a6f3d9`.

**Verdict: pass, no open findings.** J25-1 is closed. D21-1 is closed in the service; the desktop does not use `part_revision` yet.

## What was checked

- 21 job columns were set to 28 odd values each; 575 rows could be stored. All 312 rows that break the job list are named by the
  backup. Every damaged store was saved with `--allow-damaged`, verified and restored.
- The REST service could list the jobs of every store that the backup calls clean.
- About 4,100 refused recipes and assemblies: no message repeats an input value. Plain field names chosen by the sender do appear,
  as intended.
- 155 backup, core and job tests, ruff, contracts and the coordination check pass.

## Changed databases inside a backup

| Change | Digest kept | Digest in the manifest remade |
| --- | --- | --- |
| Job with an unknown status | refused | reported as damage |
| Job deleted, or its file list changed | not tried | refused |
| Wrong project revision, or jobs without a project | not tried | reported as damage |

A change to another valid value is not noticed once the digest is remade, because the manifest is not signed. That was so before.

## Fixed during the review

- J54-1, low: a job with a lone surrogate in `params` or `report` passed the backup, but the job list of the service answered 500.
- J54-2, low: a job ID or file list that is not valid UTF-8 stopped every backup, also with `--allow-damaged`.
