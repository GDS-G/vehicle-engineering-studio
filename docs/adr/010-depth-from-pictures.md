# ADR-010: Depth from pictures

Status: points and features implemented for VES-0037; independent review pending. Shading, height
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

Thirteen more heights lie on pieces of lines without an exact counterpart, so they are not judged here.

## Result on real art

The automatic search does not work on soft painted renderings. The lead tried it on one real set of
four views, about 1000 pixels long. The fit to the written sizes worked. But none of ten places that
the lead had read by hand got a height, and the few heights that came out lay on scraps of lines and
could not be confirmed, some of them with a confidence of 0.98. Highlight strips along the edges,
gradual shading and many small holes break the closed lines up. The confidence is therefore not valid
for such art. The results above hold for line drawings only.

The next step is a guided mode: a person or an AI marks a feature roughly in each view, and the tool
finds the exact edge near the mark and measures it.

## Limits

- Pictures without perspective only. The view from below is not supported.
- A side face lower than 8 pixels gives no height.
- Two lines closer than about 6 pixels can merge into one, such as the foot and the top of a narrow
  flank. The merged line then gets the height of the top inside, and sometimes also outside.
- A recess that no side or end picture shows gets no height. Shading may help there later.
- On a curved surface a line has no single height. The method then gives the height of the edge that
  the side picture shows: up to 5 mm off at a crown of 15 mm.
- Equal shapes in a row, seen from one direction, stay open.
