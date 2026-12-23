# VES-0023 review: PR 27, preliminary test purpose

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. PR 27 was not edited.

Reviewed: VES-0022 at `4cb50b68dacc8c12a0ad80b1deeb99fea3fb5624`, base `claude/cad/parent` at
`d5b3fc79ad18c19faf38d6f1a02eddf770a29dc9`.

**Verdict: pass, once CI is green.** There are no findings.

## What was tested, on Linux

- **Suites:** 153 CAD, 97 Blender and 205 other tests pass. Lint, format, contracts and the coordination check pass.
- **Old stores:** a part built by the CAD code from PR 20 was submitted again with this version. It was recognised and added
  no revision, so stored synthetic parts still match.
- **Changing the purpose:** a preliminary recipe under an existing part revision was refused with `recipe_conflict`. As a new
  revision it was built, and its provenance starts with `PRELIMINARY TEST.`
- **Safeguards:** the new tests fail when the parent's purpose check or the label is removed.
- **Gate:** the recipe accepts only the two test purposes. Approved vehicle geometry is still refused.

## Notes

- The label says what the caller declared. A later revision of the same part can be submitted as synthetic and then has no label.
  VES cannot detect that, as the PR says, so the vehicle generator must always set `preliminary_test`.
- The Blender code does not read provenance, so a GLB made from a preliminary part has no label, like the STEP and BREP files.
- `capabilities.py` line 54 and `operators.md` line 58 still say "synthetic". Both files are outside this task's paths.

Not tested: Windows outside GitHub. Some GitHub checks were still running at review time.

## PR 30: this change into `main`

PR 30 (`claude/cad/parent` into `main` at `9092e79305a25b27ee729e3b1753b3ef9b4c5152`), head
`485d6a904fc9ab6436c25e55287079296c8e4b92`: **pass, once CI is green.** Its merge commit `9db2044` has the same tree as the
reviewer's own trial merge of `4cb50b6` into `main`. After it comes one checkpoint file and nothing else. The bounds commit
`bfa2635` is not included. On this head 153 CAD, 97 Blender and 237 other tests pass.
