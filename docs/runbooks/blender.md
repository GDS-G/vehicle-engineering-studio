# Blender bridge: CAD parts to GLB and orthographic views

Covers Work M01-02, M03-03 and, for the views, M05-01-b. The bridge turns a VES assembly and its CAD
shapes into one GLB in which every part instance is still a separate node with its own ID, pivot and materials.

## Install the pinned tools

```
uv sync --locked --extra cad
uv run python -m ves.mesh install --dest Build/toolchain
```

This downloads Blender 4.5.9 LTS and glTF Validator 2.0.0-dev.3.10, checks their SHA-256 before
unpacking, and prints two settings. Set both in your environment (`export` on Linux, `$env:` in
PowerShell):

- `VES_BLENDER_PATH`: the Blender executable. Any version other than 4.5.9 is refused.
- `VES_GLTF_VALIDATOR_PATH`: optional. Without it the report says `not_run`.

The pins are in `src/ves/mesh/toolchain.py`. Blender's hashes come from its published list. Khronos
publishes none, so those were computed from the release files on 2026-12-23. The binaries stay in
ignored `Build/`. On a minimal Linux host Blender also needs these system packages: `libegl1
libgl1 libice6 libsm6 libxfixes3 libxi6 libxkbcommon0 libxrender1 libxxf86vm1`.

## Run and test

```
uv run python -m ves.mesh smoke --output Build/<new-folder>
uv run pytest tests/mesh --basetemp=Build/test-tmp
```

The smoke test exports a synthetic assembly of four instances, nested three deep and turned about
different axes. It exits with 1 if any check fails. The output folder must not exist yet. It receives:

| File | Content |
| --- | --- |
| `job.json` | The only file the Blender worker reads |
| `assembly.glb` | The export, carrying the SHA-256 of `job.json`. Present only after a pass |
| `assembly.unverified.glb` | The export under its temporary name, kept if a check fails |
| `report.json` | Status, measured differences, findings, CAD sources, validator result and hashes |
| `blender.log` | Blender output, kept after a timeout or cancellation too |
| `blender.crash.txt` | Only after a native Blender crash |

A run that fails after the folder is created still writes `report.json`, with `"status": "fail"` and
either findings or an `error`. Use a new folder for each attempt; an existing one is never reused.

`test_mesh_package.py` builds the wheel and installs it in a new environment with the locked
dependencies, so it needs `uv` and either a filled cache or network access. The bridge tests also build
the rim and loft from `fixtures/cad/` with the CAD worker and export them from their BREP files.

Tests that need Blender skip when `VES_BLENDER_PATH` is unset. Set `VES_REQUIRE_BLENDER=1` to make
that a failure, as CI does.

## Use from code

`ves.mesh.bridge.export_assembly(assembly, shapes, output)` takes an `Assembly` and a `PartShape`
for each part revision, keyed by `(part_id, revision)`. A part with several material slots also needs
`face_slots`, one slot name per face in `shape.faces()` order.

Load CAD worker output with `ves.mesh.tessellate.load_brep(part, path)`. It refuses a file whose
digest is not the BREP artifact that the part declares. `cad_sources` in the report then lists that
digest as verified. Any other shape is listed with `"verified": false`: the export can still pass, but
nothing proves that the right shape was supplied.

`timeout` and `cancelled` (a function polled every 0.1 s) stop Blender and every program it started.
`memory_mb`, 8192 by default, caps it on Windows and Linux through `ves.process`. macOS has no limit.

`BridgeError.code`, also in a failed `report.json`, is `timeout`, `cancelled`, `blender_failed` (a crash
or bad exit code), `version_unconfirmed`, `worker_missing` or `validator_failed`.

## Orthographic views

`ves.mesh.render.render_views(assembly, shapes, output, mm_per_pixel=1.0)` renders an assembly from
fixed directions so that the images can be laid over a drawing. It takes the same assembly and shapes as
the export, and the same `timeout`, `cancelled` and `memory_mb`. It needs no graphics card.

`views` selects from `left`, `right`, `front`, `rear`, `top` and `underside`. All but `right` are
rendered by default. The front of the vehicle is on the left of the image in `left`, `top` and
`underside`, and on the right in `right`. Each view gives five files:

| File | Content |
| --- | --- |
| `<view>.shaded.png` | RGB image to look at. Glass and metal are drawn as solid, plain colours |
| `<view>.mask.png` | 255 where the vehicle covers the pixel centre, otherwise 0 |
| `<view>.edges.png` | 255 outline, 170 boundary or step, 85 crease, otherwise 0. Lines are about one pixel wide |
| `<view>.depth.png` | 16-bit grey: distance towards the viewer, and 0 where there is no vehicle |
| `<view>.json` | Scale, origin and axes for the images. Present only after every view has passed |

A point P in the VES frame, in millimetres, is at this place, counted from the top left corner of the
image. The centre of the first pixel is (0.5, 0.5).

```
column = origin_px[0] + dot(P, right) / mm_per_pixel
row    = origin_px[1] + dot(P, down) / mm_per_pixel
```

Where the depth image has a value above 0, the third coordinate of the surface point is:

```
dot(P, toward_viewer) = offset_mm + value * mm_per_step
```

A greater value is closer to the viewer. A step is 0.01 mm for a mesh up to 650 mm deep, and at most
0.1 mm up to 6.5 m. The depth is read on the mesh, within 0.005 pixel of the pixel centre. On a
surface seen almost edge-on, that small shift changes the depth noticeably.

`light=(right, up, toward)` sets the direction from the vehicle to the light, relative to the image, for all
views. The default `(0, 0.6, 1)` is in front and above. The shaded image has one light at a great distance,
an even base light and no cast shadows or reflections: linear brightness is
`colour * (0.25 + 0.75 * max(0, dot(normal, light)))`, stored as sRGB.

`<view>.json` has the format `ves.view.v1`. Any change to the meaning of a field needs a new version.

| Field | Meaning |
| --- | --- |
| `schema_version` | `ves.view.v1` |
| `view` | One of the six view names |
| `width_px`, `height_px` | Size of all images |
| `origin_px` | Column and row of the vehicle origin, whole numbers. It can lie outside the image |
| `right`, `down` | Directions of image right and image down, as unit vectors in the VES frame |
| `mm_per_pixel` | Scale, the same in both directions |
| `crease_deg`, `step_mm` | Limits used for the edge image |
| `depth` | `toward_viewer`, a unit vector in the VES frame, `offset_mm` and `mm_per_step` |
| `light` | Direction to the light in the shaded image, as a unit vector in the VES frame |
| `edge_values` | Grey value of `outline`, `boundary` and `crease` in the edge image |
| `images` | File name and SHA-256 of `shaded`, `mask`, `edges` and `depth` |
| `job_sha256` | SHA-256 of the `job.json` that was rendered |

The scale is an input and is never fitted. The frame is the rendered mesh plus at least 8 pixels, moved
so that the vehicle origin lies on a pixel corner. The same input gives the same frame, and images at
the same scale line up by `origin_px`. **The image size is not the size of the vehicle.**

The edge image shows outlines against the background, boundaries between part instances, steps and
creases. Steps have the same value as boundaries. Where kinds share a pixel, the highest value wins.

- A crease is a place where the surface normal turns by more than `crease_deg` between two neighbouring
  pixels. It is 20 degrees by default and is an input. A smaller angle shows softer creases. A curve
  with a radius of only a few pixels can also count as one. So can single pixels at the outline of a
  large round shape, where the surface turns away from the viewer.
- A step is a jump of at least `step_mm`, one pixel by default.
- Normals come from the CAD surfaces, so the facets of the mesh are not drawn.

`report.json` compares the surface point under every covered pixel with the stated scale and origin.
More than 0.05 pixels of difference fails as `scale`. The other findings are `outside-mesh`,
`empty`, `depth`, for a depth outside the range that the image can hold, and `missing`. That one names each
part instance with a triangle that should be seen where the image shows nothing as close. Parts with
no triangle over a pixel centre are not covered. A failed run keeps its images but has no `<view>.json`.

A view is limited to 16 million pixels and 16,384 pixels a side. Hidden instances are not drawn.

## How it works

1. `tessellate.py` meshes each part revision once, in its own part frame. Defaults are 0.5 mm chordal
   and 0.2 rad angular. Normals come from the CAD surfaces.
2. `job.py` defines the job. It stays in millimetres, X forward, Y left, Z up, with parent-local
   transforms.
3. `workers/blender_export.py` runs in a separate Blender process with a time limit, an empty user
   profile and no VES tokens. It runs no code from the project. The wheel carries the same file as
   `ves/mesh/blender_export.py`, and the bridge uses that copy when it is installed.
4. The worker converts millimetres to metres. Blender's exporter converts Z-up to Y-up. Each happens
   once: a VES point `(x, y, z)` mm appears at `(x, z, -y) / 1000`.
5. `check.py` reads the GLB with the Python standard library and compares it with the source.

Vehicle forward stays +X in the GLB. glTF's own convention is +Z, so engine adapters must turn it.
Identity is in node, mesh, material and scene `extras`, with keys that start with `ves_`. Do not rely
on node names: Blender cuts them at 63 bytes.

## Tolerances

| Check | Allowed |
| --- | --- |
| Local and world position, vertices, world bounds | 0.01 mm |
| Local and world orientation | 0.00001 rad |
| Scale | 0.00001 |
| Vertex normals | 0.002 rad |
| Normal length | 0.0001 |
| Material values | 0.00001 |
| Mesh bounds against exact CAD bounds | chordal tolerance + 0.01 mm |

IDs, parents, slots, triangle order and winding must match exactly. A NaN or infinite value makes the
file unreadable. Content the worker does not write, such as animation, skins, morph targets, textures,
unknown extensions or unused meshes, is a finding.

## Platforms

- Linux x64: tested in the development container (Python 3.12, build123d 0.14.0).
- Linux x64 (`ubuntu-26.04`) and Windows x64 (`windows-2025-vs2026`): tested on GitHub runners by
  `.github/workflows/blender.yml` on 2026-12-23 at 5c9e9d7, with the same measurements on both:
  https://github.com/GDS-G/vehicle-engineering-studio/actions/runs/51226620527
- macOS and arm64: not tested and not pinned.

## Limits

- Views show the tessellated mesh, so they carry its chordal tolerance. An outline is right to about half
  a pixel plus that tolerance. Details thinner than a pixel can vanish.
- Where two instances share the same visible surface, the edge image can show speckles.
- Measured once on 4 cores with synthetic parts, five views each: 1.1 million triangles took 46 s and
  about 2.1 GB, and views of up to 15.7 million pixels took 54 s. A full vehicle is not measured.
- Only the rest pose is exported. Joints, sockets and collision shapes are not in the GLB. An instance
  pivot is its own origin, so a joint with an offset origin needs the later manifest (M08-02).
- The kernel treats chordal tolerance as a target. Tests measure it on a cylinder, and exports check
  bounds only. A one-off trial with the VES-0006 rim and loft sampled 250 triangle centres per part:
  at most 0.41 mm off at 0.5 mm requested, and 0.0075 mm at 0.01 mm.
- Neighbouring parts are meshed separately, so a shared seam may not have matching vertices.
- No UVs, textures, LODs or decimation (M08).
- Materials are exported double-sided.
- The job holds all geometry as JSON text. In the same trial
  325,656 triangles took 17.5 MB and about 30 s in all on Linux. A full vehicle is not measured.
- On Linux the memory limit is the address space of each process. On Windows it covers Blender and its
  child processes together.
- The synthetic assembly is not a vehicle, and a pass does not approve one.
