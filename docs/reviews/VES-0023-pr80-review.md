# Review of PR 80: plan outline and Back button

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. The pull request was not edited.

Reviewed: VES-0035 at `9b868b3e1324b76ef28a7e787b1ce601d6c9daa6`, then `38e6530917d892baab60671bf961c94f351f24e5`.

**Verdict at the first head: changes needed. At the second head: pass.**

- All 9,000 random plan outlines are accepted or refused as in Python.
- Two quick Backs, a far Back, a typed address and a bad address all ask first and keep the address of the project.
- The side and the plan outline have their own undo. The Top and Under views give the same points.
- 36 unit and 38 browser tests pass at the first head. The second head changes only `outline.ts` and its test; its unit tests pass.

## D80-1, low: a line traced from tail to nose is cut differently (closed)

The editor walked from the tail, the generator always walks from the nose. Near square bumper corners the lines were up to 98 mm
apart, in 1,858 of 49,497 invented plans. 20,000 smooth plans did not differ. At the second head 5,872 lines, 870 of them traced from
the tail, agree with Python to 1e-8 mm.

Note: on wild lines, adding the suggested point at the widest place can make the line swing too far (186 of 2,631). It did not happen on
3,771 car-like lines. The panel names it and undo takes it back.
