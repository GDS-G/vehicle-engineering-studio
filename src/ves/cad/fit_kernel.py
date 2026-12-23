"""Kernel side of the fit measurement. Loaded only in its worker process.

The kernel's distance search can miss the closest point of a smooth face, so its gap can be too
large. The gap is therefore searched again on meshes, moved to the exact faces, and compared.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from build123d import Compound, Shape, Solid, Vector, import_brep
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy, BRepBuilderAPI_MakeVertex
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepTools import BRepTools
from OCP.gp import gp_Pnt, gp_Pnt2d
from OCP.IntTools import IntTools_FClass2d
from OCP.TopAbs import TopAbs_OUT
from OCP.TopLoc import TopLoc_Location
from scipy.spatial import cKDTree

from ves.cad import kernel
from ves.cad.fit import TOUCH_MM
from ves.cad.report import CadError

STARTS = 12
ROWS, PAIRS = 500, 20_000  # triangles compared at once, to bound the memory
FULL_PAIRS = 1_000_000  # after this many, only pairs that could disprove the kernel's gap count
INSIDE_RELATIVE = 1e-6
SEAM_CLIMB = 20
SEAM_DEVIATION = 1e-3  # of the largest chosen face; the points lie on the exact faces
SEAM_POINTS = 1000  # at most; each one costs a search over the whole other part
SEAM_REACH = 0.25  # of the largest chosen face; sparser points say too little
SEAM_TRIANGLES = 200_000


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


def _chosen_faces(solids: list[Solid], rule) -> list:
    chosen = []
    for face in (face for solid in solids for face in solid.faces()):
        box = face.bounding_box()
        low, high = tuple(box.min), tuple(box.max)
        if all(
            a - 1e-6 <= b and c <= d + 1e-6
            for a, b, c, d in zip(rule.minimum_mm, low, high, rule.maximum_mm, strict=True)
        ):
            if rule.facing is None or face.normal_at().get_angle(Vector(*rule.facing)) <= 45:
                chosen.append(face)
    if len(chosen) != rule.expected_count:
        raise CadError(
            "face_selection", f"Selected {len(chosen)} faces; expected {rule.expected_count}"
        )
    return chosen


def _split(corners, longest: float):
    """Halve the longest side of each triangle until none is longer. A corner is x, y, z, u, v."""
    done, count = [], 0
    while len(corners):
        sides = np.roll(corners, -1, 1)[..., :3] - corners[..., :3]
        lengths = np.linalg.norm(sides, axis=2)
        long = lengths.max(1) > longest
        done.append(corners[~long])
        count += len(done[-1])
        corners, first = corners[long], lengths[long].argmax(1)
        if count + 2 * len(corners) > SEAM_TRIANGLES:
            return None
        rows = np.arange(len(corners))
        a, b, c = (corners[rows, (first + i) % 3] for i in range(3))
        middle = (a + b) / 2
        corners = np.concatenate([np.stack(t, 1) for t in ((a, middle, c), (middle, b, c))])
    return np.concatenate(done)


def _spread(nodes, chosen: list[int], count: int) -> tuple[list[int], float]:
    """Add the node farthest from all chosen ones until there are enough.

    Returns the chosen nodes, and how far a node can be from the nearest of them.
    """
    apart = np.min([np.linalg.norm(nodes - nodes[i], axis=1) for i in chosen], 0)
    while len(chosen) < count and apart.max() > 0:
        chosen.append(int(apart.argmax()))
        apart = np.minimum(apart, np.linalg.norm(nodes - nodes[chosen[-1]], axis=1))
    return chosen, float(apart.max())


def _seam_grid(faces: list) -> tuple[list, float]:
    """Points spread evenly over the faces, and how far any place on them is from the nearest one.

    From a place it is at most the mesh deviation to a triangle, then s / sqrt(3) to a corner of a
    triangle with longest side s, then the way to a chosen corner, and from there to the exact face.
    """
    size, meshes, area = max(face.bounding_box().diagonal for face in faces), [], 0.0
    for face in faces:
        copy = Shape.cast(BRepBuilderAPI_Copy(face.wrapped).Shape())
        BRepMesh_IncrementalMesh(copy.wrapped, SEAM_DEVIATION * size, False, 0.5, False)
        place = TopLoc_Location()
        mesh = BRep_Tool.Triangulation_s(copy.wrapped, place)
        if mesh is None or not mesh.NbTriangles() or not mesh.HasUVNodes():
            return [], 0.0
        move, count = place.Transformation(), range(1, mesh.NbNodes() + 1)
        nodes = [kernel._xyz(mesh.Node(i).Transformed(move)) for i in count]
        flat = [(mesh.UVNode(i).X(), mesh.UVNode(i).Y()) for i in count]
        index = np.array([mesh.Triangle(i + 1).Get() for i in range(mesh.NbTriangles())]) - 1
        corners = np.hstack([nodes, flat])[index]
        a, b, c = (corners[:, i, :3] for i in range(3))
        area += np.linalg.norm(np.cross(b - a, c - a), axis=1).sum() / 2
        meshes.append((copy, corners, max(mesh.Deflection(), SEAM_DEVIATION * size)))
    longest = math.sqrt(area / SEAM_POINTS) / 2
    while any(_split(corners, longest) is None for _, corners, _ in meshes):
        longest *= 1.5
        if longest > size:
            return [], 0.0
    nodes, owner, first, side = [], [], [], 0.0
    for number, (_, corners, _) in enumerate(meshes):
        found = _split(corners, longest)
        side = max(side, np.linalg.norm((np.roll(found, -1, 1) - found)[..., :3], axis=2).max())
        first.append(sum(map(len, nodes)))  # every face gets a point
        nodes.append(np.unique(found.reshape(-1, 5).round(9), axis=0))
        owner += [number] * len(nodes[-1])
    nodes = np.concatenate(nodes)
    chosen, reach = _spread(nodes[:, :3], first, SEAM_POINTS)
    surfaces = [BRepAdaptor_Surface(copy.wrapped) for copy, *_ in meshes]
    trims = [IntTools_FClass2d(copy.wrapped, 1e-7) for copy, *_ in meshes]
    points, apart = [], 0.0
    for i in chosen:
        copy, surface, trim = meshes[owner[i]][0], surfaces[owner[i]], trims[owner[i]]
        u, v = (float(x) for x in nodes[i, 3:])
        at = kernel._xyz(surface.Value(u, v))
        if trim.Perform(gp_Pnt2d(u, v)) == TopAbs_OUT:  # the mesh cuts across a curved edge
            _, (_, at) = _distance(_vertex(at), copy.wrapped)
        apart = max(apart, math.dist(at, nodes[i, :3]))
        points.append((copy, surface, (u, v), at))
    reach += side / math.sqrt(3) + max(off for *_, off in meshes) + apart
    if reach > SEAM_REACH * size:
        return [], 0.0
    return points, float(reach)


def measure_seam(faces: list, others: list[Solid], limit: float | None, overlap: bool) -> dict:
    """Distances from the faces to the skin: smallest, largest and where, by points."""
    points, reach = _seam_grid(faces)
    if not points:
        return {"reason": "No points cover the chosen faces well enough, so nothing was measured"}
    skin = Compound([face for solid in others for face in solid.faces()])
    distances = [_distance(_vertex(at), skin.wrapped)[0] for *_, at in points]
    best = max(range(len(points)), key=distances.__getitem__)
    largest, (copy, surface, (u, v), at) = distances[best], points[best]
    # The largest distance can lie between the points, so climb from the best one.
    trim = IntTools_FClass2d(copy.wrapped, 1e-7)
    u0, u1, v0, v1 = BRepTools.UVBounds_s(copy.wrapped)
    step = np.array((u1 - u0, v1 - v0)) / math.sqrt(len(points))
    for _ in range(SEAM_CLIMB):
        moved = False
        for du, dv in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            x, y = u + du * step[0], v + dv * step[1]
            if trim.Perform(gp_Pnt2d(x, y)) == TopAbs_OUT:
                continue
            there = kernel._xyz(surface.Value(x, y))
            distance = _distance(_vertex(there), skin.wrapped)[0]
            if distance > largest:
                largest, u, v, at, moved = distance, x, y, there, True
        if not moved:
            step = step / 2
    return {
        "smallest_mm": min(distances),
        "largest_mm": largest,
        "largest_at_mm": at,
        "points": len(points),
        "reach_mm": reach,
        "within_limit": None if limit is None else not overlap and largest <= limit,
    }


def _load(path: Path, part, rule=None) -> tuple[list[Solid], list]:
    shape = import_brep(path)
    kernel.compare(part.measured.model_dump(), kernel.measure(shape))
    place = kernel.location(part.placement)
    chosen = _chosen_faces(shape.solids(), rule) if rule else []
    return list(shape.moved(place).solids()), [face.moved(place) for face in chosen]


def measure(request, path_a: Path, path_b: Path) -> dict:
    seam = request.seam
    first, _ = _load(path_a, request.a)
    second, faces = _load(path_b, request.b, seam and seam.faces_b)
    result = measure_solids(first, second)
    if seam:
        result["seam"] = measure_seam(faces, first, seam.limit_mm, result["overlap_mm3"] > 0)
    return {"kernel": kernel._kernel_version(), "result": result}
