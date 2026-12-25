# Review of PR 249: false faults along a gap beside a slanted crease

Task VES-0023, independent Claude review. PR 249, head `a8ade66b2efc15a4ea1b7ccb4dd360f4f3e6ceae`,
base `b3133c1c2a729a9627d0e597485e4d67e8ba7fb7` (`claude/cad/parent`).

The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: PASS** once CI is green. One low finding. K241-3 and K241-4 are closed.

## Findings

**K249-1, low, also in the base, reproduced.** Creases of 4 degrees at slants of 37 and -39 degrees with rounds of 2, 3 and
5 mm are refused: "The chosen faces have no closed outline". With rounds of 1 mm they are read. The border has no step edge
there; its ends lie 0.16 to 0.21 mm apart, more than `LINE_JOIN_MM`. The message is clear and nothing wrong is reported.

## What held

Each probe ran on the base and on this head.

- **Perfect pairs.** 26 random ones with creases of 4 to 30 degrees, slants to 45 degrees and rounds to 5 mm. Two were refused
  (K249-1) and one could not be built. The other 23 are clean, with 0.000 mm of flush. The base reads up to 12.5 mm on them.
- **Real steps beside a crease.** A pad 1.5 mm high and 24 mm wide on the body, at 15 places up to 60 mm from the crease, is
  always found with its true height. A crease of the body that is shifted by 3 to 15 mm or turned by 4 to 6 degrees is found;
  the shifted ones read the height worked out by hand.
- **A short real edge.** A jog of 0.5 to 2.9 mm exactly on the crease loses its own edge, but is still reported, as a dent
  and a kink or as a gap that is too large, with the true gap.
- **Borders that are no crease.** Spheres of 300, 600 and 1,500 mm radius, split at 0, 30 and 50 degrees at three places, read
  as before: no fault, and a door 1 mm too low is found.
- **Drafts.** One draft of 5 degrees all round under a lean of 20 and 35 degrees: the false dents of 0.05 and 0.07 mm are gone,
  one of 0.18 mm at 35 degrees with rounds of 5 mm is 0.06 mm. Draft on one wall only: as before, with false dents of 0.06 to
  0.29 mm. At a lean of 20 degrees too, so the limit stated in the pull request holds for one draft all round only.
- 185 tests of the fit and the build rules pass here.

## Not covered

Real vehicle panels, and creases that are curved.
