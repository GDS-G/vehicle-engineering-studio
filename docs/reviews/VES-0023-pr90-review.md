# Review of PR 90: saving outlines from the studio

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. The pull request was not edited.

Reviewed: VES-0035 at `06f81a16c9c6259093f3d3dbe04311e08e691366`, compared with `07822f7`.

**Verdict: changes needed.** D90-1 holds the merge.

- Slow saves, lost answers, two windows, removing, plan lines traced from the tail and older revisions work.
- A command that arrives late cannot save twice, because its base revision is then out of date.
- The name of the picture is not sent, only its digest.
- 37 unit tests and all 17 outline tests in the browser pass here. The other browser tests were left to CI.

## D90-1, medium: "Keep mine" can overwrite another outline

The editor takes the first side silhouette of the project, whatever its ID. The project has two. One is changed here while somebody else
removes it. The panel says that somebody saved another version. **Keep mine** and **Save outline** then store the line under the ID of the
second outline, whose own line is gone from the project. Older revisions still have it. A window without changes shows the second outline
without a word.

## D90-2, low: a failed refresh after a good save brings the old line back

If the command succeeds and the next read of the project fails, a first outline vanishes from the panel, and a changed one shows its old
points as saved. The next refresh brings the right line. Undo is empty then.

## D90-3, low: the own save is called somebody else's

It happens when the answer and the refresh are both lost and the line is changed again. Nothing is lost.

## D90-4, low: "Keep the millimetres" cannot be saved

Only points and corners are compared. After the drawing was corrected, the project keeps its old place, and a restart brings it back.
