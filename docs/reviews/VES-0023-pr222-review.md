# Review of PR 222: smooth panel edges

Task VES-0023, independent Claude review. PR 222, head `234029b20ef7f8030e2d2a8b11d44e05274ca137`, base `ba74de4`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict at `234029b`: not passed yet** because of G222-1. **At `d4d119f`: PASS** once CI is green, see the retest below.

**Findings**, reproduced

- **G222-1, medium: a corner that a person marked can get lost, and the edge then swings away from the drawn line.** `fair.together` keeps the
  corners in place, but `steps.smooth` looks for corners again and drops one whose neighbour turns more than twice as much. A straight piece
  of 40 to 60 mm beside it then becomes part of the curve.
  On 206 openings whose corners are drawn as one to four straight pieces, the curve was more than 1 mm off in 70 and more than 2 mm in 28;
  the worst was 5.3 mm. Nothing reports it. Remedy: hand the marked corners on, and compare the finished curve with its points.

**What held**

- About 2,200 random lines: none crosses itself after smoothing, none moves more than 10.2 mm, no marked corner moves.
- A real build with two doors, a hood and points that waver by 1.2 mm: passed in 710 s. The door edges have bends only at the drawn corners.
  With half the gap included they lie at most 3.2 mm from the drawn line. No parts overlap (rule S5).

**Not covered**

- Windows. The author's tests of the generators were still running here when this was written.
- Four limits of older tests were loosened. They follow from the smoothing and were read, not measured on a real drawing.

## Retest at `d4d119f9e9f01709600e853cb0cbd6cd300dbdaa`

- **G222-1 is closed.** A curve now ends wherever it would stand out of its points by more than 0.5 mm. On 182 openings whose corners are drawn as
  straight pieces it is at most 1.88 mm off the drawn line: 4 over 1 mm, none over 2 mm.
- **G222-2, low: small kinks where a curve ends away from a corner.** Of 1,783 random lines 19 have a kink of more than 1.5 degrees there, the worst
  4.0. The runbook says that the edges have no kinks. Remedy: the same direction on both sides, or a word in the runbook.
- 383 generator tests pass on Linux. The four new ones fail when the check is switched off. The computed curve is that of the kernel.
- The recipes of the car built before differ by at most 0.0001 mm, so it was not built again. Not covered: Windows.
