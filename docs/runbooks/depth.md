# Heights from pictures

`ves.depth` finds the closed lines of a top picture and reads their heights from side and end
pictures. [ADR-010](../adr/010-depth-from-pictures.md) has the reasons, the results and the limits.

**The automatic search works on line drawings only.** For painted art use [marks](#marks-for-painted-art).
On soft painted renderings, with highlight strips and gradual
shading, it finds practically no usable height. It was tried on one real set. Do not trust the few
heights it gives there, whatever their confidence. The scales in `pictures` are still useful.

It needs the CAD packages: `uv sync --locked --extra cad`.

## Pictures

- Orthographic views on plain paper, with dark lines. The whole part must lie in the picture or its
  box, with some paper on all sides and no other drawing or text in it.
- The top picture is required. Forward is to the right in it, and the left side of the vehicle is up.
- Give at least one side picture and one end picture. Heights that both show are far safer.
- Views are named by the side one looks at: `left` shows the left side with the front at the left.

## Request

```json
{
  "format": "ves.depth.request.v1",
  "purpose": "private",
  "pictures": [
    {"view": "top", "file": "sheet.png", "mm_per_pixel": 2.0, "box": [0, 0, 700, 500]},
    {"view": "left", "file": "sheet.png", "mm_per_pixel": 2.0, "box": [0, 500, 700, 800]},
    {"view": "front", "file": "front.png", "mm_per_pixel": 2.0}
  ],
  "sizes": {"x": [-600, 600], "y": [-400, 400], "z": [0, 280]},
  "agreement_mm": 5,
  "decisions": [
    {"action": "confirm", "x": [250, 350], "y": [-250, 250], "side": "inside", "z_mm": 160,
     "source": "Read from the front view by a person"}
  ]
}
```

- `sizes` says where the outline of the part ends in the project frame, by its written sizes. The
  numbers are those of the part that the pictures show, not of the whole vehicle.
- `mm_per_pixel` may be up to 15% off on an axis with a written size.
- `centre_mm` is the project coordinate of the middle of the picture. It is needed only on an axis
  without a written size.
- `agreement_mm` is how far the same edge may be apart in two pictures after the fit. Use 0 for exact
  drawings. Drawn or generated art needs more. A larger value leaves more heights open.
- `decisions` add, confirm or reject a height. `add` needs `error_mm`.

```
uv run --locked python -m ves.depth --request request.json --output <new folder>
```

Output from private pictures is refused inside a Git checkout. Lines of a real vehicle are private
too, so never commit `depth.json`. `synthetic_test` is only for invented parts.

## Marks for painted art

With `marks` the tool measures only the marked features. All points are column and row of the file.

```json
"marks": [
  {"name": "vent", "means": "upper rim of the vent", "source": "Marked by an AI", "side": "inside",
   "outline": [[210, 120], [330, 120], [330, 190], [210, 190]],
   "lines": [{"view": "left", "points": [[212, 560], [328, 561]]}],
   "reach_px": 8},
  {"name": "tower-left", "mirror": "tower-right", "means": "rim of the tower", "source": "Marked by an AI",
   "lines": [{"view": "front", "points": [[95, 640], [110, 632], [126, 641]], "curve": true,
              "level_at": "highest"}]},
  {"name": "tower-right", "mirror": "tower-left", "means": "rim of the tower", "source": "Marked by an AI",
   "lines": [{"view": "front", "points": [[204, 641], [220, 632], [235, 640]], "curve": true,
              "level_at": "highest"}]}
],
"stations": [
  {"axis": "x", "written_mm": 350, "pixels": {"top": 520, "left": 521}}
]
```

- `lines` hold a level line where a side or end picture shows the same edge. `side` says whether that
  is the height inside or outside the outline. Two views from different directions are safer than one.
- `reach_px` is how far off the marks may be, 8 if it is not given. On detailed art a larger value
  leaves most marks open, because it always holds several edges.
- `curve` is for an arc, such as a round rim. A level line would slide along it. `level_at` says which
  point gives the height: `highest`, `lowest` or a column of the file. If the rim is drawn as an
  ellipse, as seen a little from above, its two ends show its true height, not its highest point.
- `pick` chooses between the edges that the result lists: `upper`, `lower` or `paper` for the one
  beside white. Use it after a first run, when the check picture shows which one is right. Beside
  white prefer `paper`: `upper` and `lower` mean another edge as soon as the list changes. With fewer
  than two listed edges they leave the mark open. If one of three edges is not found, they may still
  mean the wrong one, so compare `others_mm`, the edges that were not chosen, after every run.
- `mirror` names the same feature on the other side of the vehicle; both must name each other. An
  open line may be settled by its twin. If the two sides really differ by a few pixels, that can be
  wrong, so check every line with `chosen_by` `mirror` in the picture.
- `stations` are places between the ends with a written coordinate, such as the axles. Give them for
  every view that is stretched unevenly. They work with marks only.
- Without an outline a mark gives its height in `marks`, but no feature for the generators.

Work in rounds:

1. Write a request with the pictures and run it with `--grids`. This only writes enlarged parts of
   each picture with a grid in the pixels of the file. Read the marks there, within 4 to 8 pixels.
2. Run the tool with the marks.
3. Look at every `check-<view>.png`. Orange is the mark, green the edge that was found, red are edges
   between which the tool could not decide, and blue other edges within reach of the mark. Check that green lies on the edge that `means` names.
   "another edge near" means that a rough mark cannot tell the green and the blue edge apart; the
   heights are in `others_mm`, the distances of outlines in `outline_others_mm`. "beside white" warns of another edge seen through an opening, such as a rear window behind the
   windshield.
4. Correct the marks, add `pick` where two edges are listed, and run again.

`edge_error_mm` says how exactly an edge is known in a picture. `error_mm` adds `agreement_mm`, how far
the pictures may disagree.

The grids and check pictures contain the art, so they are as private as the art.

### Steps in side, end and top views

`steps` measure lines where the surface steps in or out, such as door frames, sills and rockers. They
may stand beside `marks` or alone. The rules for marks above hold here too.

```json
"steps": [
  {"name": "door-outer", "view": "left", "means": "outer edge of the frame around the front door",
   "source": "Marked by an AI", "outline": [[310, 560], [420, 560], [420, 700], [310, 700]],
   "depths": [{"side": "outside", "view": "front", "points": [[150, 560], [156, 630], [157, 700]]}]},
  {"name": "door-inner", "view": "left", "within": "door-outer", "means": "inner edge of that frame",
   "source": "Marked by an AI", "outline": [[318, 568], [412, 568], [412, 692], [318, 692]]},
  {"name": "rocker", "view": "left", "closed": false, "means": "upper edge of the rocker",
   "source": "Marked by an AI", "outline": [[250, 720], [560, 720]],
   "depths": [{"side": "above", "view": "front", "points": [[157, 640], [157, 718]]},
              {"side": "below", "view": "front", "points": [[150, 722], [150, 745]]}]}
]
```

- `outline` is closed unless `closed` is false. A closed one has the sides `inside` and `outside`, an
  open one `above` and `below`. An open line that runs up, such as an edge of the B-pillar, has the
  sides `ahead` and `behind` in a side view, and `left` and `right` of the vehicle in an end view.
- `depths` mark where another picture shows one of these surfaces as an edge. For the left side that is
  an edge that runs up in the front or rear view, or one that runs across in the top view. Give two
  points if it is straight and hardly leans, more if it leans or bends.
- Mark the edge up to the height of the step. A depth that ends far from it is `misplaced`.
- The outer edge of a front view shows the widest place of the vehicle at each height. If the step lies
  where the vehicle is narrower, that depth is wrong for it. Leave it out then.
- `only` gives the columns of the side view for which a depth holds, if it does not hold for the whole
  outline.
- `pick` chooses between the edges that the result lists: `upper` or `lower` for an open line that runs
  across, `left` or `right` in the picture for one that runs up, or `paper`. It stands beside `outline`
  for the line itself, and in a depth for that depth.
- Give a long line that leans or bends more than two points.
- `within` names the outline around this one.

**Use clean pictures.** Each picture in the result has `warnings`. `grain` means that the paper is grainy or
unevenly lit, as in a scan or a strongly compressed file. `border` means that the vehicle reaches the edge of its picture or
box. In both cases the size of the vehicle may be wrong in that picture, and with it every distance: do
not use the numbers before the picture is cleaned or the box is made larger.

#### Outlines in the top view: hood, trunk lid, roof opening

A step with `"view": "top"` is a closed outline seen from above. The top view is only a guide. Where the
front view shows how far the outline reaches to the sides, or a side view how far forward and back, those places count.

```json
{"name": "hood", "view": "top", "means": "gap around the hood", "source": "Marked by an AI",
 "outline": [[437, 112], [612, 112], [612, 408], [437, 408]],
 "ends": [{"side": "left", "view": "front", "points": [[411, 300], [411, 345]]},
          {"side": "right", "view": "front", "points": [[111, 300], [111, 345]]},
          {"side": "ahead", "view": "left", "points": [[112, 310], [112, 355]]},
          {"side": "behind", "view": "left", "points": [[287, 270], [287, 315]]}],
 "depths": [{"side": "inside", "view": "left", "points": [[108, 316], [170, 300], [292, 285]]},
            {"side": "inside", "view": "front", "at": "behind", "points": [[113, 300], [260, 286], [409, 300]]},
            {"side": "inside", "view": "front", "at": "ahead", "points": [[113, 345], [260, 331], [409, 345]]}]}
```

- `ends` are lines that run up: `left` and `right` of the vehicle in `front` or `rear`, `ahead` and `behind` in `left` or
  `right`. Mark the piece where the outline reaches farthest, because the outermost point of the line counts.
  Where a flank runs into a corner, mark **a few pixels past the corner**. A mark that stops short of it can give an end
  that is more than 10 mm short, and not every such end is named.
- The outline is stretched evenly between its two ends. An end without a line stays where the top view has it, and is
  in `concerns` as `unchecked`.
- In the result `place_mm` is what counts and `shown_mm` what the top view says. `conflict` says that they differ by more
  than their errors. The place of the other view was used all the same.
- `depths` are heights here. Give the upper edge of the panel in a side view, and in the front or rear view lines on the
  panel from side to side. `lines` then holds the outline in three directions.
- Each line across needs its place: `"at": "behind"` for the rear edge of the outline, `"at": "ahead"` for its front edge,
  or `depth_mm` with the X between which it lies.
- **Mark both edges, and a line between them if one is visible.** Between the lines the crown changes evenly. Far from any
  line the height rests on the side view alone. A fender that rises only there, as over a wheel, makes the panel too high
  and no picture tells it, so `side_view_only` is in `concerns` if more than 60 % of the length has no line. With only one, the crown is taken to
  be the same everywhere; the error grows with the distance from the line, and above 10 mm `corner` is in `concerns`.
- Where a line across lies, its height counts. The side view only says how the height changes from there, because it shows
  the highest place across, which may be a fender. If the two differ there by more than their errors, that is a `conflict`.
- With one of the two alone the height is that of one place only: `outermost`.
- In a side view that looks down, give `depth_mm` with a depth line only if you are sure where that edge lies across the
  vehicle. A nearly flat panel shows its far side there, not its middle.
- `outside` stays in `concerns` as `unknown_depth` until something shows the height around the panel.
- An open line in the top view is a seam or a ridge.

#### Side views that look slightly down

Art is often drawn as if seen from a little above. The same edge then shows twice in the side view: lower
on the near side, higher on the far side. A height from such a view is wrong by the tangent of the tilt
times the distance across the vehicle, about 60 mm for each metre at 3.5 degrees.

The tool finds the tilt from `marks` and corrects the heights. It needs at least five comparisons that
agree, better ten, at different heights and different places across the vehicle:

- a mark with a line in the side view and one in the front view, on the same edge, counts once.
  Mark the end of the edge that the side view sees: the marked range is taken as its place;
- two marks that name each other with `mirror`, both seen in the side view, count once more.

`tilts` in the result and in the summary gives the angle (positive: looks down) with its error, whether
the heights were `corrected`, and `left_out`: marks that do not fit the others. Look at those first. The
warning `tilt` on a picture without `corrected` means that it probably looks down or up, but that more
marks are needed. Heights from that picture are not corrected then. Their `error_mm` holds what the tilt
may do to them, and those that no other view confirms are in `concerns` with the reason `tilt`.

**No warning does not mean that the view is straight.** In a calculation at 3.5 degrees with one of five marks
wrong by 60 mm there was neither a correction nor a warning in 57 of 100 cases; with eight marks in 10.
If too few marks tell the tilt within 15 mm at the side of the vehicle, every mark, step and ridge that
rests on this view alone is in `concerns` with the reason `unchecked`. The same holds for a stated tilt
with a large error, about 1 degree for a width of 1.8 m, unless the tilt itself is far larger. Its `error_mm` does not know of a tilt.

- The correction needs to know where the edge lies across the vehicle. It takes that from the front, rear
  or top line of the same mark, or from the `depths` of a step. Otherwise give `depth_mm`, two project
  coordinates, beside `points` of the line or beside `outline` of the step. Without it the height keeps
  a large error, which `tilt_error_mm` and `error_mm` show.
- **The upper outline of a view that looks down belongs to the far side.** A mark or an open step that lies
  on it but claims the near side gives no height: `far_side`. Mark the lower of the two edges instead.
  A closed outline is not checked for this. A part that only the near side has and that forms the upper
  outline is refused too, although the mark is right.
- `shown_mm` is the height before the correction.
- If the tilt was measured by hand, state it: `"tilts": [{"view": "left", "degrees": 3.5,
  "error_degrees": 0.3, "source": "Measured by a person"}]`. It counts beside the marks.
- The front view is taken as true. `end_view_degrees` estimates its own tilt from the same marks. It is
  only a hint, never corrected, and one wrong mark can make it up.

##### Suggestions

Art often shows few edges that one can name with certainty in both the side and the front view. If the tilt
is stated or was found, the tool lists edges that would fit. `suggestions` holds, for a mark that is settled
in only one of the two views, up to five level edges in the other view that lie where the mark must show,
the best one first; `more` counts the rest. The check pictures show them in violet as `name 1?`.

- Look at each edge in the picture. If it is the same edge, give the mark a line there:
  `{"view": <view>, "points": <points>}`, copied from the suggestion.
- **That it fits confirms nothing**: it was chosen because it fits. In a row of parts of one height all of
  them fit. If you do not recognise the edge, leave the mark as it is.
- Do not use suggestions to check the tilt itself. They would agree with any tilt that was stated.
- Give `depth_mm` with the line if the place is known. Then fewer wrong edges fit.
- In a very rough painting only the 20 000 clearest pieces of edges are searched, so a faint edge can be missing.

#### Rear views

The rear view is never taken as true. A mark with lines in both end views gets the height of the front view. Give details a line in `rear` and one in `left` or `right`, on the same
edge, best at different heights and at different places along the vehicle. At least three have to agree;
if they lie far apart along the vehicle, four, because the tilt has to be found as well. Six let the
tool recognise a wrong one. The side view itself has to be checked by marks in `front`, as above.

- `shifts` tells what was found: `bottom_mm` and `top_mm` to add, `degrees` if the details show a tilt, the
  ranges `x` and `z` that the details cover, and `left_out`. Heights far from those ranges get a large error.
- `corrected` is false if nothing had to be changed, or if `checked` is false.
- `checked` false: fewer than three details, or they do not agree. No height is changed then. A height that
  only the rear view shows is in `concerns` with the reason `unchecked`. **Its `error_mm` does not know of
  a shift that no detail shows.**
- **Perspective is not covered.** If far things are drawn smaller, details spread over the whole length can
  agree by chance, and heights are then off by several times the stated error. In such a picture use only
  details at about the same place along the vehicle, within 0.6 m, and only for heights at that place.
- For a line in `rear`, give `depth_mm`, the place along the vehicle, if no other line of the mark shows it.

The written sizes set the scale of each picture, so the ends of the vehicle have to be clear in it.
`size_differences_mm` in the summary says how much longer the part is drawn than written. Look at the
ends of the vehicle in that picture if it is more than 10 mm either way. A side view that looks down is
taller by itself: its lower end belongs to the near side, its upper end to something farther away, about
50 to 90 mm for 3.5 degrees and a width of 1.8 m. The tool lays the outline over the written height first
and takes this back with the tilt. How much it takes back is an estimate, the better the more shared
marks there are, also with a stated tilt. These lead the tool astray without another
warning: a soft shadow on the paper under the vehicle, dots or dimension lines within about 8 pixels of
it, and parts thinner than about 8 pixels that stick out farthest, such as a mirror.

`edge_error_mm` is about 2.5 pixels, so it falls with a larger picture. For 10 mm a pixel may show at
most 4 mm.

`edge_error_mm` says how well the edge itself is known. Use it for lines of the same picture against
each other, such as two parts that meet. `error_mm` also holds the disagreement of the pictures.

`swerves` lists stretches where an open line left its smooth course, which often happens beside a hole
or a pressed square. `straightened` means that an edge lies on the smooth course too, so the line was
laid there. Otherwise it was left as found. Compare both kinds with the picture.
`farthest` is the place where the line was `away_mm` away, so look there first.

A closed outline gets the same check between its corners. A piece between two corners is compared with a
stiff curve, wobble up to 1.5 pixels is evened out, and a dent goes back to the curve only if the picture
changes there too. Everything else that leaves the curve is kept and reported, such as a real step or notch.
A dent that went back is reported from 2.5 pixels, or from 9 mm in a coarse picture.

**A dark seal just within the edge looks like the edge itself.** If the brightness changes once more farther out,
the outline may lie on the seal. It moves out if it then runs on smoothly, and is in `swerves`. If places stay
where they are, only the longest of them is. The border of an opening that shows the white paper is the opening
itself, so a frame beside it is not listed.
`away_mm` tells how far out the other edge lies. In the tests the line was off by
up to 3 pixels without a word there.

**A second edge all around, such as a dark seal outside a window, is decided by the mark.** The outline takes the
edge that lies nearer to the mark on average, and `swerves` has an entry for each stretch where the second one is seen. So draw the mark
on the edge that you mean: a mark 3 pixels too far out may pick the seal, which was up to 8 pixels off in the tests.
`straightened` says that the outline went over to the other edge. Always compare such an outline with the picture.

**A faint edge at the mark wins over a strong one beside it**, such as the rim of a slot within a lamp. The stretch goes
to the edge at the mark if the outline then turns to and fro less, and is in `swerves`. The strong edge must be about
3.5 pixels or more from the mark, and the faint one within 1.5 pixels. An edge against white paper never gives way. An edge that differs by less
than about 5 % of the full brightness, or lies within 4 pixels of a strong one, may still lose. So keep the mark within
2 pixels of such an edge, with a point at every bend.

If the tool still takes the wrong one, say it yourself: `"edge": "at_mark"` on a closed step keeps the outline on the edge
nearest to the mark, however faint it is and also against white paper. The mark must then lie within about 2 pixels
of that edge. If the outline still ends more than 3 pixels from a marked point, `swerves` says so. Without the field, `"strongest"`, the strong edge wins when a rough mark lies between two.

**Round corners.** If a mark cuts one, the outline follows the edge round it, from where the line still lies on the edge. One point
in the middle of each corner is still safer. `hidden` lists stretches where the picture shows no edge
under the outline. There it only follows the mark.

A thick line 3 to 4 pixels outside a very faint edge may still pull a small opening out without a word.

#### Nose and tail

A nose curves both across and upward. The side view shows only how far it reaches at each height, the top
view only how far at each place across. Each alone puts a lamp at the corner too far out. So mark a
line on the nose or tail in `front` or `rear` and give **both** depths for the same side:

```json
{"name": "lamp-left", "view": "front", "means": "edge of the lamp", "source": "Marked by an AI",
 "outline": [[540, 300], [610, 296], [612, 338], [541, 340]],
 "depths": [{"side": "outside", "view": "left", "points": [[96, 290], [93, 315], [94, 345]]},
            {"side": "outside", "view": "top", "points": [[1130, 260], [1118, 215], [1096, 180]]}]}
```

- Both lines follow the outer edge of the vehicle, over the same heights and the same places across as the line
  itself. Nothing but paper may lie farther out (`outermost`). The back edge of a lamp is not the outer
  edge, even if its glass is white: then there are no `lines`, and the view is in `concerns` as `inner`.
- The place is that on the outer skin. A lamp or a grille that lies deeper looks the same in both views, so its
  depth needs a cut or a written value.
- Cut dimension lines, dots and text beside the vehicle out of the picture with a tighter `box`. In front of
  the nose they hide that the line is the outer edge, and the two views then show up as a `conflict`.
- A top view of another design cannot be told from a stronger curve. Use pictures of one design only.
- `lines` of the step then holds its points in three directions, with the error of each depth. Use them before
  `profile`. What the top view falls back from the tip is taken off what the side view shows.
- Two views do not show how a surface runs at a corner: like a box, or round. `corner_mm` is the part of the
  error from that. Above 10 mm the step is in `concerns` as `corner`.
- With only one of the two the depth is that of the outermost place: `outermost`.
- It works for a door or fender as well, with `front` and `top`. The tip is then the widest place, without
  mirrors: they must not be the outer edge in either view.
- Heights from the rear view need details that check them, see above.

#### Stretched pictures

Each picture is stretched to the written sizes. If it was drawn too narrow, or its ends were read at the
wrong edges, places along (X) or across (Y) the vehicle may be off, most of all far from the middle: a top view
drawn 10 % too narrow by 50 mm at 0.5 m. The tool cannot tell which of the two it is, so it states the error.
**That error is an estimate from the ends and the stations, not a limit.** If a drawing is uneven between them,
nothing in the picture shows it, and the error can even be 0 there.

- `stretch_mm` of a surface of a step is part of its `error_mm`. For the outline of a step and for a ridge
  it stands apart, because it is no error of heights. A mark has `x_error_mm` and `y_error_mm`, and `x_view`
  and `y_view` name the view that shows the place.
- More than 10 mm is in `concerns` with the reason `stretched`, once for each direction (`stretch_along`).
- **Take widths from the front view wherever it shows the detail.** Give a step a line there in `depths`, also
  if the top view has one. If both are clear, `second_to` of the other surface names the view that counts:
  `front`, or else the one with the smallest error. If that view covers only a part of the outline, the other
  one still gives the rest: `alone` is that share, and the concern stays. If they differ by more than their errors, the step
  is a `conflict`.
- The line of a mark in `front` does not measure a width: its ends are those of the rough mark. So the place
  of a mark comes from its outline in the top view, if there is one.
- `stations` keep the places near them safe. Without any, the middle of the vehicle counts as safe.
- Stations also show that a drawing is uneven, such as a nose drawn longer than the space between the axles.
  Then places halfway between an axle and the end are the least certain. The ends are safe if the whole length fits.
- The stretch is measured against `mm_per_pixel`. Where a side view is uneven, give the scale between the axles
  there: the written wheelbase tells it best. Then the doubt lies at the ends, where the drawing is uneven.
- A wrong `mm_per_pixel` of the top view changes both axes alike and is no stretch. In the other views it
  counts as one, because a tilt changes the height by itself. So give their true scale.
- If the two axes of the top view do not fit each other, only one of them gets most of the error: the one that is
  farther from the stated `mm_per_pixel`. If that was taken from the wrong axis, the error is at the wrong one.
- Heights are not covered here, see tilt.

### Ridges and pressed beads

```json
"lights": [{"view": "left", "comes_from": "above-right", "source": "Upper right sides are bright"}],
"ridges": [
  {"name": "pillar-bead", "view": "left", "means": "bead that runs up the pillar",
   "source": "Marked by an AI", "points": [[402, 300], [401, 380], [403, 460]], "width_px": 14}
]
```

- `points` follow the middle of the ridge, `width_px` is its width from one outer edge to the other,
  flanks included. Not the width of the flat top: the direction would then stay open (`flanks`).
- `lights` says where the light comes from as seen in the picture. Take it from a shape near the ridge
  whose direction is known. **A wrong light turns every direction round.** Leave it out if unsure.
- `direction` is `raised`, `pressed` or null; `direction_unread` says why it is null.
  Without a direction the generator may take `raised`, marked as assumed; the place is in `concerns`.
- `height_mm` is always null. Shading does not show it.
- One picture does not show how far away a ridge lies. Give `depth_mm`, two project coordinates along the
  direction of view, if it is known. Otherwise its distance is unknown.

### Seams

```json
"seams": [
  {"name": "door-front-seam", "view": "left", "means": "front seam of the front door",
   "source": "Marked by an AI", "points": [[402, 300], [398, 380], [405, 460]]}
]
```

A seam is a drawn line that is darker than both its sides, or brighter with `"shade": "bright"`. A plain edge
between two colours is no seam (`faint`); mark it as a step.

- `line` is the middle of the drawn seam. Take it for both panels, so that they share one line.
- `width_mm` is the drawn width, apart from the line. **It is not the gap of the real part**: art often draws seams
  far wider. The gap comes from a written value. `width_at_most` true: the line is so thin that it may
  be thinner than that.
- `"closed": true` for a seam that runs all around, such as a fuel flap.
- Put a point of the mark at every bend. A mark that cuts a corner can lead the line onto a neighbour there.
- `hidden` lists stretches where the seam is not seen, as behind a handle. The line runs on smoothly there.
  An open line ends where the seam is last seen. If that is more than 3 pixels before the marked end, `short_ends`
  gives the missing length. A seam that runs into another line or an opening reaches it.
- Wobble up to 1.5 pixels goes back to the smooth course. Larger dents stay and are in `swerves`, as are places
  where the line meets another one beside it.
- Two lines within reach, about equally near to the mark, are `ambiguous`: move the mark onto the right one, or give a smaller
  `reach_px`. If one is clearly nearer it counts, and `others_mm` lists the other.
- One picture does not show how far away a seam lies. Give `depth_mm` if it is known.
- Where the seam runs into another seam, the line ends on the middle of that one, also if the mark goes on a little.
  If the mark goes on by more than 6 pixels, `short_ends` says so.
  Where the other seam only begins there, it could be a bend, so a line that turns away from the mark is in `swerves`.
- Seams up to about 12 pixels wide can be measured. Mark a wider one as two edges with steps. At 16 pixels the width
  came out too small, and a still wider one may be missed or measured wrongly.
- Nearer than about 4 pixels to white paper the paper draws the line over by 1 to 1.5 pixels.
- A very faint seam beside or under a far stronger line can be taken for that line without a word. So compare
  the green line with the check picture.

### Places to look at

`concerns` lists everything about marks, steps, ridges and seams that is open: `box` is the part of the picture
file to show, `place_mm` its middle with null for the axis that the picture does not show, `reason` what
is wrong. `preferred_view` is `front` where pictures disagree and the front view is one of them.

**A feature has a place in all three directions only if two views show it.** A bar in the rear view needs its
distance along the vehicle from the top or side view. Without one, `x` or `y` of a mark is null, the
reason is `unknown_distance` (`unknown_depth` for a side of a step), and `possible_mm` is the range in
which it can lie at all. Do not put it on the nearest surface.

| Reason | What to do |
|---|---|
| `unknown_distance`, `unknown_depth` | Mark the same edge in a second view, or give `depth_mm` |
| `tangent` | The surface runs nearly along the direction of view there; take its depth from another view |
| `far_side` | The mark lies on the outline of the far side; mark the edge of the near side |
| `tilt` | The mark is in `left_out`: check whether both lines mean one edge. Otherwise the view is probably tilted: add marks, or a line in the front view |
| `unchecked` | The height rests on a rear view, or on a side view whose tilt nothing checks: add marks that another view shows too. Or the mark does not fit the other details in the rear view |
| `stretched` | The place may be off by `stretch_mm`: mark the edge in the front view, or give a station |
| `outermost` | Give the depth from the second view too, see nose and tail |
| `inner` | The line lies within the vehicle in this view: mark the outer edge beside the paper |
| `short_end` | A seam is not seen up to its marked end: move the mark, or say how it ends |
| `hidden` | A stretch of a seam or outline is not seen: look whether the smooth line is right there |
| `corner` | Look at how round the corner is, or take the depth from a cut or a written value |
| `conflict` | `shown_mm` is what this view gives, `preferred_mm` what the front view gives |
| `unknown_direction`, `unknown_height` | A person decides whether a ridge is raised, and how high |
| the others | As for `status` and `open` above |

### What the result holds

In `depth.json` each step has its `outline` in the plane of the view, and `surfaces` with a `profile`:
places along the outline and the project coordinate of the surface there. For the left side Y is
positive. `conflict` means that two pictures give one side different depths;
both are listed. `unknown` lists the sides without a depth. **Do not fill them in without saying so**: a value
that a person or a generator assumes must be marked as assumed.

| `open` of a mark | Meaning |
|---|---|
| `conflict` | The pictures show different heights |
| `uneven` | Mirrored features differ by more than their edge errors, so one of them is wrong |
| `misplaced` | A line lies beside the outline, so the marks do not show the same feature |
| `unmeasured` | No clear edge near any line, or only one of the far side; `status` of each line says why |

## Result

`depth.json` holds `features`, each with its line, `levels` (settled heights) and `open` (unsettled
ones). `pair` names the same line on the other side of the vehicle. `source.json` holds the request and the SHA-256 of each picture.

| Reason | Meaning | What helps |
|---|---|---|
| `conflict` | Pictures show different heights, or one shows nothing that high there | Decide which picture is right |
| `ambiguous` | Several edges fit | A picture from another direction, or a decision |
| `shared` | The one edge also fits other lines | The same |
| `covered` | Something in front may hide the real lower edge | The same |
| `weak` | Chance could explain the match | The same, or a smaller `agreement_mm` if it is true |

First look at `pictures`: a scale far from 1 means a wrong `mm_per_pixel`, a wrong size, or something
else in the picture. Everything that is not listed as a level is unknown, not flat.
