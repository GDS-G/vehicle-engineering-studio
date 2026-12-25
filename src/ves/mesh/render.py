"""Orthographic views of an assembly at a stated scale, rendered by headless Blender.

A view maps a point P in the VES frame, in millimetres, to the image with

    column = origin_px[0] + dot(P, right) / mm_per_pixel
    row    = origin_px[1] + dot(P, down) / mm_per_pixel

counted from the top left corner of the image, so the centre of the first pixel is (0.5, 0.5).
The depth image adds dot(P, toward_viewer) = offset_mm + value * mm_per_step where value is not 0.
"""

from __future__ import annotations

import hashlib
import json
import math
import struct
import zlib
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from uuid import UUID

from ves.assembly import Assembly, world_transforms
from ves.mesh.bridge import MEMORY_MB, WORKER, _write_failure, _write_report, run_worker
from ves.mesh.job import MeshJob, Tolerance
from ves.mesh.tessellate import PartShape, build_job
from ves.mesh.toolchain import BLENDER_VERSION

SCHEMA = "ves.view.v1"
# Image right and image down in the VES frame: X forward, Y left, Z up. The front of the vehicle
# is on the left in left, top and underside, and on the right in right.
VIEWS = {
    "left": ((-1, 0, 0), (0, 0, -1)),
    "right": ((1, 0, 0), (0, 0, -1)),
    "front": ((0, 1, 0), (0, 0, -1)),
    "rear": ((0, -1, 0), (0, 0, -1)),
    "top": ((-1, 0, 0), (0, 1, 0)),
    "underside": ((-1, 0, 0), (0, -1, 0)),
}
DEFAULT_VIEWS = ("left", "front", "rear", "top", "underside")
IMAGES = ("shaded", "mask", "edges", "depth")
DEFAULT_LIGHT = (0.0, 0.6, 1.0)
# Grey values in the edge image, highest first where kinds share a pixel.
EDGE_VALUES = {"outline": 255, "boundary": 170, "crease": 85}
MARGIN_PX = 8
MAX_PIXELS = 16_000_000
MAX_SIDE_PX = 16_384
MAX_INSTANCES = 32_767
MAPPING_LIMIT_PX = 0.05
PROBE_MARGIN_PX = 0.05


def _visible_meshes(assembly: Assembly, job: MeshJob) -> list[tuple[str, object, object]]:
    """Slug, world position of every vertex and triangles of each instance that is drawn."""
    import numpy as np

    world = world_transforms(assembly)
    parts = {
        (p.part_id, p.revision): (
            np.array(p.positions_mm).reshape(-1, 3),
            np.array(p.triangles).reshape(-1, 3),
        )
        for p in job.parts
    }
    placed = []
    for item in assembly.instances:
        if item.visible:
            pose = world[item.instance_id]
            x, y, z, w = pose.rotation_xyzw
            points, triangles = parts[item.part_id, item.part_revision]
            axis = np.array((x, y, z))
            turn = 2 * np.cross(axis, points)
            moved = points + w * turn + np.cross(axis, turn)
            placed.append((item.slug, moved + np.array(pose.translation_mm), triangles))
    if not placed:
        raise ValueError("The assembly has no visible instance to render")
    return placed


def _depth_coding(low: float, high: float) -> tuple[float, float]:
    """Offset and step in mm so that every depth is one of the values 1 to 65535.

    The step is 0.01 mm, or the next of 0.02, 0.05, 0.1 and so on that covers the whole mesh.
    """
    power = -2
    while True:
        for digit in (1, 2, 5):
            step = float(f"{digit}e{power}")
            if (high - low) / step <= 65_000:
                return round((math.floor(low / step) - 10) * step, 6), step
        power += 1


def _frame(name: str, points, scale: float, light: Sequence[float]) -> tuple[dict, list[float]]:
    """The smallest frame around the mesh whose pixel corners include the vehicle origin.

    Also returns the extent of the mesh in pixels: left, top, right, bottom.
    """
    import numpy as np

    right, down = (np.array(axis, float) for axis in VIEWS[name])
    back = np.cross(right, -down)
    across, along, depth = points @ right / scale, points @ down / scale, points @ back
    # Rounding first keeps arithmetic noise from moving the frame by one pixel.
    low = [math.floor(round(float(v.min()), 6)) - MARGIN_PX for v in (across, along)]
    high = [math.ceil(round(float(v.max()), 6)) + MARGIN_PX for v in (across, along)]
    width, height = high[0] - low[0], high[1] - low[1]
    if width * height > MAX_PIXELS or max(width, height) > MAX_SIDE_PX:
        raise ValueError(
            f"The {name} view would be {width} x {height} pixels. Use more mm_per_pixel"
        )
    offset, step = _depth_coding(float(depth.min()), float(depth.max()))
    toward = light[0] * right - light[1] * down + light[2] * back
    view = {
        "view": name,
        "width_px": width,
        "height_px": height,
        "origin_px": [-low[0], -low[1]],
        "right": list(VIEWS[name][0]),
        "down": list(VIEWS[name][1]),
        "depth": {
            "toward_viewer": [int(v) for v in back],
            "offset_mm": offset,
            "mm_per_step": step,
        },
        "light": [float(v) for v in toward / np.linalg.norm(toward)],
        "depth_mm": [float(depth.max()), float(depth.min())],
    }
    extent = [across.min() - low[0], along.min() - low[1]]
    extent += [across.max() - low[0], along.max() - low[1]]
    return view, [float(v) for v in extent]


def _read_depth(path: Path, view: dict):
    """The values of a depth image written by the worker: 16-bit grey, one unfiltered IDAT."""
    import numpy as np

    data, at, packed = path.read_bytes(), 8, b""
    while at < len(data):
        size, kind = struct.unpack(">I4s", data[at : at + 8])
        packed += data[at + 8 : at + 8 + size] if kind == b"IDAT" else b""
        at += size + 12
    rows = np.frombuffer(zlib.decompress(packed), np.uint8).reshape(view["height_px"], -1)
    return rows[:, 1:].copy().view(">u2").astype(np.int64)


def _missing(meshes, view: dict, scale: float, depth) -> list[str]:
    """Instances with a triangle that should be seen where the image shows nothing as close.

    Each triangle that surely covers the centre of the pixel under its middle is tried. The depth
    image must hold a surface there, either this one or one closer to the viewer. This is worked
    out from the mesh job, without Blender.
    """
    import numpy as np

    right, down = np.array(view["right"], float), np.array(view["down"], float)
    toward, coding = np.array(view["depth"]["toward_viewer"], float), view["depth"]
    found = []
    for slug, points, triangles in meshes:
        flat = np.stack([points @ right, points @ down], axis=1) / scale + view["origin_px"]
        height, corners = (points @ toward)[triangles], flat[triangles]
        pixel = np.floor(corners.mean(axis=1)).astype(int)
        centre = pixel + 0.5
        a, u, v = corners[:, 0], corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]
        area = u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]
        safe = np.where(np.abs(area) < 1e-9, 1e-9, area)
        w = centre - a
        s = (w[:, 0] * v[:, 1] - w[:, 1] * v[:, 0]) / safe
        t = (u[:, 0] * w[:, 1] - u[:, 1] * w[:, 0]) / safe
        # Distance in pixels from the centre to each side of the triangle.
        sides = [np.linalg.norm(e, axis=1) for e in (v, u, v - u)]
        inside = np.abs(area) > 1e-6
        for share, side in zip((s, t, 1 - s - t), sides, strict=True):
            inside &= share * np.abs(area) > PROBE_MARGIN_PX * side
        rise = height[:, 1:] - height[:, :1]
        expected = height[:, 0] + s * rise[:, 0] + t * rise[:, 1]
        # How much the depth changes over one pixel.
        slope = np.hypot(
            rise[:, 0] * v[:, 1] - rise[:, 1] * u[:, 1], rise[:, 1] * u[:, 0] - rise[:, 0] * v[:, 0]
        ) / np.abs(safe)
        value = depth[pixel[inside, 1], pixel[inside, 0]]
        seen = coding["offset_mm"] + value * coding["mm_per_step"]
        allowed = 2 * coding["mm_per_step"] + PROBE_MARGIN_PX * slope[inside]
        if ((value == 0) | (seen < expected[inside] - allowed)).any():
            found.append(slug)
    return found


def _check(measured: dict, extent: list[float]) -> list[str]:
    if not measured["pixels"]:
        return ["empty"]
    rules = []
    if not measured["mapping_error_px"] <= MAPPING_LIMIT_PX:
        rules.append("scale")
    left, top, right, bottom = measured["bounds_px"]
    # A pixel is set when its centre is covered, so the mask cannot pass the mesh by half a pixel.
    over = max(extent[0] - left, extent[1] - top, right - extent[2], bottom - extent[3])
    if over > 0.5 + MAPPING_LIMIT_PX:
        rules.append("outside-mesh")
    if not 1 <= measured["depth_steps"][0] <= measured["depth_steps"][1] <= 65_535:
        rules.append("depth")
    return rules


def render_views(
    assembly: Assembly,
    shapes: Mapping[tuple[UUID, int], PartShape],
    output: Path,
    *,
    mm_per_pixel: float = 1.0,
    views: Sequence[str] = DEFAULT_VIEWS,
    crease_deg: float = 20.0,
    step_mm: float | None = None,
    light: Sequence[float] = DEFAULT_LIGHT,
    tolerance: Tolerance | None = None,
    timeout: float = 300,
    cancelled: Callable[[], bool] | None = None,
    memory_mb: int = MEMORY_MB,
    worker: Path = WORKER,
) -> dict:
    """Render a shaded, mask, edge and depth image of each view into a new folder.

    light points from the vehicle to the light, as (image right, image up, towards the viewer).

    Edges are outlines, instance boundaries, steps of at least step_mm (one pixel by default) and
    creases sharper than crease_deg. EDGE_VALUES tells them apart. The folder always receives
    report.json. <view>.json, which states the scale and origin, is written only after every view
    has passed.
    """
    import numpy as np

    if not (math.isfinite(mm_per_pixel) and mm_per_pixel > 0):
        raise ValueError("mm_per_pixel must be a positive number")
    if not 0 < crease_deg < 180:
        raise ValueError("crease_deg must be between 0 and 180")
    step_mm = mm_per_pixel if step_mm is None else step_mm
    if not (math.isfinite(step_mm) and step_mm > 0):
        raise ValueError("step_mm must be a positive number")
    if len(light) != 3 or not all(map(math.isfinite, light)) or not math.hypot(*light) > 1e-6:
        raise ValueError("light must be three numbers that give a direction")
    if not views or len(set(views)) != len(views) or not set(views) <= set(VIEWS):
        raise ValueError(f"views must be different names from {', '.join(VIEWS)}")
    if len(assembly.instances) > MAX_INSTANCES:
        raise ValueError(f"At most {MAX_INSTANCES} instances can be told apart")
    job = build_job(assembly, shapes, tolerance)
    meshes = _visible_meshes(assembly, job)
    points = np.concatenate([placed for _, placed, _ in meshes])
    frames, extents = {}, {}
    for name in views:
        frames[name], extents[name] = _frame(name, points, mm_per_pixel, light)
    settings = {
        "schema_version": "ves.view-settings.v1",
        "units": "mm",
        "mm_per_pixel": mm_per_pixel,
        "crease_deg": crease_deg,
        "step_mm": step_mm,
        "edge_values": EDGE_VALUES,
        "views": list(frames.values()),
    }
    output = output.resolve()
    digest = run_worker(
        job,
        output,
        "measured.json",
        {"views": json.dumps(settings, indent=2, allow_nan=False) + "\n"},
        timeout=timeout,
        worker=worker,
        cancelled=cancelled,
        memory_mb=memory_mb,
    )
    try:
        measured = json.loads((output / "measured.json").read_text("utf-8"))
        report = {"status": "pass", "findings": [], "blender": BLENDER_VERSION}
        report |= {"job_sha256": digest, "mm_per_pixel": mm_per_pixel, "views": {}}
        documents = {}
        for name, frame in frames.items():
            rules = _check(measured[name], extents[name])
            report["findings"] += [{"view": name, "rule": rule} for rule in rules]
            if not {"empty", "depth"} & set(rules):  # Otherwise the depth image says nothing.
                depth = _read_depth(output / f"{name}.depth.png", frame)
                if missing := _missing(meshes, frame, mm_per_pixel, depth):
                    report["findings"].append(
                        {"view": name, "rule": "missing", "instances": missing}
                    )
            report["views"][name] = measured[name] | {"mesh_bounds_px": extents[name]}
            images = {}
            for kind in IMAGES:
                file = f"{name}.{kind}.png"
                data = (output / file).read_bytes()
                images[kind] = {"file": file, "sha256": hashlib.sha256(data).hexdigest()}
            documents[name] = {
                "schema_version": SCHEMA,
                **{k: v for k, v in frame.items() if k != "depth_mm"},
                "mm_per_pixel": mm_per_pixel,
                "crease_deg": crease_deg,
                "step_mm": step_mm,
                "edge_values": EDGE_VALUES,
                "images": images,
                "job_sha256": digest,
            }
        if report["findings"]:
            report["status"] = "fail"
        else:
            for name, document in documents.items():
                text = json.dumps(document, indent=2, allow_nan=False) + "\n"
                (output / f"{name}.json").write_text(text, encoding="utf-8")
        return _write_report(output, report)
    except Exception as error:
        _write_failure(output, digest, "check", error)
        raise
