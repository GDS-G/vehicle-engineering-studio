"""Measures finished parts in their own process: sizes, symmetry, surface height and overlaps.

Sizes come from a fine mesh, so they do not depend on the bounds that the recipe worker reports.

This stands in for the solid fit checks planned for ves.cad and can be replaced by them.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ves.cad.report import CadError
from ves.process import Worker

SLACK_MM = 0.001  # Of the second look for an overlap.
MESH_MM = 0.2  # Largest distance between the measuring mesh and the surface.
MIRROR_POINTS = 200
MEMORY_LIMIT_BYTES = 4 * 1024**3
SHARE_LIMIT_BYTES = 2 * 1024**3  # A whole car takes about 0.5 GiB in each of four processes.
PROCESSES = 4  # at most, for the readings of one vehicle
SECONDS = {"line": 0.6, "wall": 0.13, "mirror": 3, "body": 6}  # for a place, a ray, a part, a pair
WALLS_AT_ONCE = 50
SHARED = ("seam_lines", "skins", "walls", "covers", "pairs")
NEAR_MM = 50.0  # Parts further apart than this need no exact distance.
Range = tuple[float, float]
SHEET_PLACES = 200  # On each face of a panel, for the thickness of its sheet.
SAME_WAY = 0.95  # Cosine between both sides of a sheet, a little less where it bends.
THIN_MM = 1.5  # A sheet of 1 mm has its other side nearer than this, straight behind it.
WIDE_MM = 100.0  # Between two places where a sheet is measured.
READ_MM = 6.0  # So far a place that is too thick is still measured.
NO_GAP = {  # Faults of `read_line` where nothing could be measured, in the words of rule S1.
    "no_wall": "the edge has no wall at this depth",
    "no_neighbour": "no other part lies beside the edge",
    "in_round": "the edge is still round at this depth",
    "no_skin": "there is no skin beside the edge",
}
SEAM_MM = 25.0  # Edges further from a panel line do not belong to its gap.
LOOK_MM = 100.0  # Skin further than this from its place is missing.
SKIN_OFF_MM = 15.0  # A door further from its planned place is not taken for the skin there.
WALL_REACH_MM = 200.0  # Rays through a wall run this far to both sides of the skin.
ENVIRONMENT = {
    "APPDATA", "HOME", "LANG", "LC_ALL", "LD_LIBRARY_PATH", "LOCALAPPDATA", "PATH", "SYSTEMROOT",
    "TEMP", "TMP", "TMPDIR", "USERPROFILE", "WINDIR",
}  # fmt: skip

# Otherwise a process reserves memory for each core of the computer, and with 12 cores that alone
# is more than a share may take: numpy about 80 MB, and glibc 64 MB for each thread that the CAD
# kernel starts. Nothing here counts with matrices large enough to gain from threads.
FOR_MANY_CORES = {
    "OPENBLAS_NUM_THREADS": "1",
    "OMP_NUM_THREADS": "1",
    "MKL_NUM_THREADS": "1",
    "MALLOC_ARENA_MAX": "2",
}


def measure(request: dict, folder: Path, timeout_s: float) -> dict:
    """folder must exist. The request names BREP files, cylinders, points and pairs.

    No reading depends on another one, so several processes share them. The result is the same.
    """
    shares = _shares(request, min(PROCESSES, _cores()))
    found = run_shares("ves.generators.measure", "measure", shares, folder, timeout_s)
    return _joined(request, found)


def run_shares(
    module: str,
    name: str,
    shares: list[dict],
    folder: Path,
    timeout_s: float,
    memory_bytes: int | None = None,
) -> list[dict]:
    """The answers of `run_worker` to several requests, in their order, some at the same time.

    With more shares than processes the next one starts as soon as one is free. timeout_s is for
    all of them together. After an error no other share starts, and the first error is raised.
    memory_bytes limits each process, however many run at the same time. Without it each of several
    gets less than a single one.
    """
    count = max(1, min(PROCESSES, _cores(), len(shares)))
    memory = memory_bytes or (MEMORY_LIMIT_BYTES if count == 1 else SHARE_LIMIT_BYTES)
    end, failed = time.monotonic() + timeout_s, []

    def one(number: int) -> dict | None:
        if failed:
            return None
        own, left = folder / f"{name}-{number + 1}", end - time.monotonic()
        try:
            if left <= 0:
                raise CadError("timeout", f"The {name} step took over {timeout_s:g} s")
            own.mkdir(exist_ok=True)
            return run_worker(module, name, shares[number], own, left, memory)
        except BaseException as error:
            failed.append(error)
            raise

    with ThreadPoolExecutor(count) as pool:
        waiting = [pool.submit(one, number) for number in range(len(shares))]
    if failed:
        raise failed[0]
    return [answer.result() for answer in waiting]


def _cores() -> int:
    """Windows has no list of the cores that this process may use."""
    own = getattr(os, "sched_getaffinity", None)
    return len(own(0)) if own else os.cpu_count() or 1


def _shares(request: dict, count: int) -> list[dict]:
    """The request in up to `count` parts that take about as long as each other.

    The weights are seconds on one core, roughly. Only the balance depends on them.
    """
    empty = {key: type(request[key])() for key in SHARED if key in request}
    lines, near = request.get("seam_lines", {}), request.get("seams", {}).values()
    pieces = [(SECONDS["mirror"], {"measured": [part]}) for part in request["parts"]]
    for part, facing in request.get("skins", {}).items():
        long = sum(seam["part"] == part for seam in near) * SECONDS["line"]
        own = {"seam_lines": {part: lines[part]}} if part in lines else {}
        pieces.append((1 + long if own else 1, {"skins": {part: facing}, **own}))
    walls, covers = list(request["walls"].items()), request.get("covers", {})
    for start in range(0, len(walls), WALLS_AT_ONCE):
        some = dict(walls[start : start + WALLS_AT_ONCE])
        own = {"walls": some, "covers": {n: p for n, p in covers.items() if n in some}}
        pieces.append((len(some) * SECONDS["wall"], own))
    for pair in request["pairs"]:
        solid = sum(name in request["parts"] for name in pair) == 2
        pieces.append((SECONDS["body"] if solid and "body" in pair else 1, {"pairs": [pair]}))

    shares = [[0.0, {**request, **empty, "measured": []}] for _ in range(count)]
    for key in ("points", "lines", "skin", "seen", "seams"):  # Quick ones, all in the first share.
        for other in shares[1:]:
            if key in request:
                other[1][key] = {}
    for weight, piece in sorted(pieces, key=lambda p: -p[0]):
        least = min(shares, key=lambda share: share[0])
        least[0] += weight
        for key, more in piece.items():
            old = least[1].get(key, type(more)())
            least[1][key] = [*old, *more] if isinstance(more, list) else {**old, **more}
    return [share for weight, share in shares if weight or share is shares[0][1]]


def _joined(request: dict, found: list[dict]) -> dict:
    """The results of all shares, in the order of the request."""
    result = {}
    for one in found:
        for key, value in one.items():
            result[key] = result.get(key, {}) | value if isinstance(value, dict) else value
    order = {
        "pairs": [f"{a}/{b}" for a, b in request["pairs"]],
        "depths": request["walls"],
        **{key: request.get(key, {}) for key in ("parts", "walls", "skins", "seam_lines")},
    }
    for key, names in order.items():
        if lost := [n for n in names if n not in result.get(key, {})]:
            raise CadError("worker_crashed", f"The measure step gave no {key} for {lost[0]}")
        result[key] = {n: result[key][n] for n in names}
    return result


def run_worker(
    module: str,
    name: str,
    request: dict,
    folder: Path,
    timeout_s: float,
    memory_bytes: int = MEMORY_LIMIT_BYTES,
) -> dict:
    """Runs a module on `{name}-request.json` and returns its `{name}-result.json`."""
    (folder / f"{name}-request.json").write_text(json.dumps(request, indent=1), "utf-8")
    log_path = folder / f"{name}.log"
    with log_path.open("wb") as log:
        worker = Worker(
            [sys.executable, "-I", "-m", module],
            cwd=folder,
            env={k: v for k, v in os.environ.items() if k.upper() in ENVIRONMENT} | FOR_MANY_CORES,
            log=log,
            memory_bytes=memory_bytes,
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


def _skin_faces(solid, facing: list[float]) -> dict:
    """Faces of the outer skin of a sheet, and the angle that tells them from all its other faces.

    `ves.cad.fit.FaceSelector` takes faces by how far they look away from `facing`. The angle lies
    midway between the last face of the skin and the first other one. Where they overlap, `leaning`
    counts the faces of the skin that no angle can take alone.
    """
    from build123d import Vector

    way = Vector(*facing)
    turned = [(face.normal_at().get_angle(way), face) for face in solid.faces()]
    # Close to a corner of the sheet, its cut edge lies nearer than its inner side.
    rays = _shooter([face for angle, face in turned if angle >= 90])
    skin, rest, thick, unread = [], [], [], 0
    for angle, face in turned:
        if angle < 90:
            found = _through(face, rays)
            if found and found[0][0] is not None and found[0][0] <= THIN_MM:
                skin.append(angle)
                thick += [(v, at) for v, at in found if v is not None]
                unread += sum(v is None and not _at_the_edge(face, at) for v, at in found)
            else:
                rest.append(angle)
    first = min(rest, default=90.0)
    taken = [a for a in skin if a < first]
    between = (max(taken, default=0.0) + first) / 2
    return {
        "faces": len(taken),
        "leaning": len(skin) - len(taken),
        "within_degrees": round(between, 3) or 45.0,
        "sheet": thick
        and {
            "least": _reading(min(thick)),
            "largest": _reading(max(thick)),
            "places": len(thick) + unread,
            "places_measured": len(thick),
        },
    }


def _small(span: list) -> list[list]:
    """A triangle in halves until no side is longer than `WIDE_MM`. A flat face has only two."""
    sides = [(span[i] - span[i - 1]).length for i in range(3)]
    i = max(range(3), key=sides.__getitem__)
    if sides[i] <= WIDE_MM:
        return [span]
    middle, tip = (span[i] + span[i - 1]) * 0.5, span[i - 2]
    return [*_small([span[i - 1], middle, tip]), *_small([middle, span[i], tip])]


def _at_the_edge(face, at: tuple) -> bool:
    """So close to it that a straight look through the sheet can miss the other side."""
    from build123d import Vertex

    return any(edge.distance_to(Vertex(*at)) < THIN_MM for edge in face.edges())


def _reading(found: tuple[float, tuple]) -> dict:
    return {"value": found[0], "at": list(found[1])}


def _through(face, rays) -> list[tuple[float | None, tuple]]:
    """Thickness of the sheet at places of a face, the middle of its largest triangle first.

    None where the other side of the sheet is not right behind it, as behind each of its edges.
    """
    from build123d import Vector
    from OCP.BRep import BRep_Tool
    from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCP.gp import gp_Pnt

    corners, triangles = face.tessellate(0.5, 0.3)
    spans = [s for t in triangles for s in _small([corners[i] for i in t])]
    spans.sort(key=lambda s: -(s[1] - s[0]).cross(s[2] - s[0]).length)
    if not spans:  # The kernel could not mesh it. Then it is no skin that anybody can look at.
        return []
    surface, found = BRep_Tool.Surface_s(face.wrapped), []
    for a, b, c in [spans[0], *spans[1 :: max(1, len(spans) // SHEET_PLACES)]]:
        # A flat triangle lies beside a curved face, so its middle is moved onto the face.
        beside = (a + b + c) * (1 / 3)
        foot = GeomAPI_ProjectPointOnSurf(gp_Pnt(*beside), surface).NearestPoint()
        at = Vector(foot.X(), foot.Y(), foot.Z())
        out = face.normal_at(at)
        behind = rays(tuple(at), tuple(out * -1))
        good = behind is not None and abs(behind[1].dot(out)) > SAME_WAY
        found.append((behind[0] if good else None, tuple(at)))
        if len(found) == 1 and not good:
            break
    return found


def _shooter(faces: list):
    """Gives the way to the first of these faces behind a place, and which way that face lies."""
    from build123d import Compound, Face
    from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector

    finder = IntCurvesFace_ShapeIntersector()
    finder.Load(Compound(faces).wrapped, 1e-6)

    def shoot(start, way):
        finder.Perform(gp_Lin(gp_Pnt(*start), gp_Dir(*way)), 0.05, READ_MM)
        hits = range(1, finder.NbPnt() + 1)
        if not hits:
            return None
        i = min(hits, key=finder.WParameter)
        at = finder.Pnt(i)
        return finder.WParameter(i), Face(finder.Face(i)).normal_at((at.X(), at.Y(), at.Z()))

    return shoot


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


def _walls(shape, rays: dict) -> tuple[dict, dict]:
    """Thickness of the first wall that a ray meets from outside, and how far in it begins."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
    from OCP.TopAbs import TopAbs_State

    finder = IntCurvesFace_ShapeIntersector()
    finder.Load(shape.wrapped, 1e-6)
    solid = BRepClass3d_SolidClassifier(shape.wrapped)  # Its start takes longer than an answer.
    result, depths = {}, {}
    for name, (at, outward) in rays.items():
        finder.Perform(gp_Lin(gp_Pnt(*at), gp_Dir(*outward)), -WALL_REACH_MM, WALL_REACH_MM)
        hits = []
        for place in sorted(finder.WParameter(i) for i in range(1, finder.NbPnt() + 1)):
            # A ray through an edge meets both faces beside it.
            if not hits or place - hits[-1] > 0.01:
                hits.append(place)
        depths[name] = -hits[-1] if hits else None
        if not hits:
            result[name] = None
            continue
        # With one hit the wall is thicker than the ray is long, unless both its sides were one hit.
        inner = hits[-2] if len(hits) > 1 else -WALL_REACH_MM
        middle = (inner + hits[-1]) / 2
        behind = gp_Pnt(*(a + middle * o for a, o in zip(at, outward, strict=True)))
        solid.Perform(behind, 1e-6)
        result[name] = hits[-1] - inner if solid.State() == TopAbs_State.TopAbs_IN else 0.0
    return result, depths


def _gap(a, b) -> float:
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape

    found = BRepExtrema_DistShapeShape(a.wrapped, b.wrapped)
    if not found.IsDone():
        raise RuntimeError("The kernel found no distance")
    return found.Value()


class _Part:
    """A part with the boxes of its faces, so that only what lies close by is measured."""

    def __init__(self, shape):
        self.shape, self.box = shape, _box(shape)
        self.faces = [(_box(face), face) for face in shape.faces()]

    def close_to(self, box: list[Range]):
        from build123d import Compound

        found = [face for own, face in self.faces if _boxes_apart(own, box) < NEAR_MM]
        return Compound(found) if found else None


def _box(shape) -> list[Range]:
    """A box that surely holds the shape. The kernel's tight one can be too small round a free
    surface, and then a part that is close by looks far away. This one holds the poles.
    """
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    found = Bnd_Box()
    BRepBndLib.Add_s(shape.wrapped, found, False)
    low, high = found.CornerMin(), found.CornerMax()
    return [(low.X(), high.X()), (low.Y(), high.Y()), (low.Z(), high.Z())]


def _boxes_apart(one: list[Range], two: list[Range]) -> float:
    return math.hypot(*(max(a[0] - b[1], b[0] - a[1], 0.0) for a, b in zip(one, two, strict=True)))


def _parts_gap(a: _Part, b: _Part) -> float:
    """Distance between two parts. From NEAR_MM on it is only known to be at least the result."""
    apart = _boxes_apart(a.box, b.box)
    if apart >= NEAR_MM:
        return apart
    one, two = a.close_to(b.box), b.close_to(a.box)
    gap = NEAR_MM if one is None or two is None else min(_gap(one, two), NEAR_MM)
    # Surfaces say nothing about a part that lies wholly inside the other.
    inside = any(
        p.shape.is_inside(q.shape.vertices()[0].center(), 1e-6) for p, q in ((a, b), (b, a))
    )
    return 0.0 if inside else gap


def _overlap(a, b, limit: float) -> dict:
    """What two parts that touch share. Next to none is believed only after a second look.

    The kernel can miss even parts that lie deep in each other. The build rules look with lines,
    without its intersections, and say when they cannot tell.
    """
    from ves.buildrules.lines import second_look

    volume = _shared_volume(a, b)
    if volume > limit:
        return {"overlap_mm3": volume}
    look = second_look(a, b, limit)
    seen = math.fsum(piece[0] for piece in look.pieces)
    found = {"overlap_mm3": max(volume, seen), "doubt": look.doubt}
    if seen > limit:
        found["at"] = list(max(look.pieces, key=lambda piece: piece[0])[1])
    return found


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


def _seam(edges: dict, seam: dict) -> dict:
    """Distance between the two edges that are nearest to a place on their shared line.

    The place may lie a little off the skin; only the edges count. `step_mm` is how much the
    neighbour stands out.
    """
    from build123d import Vertex

    place = Vertex(*seam["at"])

    def nearest(part: str):
        """Only edges close by are measured, because a whole body takes a second each time."""
        found = None
        for low, high, edge in edges[part]:
            if all(
                a - SEAM_MM <= v <= b + SEAM_MM for a, v, b in zip(low, place, high, strict=True)
            ):
                away, at, _ = edge.distance_to_with_closest_points(place)
                if found is None or away < found[0]:
                    found = away, tuple(at)
        return found

    here = nearest(seam["part"])
    near = {n: v for n in seam["others"] if (v := nearest(n)) is not None}
    if here is None or not near:
        return {"to": None, "gap_mm": None, "step_mm": None}
    other = min(near, key=lambda n: near[n][0])
    between = [b - a for a, b in zip(here[1], near[other][1], strict=True)]
    step = sum(a * b for a, b in zip(between, seam["out"], strict=True))
    return {"to": other, "gap_mm": math.hypot(*between), "step_mm": step}


def _whole_edge(shapes: dict, part: str, line: dict, skin: dict) -> dict:
    """The gap all along the edge of a panel, read by the function that rule S1 uses."""
    from ves.cad.fit import FaceSelector, SeamLine
    from ves.cad.worker import load_kernel

    load_kernel()
    from ves.cad.fit_kernel import read_line

    if skin["leaning"]:
        # The selector takes faces by where they look, and edges of the sheet look there too.
        return {"reason": f"{skin['leaning']} faces of the skin lean too far to be told apart"}
    low, high = _box_corners(shapes[part])
    rule = SeamLine(
        faces_b=FaceSelector(
            minimum_mm=[v - 1 for v in low],
            maximum_mm=[v + 1 for v in high],
            facing=line["facing"],
            within_degrees=skin["within_degrees"],
            expected_count=max(skin["faces"], 1),
        ),
        depth_mm=line["depth_mm"],
        corners=line["corners"],
        inward_bends=line["inward_bends"],
    )
    try:
        found = read_line([shapes[n] for n in line["others"]], [shapes[part]], rule)
        found, places = found["line"], found["places"]
    except CadError as error:
        return {"reason": f"The edge could not be measured: {error.message}"}
    lost = [f for f in found["faults"] if f["kind"] in NO_GAP]
    each = [[*p["at_mm"], p["gap_mm"]] for p in places if p["gap_mm"] is not None]
    return {
        **({"each": each} if line.get("each") else {}),
        "least": found["gap_smallest"],
        "largest": found["gap_largest"],
        "places": found["points"],
        "places_measured": found["points"] - sum(f["count"] for f in lost),
        "lost": [{k: f[k] for k in ("kind", "count", "at_mm")} for f in lost],
    }


def _from_covers(shapes: dict, request: dict, depths: dict) -> None:
    """Depths under a closed door count from the door's own skin, which can lie some millimetres
    off the planned one. Where the door has a window or a gap, they stay as they are.
    """
    covers = request.get("covers", {})
    for part in sorted(set(covers.values())):
        rays = {n: request["walls"][n] for n, p in covers.items() if p == part}
        for name, off in _walls(shapes[part], rays)[1].items():
            if off is not None and abs(off) <= SKIN_OFF_MM and depths[name] is not None:
                depths[name] -= off


def _box_corners(shape) -> tuple[list[float], list[float]]:
    box = _box(shape)
    return [low for low, _ in box], [high for _, high in box]


def _boxed_edges(solid) -> list[tuple]:
    return [(*map(tuple, _box_corners(edge)), edge) for edge in solid.edges()]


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
            "depths": {},
            "skin": {},
            "seen": {},
            "seams": {},
        },
    )
    for name, file in request["parts"].items():
        solids = import_brep(Path(file)).solids()
        if len(solids) != 1:
            raise RuntimeError(f"{name} has {len(solids)} solids; expected 1")
        shapes[name] = solids[0]
        points = _mesh_points(solids[0])
        if name not in request.get("measured", request["parts"]):
            continue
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
        result["walls"], result["depths"] = _walls(shapes["body"], request["walls"])
        _from_covers(shapes, request, result["depths"])
    if request["skin"]:
        for part in dict.fromkeys(spot["part"] for spot in request["skin"].values()):
            own = {n: s for n, s in request["skin"].items() if s["part"] == part}
            result["skin"] |= _skin(shapes[part], own)
    result["skins"] = {n: _skin_faces(shapes[n], w) for n, w in request.get("skins", {}).items()}
    seams = request.get("seams", {})
    named = {n for seam in seams.values() for n in (seam["part"], *seam["others"])}
    edges = {n: _boxed_edges(shapes[n]) for n in named}
    for name, seam in seams.items():
        result["seams"][name] = _seam(edges, seam)
    result["seam_lines"] = {
        part: _whole_edge(shapes, part, line, result["skins"][part])
        for part, line in request.get("seam_lines", {}).items()
    }
    if request.get("seen"):
        result["seen"] = _seen(shapes["body"], request["seen"])
    whole = {n: _Part(shapes[n]) for n in {n for pair in request["pairs"] for n in pair}}
    for a, b in request["pairs"]:
        gap = _parts_gap(whole[a], whole[b])
        # The distance does not depend on the kernel's intersections, which have failed before.
        found = {"gap_mm": gap, "overlap_mm3": 0.0}
        if gap < 1e-6:
            found |= _overlap(shapes[a], shapes[b], request["overlap_limit_mm3"])
        result["pairs"][f"{a}/{b}"] = found
    return result


if __name__ == "__main__":
    raise SystemExit(work("measure", run))
