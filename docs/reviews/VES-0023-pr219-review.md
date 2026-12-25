# Review of PR 219: a quick proof that two parts are apart

Task VES-0023, independent Claude review. PR 219, head `4c78112dee4fb21b925f8cf392bb67aa90ce863a`, base `ba74de4`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: not passed yet** because of G219-1. The source was tested at `037319b`; it is the same at this head.

**Findings**, reproduced

- **G219-1, medium: the triangles can lie further off the surface than the safety margin allows.** The proof assumes 0.2 mm and has a margin of 0.6 mm.
  On the tail of the sample car's body they are 0.55 mm off. The same face at 1.3, 1.5 and 1.6 times its size gives 0.60, 0.75 and 0.82 mm.
  Balls of 300 to 2,000 mm radius give up to 0.40 mm. No overlap was called apart in about 60 tries at the worst places, because neighbouring
  triangles lie closer. That is no proof, and a wrong "apart" would hide an overlap.
  Meshing with 0.1 instead of 0.2 brings the same face to 0.10, 0.28 and 0.13 mm. A smaller angle changes nothing.
- Small: the place shown for a bad face is the middle of its box, which need not lie on the face.

**What held**

- Skins with bumps 12 to 80 mm wide, flat and curved: no real overlap was called apart.
- The mesh keeps within 0.21 mm on extruded and turned lines with bumps down to 3 mm, lofts, a tube, a spring, rounds, a ring and a door.
- A part whose mesh fails goes to the kernel. One part inside another, and cavities, by reading and by the author's tests.
- 87 rule tests pass on Linux.

**Not covered**

- Windows. The time on a real assembly.
