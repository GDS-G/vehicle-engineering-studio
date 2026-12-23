# Review of PR 74: outline editor, first part

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. PR 74 was not edited.

Reviewed: VES-0035 at `ec439a25b7e26f55625c1686ff73a8315c9f0c0c`, compared with `5fa81b3`.

**Verdict: changes needed.** D74-1 holds the merge.

- The author's 32 unit and 33 browser tests pass, one with a real Blender export.
- The curve is the same line as in Python (500 random outlines, 1e-12 mm).
- Moving an outline with its drawing keeps each point on its pixel (3,000 random drawings with turns).
- One drag is one undo step, also with Ctrl+Z in the middle. Double clicks while tracing add no double points.
- 500 points take 3 ms per change.
- On 6,000 random outlines the editor never accepts one that Python refuses. It refuses 16 that Python accepts.
- Nothing in the window suggests that an outline is saved.

## D74-1, medium: points traced after a correction are moved too

The outline remembers how the drawing lay at its first point only. Scale set to half by mistake, four points traced, scale
corrected, three more points traced in the right place. **Move outline with the drawing** then corrects the first four and moves the
last three, one of them from (-2102, 254) to (-5405, 668). Without the button the first four stay wrong. The same happens to points
that were traced on the other side view's drawing.

## D74-2, low: Delete while a point is held

The next point then follows the mouse. Undo repairs it.

## D74-3, low: a straight piece has fewer points than in Python

Between two neighbouring corners the editor gives one piece and Python eight. The shape is the same, but a test against
`fixtures/generators/invented-curves.json` fails in its two-point case.

## Retest at `ed9b68ec148c0ecdee68bbea22b3eb9c49d00f6a`

**Verdict: pass, no open findings.** D74-1, D74-2 and D74-3 are closed.

- An outline was traced half on the left and half on the right drawing. After the left drawing was rescaled, only the left points
  moved. A typed point and the right points stayed. Undo brought everything back.
- The same scale again, another scale and back, and four turns give no false notice.
- The new marks at nose, tail, top and bottom are right on 3,990 random outlines. Adding the suggested points always ends.
- 33 unit and 36 browser tests pass.

Note: a point nudged with the arrow keys after a correction still counts as an old point and moves with the drawing.
