# Review of PR 244: the report names what is missing, off or guessed

Task VES-0023, independent Claude review. PR 244, head `281a3b71cc0a4edd38fb9aec6df918136f50d1db`, base `739e16b`.
The reviewer shares a model with the author. Owner acceptance is open. All shapes are invented.

**Verdict at `281a3b7`: not passed yet** because of G244-1.

**Findings**

- **G244-1, medium, new, reproduced: a section that is wider than the vehicle is understated.** A hood section of 2,344.7 mm on a car of 1,810 mm: the build
  says "pass", and the only concern says that the plan drawing is 24 mm narrower on each side. It is 291 mm. The conflict says that the section is used, but
  the full width of the vehicle is used. A front drawing with mirrors would do this.
- **G244-2, low, reproduced: a result "fail" without a concern that says why.** Checks of an average distance to a drawn line reach no concern, if the
  largest distance is below 10 mm. A second section 100 mm further on that is 3% narrower gives three such checks.
- **G244-3, low: some reasons for a missing part mislead.** Faults of the program, such as an invalid report, read "one of its lines or profiles cannot be
  used". The kernel's own code and message are not in the short report any more.

**What held**

- The raised limit of 7.5 mm for the planned width: the finished body is 4.7 mm off at that place, the largest of 263, and its own limit of 10 mm stays.
- The moved plan outline meets one drawn section within 1 to 5 mm, down to 20 mm from the nose, for 77 places and widths.
- Each of 68 checks of a built car was made to fail alone: all but those of G244-2 and those within 10 mm give a concern with severity "high".
  The identifiers stay unique with all of them failed.
- 416 generator tests without CAD pass on Linux, and five bodies were built. The car with doors, hood and trunk
  lid passes all of its own checks.

**Not covered**

- Two sections less than 60 mm apart that differ cannot both be met. The checks say so. Windows, except by CI. The real parts.
