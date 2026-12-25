# Review of PR 253: a shallow crease at a steep slant is read

Task VES-0023, independent Claude review. PR 253, head `dfa4c7623343622984a8cf699f0e11c0bd16fbe7`,
base `7e9499a6355544767f78f2e6ffa10286609e280f` (`claude/cad/parent`).

The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict: PASS** once CI is green. K249-1 is closed. One finding that is older than this pull request: K253-1.

## Findings

**K253-1, medium, also in the base, reproduced.** A crease that crosses the gap at a shallow angle makes a perfect pair "not
flush". Door and body are cut from the same skin, the gap is 3 mm all round, the edges are sharp, and the crease leaves the door
in the middle of its long edge. With 8, 15, 20 and 25 degrees between crease and edge, the reading is off by up to 1.6 mm for
a crease of 4 degrees, 5.4 mm for 12 degrees and 13.5 mm for 25 degrees. From 35 degrees on it is 0. At 3 degrees the door also
gets a false kink. Body lines that run out into a gap can have such angles, and the runbook says that slanted creases are followed.

## What held

Each probe ran on the base and on this head.

- **Random pairs.** 40 pairs with creases of 2 to 30 degrees, slants to 48 degrees, rounds to 5 mm and steps of 1 to 2.9 mm in
  the door edge. 39 answers are the same as before. One pair that was refused is now read without a fault.
- **A real slot at the crease.** 45 pairs with a slot 1, 2 or 2.8 mm wide and 4 mm deep where the crease leaves the door, at
  3 to 90 degrees to the edge. Each slot is found, with the same faults and numbers as before: the wider reach joins no real slot.
- **Tests.** 84 fit tests pass and Ruff is clean.

## Not covered

Creases that end inside a face, edges with a round and a slot together, and real drawings.
