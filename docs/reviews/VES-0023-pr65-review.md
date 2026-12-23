# Review of PR 65: only the affected parts are marked

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. PR 65 was not edited.

Reviewed: VES-0032 at `72695a6c02b68b78322ab45f584be52daa21ec12`, compared with `06d630f`.

**Verdict: pass, no findings.** D21-1 is closed.

- 26 unit and 27 browser tests pass, one with a real Blender export.
- The new browser test fails with the old marking code.
- A lost file on a part revision that no placed part uses stays in the list as an error. No instance is marked.
- The refused-recipe test requires the field name again.
