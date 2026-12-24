# Review of PR 144: the front view shapes the body, and places to look at

Task VES-0023, independent Claude review. PR 144 (VES-0026), head `ddde571e0e987b98cc7786afe094c5fe8acd1b91`, base `claude/generators/parent`
at `84718eb`, tried with PR 140 at `723debc` merged in. The reviewer shares a model with the author. Owner acceptance is open.

**Verdict: not passed.** G144-3 makes the body worse than on the base.

**Findings**

- **G144-3 (medium):** with a cabin and a hood section, the body is up to 17 mm wider on each side than planned near the foot of the windshield.
  The limit is 10 mm. Half width beyond the plan at x = 560, on the invented sedan, for the heights 1000, 1040, 1080, 1120 and 1160 mm:
  - base: 4.9, 4.1, 1.6, -0.9, -1.8;
  - this head: 10.4, 15.1, 17.2, 16.2, 12.1;
  - this head without the hood section: 0.9, 0.6, 0.1, -0.1, -0.3.

  A front view that agrees with all other drawings makes the build fail for this reason: 15.2 mm at a height of 1080 mm. The check is right.
  Without a front view the same body passes, because nothing measures that place.
- **G144-1 (low):** planning ends with a division by zero if a front or rear silhouette starts at z = 0 and the ground clearance is written. A
  drawing with its wheels does that. A studio project is not affected, because its specification has no ground clearance.
- **G144-2 (low):** the concern `front-against-rear` compares the clicked points joined by straight lines. The same drawing traced finely from
  the front and with 8 clicks from the rear gives 63 mm, with 10 clicks 20.5 mm. The body is built from the smooth lines.

**What held**

- In the planned widths the front view wins over plan outline and sections: with 6, 8 and 12 clicks, without sections, and drawn at 80 %.
- These cars are built and pass every check: three of the four sets of clicked outlines (hand15, dp_15_n_3 and dp_30_n_3), a ladder frame with
  assumed rails, and a front view without any section. The top line of hand15 was measured again apart from the generator and agrees with the drawing.
- Other concerns that were checked carry the right place and amount, such as a nose moved by 81 mm. G123-7 is closed by the clicked car.

**To say in the guide:** trace the front without mirrors, and up to the roof. A mirror drawn at 1020 mm makes the body about 100 mm narrower on
each side below it, and an outline that ends at 900 mm is stretched to the height of the car. Only a concern tells.

**Not covered:** the whole test suite with CAD builds was still running when this was written. The fourth clicked car, dp_20_n_3, gets no body:
its volume differs by 0.1 % after the file is read back. The report says so plainly, and the fault is with VES-0022.
