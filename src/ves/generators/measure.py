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

SLACK_MM = 0.001  # Of the second look for an overlap.
MESH_MM = 0.2  # Largest distance between the measuring mesh and the surface.
MIRROR_POINTS = 200
MEMORY_LIMIT_BYTES = 4 * 1024**3
LOOK_MM = 100.0  # Skin further than this from its place is missing.
WALL_REACH_MM = 200.0  # Rays through a wall run this far to both sides of the skin.
ENVIRONMENT = {
    "APPDATA", "HOME", "LANG", "LC_ALL", "LD_LIBRARY_PATH", "LOCALAPPDATA", "PATH", "SYSTEMROOT",
    "TEMP", "TMP", "TMPDIR", "USERPROFILE", "WINDIR",
}  # fmt: skip


def measure(request: dict, folder: Path, timeout_s: float) -> dict:
    """folder must exist. The request names BREP files, cylinders, points and pairs."""
    return run_worker("ves.generators.measure", "measure", request, folder, timeout_s)


def run_worker(module: str, name: str, request: dict, folder: Path, timeout_s: float) -> dict:
    """Runs a module on `{name}-request.json` and returns its `{name}-result.json`."""
    (folder / f"{name}-request.json").write_text(json.dumps(request, indent=1), "utf-8")
    log_path = folder / f"{name}.log"
    with log_path.open("wb") as log:
        worker = Worker(
            [sys.executable, "-I", "-m", module],
            cwd=folder,
            env={k: v for k, v in os.environ.items() if k.upper() in ENVIRONMENT},
            log=log,
            memory_bytes=MEMORY_LIMIT_BYTES,
        )
        with worker:
            try:
                code = worker.wait(timeout_s)
            except subprocess.TimeoutExpired:
                raise CadError("timeout", f"The {name} step took over {timeout_s:g} s") from None
    if code != 0:
        tail = log_path.read_text("utf-8", "replace").strip().splitlines()[-1:]
        why = tail[0] if tail else "no output"
        raise CadError("worker_crashed", f"The {name} step failed: {why}")
    result = json.loads((folder / f"{name}-result.json").read_text("utf-8"))
    if result.get("program") != _program():
        raise CadError(
            "wrong_program",
            "The working process ran another copy of this program. It starts without PYTHONPATH, "
            "so install this copy in the Python environment that you use",
        )
    return result


def work(name: str, run) -> int:
    """The other side of `run_worker`, inside the process."""
    request = json.loads(Path(f"{name}-request.json").read_text("utf-8"))
    result = run(request) | {"program": _program()}
    Path(f"{name}-result.json").write_text(json.dumps(result, indent=1), "utf-8")
    return 0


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


def _seen(shape, places: dict) -> dict:
    """The largest half width of a part at a height, or its highest place at a half width.

    Taken from the mesh over the whole length, so a bulge is found wherever it is.
    """
    import numpy
    from OCP.BRep import BRep_Tool
    from OCP.TopLoc import TopLoc_Location

    edges = []
    for face in shape.faces():
        where = TopLoc_Location()
        mesh = BRep_Tool.Triangulation_s(face.wrapped, where)  # Made by _mesh_points.
        move = where.Transformation()
        nodes = [mesh.Node(i).Transformed(move) for i in range(1, mesh.NbNodes() + 1)]
        nodes = numpy.array([(p.Y(), p.Z()) for p in nodes])
        corners = [mesh.Triangle(i).Get() for i in range(1, mesh.NbTriangles() + 1)]
        corners = numpy.array(corners) - 1
        for a, b in ((0, 1), (1, 2), (2, 0)):
            edges.append(numpy.hstack([nodes[corners[:, a]], nodes[corners[:, b]]]))
    edges = numpy.vstack(edges)
    result = {}
    for name, (up, at) in places.items():
        # Columns: y and z of both ends of an edge. `first` is the one that is held.
        first, other = (0, 1) if up else (1, 0)
        a, b = edges[:, first], edges[:, first + 2]
        crossing = edges[(numpy.minimum(a, b) <= at) & (numpy.maximum(a, b) >= at) & (a != b)]
        if not len(crossing):
            result[name] = None
            continue
        a, b = crossing[:, first], crossing[:, first + 2]
        c, d = crossing[:, other], crossing[:, other + 2]
        result[name] = float(numpy.max(c + (d - c) * (at - a) / (b - a)))
    return result


def _mirror_error(shape, points) -> float:
    """Largest distance from the part to the mirror image of its own mesh points.

    Measured at points spread over the part and at those whose mirror image has no mesh point near
    it, so that a small part on one side only is found.
    """
    import numpy
    from build123d import Vertex
    from scipy.spatial import KDTree

    found = numpy.unique(numpy.round(points, 4), axis=0)
    mirrored = found * [1, -1, 1]
    lonely = numpy.argsort(-KDTree(found).query(mirrored)[0])[:MIRROR_POINTS]
    spread = range(0, len(found), max(1, len(found) // MIRROR_POINTS))
    shell = shape.shell()
    return max(_gap(shell, Vertex(*mirrored[i].tolist())) for i in {*spread, *lonely.tolist()})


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
            # The inner side of the wall also counts as a hit, but the outer one comes first.
            found.append(max((h for h in hits if h <= LOOK_MM), default=None))
        result[name] = found
    return result


def _skin(shape, spots: dict) -> dict:
    """How far the body lies beyond each place in its outward direction, negative if short of it.

    With an axis, what counts is the outline of the whole body seen along that axis. None: no skin
    or outline within LOOK_MM.
    """
    from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector

    rays = IntCurvesFace_ShapeIntersector()
    rays.Load(shape.wrapped, 1e-6)
    result = {}
    for name, spot in spots.items():
        at, out, along = spot["at"], spot["out"], spot["along"]
        if not along:
            rays.Perform(gp_Lin(gp_Pnt(*at), gp_Dir(*out)), -LOOK_MM, LOOK_MM)
            result[name] = max(
                (rays.WParameter(i) for i in range(1, rays.NbPnt() + 1)), default=None
            )
            continue
        axis = gp_Dir(*(float(a == along) for a in "xyz"))

        def covered(far: float, at=at, out=out, axis=axis) -> bool:
            place = gp_Pnt(*(a + far * o for a, o in zip(at, out, strict=True)))
            rays.Perform(gp_Lin(place, axis), -1e5, 1e5)
            return rays.NbPnt() > 0

        far = next((k for k in range(int(LOOK_MM), -int(LOOK_MM) - 1, -5) if covered(k)), None)
        if far is not None:
            low, high = float(far), far + 5.0
            while high - low > 0.02:
                middle = (low + high) / 2
                low, high = (middle, high) if covered(middle) else (low, middle)
            far = low
        result[name] = far
    return result


def _walls(shape, rays: dict) -> dict:
    """Thickness of the first wall that a ray meets when it comes from outside."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
    from OCP.TopAbs import TopAbs_State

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
        if not hits:
            result[name] = None
            continue
        # With one hit the wall is thicker than the ray is long, unless both its sides were one hit.
        inner = hits[-2] if len(hits) > 1 else -WALL_REACH_MM
        middle = (inner + hits[-1]) / 2
        behind = gp_Pnt(*(a + middle * o for a, o in zip(at, outward, strict=True)))
        solid = BRepClass3d_SolidClassifier(shape.wrapped, behind, 1e-6)
        result[name] = hits[-1] - inner if solid.State() == TopAbs_State.TopAbs_IN else 0.0
    return result


def _gap(a, b) -> float:
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape

    found = BRepExtrema_DistShapeShape(a.wrapped, b.wrapped)
    if not found.IsDone():
        raise RuntimeError("The kernel found no distance")
    return found.Value()


def _shared_volume(a, b) -> float:
    """Volume in both of two parts that touch.

    The kernel at times finds nothing where they clearly overlap, and reports success. With a small
    tolerance it finds it, so nothing is believed only when both say so.
    """
    return _common(a, b, 0.0) or _common(a, b, SLACK_MM)


def _common(a, b, slack: float) -> float:
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.collections import List_TopoDS_Shape

    call = BRepAlgoAPI_Common()
    for shape, use in ((a, call.SetArguments), (b, call.SetTools)):
        shapes = List_TopoDS_Shape()
        shapes.Append(shape.wrapped)
        use(shapes)
    call.SetFuzzyValue(slack)
    call.SetNonDestructive(True)
    call.Build()
    if not call.IsDone():
        raise RuntimeError("The kernel could not intersect the parts")
    return _volume(call.Shape())


def _volume(shape) -> float:
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    properties = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, properties)
    return abs(properties.Mass())


def run(request: dict) -> dict:
    from build123d import Plane, Solid, Vertex, import_brep

    shapes, result = (
        {},
        {
            "points": {},
            "pairs": {},
            "parts": {},
            "heights": {},
            "walls": {},
            "skin": {},
            "seen": {},
        },
    )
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
    if request["skin"]:
        result["skin"] = _skin(shapes["body"], request["skin"])
    if request.get("seen"):
        result["seen"] = _seen(shapes["body"], request["seen"])
    for a, b in request["pairs"]:
        gap = _gap(shapes[a], shapes[b])
        # The distance does not depend on the kernel's intersections, which have failed before.
        volume = _shared_volume(shapes[a], shapes[b]) if gap < 1e-6 else 0.0
        result["pairs"][f"{a}/{b}"] = {"gap_mm": gap, "overlap_mm3": volume}
    return result


if __name__ == "__main__":
    raise SystemExit(work("measure", run))
