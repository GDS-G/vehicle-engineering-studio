# Review of PR 222: smooth panel edges

Task VES-0023, independent Claude review. PR 222, head `234029b20ef7f8030e2d2a8b11d44e05274ca137`, base `ba74de4`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: not passed yet** because of G222-1.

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
