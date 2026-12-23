"""Measures finished parts in their own process: sizes, symmetry, surface height and overlaps.

Sizes come from a fine mesh, so they do not depend on the bounds that the recipe worker reports.

This stands in for the solid fit checks planned for ves.cad and can be replaced by them.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from ves.cad.report import CadError
from ves.process import Worker

MESH_MM = 0.2  # Largest distance between the measuring mesh and the surface.
MIRROR_POINTS = 200
MEMORY_LIMIT_BYTES = 4 * 1024**3
WALL_REACH_MM = 200.0  # Rays through a wall run this far to both sides of the skin.
ENVIRONMENT = {
    "APPDATA", "HOME", "LANG", "LC_ALL", "LD_LIBRARY_PATH", "LOCALAPPDATA", "PATH", "SYSTEMROOT",
    "TEMP", "TMP", "TMPDIR", "USERPROFILE", "WINDIR",
}  # fmt: skip


def measure(request: dict, folder: Path, timeout_s: float) -> dict:
    """folder must exist. The request names BREP files, cylinders, points and pairs."""
    (folder / "measure-request.json").write_text(json.dumps(request, indent=1), "utf-8")
    log_path = folder / "measure.log"
    with log_path.open("wb") as log:
        worker = Worker(
            [sys.executable, "-I", "-m", "ves.generators.measure"],
            cwd=folder,
            env={k: v for k, v in os.environ.items() if k.upper() in ENVIRONMENT},
            log=log,
            memory_bytes=MEMORY_LIMIT_BYTES,
        )
        with worker:
            try:
                code = worker.wait(timeout_s)
            except subprocess.TimeoutExpired:
                raise CadError("timeout", f"Measuring took over {timeout_s:g} seconds") from None
    if code != 0:
        tail = log_path.read_text("utf-8", "replace").strip().splitlines()[-1:]
        raise CadError("worker_crashed", f"Measuring failed: {tail[0] if tail else 'no output'}")
    result = json.loads((folder / "measure-result.json").read_text("utf-8"))
    if result.get("program") != _program():
        raise CadError(
            "wrong_program",
            "The measuring process ran another copy of this program. It starts without PYTHONPATH, "
            "so install this copy in the Python environment that you use",
        )
    return result


def _program() -> str:
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def _mesh_points(shape) -> list[tuple[float, float, float]]:
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopLoc import TopLoc_Location

    # build123d's own mesh call uses a relative tolerance, so call the kernel directly.
    BRepMesh_IncrementalMesh(shape.wrapped, MESH_MM, False, 0.2, True)
    points = []
    for face in shape.faces():
        where = TopLoc_Location()
        mesh = BRep_Tool.Triangulation_s(face.wrapped, where)
        if mesh is None:
            raise RuntimeError("A face could not be meshed")
        move = where.Transformation()
        for i in range(1, mesh.NbNodes() + 1):
            p = mesh.Node(i).Transformed(move)
            points.append((p.X(), p.Y(), p.Z()))
    return points


def _mirror_error(shape, points) -> float:
    """Largest distance from the part to the mirror image of points spread over it."""
    from build123d import Vertex

    shell = shape.shell()
    chosen = points[:: max(1, len(points) // MIRROR_POINTS)]
    return max(_gap(shell, Vertex(x, -y, z)) for x, y, z in chosen)


def _heights(shape, lines: dict) -> dict:
    """How far the outer surface lies beyond each given point along its direction."""
    from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector

    rays = IntCurvesFace_ShapeIntersector()
    rays.Load(shape.wrapped, 1e-6)
    result = {}
    for name, samples in lines.items():
        found = []
        for at, direction in samples:
            rays.Perform(gp_Lin(gp_Pnt(*at), gp_Dir(*direction)), -200, 200)
            hits = [rays.WParameter(i) for i in range(1, rays.NbPnt() + 1)]
            # The inner side of the wall also counts as a hit, but it lies further away.
            found.append(min(hits, key=abs) if hits else None)
        result[name] = found
    return result


def _walls(shape, rays: dict) -> dict:
    """Thickness of the first wall that a ray meets when it comes from outside."""
    from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector

    finder = IntCurvesFace_ShapeIntersector()
    finder.Load(shape.wrapped, 1e-6)
    result = {}
    for name, (at, outward) in rays.items():
        finder.Perform(gp_Lin(gp_Pnt(*at), gp_Dir(*outward)), -WALL_REACH_MM, WALL_REACH_MM)
        hits = []
        for place in sorted(finder.WParameter(i) for i in range(1, finder.NbPnt() + 1)):
            # A ray through an edge meets both faces beside it.
            if not hits or place - hits[-1] > 0.01:
                hits.append(place)
        # With one hit the wall is thicker than the ray is long; without any there is no wall.
        inner = hits[-2] if len(hits) > 1 else -WALL_REACH_MM
        result[name] = hits[-1] - inner if hits else None
    return result


def _gap(a, b) -> float:
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape

    found = BRepExtrema_DistShapeShape(a.wrapped, b.wrapped)
    if not found.IsDone():
        raise RuntimeError("The kernel found no distance")
    return found.Value()


def _shared_volume(a, b) -> float:
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    common = BRepAlgoAPI_Common(a.wrapped, b.wrapped)
    if not common.IsDone():
        raise RuntimeError("The kernel could not intersect the parts")
    properties = GProp_GProps()
    BRepGProp.VolumeProperties_s(common.Shape(), properties)
    return abs(properties.Mass())


def run(request: dict) -> dict:
    from build123d import Plane, Solid, Vertex, import_brep

    shapes, result = {}, {"points": {}, "pairs": {}, "parts": {}, "heights": {}, "walls": {}}
    for name, file in request["parts"].items():
        solids = import_brep(Path(file)).solids()
        if len(solids) != 1:
            raise RuntimeError(f"{name} has {len(solids)} solids; expected 1")
        shapes[name] = solids[0]
        points = _mesh_points(solids[0])
        result["parts"][name] = {
            "minimum_mm": [min(p[i] for p in points) for i in range(3)],
            "maximum_mm": [max(p[i] for p in points) for i in range(3)],
            "mirror_mm": _mirror_error(solids[0], points),
        }
    for name, c in request["cylinders"].items():
        x, y, z = c["centre"]
        plane = Plane((x, y - c["width"] / 2, z), z_dir=(0, 1, 0))
        shapes[name] = Solid.make_cylinder(c["radius"], c["width"], plane)
    for name, point in request["points"].items():
        shell = shapes[point["part"]].shell()
        result["points"][name] = _gap(shell, Vertex(*point["at"]))
    if request["lines"]:
        result["heights"] = _heights(shapes["body"], request["lines"])
    if request["walls"]:
        result["walls"] = _walls(shapes["body"], request["walls"])
    for a, b in request["pairs"]:
        gap = _gap(shapes[a], shapes[b])
        # The distance does not depend on the kernel's intersections, which have failed before.
        volume = _shared_volume(shapes[a], shapes[b]) if gap < 1e-6 else 0.0
        result["pairs"][f"{a}/{b}"] = {"gap_mm": gap, "overlap_mm3": volume}
    return result


def main() -> int:
    folder = Path.cwd()
    request = json.loads((folder / "measure-request.json").read_text("utf-8"))
    (folder / "measure-result.json").write_text(
        json.dumps(run(request) | {"program": _program()}, indent=1), "utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
