# ADR-010: Depth from pictures

Status: points, features and the guided mode accepted with PR 102 for VES-0037. Steps in side and end
views implemented; independent review pending. Shading, height
patches and the comparison of a CAD render with the picture are not implemented yet.

## Decisions

- `src/ves/depth/` turns calibrated pictures without perspective into heights. The result
  `ves.depth.v1` is input for the CAD generators. It changes no project, contract or generator.
- Written vehicle sizes are fixed. Each picture is stretched to them along each of its axes. The
  result states the scale, the offset and the largest difference for each picture and axis. A
  picture that needs more than 15% is not used.
- Where a size is not written, X and Y follow the top picture, and Z keeps the scale of its picture.
- The top picture gives closed lines. A height comes from an edge in a side or end picture whose
  two ends both agree with the line on the shared axis. Single points are not matched, because far
  too many of them fit by chance.
- A line has a height inside it and one outside it. At a fold both are the same.
- What the pictures do not settle is listed as open with a reason and all candidates, never chosen.
  Different heights in different pictures are a conflict, also when two of three pictures agree.
- Something in front can hide the lower edge of a face and make it look higher. A lower edge seen
  from one direction alone therefore counts only if it agrees with the height of the area around it.
- In rows of equal parts, a hidden part fits an edge of its row and one of its column. Two directions
  therefore settle a height only if at least one of the two edges can belong to no other line.
- A height read from one direction may not lie above the skyline of another picture at that place.
- Outlines fit a CAD recipe: at most 200 points, at least 1 mm apart, without crossings. A line that
  has a mirror image on the other side of the vehicle names it, so that a generator can even out
  both halves. The heights themselves are not evened out here.
- A person or an AI can add, confirm or reject a height. The decision keeps its source, and it has
  no computed confidence.
- NumPy and SciPy, which the `cad` extra installs, are enough. There is no new dependency.

## What the numbers mean

`error_mm` is one standard deviation, from the pixel size and the stated agreement of the pictures.
`confidence` weighs a true match against a chance match. It does not cover art that is wrong in the
same way in all its views, and it is an estimate, not a measured rate.

## Results on invented parts

Plates of 1200 by 800 mm with nine random shapes each, drawn as top, front, rear and left view with
shading and dark lines. A height is wrong if it is off by more than three times its error plus 1 mm.
The first twelve layouts were used to improve the method. The other twelve were run afterwards, and
nothing was changed because of them.

| Pictures | Heights, first twelve | Wrong | Heights, other twelve | Wrong | Median error |
|---|---|---|---|---|---|
| 600 pixels long | 162 | 0 | 183 | 0 | 0.4 mm |
| 1050 pixels | 168 | 0 | 189 | 0 | 0.3 mm |
| 400 pixels | 129 | 0 | 153 | 1 | 0.5 mm |
| 600 pixels, noise of 3% | 146 | 0 | 165 | 0 | 0.4 to 0.5 mm |
| Shapes moved by 4 mm (one sigma) between the views | 142 | 0 | 151 | 1 | 0.8 to 1.1 mm |
| The same, with `agreement_mm` 5 | 147 | 0 | 157 | 5 | 0.8 to 0.9 mm |

About 172 and 182 heights could be seen. Six of the seven wrong ones are narrow flanks whose two
lines merged, with errors up to 160 mm.

Aligned parts are harder. On 60 layouts with boxes in four columns and three rows, about one in six
heights was wrong before the rule for rows above, all with a confidence of 1.0. With the rule none is
wrong, but only about a quarter of the right ones are still given; the others are listed as `shared`.
On the random layouts the rule changes nothing.

Thirteen more heights lie on pieces of lines without an exact counterpart, so they are not judged here.

## Result on real art

The automatic search does not work on soft painted renderings. The lead tried it on one real set of
four views, about 1000 pixels long. The fit to the written sizes worked. But none of ten places that
the lead had read by hand got a height, and the few heights that came out lay on scraps of lines and
could not be confirmed, some of them with a confidence of 0.98. Highlight strips along the edges,
gradual shading and many small holes break the closed lines up. The confidence is therefore not valid
for such art. The results above hold for line drawings only.

The guided mode below is meant for such art. The lead tried its first version on the same set with
nine marks. With marks within 8 pixels it measured seven, two stayed open. With 20 pixels only one was
clear, because several edges lie that close together. One of two mirrored heights was about 3 pixels
off without a warning: a level line had slid along the arc of a round rim. Curves and mirrored pairs
were added because of that. They have not been tried on real art yet.

A second trial with eleven marks at the rear, within 6 pixels, gave nine right heights, one open and
one wrong without a warning. The edge itself was found, but JPEG traces beside it were taken for the
start of the paper, about 3 pixels away. Now only a clear drop in brightness counts as the boundary.

A repeat after the first changes moved some heights by about 2 pixels. Shading that brightened toward
an edge had been taken for a highlight strip. Now a strip must stand out against the step beside it. A
bright rim beside a much darker side was still measured at its middle, 1 to 1.5 pixels inside the
part. Now it ends at the drop. The middle counts only where the two sides differ little. A picture
does not show whether a highlight lies on the part or across its edge. If it lies across an edge with
strong contrast, the height is therefore off by half the strip, and the stated error includes that.

## Guided mode

- A person or an AI marks a feature roughly: an outline in the top picture and a level line in each
  other picture that shows it, best within 8 pixels. It also says in words which edge it means.
- The tool moves the mark to the edge with the most consistent change of brightness along it, brighter
  or darker. A highlight strip is one edge: its middle counts, and half its width is added to the
  error of a height. At the paper the boundary of the paper counts instead.
- The rough mark itself is never used as a measurement. If no edge is clear, or another one fits
  nearly as well, or a weaker one lies closer to the mark, the mark stays open.
- Each picture gives its own height. If they disagree, that is a conflict and all values are listed.
- An arc, such as the rim of a round tower, is marked as a curve. The mark says which point of it
  gives the height.
- Mirrored features name each other. A clear one can settle an open one if exactly one listed edge
  agrees; two open ones settle if exactly one pair of their edges agrees. Both get the mean height, or stay open if they differ by more than their edge errors.
- The error of the edge itself is stated apart from the disagreement of the pictures.
- A faint line with nearly white on both sides is not an edge if a far stronger one is near.
- Written stations between the ends, such as the axles, correct art that is stretched unevenly.
- Check pictures show marks and edges, so that wrong marks can be corrected and measured again. An
  edge beside white is named there, because it may be another edge seen through an opening.
- The errors include 1.5 pixels for heights and 2.5 for outlines. Both were chosen from the
  invented parts below.

Results on invented parts of the same kind, painted softly with uneven shading, highlight strips and
JPEG noise, 985 pixels long (1.2 mm for each pixel). Rough marks were 10 to 20 pixels off, corrected
marks up to 4 pixels. The first twelve layouts were used to improve the method, the other twelve not.

| Marks | Features | Height found | More than 10 mm off | Open | Median error | Largest error |
|---|---|---|---|---|---|---|
| Rough, first twelve | 77 | 70 | 2 | 7 | 0.4 mm | 20.3 mm |
| Corrected, first twelve | 77 | 77 | 0 | 0 | 0.4 mm | 1.7 mm |
| Rough, other twelve | 66 | 59 | 0 | 7 | 0.5 mm | 1.5 mm |
| Corrected, other twelve | 66 | 66 | 0 | 0 | 0.4 mm | 2.6 mm |

What counts for other art is the error in pixels: at most 2.2 here with corrected marks.

On painted arcs a level line lay 2 to 4 pixels off at first. Marked as a curve, the highest point was
found within about 1 pixel.

A rough mark cannot tell two parallel edges apart if both lie within its reach. The result then lists
the other edges too, and the check picture shows them. Both rough heights that were 20 mm off had the
right height in that list. About one in seven right height lines from rough marks also lists another
edge; with corrected marks it is one in thirty.

Outlines are less exact than heights. On twelve layouts, six of them not used for tuning, 168 of 181
corrected outlines were found, 113 of them within 2 pixels, none more than 6 pixels off. With rough
marks only 64 of 181 were found. Ten of these lay on a neighbouring line, and seven of the ten came
with the warning. So the check picture is needed in every case.

## Steps in side and end views

Door frames, sills and rockers are steps that a side picture shows as lines. The CAD generator needs
the outline of each step and where the surface lies on both sides of it.

- The outline is marked in the side or end picture and moved to its edge like other outlines.
- **A side picture does not show how deep a step is.** The depth is read only where another picture
  shows that surface as an edge, such as the skin of the side at the outer edge of the front view.
  Everything else is listed in `unknown`. No usual value is filled in.
- The depth is given at the outline itself, along the outline if the surface leans or curves, and with
  the share of the outline that it covers. A depth read at another height does not count.
- A long open line beside a hole is easily drawn aside. It is compared with the smooth course that has
  the most edge under it. Where an edge lies on that course too, the line goes back to it. Otherwise it
  stays as found, because the part may really bend there. Every swerve above 2.5 pixels, and every
  one that was left, is reported.
- A real bend of less than 2.5 pixels, such as a kink of a few degrees, is smoothed with the rest and not
  reported (finding G117-2). It cannot be told from the wobble of a painted rim, and the owner wants edges
  that do not dip in and out.
- The error of the edge is given apart from the disagreement of the pictures.
- Two pictures that give one side different depths are a conflict, and both depths are listed.
- An outline may lie within another one, such as the inner edge of a frame. If it does not, or if both
  were found at the same edge, that is reported.
- A slanted line that runs from one edge to the next is no longer taken for an edge (finding P102-4).

The written size of a part goes to its outermost point. The fit of a painted picture took a typical
place of each end instead. If the widest place of a view was curved or pointed, all its distances were
too small: by 14 mm of 272 mm in the worst of 25 invented bodies. Now the outermost place counts, and
the largest error of a width or height is 2.4 mm. A first form of this took coarse grain in the paper
for the part and made it up to 28 pixels too large (finding G117-1). What counts now has to be darker
than any spot in the paper beside it, and be joined to the part. If the grain is too strong for that,
the typical place counts as before. With coarse grain a pale part with curved ends is measured about 2
pixels too short, and sharp points still 3 to 12 pixels. On paper that is not white, coarse grain can make
the whole picture count as the part. So a picture carries the warning `grain` or `border`. In 1152
drawings with and without grain no size was more than 2.8 pixels wrong without a warning.

Results on 25 invented bodies, painted as above at 1.2 mm for each pixel, ten of them used for tuning.
Each has two door frames with two outlines each and a rocker. Corrected marks were up to 3 pixels off,
rough ones up to 8.

| Marks | Lines | Found | Largest error | Depths | Found | Median error | Largest error |
|---|---|---|---|---|---|---|---|
| Corrected | 125 | 113 | 4.8 mm | 100 | 100 | 1.1 mm | 2.9 mm |
| Rough | 125 | 102 | 19.1 mm | 100 | 94 | 1.1 mm | 3.0 mm |

Edges of a pillar with a pressed square beside them, on 18 invented bodies with nine kinds of square
each, eight bodies used for tuning, marks up to 2 pixels off: the largest error outside the reported stretches fell from 7.0 to 3.2
pixels. Within a reported stretch that was left as found it can still be 7 pixels.

The error of a line is the one that 95% of its points stay below. One rough outline lay on the other
edge of its frame, 19 mm away, without a warning. The rest that was not found stayed open. A
first trial on real art found the outline of a door opening and the edges of a pillar; the pillar edges
swerved beside a pressed square, which led to the check for swerves.

## Side views that look slightly down

The lead found on real art that the side drawing looks about 3.5 degrees down. Decisions:

- The front view is true, as the owner decided. The side view is compared with it, never with the rear view.
- Shown height = true height, plus a shift at the bottom and one at the top of the vehicle, minus the
  slope times the place toward the viewer. The two shifts are needed because the picture was stretched
  to the written height, although it also shows a part of the far side. A slope of the end view is fitted
  too, so that it does not pass for one of the side view.
- Twins compare the two sides of the vehicle directly and need no other view.
- Nothing is corrected unless at least five comparisons agree and the slope is three standard deviations
  from zero. The error grows if leaving out one mark moves the slope, so one wrong mark makes no tilt.
- A place across the vehicle that is not known stays a part of the error. It is not guessed.
- An edge on the upper outline of a view that looks down is not taken for the near side.

Results on invented boxes, 2400 x 1500 x 800 mm at 2 mm per pixel, marks 2 pixels off, 10 to 22 pictures for
each angle:

| Looks down by | Tilt found within | Largest error of a height before | After |
|---|---|---|---|
| 0 | 0.01 degrees | 1.8 mm | not changed |
| 1 to 2 degrees | 0.08 | 39 mm | 4.0 mm |
| 3.5 degrees | 0.34 | 66 mm | 11 mm |
| 5 to 6 degrees | 0.39 | 107 mm | 12 mm |

Edges of steps were up to 13 mm off. A height without a place across the vehicle stayed up to 49 mm off
and said so. In 24 pictures that look up, four comparisons were left, so there was a warning and no
correction. In a calculation with one mark 60 mm wrong a straight view was never corrected; at 3.5
degrees single heights were still up to 62 mm off with six marks, and 28 mm with eleven.

## Ridges and pressed beads

A ridge is marked by its middle line and its rough width. Both sides are found as edges, and the pair
whose distance fits the marked width is taken. If two pairs fit about equally, the ridge stays open.

- **Direction.** A raised ridge is brighter on the side toward the light, a pressed one on the other
  side. The request has to say where the light comes from in that picture. The ridge is judged in up to
  twelve pieces after even shading of the surface around it is taken off. At least 80% of the pieces must
  agree and the mean must be clear of their spread. Otherwise the direction stays open, because a wrong
  one is worse. A ridge that runs along the light has no direction either.
- **Height.** It is always open. The same shading fits a low ridge in strong light and a high one in weak
  light, and nothing in the picture tells how strong the light is.

Results on 32 invented bodies, twelve of them used while the method was built, with six ridges each that
are 18 to 45 mm wide and 5 to 12 mm high or deep, marks up to 2 pixels off: 183 of 192 were found. Their
middle lines were at most 5.6 mm off, their widths at most 6.8 mm. The direction was given for 178, all
of them right. Of 160 painted beads without any shading, none got a direction. All these pictures have
one even light; a painter may shade one part differently, so the stated light has to fit the place.

## Unclear places

Whatever is not settled is also listed in `concerns`, with the picture, a box in the pixels of its file,
the place in millimetres and the reason. It does not stop the part: the generator may go on with a value
that it marks as assumed, and a person looks at the place. Where pictures disagree, both values stay in
the result and the front view is named as the preferred one, as the owner decided.

The surface around a ridge is taken from strips beside it. If only the flat top was marked, those strips
are the flanks, and subtracting them turned the direction round with full support. So the strips are held
against the surface further out. If they are shaded more than half as much as the inside, or if both ways
to take the background disagree, the direction stays open.

A tilt that is likely but rests on too few marks corrects nothing. What it may do to a height is part of
the stated error, and a height that no other view confirms is listed.

### Suggested edges

The lead found only two edges on real art that both the side and the front view show for certain. So the
tool searches the other view for level edges at the height that a mark demands there under the known tilt.
These are only listed and drawn, never used: every one of them fits by selection, so using them would
confirm whatever tilt was stated. Without a known tilt nothing is suggested.

### Rear views

On real art the rear view read the tail far too low. Its lowest line belonged to a part farther ahead, so
the written height was laid over the wrong lines, and it looks slightly down as well. So its heights get
a shift at the bottom, a shift at the top and a slope along the vehicle, from details that the corrected
side view or the front view shows too. The three start from what is thinkable (200 mm, 100 mm, 3.4 degrees),
so what the details do not settle stays in the error. Details that lie close together do not tell the tilt.

At least three details must agree and leave something over to show a wrong one. If leaving out one of four
or more makes the rest agree, and only that one, it is left out. The stated error includes how far the
result moves without each detail, because among four or five a wrong one can hide. A side view counts only
if its own tilt was checked: otherwise a straight rear view would be bent to a crooked side view.

A place in three directions needs two views. In a pilot model a bar that only the rear view showed was
built at the tail, although it lies far ahead of it. So the distance of a mark, step or ridge that one
direction shows is null, with the range in which it can lie, and never that of the nearest surface.

Where a surface changes its depth by more than twice the change of height, as at a roof rail, an error of
5 mm in height is one of 10 mm in depth. Such places count as unknown.

### Stretched pictures

On real art the top view was narrower than the written width, while the front view agreed with it. The
written width stays. But either the drawing is too narrow everywhere, and stretching it is right, or only
its ends were read wrongly, and then stretching moves everything between. So the difference of the two,
which grows with the distance from the middle, counts as an error of places along and across the vehicle.
Between a station and an end the nearer of the two counts; the end itself is as safe as the whole length
fits the written one. In the top view only what differs between the two axes counts, since a wrong scale
harms nothing. In the other views the height excuses nothing, because a tilt changes it. Where the front
view shows the same depth of a step, it counts; the other is kept and marked.

### Closed outlines without dents

The owner wants edges that never dip in and out along a curve. A long outline was fitted with points up to 12
pixels apart, which cut off corners and short steps. It is now followed again point by point, and every piece
between two corners is compared with a stiff curve that dents hardly pull. A dent goes back to that curve
only if the brightness changes at the curve itself. So a dark block beside the edge does not dent the outline, while
a real notch stays and is reported. On invented windows with round corners the largest error went from 2.5 to
less than 1.8 pixels, and notches of 3 to 10 pixels, of which many were cut or lost before, were kept.

A first version followed the strongest edge nearby and so was drawn onto a dark seal within the outline (finding
D159-1). Now a strong edge counts no more than a faint one, the search starts from the smooth course, and a second
change of brightness farther out is taken as a sign of a seal. A finer edge filter made it worse, because the faint
edge of a window then drowned in the noise. Of 72 seals none was off by more than 3 pixels without a word, and the
largest error went from 7.2 to 4.3 pixels. A seal all around cannot be told from a frame by the picture.

A faint edge beside a far stronger one was still lost where a slot runs along the edge of a lamp. So the finished outline is
compared with the mark once more, and every change of brightness counts the same there, whatever its size. Of 192
invented lamps 151 are right instead of 31, and 41 are wrong but named.
Without the condition that the outline turns to and fro less, rough marks that cut a curve drew good outlines
onto seals. A first version also took a door opening off its white border, to the line of a flange beside it, because
the mark was rough there. So the border of white paper stays, and a mark that lies between two edges chooses neither.

A dark line all around outside a fainter edge drew the whole outline 6 to 8 pixels out, mostly without a word
(finding D159-3). The search takes the stronger edge within reach, wherever the mark lies. Now a second edge is looked for
on both sides, and the average distance to the mark decides between the two. The average is used because a mark
is rough, but errs to both sides. The outline is named in any case. Of 144 invented cases none is wrong without
a word; with the mark on the edge none is wrong, with a mark 3 pixels too far out about half still are.

### Outlines in the top view

A hood or a trunk lid shows its shape only from above, but the top view of generated art is the least exact one. So the
outline takes its shape from there and its ends from the front and the side view, evenly stretched between them, and every
difference beyond the errors is named. A side view shows the highest place across at each X. That may be a fender, so it cannot give the height of the
panel alone. A line across the panel in an end view gives it where the line lies, which the mark has to say. The side view
gives only the change from there, and two lines also give a crown that changes along the panel. Comparing the ranges of both
views instead left a fender 60 mm above the hood unnamed, because the hood slopes by more than that.
All lines count, each between its neighbours. Far from any line the height rests on the side view alone, and no picture can
tell a fender there from the panel. So that is always named (`side_view_only`), not only when something looks wrong.
Of 237 invented hoods with tapered sides, bowed edges, a changing crown and in part a fender above them, also one that rises
only between the edges, all 84 with lines at both edges and in the middle were within 10 mm. With fewer lines 66 of 153
were; in 59 others at least 95 % of the points were within twice their stated error, and the other 28 were named.
In an earlier run with the same ends, all 222 side ends marked past the corner were within 8 mm. Of 174 marked short of
it 20 were not, 7 of them unnamed.

### Cut corners, and which edge is meant

No rule for a faint edge served both a lamp and a door on real art: what the lamp needs took the door off its
white border. So the person who marks may say it (`edge`: `at_mark`), and the automatic rule stays careful.

A point of an outline moves at most 8 pixels, so a mark that cut a round corner deeper led the outline along the mark
without a word (finding G173-4). Moving again and again helped little, because no edge is in reach. Now the edge
is followed from where the outline still lies on it. Of 206 invented windows with two points in each corner none
is wrong without a word; in a first sample of 72 it was 47 before.

### Seams

The owner wants one line for a seam, in the middle of what is drawn, and the drawn width apart from it. The edge search
finds the two sides of a line, or its middle if it is thin, so it does not fit. A seam is therefore searched as a
strip that is darker than both its sides, measured against the side more like it. A plain edge then gives
nothing. The clearest path that runs on smoothly is taken, with a cost for the distance from the mark, and its middle is
measured between the two places where half of the depth is gone.

On invented seams 2 to 8 pixels wide the middle is right within 0.2 pixels nearly everywhere. Of 600 random cases with crossing
lines, neighbours, paint texture and rough marks, 470 were right, 59 wrong but named, 4 wrong without a word, and 67
were left open.

A first version followed the other seam round where one ran into it at a slant (finding G173-1): 297 of 840 lines
were more than 2 pixels off without a word. Now a line ends on another one that is seen on both sides of it, and none of them is.
Where the other seam only begins there, 40 of 840 are still wrong without a word, by up to about 4 pixels. The
edge of a strip was measured against the brightest place within 8 pixels, so that white paper drew it over (G173-2);
now the surroundings end where the brightness stops rising. Tried and dropped: the check for dents of the closed outlines, which moved round corners by up to
1.4 pixels and let shallow dents of 2 pixels pass.

### Surfaces that curve both ways

An outer edge shows the outermost place along the direction of view. On a flat side that is nearly the
surface itself, on a nose it is not. With S the reach at a height, T the reach at a place across and M the
tip, the depth is taken as S + T - M: exact if the two curves add up. The surface cannot lie farther out than
the smaller of S and T, which a box reaches; a sphere lies farther in than the sum. So half of the smaller
of the two falls, M - S and M - T, counts as an error. Two outer edges along different axes therefore do not
contradict each other, and neither counts before the other, except the front view.

## Limits

- The tilt was not tried on real art yet. It is taken to be the same everywhere, without perspective.
- With fewer than five comparisons a tilt is only warned of. Below about one degree it may stay unseen.

- Nobody can read the depth of a door frame from a straight side view. It needs a cut, another view, a
  written value or a decision by a person. Shading is not used yet.

- Pictures without perspective only. The view from below is not supported.
- A side face lower than 8 pixels gives no height.
- Two lines closer than about 6 pixels can merge into one, such as the foot and the top of a narrow
  flank. The merged line then gets the height of the top inside, and sometimes also outside.
- A recess that no side or end picture shows gets no height. Shading may help there later.
- On a curved surface a line has no single height. The method then gives the height of the edge that
  the side picture shows: up to 5 mm off at a crown of 15 mm.
- Equal shapes in a row, seen from one direction, stay open.
