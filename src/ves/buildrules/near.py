"""Whether two parts are certainly apart. Much quicker than asking the kernel for what they share.

Both surfaces are covered with triangles. A pair of triangles is apart if the balls around them
are, or if one lies wholly on one side of the plane of the other. What stays unclear is cut in half,
until nothing is left (the surfaces are apart) or the triangles are small (the kernel has to look).
"""

from __future__ import annotations

DEFLECTION = 0.1  # How far the kernel is asked to keep the triangles off the surface, in mm.
SPARE = 0.2  # Added to how far they really are.
LARGEST = 12.8  # Radius of the ball around a triangle at the start, in mm.
SMALLEST = 0.8  # The same at which two triangles count as near.
MOST = 2_000_000  # Triangles of one part, and pairs at one time.
AREA, ROUND = (
    0.98,
    20.0,
)  # Share of a face that its triangles cover. Small rounds lose more, in mm2.
BETWEEN = 1.5  # The largest distance can lie beside the measured places.


def triangles(shape):
    """The surface as an array of triangles, and how far they lie off it at most.

    None if they do not cover each face. The kernel does not keep to the distance it is asked for,
    above all on free surfaces, so it is measured.
    """
    import numpy
    from build123d import Shape
    from OCP.BRep import BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopLoc import TopLoc_Location

    # On a copy: a mesh that stays on the part would change its box and other measurements.
    shape = Shape.cast(BRepBuilderAPI_Copy(shape.wrapped, True, False).Shape())
    BRepMesh_IncrementalMesh(shape.wrapped, DEFLECTION, False, 0.5, True)
    found, off = [], DEFLECTION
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
        found.append(nodes[corners])
        if numpy.linalg.norm(_across(found[-1]), axis=1).sum() / 2 < AREA * face.area - ROUND:
            return None
        far = _off_face(face, mesh, nodes, corners)
        if far is None:
            return None
        off = max(off, BETWEEN * far, BETWEEN * _off_edges(face, mesh, place, nodes))
    return (numpy.concatenate(found), off) if found else None


def _off_face(face, mesh, nodes, corners) -> float | None:
    """How far the surface lies off its triangles, in the middle of each and of its sides."""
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
    normals = _across(nodes[corners])
    size = numpy.linalg.norm(normals, axis=1)
    corners, normals = corners[size > 1e-9], normals[size > 1e-9] / size[size > 1e-9, None]
    most = 0.0
    for chosen in ((0, 1, 2), (0, 1), (1, 2), (2, 0)):
        own = corners[:, chosen]
        true = [surface.Value(u, v) for u, v in flat[own].mean(1).tolist()]
        true = numpy.array([(p.X(), p.Y(), p.Z()) for p in true]).reshape(-1, 3)
        away = numpy.einsum("ij,ij->i", true - nodes[own].mean(1), normals)
        most = max(most, float(abs(away).max(initial=0.0)))
    return most


def _off_edges(face, mesh, place, nodes) -> float:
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
        line = BRep_Tool.PolygonOnTriangulation_s(edge.wrapped, mesh, place)
        if curve.GetType() == GeomAbs_Line or line is None or not line.HasParameters():
            continue
        count = line.NbNodes()
        ends = nodes[[line.Node(i + 1) - 1 for i in range(count)]]
        at = numpy.array([line.Parameter(i + 1) for i in range(count)])
        true = [curve.Value(t) for t in ((at[:-1] + at[1:]) / 2).tolist()]
        true = numpy.array([(p.X(), p.Y(), p.Z()) for p in true]).reshape(-1, 3)
        sides, away = ends[1:] - ends[:-1], true - ends[:-1]
        length = numpy.maximum(numpy.linalg.norm(sides, axis=1), 1e-9)
        far = numpy.linalg.norm(numpy.cross(away, sides), axis=1) / length
        most = max(most, float(far.max(initial=0.0)))
    return most


def _across(tris):
    import numpy

    return numpy.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])


def _balls(tris):
    import numpy

    middle = tris.mean(1)
    return middle, numpy.linalg.norm(tris - middle[:, None], axis=2).max(1)


def _halved(tris, radius: float):
    """Cuts each triangle across its longest edge until its ball is small enough."""
    import numpy

    done, count = [], 0
    while len(tris):
        small = _balls(tris)[1] <= radius
        done.append(tris[small])
        count += len(done[-1])
        tris = tris[~small]
        edges = numpy.linalg.norm(tris - numpy.roll(tris, -1, 1), axis=2)
        turn = (edges.argmax(1)[:, None] + numpy.arange(3)) % 3
        a, b, c = numpy.take_along_axis(tris, turn[:, :, None], 1).transpose(1, 0, 2)
        half = (a + b) / 2
        tris = numpy.concatenate([numpy.stack([a, half, c], 1), numpy.stack([half, b, c], 1)])
        if len(tris) + count > MOST:
            return None
    return numpy.concatenate(done) if done else tris


def _close_pairs(a, b, slack: float):
    """Pairs whose balls are near, in portions. Sorted by size, or the largest sets the reach."""
    import numpy
    from scipy.spatial import cKDTree

    sorted_by_size = []
    for tris in (a, b):
        middle, size = _balls(tris)
        kind = numpy.ceil(numpy.log2(numpy.maximum(size, SMALLEST / 2))).astype(int)
        groups = [numpy.flatnonzero(kind == k) for k in numpy.unique(kind)]
        sorted_by_size.append([(g, middle[g], size[g], cKDTree(middle[g])) for g in groups])
    for of_a, at_a, size_a, _ in sorted_by_size[0]:
        for of_b, at_b, size_b, tree_b in sorted_by_size[1]:
            reach = size_a.max() + size_b.max() + slack
            count = tree_b.query_ball_point(at_a, reach, return_length=True, workers=-1)
            portion = numpy.cumsum(count) // MOST
            for k in numpy.unique(portion[count > 0]):
                own = numpy.flatnonzero((portion == k) & (count > 0))
                near = tree_b.query_ball_point(at_a[own], reach, workers=-1)
                i, j = numpy.repeat(own, count[own]), numpy.concatenate(near).astype(int)
                far = numpy.linalg.norm(at_a[i] - at_b[j], axis=1)
                keep = far <= size_a[i] + size_b[j] + slack
                yield of_a[i[keep]], of_b[j[keep]]


def _by_planes(own, other, slack: float):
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
    slack = off_a + off_b + SPARE
    radius = LARGEST
    while radius >= SMALLEST:
        for _ in range(2):  # What lies outside the box of the other part cannot be near it.
            low, high = b.min((0, 1)) - slack, b.max((0, 1)) + slack
            a, b = b, a[((a.max(1) >= low) & (a.min(1) <= high)).all(1)]
            if not len(b):
                return True
        a, b = _halved(a, radius), _halved(b, radius)
        if a is None or b is None:
            return False
        left_a, left_b = numpy.zeros(len(a), bool), numpy.zeros(len(b), bool)
        for i, j in _close_pairs(a, b, slack):
            for turn in (False, True):
                own, other = (b[j], a[i]) if turn else (a[i], b[j])
                unclear, near = _by_planes(own, other, slack)
                if near.any():
                    return False
                i, j = i[unclear], j[unclear]
            left_a[i] = left_b[j] = True
        a, b = a[left_a], b[left_b]
        if not len(a):
            return True
        radius /= 2
    return False
