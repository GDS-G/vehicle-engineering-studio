# VES-0023 review: PR 29, drawing overlay

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. PR 29 was not edited.

Reviewed: VES-0029 at `e1a051e814dcc4808d9e6fad55dec7357b6fb366`, base `9092e79305a25b27ee729e3b1753b3ef9b4c5152`.

**Verdict on `e1a051e`: changes requested, for D29-1.** Scale, position and privacy work, and D21-2 is fixed. **The retest at
`0d2a3ac` and the final check at `870adb2`, both below, pass.**

## D29-1, medium: large drawings disappear

With a drawing over the model, set its scale and press Fit. Once the drawing's longest side is about 20 m or more, it is
no longer shown. The panel still gives the scale and no message appears.

| Picture | Shown | Gone |
| --- | --- | --- |
| Side view, 1600 x 800 px | 18 m wide | 20 m wide |
| Top view, 800 x 1600 px | 8 m wide, 16 m high | 10 m wide, 20 m high |

A single sheet with several views of a truck can be that large. Zooming out does not help, because Fit has already moved the camera.

Cause, from reading `scene.ts`: `hang()` puts the picture 20,000 mm behind the model, and `fit()` moves the camera away in proportion to
the size. The flat camera ends at 50,000 mm, so a camera more than 30,000 mm away cannot see the picture. In a narrow window
the camera moves farther back, so the limit should be lower there. That was not tested.

**Suggested fix:** in the flat view, keep the camera within a fixed distance, because distance changes nothing on screen there. Or put the
picture just inside the far limit of the current camera. Add a test with a 40 m picture in Behind and Over.

## D29-2, low: an older picture can replace a newer one

`loadDrawing` uses whichever file finishes last. A 12000 x 9000 px picture was chosen first and a small one right after it. The large one
replaced the small one, and in a second run with a delay it also wiped marks already placed. A picture removed while its replacement was
loading came back as that replacement. The panel shows the file name, so the user can notice. This is the same kind of
fault as D21-2, so the same fix fits: only the latest request for a view may change it, and Remove counts as a request.

## What passed, on Linux

- **Suites:** build, 20 unit and 13 browser tests, and the coordination check. All 8 GitHub checks pass.
- **Turned drawings:** in Left and Top, at all four turns, real clicks gave pixels within 0.5 of the right ones. A scaled drawing met the edges of
  a known part within 2.5 screen pixels. Four more turns brought it back exactly.
- **Marks:** changing the view while marking stops the marking and keeps point A. Moving a mark, or replacing the file under
  the same name, sets the drawing back to "Not to scale yet".
- **Large files:** a 10000 px wide picture keeps its own pixels. Clicks were within 8 pixels, which is less than one screen pixel there.
- **Rotated photos:** a JPEG with a rotation tag is shown upright, and its marks use the upright pixels.
- **Privacy:** the code reads the file inside the window and has no path that sends or stores it. The author's test of requests and
  browser storage passes.

Not tested: macOS, the system file dialog, and Windows outside GitHub.

## Retest at `0d2a3ac456a519c8370b43eacebc98ff9664ed4b`

**Verdict: the code passes. One GitHub check failed because of an unreliable older test, D29-3, so do not merge yet.**

- **D29-1 is fixed.** Drawings from 5 m to 1,000 m wide stay visible after Fit, in Left and Top. At 40 m, Behind also works and the model is
  still drawn in front.
- **D29-2 is fixed.** The small picture stays when the large one finishes later, and placed marks stay. A removed drawing does not return. A
  late picture for Left goes to Left and does not stop marking in Top. A late broken file shows no error, while a broken file
  on its own still does.
- The build, 20 unit tests, the author's 15 browser tests and the reviewer's earlier checks pass.

### D29-3, low: a test depends on how fast a job finishes

"Studio in Chromium (ubuntu-latest)" failed in "generation steps, jobs and rollback from another client" with `stale_revision`. The
test queues the `hull` job, then a second job with the same base revision. If `hull` finishes first, it saves a revision and the
service rightly refuses the second job. This change did not touch that test. With a 3 s pause between the two requests, the reviewer got the same error.

**Suggested fix:** queue the job that is meant to fail first. It saves no revision. With that order and the same pause, the test passed three times
out of three. Rerunning CI alone would only hide the problem.

## Final check at `870adb25a1c2e1a1cea6e4a1d0381b505658524c`

**Verdict: pass, to merge once all 8 GitHub checks are green.** Only the browser test and a checkpoint changed since `0d2a3ac`. The author found the
cause of D29-3 independently and made the same fix. The failing job now goes first, and no check was removed. The test passed six times out of six,
and all 15 browser tests and the coordination check pass. "Studio in Chromium (ubuntu-latest)" is green. The other seven GitHub checks were
still running when this was written.
