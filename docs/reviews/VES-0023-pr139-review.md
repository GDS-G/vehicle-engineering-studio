# Review of PR 139: suggested edges, and side views that nothing checks

Task VES-0023, independent Claude review. PR 139 (VES-0037), head `a49856dda189c97cb9d8e108f8218e6dc4dcfb90`, compared with `dfe24b5`.
The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: not passed.** D139-1 and D139-2 should be fixed first. All pictures here are invented.

**Findings**

- **D139-1, high:** `joined` in `suggest.py` compares every piece of an edge with every other one, so memory grows with the square of their number.
  A whole request with a rough, painted front view of 3480 x 2320 pixels needs 9.8 GB; the base needs 3.1 GB for the same files. The tool allows 60
  million pixels, and this has 8. `level_pieces` alone on a cloudy picture of 5000 x 2500 asks for 43 GB and ends with a `MemoryError`. Then the
  whole result is lost, although suggestions are never used.
- **D139-2, medium:** `Tilt.checked` is true for every stated tilt, whatever its error. With a true tilt of 3.5 degrees and lines in the side view
  only, a stated 0 ± 2, 0 ± 5 or 0 ± 15 degrees gives heights of 590 for 640 and 834 for 900 mm, with an error of 5 to 6 mm and no concern.
- **D139-3, low:** a mark that is settled in both side views gets its front suggestions twice, once for each side. The same edge can be listed
  twice, and up to ten instead of five.

**What held**

- Five scenes give the same result with and without the suggestions, apart from the list itself.
- Tilts of 1.5, 3.5, -3.5, 6 and -6 degrees, both directions, 60 marks, 55 of them with a settled line: 51 list the right edge among the first
  three. Three others are hidden in a view that looks up. The last one lists an edge about 5 pixels from the true place.
- Lines of 10 pixels and slopes up to 0.08 are found whole, half at 0.1, none at 0.12.
- No front view, an empty, almost empty or stretched one, no sizes, and a depth outside the vehicle end normally.
- Marks with both side views and no known tilt are listed as unchecked. No suggestion had a pixel outside the picture.
- The three changed ridge tests are right. All 139 depth tests pass here.

**Not covered:** real drawings.
