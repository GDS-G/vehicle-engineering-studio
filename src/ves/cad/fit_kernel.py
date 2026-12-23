"""Kernel side of the fit measurement. Loaded only in its worker process.

The kernel's distance search can miss the closest point of a smooth face, so its gap can be too
large. The gap is therefore searched again on meshes, moved to the exact faces, and compared.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from build123d import Compound, Shape, Solid, import_brep
from OCP.BRep import BRep_Tool
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy, BRepBuilderAPI_MakeVertex
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.gp import gp_Pnt
from OCP.TopLoc import TopLoc_Location
from scipy.spatial import cKDTree

from ves.cad import kernel
from ves.cad.fit import TOUCH_MM
from ves.cad.report import CadError

STARTS = 12
ROWS, PAIRS = 500, 20_000  # triangles compared at once, to bound the memory
FULL_PAIRS = 1_000_000  # after this many, only pairs that could disprove the kernel's gap count
INSIDE_RELATIVE = 1e-6


class _MeshFace:
    def __init__(self, face):
        place = TopLoc_Location()
        mesh = BRep_Tool.Triangulation_s(face.wrapped, place)
        if mesh is None:
            raise CadError("kernel_error", "The kernel could not mesh a face to check the gap")
        move = place.Transformation()
        nodes = np.array(
            [kernel._xyz(mesh.Node(i + 1).Transformed(move)) for i in range(mesh.NbNodes())]
        )
        corners = np.array([mesh.Triangle(i + 1).Get() for i in range(mesh.NbTriangles())]) - 1
        self.face, self.low, self.high = face, nodes.min(0), nodes.max(0)
        self.triangles = nodes[corners]
        self.centers = (self.triangles.min(1) + self.triangles.max(1)) / 2
        offsets = self.triangles - self.centers[:, None]
        self.radii = np.sqrt((offsets**2).sum(2).max(1))
        self.tree = cKDTree(self.centers)

    def near(self, other: _MeshFace, limit: float) -> np.ndarray:
        reach = limit + self.radii + other.radii.max()
        # Without the bound this search is very slow for a round face around another.
        distance = other.tree.query(self.centers, distance_upper_bound=reach.max() * 1.001)[0]
        return distance <= reach


def _mesh(shape) -> tuple[list[_MeshFace], float]:
    copy = Shape.cast(BRepBuilderAPI_Copy(shape.wrapped).Shape())
    size = copy.bounding_box().diagonal
    deviation = min(max(0.05, size * 1e-5), size * 1e-3)
    BRepMesh_IncrementalMesh(copy.wrapped, deviation, False, 0.3, True)
    return [_MeshFace(face) for face in copy.faces()], deviation


def _dot(a, b):
    return (a * b).sum(1)


def _inside(point, triangles, normal):
    """Whether points in the planes of the triangles lie within them."""
    result = _dot(normal, normal) > 1e-290
    for i in range(3):
        start, end = triangles[:, i], triangles[:, (i + 1) % 3]
        result &= _dot(np.cross(end - start, point - start), normal) >= 0
    return result


def _normals(triangles):
    a, b, c = (triangles[:, i] for i in range(3))
    return np.cross(b - a, c - a)


def _segments(p, q, a, b):
    """Distance and closest points of the segments p-q and a-b, row by row."""
    d1, d2, r = q - p, b - a, p - a
    cross, f, c = _dot(d1, d2), _dot(d2, r), _dot(d1, r)
    l1, l2 = np.maximum(_dot(d1, d1), 1e-300), np.maximum(_dot(d2, d2), 1e-300)
    spread = l1 * l2 - cross**2
    crossing = spread > 1e-12 * l1 * l2
    s = np.where(crossing, (cross * f - c * l2) / np.where(crossing, spread, 1), 0).clip(0, 1)
    t = (cross * s + f) / l2
    s = np.where(t < 0, -c / l1, np.where(t > 1, (cross - c) / l1, s)).clip(0, 1)
    x, y = p + d1 * s[:, None], a + d2 * t.clip(0, 1)[:, None]
    return np.sqrt(_dot(x - y, x - y)), x, y


def _triangle_gaps(first, second):
    """Distance and closest points of triangle pairs, row by row. Crossing pairs give 0."""
    best = np.full(len(first), np.inf)
    x, y = np.zeros((len(first), 3)), np.zeros((len(first), 3))

    def take(distance, on_first, on_second):
        better = distance < best
        best[better] = distance[better]
        x[better], y[better] = on_first[better], on_second[better]

    for own, other, swapped in ((first, second, False), (second, first, True)):
        normal = _normals(other)
        length = np.maximum(_dot(normal, normal), 1e-300)
        for i in range(3):
            start, end = own[:, i], own[:, (i + 1) % 3]
            height = _dot(start - other[:, 0], normal)
            foot = start - normal * (height / length)[:, None]
            distance = np.where(
                _inside(foot, other, normal), np.abs(height) / np.sqrt(length), np.inf
            )
            take(distance, *((foot, start) if swapped else (start, foot)))
            beyond = _dot(end - other[:, 0], normal)
            through = height * beyond < 0
            part = np.where(through, height / np.where(through, height - beyond, 1), 0)
            hit = start + (end - start) * part[:, None]
            take(np.where(through & _inside(hit, other, normal), 0, np.inf), hit, hit)
    for i in range(3):
        for j in range(3):
            ends = first[:, i], first[:, (i + 1) % 3], second[:, j], second[:, (j + 1) % 3]
            take(*_segments(*ends))
    return best, x, y


def _plane_gaps(first, second):
    """A distance that the pair cannot be closer than, from the plane of each triangle."""
    result = np.zeros(len(first))
    for own, other in ((first, second), (second, first)):
        normal = _normals(own)
        length = np.sqrt(np.maximum(_dot(normal, normal), 1e-300))
        heights = np.einsum("nij,nj->ni", other - own[:, :1], normal) / length[:, None]
        result = np.maximum(result, np.maximum(heights.min(1), -heights.max(1)))
    return result


def _mesh_gap(first: list[_MeshFace], second: list[_MeshFace], limit: float, slack: float):
    """Least distance of the meshes, and every close pair within slack of it, nearest first."""
    boxes = [np.array([getattr(m, k) for m in s]) for s in (first, second) for k in ("low", "high")]
    apart = np.maximum(boxes[0][:, None] - boxes[3][None], boxes[2][None] - boxes[1][:, None])
    apart = np.sqrt((np.maximum(apart, 0) ** 2).sum(2))
    best, found, compared = limit, [], 0
    for index in np.argsort(apart, axis=None):
        i, j = np.unravel_index(index, apart.shape)
        if apart[i, j] > best + slack:
            break
        a, b = first[i], second[j]
        rows, columns = (
            np.nonzero(a.near(b, best + slack))[0],
            np.nonzero(b.near(a, best + slack))[0],
        )
        rows = rows[np.argsort(a.radii[rows])]  # like sizes together keep the search radius small
        for start in range(0, len(rows), ROWS):
            some = rows[start : start + ROWS]
            if not len(columns):
                break
            reach = best + slack + a.radii[some].max() + b.radii[columns].max()
            pairs = cKDTree(a.centers[some]).sparse_distance_matrix(
                cKDTree(b.centers[columns]), reach, output_type="ndarray"
            )
            u, v = some[pairs["i"]], columns[pairs["j"]]
            least = pairs["v"] - a.radii[u] - b.radii[v]
            kept = np.nonzero(least <= best + slack)[0]
            if compared > FULL_PAIRS:
                kept = kept[_plane_gaps(a.triangles[u[kept]], b.triangles[v[kept]]) < limit - slack]
            kept = kept[np.argsort(least[kept])]
            u, v, least = u[kept], v[kept], least[kept]
            compared += len(u)
            for k in range(0, len(u), PAIRS):
                if least[k] > best + slack:
                    break
                pairs = a.triangles[u[k : k + PAIRS]], b.triangles[v[k : k + PAIRS]]
                distance, x, y = _triangle_gaps(*pairs)
                best = min(best, float(distance.min()))
                close = np.argsort(distance)[:200]
                close = close[distance[close] <= best + slack]
                found += [(float(distance[n]), x[n], y[n], a.face, b.face) for n in close]
    found = [pair for pair in found if pair[0] <= best + slack]
    return best, sorted(found, key=lambda pair: pair[0])


def _distance(first, second):
    search = BRepExtrema_DistShapeShape(first, second)
    if not search.IsDone() or search.NbSolution() < 1:
        raise CadError("kernel_error", "The kernel could not measure the gap")
    points = search.PointOnShape1(1), search.PointOnShape2(1)
    return search.Value(), tuple(kernel._xyz(p) for p in points)


def _slide(point, first, second):
    """Move to and fro between two faces until the distance stops shrinking."""
    last = math.inf
    for _ in range(200):
        _, (_, on_first) = _distance(_vertex(point), first.wrapped)
        gap, (_, point) = _distance(_vertex(on_first), second.wrapped)
        if last - gap < 1e-9:
            break
        last = gap
    return gap, (on_first, point)


def _vertex(point):
    return BRepBuilderAPI_MakeVertex(gp_Pnt(*(float(v) for v in point))).Vertex()


def skin_gap(first: list[Solid], second: list[Solid]):
    """Least distance between the faces of two sets of solids, with a point on each.

    The third value is what the check on the meshes cannot tell apart from this gap.
    """
    skins = [Compound([f for s in solids for f in s.faces()]) for solids in (first, second)]
    gap, points = _distance(skins[0].wrapped, skins[1].wrapped)
    if gap <= TOUCH_MM:  # it joins two real points, so it can be too large but never too small
        return gap, points, 0.0
    (mesh_a, deviation_a), (mesh_b, deviation_b) = _mesh(skins[0]), _mesh(skins[1])
    slack = 2 * (deviation_a + deviation_b)
    mesh_gap, found = _mesh_gap(mesh_a, mesh_b, gap, slack)
    starts = []
    for distance, x, y, face_a, face_b in found:
        if len(starts) == STARTS:
            break
        apart = max(1.0, 0.05 * distance)
        if any(face_a is p and face_b is q and math.dist(x, z) < apart for p, q, z in starts):
            continue
        starts.append((face_a, face_b, x))
        other = _slide(y, face_a, face_b)
        if other[0] < gap:
            gap, points = other
    if gap > mesh_gap + slack:
        raise CadError(
            "kernel_error",
            f"The gap is uncertain: {gap:.4f} mm on the faces, {mesh_gap:.4f} mm on the meshes",
        )
    return gap, points, slack


def _insiders(solids: list[Solid], others: list[Solid]) -> list[Solid]:
    """Solids that lie inside one of the others. No skin may touch another here."""
    probe = kernel._Probe(others)
    rng = kernel.random.Random(kernel.CHECK_SEED)
    return [
        s for s in solids if probe.holders(tuple(s.vertices()[0]), rng, kernel.CHECK_CONFIRM_RAYS)
    ]


def _overlap(first: list[Solid], second: list[Solid]) -> list[Solid]:
    shared = [
        part for a in first for b in second for part in kernel._combine("intersect", [a], [b])
    ]
    kernel._check_boolean("intersect", first, second, shared)
    # A grazing contact can leave slivers without a measurable volume.
    shared = [s for s in shared if kernel._solid_volume(s) >= kernel.MIN_VOLUME_MM3]
    if shared:
        kernel.check_solids(shared)
    return shared


def measure_solids(first: list[Solid], second: list[Solid]) -> dict:
    gap, points, slack = skin_gap(first, second)
    if gap > TOUCH_MM:
        shared = [*_insiders(first, second), *_insiders(second, first)]
        if gap <= slack:  # too close for the meshes to prove that the skins do not cross
            crossing = kernel._volume(_overlap(first, second)) - kernel._volume(shared)
            if abs(crossing) > max(kernel.MIN_VOLUME_MM3, INSIDE_RELATIVE * kernel._volume(shared)):
                raise CadError("kernel_error", f"The parts cross, but show a gap of {gap:.4f} mm")
    else:
        shared = _overlap(first, second)
    volumes = [kernel._volume(s) for s in (first, second, shared)]
    state = "apart" if gap > TOUCH_MM else "touching"
    if shared:
        state = "overlapping"
        for name, own in (("a_inside_b", volumes[0]), ("b_inside_a", volumes[1])):
            if abs(volumes[2] / own - 1) <= INSIDE_RELATIVE:
                state = name
                break
    bounds = None
    if shared:
        low, high = kernel.exact_bounds(Compound(shared))
        bounds = {"minimum_mm": low, "maximum_mm": high}
    return {
        "state": state,
        "gap_mm": gap,
        "closest_mm": points,
        "overlap_mm3": volumes[2],
        "overlap_bounds": bounds,
    }


def _load(path: Path, part) -> list[Solid]:
    shape = import_brep(path)
    kernel.compare(part.measured.model_dump(), kernel.measure(shape))
    return list(shape.moved(kernel.location(part.placement)).solids())


def measure(request, path_a: Path, path_b: Path) -> dict:
    first, second = _load(path_a, request.a), _load(path_b, request.b)
    return {"kernel": kernel._kernel_version(), "result": measure_solids(first, second)}
