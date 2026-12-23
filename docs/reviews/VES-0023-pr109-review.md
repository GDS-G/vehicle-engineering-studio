# Review of PR 109: openings from above

Task VES-0023, independent Claude review. PR 109 (VES-0026), head `f7e0c3f143cd9baf8c8115a1b99151958fbd2372`, base
`claude/generators/parent`. The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: no blocking finding at this head.** The author still has two points of the lead to answer. A new head gets a check of the difference.

- Six cars were built here: split and merged bays, a depth of 2000 mm, skin only, a ladder version, a bay on one side, and the repository's
  traced car without bays.
- The reviewer's own rays through the five solids with openings: 2,791 places inside the openings are open down to the stated depth, and 886
  beside them have skin within 8 mm of the planned height. Each body is one valid solid.
- A depth of 2000 mm leaves the wheel housings and the ladder floor whole.
- In the plan, a bay that is too wide or runs past the nose fails the rim check.
- G82-5 is closed: the repository's traced car now ends in `pass`.
- The ladder car ends in `incomplete`, because this blueprint has no rail path. The report says so.

**G109-1, low.** An opening from above drawn only on the right side becomes a line without width. The plan accepts it, and the build ends with
a message about polygon points that does not name the outline. The same shape on the left works.

## Retest at `53e650f`

Head `53e650f026c65e4eba4dd50a73eaddd15950dd10`. **Verdict: PASS**, CI green on Linux and Windows. G109-1, G82-5, G82-6 and G82-7 are closed.

- Four cars were built here again. The repository's traced car and the split bays pass. An opening drawn only on the right side passes and is cut
  on both sides. In a car whose nose draws in below, the deep cut stops early, the report names it, and the body is one valid solid.
- The reviewer's rays through these bodies, inside and beside the openings, found nothing wrong.
- The car with the drawn-in nose ends in `fail`: its lower crease lies 19 mm off. It ends the same way without any opening, so this comes from
  the reviewer's extreme nose. The report states it.
- Both merges of the generators parent equal the automatic ones.

**G109-2, low, optional.** The mirror check still misses small parts on one side. Cubes were added to one side of a real body: 60 mm found
6 of 6, 20 mm 1 of 6, 8 mm 1 of 6, 3 mm none. The 200 extra places lie mostly in the middle of large flat triangles. Mirroring the corner
points of the solid as well would find these cubes.
