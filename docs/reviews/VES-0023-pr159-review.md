# Review of PR 159: closed outlines without dents

Task VES-0023, independent Claude review. PR 159 (VES-0037), head `f8f826452f22b7f4bb59148c87a2040b558791d0`, base `claude/generators/parent`
at `4af81c1`. The reviewer shares a model with the author. Owner acceptance is open. All pictures are invented.

**Verdict at the first head: not passed** because of D159-1. **At `a6d109b`: PASS** once CI is green.

**Finding**

- **D159-1 (medium):** a thin black line 5 to 7 pixels inside the edge, such as a rubber seal, pulls the outline onto itself. The new step makes that
  worse: from 1.4 to 4.8 pixels off in one case, from 3.3 to 6.1 in another. Some cases of 6 to 8 pixels have no word, and in one of 8.5 pixels the
  report says that the outline was straightened.

**What held**

- 80 real notches, 2 to 10 pixels deep and 12 to 90 wide, with and without a drawn outline: none is laid back without a word.
- Ellipses down to 36 x 24 pixels, slots 10 pixels high, blunt corners of 10 to 60 degrees, waves and roundings of 20 to 80 pixels are at least as
  good as before, and mostly better.
- Faint edges are refused as not found, as before. A grey line beside the edge does no harm.
- The height of a mark now comes from the front view alone if the rear view shows it too.

**Not covered:** real drawings. 180 depth tests pass here.

## Retest at `a6d109b9dff5d8a0196b8f36d3269567c6c20792`

**PASS** once CI is green. D159-1 is closed. The head `d0dce5c` was tested in between.

- Of the cases with a seal 4 to 7 pixels inside the edge, one is still far off, by 8.1 pixels, and it is named. None is more than 3 pixels off
  without a word. A toned, light or white inside gives the same picture.
- The other shapes are as good as before or better. Notches of 10 pixels are partly followed now. Narrow ones, 12 pixels wide, are still cut off
  without a word, as before the change.
- 97 depth tests pass here at this head, and all 212 at `d0dce5c`.

**Findings**

- **D159-2 (low):** in a plain line drawing with a line of 2.4 pixels or more, every closed outline gets one needless note, although it is right
  within 1 to 3 pixels. The line itself is taken for a second edge.
- **D159-3 (medium, older than this change, does not block it):** a dark line all around, 4 to 6 pixels outside a fainter edge, draws the whole outline
  out by 6 to 8 pixels, mostly without a word. The first fit does this already. The same line inside the edge is named.
