# Review of PR 150: places of quality concerns in the window

Task VES-0023, independent Claude review. PR 150 (VES-0035), head `16cb3e8ee91199e7f3e5f1543b8b56a1cf4faf46`, base `claude/desktop/parent`
at `8c15aff`. Tested at `f56f134`; since then only one browser test and a receipt changed. The reviewer shares a model with the author. Owner
acceptance is open.

**Verdict: PASS** once CI is green. No finding.

**What held**

- A concern never blocks or refuses anything. 20,000 random reports, most with damaged concerns, keep the result that they have without them. In the
  window a passed build with 30 concerns still reads "Built, and its checks passed".
- 30 concerns were shown in the window at once: without a box, with a wrong, turned round, empty or huge one, with an unknown part or view, with a
  picture that is missing, unknown or damaged, and with a part of the picture that lies outside it. All stay in the list, with their title or the
  words "An entry without a description". Every "Show the place" can be pressed, and the view goes on working.
- The mark lies at the right place in the 3D view and in the small picture, and "Remove the mark" stands at the marked concern only.
- A part of the drawing given in pixels needs no scale or position, and is right for a turned picture too.
- 65 unit tests pass here. Of the browser tests at `f56f134` 67 pass and 1 is skipped; those of the build pass again at `16cb3e8`.

**Remarks, no change needed**

- If the part of the drawing lies outside the picture, the drawing's field stays empty without a word.
- No generator writes `box_px` yet: `picture` is always empty in PR 144. So this was tried with invented reports only.

**Not covered:** the desktop window itself (Tauri) and Windows were not run here; CI covers both.
