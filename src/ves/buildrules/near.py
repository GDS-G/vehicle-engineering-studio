"""Whether two parts are certainly apart. Much quicker than asking the kernel for what they share.

Both surfaces are covered with triangles. A pair of triangles is apart if the balls around them
are, or if one lies wholly on one side of the plane of the other. What stays unclear is cut in half,
until nothing is left (the surfaces are apart) or the triangles are small (the kernel has to look).
"""

from __future__ import annotations

import math

DEFLECTION = 0.1  # How far the kernel is asked to keep the triangles off the surface, in mm.
SPARE = 0.2  # Added to how far they really are.
LARGEST = 12.8  # Radius of the ball around a triangle at the start, in mm.
SMALLEST = 0.8  # The same at which two triangles count as near.
MOST = 2_000_000  # Triangles of one part, and pairs at one time.
AREA = 0.98  # Share of a face that its triangles cover.
ROUND = 20.0  # Small rounds lose more, in mm2.
BETWEEN = 1.5  # The largest distance can lie beside the measured places.


def triangles(shape):
    """The surface as an array of triangles, and for each how far its face lies off them at most.

    None if they do not cover each face, or if that distance is not known everywhere.
    """
    import numpy

    found = covered(shape)
    return found if found is not None and numpy.isfinite(found[1]).all() else None


def covered(shape):
    """As `triangles`, but where the distance of a face is not known it is infinite.

    The kernel does not keep to the distance it is asked for, above all on free surfaces, so it is
    measured. Seen from outside the metal the corners of a triangle run against the clock. None if
    a face has no triangles.
    """
    import numpy
    from build123d import Shape
    from OCP.BRep import BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.TopLoc import TopLoc_Location

    # On a copy: a mesh that stays on the part would change its box and other measurements.
    shape = Shape.cast(BRepBuilderAPI_Copy(shape.wrapped, True, False).Shape())
    BRepMesh_IncrementalMesh(shape.wrapped, DEFLECTION, False, 0.5, True)
    found, off = [], []
    for face in shape.faces():
        place = TopLoc_Location()
        mesh = BRep_Tool.Triangulation_s(face.wrapped, place)
        if mesh is None or not mesh.NbTriangles():
            return None
        move = place.Transformation()
        nodes = [mesh.Node(i + 1).Transformed(move) for i in range(mesh.NbNodes())]
        nodes = numpy.array([(p.X(), p.Y(), p.Z()) for p in nodes])
        corners = [mesh.Triangle(i + 1).Get() for i in range(mesh.NbTriangles())]
        corners = numpy.array(corners) - 1
        if (face.wrapped.Orientation() == TopAbs_REVERSED) != move.IsNegative():
            corners = corners[:, ::-1]
        found.append(nodes[corners])
        whole = numpy.linalg.norm(_across(found[-1]), axis=1).sum() / 2 >= AREA * face.area - ROUND
        far = (None,)
        if whole:
            far = _off_face(face, mesh, nodes, corners), _off_edges(face, mesh, place, nodes)
        most = math.inf if None in far else max(DEFLECTION, BETWEEN * max(far))
        off.append(numpy.full(len(corners), most))
    return (numpy.concatenate(found), numpy.concatenate(off)) if found else None


def _spans(shape, along: str = ""):
    """The ends of the pieces of which a curve or surface is made, and how much one can bend.

    Between two knots a surface is one smooth piece. Beside wide pieces there can be narrow ones
    that the mesher does not see, so the measured places have to follow the pieces. None for kinds
    whose pieces are not known. The knots are read one by one: `Intervals` of the kernel names none
    from degree 5 on.
    """
    import numpy

    kind = shape.GetType().name.split("_")[1]
    ends = [getattr(shape, f"{end}{along}Parameter")() for end in ("First", "Last")]
    if kind in ("BezierSurface", "BezierCurve"):
        return numpy.array(ends), getattr(shape, f"{along}Degree")()
    if kind in ("BSplineSurface", "BSplineCurve"):
        own = shape.BSpline()
        count = getattr(own, f"Nb{along}Knots")()
        knots = numpy.array([getattr(own, f"{along}Knot")(i + 1) for i in range(count)])
        if getattr(own, f"Is{along}Periodic")():
            around = knots[-1] - knots[0]
            turns = range(
                math.floor((ends[0] - knots[0]) / around),
                math.floor((ends[1] - knots[0]) / around) + 1,
            )
            knots = numpy.unique(numpy.concatenate([knots + turn * around for turn in turns]))
        return knots, getattr(own, f"{along}Degree" if along else "Degree")()
    if (kind, along) in (("SurfaceOfExtrusion", "U"), ("SurfaceOfRevolution", "V")):
        return _spans(shape.BasisCurve())
    if kind == "OffsetSurface":
        return _spans(shape.BasisSurface(), along)
    if kind.startswith("Other") or kind == "OffsetCurve":
        return None
    return numpy.array(ends), 3  # Straight or round.


def _off_face(face, mesh, nodes, corners) -> float | None:
    """How far the surface lies off its triangles, in each piece of the surface.

    Each triangle is cut along the borders of the pieces, and a few times between them. Of each
    part the middle and the middles of its sides are measured. None if that takes too many.
    """
    import numpy
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane

    surface = BRepAdaptor_Surface(face.wrapped)
    if surface.GetType() == GeomAbs_Plane:
        return 0.0
    if not mesh.HasUVNodes():
        return None
    flat = [mesh.UVNode(i + 1) for i in range(mesh.NbNodes())]
    flat = numpy.array([(p.X(), p.Y()) for p in flat])
    flat, ends_at, corners = _without_poles(face, nodes, corners, flat)
    whole = numpy.arange(len(corners))
    # Where the corners of a part lie in its triangle, as shares of the triangle's corners.
    shares = numpy.broadcast_to(numpy.eye(3), (len(corners), 3, 3))
    for axis, along in enumerate("UV"):
        pieces = _spans(surface, along)
        if pieces is None:
            return None
        ends, degree = pieces
        steps = numpy.arange(max(2, degree)) / max(2, degree)
        lines = (ends[:-1, None] + numpy.diff(ends)[:, None] * steps).ravel()
        cut = _cut(flat[:, :, axis], whole, shares, lines)
        if cut is None:
            return None
        whole, shares = cut
    places = numpy.array([[1, 1, 1], [1.5, 1.5, 0], [0, 1.5, 1.5], [1.5, 0, 1.5]]) / 3
    uncut = (shares == numpy.eye(3)).all((1, 2))
    most = 0.0
    # The corners that a cut has made are no nodes, so the surface can lie off them too.
    for own, looked in ((uncut, places), (~uncut, numpy.concatenate((places, numpy.eye(3))))):
        at = looked @ shares[own]
        spots, there = at @ nodes[ends_at[whole[own]]], at @ flat[whole[own]]
        most = max(most, _measured(surface, nodes[corners[whole[own]]], spots, there))
    return most


def _without_poles(face, nodes, corners, flat):
    """The triangles on the flat sheet of the surface, their nodes, and the triangles in space.

    A whole side of the sheet can be one point, as at the pole of a ball. A triangle that ends
    there covers four corners of the sheet, so it becomes two.
    """
    import numpy
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve2d, BRepAdaptor_Surface
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    flat, ends_at, surface = flat[corners], corners, BRepAdaptor_Surface(face.wrapped)
    found = TopExp_Explorer(face.wrapped, TopAbs_EDGE)  # `face.edges()` leaves such a side out.
    while found.More():
        edge = TopoDS.Edge(found.Current())
        found.Next()
        if not BRep_Tool.Degenerated_s(edge):
            continue
        side = BRepAdaptor_Curve2d(edge, face.wrapped)
        ends = [side.Value(t) for t in (side.FirstParameter(), side.LastParameter())]
        free = 0 if abs(ends[0].X() - ends[1].X()) > abs(ends[0].Y() - ends[1].Y()) else 1
        fixed = ends[0].Y() if free == 0 else ends[0].X()
        pole = surface.Value(ends[0].X(), ends[0].Y())
        pole = numpy.array((pole.X(), pole.Y(), pole.Z()))
        there = numpy.linalg.norm(nodes[ends_at] - pole, axis=2) < 1e-6
        there &= abs(flat[:, :, 1 - free] - fixed) < 1e-6
        keep = there.sum(1) < 2  # The others are only a line.
        flat, ends_at, corners, there = flat[keep], ends_at[keep], corners[keep], there[keep]
        own = numpy.flatnonzero(there.any(1))
        turn = (there[own].argmax(1)[:, None] + numpy.arange(3)) % 3  # The pole comes first.
        sheet = numpy.take_along_axis(flat[own], turn[:, :, None], 1)
        nodes_at = numpy.take_along_axis(ends_at[own], turn, 1)
        sheet[:, 0, free] = sheet[:, 1, free]
        other = sheet[:, [0, 0, 2]]
        other[:, 1, free] = sheet[:, 2, free]
        rest = ~there.any(1)
        flat = numpy.concatenate((flat[rest], sheet, other))
        ends_at = numpy.concatenate((ends_at[rest], nodes_at, nodes_at[:, [0, 0, 2]]))
        corners = numpy.concatenate((corners[rest], corners[own], corners[own]))
    return flat, ends_at, corners


def _cut(places, whole, shares, lines):
    """Cuts parts of triangles until none lies on both sides of a line, or None if too many.

    `places` are the corners of the whole triangles on the axis that the lines cross.
    """
    import numpy

    slip = 1e-9 * max(1.0, float(numpy.ptp(lines)))
    done, count = [], 0
    while len(whole):
        at = numpy.einsum("ijk,ik->ij", shares, places[whole])
        start = numpy.searchsorted(lines, at.min(1) + slip, "right")
        stop = numpy.searchsorted(lines, at.max(1) - slip, "left")
        ready = start >= stop
        done.append((whole[ready], shares[ready]))
        count += len(done[-1][0])
        whole, shares, at = whole[~ready], shares[~ready], at[~ready]
        if count + 3 * len(whole) > MOST:
            return None
        line = lines[((start + stop) // 2)[~ready]]
        order = at.argsort(1)
        low, middle, high = numpy.take_along_axis(shares, order[:, :, None], 1).transpose(1, 0, 2)
        at = numpy.take_along_axis(at, order, 1)
        across = low + ((line - at[:, 0]) / (at[:, 2] - at[:, 0]))[:, None] * (high - low)
        # The corner that is alone on its side of the line, and the one beyond the line.
        first = line < at[:, 1]
        alone, beyond = (numpy.where(first[:, None], *two) for two in ((low, high), (high, low)))
        far = numpy.where(first, at[:, 0], at[:, 2])
        share = (line - far) / numpy.where(at[:, 1] == far, 1, at[:, 1] - far)
        second = alone + share[:, None] * (middle - alone)
        parts = (alone, across, second), (second, across, beyond), (second, beyond, middle)
        shares = numpy.concatenate([numpy.stack(part, 1) for part in parts])
        whole = numpy.tile(whole, 3)
        real = abs(numpy.linalg.det(shares)) > 1e-15
        whole, shares = whole[real], shares[real]
    return numpy.concatenate([w for w, _ in done]), numpy.concatenate([s for _, s in done])


def _measured(surface, tris, spots, at) -> float:
    """The largest way from places of the surface to their triangles, on which the `spots` lie."""
    import numpy

    # Neighbours share most places, so each is asked for once. As complex numbers they sort quickly.
    once, own = numpy.unique((at[..., 0] + 1j * at[..., 1]).round(12), return_inverse=True)
    true = [surface.Value(p.real, p.imag) for p in once.tolist()]
    true = numpy.array([(p.X(), p.Y(), p.Z()) for p in true]).reshape(-1, 3)
    true = true[own.reshape(at.shape[:2])]
    most = numpy.linalg.norm(true - spots, axis=2)
    # Straight down to the triangle is shorter, if one gets there inside it.
    normals = _across(tris)
    size = numpy.einsum("ij,ij->i", normals, normals)
    good = size > 1e-18
    a, b, c = (tris[good][:, None, i] for i in range(3))
    normal, size = normals[good][:, None], size[good][:, None]
    p = true[good]
    first = numpy.einsum("ijk,ijk->ij", numpy.cross(p - a, c - a), normal) / size
    second = numpy.einsum("ijk,ijk->ij", numpy.cross(b - a, p - a), normal) / size
    inside = (first >= 0) & (second >= 0) & (first + second <= 1)
    down = abs(numpy.einsum("ijk,ijk->ij", p - a, normal)) / numpy.sqrt(size)
    most[good] = numpy.where(inside, down, most[good])
    return float(most.max(initial=0.0))


def _off_edges(face, mesh, place, nodes) -> float | None:
    """How far the edges of a face lie off the sides of the triangles along them."""
    import numpy
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Line

    most = 0.0
    for edge in face.edges():
        if BRep_Tool.Degenerated_s(edge.wrapped):
            continue
        curve = BRepAdaptor_Curve(edge.wrapped)
        if curve.GetType() == GeomAbs_Line:
            continue
        line = BRep_Tool.PolygonOnTriangulation_s(edge.wrapped, mesh, place)
        if line is None or not line.HasParameters():
            return None
        count = line.NbNodes()
        ends = nodes[[line.Node(i + 1) - 1 for i in range(count)]]
        nodes_at = numpy.array([line.Parameter(i + 1) for i in range(count)])
        pieces = _spans(curve)
        if pieces is None:
            return None
        knots, degree = pieces
        knots = knots[(knots > nodes_at.min()) & (knots < nodes_at.max())]
        cuts = numpy.unique(numpy.concatenate((nodes_at, knots)))
        steps = (numpy.arange(degree + 1) + 0.5) / (degree + 1)
        at = numpy.concatenate(
            (knots, (cuts[:-1, None] + numpy.diff(cuts)[:, None] * steps).ravel())
        )
        if nodes_at[0] > nodes_at[-1]:
            nodes_at, ends = nodes_at[::-1], ends[::-1]
        own = (numpy.searchsorted(nodes_at, at) - 1).clip(0, count - 2)
        true = [curve.Value(t) for t in at.tolist()]
        true = numpy.array([(p.X(), p.Y(), p.Z()) for p in true]).reshape(-1, 3)
        sides, away = (ends[1:] - ends[:-1])[own], true - ends[own]
        length = numpy.maximum(numpy.einsum("ij,ij->i", sides, sides), 1e-18)
        share = (numpy.einsum("ij,ij->i", away, sides) / length).clip(0, 1)
        far = numpy.linalg.norm(away - share[:, None] * sides, axis=1)
        most = max(most, float(far.max(initial=0.0)))
    return most


def _across(tris):
    import numpy

    return numpy.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])


def _balls(tris):
    import numpy

    middle = tris.mean(1)
    return middle, numpy.linalg.norm(tris - middle[:, None], axis=2).max(1)


def _halved(tris, off, radius: float):
    """Cuts each triangle across its longest edge until its ball is small enough."""
    import numpy

    done, count = [], 0
    while len(tris):
        small = _balls(tris)[1] <= radius
        done.append((tris[small], off[small]))
        count += len(done[-1][0])
        tris, off = tris[~small], numpy.tile(off[~small], 2)
        edges = numpy.linalg.norm(tris - numpy.roll(tris, -1, 1), axis=2)
        turn = (edges.argmax(1)[:, None] + numpy.arange(3)) % 3
        a, b, c = numpy.take_along_axis(tris, turn[:, :, None], 1).transpose(1, 0, 2)
        half = (a + b) / 2
        tris = numpy.concatenate([numpy.stack([a, half, c], 1), numpy.stack([half, b, c], 1)])
        if len(tris) + count > MOST:
            return None
    if not done:
        return tris, off
    return tuple(numpy.concatenate(both) for both in zip(*done, strict=True))


def _close_pairs(a, off_a, b, off_b):
    """Pairs whose balls are near, in portions. Sorted by size, or the largest sets the reach."""
    import numpy
    from scipy.spatial import cKDTree

    sorted_by_size = []
    for tris, off in ((a, off_a), (b, off_b)):
        middle, size = _balls(tris)
        size = size + off
        kind = numpy.ceil(numpy.log2(numpy.maximum(size, SMALLEST / 2))).astype(int)
        groups = [numpy.flatnonzero(kind == k) for k in numpy.unique(kind)]
        sorted_by_size.append([(g, middle[g], size[g], cKDTree(middle[g])) for g in groups])
    for of_a, at_a, size_a, _ in sorted_by_size[0]:
        for of_b, at_b, size_b, tree_b in sorted_by_size[1]:
            reach = size_a.max() + size_b.max() + SPARE
            count = tree_b.query_ball_point(at_a, reach, return_length=True, workers=-1)
            portion = numpy.cumsum(count) // MOST
            for k in numpy.unique(portion[count > 0]):
                own = numpy.flatnonzero((portion == k) & (count > 0))
                near = tree_b.query_ball_point(at_a[own], reach, workers=-1)
                i, j = numpy.repeat(own, count[own]), numpy.concatenate(near).astype(int)
                far = numpy.linalg.norm(at_a[i] - at_b[j], axis=1)
                keep = far <= size_a[i] + size_b[j] + SPARE
                yield of_a[i[keep]], of_b[j[keep]]


def _by_planes(own, other, slack):
    """Which pairs may be near by the planes of `own`, and which certainly are."""
    import numpy

    normals = _across(own)
    size = numpy.linalg.norm(normals, axis=1)
    flat = size < 1e-9  # Such a triangle has no plane.
    normals /= numpy.maximum(size, 1e-9)[:, None]
    heights = numpy.einsum("ijk,ik->ij", other - own[:, :1], normals)
    unclear = flat | ((heights.min(1) <= slack) & (heights.max(1) >= -slack))
    point = other.mean(1)
    above = ~flat & (abs(heights.mean(1)) <= slack)
    for k in range(3):
        edge = own[:, (k + 1) % 3] - own[:, k]
        side = numpy.einsum("ij,ij->i", numpy.cross(edge, point - own[:, k]), normals)
        above &= side >= 0
    return unclear, above


def surfaces_apart(one, two) -> bool:
    """True only if no point of one surface is near the other. Both as `triangles` gives them."""
    import numpy

    (a, off_a), (b, off_b) = one, two
    radius = LARGEST
    while radius >= SMALLEST:
        for _ in range(2):  # What lies outside the box of the other part cannot be near it.
            far = off_b.max() + SPARE + off_a[:, None]
            low, high = b.min((0, 1)) - far, b.max((0, 1)) + far
            keep = ((a.max(1) >= low) & (a.min(1) <= high)).all(1)
            a, off_a, b, off_b = b, off_b, a[keep], off_a[keep]
            if not len(b):
                return True
        cut = _halved(a, off_a, radius), _halved(b, off_b, radius)
        if None in cut:
            return False
        (a, off_a), (b, off_b) = cut
        left_a, left_b = numpy.zeros(len(a), bool), numpy.zeros(len(b), bool)
        for i, j in _close_pairs(a, off_a, b, off_b):
            for turn in (False, True):
                own, other = (b[j], a[i]) if turn else (a[i], b[j])
                unclear, near = _by_planes(own, other, off_a[i] + off_b[j] + SPARE)
                if near.any():
                    return False
                i, j = i[unclear], j[unclear]
            left_a[i] = left_b[j] = True
        a, off_a, b, off_b = a[left_a], off_a[left_a], b[left_b], off_b[left_b]
        if not len(a):
            return True
        radius /= 2
    return False
