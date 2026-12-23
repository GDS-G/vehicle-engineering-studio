# VES-0023 review: PR 35, blueprint import with frame and body generators

Claude review, 23 December 2026 UTC. The reviewer shares a model with the author. PR 35 was not edited. All data used is invented.

Reviewed: VES-0026 at `ff8a9b78ddc042fe9d36b3cbc221bd70983df55a`, base `88e0e2105852cc3dd53f88adab7133beb9811cd1`.

**Verdict: changes requested, for G35-1 and G35-2.** The design is sound, and the body checks are good. The frame has almost no checks, and some
blueprint values are changed without a note. The sedan test also has to pass before the merge, as the author says.

## G35-1, medium: a wrong or missing frame still gives "pass"

The reviewer built the van, then replaced its frame before the checks ran.

| Frame | Result |
| --- | --- |
| Moved 10 mm forward | pass |
| Rear half missing | pass, all 27 checks |
| One plain beam across the front | pass, all 27 checks |
| None, because `construction` is unknown | pass, 19 checks, exit code 0 |

The checks only ask that the frame is one symmetric solid above the ground clearance that does not touch the body or the tyres. Nothing compares it with the
blueprint. The runbook does not list this under "Not checked".

**Suggested fix:**

1. Measure the frame against its inputs: its length, the rail or sill line at several stations, each crossmember and mount, and the firewall.
   Report the largest distance between the built rail and the traced line. Smoothing moves it by up to 50 mm sideways in the pickup example.
2. Use another result, such as `incomplete`, when a part is left out, and print the missing inputs. Skipping a part for missing data is right; calling the
   vehicle a pass is not.
3. Add the "half a frame" case as a test.

## G35-2, medium: blueprint values are changed without a note

The report lists the blueprint value under `used`, but the recipe has another one. No assumption or conflict is recorded.

| Value given to the sedan | Built |
| --- | --- |
| `floor_kick_up.x` -600 | -1060 |
| `roof_length` 400 | 790 |
| `hood_width` 900 or 1500 | Largest width between the hood lines is 1490 for both |

`floor_kick_end.x`, `sill_half_width` and the A-pillar height have similar limits. The sill already records its change, which is the right pattern. A
`roof_length` of 3500 is also accepted, although it puts the end of the roof behind the tail.

**Suggested fix:** record every changed value with the given and the used number, as for the sill. Refuse or report a roof that ends behind the
body. State what `hood_width` controls.

## Low

- **G35-3, assumptions missing from the report.** The runbook says that `assumptions` holds each value the generator chose. Not listed: the outward curve of
  each region (`SWELL`), the width shares 0.965 and 0.98, the hood factor 0.86, the 55 mm step to the roof rail and the heights in `below`. List them, or say
  that small shape constants are left out.
- **G35-4, importer.** A stretch section of zero length, or text where a number belongs, ends in a Python traceback instead of a clear
  error. When the wheelbase is shorter than the drawing by more than the stretch section, the rail folds over itself and points are
  dropped without a note. It should be refused.
- **G35-5, small.** A main feature line on the right side (negative Y) is accepted, while an extra line is refused there. The function `_tracks` is not used. The classes
  "Sport utility vehicle", "Convertible" and "Passenger van" give no body type.

## What passed, on Linux

- **Builds:** the van and the pickup pass all their checks with real CAD. The sedan's test fails here too.
- **Overlap check:** 11,262 blocks, balls and cylinders pushed 2 to 15 mm into the van's body and frame were all noticed. This was tested
  because the same kernel search failed on smooth lofts in K27-1.
- **Importer:** X is turned once and in the right direction. With a longer wheelbase, only the marked section grows, and the rear moves with the axle.
- **Private data:** output of a real blueprint was refused in the checkout, in `Build/` and through a link into it. Relabelling a source is refused
  unless every source is called invented.
- **Extra lines:** grooves of 30 and 60 mm are refused, and one of 12 mm is accepted.
- **Other:** the remaining generator tests, lint and the coordination check pass.

Not tested: real vehicle data, traced lines over a whole body, and the wagon.
