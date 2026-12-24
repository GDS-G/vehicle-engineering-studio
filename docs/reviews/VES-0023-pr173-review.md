# Review of PR 173: seams between panels

Task VES-0023, independent Claude review. PR 173, head `c83575b6eb1b539740372c1b1056f70e9c330551`, base `claude/generators/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: not passed** because of G173-1.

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
