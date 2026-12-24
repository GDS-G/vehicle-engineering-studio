# Review of PR 182: body creases that follow the skin

Task VES-0023, independent Claude review. PR 182, head `9e76ceee1acbba61fe6fe0d97e674d909cbb7b48`, base `claude/cad/parent` at `67e145a`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: not passed** at `9e76cee` because of K182-1. **At `69de2d7`: PASS** once CI is green. The geometry on smooth skins was right at both.

**Findings**

- **K182-1, medium: across a sharp line in the skin the hollow can be over 4 mm deeper than stated, and no number says so.** The walls are straight there. The
  error lies beside the bottom, so `deepest_mm` does not show it. Bend 23.4 degrees, depth 11.8 mm: `deepest_mm` is 11.81, but 8.7 mm from the line the hollow
  is 9.06 mm deep instead of 4.66. Of 40 creases on skins with a bend, 8 ended this way, 0.8 to 4.4 mm off. The runbook says that bends of 23 degrees and more
  were refused; 23.4 and 24.8 were accepted. Wanted: the largest distance to the stated shape in the report, and the runbook corrected.
- **K182-2, low:** next to a window the refusal says "reaches past the edge of the part". It should name an opening too.

**What held**

- Measured with rays before and after the cut, against a section calculated separately by the reviewer:
  - 66 random creases on extruded and lofted skins: all built, at most 0.2 mm off, nothing cut outside the hollow, all solids valid.
  - 25 creases near a window, 25 on sheets of 2 to 14 mm and 8 across another crease: those that were built are within 0.2 mm, the others are refused.
- The second look where a ray misses is right. In one crease 37 of 12,000 rays missed the floor, and at all 37 the surface was at the stated place.
- No refusal that was read names a wrong cause. The 11 crease tests pass.

**Not covered:** the whole test suite, and rounding the edge at the line afterwards.

## Retest at `69de2d70d720d38e2b207d29b47e5f38ec3eefa8`

**PASS** once CI is green. K182-1 and K182-2 are closed.

- `largest_error_mm` in the report says by how much a crease is deeper or shallower than stated. On 47 creases, 25 of them on skins with a sharp line, it
  agrees with separate rays within 0.15 mm. The two creases of K182-1 now say 4.11 and 4.40 mm; the rays show 4.17 and 4.40 mm.
- 23 more creases on skins with a sharp line were refused. Beside a window the refusal names the opening.
- The contract file gains 105 lines, and none is changed. The 11 crease tests and the contract check pass; the whole suite was not run here.
