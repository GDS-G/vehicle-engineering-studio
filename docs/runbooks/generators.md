# Vehicle generators

`ves.generators` turns a vehicle blueprint into a frame and a master body. It writes CAD recipes,
builds them with the CAD kernel, and measures the parts together. The result is for tests. It is
not approved vehicle geometry.

## Run it

```
uv sync --locked --extra cad
uv run python -m ves.generators build --blueprint fixtures/generators/invented-unibody-sedan.json --output Build/sedan
```

A frame takes seconds and a body two to three minutes. The command prints the checks and ends with
code 1 unless the result is `pass`. The output folder must be new.

| Command | Result |
| --- | --- |
| `list --source FILE` | Vehicle names in a CommonWorlds blueprint file |
| `import --source FILE [--outlines FILE] --vehicle NAME --output FILE` | One vehicle as a `ves.blueprint.v1` file |
| `plan --blueprint FILE --output FOLDER` | Recipes and the list of assumptions, without the CAD kernel |
| `build --blueprint FILE --output FOLDER [--timeout SECONDS]` | Recipes, STEP and BREP parts, and `report.json` |

## Private data

This repository is public. Blueprint numbers, traced outlines and renders of real or planned
vehicles must not enter it.

- `fixtures/generators/` holds invented vehicles only.
- An imported blueprint always has the purpose `preliminary_test`. Its output is refused inside any
  Git checkout, `Build/` included.
- A blueprint marked `synthetic_test` may name only invented sources.

## Blueprint

`src/ves/generators/blueprint.py` lists every size, point and feature line with its meaning. Axes
are X forward, Y left, Z up, in millimetres. The origin is on the ground below the front axle,
because drawings and data sheets measure from there.

Projects use another origin: the ground midway between the axles (ADR-002). `placed` in
`blueprint.py` moves the whole blueprint there once, before anything is generated. Recipes, parts,
measured places and the values in the reports all lie in the project frame, so an x in a report is
half the wheelbase larger than in the blueprint. `blueprint.json` in the output stays as given.
Without a wheelbase nothing is generated.

Each value has a source and a basis: `stated`, `derived`, `proposed` or `traced`. An unknown value
is null and gives a reason. Contradictions between values are reported as conflicts; the generator
does not correct the blueprint.

The CommonWorlds importer turns X round once. If the frame drawing shows another wheelbase, only
the section that the drawing marks as stretchable changes in length.

## What is assumed

Most of the body's shape is an assumption until drawings are traced. `plan.json` and `report.json`
list for each part:

- `used`: blueprint values that the part depends on;
- `changed`: blueprint values that could not be used as given, with the given and the used value,
  the reason and the cause: `generator_limit` when the generator cannot build the value,
  `blueprint_contradiction` when the blueprint's own values cannot all be true;
- `assumptions`: each value that the generator chose, with the reason;
- `missing` and `skipped`: parts and steps left out, with the fields they need;
- `feature_lines`: whether each line was traced or assumed.

A frame that no drawing shows is built from assumptions and listed under `concerns`:

- **Floor tunnel:** 24% of the floor between centre plane and wheel housing, to each side.
- **Ladder rails:** straight, 75 x 120 mm, 24% of the body width from the centre plane, at least 40 mm
  from every tyre, below a given floor and above the ground clearance.
- **Crossmembers and body mounts:** six and four, evenly spaced.

Tyre sizes are never assumed.

## Body

The left side follows six named lines from bottom to top: `rocker`, `lower_crease`, `shoulder`,
`glass_base`, `roof_rail` and `centre`. Each line gives a width and a height at every station. A
section passes through all of them with a curve in between, and smooth lofts join the sections. The
right side is the mirror image.

To replace an assumed line, add a line with the same name to `feature_lines` in the blueprint. The
other lines stay as they were. With `crease` true the line is a sharp edge, otherwise the surface
runs smoothly across it. The strips between lines have names in `REGIONS`, so that panels can be
split from the master later.

### Extra lines

`accent_lines` holds up to 24 more lines with names of your choice, such as a hood ridge, a second
side crease or a wheel-arch flare. A line may run in any direction and may start and end part-way
along the car. Give its crest on the left half as points, and in `reach` how far the slope runs to
each side. Points outside the body make a ridge, points inside it a groove of at most 18 mm. An end
that lies on the surface fades out there. A line that cannot be built is listed under `skipped`.

Extra lines never change the surface around them. With flares, `body_width` is the width over the
flares and `side_width` the width of the body sides.

### Hood edge

`hood_width` is the width of the hood at its rear. The hood edge is a line of its own on the skin. It
is separate from the crease that runs to the foot of the windshield pillar, and does not cut the
body yet.

### Traced outlines

The blueprint can hold flat outlines from drawings. With a side silhouette, the outlines replace the
six assumed lines and shape the whole body. Without one they are only checked when the file is read.
See `fixtures/generators/invented-traced-sedan.json`.

| `use` | View | Meaning |
| --- | --- | --- |
| `silhouette` | side, plan | The whole side outline, closed; or half the width along the car |
| `section` | front, rear | Half width from bottom to top at the station `x` |
| `opening` | any | A closed line that cuts through the body, smooth between its corners |
| `panel` | side, plan | Closed: the line of a panel that becomes a part of its own, see below. Open: an edge between panels; kept, not used yet |
| `reference` | any | Kept only |

`corners` lists the points where the drawing has a sharp corner. The line is smooth between them.
Without the list, corners are found from the bend. The report lists found corners as `derived` under
`outline_corners`, never as traced. An outline clicked with few points (on average more than 75 mm
apart) is built as the line that the drawing window shows. Only between two points far apart on the
underside, where that line would sink below both, the underside is straight, and the report lists
that as `underside_straight`. `accuracy_mm` says how well a line is known. `width_basis` and `height_basis` are for
lines where one of the two was not seen in the view. `drawings` holds scale and size of each view.
Views that give different sizes are reported as conflicts and never averaged. A line that crosses
itself is refused.

The body is what two lofts share: the side outline carried across the car, and the sections carried
along it at the width of the plan outline. The drawings do not show everything, so these stay
assumptions and are listed in the report:

- below the belt a section keeps its shape along the car, scaled to the plan width, and blends into
  the next one. At its own station a drawn section has the width that it shows, because the front view
  counts before the top view: the plan outline is moved there, and the movement ends at the next
  section or at nose and tail;
- a section through hood or trunk bends in to the lid just below it. Where the vehicle is taller, that
  bend lies higher by the same amount, and beside the cabin there is none, so it leaves no groove along
  the side;
- pillars and roof keep the width of the nearest section that shows them; a section through hood or
  trunk does not change them;
- the roof falls towards the sides as the cabin section shows it, hood and trunk as their own
  sections show it, or by 60 mm without one;
- without a plan outline, nose and tail are rounded by a fixed amount.

The belt is the lower edge of the longest window in the side view, if no size gives it. A plain
proportion that a drawing replaces is not listed as an assumption.

All widths are scaled by up to 1 % so that the widest place of the body has the written width. That
place is read at the stations of the loft, where the built skin has the planned width; the built body
can still be up to 0.5 mm wider, because the skin between two stations is not a curve through them.

Few points stand for a side outline, chosen on the centre plane. Where nose and tail fall back towards the
sides, a line gets more points until its sections there are within 3 mm, as far as a recipe has room.

With a plan outline, nose and tail follow it round the corners as well. It may stop before the centre
plane; from its last point to the centre the end is then rounded evenly. Trace it as far in as the
drawing shows it.

Sections through hood, cabin and trunk give the best result; one through the cabin is enough. If the
side outline would fold over itself with the falls and roundings of the other views, the body is
left out. The report says whether the outer surface or the cavity folds, where, and what is needed.

The underside stays open. It is the part of the side outline that runs flatter than 30 degrees,
followed from its lowest point, so a tail that rises gently towards the bumper belongs to it. The
frame ends ahead of the bumpers' lips.

Where the stated sizes, the side outline and the sections disagree, the report lists a conflict with
both values and says which one is used: the side outline for heights, a drawn section for the width.
The built body is compared with the outlines as used. Where a section and the side outline disagree
about the height, the concern names the station of the section. If the side outline is more than
10 mm higher there, the side can be hollow beside the section. The concern measures the planned
side under straight lines of up to 400 mm along the car, within 400 mm of the section, and says how
deep it lies and where, if that is more than 3 mm: 29 mm on an invented hatchback whose hood section
was moved back by 250 mm and so lies 45 mm under the side view.
Where a section fits side and top view within 10 mm at some other station, the conflict names that
station. A section that fits nowhere is a contradiction between the drawings, and no other place is
proposed for it.

A windshield or rear window traced across the centre is made even: both halves get their mean. The
glass is cut only where the side outline slopes, so a lower edge that reaches below the hood or trunk
does not cut a groove into them. The report states both under the assumptions, as well as places
where the smooth side line leaves the straight one by more than 20 mm between two distant points.

**Openings from above** show the engine bay and the trunk open. Trace the opening in the plan view
as one closed line across the centre, or as its left half ending on the centre plane. `depth` says
how far the cut goes down from the lowest place of its edge; without it only the skin is cut, 60 mm.
The cut stops where less than the wall of 30 mm would stay beside it, for example above a nose that
draws in below the bumper; the report then lists the depth as changed. The skin is cut before floor
and wheel housings are added, so no such opening can damage them. The same holds for openings in the
front and rear view below the hood and trunk, such as grille and lamps.

One opening may run from the rear edge of the roof to the tail when the rear window and the trunk
have no panel between them. It takes the place of a rear window traced in the rear view, and the
report has a line saying that the two are one opening, with the largest sideways distance between
their edges.

A trunk open from above and an opening in the tail with nowhere 250 mm of skin or more between them are one
opening down to the rear sill: the skin straight above the upper edge of the opening in the tail is left
out. It is listed as `..._joined` and in `concerns`. It stays when that upper edge has less than
60% of the width of the trunk, or when the opening is less high than the skin above it, like a strip of lamps.

**Side drawings that look slightly down or up.** Whatever lies nearer to the viewer then shows lower, or
higher. An outline can have a `tilt`: `degrees` (positive looks down) and `error_degrees`, one standard
deviation, as `ves.depth` reports them. Without `tilt` nobody has measured the angle; that does not mean
that the view is straight. In a project the picture of an outline states it. A tilt without an error
counts as known to 1 degree.

- If the angle is more than three times its error, the generator plans the body, works out how far out
  each edge lies, and takes that part of the height back: from the silhouette at top and bottom, from openings
  and other lines at the skin they lie on. Otherwise the lines stay as drawn.
- `side_view_tilt` in the report gives the angle, its error, whether it was `corrected`, the largest
  movements (`top_mm`, `bottom_mm`, `moved`), how far the corrected silhouette moved to become smooth between
  its corners (`smoothed_mm`, at most 3 mm), and the `stretches` of the bottom line that stay uncertain.
- `concerns` names heights that can still be more than 10 mm off. That happens where the underside
  turns up into a bumper, because a tilted drawing does not show where the flat part ends.
- Written heights count, then those of a front silhouette. `concerns` names a side silhouette that is
  more than 10 mm higher or lower than the front one. If its tilt is unknown, part of that may be depth.
- If the full correction gives no body, or its steps do not come to rest, the last lines that give a
  body are used, and `concerns` says how far heights can still be off. It also names side lines without
  a tilt beside others that are corrected.
- Only side drawings are corrected so far. A tilt of another silhouette is named in `concerns`.

A window drawn both from above and from the front or rear is cut once, as seen from the front or rear.
Both count as the same window if they cover the same part of the glass and the narrower one has more than 60% of
the width of the other. `concerns` names edges that differ by more than 10 mm, seen from above. In all
three views, an outline that ends on the centre plane is a left half. Its ends may lie
up to 10 mm beside the plane. Ends beside it, and sides that differ by more than 10 mm, are listed
under `concerns`.

`closed_over` in the report names hood or trunk when no opening shows at least a
quarter of it.

The body is one closed solid with a 30 mm wall, wheel arches, housings and window openings. In
ladder vehicles it carries its own floor. In unibody vehicles the floor is part of the frame.

### Panels

A closed line with `use: "panel"` in the side or top view becomes a part of its own, such as a door
or the hood. `panel` names it: `hood`, `trunk`, `front_door`, `rear_door`, `front_bumper`,
`rear_bumper` or `other`. A line in the side view gives a left and a right part. In the top view the
left half is enough, if it ends on the centre plane.

- **One line for both sides of the gap.** The drawn line is the middle of the gap. The panel ends
  1.5 mm inside it and the body 1.5 mm outside it, measured along the skin, so the gap is 3 mm also
  where the skin leans.
- **One skin.** A panel is cut from the skin of the body, so both are flush. The inside of its 1 mm
  sheet is a copy of the same skin, moved in one direction. Where a panel bends far, the sheet gets
  thinner at the edge; less than 60% is listed as `panel_thin`.
- **The built skin counts.** Between its sections a loft runs a few millimetres beside the planned
  surface. The skin is therefore built once beforehand and looked at along the panel lines. If that
  fails, the planned skin is used and the gaps are measured all the same.
- **The same door as a panel and as an opening:** the panel gives the line, the opening is compared.
- **A window inside a door** opens the door, not the body.
- **Two panels drawn up to 12 mm apart, or overlapping by as much, share one line,** the one in the
  middle, because no useful skin fits between them. The report says how far apart they were. A strip of body less than 20 mm
  wide that still stays between two panels is listed as `panel_narrow`.
- **A line that cannot be used never stops the car.** If a panel line still crosses itself after it
  is moved by half a gap, or leaves hardly any panel, that panel is left out, the body stays closed
  there, and `panel_unusable` names it. Edges under 5 mm are left out of a line beforehand.
- **Half a hood or lid seen from above:** an inner edge drawn up to 12 mm from the centre plane is
  moved onto it.
- **Skin between two doors that lie apart** stays smooth as drawn, because closed doors do not cover it.
- **Panels that still overlap** after their lines were joined are listed as `panel_overlap`.
- **Names:** the part is called like its outline. If another part has that name, for example a hood
  outline called `body`, the part gets `panel-` in front and the report says so.
- **Two lines for one panel, or a panel inside another:** one is built. A door counts first from the
  side, hood and trunk lid from above; otherwise the larger one counts. The other is listed as
  `panel_twice`.

Folded edges, inner parts, hinges and seals are not built yet.

**Door openings have a step.** Up to the line of a door only the outer 20 mm of the 30 mm wall are
cut away. Inside the line a flange stays, 30 mm wide and 10 mm thick, which the door closes against.
A pillar between two doors so has a step to each. Where both doors end at one line, the two flanges
are the pillar. The three sizes are assumptions in the report. All doors of one side are set back in
the same direction, so both steps of a pillar are level.

### Build rules that shape the vehicle

`build_vehicle(..., rules=)` and `quick_check(..., rules=)` take the rules of
`ves.buildrules.book.present`. Only active ones count, and for each part the one that
`ves.buildrules.rules.counting` gives for its role and this vehicle. Without rules the usual values
stay.

- **S1, gap between parts:** its width and tolerance are planned, built and checked, from 1.5 to
  8 mm. Another width is not built; the usual 3 mm is used, and the report says so.
- **Between two panels** the rule of the higher rank counts (`ves.buildrules.rules.seam_target`): one
  for this vehicle, then one for all, then the public one. Two of the same rank give the mean, which
  is listed as an assumption with both names. So 5 mm at the front doors alone means 5 mm all round
  them, and 3 mm at the rear doors except toward the front doors.
- **Where the width changes,** both gaps keep their width up to the end of the line that the panels
  share. An edge that runs on there, such as the opening in the body above two doors, moves slowly
  over 120 mm to each side. The part opposite steps back by the rest.
- **Two rules that contradict each other** end the build before it starts (`rules_contradict`).

The report has `rules_used` (rule, version, field, value and roles) and `rules_not_followed` (every
other active rule for this vehicle, with the reason). `rules_used` says what the parts that were built
were **planned with**. Whether the finished part keeps to it is said by its check, such as
`front-door-left: gap to its neighbours, least`. A rule that another one outranks names that one.

**Known limit.** By chance, writing a large part to its file and reading it back can move its centre by
a little more than the limit of 0.0001 mm. The part is then refused, and the report says by how much.

Where a wide gap puts the edge of a panel on a fold of the skin, the edge lies on one side of the
fold here and on the other there. In a side view it is still smooth, but rule S2 finds a dip. The
invented hatchback with 5 mm at the front doors shows this at the top edge (2.6 mm).

### Smooth lines

A hand sets points a little to either side of the line it means, and a curve through all of them dips
in and out. `fair.py` makes panel lines, openings and sections smooth between their corners:

- Waves shorter than 50 mm are taken out. Around a dip that is left, the line is made stiffer step by
  step until the dip is gone, so a line moves only as far as it has to, and never more than 10 mm.
- A bend the other way that is 3 mm deep or more was meant and stays. So do corners: those marked in
  the drawing that turn by 10 degrees or more, and every point where the line turns by 25 degrees.
- Two panels that run on one line keep one line. The longer piece is made smooth and the other laid on
  it. If each goes on alone at one end, that piece stays as drawn.
- A line that moved by 0.5 mm or more is listed under `assumptions` as `<name>_smoothed`, and dips that
  could not be taken out as `<name>_dips`.

Panels, door steps and openings are cut along one curve from each corner to the next, not along short
straight pieces, so their edges have no kinks. Where the skin itself has a crease, an edge that runs
across it still bends there.

A curve ends wherever it would stand out of its points by more than 0.5 mm. So a short straight piece
between two corners stays straight also where the corners are flat ones.

### Gaps cut square to the skin

A 3 mm gap cut straight from the side is narrower between its walls where the skin leans: at the top
of a door only 1.1 mm were left. So the walls stand square to the skin (`square.py`):

- Doors and door openings are always cut this way. Hood, trunk lid and other panels seen from above
  are cut straight down while at least 90% of the gap stays, and square where the skin falls away more.
  The body is then cut square through its wall and straight down inside that.
- The direction of the wall is a mean over 300 mm to each side. A wall that follows every small turn of
  the skin gives a body that the kernel refuses.
- Where walls square to the skin would cross each other, all of them lean less, and the part lists the
  share as `edge_square_to_skin`. The gap is then narrower inside than at the skin.
- Each side of a gap is set back by how the skin runs on its own side, from the line to 1.5 mm beside
  it, so a crease may lie in the gap. Where the skin turns along the line, the line gets points up to
  5 mm apart.
- A body that needs more points than a recipe holds gets fewer of them on these walls, and lists how
  far they then leave their lines as `cuts_leave_their_lines_by`.

### Bar below the rear window

Where one opening from above takes the rear window and the trunk together, no skin is left between
them. The bar that the window stands on is then built as the part `rear-window-bar`. It has the skin
and the wall thickness of the body and touches the body at both ends. Its front edge is the base of
the rear window. With a line for the trunk lid it ends 3 mm before the lid; without one it is 120 mm
wide, which the report states as an assumption.

Behind the bar the line of the lid counts: the body closes up to it, even where the one opening was
drawn wider. The report gives the largest distance between the two lines.

### Outlines stored in a project

`src/ves/outline.py` defines the outline that a person traces in the studio: 2 to 500 points, marked
corners, and `curve`, the smooth line between them. It uses the project frame, whose origin lies
midway between the axles (ADR-002). `project_blueprint` below turns project outlines into
a blueprint. `half_widths` cuts the smooth line of a plan silhouette, because a round nose bulges a
little past its first point. Programs in other languages check their copy of `curve` against
`fixtures/generators/invented-curves.json`.

### Written sizes

Written sizes stand above drawings. Before anything is planned, `fit.py` moves the outlines so that
the vehicle meets its length, overhangs, width, height and ground clearance. The wheels stay where
the wheelbase puts them: only what lies ahead of the front axle and behind the rear axle is stretched
or shortened. Openings move with their view. If the length is written and the views disagree about
nose or tail, both use the places that the side view gives. The report lists every movement with its
scale under `moved_to_written_sizes`. However large, it is no failed check: the written size counts,
and the drawing is what is off. A size whose basis is `derived` or `traced` was read from a drawing
itself and moves nothing.

A built body must meet written sizes within 1 mm. Where openings take away its ends, 3 mm count.

### View from the front

A silhouette from the front, drawn as the left half from the lowest to the highest point, stands above
the plan outline and the sections: the body is made as wide as it at every height. Above the belt a
section keeps its drawn width, so the cabin does not follow a waist of the plan outline. Trace it
without mirrors, and up to the roof: it is fitted to the written width and height, so a mirror makes the
body narrower, and a line that ends at the hood is stretched to the roof. A line that starts on the
ground keeps its heights. Without any section, the front view also gives the shape of the cabin. A
silhouette from the rear is used only without one from the front. The finished body is compared with it
over its whole length.

Such a line may begin with the underside, from the centre plane or from anywhere below the body out to
the lower outer corner, flat or rising or falling a little. The side begins at that corner: the place
furthest out and down, where a rise of less than 1 in 4 counts as level. The run before it is not
used, neither for the widths nor for the heights, and the assumption `<name>_underside_not_used` says
how far out the corner lies and at which height. Read as side, 760 mm of flat underside made a body
that came to a point at the bottom, and no body at all. A section is read in the same way. A run
that rises steeper than 1 in 4 is read as side, and a step in the underside close to the corner is
read as drawn.

A view from the front or rear with which the widths of the body give no outline that can be built
does not cost the body. It is left out and the body is built from the other drawings, with the rear
view in place of the front one if there is one. The quick check lists it under `left_out` with the code
`view_left_out`, and the build has a concern with the same code and high severity. Both name the
outline, its view, and the height at which it is furthest from plan outline and sections, with both
half widths. The built body is then not compared with that outline. A waist that the front view shows
and that can be built is built: the front view stands above the top view.

### Places to look at

`concerns` in the report lists places that a person should look at. A concern never changes the
result and never stops a build.

| Field | Meaning |
| --- | --- |
| `id` | Stays the same from build to build |
| `kind` | `unclear`: a drawing or size leaves something open. `design`: a flaw of the vehicle itself |
| `code`, `title`, `part` | What it is about; `part` is the name of a part or null |
| `unclear`, `assumed`, `settle` | One sentence each or null: what is open, what was built instead, what would settle it |
| `value` | The difference or assumed size as `amount` and `unit`, or null |
| `field`, `view` | Where to change it, and the view that shows it best |
| `box_mm` | The place in the project frame, as x0, y0, z0, x1, y1, z1, or null |
| `picture` | The picture that the outline was traced on, as `sha256`. `box_px` is null, because a project does not store the size of the picture |
| `severity` | `high` is for a person to look at first, `low` for the rest. High ones come first |
| `outline` | The name of the outline that it comes from, or null |
| `conflict` | The `id` of the entry under `conflicts` that says the same, or null |
| `camera` | Null for now |

High are a planned part that is missing, a panel line that gives no part, a broken rule or flaw of the
design, anything more than 10 mm off, and a guess at the shape of the cabin, the roof or the ends.
Guesses at hidden parts are low, and so are two sources that differ by 10 mm or less. Missing
parts come first, then broken rules, then the largest differences.

Listed are planned parts that are missing, sources that disagree, outlines more than 10 mm away from
a written size, front and rear drawings that differ by more than 10 mm, places where the body leaves
a drawn line by more than 10 mm, a track wider than the body, sections that are only a proposal, and
assumptions that shape something visible: the floor tunnel, the rails of a ladder frame, the cabin
seen from the front, and the rounding of nose and tail. Uneven panel gaps, edges that are not flush,
parts that should touch and do not, thin sheet, and a panel drawn twice are listed too.

Where the builder itself is the cause, check and concern say the same: "This is a known limit of the
builder, not a fault of the design". Such a concern has the kind `unclear`. It is low only where
something could not be read: a gap that is right wherever it was read but unread at a few places
(`panel_gap_unread`). What was measured and lies outside its limit is high, whoever is the cause: a
sheet that is not 1 mm everywhere (`builder_limit`), because its inner side is the skin moved one
way for the whole panel. The check still fails or stays `not_measured`; no tolerance is widened.

A sentence gives a measured value with one digit, and with up to three where one digit would land
on the limit: 1861.04 mm against a limit of 1861 reads "1861.04", never "1861".

A section with the basis `proposed` was not traced. The body is compared with it under `compared`,
and a difference is never a failed check.

## From a studio project to a vehicle

`ves.generators.vehicle` is used by the vehicle-build job. It starts from the vehicle specification
and the outlines of a project.

| Function | What it does |
| --- | --- |
| `project_blueprint(spec, outlines, slug)` | Makes the blueprint. Its purpose is always `preliminary_test` |
| `quick_check(blueprint, plan=False)` | Says what is missing, assumed, contradictory or left out. With `plan=True` it lists every assumption. It plans and does not build: an assumption says that the CAD kernel checks the body only in the build |
| `unsuitable_folder(purpose, folder)` | The reason why results must not go into a folder, or nothing |
| `build_vehicle(blueprint, output, timeout_s, progress)` | Builds and measures the parts, then writes the files |
| `summary(report)` | A short form of the report for the studio, at most 200 KB |

Only `GeneratorError` leaves these functions, and only when nothing can be built. Contradictions and
missing details are reported, and the build goes on.

- Written sizes stand above outlines. If the length differs from wheelbase plus overhangs, the
  overhangs give way, and a conflict names both lengths.
- One written overhang gives the other. An outline that shows an overhang more than 10 mm longer or
  shorter is a conflict, and the written size is used.
- A side outline must reach past both axles. Otherwise its scale or origin is wrong, and the check
  says so. An opening whose middle does not lie on the body is left out.
- An overhang, width or height that is not written is measured on the outlines and listed as measured.
- Ground clearance, windshield, rear window and roof length are found on the side outline. Without a
  side outline nothing can be built.
- Tyre sizes are never assumed. Without them the frame, wheel openings and housings are left out.
  A size that cannot be on the vehicle, such as a tyre wider than the track, is a conflict and is
  treated as not given.
- Of two outlines for the same view or station the first is used. The other one is a conflict. Two
  closed lines for one named panel in one view are a conflict too; one of them is built.
- An open line that names a panel makes no part. The check says so before the build, under `missing`
  and `left_out`, and the build lists it under `concerns`.
- Every planned part is in `parts` of the report. One that could not be built has `built: false`
  and the reason in plain words, is in `left_out` too, and makes the result `fail`.
- Whatever is left out makes the result `incomplete`, never `pass`.

The output folder must not exist yet. It holds one STEP file for each part that was built,
`assembly.step`, `vehicle.glb`, `report.json`, `subject.json` and `blueprint.json`. In the GLB each part
is a node with its name in `extras.ves_part`.

`subject.json` tells the check against the build rules what was built: name, role, STEP file and SHA-256
of each part, all in vehicle coordinates. The role of a panel comes from its `panel` field: `hood`,
`trunk-lid`, `front-door`, `rear-door`, `front-bumper`, `rear-bumper`, and `panel` for any other.
`vehicle` is the vehicle ID of the project, or the name of a blueprint that belongs to none. `places`
says where the rules have to look. Each place comes from a line that the generator cut along:

| Place | Rules | From |
| --- | --- | --- |
| `seam-<part>` | S1, S2 | The panel line, for each door, hood or lid that is a part of its own |
| `trunk-opening` | B6 | The opening cut for the trunk, down to where it was cut |
| `door-pillar-left`, `-right` | B7 | The skin between the openings of the front and rear door |
| `roof-front-edge` | B5 | The upper edge of the windshield opening, laid on the planned skin |
| `arch-<wheel>` | S10 | The round cut for each wheel in the body: centre, radius and from where to where across the car |

Corners of a seam are those that the drawing has, and where a wheel arch cuts the panel. A bend to the
inside is counted where the line turns inward by at least 10 degrees within 300 mm along it; the length
of the whole curve does not decide. A long shallow curve, such as the rear edge of a hood below a curved
windshield, is no bend, and the check counts the same way. A kink that
only comes from the straight pieces of a curve is a fault, and S2 reports it. Where the generator has no exact
line, or had to assume it, the place stands in `left_out` with its kind, its parts and the reason in
plain words; `details.places_left_out` in `report.json` has the same. The rule check then says of
that place that nobody looked there, and still reads the other places of its kind. If measuring
fails as a whole, every seam stands in `left_out` with the message of the failure. A panel that is
welded to the body has no gap and therefore no place. A seam whose skin partly leans too far is
stated, and the check answers that it could not look there. Slope and ledge at the windshield (B3,
B4) are always in `left_out`, because the body has neither yet.

`missing` names every planned part that is not in the build, with its role and the reason: a part
whose build failed, a frame or body that could not be planned, and a panel line from which no part
could be made, such as one drawn in the rear view. No rule that needs such a part can be met.

`not_modelled` in the report lists what the generator does not make yet, with the parts that this
build leaves loose for that reason: the frame without mounts, and the tyres without hubs. `waits_for`
is the role that the holding part will have. `gap_mm` is the distance to the nearest other part, or
null if the distance is not known. The tyres are not files of the build; the clearances are measured to
them. A frame that touches its body is not in the list.

## Checks

The finished parts are measured in up to four processes at the same time, one for each core that
the computer gives. A whole car takes about 0.5 GiB in each. The result does not depend on their
number, an error in one of them fails the step, and all of them end with the job.

Sizes are measured on a mesh that follows the surface within 0.2 mm; the report gives this value
beside each size.

| Check | Limit |
| --- | --- |
| Each part is one valid solid, also when read back from its files | CAD kernel |
| Length, width, height, ground clearance and front overhang of the body | 3 mm; 1 mm for written sizes of a body from outlines |
| Frame: both ends, rails or sills along their length, every crossmember and mount, firewall, floor, its rear edges and tunnel are in place, and tubes are hollow | 3 mm |
| Blueprint values are used as given, or changed only a little | 100 mm |
| Left and right mirror each other, at about 200 points spread over each part and 200 where a mirrored point is furthest from any other | 0.05 mm |
| No waves between sections, at five places in each gap along the side, shoulder and roof | 3 mm |
| Control: a wave of twice the limit is reported | 3 mm |
| The middle of each extra line lies on the body | 5 mm |
| Windshield base, roof peak and A-pillar base lie on the body | 3 mm |
| Feature lines and the hood edge lie on the body, halfway between sections | 5 mm |
| The middle of each window and each traced opening is open | 40 mm, or 80% of the way to its edge |
| Left and right half of a window traced across the centre | 15 mm |
| Distance from the places of each traced outline to the body, on average | 2 mm |
| The same, at the farthest place; `at` says where it lies and `body_is` in which direction | 10 mm |
| Sides between the drawn sections, against the width that all drawings give together | 2 mm on average, 10 mm at the farthest place |
| Wall of the body along the sides and roof, and from outside into nose and tail | at least 20 mm |
| Material between two traced openings of the same view | at least 20 mm |
| Pillar between a windshield or rear window and the next side opening | at least 20 mm |
| Skin between an opening from above and the next opening in nose or tail; the two may also be one | at least 20 mm |
| Skin between an opening from above and the glass | at least 20 mm |
| Rim beside an opening from above, below its cut edge | at least 20 mm |
| Floor and wheel housings below the openings are whole | 3 mm |
| Frame, body, panels and tyres do not overlap, as in rule S5 | shared volume up to 10 mm³ |
| Those that do not overlap do not touch either | gap above 0 |
| Gap between a panel and its neighbours, smallest and largest, every 2 mm along the whole edge as in rule S1 | 3 mm, 0.5 mm more or less |
| Flange round a door opening, every 40 mm, except where an arch or a window takes it | at least 5 mm thick |
| The same flange, how deep it lies behind the skin of the closed door | 20 mm, 10 mm more or less |
| The same gap 5 mm from each corner of a panel | 3 mm, 1 mm more or less |
| Outer sheet of a panel, straight through it at its thinnest and thickest place | 1 mm, 0.1 mm more or less |
| Step between a panel and its neighbours, along the lines | 0.5 mm |
| Length, width and height | of the body together with its panels |
| Parts that belong together touch: the bar below the rear window and the body | gap up to 0.05 mm, shared volume up to 10 mm³ |
| Control: a tyre moved into the frame, and one moved into the body, is reported | 1000 mm³ |

The result is `pass`, `fail` or `incomplete`. It is `incomplete` when everything built is right but a
part or step was left out for missing data, or a check could not be measured; `left_out` names what
is needed, and the check its reason. Only `pass` ends with code 0. A failed check names its place.

The gap is read by the function of rule S1. It takes the faces of the outer skin by an angle
(`within_degrees`) that lies midway between the last of them and the first edge of the sheet. Where
no angle tells them apart, that check is `not_measured`, and about 60 places along the line are
measured instead.
A gap that is right wherever it could be read, but was not readable everywhere, is `not_measured`
too, with the number of places, the reason and the first place. One place that is wrong is a `fail`.
Two parts that touch are looked at twice: the CAD kernel can miss even deep overlaps, so its answer
"nothing shared" counts only when the look with lines from `ves.buildrules` says the same. Where
that look has a doubt, the check is `not_measured`.

Outlines are compared at the points of the drawing, not at the reduced points used for building. The
skin is met from outside, so its inner side never counts, and a value below 0 means that the body is
too small there.

- **Side and plan outline:** the outline of the whole body, seen from the side or from above, so
  rounded ends and corners count. Beside a windshield or rear window the pillar is measured, because
  the window is open in the middle. Where a door or a wheel arch takes the widest place of the plan
  outline, the body is compared above or below it, at the width that the section gives.
- **Sections:** the skin at 24 to 80 places spread along the line, from the sill to the middle of the
  roof, at the width of the plan outline and the height of the side outline.
- **Closed panels count.** Where a line runs over a door, the hood or the trunk lid, the distance to
  that part is measured, because the body is open there.

Where openings in nose or tail remove its foremost place, the body is shorter by that much. The length
check then expects the shorter body and states the difference as `taken_by_openings`.

Each of these checks gives `places` and `places_measured`. `places_beside_openings` counts the measured
places whose drawn line is itself cut away: the widest place beside doors and wheel arches, the roof
line above the glass and the hood line above the engine bay. There the skin beside the opening is
compared with the surface before cutting, further in or lower than the line. The finished body can
be smaller than the drawing at these places, and the check does not show by how much.

`not_measured` in the report counts the
places that were left out and why: an opening that no panel closes, a wheel arch, an extra line, or
a section that lies above the side outline. With fewer than half of the places of the side or plan outline there is no
result for it. A section needs a quarter of its places. In both cases the vehicle is `incomplete`.
A feature line without any
measured place makes the result `incomplete`, and so does a windshield or rear window whose pillar
could not be found.

The frame is compared with the smoothed rail, not with the traced one. The report gives the largest
difference between the two as `rail_moved_sideways_by` and `rail_moved_in_height_by`. Ladder rails
have straight faces with a section at each bend, and follow the smoothed line within 0.5 mm.

Not checked: feature lines within 250 mm of the nose and tail or beside a wheel arch, waves next to
an extra line, the ends of extra lines, steering and suspension travel, engine and seat space, door
edges, and likeness to a drawing beyond the traced outlines.

## Known limits

- Where a panel line runs along a crease of the skin or crosses one at a small angle, the gap can be
  up to 1 mm too wide over a few centimetres, such as at the upper corner between two doors. The
  report names the place and the value.
- Where a crease of the skin crosses the line of a panel, the edge can wobble by 0.4 mm over less than
  10 mm. Rule S2 names it as a kink.
- The sheet of a panel is the skin moved in one direction, chosen so that the thickness is off by the
  same amount to both sides. On a door that leans much at its top, 0.85 mm of 1 mm are left there.
- Only closed lines in the side and top view become panels. A tailgate or another panel drawn in the
  rear or front view is named in `left_out` and by the quick check, and the skin stays closed there.
- A traced side outline with many bends or much noise is followed less closely, up to 4 mm away.
  One that then still needs more than 74 points is refused.
- Feature lines cannot be combined with traced outlines; they are listed as skipped. Extra lines can,
  but no such body has been built yet.

- Assumed shapes are plain. They show that the method works, not what a vehicle looks like.
- Nose and tail are single rounded surfaces without lamps, grille or bumpers.
- Panels are plain outer sheets without folded edges or inner parts. Bumpers are not separate yet.
- On vehicles with a sloping tail, the ledge below the rear window is thin.
