# CAD recipes and worker

Work M03-02 / VES-0006. A recipe is typed JSON describing one part. The worker builds it with
build123d/OCP in a separate process, writes STEP and BREP, reads both back and compares them.

Every recipe states its `purpose`. Two are accepted:

| Purpose | Use |
| --- | --- |
| `synthetic_test` | Invented dimensions, such as the box, rim and loft fixtures |
| `preliminary_test` | Dimensions from drawings that are not final. For local tests only |

Neither is approved vehicle geometry. That stays blocked until the owner approves source references.
The purpose is in `recipe.json`, `report.json` and the job report. In `part.json`, and so in the
project, the `provenance` of a preliminary part starts with `PRELIMINARY TEST.` A synthetic part has no
such label. The same recipe under another purpose is another recipe, so it needs a new part revision.
Do not commit preliminary recipes or parts: the repository is public.

## Commands

```powershell
uv sync --locked --extra cad
uv run python -m ves.cad --recipe fixtures/cad/rim.json --output Build/rim-01
uv run pytest --basetemp=Build/test-tmp tests/cad
$env:VES_CAD_FULL_SWEEP = "1"; uv run pytest --basetemp=Build/test-sweep tests/cad -k primitive_pairs   # all 375 pairs
uv run python -m ves.cad.fixtures fixtures/cad   # rewrite the committed fixture recipes
```

The command prints the report and exits 0. On failure it prints a JSON error to stderr and exits 1.
Use a new output folder each time; an existing one is never overwritten.

## Entry point for other modules

```python
from ves.cad.worker import run_recipe

result = run_recipe(recipe, output_dir, timeout_s=120, cancelled=None)
result.part  # ves.assembly.PartDefinition
result.report  # measurements, deviations, digests and kernel versions
```

`recipe` is a `Recipe`, a mapping or a `Path` to JSON. `cancelled` is an optional function polled
every 0.1 s; return True to stop the run. The call blocks, and several threads may call it at once
because each run has its own process. It returns plain data, never kernel objects.

Every failure raises `CadError` with `code`, `message`, `step_id` and `evidence`:

| Codes | Meaning |
| --- | --- |
| `invalid_recipe`, `invalid_request`, `output_exists` | Rejected before the worker started |
| `invalid_profile`, `invalid_axis`, `edge_selection`, `face_selection`, `invalid_target`, `invalid_recess`, `invalid_bead`, `invalid_crease`, `invalid_sheet` | A step's input does not fit its geometry |
| `no_effect`, `empty_result`, `solid_count` | A step ran but gave the wrong kind of result |
| `boolean_mismatch` | A Boolean or a recess gave a valid solid of the wrong shape, so the step was refused |
| `wrong_round` | A fillet or a recess gave a valid solid, but a round does not have the stated radius |
| `invalid_solid`, `self_intersection`, `too_complex`, `kernel_error` | The kernel failed or its result was rejected |
| `export_failed`, `roundtrip_mismatch`, `invalid_report` | Files or measurements could not be trusted |
| `timeout`, `cancelled`, `cancel_check_failed`, `worker_crashed` | The process did not finish |
| `kernel_missing`, `kernel_load_failed` | The CAD extra is absent, or it is present but did not load |
| `file_error`, `internal_error` | A folder or file could not be used, or VES has a fault |

`output_exists` can also be raised at the end if another run created the folder meanwhile.

## As a job

The `cad-recipe` job type builds a recipe and defines the part in the project. It needs the `cad`
extra where the jobs run. Save a request as JSON and queue it with `ves submit-job`:

```json
{
  "project_id": "PROJECT_ID",
  "base_revision": 0,
  "idempotency_key": "rim-1",
  "job_type": "cad-recipe",
  "params": {"recipe": "PUT THE RECIPE OBJECT HERE"}
}
```

- Success stores the files as project artifacts and adds one revision with `define_part`.
- One part ID and revision can mean only one recipe. Another recipe under a used number is refused
  with `recipe_conflict` or `part_revision`, before anything is built. This is checked again when the
  job finishes, because another job can define the part meanwhile.
- Queue the next recipe after the previous job has finished, and use the new project revision. Recipes
  queued together from one revision cannot all succeed, even for different parts: the first one moves
  the project, and the others are built and then fail with `stale_revision`.
- `ves list-revisions` shows no command for a revision written by an early version 3 build after the
  store already had its revision log. See ADR-007.
- The same recipe again builds and succeeds without a new revision, while its part is in the project.
- Failures keep the codes in the table above. `file_error` and `worker_crashed` are retried, and the
  rest are final. `memory_limit` can also come from the job itself.
- A recipe cannot be a generation graph node yet, because node parameters hold only single values.

## Output folder

The folder appears under its final name only after every check passes.

| File | Content |
| --- | --- |
| `part.brep` | Exact geometry, millimetres, part-local frame, no stored triangles. Mesh from this |
| `part.step` | STEP AP214 interchange copy, millimetres |
| `part.json` | `PartDefinition` with bounds, parameters, sockets and artifact digests |
| `report.json` | `ves.cad.report.v1`: measurements, read-back deviations, sharpest corners of rounds, versions |
| `recipe.json` | The validated recipe that was built |
| `worker.log` | Worker output, normally empty |

A failed run leaves `<output>.failed-<id>` beside the requested path. If the caller itself is killed,
or Windows holds the folder for over 5 seconds, `.<output>.<id>.partial` remains. Neither is a valid result.
Nothing deletes these folders automatically.

**Meshing:** build123d 0.14 `Shape.mesh` and `Shape.tessellate` use a *relative* linear tolerance.
Asking for 0.1 mm (0.5 rad angular) left the loft skin about 1.8 mm off on average. For a tolerance in
millimetres call `BRepMesh_IncrementalMesh(shape.wrapped, tolerance_mm, False, angular_rad, False)`.

## Recipe

Steps run in order, refer only to earlier steps, and the last one is the result. Every step must
reach the result. `parameters` record what a generator was given; editing them does not change the
geometry. Placements use the assembly `Transform`, and profiles lie in its local XY plane.

| Operation | Notes |
| --- | --- |
| `extrude` | Along local +Z |
| `revolve` | Axis in the part frame, in the profile plane, not crossing the profile |
| `loft` | 2 to 32 sections with the same profile kind and segment layout; `ruled` for flat sides |
| `sweep` | Polyline with mitred corners, or spline. The profile sits on the path start; `x_axis` sets roll |
| `union`, `cut`, `intersect` | A cut tool that misses its target, or that the kernel ignored, is an error |
| `fillet`, `chamfer` | Edges chosen by a box region, curve type and the steps they lie on, with a required exact count |
| `recess` | Presses an outline into a curved skin; see below |
| `bead` | Raises or presses in a ridge along a line on a curved skin; see below |
| `crease_line` | Presses in a body crease that fades at both ends; see below |
| `sheet` | A pressed sheet of even thickness from a base shape and a list of pressings; see below |
| `place`, `polar_array` | Rigid move; 2 to 64 even copies over a full turn |

Profiles: rectangle, circle, ellipse, polygon, a closed smooth curve through points, or a closed chain of lines, arcs and splines. In
lofts also `corner`; see below.

**For a smooth opening use one `closed_spline`:** `{"kind": "closed_spline", "points": [[x, y], ...]}`. It has no joint, so no kink. A
chain of splines has free ends at every joint: on an invented door the kinks were 0.8 degrees with points 4 mm apart and 5.7 degrees
with points 25 mm apart. Do not repeat the first point at the end, and set the points as evenly as the shape allows.

**Tried and left out: one shared point spacing for the splines of a loft.** It made a body of two crossed lofts build four times
faster. But each loft then changes its end sections a little, so neighbouring lofts no longer meet exactly, and the check refused
all four invented vehicle bodies at that union. Look at it again only if a real body takes more than about 400 s, and then as a
choice for a single loft that has no neighbour.

**What works instead: place the points at equal shares.** If the points of a spline divide its chord length in the same shares in
every section, the loft gets few knots and neighbours still meet exactly. VES_Vehicle_Generator reported 12 knots instead of 242
and a traced body in 161 s instead of 496 s.

### Creases with a radius

A crease drawn as a corner between two segments splits the skin into two faces. Put a `corner` between the two segments in every
section of a loft, and the skin stays **one smooth face** with a radius along the crease:

```json
{"kind": "line", "to": [850, 600]}, {"kind": "corner", "radius": 20}, {"kind": "line", "to": [720, 1200]}
```

- **The radius may change from section to section, and the crease may fade out:** let its angle go to zero. Let the radius grow as it
  fades. With the same 20 mm all the way, the crease narrowed to 11.6 mm between two sections; with a growing radius to 19.3 mm.
- Several creases in one section work, also when one fades out while another begins.
- **Tolerance:** at a section the sharpest radius must be within 20% of the one asked for. Halfway between sections it must be at least
  half of it, checked at seven places. Below 2 degrees a crease counts as faded and is not checked. `wrong_round` says where it
  failed; add a section there or let the radius grow.
- **`report.json` lists the sharpest radius found along each crease, and where.** Anything set in square to the skin, such as sheet
  metal, must stay below it.
- The skin meets the drawn section within 0.005 mm at each section, and may pass further off between them, like any loft.
- **Limits:** only in a smooth `loft`. Two such lofts that share a section can differ there by that 0.005 mm, so they may not meet
  exactly. Segments joined by corners become one edge, so a `fillet` can no longer pick them apart.

### Choosing edges by the steps they lie on

A box region alone often takes too much: on an invented door it also held the crease. `"on": ["panel", "skin"]` in `edges` keeps
only edges that run along the skin of both steps, checked at nine places within 0.001 mm. Name one or two earlier steps. The box
region and the count still apply. A step named only here does not count as used. Recipes without `on` keep their digest.

### Recesses, returns and flanges

`recess` presses an outline into the skin of a solid: a panel, a rib, or the return of a door opening.

```json
{"op": "recess", "id": "flange", "target": "skin", "profile": {"kind": "rectangle", "width": 500, "height": 300},
 "placement": {"translation_mm": [0, 850, 650], "rotation_xyzw": [0.7071067811865476, 0, 0, 0.7071067811865476]},
 "depth": 8, "wall_angle_rad": 1.5707963267948966, "rim_radius": 2.5, "foot_radius": 2.5}
```

- **Direction:** local +Z of the placement points into the part. The example looks at the left side of a vehicle.
- **The floor is the skin itself, moved straight in by `depth`.** It keeps the curve and the crease. A floor set in square to the skin
  would fold over itself where it is deeper than the radius of a crease; this one cannot.
- **On a skin that leans, the depth square to the skin is smaller than the written one**, by the cosine of the lean: 1.5% at
  10 degrees, 6% at 20 degrees, 13% at 30 degrees. In the same way a flange measured along the skin is wider than in the outline.
  `report.json` lists for each recess the steepest lean found on the floor and the depth square to the skin there.
- **Walls:** `wall_angle_rad` is the angle between wall and outline, a right angle by default. A smaller angle makes the recess
  narrower further in. The outline then has its stated size in the plane of the placement, so put that plane at the skin.
- **Stepped frame of an opening** (return, flat flange, second return): two recesses, the second with a smaller outline and the first as
  its target. Its `depth` counts from the floor of the first.
- **Checks:** the depth is measured along straight lines at 600 places inside and around the outline and on both sides of every wall,
  and must be right within 0.001 mm. Volumes are not used: on an invented body of 4.6 m the error of a volume, about 2 millionths,
  was more than the check allowed, and correct recesses were refused. A wrong spot smaller than
  the space between the lines can escape this check; on a door field of 1500 x 700 mm they are about 50 mm apart on average. The floor must not open
  into a hole of the part. Rim and foot must each be one closed line with material beside it. Rounds are measured like those of a `fillet`.
- **`invalid_recess`** means that the recess does not fit: it goes through the part, the outline reaches the edge of the skin, leaning
  walls meet above the floor, or a radius leaves nothing of a wall. The message says which.
- **Rim or foot across a line where the skin bends**, such as where two lofts meet: round that line first, with a `fillet` or a `corner` of at least **twice** the radius of
  the rim and foot. On invented skins, a 5 mm rim and foot worked in all 70 tries across lines that bend by 7 to 20 degrees and have a radius of 6 mm or more; at 39 degrees
  7.5 mm still failed in 3 of 10, and 10 mm worked in the 5 places tried. Across a line that stays sharp, or has a smaller radius than the rim, it depends on the place. If the foot does not
  fit after the rim, the step tries the foot first. Moving the outline by up to 1 mm did not help.
- **Depth:** beside a skin that slants by an angle `s` a round of radius `r` takes `r * tan(45 + s/2)` of the wall, so rim and foot of 5 mm need more than 10 mm, and 14.3 mm at
  20 degrees. A refusal gives the depth for the steepest place.
- **`islands`** are up to 16 outlines inside the recess, in the same plane, where the skin stays as it is. Their walls and rounds are like those of the recess; leaning walls make an island wider
  further in. Between two borders 2 mm of flat floor must stay after walls and rounds. Otherwise the message gives the room there is at the tightest place, and the room it needs. An island
  cannot lie inside another one. Of 79 random recesses with one or two islands on two invented
  skins 65 were built. The others were refused, mostly because an island came too close to the border.
- **An oval (`ellipse`) with leaning walls** is often refused, as an island always: the kernel cannot shrink an ellipse. Draw it as a `closed_spline`;
  one of 24 points took 20 s, and 60 s with an island.
- **Corners of the outline** need a radius larger than rim and foot once the skin slants: with 5 mm rounds, corners of 6 and 8 mm worked at 5, 10 and 20 degrees, corners of 0 to 5 mm did not.
- **Also refused, although possible in principle:** 6 mm rounds on a 20 mm deep recess across two creases of 20 and 30 mm radius, and
  a second recess that shares a wall with the first.
- Raised shapes other than ridges are not covered yet.

**Time:** two recesses with rounds on an invented skin with a rounded crease took about 110 s. About 45 s of that is the search for
self-intersections, 28 s exact volumes, 17 s the Booleans and 12 s finding rim and foot. The same frame on a skin with a sharp
crease and no rounds took 9 s, and the one with rounds on a skin with `corner` segments 71 s. Ask for a `timeout_s` of 600 or more for a body with several openings; that has not been tried yet.

### Ridges and grooves

`bead` makes a ridge (`"out"`) or a groove (`"in"`) of even width along a line on the skin, with round ends. Use it for the
stiffening ridges of pillars, firewalls, frames and floors.

```json
{"op": "bead", "id": "rib", "target": "skin", "direction": "out", "width": 24, "height": 5, "wall_angle_rad": 1.0471975511965976,
 "line": {"start": [-240, 0], "segments": [{"kind": "line", "to": [240, 0]}]},
 "placement": {"translation_mm": [0, 850, 850], "rotation_xyzw": [0.7071067811865476, 0, 0, 0.7071067811865476]},
 "top_radius": 1.5, "skin_radius": 1.5}
```

- **Line:** lines, arcs and splines in the placement's plane, seen along local +Z, which points into the part. They must join
  without a corner. The round ends reach half a width past both ends of the line.
- **The walls start at the skin**, also where it curves, so the width stays even along the line. The top is the skin moved straight
  out or in by `height`; on a skin that leans it is lower square to the skin, as for a recess.
- `wall_angle_rad` counts from the placement's plane. Where the skin leans, one wall is steeper against it and the other flatter, by
  up to the slant in `report.json`. The report also gives the width left at the top.
- **Checks:** the shape that is added or taken away must have the volume worked out from line, width, height and wall angle, within
  0.2%; about 0.01% was measured on an invented curved skin. Its height is then measured on the part like the depth of a recess. The
  lines at the skin and at the top must be closed. Rounds are measured.
- **`invalid_bead` names the value to change and what fits,** for example "needs a width of more than 5.87 mm".
- **Limits:** the whole bead must lie on **one** smooth face, so it cannot cross a sharp crease (give that a `corner`) or another bead.
- **Time:** 10 to 20 s for each bead with rounds on that skin; 12 to 17 s for one of 1.8 m on an invented body of 4.6 m.

### Body creases

`crease_line` presses in a hollow along a line on the skin: steep beside the line, flat beyond, and fading at both ends. The line itself stays a crisp edge.

```json
{"op": "crease_line", "id": "crease", "target": "skin", "side": "right", "depth": 8, "steep_width": 25, "run_out_width": 110,
 "fade_length": 250, "bottom_radius": 10,
 "line": {"start": [-700, 0], "segments": [{"kind": "spline", "through": [[0, 30]], "to": [700, 20]}]},
 "placement": {"translation_mm": [0, 1500, 450], "rotation_xyzw": [0.7071067811865476, 0, 0, 0.7071067811865476]}}
```

- **Side:** `left` or `right` of the line on the way from its start to its end, seen from outside along the placement's +Z.
- **Shape:** from the line the hollow gets deeper up to `depth` at `steep_width`, and shallower again up to `run_out_width` beyond. The depth counts straight in **from the skin at each place**, so the
  hollow keeps the shape of a skin that turns away or is hollow itself. `bottom_radius` rounds the bottom, and the depth counts at the bottom of that round. Over `fade_length` at each end depth and
  both widths shrink **together**, to 1 to 3% at the tip. A hollow that only gets shallower would meet the skin at almost no angle, and the kernel then made invalid solids.
- **Checks:** the tool must follow the stated shape within 0.2 mm, measured at 25 places across, between every two of its 17 or more sections. The cut is then checked like every other. If a check
  fails, the step builds the tool up to seven slightly different ways.
- **Across a line where the skin bends:** a smooth hollow cannot follow that. The last tries therefore have straight walls, and `report.json` says `"follows_skin": false`. **Look at `largest_error_mm` then:** it is the
  most by which the hollow is deeper or shallower anywhere than stated. The error lies beside the bottom, where `deepest_mm` does not show it: with a bend of 23 degrees and a depth of 11.8 mm the hollow was
  9.1 mm deep at a place where 4.7 mm were stated. The step does not refuse this; it refuses only a hollow more than a quarter deeper than `depth`. That is often so from 23 degrees on, but not always. A
  crease along such a line, without crossing it, is no problem. If the error is too large, round the line in the skin first, or move the crease.
- **`invalid_crease` names the cause:** the part ends, has an opening or is too thin there, the line bends too tightly towards the hollow, or the hollow cannot follow the skin.
- **Tried on invented skins:** 240 of 240 random creases, 5 to 12 mm deep, passed all checks; the skins turn by up to 40 degrees
  within 150 mm or are 5 mm hollow beside the line. 63 of 63 creases across or along
  seams at 0 to 10 degrees passed, where the skin bends by at most 1 degree.
- **Limits:** only hollows, not raised lines. The edge at the line stays sharp; rounding it afterwards has not been tried.
- **Time:** 5 to 16 s for one crease of 1 to 1.4 m on a skin of 2 m.

### Pressed sheets

`sheet` makes a whole pressed part, such as a floor or a firewall, in one step: a base shape, pressings on it, an outline and holes.

```json
{"op": "sheet", "id": "floor", "thickness": 1, "thickness_side": "below",
 "outline": {"kind": "rectangle", "width": 300, "height": 200},
 "holes": [{"kind": "circle", "radius": 20, "center": [90, 60]}],
 "along": {"start": [-150, 0], "segments": [{"kind": "arc", "through": [0, 20], "to": [150, 0]}]},
 "pressings": [
  {"kind": "rib", "line": {"start": [-120, 0], "segments": [{"kind": "line", "to": [120, 0]}]}, "width": 25, "depth": 5, "ramp": 14},
  {"kind": "panel", "profile": {"kind": "circle", "radius": 30, "center": [-90, 50]}, "depth": -8, "ramp": 16},
  {"kind": "ring", "center": [90, 60], "radius": 40, "width": 25, "depth": 4, "ramp": 14}]}
```

- **Base:** the height over the placement's XY plane is that of `along` at the place's X plus that of `across` at its Y. Both are lines of (X or Y, height); leave out both for a flat sheet. They must reach over the
  whole outline, have no corner and rise by at most 65 degrees.
- **Pressings:** a rib along a line, a panel inside an outline, a ring round a centre. `depth` above zero goes towards local +Z and counts along Z, not square to a slanted base. `ramp` is the width of the sloped wall
  seen from above. `width` and outlines are measured at half the depth.
- **Order counts:** a later pressing replaces the depth of the earlier ones inside its border and blends into them over its ramp. Two equal ribs that cross keep their depth, they do not add up.
- **Radius:** at the top and the foot of a wall the smallest radius is about ramp² / (6 × depth): 6.5 mm for a depth of 5 mm over 14 mm. A panel with sharp corners is much tighter there; draw its corners with
  arcs. A bend towards the thickness needs a radius of 1.43 times the thickness, or the step refuses it and says where. `report.json` gives `smallest_radius_mm` and its place.
- **Thickness** is square to the sheet and goes `below` or `above` the drawn side. **Outline and holes** are cut along local Z.
- **Checks:** the finished part must cover the area of its outline, be within 0.3 mm of the stated height and within 10% of its thickness, at 400 random places, along each rib and ring, and where the calculation expects the largest errors. If the heights would be too far off, the step first tries a finer grid. The largest errors are in the report.
- **Sharp corners of a panel come out rounder**, up to 1 mm off the stated height within a ramp of the corner; `largest_error_mm` includes that and `largest_error_at_mm` gives the place. Over 0.3 mm the report also names it under `assumptions`. Draw the corners with arcs to avoid it.
- **`invalid_sheet` names the cause** and mostly the value that would fit.
- **Tried on an invented sheet** of 1,200 x 600 mm with 12 pressings, many crossing, and three holes: on a flat, a curved and a tunnel base the height was within 0.06 mm at 400 random places and the thickness 0.98 to 1.01 mm.

- **Random trial:** of 97 invented sheets with 1 to 9 pressings 68 were built, 0.90 to 1.04 times as thick as stated. 14 of them were more than 0.3 mm off the stated height, all at a sharp panel corner, at most
  0.96 mm; more than a thousand other places measured on each never showed over 0.01 mm more than the report. Refused were 21 for a bend too tight for their thickness, 3 for their thickness, 2 for their height and 3 for a hole too close
  to an edge.
- **Time and size:** about 15 s for a sheet of 600 mm. A floor of 1,700 x 1,480 mm with 15 pressings took 90 to 124 s as a complete job and its STEP file 19 MB; **give a sheet of more than one square metre a
  `timeout_s` of 300**. Above that size the grid gets wider, and each ramp must be at least twice as wide as the grid; the refusal gives the width.
- **Steps after a sheet**, such as a cut or a union, get the kernel's full checks, which can take minutes on such faces. Put holes and outline into the sheet itself.

A face with more than 1,000 patches is measured along its border instead of being cut at every knot, which would take many minutes.

## Limits

| Limit | Value |
| --- | --- |
| Coordinates and lengths | ±50,000 mm; lengths and radii at least 0.01 mm |
| Steps, Boolean tools, result solids | 128, 64, 64 |
| Points per profile or path / per recipe | 256 / 4,096 |
| Faces after any step | 5,000 |
| Recipe input file | 1 MiB |
| Provenance / each text parameter | 1,900 / 500 characters |
| Time | 120 s default, 3,600 s maximum |
| Memory | 4 GiB on Windows and Linux; not limited on macOS |
| File size | 512 MiB on Linux; **not limited on Windows** |

`memory_limit_bytes` in the report is the limit that applied, which can be lower than 4 GiB if one was
set outside VES. It is null when there was none, and an outside limit on Windows is not visible. A
worker that reaches the limit fails with `kernel_error`, `kernel_load_failed` or `worker_crashed`, depending on where it was.
If the caller is killed, the worker is stopped too. See ADR-007.

## Checks and tolerances

Every step must give valid solids with positive volume that pass the kernel's validity check and its
Boolean argument check. The second is needed because the first accepts some self-intersecting sweeps.
After a step with a target, the argument check covers only the faces that the step changed and the faces beside them. The
last step always gets the full check. **Limit:** if a middle step made a fault that this shorter check missed, and a later
step cut the fault away, the part would pass. The review found two planted faults that the shorter check misses: an old
copy of the target left beside the result, and one solid wholly inside another. The point check on every union, cut and
intersection refused all 170 of these.

Times on a 4-core cloud machine; others differ, one by a factor of three:

| Invented part | Before | Now |
| --- | --- | --- |
| Ruled body, 168 faces, three cuts | 44 s | 14 s |
| VES-0026 sedan body, 46 steps, 186 faces | 155 s, then refused | 76 to 87 s |

Each file is read back and must keep the same solid and face counts, within these limits:

| Quantity | Largest deviation |
| --- | --- |
| Volume and area | 1e-6 relative |
| Centroid and bounds | 1e-4 mm |

**If this comparison fails, the part is written once more with exact borders.** Each edge has a curve in space and one on
each of its two faces. After cuts and unions the ones on the faces can lie a little beside it: 0.004 mm on an invented car body of 244
faces. The STEP reader draws them anew, exactly, so its centre was 0.000176 mm off that of the right body, and the part was refused.
The second time these curves are drawn anew before measuring; no surface and no curve in space changes, and the limits
stay the same. On that body the centre is then 0.000000002 mm off. If the file really holds another shape, it is still refused. The drawing takes 1.5 s
there, writing and measuring again about one more minute. A part that passes at once is written as before.
The redrawn part is also compared with the one before: the same solids and faces, volume and area within 2e-4 relative, the centre
within 0.001 mm and the bounds within 1e-4 mm. Otherwise it is refused as `roundtrip_mismatch`, and the text says that it is another part than before.

**Measurements:** volume, area and centroid are integrated adaptively, on copies of the faces that are cut at every knot of their
splines. Without the cuts the kernel takes too few points there: the volume was 2.6% off for an invented plate inside one closed
spline, 14% for a plate cut by a box, and 62% for a closed spline with strong waves. With them it is within 1e-6 relative of the area found
by following the outline. The kernel can lose a piece of a face while it cuts: on an invented car body 5% of one small face, and 0.1% of the volume with it. So the
pieces must have the same area as the face in the two parameters of its surface, apart from what a border moved by 0.0001 mm would
change, and at most 1e-4 of the face (rounding was like 0.000012 mm at most on five invented bodies and on beads). If not, the face is cut in
another way, up to six. An edge that the kernel made with a loose tolerance (0.65 mm was seen) changes every cut a little; then the best way is taken if it is
within 1e-4 of the face, else the run ends with a `kernel_error`. As a second guard, the area of every cut face is compared
with that of the uncut one, and if these disagree with that of a mesh. More than 1% of the whole area is a `kernel_error` too.
On an invented car body with 122 faces one measurement takes about 8 s.
The area of an elliptical side was up to 0.8% off in invented parts and is now within 1e-9 relative.
**Reports made before this change can have wrong volumes, areas and centroids for parts with spline outlines. Make them again before
using them, for example for mass.** The shapes were not affected.

A spline outline that crosses itself is refused with `invalid_profile`.

In tests against exact formulas, volumes
of elliptical, spherical, conical and ring solids were within 1e-8 relative; the kernel's default was up to 0.05%
off on trimmed curved solids. On an invented 5.3 m ruled body with three holes, the default centroid differed by
1.8e-4 mm after read-back, so a good file was refused. It is now below 1e-6 mm, and the read-back limits are unchanged. A
5 mm cavity in that body is still refused.

**Bounds** come from points on the part. A mesh with 0.05 mm deviation (0.01% of the size of a part over
500 mm, 0.1% below 50 mm) finds the candidates, and each is moved uphill to its peak on the exact edge or face. The kernel's own
answers were not good enough: its box was up to 4.8 mm too large on trimmed curved parts, and its distance
search was 5.6 mm too small on a smooth loft. Limits:

- Known answers are met within 1e-6 mm. On 179 random curved parts no sampled point lay more than 1e-5 mm outside.
- A bump lower than the mesh deviation can be missed.
- Where two curved faces meet, the kernel's edge is approximate, so the bounds there are too.
- A run stops with `kernel_error` if a search does not settle, or a mesh point on a face lies over 0.01 mm outside.
- Time on the 4-core machine: 0.1 to 0.8 s for the test parts, up to 1.8 s for random lofts, 2.3 s for a panel with 1,800 holes.

### Rounds

After a `fillet` VES looks at up to 36 places on every round along an edge. At each, the curvature must fit the stated radius,
or a ball of that radius must touch both old faces. Beyond 5% of the radius the step stops with `wrong_round`.
The kernel carries a round on along every edge that joins smoothly, also past the chosen ones. All of them are checked.

- Why 5% and not less: the kernel only approximates some rounds. On a good round of 3 mm at a hole of radius 6 mm,
  tilted by 35 degrees, the curvature is up to 5% off. In the trials a radius that is 10% wrong was refused on a straight edge and at tilted holes.
  At a very obtuse edge it can pass, because the shape hardly changes there.
- **Some usable rounds are refused too.** In a survey of 2,661 rounds at holes tilted by 20 to 55 degrees, 197 were refused, although
  most were less than 5% out of place (0.05 to 0.13 mm). In another, 344 of 26,462 rounds on a box joined with a tilted block were
  refused. In a sample of 274 such rounds, half were less than 0.03 mm out of place and the worst 0.5 mm. Try another radius.
- On one more part a patch of 0.5 mm² at the end of a round had a radius of 0.17 instead of 1.5 mm. It had passed every
  other check and is refused now.
- **Slight edges are refused.** The kernel cannot round or chamfer an edge that bends by less than about 6 degrees and used to skip it without a word. The step now ends with
  `edge_selection` and gives the place, length and bend of the first one. Such an edge is a soft line, not a hole; leave it out of the selection if it may stay.
  Edges that bend by less than 0.5 degrees count as smooth, such as a seam or the border of an earlier round. They may be selected and stay as they are.
- **Corners are not refused.** Where rounds meet, the kernel fills the corner with a patch. Nearly sharp patches are
  common between inner and outer corners, so no limit separates good from crumpled ones. `report.json` lists
  `sharpest_corner_mm` for each fillet under `rounds`. If it is far below `radius_mm`, look at the corner.
- On an invented door, a fading crease that ran into the rounded rim gave a crumpled patch of 2 mm, up to 0.13 mm off. Do not
  round a crease together with the rim it runs into.
- Chamfers are not checked in this way.

### Unions, cuts and intersections

The kernel can return a valid solid of the wrong shape, for example from two equal rings. So after
each of these steps VES compares the result with the inputs, without using another Boolean:

- About 1,000 points spread through the bounds of the inputs, and pairs of points 0.0137 mm to either
  side of each face of the inputs and of the result, at least four pairs per face. The seed is fixed, so a run repeats exactly.
- Pairs of points at four places along each edge of the inputs, two of them close to its ends, each moved a little
  sideways because a face of another input often runs through an edge. Points that no
  other input can hold are left out.
- Each point is inside or outside by counting surface crossings along a ray. The ray starts 1 mm behind the
  point, because the kernel can miss a crossing at the very start. A difference counts only if a vote of 5 new rays repeats it.
  Beside an edge of large curved faces the kernel lets a face reach up to 0.05 mm too far, or misses one or both faces, and most rays
  can count wrong. So only clear rays vote: a whole line must cross the skin an even number of times, and no hit may lie outside its face.
  At 60 bad points clear rays never disagreed. Where the extension of a face runs through the point there are almost none; then the rays vote whose
  count is even once the hits outside their face are left out.
  The kernel's own solid classifier is no substitute: it cleared 318 of 319 wrong points on a known wrong ring cut. Points inside two result solids at once also count.
- **Second try:** on a wavy skin the kernel can miss where two faces cross, and then cuts nothing: seen at two wheel openings of an invented car. If the check refuses,
  the step runs once more and treats faces and edges closer than 0.01 mm as touching. That result has to pass the same check, and `report.json` lists the step under `retries`.
  Smaller tolerances, moving the tool by up to 5 mm and cutting one tool at a time did not help in that case.
  The same second try is made if the result of a `union`, `cut` or `intersect` passes that check but is refused with `self_intersection`: at the lip of a wheel arch the edge
  of the cut ended 0.000025 mm beside the corner, more than the accuracy the kernel states for it, and the checker took two faces that only meet for crossing ones.
  Before it, the target and the tools must each be free of crossings, because the join alone closed real ones of up to 0.02 mm at the edge of a cut. Hollows planted in an invented car body, reaching out
  through the skin by 0.0001 to 1 mm, were all refused, at the lip of the arch and beside it. On that body the second try took 140 of 373 seconds, and the look at the inputs another 24.
  It runs inside the time limit of the part, so a part that runs out of time stops with `timeout`.
  The join acts on the whole step, not only at the edge in question: a wall thinner than 0.01 mm vanishes, and two bodies less than 0.01 mm apart become one. The check does not see
  that; only `retries` tells.
  If the step stays refused, the error says where: `crossings`, on the `CadError` and in `failure.json`, holds up to four pairs, faces first, each with the boxes of the two (lowest and
  highest corner in mm). The message gives the room the first two boxes share; the crossing lies inside it, which can still be large for a large face. The search comes after the verdict
  and never changes it: a pair without a usable place is left out, and no new pair is begun after 10 seconds.
- A difference in the second try too refuses the step with `boolean_mismatch`. Change the shapes slightly or build the
  part another way; the check makes a hard case safe, it does not solve it.

**What it can miss:** a face that is out of place by less than about 0.014 mm, or an error that covers only a
small part of one large face. Planted holes and stray pieces have faces of their own, so they are found at any
size tried: 150 of 150 balls down to 0.007% of a part, 60 of 60 cubes of 2 to 80 mm in a 2,000 mm plate, and
180 of 180 stray pieces from 0.1 mm outside the inputs. A hole side moved by 0.005 mm passed 12 of 12 times;
moved by 0.02 mm it was found 12 of 12 times.

**Shallow contacts:** the kernel can ignore a tool that only just reaches into the target. The check then depends
on a sample point falling into the contact. The table simulates a tool that the kernel lost completely, on a
300 mm block, and shows how often 20 different seeds found it. Depth is a share of the block's size.

| Tool | 0.02% | 0.1% | 0.25% | 0.5% | 1% | 2% | 4% |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Corner of a turned block | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| Ridge of a turned bar | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| Round rod lying on the face | 90% | 100% | 100% | 100% | 100% | 100% | 100% |
| Ball a tenth as large as the block | 5% | 45% | 65% | 95% | 100% | 100% | 100% |
| Ball as large as the block | 0% | 15% | 45% | 65% | 100% | 100% | 100% |
| The same ball, block with 36 holes | 0% | 5% | 10% | 15% | 30% | 70% | 100% |

So a round contact can be missed below about 1% of the part's size, and below about 4% on a part with many faces,
because the points are shared among the faces. Let such parts overlap deeper, or measure them with the gap and
overlap check. It is not known how often the kernel really loses a corner or a ridge.

**Build time:** the check adds time to every such step. On a 4-core Linux machine a full rim run took
about 13 s instead of 6 s, and up to 15 s with four running at once. The default limit is 120 s.

**Face merging:** the kernel splits faces, and VES then merges them on a copy. The merged solid is kept
only if it is one valid solid with volume within 1e-8 relative and bounds within 1e-5 mm of the
unmerged one, and if several result solids still pass the argument check together. Otherwise
the split faces stay. That changes face and edge counts, so an edge rule for a later fillet or
chamfer may then select a different number and stop with `edge_selection`.

The parent process then checks both file digests again. Exact bounds carry no kernel padding.

Fixture volumes on Linux against values calculated without the kernel:

| Fixture | Kernel mm³ | Independent mm³ | Method |
| --- | --- | --- | --- |
| Box | 6,000 | 6,000 | Product of sides |
| Rim | 3,708,293.5798 | 3,708,293.5797 | Pappus barrel, cylinders and integrated spokes |
| Loft | 2,938,966.74 | 2,938,959.93 | Integrated quadratic blend of the three ellipses |

Repeat runs on the same Linux machine gave identical STEP and BREP digests. This is not promised on
other platforms or versions; compare geometry within tolerance instead.

## Gap and overlap between two parts

```python
from ves.assembly import Transform
from ves.cad.fit import measure_fit

report = measure_fit(folder_a, folder_b, placement_b=Transform(translation_mm=(0, 0, 120)))
```

Both folders are finished CAD outputs. A `part.brep` that does not match its `report.json` is refused. The files are not
changed, and nothing is stored. The work runs in its own process with the time and memory limits of a build. There is no
job or command for it yet.

| Field of `report.result` | Meaning |
| --- | --- |
| `state` | `apart`, `touching`, `overlapping`, `a_inside_b` or `b_inside_a`. Two equal parts in one place give `a_inside_b` |
| `gap_mm` | Least distance between the skins; 0 if they cross. For a part inside another, the room around it |
| `closest_mm` | A point on each skin at that distance |
| `overlap_mm3`, `overlap_bounds` | Shared volume and where it is |

**No pass or fail:** no fit tolerance is approved, so the report only measures. Skins closer than 0.0001 mm count as `touching`.

**Checks:** the kernel's distance search can miss the closest point of smooth faces. On 1 of 184 random pairs of lofts its gap was
1.1 mm too large. So VES also finds the closest places on two meshes and moves them to the exact faces. If the results still
differ by more than the meshes allow (0.2 mm or more, depending on size), the run stops with `kernel_error`. Overlaps pass the
same point check as recipe steps.

**Limits:** a missed gap error smaller than that allowance is possible. A gap says nothing about direction, or about how deep an
overlap goes. An invented 186-face car body and its frame took 12 s.
Large round shapes nested with an even gap are the slowest: balls of 800 mm radius with a 3 mm gap took 57 s.

### Do two parts touch all along a flange?

`touching` and `gap_mm` speak of the closest place only. A plate that touched a shell at one place stood 0.37 mm away
at another. `seam` measures chosen faces of part B against the skin of part A:

```python
from ves.cad.fit import Seam

faces = {
    "minimum_mm": (-700, 700, 340),
    "maximum_mm": (700, 840, 1010),
    "facing": (0, 1, 0),
    "expected_count": 2,
}
report = measure_fit(shell, sheet, seam=Seam(faces_b=faces, limit_mm=0.05))
```

Faces count if they lie wholly in the box, in B's own frame. `facing` keeps those whose outward normal at the middle is
within `within_degrees` (45) of it; use it for thin sheets. The round of an edge looks about 45 degrees
away from the skin beside it: **30 leaves the rounds out.** Another number of faces than `expected_count` stops with `face_selection`.

| Field of `report.result.seam` | Meaning |
| --- | --- |
| `smallest_mm`, `largest_mm`, `largest_at_mm` | Distances from at most 1,000 points, spread evenly over the chosen faces, and the place of the largest |
| `points`, `reach_mm` | Number of points. Any place on the faces lies within `reach_mm` of one |
| `within_limit` | `largest_mm` is at most `limit_mm`, and the parts do not overlap. Missing without a limit |
| `reason` | Why nothing was measured. `within_limit` is then missing, never true |

- The limit is the caller's. VES has no approved fit tolerance.
- `within_limit` speaks for the measured points. A narrower dent can be missed: the true largest distance is at most
  `largest_mm` plus `reach_mm`. On a 1,400 by 650 mm sheet `reach_mm` was 35 mm.
- If `reach_mm` would be more than a quarter of the largest chosen face, nothing is measured and `reason` says so.
- Distances are the shortest ones. A gap stated in an outline is the gap seen from the side, straight on. Where the skin
  leans, the shortest distance at the outer skin is a little larger: 4.00 mm stated gave up to 4.09 mm on a trial door.
- It measures from B to A only. A face of B that sticks out past A gives a large distance; swap the parts to see where A sticks out.
- It took 8 to 26 s on a simple shell.

### Is the gap of a door even and smooth all along?

`line` follows the outline of part B, such as a door, and measures the gap to part A every 2 mm (`step_mm`):

```python
from ves.cad.fit import SeamLine

line = SeamLine(
    faces_b=faces,
    depth_mm=4,
    gap_mm=3,
    gap_tolerance_mm=0.5,
    flush_tolerance_mm=0.5,
    corners=2,
    inward_bends=1,
)
report = measure_fit(body, door, line=line)
```

`faces_b` are the faces of the door's visible skin, chosen as for `seam`. `depth_mm` is how far below the skin the gap is
measured: more than the radius of the rounds, less than the depth of both walls; for a sheet of 1 mm, 0.5. `corners`
counts the sharp corners of the design, and `inward_bends` its rounded bends to the inside, such as at a wheel opening.

| Field of `report.result.line` | Meaning |
| --- | --- |
| `gap_smallest`, `gap_largest`, `gap_mean_mm` | Gap square to the wall of A, with the place of the worst |
| `flush_lowest`, `flush_highest` | How far A's skin stands out over B's, whose curve is carried on across the gap; negative if A is lower |
| `deepest_dent` | Deepest stretch shorter than 300 mm where the outline bends the wrong way, seen along B's wall: an edge on a flat wall is straight, however the skin leans |
| `sharpest_kink` | Largest change of direction below 10 degrees; from there on it counts as a corner. A kink is not counted as a dent as well |
| `corners`, `inward_bends` | Numbers found |
| `faults` | Everything outside the limits, with count, worst value, limit and place. Empty means nothing was found |

- Gap and flush are faults only against the limits given. A dent deeper than 0.05 mm, a kink over 0.5 degrees, an overlap, a
  place that could not be measured, and another number of corners or bends than stated are always faults.
- `in_round` means that a wall is still curved at `depth_mm`: make it larger. `no_wall` means that B has no wall there: make it
  smaller. `no_neighbour` means that A has no wall within 60 mm, as at the open side of a door over a sill.
- **A crease across the gap is no flaw.** The rounds start further out where the skin leans more, so the outline of the skin bends
  there though the wall is straight. This shift is worked out from the lean and the radius of the rounds, and taken off. A flaw in the
  edge alone, such as a shallow scoop, still counts in full. One radius is used for the whole line, the usual one: where a line has rounds of different sizes,
  a crease can still show as a small flaw. Choose the skin with `within_degrees=30`; a crease splits it into several faces.
  An invented door of 950 by 640 mm with a crease across it had a gap of 3.000 mm all round.
- A bend goes on over straight pieces of up to 100 mm, as traced lines have them. A dent reaches to where the line turns outwards again
  on both sides, if that is less than 300 mm; its depth counts from there, also with a flat bottom. If it is longer, only the part
  that bends inwards is measured.
- For rules of other modules `ves.cad.fit_kernel.read_line(first, second, rule)` gives everything at once, whatever the limits: each
  place along the outline with its gap, flush, slope across the seam or fault, and all kinks, dents and bends with place, length and turn.
  Each place also holds `up` and `out`, the ways square to the skin and over the gap, and `middle_mm`, halfway between the walls at `depth_mm`: from there one can look down into the seam.
  `outline` there says which share of the outline of the chosen faces that was. If the faces fall apart into pieces, only the longest
  outline is read; the others count as places with the fault `no_skin` and as unread round. If more than 1% of it closes no line, the measurement is
  refused with `face_selection`. Before, a scrap of 0.4 mm could stand for a door with a bump that tore its outline open, and show no fault.
- **A crease that crosses the gap at a slant** is followed when flush and slope are read next to it. Straight across, the reading would end
  beyond the crease: up to 5 mm out of flush on a perfect pair. With this, the invented door above is flush within 0.002 mm.
  This holds from 8 degrees between crease and gap on, tried with bends of 4 to 25 degrees and rounds up to 2 mm. Closer to the line of
  the gap, a crease can still give `no_skin` or `not_flush` on a perfect pair; so can 8 degrees with a bend of 25 and a round of 2 mm.
  Where two creases meet each other within the gap, those few places are `no_skin`: no straight way over the gap stays between them.
- **A crease along the gap, close behind either edge,** is no step. Only the strip of skin between the edge and the crease is compared. Before, a crease
  2 to 7 mm behind the edge read up to 4.4 mm out of flush and 39 degrees on a perfect pair. Tried on about 200 invented pairs with the crease
  0.5 to 14 mm behind the edge, bends of 3 to 30 degrees, sharp or rounded up to 25 mm, flat and curved skins, with and without real steps: flush within 0.1 mm.
  A crease up to 2 mm behind the edge is now `no_skin`, see below.
  The slope can be up to 2 degrees off beside a rounded crease. If a round of the edge takes the whole strip, the skin behind the crease counts.
  Where no even strip of B's skin is found, the place is `no_skin`.
  So is a place whose way over the gap ends far below the wall of A: where the gap widens beside a slanted crease, that is the frame or a floor.
  Where the skin of A sinks towards the gap by less than 40 degrees, its edge is looked for up to 10 mm deeper, and gap and flushness are measured there.
  A slope at its edge wider than 2 mm is compared as its skin.
  **Limit:** the skins are compared as far behind the edge as the gap and `depth_mm` reach. Where the gap opens wide below the skin, a curve of the skin
  can show as a step: up to 0.53 mm where the gap read 8 to 13 mm at 5 mm depth, beside an edge whose skins were within 0.03 mm.
- **A strip up to 2 mm wide that runs along an edge,** on either side, is never taken for the skin. Nothing tells whether it is a flaw or meant,
  so the place is `no_skin`: a flat strip with another slope behind it, or a slope below 40 degrees at the edge of A that falls by more than
  0.5 mm or deeper than `depth_mm`. A steeper or smaller one there counts as a chamfer. Where a crease only comes close to the edge the strip gets wider within
  20 mm, and the skins are compared as usual.
  **Not found:** such a strip wider than 2 mm counts as a crease along the gap, and one within 20 mm of its end as a face that ends there.
- **Walls with a draft** are read right if the draft is the same all round. With a draft on some walls only, a skin that leans 20 degrees can show a false dent of 0.06 mm with rounds of 2 mm and 0.12 mm with 5 mm. With one draft, only a lean of 35 degrees or more with rounds of 5 mm does, about 0.1 mm.
- **A flaw inside the round of an edge** is `uneven_round`, from 0.05 mm on: how far the round stands out or back against an even one, looked at
  every 2 mm or so on 6 ways from its middle. A scoop of 0.2 mm in a round of 2 mm reads 0.12 mm; one of 0.1 mm is not seen. Rounds of
  different sizes and an edge with a chamfer all along are no flaw. In a sharp edge a scoop is a dent or kink, and can be an `uneven_round` as well.
- **Where a round could not be read, the result says so.** `round_mm` is the usual radius (0 if the edge is sharp for the most part; its round stretches are read all the same) and `round_unread_mm` the length without a
  reading; no `uneven_round` means nothing there.
- **Where a crease crosses a round**, the round is compared with the shape its two sides give together. On 150 invented pairs without a
  flaw, bends up to 35 degrees and rounds of 0.5 to 5 mm, it was read in full on nearly all; the rest left 2 to 6 mm at a crossing unread
  (`crease`). A wide scoop of 40 mm radius or a flat, 0.4 mm deep, was found or left unread at every crossing tried, a narrow one of 6 mm radius from 0.2 mm on. A hollow
  crease and a short flaw more often leave the place unread than give a value. Shallower or shorter ones can be missed, as elsewhere on the edge.
- **Limits:** a wave on a tight curve that only weakens the bend, and never turns it round, is not a dent; if the other side has
  no such wave, the gap shows it. Only B's outline is checked for smoothness: swap the parts for the other side. A burr
  narrower than `step_mm` can be missed.
- At a rounded corner of 1 mm radius the gap reads up to 0.06 mm too large; from 5 mm on, less than 0.004 mm.
- Under a sharp corner a wall that leans inward by 60 degrees is missing for some mm, which gives `no_wall` there.
- **Bent skins:** `flush` carries on the curve of the door's skin. If the design bends the skin right at the gap, as on a shoulder
  line, parts that are flush give `not_flush`: -0.13 mm for a bend of 30 degrees with a radius of 300 mm, -0.40 at 100, -1.02 at 40.
- Tried on an invented door of 1,000 by 750 mm: a gap of 3 mm was found within 0.001 mm, a wave of 0.2 mm within 0.002 mm,
  and a door 0.3 mm too far out within 0.03 mm. It took about 50 s. With `step_mm=10` it takes 13 s, but then a burr up to 9 mm wide
  can be missed.

### Parts that are welded in reality

Let them meet in contact, with gap 0. Cut both with the same loft: the same sections with the same points, all of them, also
when one part covers only a short piece. Cut that part to size afterwards. A loft with fewer sections is another surface:
in a trial it overlapped the shell in one place and stood 0.69 mm away in another.
Moving the points of an outline sideways gives a smaller gap where the skin leans: 1 mm sideways gave 0.96 mm.

## Not covered

- STEP, BREP and GLB files do not carry the purpose, part ID or revision; STEP has the slug only. Keep
  `part.json` with them, because a preliminary file alone looks like any other. VES cannot detect a wrong
  purpose, so a generator that uses drawings must always set `preliminary_test` itself.
- A union tool lying wholly inside its target has no effect and gives no warning.
- `python -m ves.cad` does not stop two recipes using one part ID and revision. Only jobs do.
- Some valid Booleans on tangent or equal curved shapes are refused, most often as `boolean_mismatch`
  or `self_intersection`. In 175 random steps on two equal rings, 18 were refused and none was wrong.
- No import of outside STEP or BREP files. The worker reads back only what it wrote.
- No curvature continuity, offsets, shells, trimmed surfaces, open surfaces, drafts or threads.
- No mass, because no material density is assigned.
- The process boundary contains crashes and hangs. It is not a security sandbox, and it needs none for
  recipes because they carry no code or paths.
- `python -m ves.cad` does not add its files to the VES artifact store. Only jobs do.
