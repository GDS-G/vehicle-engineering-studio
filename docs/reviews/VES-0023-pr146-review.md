# Review of PR 146: how far places may be off in a stretched picture

Task VES-0023, independent Claude review. PR 146 (VES-0037), first head `63dec1a16cc4e943b145502f5a17060604c623a0`, base `f8503cf`. The
reviewer shares a model with the author. Owner acceptance is open.

**Verdict at `ed4171241d28800624373bb41a2c361a8f63e472`: PASS** once CI is green.

**Findings at the first head, both low and closed**

- **D146-1:** a front line that covers only part of an outline silenced the stretched top view for all of it. With a front line from 230 to 300 of
  an outline from 230 to 670, no concern appeared, although two thirds of the outline rested on a depth with 13.2 mm of stretch.
- **D146-2:** a side view that is drawn too long and also too tall hid the first error. Drawn 8 % too long it stated 37 mm at x = 500, and
  0.1 mm if it was drawn 8 % taller as well. A tilt makes it taller by itself.

## Retest at `ed41712`

- D146-1: the concern stays for front lines of 230 to 300 and 230 to 450, and is gone for the full line.
- D146-2: 38.1 mm in all three cases. A side view that is only taller states 0.9 mm along the vehicle.
- A top view drawn too narrow states 0.5 mm or less along the vehicle, so a stretch across gives no error along.
- With a nose drawn 6 % too long and stations at both axles, stated and true error agree within 2 mm between the axles, and the ends are right.

**What the stated error is not:** it is no upper bound. A picture that is uneven inside, but right at its ends and stations, shows nothing of
that: 30 mm off, 0 stated. The half of a picture that is 6 % too long moves the middle by 17.6 mm, where 0 is stated without stations. The
guide says that the middle counts as safe; stations are the remedy. The words "at most" in `Placed.stretch` promise more than that.

151 depth tests pass here.

**Not covered:** real drawings.
