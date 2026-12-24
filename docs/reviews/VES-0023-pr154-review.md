# Review of PR 154: tracing reference drawings and comparing a body with them

Task VES-0023, independent Claude review. PR 154 (VES-0027), head `795f5339c53b4b9c862e82a40bf9d85191ed47fe`, base `claude/generators/parent`
at `dadde01`. The reviewer shares a model with the author. Owner acceptance is open. All drawings here are invented.

**Verdict at the first head: not passed** because of R154-1 and R154-2. **At `260533b`: PASS** once CI is green.

**Findings**

- **R154-1 (medium):** only the value that 95 % of the places keep decides. A closed outline with a bump 80 mm high and 346 mm long passes with a
  largest distance of 81 mm and a limit of 10.4 mm. The owner asked for at most 10 mm, and for a list of what is further off.
- **R154-2 (medium):** two views are compared only by the length of a line, not by its place. A top view whose origin is 120 mm off gives no conflict.
- **R154-3 (low):** a run that compares nothing passes, for example a render without any marks. Lines that nobody confirmed pass just the same.
- **R154-4 (low):** the stated accuracy leaves out the second scale. With a length down the drawing of 60 pixels, marked 1.4 pixels wrong, heights
  are 19.8 mm off and 4.6 is stated. A second known length that is 0.9 % off, 41 mm on 4.6 m, is not mentioned.
- **R154-5 (low):** a 16-bit grey picture is read as white, so every line is refused with "nothing is drawn".

**What held**

- A traced line lies within 3 mm, also with a stroke twice as wide 8 pixels beside it.
- An error of 55 mm over 170 mm of an open line fails, and the control works.
- The centre of a wheel arch is right across the drawing within 1.9 pixels, from arcs of 30 to 140 degrees. Down it can be 25 pixels off, so an arch
  should not serve for a length that runs down.
- 13 tests pass here.

**Remark:** a line that is moved along itself by 150 mm still passes. That belongs in the known limits.

**Not covered:** the rule for folders in a Git checkout was only read. No program in this repository writes `ves.view.v1` yet.

## Retest at `260533bc90f32786714d8a618bb058ed39d92a8c`

**PASS** once CI is green. R154-1 to R154-5 are closed.

- **R154-1:** bumps of 40, 60 and 80 mm on a closed outline fail, also one of only 70 mm length. Each is listed with its place, distance and length.
  A dent of 14 mm passes, because the accuracy of the line could explain it, and is listed. 8 mm passes. A gap of 60 mm in an open line fails.
- **R154-2:** a view moved by 120 or 8 mm is a conflict, one moved by 5 mm is not (6.4 mm are allowed).
- **R154-3:** without a render, without a compared line or without a person's confirmation the result is `incomplete`, with the reason.
- **R154-4:** the short length down the drawing now gives 18.4 mm of stated accuracy where 19.8 are off. A second length is always stated.
- **R154-5:** the 16-bit picture is read correctly.
- A line that is moved along itself is in the known limits, and arches may no longer give a length that runs down. 17 tests pass here.
