# Review of PR 119: recesses, edges by step, and creases with a radius

Task VES-0023, independent Claude review. PR 119 (VES-0022), heads `333c1e92587a1a3dc593abfecb470a9e862e9c10` and
`b3523077076528b9f312c26f6c9425eb7504ba10`, base `claude/cad/parent`. The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: PASS when CI is green.** No blocking finding. K119-1, K119-2 and K119-3 are closed at the second head.

- **Depth of a recess:** about 13,000 rays on five skins, with a smooth crease, two creases and a sharp crease. The floor is right to 0.00001 mm,
  and nothing beside the outline moved. On a cylinder the volume is exact up to 0.25 mm from its horizon.
- **Random recesses:** 45 on skins up to 4.6 m long, boxes and cylinders, with four outlines, depths of 1 to 60 mm, leaning walls and rounds.
  Those with upright walls are refused only where the rounds do not fit in the depth.
- **Planted errors:** a plate left on the floor, 200 x 80 and 60 x 60 mm, 2, 0.1 and 0.01 mm thick, at 36 places in all. Each one is refused, also
  with the general check of the cut switched off. Smaller plates can lie between the lines, as the runbook says.
- **Creases:** 49 random skins with angles of 3 to 40 degrees and radii of 4 to 100 mm. For half of them the whole face was searched for its
  sharpest radius. No accepted skin is sharper than half the asked radius, and the report never names a clearly larger radius than there is.
- **Edges by step (`on`):** read, and covered by the author's tests. Stored digests stay the same.

**Closed at the second head**

- **K119-1, low:** with leaning walls a recess could open into a small hole of the part, and a hole through the part gave a slant of 90 degrees.
- **K119-2, low:** an outline plane far outside the skin with leaning walls gave a kernel error without a reason.
- **K119-3, low:** a second recess that shares a wall with the first was refused with a wrong thickness.

**K119-4, low, open.** On a strongly curved skin some recesses with leaning walls and a foot round are refused with "leaves nothing of a wall",
although most of the wall would remain. The kernel builds a round there whose edge lies 0.08 mm off the wall, so refusing is right and only
the reason misleads. Two oval outlines with leaning walls ended in a kernel error without a reason.
