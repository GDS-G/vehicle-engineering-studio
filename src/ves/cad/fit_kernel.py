"""Kernel side of the fit measurement. Loaded only in its worker process.

The kernel's distance search can miss the closest point of a smooth face, so its gap can be too
large. The gap is therefore searched again on meshes, moved to the exact faces, and compared.
"""

from __future__ import annotations

import bisect
import itertools
import math
from pathlib import Path

import numpy as np
from build123d import Compound, Face, Shape, Solid, Vector, import_brep
from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Curve2d, BRepAdaptor_Surface
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy, BRepBuilderAPI_MakeVertex
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepGProp import BRepGProp_Face
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepTools import BRepTools
from OCP.gp import gp_Dir, gp_Lin, gp_Pnt, gp_Pnt2d, gp_Vec
from OCP.IntCurvesFace import IntCurvesFace_Intersector
from OCP.IntTools import IntTools_FClass2d
from OCP.TopAbs import TopAbs_OUT, TopAbs_REVERSED
from OCP.TopLoc import TopLoc_Location
from scipy.spatial import cKDTree

from ves.cad import kernel
from ves.cad.fit import CORNER_DEGREES, DENT_LENGTH_MM, DENT_MM, KINK_DEGREES, TOUCH_MM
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
SKIN_STEPS, SKIN_MM = 10, 1e-9  # to find a place on a surface
LINE_POINTS = 5000
LINE_EVEN_DEGREES = 0.5  # how far a skin may face otherwise than its heights tell
LINE_EVEN_PARTS = (1, 0.7, 0.5, 0.35, 0.25, 0.17, 0.12, 0.08, 0.05)  # of the usual way
LINE_STRIP_PLACES, LINE_FINER_PLACES = 32, 9
LINE_STRIP_CHANGE = 2.0  # degrees from which a crease lies between
LINE_CHAMFER_DEGREES = 10.0  # by which it is worse than the skin behind it
LINE_BELOW_MM = 1.0  # for a skin that bends between its edge and the place looked at
LINE_LIKE_SKIN = 0.765  # what leans less than 40 degrees from the skin is no wall
LINE_SUNK_MM = 10.0  # how much deeper the edge of a skin that sinks is looked for
LINE_LIP_MM = 2.0  # a strip along an edge up to this width is no skin, but part of the edge
LINE_LIP_SPAN_MM, LINE_LIP_CHANGE_MM = 20.0, 0.2  # along the line it stays as wide, to so much
LINE_FLAT_MM = 0.02  # how far a skin may lie off a straight one that shows no turn
LINE_LIP_DEEP_MM = 0.5  # a slope at an edge that falls by no more is a small chamfer
LINE_JOIN_MM = 0.1  # between the ends of two edges of an outline, and the shortest edge
LINE_STEP_MM, LINE_SAME_WAY = 3.0, 0.9998  # a step where a round crosses a crease
LINE_LEAST_SHARE = 0.99  # of an outline must close, or it was not read
LINE_ON_CREASE = 0.98  # how far the way over such a step may turn from the crease
LINE_SLANT = 0.08  # a crease within 5 degrees of the line runs along it, not across
LINE_BACK_MM = 6.0  # how far inside B the search for its wall starts
LINE_REACH_MM = 60.0  # how far a neighbour is looked for
LINE_FACING = 0.1  # a wall of B looks outward; a floor does not
LINE_ACROSS = 0.7  # a wall that stands more across the line than this belongs to another side
LINE_REFINE = 6
LINE_DEEPER_MM, LINE_TURN_DEGREES = 0.25, 1.0
LINE_CHANGE_MM = 0.05  # to see how fast the skin tilts at the end of an edge
ROUND_MM = 0.05  # a smaller radius is no round
ONE_WALL_DEGREES = 0.5  # walls on both sides of a crease that lean by less are one
ROUND_WAYS, UNEVEN_MM = 6, 0.05  # where a round is looked at, and what counts as uneven
ONE_CUT = 1e-4  # how far the walls may turn from one common way, as a sine
SMOOTH_STEP_MM, SMOOTH_SPAN = 2.0, 2  # bends are measured over twice 4 mm
SMOOTH_TURN = 1e-6  # radians for each step; over 300 mm this is a dent of 0.006 mm
SMOOTH_PIECE_MM = 100.0  # longest straight piece inside one bend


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
            facing = rule.facing and Vector(*rule.facing)
            if not facing or face.normal_at().get_angle(facing) <= rule.within_degrees:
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


class _Skin:
    """The outward normal of a face where its place on the surface is known, at least roughly.

    `Face.normal_at` searches the whole face for the nearest place first; for a large one that took
    most of the time of a measurement.
    """

    def __init__(self, face: Face):
        self.face, self.surface = face, BRepAdaptor_Surface(face.wrapped)
        self.normals = BRepGProp_Face(face.wrapped)

    def normal(self, u: float, v: float) -> Vector:
        self.normals.Normal(u, v, gp_Pnt(), normal := gp_Vec())
        return Vector(normal).normalized()

    def normal_near(self, at: Vector, u: float, v: float) -> Vector:
        """The normal at a place on the face; u and v are roughly there."""
        goal = np.array(tuple(at))
        for _ in range(SKIN_STEPS):
            self.surface.D1(u, v, there := gp_Pnt(), one := gp_Vec(), other := gp_Vec())
            ways = np.array([kernel._xyz(one), kernel._xyz(other)])
            off = goal - kernel._xyz(there)
            square = ways @ ways.T
            long = square[0, 0], square[1, 1]
            # At the pole of a sphere one way has no length, and the normal from both is noise.
            if min(long) <= 1e-12 * max(long) or np.linalg.det(square) <= 1e-12 * long[0] * long[1]:
                break
            step = np.linalg.solve(square, ways @ off)
            u, v = u + float(step[0]), v + float(step[1])
            if np.linalg.norm(step @ ways) < SKIN_MM:
                return self.normal(u, v)
        return self.face.normal_at(at)


class _Rays:
    """Straight lines through a shape, with the outward normal at every hit.

    Each line is tried only on the faces whose boxes it crosses.
    """

    def __init__(self, faces: list):
        self.faces, boxes = [], []
        for face in faces:
            BRepBndLib.Add_s(face.wrapped, box := Bnd_Box(), False)
            boxes.append((*kernel._xyz(box.CornerMin()), *kernel._xyz(box.CornerMax())))
            self.faces.append((IntCurvesFace_Intersector(face.wrapped, 1e-7), _Skin(face)))
        boxes = np.array(boxes).reshape(-1, 6)
        self.low, self.high = boxes[:, :3] - 1e-3, boxes[:, 3:] + 1e-3

    def hits(self, start: Vector, way: Vector, reach: float) -> list[tuple[float, Vector]]:
        line, found = gp_Lin(gp_Pnt(*start), gp_Dir(*way)), []
        for i in self._near(np.array(kernel._xyz(line.Location())), line.Direction(), reach):
            one, skin = self.faces[i]
            one.Perform(line, 0.0, reach)
            for k in range(1, one.NbPnt() + 1):
                normal = skin.normal(one.UParameter(k), one.VParameter(k))
                found.append((one.WParameter(k), normal))
        return sorted(found, key=lambda hit: hit[0])

    def _near(self, start: np.ndarray, way: gp_Dir, reach: float) -> np.ndarray:
        way = np.array(kernel._xyz(way))
        way = np.where(np.abs(way) < 1e-12, 1e-12, way)
        ends = (self.low - start) / way, (self.high - start) / way
        first, last = np.minimum(*ends).max(axis=1), np.maximum(*ends).min(axis=1)
        return np.flatnonzero((first <= last) & (last >= 0) & (first <= reach))


def _length(edges: list) -> float:
    return sum(edge.length for edge in edges)


def _outline(faces: list) -> tuple[list[tuple], list[tuple[Vector, Vector]], list]:
    """The longest closed line around the faces: each edge with its face and its direction. Where
    the edges between the faces end, with the way in which they would go on. And the edges of the
    outline that are not on this line: pieces that close no line, and the lines around faces that
    do not hang together with these. Openings within them do not count.
    """
    edges = [(edge, face) for face in faces for edge in face.edges()]
    alone = [
        (edge, face) for edge, face in edges if sum(edge.is_same(other) for other, _ in edges) == 1
    ]
    creases = [
        (edge.position_at(end), edge.tangent_at(end) * (1 if end else -1))
        for edge, _ in edges
        if sum(edge.is_same(other) for other, _ in edges) > 1
        for end in (0, 1)
    ]

    def is_step(edge) -> bool:
        """Where a round crosses a sharp crease, its border has a step: the last bit of the crease
        belongs to one of the faces only. It grows with the round, the crease and its slant."""
        if edge.length > LINE_STEP_MM:
            return False
        ways = [(edge.position_at(end), edge.tangent_at(end)) for end in (0, 1)]
        return edge.length <= LINE_JOIN_MM or any(
            (at - end).length < 1e-3 and abs(way.dot(on)) > LINE_SAME_WAY
            for at, way in ways
            for end, on in creases
        )

    steps = [edge.length for edge, _ in alone if is_step(edge)]
    join = max([LINE_JOIN_MM, *(1.01 * step for step in steps)])
    alone = [(edge, face) for edge, face in alone if not is_step(edge)]
    # The longest first: a scrap whose two ends lie close together would close by itself.
    alone.sort(key=lambda one: one[0].length)

    def meet(one: Vector, other: Vector) -> bool:
        """Whether two ends belong together. At a flat crease the step can have no edge."""
        apart = other - one
        if apart.length <= join:
            return True
        return apart.length <= LINE_STEP_MM and any(
            min((at - one).length, (at - other).length) < LINE_JOIN_MM
            and abs(apart.normalized().dot(way)) > LINE_ON_CREASE
            for at, way in creases
        )

    loops, left_open = [], []
    while alone:
        edge, face = alone.pop()
        loop, start, end = [(edge, face, True)], edge.position_at(0), edge.position_at(1)
        while not loop or not meet(end, start):
            ways = [
                ((other.position_at(0 if forward else 1) - end).length, i, forward)
                for i, (other, _) in enumerate(alone)
                for forward in (True, False)
            ]
            _, i, forward = min(ways, default=(0, None, True))
            if i is None or not meet(end, alone[i][0].position_at(0 if forward else 1)):
                left_open += loop
                loop = []
                break
            edge, face = alone.pop(i)
            loop.append((edge, face, forward))
            end = edge.position_at(1 if forward else 0)
        if loop:
            loops.append(loop)
    if not loops:
        raise CadError("face_selection", "The chosen faces have no closed outline")

    def length(loop) -> float:
        return sum(edge.length for edge, *_ in loop)

    longest = max(loops, key=length)
    together, more = [], [longest[0][1]]
    while more:
        together += more
        known = [edge for face in more for edge in face.edges()]
        more = [
            face
            for face in faces
            if not any(face is other for other in together)
            and any(edge.is_same(other) for edge in face.edges() for other in known)
        ]
    read, missing = length(longest), length(left_open)
    if read < LINE_LEAST_SHARE * (read + missing):
        at = ", ".join(f"{v:.0f}" for v in left_open[0][0].position_at(0.5))
        raise CadError(
            "face_selection",
            f"The outline of the chosen faces is not closed: {missing:.0f} mm of "
            f"{read + missing:.0f} mm stay open, some at ({at})",
        )
    for loop in loops:
        if not any(loop[0][1] is face for face in together):
            left_open += loop
    return longest, creases, [edge for edge, *_ in left_open]


class _Line:
    """The outline of B, and what is found at a place on it."""

    def __init__(self, faces: list, first: list[Solid], second: list[Solid], depth: float):
        (self.edges, self.creases, self.missing), self.depth = _outline(faces), depth
        self.lengths = [edge.length for edge, *_ in self.edges]
        *self.starts, self.length = itertools.accumulate(self.lengths, initial=0.0)
        self.skins = [
            (
                _Skin(face),
                BRepAdaptor_Curve(edge.wrapped),
                BRepAdaptor_Curve2d(edge.wrapped, face.wrapped),
            )
            for edge, face, _ in self.edges
        ]
        self.frames, self.seen, self.lips = {}, {}, {}
        self.skin = _Rays(faces)
        self.a, self.b = (_Rays([f for s in own for f in s.faces()]) for own in (first, second))
        # Outward is to the same side of the line all the way round.
        votes = 0
        for index in range(len(self.edges)):
            for share in (0.25, 0.5, 0.75):
                at, up, out = self.frame(index, share, 1)
                votes += -1 if self.skin.hits(at + out * 0.2 + up, up * -1, 2) else 1
        self.side = 1 if votes > 0 else -1

    def frame(self, index: int, share: float, side: int = 0) -> tuple[Vector, Vector, Vector]:
        if (index, share) not in self.frames:
            edge, _, forward = self.edges[index]
            skin, curve, border = self.skins[index]
            # Its length up to there is the slow part, so it is looked for once only.
            there = edge.param_at(share if forward else 1 - share)
            curve.D1(there, point := gp_Pnt(), way := gp_Vec())
            # An edge can run against its curve.
            against = (edge.wrapped.Orientation() == TopAbs_REVERSED) == forward
            at, along = Vector(point), Vector(way).normalized() * (-1 if against else 1)
            place = border.Value(there)
            up = skin.normal_near(at, place.X(), place.Y())
            self.frames[index, share] = at, up, along.cross(up).normalized()
        at, up, out = self.frames[index, share]
        return at, up, out * (side or self.side)

    def sides(self, index: int, share: float) -> dict:
        """Both walls and the skin of A at a place, or the fault why they are not known.

        Beside `at` and `gap`: `wall`, how far from there the edge of A stands along `way`, the way
        over the gap; `top`, the same on its skin; `depth`, how deep the edge was found; and
        `there`, height and normal of A's skin and how far along the way that is."""
        if (index, share) not in self.seen:
            self.seen[index, share] = self._sides(index, share)
        return self.seen[index, share]

    def _sides(self, index: int, share: float) -> dict:
        at, up, out = self.frame(index, share)
        found = {"at": at, "up": up, "out": out}
        wall = self.walls(at - up * self.depth, out, up)
        if isinstance(wall, str):
            return {**found, "fault": wall}
        reach, normal, apart, other = wall
        depth = self.depth
        if other.dot(up) > LINE_LIKE_SKIN:
            # Without an edge further down it is a wall that leans a lot, or a skin without an end.
            edge = self.sunk_edge(at, up, out, reach, apart)
            depth, apart, other = edge or (depth, apart, other)
        # A little deeper both walls must lean the same way, or this is still inside a round.
        deeper = self.walls(at - up * (self.depth + LINE_DEEPER_MM), out, up)
        if depth > self.depth and not isinstance(deeper, str):
            below = self.first_wall(at + out * reach - up * (depth + LINE_DEEPER_MM), out)
            deeper = (*deeper[:2], *(below or (apart, other)))
        if not isinstance(deeper, str) and any(
            abs(before.get_angle(up) - after.get_angle(up)) > LINE_TURN_DEGREES
            for before, after in ((normal, deeper[1]), (other, deeper[3]))
        ):
            return {**found, "fault": "in_round"}
        found["gap"] = apart * -out.dot(other)
        found["middle"] = at - up * self.depth + out * (reach + apart / 2)
        # Past the edge of A, which a leaning wall moves on, by more than its round.
        past = depth if depth == self.depth else max(depth, LINE_LIP_MM)
        far = reach + apart + (1.2 + abs(other.dot(up) / other.dot(out))) * past
        way = self.across(at, up, out, far)
        if way is None:
            return {**found, "fault": "no_skin"}
        there = self.height(self.a, at, up, way * far)
        if there is None or self.height(self.skin, at, up, way * -far) is None:
            return {**found, "fault": "no_skin"}
        wall = reach + apart
        # The top of a leaning wall lies further on. Seen from above, the wall could be a skin.
        top = (
            wall if depth > self.depth else wall + max(0.0, other.dot(up) / -other.dot(out)) * depth
        )
        both = {"wall": wall, "top": top, "depth": depth, "way": way, "there": (there, far)}
        return {**found, **both}

    def measure(self, index: int, share: float) -> dict:
        both = self.sides(index, share)
        if "fault" in both:
            return both
        found = {key: both[key] for key in ("at", "up", "out", "gap", "middle")}
        unread = {**found, "fault": "no_skin"}
        (at, up, _), way, (there, far) = self.frame(index, share), both["way"], both["there"]
        # A face can end in a point at the line, too narrow for a strip. Its slope there counts.
        even = self.even_skin(at, up, way, far)
        narrow, even = even is None, even or (0.0, 0.0, 0.0)
        if (narrow or even[2] < LINE_LIP_MM) and self.is_lip(index, share, self.own_lip):
            return unread

        def compare(there: tuple[float, Vector], aside: float) -> tuple[float, float]:
            """How far A stands out over B's skin carried on to there, and how much steeper."""
            (bend, slope, _), (height, normal) = even, there
            steeper = _rise(normal, up, way) - math.degrees(math.atan(2 * bend * aside + slope))
            return height - (bend * aside**2 + slope * aside), steeper

        found["flush"], found["slope"] = compare(there, far)
        strip = self.strip(index, share)
        if strip:
            # The skin of A turns close behind its edge. The strip before that counts, unless it is
            # a chamfer of the edge, or too narrow for a skin.
            near, aside, wide = strip
            flush, slope = compare(near, aside)
            lean = abs(slope - found["slope"])
            chamfer = abs(slope) >= abs(found["slope"]) + LINE_CHAMFER_DEGREES
            wall = chamfer and near[1].dot(up) <= LINE_LIKE_SKIN
            if wide <= LINE_LIP_MM and not wall:
                small = chamfer and wide * math.tan(math.radians(lean)) <= LINE_LIP_DEEP_MM
                sunk = both["depth"] > self.depth
                if sunk or (not small and self.is_lip(index, share, self.other_lip)):
                    return unread
            if lean > LINE_STRIP_CHANGE and not wall and (wide > LINE_LIP_MM or not chamfer):
                found["flush"], found["slope"], there, far = flush, slope, near, aside
        if narrow and abs(found["slope"]) > LINE_STRIP_CHANGE:
            # That was the round or a chamfer of the edge, or another skin.
            return unread
        if not self.is_skin(there, up, way, far - both["wall"], both["depth"]):
            # Where the gap widens aside, a slanted way can end in it, above a floor or the frame.
            return unread
        return found

    def is_skin(
        self, there: tuple[float, Vector], up: Vector, way: Vector, beyond: float, depth: float
    ) -> bool:
        """Whether a height and normal of A, so far beyond its wall, are those of its skin.

        The wall was found at this depth, so the skin carried back to it must end above that place.
        """
        height, normal = there
        back = height - beyond * math.tan(math.radians(_rise(normal, up, way)))
        return back > -depth - LINE_BELOW_MM

    def even_skin(
        self, at: Vector, up: Vector, way: Vector, far: float, parts: tuple = LINE_EVEN_PARTS
    ) -> tuple | None:
        """The parabola along which B's skin comes to its edge: bend, slope, and how far.

        It takes two more places on the skin, up to far behind the edge. If a crease lies between,
        their heights do not fit the way the skin faces there. Then they move closer to the edge.
        """
        for part in parts:
            behind = part * far
            two = [self.height(self.skin, at, up, way * -aside) for aside in (behind / 2, behind)]
            if None in two:
                continue
            (half, _), (full, _) = two
            bend, slope = 2 * (full - 2 * half) / behind**2, (full - 4 * half) / behind
            seen = [(0.0, up), (behind / 2, two[0][1]), (behind, two[1][1])]
            if all(
                abs(_rise(normal, up, way) - math.degrees(math.atan(slope - 2 * bend * aside)))
                < LINE_EVEN_DEGREES
                for aside, normal in seen
            ):
                return bend, slope, behind
        return None

    def is_lip(self, index: int, share: float, width) -> bool:
        """Whether a strip at the edge is part of the edge: narrow, and as wide further along.

        A face that narrows to a point at the line is none, nor is a crease that comes close to it:
        further along such a strip gets wider, or ends.
        """
        if width(index, share) is None:
            return False
        ways = (-LINE_LIP_SPAN_MM, 0.0, LINE_LIP_SPAN_MM)
        wide = [width(*self.further(index, share, along)) for along in ways]
        return None not in wide and max(wide) - min(wide) < LINE_LIP_CHANGE_MM

    def own_lip(self, index: int, share: float) -> float | None:
        """How wide a strip at B's edge is, if its skin turns within LINE_LIP_MM behind it."""
        if (index, share) not in self.lips:
            at, up, out = self.frame(index, share)
            ends = [0.0, LINE_LIP_MM]
            if self.even_skin(at, up, out, ends[1], (1,)):
                ends = None
            else:
                for _ in range(LINE_REFINE):
                    middle = sum(ends) / 2
                    ends[0 if self.even_skin(at, up, out, middle, (1,)) else 1] = middle
            self.lips[index, share] = ends and ends[1]
        return self.lips[index, share]

    def further(self, index: int, share: float, along: float) -> tuple[int, float]:
        """The place on the line so many mm further on, or back."""
        along = (along + share * self.lengths[index] + self.starts[index]) % self.length
        index = min(bisect.bisect(self.starts, along) - 1, len(self.edges) - 1)
        return index, min(1.0, (along - self.starts[index]) / self.lengths[index])

    def other_lip(self, index: int, share: float) -> float | None:
        """How wide a strip at A's edge is, if its skin turns within LINE_LIP_MM behind it."""
        strip = self.strip(index, share)
        return strip[2] if strip and strip[2] <= LINE_LIP_MM else None

    def strip(self, index: int, share: float) -> tuple | None:
        """The skin of A next to its edge, where the round of that ends: height and normal there,
        how far that is from the edge of B, and how wide it is until the skin turns.

        None if it does not turn up to the place where it is compared, nor within LINE_LIP_MM."""
        both = self.sides(index, share)
        if "strip" in both or "fault" in both:
            return both.get("strip")
        both["strip"] = None
        (at, up, _), way, start = self.frame(index, share), both["way"], both["top"]
        (_, far), depth = both["there"], both["depth"]
        last = max(far, start + 1.2 * LINE_LIP_MM)

        def look(aside: float) -> tuple | None:
            there = self.height(self.a, at, up, way * aside)
            return there and (_rise(there[1], up, way), there, aside)

        few = [look(start + part * LINE_LIP_MM) for part in (0.05, 0.3, 0.6, 1.2)] + [look(last)]
        if None not in few and all(
            abs(rise - few[-1][0]) < LINE_EVEN_DEGREES
            and abs(there[0] - few[-1][1][0] + (last - aside) * math.tan(math.radians(rise)))
            < LINE_FLAT_MM
            for rise, there, aside in few
        ):
            return None
        step = (last - start) / LINE_STRIP_PLACES
        ways = [i * step for i in range(LINE_STRIP_PLACES + 1)]
        finer = [i * (far - start) / LINE_STRIP_PLACES for i in range(LINE_FINER_PLACES)]
        seen = [look(start + way) for way in sorted({*ways, *finer})]
        seen = [one for one in seen if one]
        first = None
        for (rise, _, before), (after, there, aside) in itertools.pairwise(seen):
            if first is None:
                # A round of the edge turns by more than this from place to place.
                turn = math.degrees((aside - before) / (1.2 * depth))
                if abs(after - rise) < turn and self.is_skin(there, up, way, aside - start, depth):
                    first = there, aside
            elif abs(after - rise) > LINE_STRIP_CHANGE:
                both["strip"] = *first, (before + aside) / 2 - start
                return both["strip"]
        if first and abs(change := seen[-1][0] - _rise(first[0][1], up, way)) > LINE_STRIP_CHANGE:
            # It turns bit by bit, so its middle counts, unless that is just a bent skin.
            half = seen[-1][0] - change / 2
            middle = min(seen, key=lambda one: abs(one[0] - half))[2] - start
            both["strip"] = *first, middle if abs(change) > LINE_CHAMFER_DEGREES else math.inf
        return both["strip"]

    def across(self, at: Vector, up: Vector, out: Vector, far: float) -> Vector | None:
        """The way over the gap on which both skins are compared, 1 mm long square to the line.

        On a skin that leans otherwise beyond a crease it must not cross one, on B behind the line
        or on A in front of it. So near creases that meet the line at a slant it turns, as little
        as it can. None if there is no such way, as between creases that meet each other here.
        """
        aside = out.cross(up).normalized()
        creases = []
        for end, way in self.creases:
            way, to = way - up * way.dot(up), at - end
            if not way.length or way.dot(out) / way.length < LINE_SLANT:
                continue  # it leaves the skin along the line, or the other way
            way = way / way.dot(out)
            if to.length <= 2 * far * way.length:
                creases.append((way.dot(aside), abs((to - way * to.dot(out)).dot(aside))))

        def between(reach: float) -> tuple[float, float]:
            least = max((turn - beside / reach for turn, beside in creases), default=0.0)
            return least, min((turn + beside / reach for turn, beside in creases), default=0.0)

        # With some room to each crease if there is any. The turn changes gradually from place to
        # place, so no stretch of the other part is left out.
        least, most = between(1.2 * far)
        turn = min(max(0.0, least), most) if least <= most else (least + most) / 2
        least, most = between(far)
        return out + aside * min(max(turn, least), most) if least <= most else None

    def walls(self, at: Vector, out: Vector, up: Vector) -> tuple | str:
        """Way to B's wall and its normal, way from there to A's and its normal, or what is missing.

        The line runs along the skin, so it also meets the edge of a thin sheet on a leaning skin.
        """
        own = self.own_wall(at, out, up)
        if own is None:
            return "no_wall"
        reach, wall = own
        other = self.first_wall(at + out * reach, out)
        return (reach, wall, *other) if other else "no_neighbour"

    def first_wall(self, at: Vector, out: Vector) -> tuple[float, Vector] | None:
        """How far A begins from here, and its normal there."""
        hits = self.a.hits(at, out, LINE_REACH_MM)
        return next((hit for hit in hits if hit[1].dot(out) < -LINE_FACING), None)

    def sunk_edge(
        self, at: Vector, up: Vector, out: Vector, reach: float, before: float
    ) -> tuple[float, float, Vector] | None:
        """The edge of A where its skin sinks towards the gap: depth, way from B, and normal.

        At `depth` the line then meets that skin, `before` mm from B, and not the wall below it.
        """
        for step in range(1, round(LINE_SUNK_MM / LINE_DEEPER_MM) + 1):
            depth = self.depth + step * LINE_DEEPER_MM
            wall = self.first_wall(at + out * reach - up * depth, out)
            if wall and wall[0] < before and wall[1].dot(up) <= LINE_LIKE_SKIN:
                return depth, *wall
        return None

    def own_wall(self, at: Vector, out: Vector, up: Vector) -> tuple[float, Vector] | None:
        back = LINE_BACK_MM + 2 * self.depth  # a wall can lean far under the skin
        hits = self.b.hits(at - out * back, out, back + LINE_REACH_MM)
        walls = [
            (way - back, normal)
            for way, normal in hits
            if normal.dot(out) > LINE_FACING and _is_along(normal, out, up)
        ]
        return min(walls, key=lambda hit: abs(hit[0]), default=None)  # not a rib further inside

    def down(self, index: int, share: float) -> tuple[Vector, Vector, float] | None:
        """The way along B's wall, square to the line, the normal of the wall, and the radius of
        the round between skin and wall, or nan if it is not clear."""
        at, up, out = self.frame(index, share)
        own = self.own_wall(at - up * self.depth, out, up)
        if own is None:
            return None
        normal = own[1]
        down = normal.cross(out.cross(up)).normalized()
        # On this straight way a curved wall comes closer or goes away by a parabola. Its slope at
        # two depths gives the bend, and that the place on top, where the edge was without a round.
        depths, way = (self.depth, self.depth + LINE_DEEPER_MM), down / down.dot(up)
        walls = [self.own_wall(at - way * deep, out, up) for deep in depths]
        radius = math.nan
        if None not in walls:
            slopes = [facing.dot(way) / facing.dot(out) for _, facing in walls]
            bend = (slopes[1] - slopes[0]) / LINE_DEEPER_MM / 2
            aside = walls[0][0] - slopes[0] * self.depth + bend * self.depth**2
            radius = aside * normal.dot(out) / (1 - normal.dot(up))
        return down, normal, radius

    def profile(
        self, index: int, share: float, down, usual=None, beyond=None, on: float = 0.0
    ) -> tuple[list[float], str]:
        """How far the edge stands out over an even round, on ROUND_WAYS ways from its middle, and
        why it could not be read, or nothing. down is what the method of that name gives; usual is
        a radius to take in place of the one read there. beyond is the edge on the other side of a
        crease nearby, from over_crease. on moves the place by so much further along the line.

        The radius comes from the wall some way down, so on a leaning skin it is a little wrong.
        An error of the radius shows as error * (1 - cos) of the angle from the skin; that much
        is taken off, up to a tenth of the radius.
        """
        at, up, out = self.frame(index, share)
        at += out.cross(up).normalized() * (on * self.side)
        unread = [math.nan] * ROUND_WAYS
        if down is None:
            return unread, "no_wall"
        _, wall, radius = down
        if not radius > ROUND_MM:
            return unread, "unclear" if math.isnan(radius) else "sharp"
        radius = usual or radius
        middle, aside = at - up * radius, (wall - up * wall.dot(up)).normalized()
        angle, found, bows = math.acos(max(-1.0, min(1.0, wall.dot(up)))), [], []
        for i in range(1, ROUND_WAYS + 1):
            turn = angle * i / ROUND_WAYS
            way = up * math.cos(turn) + aside * math.sin(turn)
            hits = self.b.hits(middle, way, 2 * radius + LINE_BACK_MM)
            good = radius
            if beyond:
                good = min(radius, _to_round(middle, way, *beyond))
            hits = [reach - good for reach, normal in hits if normal.dot(way) > 0]
            found.append(min(hits, key=abs, default=math.nan))
            bows.append(1 - math.cos(turn))
        found, bows = np.array(found), np.array(bows)
        if np.isnan(found).any():
            return unread, "unclear"
        wrong = np.clip(np.median(found / bows), -radius / 10, radius / 10)
        return list(found - wrong * bows), ""

    def by_crease(self, index: int, share: float, radius: float) -> bool:
        """Whether the round here can meet the one from the other side of a crease. The smaller
        the slant of the crease, the further along the line that reaches."""
        at, _, out = self.frame(index, share)
        slants = [(end, abs(way.dot(out)) / way.length) for end, way in self.creases]
        return any(
            (at - end).length * slant < 2 * radius for end, slant in slants if slant > LINE_SLANT
        )

    def over_crease(self, index: int, share: float) -> tuple | None:
        """The edge beyond the nearer end of this one: a place there, the ways square to skin and
        wall, and the radius. None unless the skin only falls away there and the wall goes on, for
        only then the edge is known: what is inside both rounds."""
        at, up, _ = self.frame(index, share)
        ends = []
        for number, start in ((index - 1, True), (index + 1, False)):
            number %= len(self.edges)
            end = self.frame(index, 0 if start else 1)[0]
            ends.append(((at - end).length, number, 1 - 1e-3 if start else 1e-3))
        _, number, there = min(ends)
        other, facing, _ = self.frame(number, there)
        own, down = self.down(index, share), self.down(number, there)
        if not own or not down or not down[2] > ROUND_MM:
            return None
        if own[1].get_angle(down[1]) > ONE_WALL_DEGREES or facing.dot(other - at) <= 0:
            return None
        return other, facing, down[1], down[2]

    def without_round(self, index: int, radius: float, down) -> tuple[Vector, Vector]:
        """The ways of the line into and out of the joint before this edge, as they would be
        without a round of this radius. down is the way along B's wall at the joint.
        """
        ways = []
        for number, start in ((index - 1, False), (index, True)):
            number %= len(self.edges)
            step = min(LINE_CHANGE_MM, self.lengths[number] / 3)
            edge, _, forward = self.edges[number]
            moves = []
            for part in (0, step / self.lengths[number]):
                share = part if start else 1 - part
                _, up, out = self.frame(number, share)
                along = edge.tangent_at(share if forward else 1 - share)
                wall = along.cross(Vector(*down)).normalized()
                lean = abs(wall.dot(out)) and wall.dot(up) * math.copysign(1, wall.dot(out))
                moves.append(out * (radius * math.sqrt((1 - lean) / (1 + lean))))
            way = edge.tangent_at(0 if start == forward else 1) * (1 if forward else -1)
            ways.append(way + (moves[1] - moves[0]) * ((1 if start else -1) / step))
        return ways[0], ways[1]

    def height(self, rays: _Rays, at: Vector, up: Vector, aside: Vector) -> tuple | None:
        """How far the skin lies above the plane that touches B at this place, and its normal."""
        start = at + aside + up * LINE_REACH_MM
        hits = [hit for hit in rays.hits(start, up * -1, 2 * LINE_REACH_MM) if hit[1].dot(up) > 0]
        heights = ((LINE_REACH_MM - way, normal) for way, normal in hits)
        return min(heights, key=lambda one: abs(one[0]), default=None)


def _rise(normal: Vector, up: Vector, way: Vector) -> float:
    """How steeply a skin with this normal rises along way, in degrees.

    Beside a slanted crease a way is longer than 1 mm, but 1 mm square to the line. The rise is
    counted for that 1 mm, as the heights along the way are.
    """
    return math.degrees(math.atan2(-normal.dot(way), normal.dot(up)))


def _to_round(start, way, at, up, wall, radius) -> float:
    """How far it is from start, inside, to the surface of an endless edge with a round between a
    flat skin and a flat wall. at is a place where the round meets the skin."""
    middle = at - up * radius
    off, best = start - middle, math.inf
    for normal in (up, wall):
        if way.dot(normal) > 1e-9:
            best = min(best, (radius - off.dot(normal)) / way.dot(normal))
    axis = up.cross(wall).normalized()
    flat, move = off - axis * off.dot(axis), way - axis * way.dot(axis)
    a, b, c = move.dot(move), flat.dot(move), flat.dot(flat) - radius**2
    if a > 1e-12 and b * b >= a * c:
        reach = (math.sqrt(b * b - a * c) - b) / a
        there = flat + move * reach
        if axis.dot(up.cross(there)) >= 0 and axis.dot(there.cross(wall)) >= 0:
            best = min(best, reach)
    return best


def _is_along(normal: Vector, out: Vector, up: Vector) -> bool:
    """Whether a wall runs along the line. On a leaning skin the way straight down from a place
    near a sharp corner leaves the part, and next to it stands the wall of the other side."""
    return abs(normal.dot(out.cross(up))) < LINE_ACROSS


def _smoothness(line: _Line) -> dict:
    """Kinks between the edges, and stretches of the outline that bend against its direction.

    Bends are seen along B's wall. A straight cut through a crowned skin leaves a flat wall, but in
    the skin itself its edge is bent wherever the skin leans away from the cut.

    A round starts further from the wall where the skin leans more: by radius * (1 - lean). So a
    crease across the line bends its outline, though the wall is straight. That is no flaw, and
    the outline is moved by as much. A flaw in the edge alone changes no lean, and stays.
    """
    joints, points, ups, outs, downs, normals, radii, walled = {}, [], [], [], [], [], [], []
    looks, pieces = [], []
    for index in range(len(line.edges)):
        ends = [line.edges[i][0] for i in (index - 1, index)]
        ways = [line.edges[i][2] for i in (index - 1, index)]
        before = ends[0].tangent_at(1 if ways[0] else 0) * (1 if ways[0] else -1)
        after = ends[1].tangent_at(0 if ways[1] else 1) * (1 if ways[1] else -1)
        joints[len(points)] = index, before, after
        count = max(2, round(line.lengths[index] / SMOOTH_STEP_MM))
        for i in range(count):
            at, up, out = line.frame(index, i / count)
            points.append(tuple(at))
            ups.append(tuple(up))
            outs.append(tuple(out))
            # At its very start an edge can lie on the wall of the edge before. Without a wall the
            # bend is seen from straight above the skin.
            down = line.down(index, max(i, 0.5) / count)
            downs.append(tuple(down[0] if down else up))
            normals.append(tuple(down[1]) if down else (0, 0, 0))
            radii.append(down[2] if down else math.nan)
            walled.append(down is not None)
            looks.append((index, (i + 0.5) / count, down))
            pieces.append(line.lengths[index] / count)
    places, ups, downs, count = np.array(points), np.array(ups), np.array(downs), len(points)
    outs, walled = np.array(outs), np.array(walled)
    downs /= np.einsum("ij,ij->i", downs, ups)[:, None]
    leans = _leans(np.array(normals), ups, outs)
    # The usual radius of the whole line: a flaw in the edge looks like another radius, and must
    # not explain itself, however long it is.
    clear = [radius for radius in radii if not math.isnan(radius)]
    radius = float(np.median(clear)) if clear else 0.0
    radius = radius if radius > ROUND_MM else 0.0
    asides = radius * np.sqrt((1 - leans) / (1 + leans))
    points = places + outs * asides[:, None]
    chords = np.roll(points, -SMOOTH_SPAN, 0) - points

    def seen(ways, at=slice(None)):
        """Ways as they look along the wall, on the plane that touches the skin."""
        ways = ways - np.einsum("ij,ij->i", ways, ups[at])[:, None] * downs[at]
        return ways / np.linalg.norm(ways, axis=1)[:, None]

    kinks = []
    for i, (index, before, after) in joints.items():

        def angle_seen(before, after, i=i):
            ways = seen(np.array([tuple(before), tuple(after)]), [i, i])
            return math.degrees(math.atan2(np.linalg.norm(np.cross(*ways)), ways[0] @ ways[1]))

        # A crease with a round bends the line in space, but not as seen along the wall.
        angle = angle_seen(before, after) if walled[i] else before.get_angle(after)
        if walled[i] and radius and angle < CORNER_DEGREES:
            angle = angle_seen(*line.without_round(index, radius, downs[i]))
        joints[i] = angle
        kinks.append((angle, Vector(*places[i])))

    turns = np.cross(seen(np.roll(chords, SMOOTH_SPAN, 0)), seen(chords))
    turns = np.einsum("ij,ij->i", turns, ups)
    turns = np.arcsin(turns.clip(-1, 1)) / SMOOTH_SPAN  # for each step along the line
    main = 1 if turns.sum() > 0 else -1
    dents, no_wall, listed = [], [], set()
    turns_in, steps = turns * main, np.linalg.norm(points - np.roll(points, 1, 0), axis=1)
    for start, size in _stretches(turns_in, steps):
        inside = np.arange(start, start + size) % count
        turn = math.degrees(abs(turns[inside].sum()))
        around = _to_outward(turns_in, steps, start, size) if turn < CORNER_DEGREES else None
        first, last = around or (start - 1, start + size)
        # Both ends of a hollow with a long flat bottom lead to the same places.
        there = first % count, last % count
        if around and there in listed:
            continue
        listed.add(there)
        # One kink alone is no dent: over so few places its depth would come from the step size.
        kink = max(joints.get(int(i), 0) for i in inside)
        if turn < CORNER_DEGREES and last - first <= 4 * SMOOTH_SPAN and kink > 0.9 * turn:
            continue
        chosen = points[np.arange(first, last + 1) % count]
        middle = (start + size // 2) % count
        up, down = ups[middle], downs[middle]
        offsets = chosen - chosen[0]
        offsets -= np.outer(offsets @ up, down)
        chord = offsets[-1].copy()
        length = float(np.linalg.norm(chord))
        if length < 1e-9:
            continue
        offsets -= np.outer(offsets @ chord / length**2, chord)
        side = np.cross(chord / length, up)
        depth = np.abs(offsets @ side)
        deepest = (first + int(depth.argmax())) % count
        tight = _tightest(-turns_in[inside], steps[inside])
        dents.append((float(depth.max()), length, turn, Vector(*places[deepest]), tight))
        no_wall.append(not walled[inside].all())
    profiles = [line.profile(*look) for look in looks]
    # In a tight corner of a leaning wall the radius read there is wrong. If the usual round of the
    # line fits better, that is the one.
    rounds = [radius for radius in clear if radius > ROUND_MM]
    for i, (profile, why) in enumerate(profiles):
        if not why and max(map(abs, profile)) > UNEVEN_MM / 2:
            other = line.profile(*looks[i], usual=float(np.median(rounds)))
            if not other[1] and max(map(abs, other[0])) < max(map(abs, profile)):
                profiles[i] = other
    _look_by_creases(line, looks, profiles, rounds)
    # Every place with a round is looked at, also if the line is sharp for the most part. A sharp
    # place is only worth a word where the line has a round.
    reasons = [why if radius or why != "sharp" else "" for _, why in profiles]
    return {
        "kinks": kinks,
        "dents": dents,
        "no_wall": no_wall,
        "uneven": _uneven([profile for profile, _ in profiles], places),
        "unread": _unread(reasons, pieces, places),
        "round": radius if clear else None,
    }


def _look_by_creases(line: _Line, looks: list, profiles: list, rounds: list) -> None:
    """Look again where the rounds of both sides of a crease can meet, and between their ends.

    A round that looks even there is even. If not, it is compared with what is inside the rounds of
    both sides. What fits neither is a flaw if that shape is known for sure, else it is unread.
    """
    if not rounds:
        return
    usual = float(np.median(rounds))
    near = [not why and line.by_crease(*looks[i][:2], usual) for i, (_, why) in enumerate(profiles)]
    far = [profile for (profile, why), by in zip(profiles, near, strict=True) if not why and not by]
    if not far:
        return
    shape = np.median(np.array(far), axis=0)
    is_round = np.abs(shape).max() < UNEVEN_MM / 2  # not a chamfer

    def off(profile) -> float:
        return float(np.abs(np.array(profile) - shape).max())

    for i, by in enumerate(near):
        if not by:
            continue
        index, share, down = looks[i]
        # At the ends of an edge also up to its end, and on to where the next one begins.
        places, step = [(share, 0.0)], 0.5 / max(2, round(line.lengths[index] / SMOOTH_STEP_MM))
        if share + 1.5 * step > 1:
            after = (index + 1) % len(line.edges)
            apart = (line.frame(after, 0)[0] - line.frame(index, 1)[0]).length
            places += [(1.0, on) for on in np.linspace(0, apart, 1 + math.ceil(apart))]
        elif share < 1.5 * step:
            places.append((0.0, 0.0))
        beyond = line.over_crease(index, share) if is_round else None
        worst = profiles[i]
        for place, on in places:
            looked = [line.profile(index, place, down, None, other, on) for other in (None, beyond)]
            looked = [one for one in looked if not one[1]]
            best = min(looked, key=lambda one: off(one[0]), default=([math.nan] * ROUND_WAYS, "x"))
            if best[1] or (off(best[0]) > UNEVEN_MM and not beyond):
                worst = [math.nan] * ROUND_WAYS, "crease"
                break
            if place == share and not on or off(best[0]) > off(worst[0]):
                worst = best
        profiles[i] = worst


def _unread(reasons: list[str], pieces: list[float], places: np.ndarray) -> list[dict]:
    """The stretches of the line where the round of the edge could not be read, and why."""
    first = next((i for i, why in enumerate(reasons) if why != reasons[-1]), 0)
    order, found = [(first + i) % len(reasons) for i in range(len(reasons))], []
    for why, stretch in itertools.groupby(order, key=lambda i: reasons[i]):
        stretch = list(stretch)
        if why:
            found.append(
                {
                    "reason": why,
                    "at_mm": tuple(places[stretch[len(stretch) // 2]]),
                    "length_mm": sum(pieces[i] for i in stretch),
                    "points": len(stretch),
                }
            )
    return found


def _uneven(profiles: list[list[float]], places: np.ndarray) -> list[tuple[float, Vector]]:
    """The worst place of each stretch where the edge is not shaped as along the rest of the line.

    An edge that is no round at all, such as a chamfer, differs from one everywhere alike.
    """
    profiles = np.array(profiles)
    known = ~np.isnan(profiles).any(axis=1)
    if not known.any():
        return []
    off = np.zeros(len(profiles))
    off[known] = np.abs(profiles[known] - np.median(profiles[known], axis=0)).max(axis=1)
    found, wrong = [], off > UNEVEN_MM
    first = 0 if wrong.all() else int(np.flatnonzero(~wrong)[0])
    order = [(first + i) % len(off) for i in range(len(off))]
    for is_wrong, stretch in itertools.groupby(order, key=lambda i: wrong[i]):
        if is_wrong:
            worst = max(stretch, key=lambda i: off[i])
            found.append((float(off[worst]), Vector(*places[worst])))
    return found


def _leans(normals: np.ndarray, ups: np.ndarray, outs: np.ndarray) -> np.ndarray:
    """How far B's wall faces up at each place of the line, seen from the skin, as a sine.

    normals are those of the wall some way down, 0 without a wall. On a leaning skin that is some
    mm further along the line. Walls of one cut, also with a draft, all lean alike against its
    way. That gives the wall at the place itself.
    """
    known = np.flatnonzero(normals.any(axis=1))
    if not len(known):
        return np.zeros(len(normals))
    # Without a draft the walls stand square to the way; few flat walls do not tell more.
    for middle in (np.zeros(3), normals[known].mean(axis=0)):
        _, sizes, ways = np.linalg.svd(normals[known] - middle, full_matrices=False)
        if len(sizes) < 3 or sizes[2] > ONE_CUT * math.sqrt(len(known)):
            continue
        way, draft = ways[2], middle @ ways[2]
        alongs = np.cross(ups, outs)
        square = way - (alongs @ way)[:, None] * alongs  # the way, as far as square to the line
        long = np.linalg.norm(square, axis=1)
        if (long <= abs(draft)).any():
            continue
        square /= long[:, None]
        share = draft / long
        aside = np.cross(alongs, square)
        aside *= np.sign(np.einsum("ij,ij->i", aside, outs))[:, None]
        walls = share[:, None] * square + np.sqrt(1 - share**2)[:, None] * aside
        return np.einsum("ij,ij->i", walls, ups)
    leans = np.einsum("ij,ij->i", normals[known], ups[known])
    return np.interp(np.arange(len(normals)), known, leans, period=len(normals))


def _stretches(turns, steps) -> list[tuple[int, int]]:
    """Start and size of each stretch of a closed line that turns to the negative side.

    Traced lines turn only where their straight pieces meet, so a stretch goes on over a piece
    that does not turn.
    """
    count = len(turns)
    against = [int(i) for i in np.flatnonzero(turns < -SMOOTH_TURN)]
    if not against:
        return []
    way = np.concatenate([[0], np.cumsum(np.concatenate([steps, steps]))])

    def joined(one, other):
        between = np.arange(one + 1, other) % count
        straight = (turns[between] < SMOOTH_TURN).all()
        return straight and way[other + 1] - way[one + 1] <= SMOOTH_PIECE_MM

    after = [*against[1:], against[0] + count]
    ends = [k for k, (a, b) in enumerate(zip(against, after, strict=True)) if not joined(a, b)]
    if not ends:
        return [(against[0], count)]
    runs = []
    for k, end in zip([ends[-1], *ends], ends, strict=False):
        start = against[(k + 1) % len(against)]
        runs.append((start, (against[end] - start) % count + 1))
    return runs


def _tightest(turns: np.ndarray, steps: np.ndarray) -> float:
    """The most a stretch turns within 300 mm of its length, in degrees."""
    way, before = np.cumsum(steps), np.concatenate([[0], np.cumsum(turns)])
    ends = np.searchsorted(way, way + DENT_LENGTH_MM, side="right")
    return math.degrees(max(before[ends] - before[:-1]))


def _to_outward(turns, steps, start: int, size: int) -> tuple[int, int] | None:
    """The places beside a stretch where the line turns outwards again, if no more than 300 mm lie
    between them. Straight pieces up to there belong to the dent."""
    count, ends, length = len(turns), [], 0.0
    for at, way in ((start, -1), (start + size - 1, 1)):
        while turns[at % count] < SMOOTH_TURN:
            length += steps[(at + (way > 0)) % count]
            at += way
            if length >= DENT_LENGTH_MM:
                return None
        ends.append(at)
    return ends[0], ends[1]


def measure_line(faces: list, first: list[Solid], second: list[Solid], rule, overlap: dict) -> dict:
    return _read_line(faces, first, second, rule, overlap)["line"]


def read_line(first: list[Solid], second: list[Solid], rule, overlap: dict | None = None) -> dict:
    """Everything found along the outline of the visible skin of B, for rules of other modules.

    `rule` is a `SeamLine`, and `line` what `measure_fit` reports for it. An overlap is a fault
    only if the one from `measure_solids` is given.

    - `places` in order along the outline: `at_mm`, `length_mm` of the piece around it, `gap_mm`,
      `flush_mm`, `slope_degrees`, and `fault` if one of them could not be measured. The slope is
      by how much A's skin rises more steeply, away from B, than B's skin carried on to there.
      `up` is the normal of B's skin there, `out` points from B over the gap, square to the line
      and to `up`. `middle_mm` lies halfway between the walls, `depth_mm` below `at_mm`; it is
      None without a gap. With a round of the edge the walls stand further out than `at_mm`.
    - `kinks` between the edges, whatever the limit: `value` in degrees, `at_mm` and `kind`, which
      is `kink` or `corner`.
    - `dents`, all stretches that bend the wrong way: `value` as depth, `at_mm`, `length_mm`,
      `turn_degrees`, `turn_within_300_degrees`, the most of it within 300 mm of the line, and
      `kind`: `dent`, `inward_bend` from 10 degrees on, or `long_curve` from 300 mm on. With
      `no_wall`, B's wall was missing at a place and the bend is seen from above the skin.
    - `rounds`, every stretch where the round of the edge is uneven: `value` in mm and `at_mm`.
    - `unread_rounds`, every stretch where nothing is known about the round: `at_mm`, `length_mm`,
      `points` and `reason`: `no_wall`, `crease` (not even, and not clear whether
      only because the rounds of its two sides meet), `sharp` (no
      round there, though most of the line has one) or `unclear`.
    - `outline`: `read_mm`, `expected_mm` and `share`, how much of the outline of the chosen faces
      all this is about. It is less than 1 if some faces do not hang together with the others.
      Below 0.99 their outline is listed as well, as places with the fault `no_skin` and as an
      unread round, so that nobody takes it for measured.
    """
    overlap = overlap or {"overlap_mm3": 0.0, "overlap_bounds": None}
    return _read_line(_chosen_faces(second, rule.faces_b), first, second, rule, overlap)


def _read_line(faces, first, second, rule, overlap) -> dict:
    line = _Line(faces, first, second, rule.depth_mm)
    places, spacing = [], 0.0
    for index, length in enumerate(line.lengths):
        count = max(1, math.ceil(length / rule.step_mm))
        spacing = max(spacing, length / count)
        places += [(index, (i + 0.5) / count, 0.5 / count) for i in range(count)]
    if len(places) > LINE_POINTS:
        raise CadError(
            "too_complex",
            f"The outline needs {len(places)} places; the limit is {LINE_POINTS}. "
            "Make step_mm larger",
        )
    found = [line.measure(index, share) for index, share, _ in places]
    missing = []  # of the outline, the part that is not on the line
    if sum(line.lengths) < LINE_LEAST_SHARE * (sum(line.lengths) + _length(line.missing)):
        for edge in line.missing:
            count = max(1, math.ceil(edge.length / rule.step_mm))
            missing += [
                {
                    "at_mm": tuple(edge.position_at((i + 0.5) / count)),
                    "length_mm": edge.length / count,
                }
                for i in range(count)
            ]
    asked = {"gap": rule.gap_mm, "flush": 0.0}

    def worst(name: str, way: int):
        """The place with the largest value in this direction, searched also between the places."""
        known = [i for i, one in enumerate(found) if name in one]
        if not known:
            return None
        best = max(known, key=lambda i: way * found[i][name])
        result, (index, share, step) = found[best], places[best]
        for _ in range(LINE_REFINE):
            for other in (share - step, share + step):
                one = line.measure(index, other) if 0 < other < 1 else {}
                if name in one and way * one[name] > way * result[name]:
                    result, share = one, other
            step /= 2
        return {"value": result[name], "at_mm": tuple(result["at"])}

    gap, flush = ([worst(name, way) for way in (-1, 1)] for name in asked)
    smooth = _smoothness(line)
    kinks, corners = [], []
    for kink in smooth["kinks"]:
        (corners if kink[0] >= CORNER_DEGREES else kinks).append(kink)
    dents, bends, curves = [], [], []
    for dent, no_wall in zip(smooth["dents"], smooth["no_wall"], strict=True):
        own = bends if dent[2] >= CORNER_DEGREES else dents if dent[1] < DENT_LENGTH_MM else curves
        own.append((*dent, no_wall))
    deepest = max(dents, key=lambda dent: dent[0], default=None)
    sharpest = max(kinks, key=lambda kink: kink[0], default=None)
    faults = []

    def fault(kind, count, value, limit, at):
        if count:
            faults.append(
                {
                    "kind": kind,
                    "count": count,
                    "value": value,
                    "limit": limit,
                    "at_mm": tuple(at),
                }
            )

    if overlap["overlap_mm3"] > 0:
        box = overlap["overlap_bounds"]
        middle = [(a + b) / 2 for a, b in zip(box["minimum_mm"], box["maximum_mm"], strict=True)]
        fault("overlap", 1, overlap["overlap_mm3"], 0, middle)
    for kind in ("no_wall", "no_neighbour", "in_round", "no_skin"):
        at = [one["at"] for one in found if one.get("fault") == kind]
        if kind == "no_skin":
            at += [one["at_mm"] for one in missing]
        if at:
            fault(kind, len(at), len(at), 0, at[0])
    gaps = [one["gap"] for one in found if "gap" in one]
    if gaps and rule.gap_mm is not None:
        low, high = (rule.gap_mm + way * rule.gap_tolerance_mm for way in (-1, 1))
        if gap[0]["value"] < low:
            count = max(1, sum(value < low for value in gaps))
            fault("gap_too_small", count, gap[0]["value"], low, gap[0]["at_mm"])
        if gap[1]["value"] > high:
            count = max(1, sum(value > high for value in gaps))
            fault("gap_too_large", count, gap[1]["value"], high, gap[1]["at_mm"])
    if flush[0] and rule.flush_tolerance_mm is not None:
        limit = rule.flush_tolerance_mm
        most = max(flush, key=lambda place: abs(place["value"]))
        if abs(most["value"]) > limit:
            count = max(1, sum(abs(one.get("flush", 0)) > limit for one in found))
            fault("not_flush", count, most["value"], limit, most["at_mm"])
    if deepest and deepest[0] > DENT_MM:
        fault("dent", sum(d[0] > DENT_MM for d in dents), deepest[0], DENT_MM, deepest[3])
    if smooth["uneven"]:
        value, at = max(smooth["uneven"], key=lambda place: place[0])
        fault("uneven_round", len(smooth["uneven"]), value, UNEVEN_MM, at)
    if sharpest and sharpest[0] > KINK_DEGREES:
        count = sum(kink[0] > KINK_DEGREES for kink in kinks)
        fault("kink", count, sharpest[0], KINK_DEGREES, sharpest[1])
    for kind, seen, wanted in (
        ("corners", corners, rule.corners),
        ("inward_bends", bends, rule.inward_bends),
    ):
        if len(seen) != wanted:
            at = seen[0][1 if kind == "corners" else 3] if seen else line.frame(0, 0)[0]
            fault(kind, abs(len(seen) - wanted), len(seen), wanted, at)
    unread = smooth["unread"]
    if missing:
        unread = [
            *unread,
            {
                "reason": "unclear",
                "at_mm": missing[0]["at_mm"],
                "length_mm": _length(line.missing),
                "points": len(missing),
            },
        ]
    measured = {
        "length_mm": sum(line.lengths),
        "points": len(places) + len(missing),
        "spacing_mm": spacing,
        "gap_smallest": gap[0],
        "gap_largest": gap[1],
        "gap_mean_mm": sum(gaps) / len(gaps) if gaps else None,
        "flush_lowest": flush[0],
        "flush_highest": flush[1],
        "deepest_dent": deepest and {"value": deepest[0], "at_mm": tuple(deepest[3])},
        "sharpest_kink": sharpest and {"value": sharpest[0], "at_mm": tuple(sharpest[1])},
        "corners": len(corners),
        "inward_bends": len(bends),
        "round_mm": smooth["round"],
        "round_unread_mm": sum(one["length_mm"] for one in unread),
        "faults": faults,
    }
    read = measured["length_mm"]
    return {
        "line": measured,
        "outline": {
            "read_mm": read,
            "expected_mm": read + _length(line.missing),
            "share": read / (read + _length(line.missing)),
        },
        "places": [
            {
                "at_mm": tuple(one["at"]),
                "length_mm": 2 * half * line.lengths[index],
                "gap_mm": one.get("gap"),
                "flush_mm": one.get("flush"),
                "slope_degrees": one.get("slope"),
                "up": tuple(one["up"]),
                "out": tuple(one["out"]),
                "middle_mm": tuple(one["middle"]) if "middle" in one else None,
                "fault": one.get("fault"),
            }
            for one, (index, _, half) in zip(found, places, strict=True)
        ]
        + [
            {
                **one,
                "gap_mm": None,
                "flush_mm": None,
                "slope_degrees": None,
                "up": None,
                "out": None,
                "middle_mm": None,
                "fault": "no_skin",
            }
            for one in missing
        ],
        "kinks": [
            {"value": value, "at_mm": tuple(at), "kind": kind}
            for kind, group in (("kink", kinks), ("corner", corners))
            for value, at in group
        ],
        "dents": [
            {
                "value": depth,
                "at_mm": tuple(at),
                "length_mm": length,
                "turn_degrees": turn,
                "turn_within_300_degrees": tight,
                "kind": kind,
                "no_wall": no_wall,
            }
            for kind, group in (("dent", dents), ("inward_bend", bends), ("long_curve", curves))
            for depth, length, turn, at, tight, no_wall in group
        ],
        "rounds": [
            {"value": value, "at_mm": tuple(at), "kind": "uneven_round"}
            for value, at in smooth["uneven"]
        ],
        "unread_rounds": unread,
    }


def _load(path: Path, part, rules=()) -> tuple[list[Solid], list[list]]:
    shape = import_brep(path)
    kernel.compare(part.measured.model_dump(), kernel.measure(shape))
    place = kernel.location(part.placement)
    chosen = [_chosen_faces(shape.solids(), rule.faces_b) if rule else [] for rule in rules]
    return (
        list(shape.moved(place).solids()),
        [[face.moved(place) for face in faces] for faces in chosen],
    )


def measure(request, path_a: Path, path_b: Path) -> dict:
    seam = request.seam
    first, _ = _load(path_a, request.a)
    second, (faces, skin) = _load(path_b, request.b, (seam, request.line))
    result = measure_solids(first, second)
    if seam:
        result["seam"] = measure_seam(faces, first, seam.limit_mm, result["overlap_mm3"] > 0)
    if request.line:
        result["line"] = measure_line(skin, first, second, request.line, result)
    return {"kernel": kernel._kernel_version(), "result": result}
