# Assembly quality: likely mistakes in a whole assembly

`ves.mesh.quality.check_assembly(assembly, shapes, output)` looks at every visible part instance in its
place and writes `report.json` into a new folder. Everything it finds is a concern for a person to look at.
**A concern never rejects a design**, and a report without concerns does not approve one.

It needs Blender and the CAD extra, as in [blender.md](blender.md), and takes the same assembly and shapes.

## Concerns

| Rule | Meaning |
| --- | --- |
| `floating` | More than `floating_mm` (4 mm) from every other part. A group that hangs together only by itself is one concern. Gives the nearest part and its distance |
| `overlap` | Two parts share at least 10 mm³ of material, the limit of build rule S5. Gives the volume |
| `inside-part` | A part lies wholly in the material of another |
| `not-measured` | Two parts meet, but the CAD kernel failed to measure their overlap |
| `not-visible` | No line of sight leads from the part to the outside |
| `coincident-faces` | Faces of two parts lie within `coincident_mm` (0.05 mm) of each other and look the same way, over at least 1 mm². They flicker on screen |
| `zero-area` | A part's mesh has triangles without area |

Every concern names its part instances and has a `place`: a box in the vehicle frame, in millimetres. For
`overlap`, `inside-part`, `not-measured`, `coincident-faces` and `zero-area` it is the box around the faulty spot, and for the
others the box around the parts. When a faulty mesh is used by several instances, all are named and the
place is that of the first.

Each concern also says under `adds` what build rules S5 (no overlap) and S6 (valid solids) do not. S5 already
measures overlaps of part files that lie in their place. This check measures them where an assembly puts
each instance, such as one wheel used four times.

Parts that only touch are not a concern. With several separate groups, the one with the most surface is
taken as the vehicle, and the others float.

## Overlaps need the CAD output

A mesh cannot tell contact from a small overlap. The scan therefore only picks pairs that cross, lie inside
each other, or are closer than twice the chordal tolerance (1 mm by default). `ves.cad.fit` measures those on
the CAD solids. Give it the CAD worker's output folders:

```
check_assembly(assembly, shapes, output, parts={(part_id, revision): folder}, fit_workers=3)
```

`unmeasured_pairs` lists every pair that was picked but not measured, with a reason: `no_cad_output`,
`timeout`, or the error code of `ves.cad.fit`. **Such a pair may overlap.** The other pairs are still measured. An
error of the kernel is also an open concern, `not-measured`.

`fit_workers` is the number of pairs measured at a time: 1 by default, at most 8. Each needs its own process with
the CAD kernel. For two simple blocks a pair took about 2 s, or 0.9 s with three at a time on four cores.

## Known concerns

A part can be hidden on purpose, or float because its mount is not modelled yet. Accept it for one rule:

```
Accepted(rule="floating", part_id=tyre, reason="Wheel hubs are not modelled", source="generator-report",
         gap_mm=39.8, waits_for=("wheel-hub",))
Accepted(rule="not-visible", part_id=gear, reason="Sits inside the gearbox", source="person")

check_assembly(..., accepted=[...])
```

**Accepted does not mean passed.** Such concerns stay in the report, in `accepted_concerns` with their entry.

- Only `floating` and `not-visible` can be accepted, each for one part ID. In a group of floating parts every
  part needs an entry.
- `gap_mm` is the distance to the nearest part when it was accepted. If it changes by more than 1 mm, the
  concern is open again. The same happens when a part whose slug or family is in `waits_for` is in the
  assembly, also as a hidden instance. `reopened` says why.
- An entry comes from a person or from the generator's report. **An AI client must not accept.** This function
  cannot tell who calls it, so a service that takes requests has to refuse the list from such a client.

## Report

| Field | Meaning |
| --- | --- |
| `status` | `done`, or `fail` when the check itself could not finish |
| `open_concerns`, `open_count` | Concerns for a person to look at, and their number |
| `accepted_concerns`, `accepted_count` | Known concerns with their entries, and their number |
| `unmeasured_pairs`, `measured_pairs` | Pairs without an overlap result, and the number with one |
| `checked_instances`, `skipped_instances` | Visible instances checked, and hidden instances left out |
| `limits` | The limits used |

`scan.json` holds the raw result of the mesh scan, including the area of ordinary contact between parts.

`timeout` (600 s) covers the scan and the measurements. When it ends during the scan the check fails. When it
ends during the measurements, the remaining pairs are listed as unmeasured.

## Limits

- `not-visible` tries 150 points on each part and 64 directions. A part seen only through a narrow gap can
  be reported wrongly. Hidden instances block no view, and glass counts as solid.
- Gaps are measured between meshes and are off by up to about twice the chordal tolerance.
- Two curved faces count as coincident only where their triangles are parallel within about 1 degree.
- Parts are not checked against themselves.
- A scan of 309 invented parts took 3.6 s. An invented sedan of 12 parts, with four doors, hood, trunk lid and
  four plain cylinders as tyres, took 7 s; no pair of it had to be measured. The one pair of a second sedan
  that touches took about 40 s to measure. A real vehicle is not measured.
- On those sedans, 3 mm gaps and a bar that rests on the body gave no concern. Frame and tyres were listed
  as floating, because mounts and hubs are not modelled.
