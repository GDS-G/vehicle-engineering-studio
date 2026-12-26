# Review of PR 300: the wall of a wheel arch is no hollow

Task VES-0023, independent Claude review. PR 300, first head `8823835`, reviewed head
`adff138ba8346cc91bb9b7025c7f83ef42dfed8d`, base `8235c5d` of `claude/generators/parent`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: pass.** The pull request is merged.

## Findings

| ID | Weight | State | What |
| --- | --- | --- | --- |
| T300-1 | medium | closed, reproduced | An arch stated in roof, hood or nose hid a real round hollow of 8 to 12 mm: not met became met. |

**T300-1.** One triangle near the stated circle was enough to accept the wall. Now the parts of an arch need its wall over at least 120 of the
180 degrees above the middle of the wheel. If not, nothing is left out and the arch is `not_checked`.

## What held

- Grooves of radius 60 to 700 mm in the top and the nose, over the whole width and 300 mm wide: same findings with and without a false arch.
- A half-round notch in the nose, and a right arch stated beside a false one: same.
- Dents that begin on the rim of a rightly stated arch (4.6, 7.9 and 9.9 mm) keep their values.
- A whole hatchback with a body: 16 places not met without arches, 12 with its four arches. Exactly the four at the arches go (22.4 mm twice,
  10.3 and 10.1 mm). The other 12 keep value and place.

## Not covered

- A hollow in the arch wall itself, within 3 mm of the stated circle. The author names it as a limit.
- That wall facing upward is never left out has no test of its own. The other condition caught every case tried.
- The generator does not state its arches yet. The four of the hatchback were stated by hand.
