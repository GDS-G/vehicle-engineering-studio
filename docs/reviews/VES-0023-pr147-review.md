# Review of PR 147: openings traced in the window

Task VES-0023, independent Claude review. PR 147 (VES-0035), head `b0b60d7d8bfc8cbc2c403abc0c1d38956777b5c1`, base `claude/desktop/parent`
at `7db2db7`. The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: PASS** once CI is green. No finding.

**What held**

- 4,000 random openings in all six views: the service accepts each of the 3,423 that the window lets through. The window refuses 577 as crossing
  themselves, and the service 572 of them. The other five only just touch themselves.
- Points keep their exact place from the view to the project and back, in all six views.
- A front or rear silhouette cannot be saved from the window. It has the side outline, the plan outline and openings, and in the front and
  rear view only openings. The service refuses such a silhouette as well.
- An opening on one side of the front, rear or plan view is shown on the other side too. One that ends in the middle is accepted in the plan,
  and in the front and rear view the panel asks for the whole opening.
- 64 unit tests pass here. Of the browser tests 66 pass and 1 is skipped, on a fresh build of the app.

**Not covered:** the desktop window itself (Tauri) and Windows were not run here; CI covers both.
