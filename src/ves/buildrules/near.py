"""Whether two parts are certainly apart. Much quicker than asking the kernel for what they share.

Both surfaces are covered with triangles. A pair of triangles is apart if the balls around them
are, or if one lies wholly on one side of the plane of the other. What stays unclear is cut in half,
until nothing is left (the surfaces are apart) or the triangles are small (the kernel has to look).
"""

from __future__ import annotations

import math

DEFLECTION = 0.1  # How far the kernel is asked to keep the triangles off the surface, in mm.
FINER = (0.05, 0.03, 0.01)  # The same for a face alone that has no triangles, one after another.
SPARE = 0.2  # Added to how far they really are.
LARGEST = 12.8  # Radius of the ball around a triangle at the start, in mm.
NEAR = 3.2  # The same for the question how much an overlap can hide.
FINE = 0.5  # If it is no more than this, in mm, one need not look closer.
SMALLEST = 0.8  # The same at which two triangles count as near.
MOST = 2_000_000  # Triangles of one part, and pairs at one time.
PORTION = 200_000  # Parts of triangles measured at one time, so that it fits in the memory.
FAR_OFF = 16.0  # A distance so many times the size of the pieces needs no smaller ones.
CLOSE = 0.5  # A triangle further off than this is replaced by small balls, in mm.
BALL = 0.5  # Width of the pieces of a surface that get a ball each, in mm. Wider if too many.
BALLS = 150_000  # The most of them on one face.
BETWEEN = 1.5  # The largest distance can lie beside the measured places.


def triangles(shape):
    """The first of `both_views`: what surely holds the surface."""
    views = both_views(shape)
    return views and views[0]


def both_views(shape):
    """The surface as arrays of triangles, and for each how far the surface lies off it at most.

    The kernel does not keep to the distance it is asked for, above all on free surfaces, so it is
    measured. Seen from outside the metal the corners of a triangle run against the clock. None if
    there is no face. Two answers, because there are two questions:

    - Is the surface somewhere? Where a triangle is far off, or a face has none, small balls that
      surely hold the surface are added: triangles without a size, with the radius as distance.
    - What do lines through the triangles miss? They do not see the balls. So a triangle keeps its
      whole distance here, also at a place where the surface is near it: an overlap that starts
      there can go deeper beside it. What lies in a hole counts with the size of the hole.
    """
    import numpy
    from build123d import Shape
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepMesh import BRepMesh_IncrementalMesh

    # On a copy: a mesh that stays on the part would change its box and other measurements.
    shape = Shape.cast(BRepBuilderAPI_Copy(shape.wrapped, True, False).Shape())
    BRepMesh_IncrementalMesh(shape.wrapped, DEFLECTION, False, 0.5, True)
    held, seen = [], []
    for face in shape.faces():
        got = _mesh_of(face)
        for finer in FINER:  # At times the kernel leaves a face out, or a part of it.
            if got and got[-1]:
                break
            alone = Shape.cast(BRepBuilderAPI_Copy(face.wrapped, True, False).Shape())
            BRepMesh_IncrementalMesh(alone.wrapped, finer, False, 0.5, True)
            if (again := _mesh_of(alone)) and (again[-1] or not got):
                face, got = alone, again
        for views, view in zip((held, seen), _views_of(face, got), strict=True):
            views += view
    if not held:
        return None
    return tuple(
        tuple(numpy.concatenate(kind) for kind in zip(*views, strict=True))
        for views in (held, seen)
    )


def _views_of(face, got):
    """Both answers for one face, each as a list of triangles with their distances."""
    import numpy

    if not got:
        middle, radius, _ = _balls_around(face)
        ball = [(_dots(middle), radius)]
        return ball, [(_dots(middle[:1]), numpy.full(1, _width(face)))]
    mesh, place, nodes, corners, whole = got
    tris = nodes[corners]
    far = BETWEEN * _off_face(face, mesh, nodes, corners)
    edges = BETWEEN * _off_edges(face, mesh, place, nodes, corners)
    if not whole or not numpy.isfinite(edges).all():
        middle, radius, _ = _balls_around(face)
        plain = numpy.full(len(tris), DEFLECTION)
        missed = numpy.maximum(plain, numpy.where(numpy.isfinite(far), far, _width(face)))
        dots, size = _in_holes(tris, middle, radius, _width(face))
        return [(tris, plain), (_dots(middle), radius)], [(tris, missed), (_dots(dots), size)]
    near = numpy.maximum(DEFLECTION, edges)
    unclear, missed = far > CLOSE, numpy.maximum(near, far)
    if not unclear.any():
        return [(tris, missed)], [(tris, missed)]
    sheet = None
    if mesh.HasUVNodes() and edges.max() <= BALL and not _has_pole(face):
        flat = [mesh.UVNode(i + 1) for i in range(mesh.NbNodes())]
        sheet = numpy.array([(p.X(), p.Y()) for p in flat])[corners[unclear]]
    middle, radius, bound = _balls_around(face, sheet, tris[unclear])
    if bound is not None:
        missed[unclear] = numpy.minimum(missed[unclear], numpy.maximum(near[unclear], bound))
    missed[~numpy.isfinite(missed)] = _width(face)
    if radius.max() >= missed[unclear].max():
        return [(tris, missed)], [(tris, missed)]  # The triangles know more than the balls.
    near[~unclear] = missed[~unclear]
    return [(tris, near), (_dots(middle), radius)], [(tris, missed)]


def _has_pole(face) -> bool:
    """Whether a side of the sheet is one point. A triangle there covers more than its corners."""
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    found = TopExp_Explorer(face.wrapped, TopAbs_EDGE)
    while found.More():
        if BRep_Tool.Degenerated_s(TopoDS.Edge(found.Current())):
            return True
        found.Next()
    return False


def _dots(middle):
    import numpy

    return numpy.repeat(middle[:, None], 3, 1)


def _width(face) -> float:
    box = _face_box(face)
    return float(((box[1] - box[0]) ** 2).sum() ** 0.5)


def box_of(shape):
    """Low and high corner of a box that is proven to hold all faces of a shape.

    The boxes of the kernel are not: the tight one at times cuts off a bump, the other the side of
    a tilted ring. Where nothing is proven it is endless, so it costs time but hides nothing.
    Both boxes of the kernel are added all the same, in case of a slip in the code of the proof.
    """
    import numpy
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    corners = [_face_box(face) for face in shape.faces()]
    if not corners:
        return numpy.full(3, -math.inf), numpy.full(3, math.inf)
    for add in (BRepBndLib.Add_s, BRepBndLib.AddOptimal_s):
        box = Bnd_Box()
        add(shape.wrapped, box, True)
        if not box.IsVoid():
            ends = box.CornerMin(), box.CornerMax()
            corners.append([numpy.array((p.X(), p.Y(), p.Z())) for p in ends])
    return numpy.min([low for low, _ in corners], 0), numpy.max([high for _, high in corners], 0)


def _face_box(face):
    import numpy
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_BSplineSurface, GeomAbs_OffsetSurface

    from ves.cad.kernel import _outer_box

    low, high = (numpy.array(corner, float) for corner in _outer_box([face]))
    if numpy.isfinite((low, high)).all():
        return low, high
    surface, more = BRepAdaptor_Surface(face.wrapped), 0.0
    if surface.GetType() == GeomAbs_OffsetSurface:  # No place is further from the one below it.
        surface, more = surface.BasisSurface(), abs(surface.OffsetValue())
        if surface.GetType() != GeomAbs_BSplineSurface:
            return low, high
    else:
        surface = _as_spline(face, surface)
        if surface is None:
            return low, high
    own = surface.BSpline()  # It lies in the hull of its poles, as long as no weight is negative.
    rows, columns = (range(1, getattr(own, f"Nb{along}Poles")() + 1) for along in "UV")
    if min(own.Weight(i, j) for i in rows for j in columns) <= 0:
        return low, high
    poles = [own.Pole(i, j) for i in rows for j in columns]
    poles = numpy.array([(p.X(), p.Y(), p.Z()) for p in poles])
    slack = more + 1e-3 + BRep_Tool.Tolerance_s(face.wrapped)
    return poles.min(0) - slack, poles.max(0) + slack


def _in_holes(tris, middle, radius, width: float):
    """For balls around a face with holes in its triangles: how far from a triangle one can be.

    Each ball in a hole, and beside one, counts with the largest such distance: what comes in
    through the hole near its border can fill all of it.
    """
    import numpy
    from scipy.spatial import cKDTree

    pieces = _halved(tris, numpy.zeros(len(tris)), 1.5)
    if pieces is None:
        return middle[:1], numpy.full(1, width)
    pieces = pieces[0]
    some = min(16, len(pieces))
    _, beside = cKDTree(pieces.mean(1)).query(middle, some)
    beside = beside.reshape(len(middle), some)
    far = numpy.full(len(middle), math.inf)
    for k in range(some):
        far = numpy.minimum(far, _to_triangles(middle, pieces[beside[:, k]]))
    hole, size = far > CLOSE, far + radius
    if not hole.any():
        return middle, size
    away, _ = cKDTree(middle[hole]).query(middle)
    beside = away <= 4 * CLOSE + 2 * radius.max()
    size[beside] = largest = size[hole].max()
    # So many balls of that size are not needed: a few further apart, and larger by as much.
    step = largest / 2
    _, first = numpy.unique((middle[beside] / step).round(), axis=0, return_index=True)
    few = middle[beside][first]
    size = numpy.concatenate((size[~beside], numpy.full(len(few), largest + step * 3**0.5)))
    return numpy.concatenate((middle[~beside], few)), size


def _to_triangles(points, tris):
    """The distance of each point from the triangle with the same number."""
    import numpy

    far = numpy.full(len(points), math.inf)
    for k in range(3):
        start, side = tris[:, k], tris[:, (k + 1) % 3] - tris[:, k]
        length = numpy.maximum(numpy.einsum("ij,ij->i", side, side), 1e-18)
        share = (numpy.einsum("ij,ij->i", points - start, side) / length).clip(0, 1)
        far = numpy.minimum(far, numpy.linalg.norm(points - start - share[:, None] * side, axis=1))
    normal = _across(tris)
    size = numpy.linalg.norm(normal, axis=1)
    over = size > 1e-9
    for k in range(3):
        side = tris[:, (k + 1) % 3] - tris[:, k]
        turned = numpy.einsum("ij,ij->i", numpy.cross(side, points - tris[:, k]), normal)
        over &= turned >= 0
    down = abs(numpy.einsum("ij,ij->i", points - tris[:, 0], normal)) / numpy.maximum(size, 1e-9)
    return numpy.where(over, down, far)


def _mesh_of(face):
    """The mesh, its place, nodes and corners, and whether it covers the face. None without one."""
    import numpy
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.TopLoc import TopLoc_Location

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
    return mesh, place, nodes, corners, _covers(face, mesh, place, corners)


def _covers(face, mesh, place, corners) -> bool:
    """Whether the triangles cover the face without a hole.

    Neighbours run along their common side in opposite ways. So they do if only the sides along
    the edges of the face are left over, each once. That also tells two triangles on top of each
    other from two neighbours. How much area they have says less: a narrow strip with a curved
    edge always loses some.
    """
    import numpy
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_EXTERNAL, TopAbs_INTERNAL
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    many = mesh.NbNodes()
    sides = numpy.stack([corners, numpy.roll(corners, -1, 1)], 2).reshape(-1, 2)
    names, own = numpy.unique(numpy.sort(sides, 1) @ (many, 1), return_inverse=True)
    left = numpy.bincount(own.ravel(), numpy.where(sides[:, 0] < sides[:, 1], 1, -1), len(names))
    along, inner = [], [numpy.empty(0, int)]
    found = TopExp_Explorer(face.wrapped, TopAbs_EDGE)  # A closed surface has one edge twice.
    while found.More():
        edge = TopoDS.Edge(found.Current())
        found.Next()
        line = BRep_Tool.PolygonOnTriangulation_s(edge, mesh, place)
        if line is None:
            if BRep_Tool.Degenerated_s(edge):
                continue
            return False
        nodes = numpy.array([line.Node(i + 1) - 1 for i in range(line.NbNodes())])
        along.append(numpy.sort(numpy.stack([nodes[1:], nodes[:-1]], 1), 1) @ (many, 1))
        if edge.Orientation() in (TopAbs_INTERNAL, TopAbs_EXTERNAL):
            inner.append(along[-1])
    along = numpy.concatenate(along) if along else numpy.empty(0, int)
    along, times = numpy.unique(along[along // many != along % many], return_counts=True)
    # An edge inside the face, or one that the face uses in both ways, has triangles on both sides.
    border = along[(times == 1) & ~numpy.isin(along, numpy.concatenate(inner))]
    single = numpy.isin(names[left != 0], border).all() and (abs(left) <= 1).all()
    return bool(single and numpy.isin(along, names).all())


def _balls_around(face, sheet=None, tris=None):
    """Middles and radii of balls that surely hold a face, or only what lies under `tris`.

    `sheet` says where these triangles lie on the flat sheet of the surface. Then the third answer
    is how far the surface over each lies off it at most, else None. Each small piece of the
    surface lies within the hull of its own poles, so a ball around them holds it.
    """
    import numpy
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_BSplineSurface

    surface = BRepAdaptor_Surface(face.wrapped)
    if surface.GetType() != GeomAbs_BSplineSurface:
        surface, sheet = _as_spline(face, surface), None  # The sheet of the new one is another.
    made = surface and _balls_on(surface, sheet, tris)
    if made:
        return made
    low, high = _face_box(face)
    if not (abs(low) + abs(high) < math.inf).all():
        raise ValueError("A surface whose size is not known")
    return (low + high)[None] / 2, numpy.linalg.norm(high - low)[None] / 2, None


def _as_spline(face, surface):
    """The same surface made of splines, or None for kinds that this would change a little."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepBuilderAPI import BRepBuilderAPI_NurbsConvert
    from OCP.GeomAbs import GeomAbs_BSplineSurface
    from OCP.TopoDS import TopoDS

    exact = {"Plane", "Cylinder", "Cone", "Sphere", "Torus", "BezierSurface"}
    kind = surface.GetType().name.split("_")[1]
    if kind in ("SurfaceOfExtrusion", "SurfaceOfRevolution"):
        curve = surface.BasisCurve().GetType().name.split("_")[1]
        exact |= {kind} if curve not in ("OffsetCurve", "OtherCurve") else set()
    if kind not in exact:
        return None
    made = BRepBuilderAPI_NurbsConvert(face.wrapped, True).Shape()
    made = BRepAdaptor_Surface(TopoDS.Face(made))
    return made if made.GetType() == GeomAbs_BSplineSurface else None


def _balls_on(surface, sheet, tris):
    """The balls on a surface of splines. None if its poles cannot be used."""
    import numpy

    own = surface.BSpline()
    if own.IsUPeriodic() or own.IsVPeriodic():
        own, sheet = own.Copy(), None  # The triangles can lie one turn further.
        own.SetUNotPeriodic()
        own.SetVNotPeriodic()
    first = [_first_poles(surface, own, along) for along in "UV"]
    if not first[0] or not first[1]:
        return None
    rows, columns = (range(1, getattr(own, f"Nb{along}Poles")() + 1) for along in "UV")
    if len(rows) * len(columns) > MOST:
        return None
    poles = [[(p.X(), p.Y(), p.Z()) for p in (own.Pole(i, j) for j in columns)] for i in rows]
    weights = numpy.array([[own.Weight(i, j) for j in columns] for i in rows])
    if weights.min() <= 0:
        return None
    poles = numpy.concatenate((numpy.array(poles), weights[:, :, None]), 2)
    poles[:, :, :3] *= weights[:, :, None]
    degrees, knots, ends = (own.UDegree(), own.VDegree()), [], []
    for along, starts, degree in zip("UV", first, degrees, strict=True):
        flat = []
        for i in range(1, getattr(own, f"Nb{along}Knots")() + 1):
            many = getattr(own, f"{along}Multiplicity")(i)
            flat += [getattr(own, f"{along}Knot")(i)] * many
        knots.append(numpy.array(flat))
        starts = numpy.array(starts)
        ends.append((knots[-1][starts + degree], knots[-1][starts + degree + 1]))
    if sheet is not None and len(sheet):
        low, high = sheet.min(1), sheet.max(1)
        outside = [low[:, k].min() < ends[k][0][0] - 1e-9 for k in (0, 1)]
        outside += [high[:, k].max() > ends[k][1][-1] + 1e-9 for k in (0, 1)]
        sheet = None if any(outside) else sheet
    # How wide the pieces between two knots are at most, along U and along V.
    plain = poles[:, :, :3] / poles[:, :, 3:]
    wide = []
    for k, degree in enumerate(degrees):
        steps = numpy.linalg.norm(numpy.diff(plain, axis=k), axis=2).max(1 - k)
        wide.append(numpy.array([steps[i : i + degree].sum() for i in first[k]]))
    size = BALL
    while True:
        cuts = [numpy.maximum(numpy.ceil(w / size), 1).astype(int) for w in wide]
        if cuts[0].sum() * cuts[1].sum() <= 50 * MOST:
            cells = [_cells(ends[k], cuts[k]) for k in (0, 1)]
            asked = numpy.ones([len(c[0]) for c in cells], bool)
            if sheet is not None:
                asked[:] = False
                over = [_under(corners, *(c[1:] for c in cells)) for corners in sheet]
                for u, v in over:
                    asked[u, v] = True
            if asked.sum() <= BALLS or max(c.max() for c in cuts) == 1:
                break
        size *= 1.5
    at = numpy.nonzero(asked)
    turns = [
        _poles_between(knots[k], degrees[k], numpy.array(first[k])[cells[k][0]], *cells[k][1:])
        for k in (0, 1)
    ]
    middles, radii = [], []
    for k in range(0, len(at[0]), 20_000):
        u, v = (axis[k : k + 20_000] for axis in at)
        i, j = (numpy.array(first[n])[cells[n][0][c]] for n, c in ((0, u), (1, v)))
        i, j = (
            start[:, None] + numpy.arange(d + 1) for start, d in ((i, degrees[0]), (j, degrees[1]))
        )
        there = poles[i[:, :, None], j[:, None, :]]
        there = numpy.einsum("nab,nbcx,ndc->nadx", turns[0][u], there, turns[1][v])
        there = (there[..., :3] / there[..., 3:]).reshape(len(u), -1, 3)
        middle = (there.max(1) + there.min(1)) / 2
        middles.append(middle)
        radii.append(numpy.linalg.norm(there - middle[:, None], axis=2).max(1) + 0.001)
    middle, radius, bound = numpy.concatenate(middles), numpy.concatenate(radii), None
    if sheet is not None:
        number = numpy.cumsum(asked.ravel()).reshape(asked.shape) - 1
        bound = numpy.zeros(len(sheet))
        for k, (u, v) in enumerate(over):
            own = number[u, v]
            far = _to_triangles(middle[own], numpy.broadcast_to(tris[k], (len(own), 3, 3)))
            bound[k] = (far + radius[own]).max()
    return middle, radius, bound


def _under(corners, along_u, along_v):
    """The cells of the sheet that a triangle may touch, and one more all around.

    That one is for the sliver between a round edge and its triangles.
    """
    import numpy

    ranges = []
    for k, (start, stop) in enumerate((along_u, along_v)):
        first = numpy.searchsorted(stop, corners[:, k].min() - 1e-9, "left")
        last = numpy.searchsorted(start, corners[:, k].max() + 1e-9, "right")
        ranges.append(numpy.arange(max(first - 1, 0), min(last + 1, len(start))))
    u, v = (grid.ravel() for grid in numpy.meshgrid(*ranges, indexing="ij"))
    low = numpy.stack((along_u[0][numpy.maximum(u - 1, 0)], along_v[0][numpy.maximum(v - 1, 0)]), 1)
    ends = [numpy.minimum(at + 1, len(along[1]) - 1) for at, along in ((u, along_u), (v, along_v))]
    high = numpy.stack((along_u[1][ends[0]], along_v[1][ends[1]]), 1)
    keep = numpy.ones(len(u), bool)
    for k in range(3):  # Away are those that lie wholly beyond one side.
        start, stop, third = (corners[(k + n) % 3] for n in range(3))
        side = stop - start
        across = numpy.array((-side[1], side[0]))
        across = across if across @ (third - start) >= 0 else -across
        best = numpy.where(across > 0, high, low)
        slip = 1e-9 * (1 + abs(across).sum())
        keep &= (best - start) @ across >= -slip
    return u[keep], v[keep]


def _first_poles(surface, own, along: str) -> list[int]:
    """The first pole of each piece between two knots that a face uses. Empty if this is unclear."""
    start, stop = (getattr(surface, f"{end}{along}Parameter")() for end in ("First", "Last"))
    count, degree = getattr(own, f"Nb{along}Knots")(), getattr(own, f"{along}Degree")()
    knots = [getattr(own, f"{along}Knot")(i + 1) for i in range(count)]
    last = getattr(own, f"Nb{along}Poles")() - degree
    pieces, passed = {}, 0
    for i in range(count - 1):
        passed += getattr(own, f"{along}Multiplicity")(i + 1)
        if 0 <= passed - degree - 1 < last:  # Others lie before the surface or behind it.
            pieces[passed - degree - 1] = knots[i], knots[i + 1]
    if not pieces:
        return []
    low, high = min(a for a, _ in pieces.values()), max(b for _, b in pieces.values())
    if start < low - 1e-9 or stop > high + 1e-9:
        # A surface that closes may be used one turn further, so any of its pieces can be meant.
        return list(pieces) if getattr(surface.BSpline(), f"Is{along}Periodic")() else []
    return [k for k, (a, b) in pieces.items() if b > start + 1e-9 and a < stop - 1e-9]


def _cells(ends, cuts):
    """Of each small cell between two knots: the piece it belongs to, its start and its end."""
    import numpy

    piece = numpy.repeat(numpy.arange(len(cuts)), cuts)
    step = numpy.arange(len(piece)) - numpy.repeat(numpy.cumsum(cuts) - cuts, cuts)
    start, wide = ends[0][piece], (ends[1] - ends[0])[piece] / cuts[piece]
    return piece, start + step * wide, start + (step + 1) * wide


def _poles_between(knots, degree: int, first, start, stop):
    """For each cell the matrix that turns the poles of its piece into those of the cell alone."""
    import numpy

    made = numpy.empty((len(first), degree + 1, degree + 1))
    for row in range(degree + 1):
        # The pole number `row` is the blossom at `start` and, `row` times, at `stop`.
        left = numpy.tile(numpy.eye(degree + 1), (len(first), 1, 1))
        for turn in range(1, degree + 1):
            at = stop if turn <= row else start
            for j in range(degree, turn - 1, -1):
                low, high = knots[first + j], knots[first + j + degree + 1 - turn]
                share = ((at - low) / (high - low))[:, None]
                left[:, j] = (1 - share) * left[:, j - 1] + share * left[:, j]
        made[:, row] = left[:, degree]
    return made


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


def _off_face(face, mesh, nodes, corners):
    """How far the surface lies off each triangle, in each piece of the surface.

    Each triangle is cut along the borders of the pieces, and a few times between them. Of each
    part the middle and the middles of its sides are measured. Infinite if that takes too many.
    """
    import numpy
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane

    surface = BRepAdaptor_Surface(face.wrapped)
    if surface.GetType() == GeomAbs_Plane:
        return numpy.zeros(len(corners))
    unknown = numpy.full(len(corners), math.inf)
    if not mesh.HasUVNodes():
        return unknown
    flat = [mesh.UVNode(i + 1) for i in range(mesh.NbNodes())]
    flat = numpy.array([(p.X(), p.Y()) for p in flat])
    flat, ends_at, source = _without_poles(face, nodes, corners, flat)
    lines = []
    for along in "UV":
        pieces = _spans(surface, along)
        if pieces is None:
            return unknown
        ends, degree = pieces
        steps = numpy.arange(max(2, degree)) / max(2, degree)
        lines.append((ends[:-1, None] + numpy.diff(ends)[:, None] * steps).ravel())
    most, used = numpy.zeros(len(corners)), 0
    waiting = [
        numpy.arange(k, min(k + PORTION // 4, len(flat))) for k in range(0, len(flat), PORTION // 4)
    ]
    while waiting:
        own = waiting.pop()
        shares = numpy.broadcast_to(numpy.eye(3), (len(own), 3, 3))
        cut = (own, shares) if used < MOST else None
        for axis in range(2):
            cut = cut and _cut(flat[:, :, axis], *cut, lines[axis])
        if cut:
            used += len(cut[0])
            far = _off_parts(surface, nodes, corners[source], ends_at, flat, *cut)
            numpy.maximum.at(most, source[cut[0]], far)
        elif len(own) > 1 and used < MOST:
            waiting += [own[: len(own) // 2], own[len(own) // 2 :]]
        else:
            most[source[own]] = math.inf
    return most


def _off_parts(surface, nodes, corners, ends_at, flat, whole, shares):
    """The same for parts of triangles. `shares` says where the corners of a part lie in it."""
    import numpy

    places = numpy.array([[1, 1, 1], [1.5, 1.5, 0], [0, 1.5, 1.5], [1.5, 0, 1.5]]) / 3
    uncut = (shares == numpy.eye(3)).all((1, 2))
    most = numpy.zeros(len(whole))
    # The corners that a cut has made are no nodes, so the surface can lie off them too.
    for own, looked in ((uncut, places), (~uncut, numpy.concatenate((places, numpy.eye(3))))):
        at = looked @ shares[own]
        spots, there = at @ nodes[ends_at[whole[own]]], at @ flat[whole[own]]
        most[own] = _measured(surface, nodes[corners[whole[own]]], spots, there)
    return most


def _without_poles(face, nodes, corners, flat):
    """The triangles on the flat sheet of the surface, their nodes, and from which each comes.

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
    source = numpy.arange(len(corners))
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
        flat, ends_at, source, there = flat[keep], ends_at[keep], source[keep], there[keep]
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
        source = numpy.concatenate((source[rest], source[own], source[own]))
    return flat, ends_at, source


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
        if count + 3 * len(whole) > PORTION:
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


def _measured(surface, tris, spots, at):
    """For each triangle the largest way from places of the surface to it. The `spots` lie on it."""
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
    return most.max(1, initial=0.0)


def _off_edges(face, mesh, place, nodes, corners):
    """How far the edges of a face lie off the sides of the triangles along them."""
    import numpy
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Line

    most, unknown = numpy.zeros(len(corners)), numpy.full(len(corners), math.inf)
    sides_of = numpy.sort(numpy.stack([corners, numpy.roll(corners, -1, 1)], 2), 2)
    sides_of = sides_of @ (len(nodes), 1)
    order = sides_of.ravel().argsort()
    names = sides_of.ravel()[order]
    for edge in face.edges():
        if BRep_Tool.Degenerated_s(edge.wrapped):
            continue
        curve = BRepAdaptor_Curve(edge.wrapped)
        if curve.GetType() == GeomAbs_Line:
            continue
        line = BRep_Tool.PolygonOnTriangulation_s(edge.wrapped, mesh, place)
        if line is None or not line.HasParameters():
            return unknown
        count = line.NbNodes()
        nodes_of = numpy.array([line.Node(i + 1) - 1 for i in range(count)])
        nodes_at = numpy.array([line.Parameter(i + 1) for i in range(count)])
        pieces = _spans(curve)
        if pieces is None:
            return unknown
        knots, degree = pieces
        knots = knots[(knots > nodes_at.min()) & (knots < nodes_at.max())]
        cuts = numpy.unique(numpy.concatenate((nodes_at, knots)))
        steps = (numpy.arange(degree + 1) + 0.5) / (degree + 1)
        at = numpy.concatenate(
            (knots, (cuts[:-1, None] + numpy.diff(cuts)[:, None] * steps).ravel())
        )
        if nodes_at[0] > nodes_at[-1]:
            nodes_at, nodes_of = nodes_at[::-1], nodes_of[::-1]
        ends = nodes[nodes_of]
        own = (numpy.searchsorted(nodes_at, at) - 1).clip(0, count - 2)
        true = [curve.Value(t) for t in at.tolist()]
        true = numpy.array([(p.X(), p.Y(), p.Z()) for p in true]).reshape(-1, 3)
        sides, away = (ends[1:] - ends[:-1])[own], true - ends[own]
        length = numpy.maximum(numpy.einsum("ij,ij->i", sides, sides), 1e-18)
        share = (numpy.einsum("ij,ij->i", away, sides) / length).clip(0, 1)
        far = numpy.linalg.norm(away - share[:, None] * sides, axis=1)
        worst = numpy.zeros(count - 1)
        numpy.maximum.at(worst, own, far)
        name = numpy.sort(numpy.stack([nodes_of[1:], nodes_of[:-1]], 1), 1) @ (len(nodes), 1)
        start, stop = (numpy.searchsorted(names, name, side) for side in ("left", "right"))
        for k in range(count - 1):
            beside = order[start[k] : stop[k]] // 3  # Without one it could be any of them.
            most[beside if len(beside) else slice(None)] = numpy.maximum(
                most[beside if len(beside) else slice(None)], worst[k]
            )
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


def _beside(a, off_a, b, off_b):
    """The triangles of `a` that can be near those of `b` at all."""
    far = SPARE + off_a[:, None]
    low = (b.min(1) - off_b[:, None]).min(0) - far
    high = (b.max(1) + off_b[:, None]).max(0) + far
    keep = ((a.max(1) >= low) & (a.min(1) <= high)).all(1)
    return a[keep], off_a[keep]


def off_where_near(one, two) -> float:
    """How far both surfaces together lie off their triangles at most, where they may be near.

    An overlap deeper than this shows in the triangles. Both as the second view of `both_views`.
    """

    radius = LARGEST
    while True:
        for _ in range(2):
            one, two = two, (_beside(*one, *two) if len(two[0]) else one)
        if not len(one[0]) or not len(two[0]):
            return 0.0
        most = float(one[1].max() + two[1].max())  # If it takes too many, this is all we know.
        cut = _halved(*one, radius), _halved(*two, radius)
        if None in cut:
            return most
        (a, off_a), (b, off_b) = one, two = cut
        most, left_a, left_b = 0.0, a[:, 0, 0] != a[:, 0, 0], b[:, 0, 0] != b[:, 0, 0]
        for i, j in _close_pairs(a, off_a, b, off_b):
            for turn in (False, True):
                own, other = (b[j], a[i]) if turn else (a[i], b[j])
                unclear, _ = _by_planes(own, other, off_a[i] + off_b[j])
                i, j = i[unclear], j[unclear]
            left_a[i] = left_b[j] = True
            most = max(most, float((off_a[i] + off_b[j]).max(initial=0.0)))
        # Smaller pieces cannot help against a distance that is much larger than they are.
        if radius <= NEAR or most <= FINE or most >= FAR_OFF * radius:
            return most
        one, two = (a[left_a], off_a[left_a]), (b[left_b], off_b[left_b])
        radius /= 2


def surfaces_apart(one, two) -> bool:
    """True only if no point of one surface is near the other. Both as `triangles` gives them."""
    import numpy

    (a, off_a), (b, off_b) = one, two
    radius = LARGEST
    while radius >= SMALLEST:
        for _ in range(2):  # What lies outside the box of the other part cannot be near it.
            a, off_a, b, off_b = b, off_b, *_beside(a, off_a, b, off_b)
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
