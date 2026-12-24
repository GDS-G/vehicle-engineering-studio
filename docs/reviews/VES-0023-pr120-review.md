# Review of PR 120: quality concerns with pictures

Task VES-0023, independent Claude review. PR 120 (VES-0035), heads `a708c22217ccf8cac8ce528379c6c8c227b6622e` and
`d07582ac91782f50f6b072d4fbb17fff7dcd1157`, base `claude/desktop/parent`. The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: PASS when CI is green.** No finding. N116-1 is closed.

- **Concerns never change the result.** With 12 concerns the window still says "Built, 1 check failed, 1 part was not built".
- **Damaged entries do no harm:** markup in title and field, a title that is an object, 5,000 letters, a box of 1e300 mm, a box without size, the
  digest of another picture. No error in the page, no markup run, and the page stays within the window.
- **The model picture** shows the right corner on the right side in all four views. It is the same while the view is exploded, and the main view
  is unchanged, pixel by pixel, after the pictures were drawn.
- **The drawing picture:** 960 random points of a sheet lie in the right place, over six views, four turns and a reduced picture.
- 120 concerns take about 4 s to draw in a software browser. 58 unit tests pass here.
- The second head adds the merge of the parent, which equals the automatic one, a start value of 10 minutes for the time limit of a CAD job, and
  two tests.
