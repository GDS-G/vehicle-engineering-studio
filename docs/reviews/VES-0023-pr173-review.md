# Review of PR 173: seams between panels

Task VES-0023, independent Claude review. PR 173, head `c83575b6eb1b539740372c1b1056f70e9c330551`, base `claude/generators/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict at the first head: not passed** because of G173-1. **At `bd7f116`: not passed** because of G173-6; a pass given for a short time was withdrawn.
**At `e90e85e`: PASS** once CI is green.

The reviewer drew its own seams (panel 0.6, seam 0.2, blur 0.7 pixels, noise 0.01) and marked them roughly, with `reach_px` 6.

**Findings**

- **G173-1, medium: where a seam ends on another one at an angle, the line turns onto that one without a word.** 70 random cases for each row, marks with
  1 pixel of noise. Wrong means a point more than 2 pixels off the marked seam, without `hidden` or `swerves`.

  | Angle | End of the mark beyond the junction | Wrong | More than 5 pixels | Worst |
  | --- | --- | --- | --- | --- |
  | 25 to 60 degrees | -3 to 3 pixels | 1 | 0 | 2.9 |
  | 25 to 60 degrees | 0 to 6 pixels | 28 | 7 | 7.9 |
  | 25 to 60 degrees | 4 to 10 pixels | 48 | 30 | 10.2 |
  | 60 to 120 degrees | -3 to 3 pixels | 1 | 0 | 4.1 |
  | 60 to 120 degrees | 0 to 6 pixels | 2 | 0 | 4.3 |
  | 60 to 120 degrees | 4 to 10 pixels | 6 | 1 | 6.0 |

- **G173-2, low: white paper 4 to 7 pixels away pulls the line.** A seam 2 pixels wide is 1.7, 2.2 and 2.5 pixels off at 5, 6 and 7 pixels, and its width
  reads 5.2, 6.3 and 7.4. Only the last is named. The brightest place within 8 pixels sets the level at which the width is read.
- **G173-3, low: seams wider than about 14 pixels.** A width of 16 reads 14.5. At 20 the line is 3.2 pixels off with a width of 4.9, though the result names
  hidden stretches and dents. The runbook states no limit.

**What held**

- Widths from 1 to 14 pixels: 0.1 pixels off, also with `reach_px` 20. Bright seams, seams between panels of unlike brightness and shaded panels: 0.2.
- Circles from radius 7 on: 0.2 pixels off, radius 5: 0.6. Open seams from 6 pixels length on are found.
- Dark glass from 5 pixels away does no harm. A plain edge of paper gives `faint`. A stretch of 60 pixels without the seam is named.
- Sharp corners are cut by 1.2 to 1.5 pixels. A line of 2,300 pixels takes 1 s of processor time.
- 253 depth tests pass here.

**Not covered:** real art, and how often a note is needless.

## Retest at `bd7f1166df5815be89352f8695f2875dd86f93d2`

G173-1 to G173-3 are closed.

- **G173-1:** 400 seams that end on another one, straight or strongly curved, at 25 to 120 degrees, with the mark 3 pixels too short to 8 too long. One is
  wrong without a word, by 2.0 pixels sideways. X crossings: 6 of 180, worst 3.2. Where the other seam only begins there: 4 of 160, worst 2.6.
- **G173-2:** at 6 pixels from paper the line is 0.2 pixels off. With 4 pixels clear it is still 1.7 off; the runbook names that zone.
- **G173-3:** the runbook states a limit of about 12 pixels.
- **New in this head:** closed outlines go to a faint edge at the mark. Of 600 older cases with seals 253 are right, 212 before, and none is wrong without
  a word. In 360 rough outlines with a faint edge or line beside them no right one became wrong without a word.
- 288 depth tests pass here.

**New findings**

- **G173-6, medium, blocks this head:** the new step `to_mark` draws closed outlines away from a right edge. With a dark seal all around and a mark shifted
  by 4 pixels, 8 of 48 outlines that were right before are now wrong. Each is named as a swerve, so none is silent. In a trial of the lead a rough mark
  with a fainter line running beside the outline had the same effect, and the result left the 10 mm goal. The reviewer first rated this low and passed the
  head; that was wrong, because it makes right results worse. A fainter line 3 to 5 pixels outside with a mark that is rough by 3 pixels alone does not
  show it: 450 invented outlines, all within 1.7 pixels, before and after the change. The painted edge must also wobble, see the next retest.
- **G173-4, medium, there before this pull request, not blocking:** if the mark of a closed outline cuts a round corner far beyond `reach_px`, the outline
  follows the mark without a word. With two points for each corner of radius 53 to 106 it is up to 34 pixels off. The runbook asks for a point at every
  bend.
- **G173-5, low:** at an X crossing a seam may end up to 10 pixels early without `short_ends`.

## Retest at `e90e85e72a2b1d20c502bf76846ccf942a97515c`

Only the difference from `bd7f116` was reviewed. G173-6 is closed.

- **Reproduced:** 360 invented outlines whose painted edge wobbles by 1 to 2 pixels, with a line 3 to 5.5 pixels outside and a mark between the two. At
  `bd7f116` 16 that were right on the merged branch became wrong. At this head it is none, and all counts are those of the merged branch.
- **The 600 older cases with seals:** 228 right, 212 on the merged branch and 253 at `bd7f116`. 5 that were right on the merged branch are now wrong, and all
  of them are named. The new conditions give up part of the earlier gain and make fewer right outlines wrong.
- **360 rough outlines** with a faint edge or line beside them: the same counts as on the merged branch.
- The new test fails at `bd7f116` and passes here. 292 depth tests pass here.
- G173-4 and G173-5 stay open for the next pull request. A faint edge at the mark beside a strong one is still missed, but named.
