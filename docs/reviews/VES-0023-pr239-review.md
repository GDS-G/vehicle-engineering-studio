# Review of PR 239: an empty cut is no longer believed (S5-1)

Task VES-0023, independent Claude review. PR 239, head `4d6e22dfce33b9d28b3f2931008d34c6d1dfb16b`, base `099bb67`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: PASS** once CI is green, with two low findings. S5-1 is closed.

**Findings**

- **P239-1, low, reproduced: grazing lines count as sure.** The length along a line is compared with a distance across the surface. A ring that lies
  exactly in its groove is "not checked" instead of "met". For the same reason 2 of 81 true overlaps were "not checked" when only the lines could answer.
- **P239-2, low, with a replaced cut, not seen in nature: a second place can stay unnamed.** If the kernel finds one of two equal places, the volumes
  differ by a factor of 2 and the kernel counts. The pair is "not met", but an accepted deviation for the first place would hide the second.
- Small: at -6 mm the kernel gives 5,492 mm3, nearly twice what the neighbouring positions suggest. The verdict is right, the number is not.

**What held**

- A rear door of a generated car, moved along X: "met" at 0, 1 and -2 mm, "not met" at -4, -6, -9, -12, 6 and 9 mm. Before, 2 of these 6 were found.
  A second car agrees.
- 209 random pairs of boxes, sheets, cylinders, tubes, balls, shells and rings against own formulas, half of them with the kernel's cut switched off:
  no false "met" and no false "not met". The volume by lines is 0.82 to 1.04 of the true one.
- Plates 0.06 mm deep in each other are found. Stacked plates, a pin in its bore, a ball in its socket and a cone in a cone only touch and are "met".
- 109 rule tests and the contract check pass on Linux.

**Not covered**

- Windows, except by CI. The real parts.

## Correction

P239-2 does occur in nature: the author found it on the front left door of an invented car, pushed by 6 mm. The kernel gave one place of 1,502 mm3
and lost a second of 714 mm3. The verdict stays, because the pair is "not met" either way.
