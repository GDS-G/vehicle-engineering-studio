"""The quick proof that two parts are apart, and the bad faces of a solid, on invented parts."""

import importlib.util
import math
import random

import pytest

from ves.buildrules.kernel import Parts, _box, bad_faces, no_shared_volume, valid_solid
from ves.buildrules.near import triangles

pytestmark = [
    pytest.mark.cad,
    pytest.mark.skipif(
        importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
    ),
]


def parts(**shapes):
    made = Parts([])
    made.shapes = shapes
    made.boxes = {name: _box(shape) for name, shape in shapes.items()}
    return made


def test_parts_are_apart_only_if_nothing_meets():
    from build123d import Box, Cylinder, Pos, Rot, Sphere

    plate = Box(200, 200, 10).solid()
    tube = (Cylinder(50, 200) - Cylinder(40, 200)).solid()
    pin = Rot(0, 0, 30) * Cylinder(38, 300).solid()
    assert parts(a=plate, b=Pos(0, 0, 12) * plate).apart("a", "b")
    assert parts(a=tube, b=pin).apart("a", "b")
    for shift in (10, 9.95, 5, 0):  # Touching, a shallow overlap, a deep one, the same place.
        assert not parts(a=plate, b=Pos(0, 0, shift) * plate).apart("a", "b")
    assert not parts(a=tube, b=Cylinder(40.05, 300).solid()).apart("a", "b")
    # A corner that only just enters the plate, far from the middle of any large triangle.
    corner = Rot(45, 35.264, 0) * Box(60, 60, 60).solid()
    high = 5 - corner.bounding_box().min.Z
    for x in (13.7, 41.3, 77.1):
        assert not parts(a=plate, b=Pos(x, 21.9, high - 1) * corner).apart("a", "b")
        assert parts(a=plate, b=Pos(x, 21.9, high + 2) * corner).apart("a", "b")
    # The surfaces never meet, but one lies in the metal of the other.
    ball = Sphere(3).solid()
    assert not parts(a=ball, b=plate).apart("a", "b")
    assert not parts(a=plate, b=ball).apart("a", "b")
    hollow = (Box(100, 100, 100) - Box(80, 80, 80)).solid()
    assert parts(a=hollow, b=ball).apart("a", "b")


def test_no_random_overlap_is_called_apart():
    from build123d import Box, Cylinder, Pos, Rot, Torus

    pick, seen = random.Random(3), {True: 0, False: 0}
    for _ in range(80):
        pair = []
        for _ in range(2):
            shape = pick.choice([Box(90, 40, 6), Cylinder(20, 80), Torus(50, 8)])
            place = Pos(*(pick.uniform(-45, 45) for _ in range(3)))
            pair.append((place * Rot(*(pick.uniform(0, 360) for _ in range(3))) * shape).solid())
        said = parts(a=pair[0], b=pair[1]).apart("a", "b")
        meets = pair[0].distance_to(pair[1]) < 1e-6
        assert not (said and meets)
        seen[meets] += 1
    assert min(seen.values()) > 10


def test_the_kernel_is_not_asked_about_parts_that_are_apart(monkeypatch):
    from build123d import Box, Pos

    def never(a, b):
        raise AssertionError("asked")

    monkeypatch.setattr("ves.buildrules.kernel.shared_pieces", never)
    corner = (Box(100, 100, 100) - Pos(10, 10, 10) * Box(100, 100, 100)).solid()
    made = parts(a=corner, b=(Pos(20, 20, 20) * Box(80, 80, 80)).solid())
    before = made.boxes["a"]
    (found,) = no_shared_volume(made, ["a", "b"], {"noise_mm3": 10}, [])
    assert (found["status"], found["value"]) == ("met", 0)
    assert "1 of 1 pairs were looked at" in found["reason"]
    assert "; 1 of those looked at do not touch" in found["reason"]
    assert _box(corner) == before  # The triangles do not stay on the part.


def test_the_bad_faces_of_a_solid_are_counted_and_shown():
    from build123d import Box, Shape
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Pnt, gp_Vec

    outline = BRepBuilderAPI_MakePolygon()
    for x, y in ((0, 0), (100, 60), (100, 0), (0, 50)):  # Its lines cross.
        outline.Add(gp_Pnt(x, y, 0))
    outline.Close()
    face = BRepBuilderAPI_MakeFace(outline.Wire(), True).Face()
    crossed = Shape.cast(BRepPrimAPI_MakePrism(face, gp_Vec(0, 0, 10)).Shape()).solids()[0]
    *wrong, good = valid_solid(parts(a=crossed, b=Box(9, 9, 9).solid()), ["a", "b"], {}, [])
    places = bad_faces(crossed)
    assert [f["at_mm"] for f in wrong] == places and len(places) > 1
    bad = wrong[0]
    assert bad["status"] == "not_met"
    assert "2 of its 6 faces are wrong" in bad["reason"]
    x, y, z = bad["at_mm"]  # On the crossed face itself, on its edge.
    assert z == pytest.approx(0) and y == pytest.approx(0.6 * x)
    assert good == {"status": "met", "parts": ["b"], "reason": None, "at_mm": None}
    assert bad_faces(Box(9, 9, 9).solid()) == []


def test_the_log_of_a_check_can_be_kept(tmp_path, monkeypatch):
    import hashlib

    from build123d import Box, Pos, export_brep

    from ves.buildrules import check as checks
    from ves.buildrules.subject import Subject, SubjectPart
    from ves.cad.report import CadError

    own = []
    for name, x in (("a", 0), ("b", 9.5)):
        file = tmp_path / f"{name}.brep"
        export_brep(Pos(x, 0, 0) * Box(10, 10, 10), file)
        digest = "sha256:" + hashlib.sha256(file.read_bytes()).hexdigest()
        own.append(SubjectPart(name=name, role="body", file=file.name, sha256=digest))
    subject = Subject(vehicle="test-car", parts=own)
    checks.check_build(subject, tmp_path, log=tmp_path / "kept.log")
    assert "a / b: 50 mm3, " in (tmp_path / "kept.log").read_text("utf-8")

    def failing(module, name, shares, folder, timeout_s, memory_bytes):
        (folder / f"{name}-1").mkdir()
        (folder / f"{name}-1" / f"{name}.log").write_text("what happened", "utf-8")
        raise CadError("worker_crashed", "invented")

    monkeypatch.setattr(checks, "run_shares", failing)
    with pytest.raises(CadError):
        checks.check_build(subject, tmp_path, log=tmp_path / "failed.log")
    assert (tmp_path / "failed.log").read_text("utf-8") == "what happened"


def distance(point, tris):
    """From a point to the nearest triangle. Not the way in which `near.py` measures."""
    import numpy

    best = numpy.inf
    for a, b, c in tris:
        # The nearest place in the plane, or on one of the sides.
        shares = numpy.linalg.lstsq(numpy.stack([b - a, c - a], 1), point - a, rcond=None)[0]
        if min(shares) >= 0 and sum(shares) <= 1:
            best = min(best, numpy.linalg.norm(a + shares @ numpy.stack([b - a, c - a]) - point))
        for p, q in ((a, b), (b, c), (c, a)):
            share = numpy.clip((point - p) @ (q - p) / ((q - p) @ (q - p) or 1), 0, 1)
            best = min(best, numpy.linalg.norm(p + share * (q - p) - point))
    return best


def mesher_keeps(monkeypatch, real_mm):
    """The kernel's mesher keeps only `real_mm`, while 0.001 is what it was asked for."""
    from OCP import BRepMesh

    real = BRepMesh.BRepMesh_IncrementalMesh
    monkeypatch.setattr("ves.buildrules.near.DEFLECTION", 0.001)
    monkeypatch.setattr(
        BRepMesh, "BRepMesh_IncrementalMesh", lambda shape, _, *more: real(shape, real_mm, *more)
    )


@pytest.mark.parametrize("asked", [0.1, 1.5])
def test_the_triangles_say_how_far_they_lie_off_a_free_surface(monkeypatch, asked):
    import math

    import numpy
    from build123d import Face, Solid, Vector
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from scipy.spatial import cKDTree

    mesher_keeps(monkeypatch, asked)
    points = [
        [
            # The border is flat and straight, so only the face itself can show the distance.
            Vector(90 * i, 60 * j, 50 * math.sin(math.pi * i / 4) * math.sin(math.pi * j / 4))
            for j in range(9)
        ]
        for i in range(9)
    ]
    skin = Face.make_surface_from_array_of_points(points)
    tris, off = triangles(Solid.thicken(skin, 5))
    surface, pick = BRepAdaptor_Surface(skin.wrapped), random.Random(4)
    tree = cKDTree(tris.mean(1))
    worst = 0.0
    for _ in range(100):
        u = surface.FirstUParameter() + pick.random() * (
            surface.LastUParameter() - surface.FirstUParameter()
        )
        v = surface.FirstVParameter() + pick.random() * (
            surface.LastVParameter() - surface.FirstVParameter()
        )
        true = surface.Value(u, v)
        true = numpy.array([true.X(), true.Y(), true.Z()])
        # Many, because the nearest middle can belong to the other side of the thin sheet.
        worst = max(worst, distance(true, tris[tree.query(true, 300)[1]]))
    assert 0 < worst <= off.max()


def test_the_measured_distance_counts_and_not_the_one_asked_for(monkeypatch):
    from build123d import Pos, Sphere

    mesher_keeps(monkeypatch, 3.0)
    ball = Sphere(300).solid()
    _, off = triangles(ball)
    assert 1.5 < off.max() < 9
    hollow = (Sphere(400) - Sphere(302)).solid()  # 2 mm apart, less than the triangles can tell.
    assert not parts(a=ball, b=hollow).apart("a", "b")
    assert parts(a=ball, b=Pos(0, 0, 630) * ball).apart("a", "b")


def test_the_round_border_of_a_flat_face_counts_too(monkeypatch):
    from build123d import Circle

    mesher_keeps(monkeypatch, 1.0)
    _, off = triangles(Circle(100).face())
    assert 0.5 < off.max() < 3


def uneven_skin(width, height, degree=3, at=159.0):
    """A flat skin of 300 x 300 mm with one bump, between narrow pieces that a mesher misses."""
    from build123d import Face
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.collections import Array1_double, Array1_int, Array2_gp_Pnt
    from OCP.Geom import Geom_BSplineSurface
    from OCP.gp import gp_Pnt

    knots = [0, *(at + width * i for i in (-2, -1, 0, 1, 2)), 300]
    full = [0] * degree + knots + [300] * degree
    count = len(full) - degree - 1
    places = [sum(full[i + 1 : i + degree + 1]) / degree for i in range(count)]
    top = min(range(count), key=lambda i: abs(places[i] - at))
    ends, times = Array1_double(1, 7), Array1_int(1, 7)
    for i, knot in enumerate(knots):
        ends.SetValue(i + 1, knot)
        times.SetValue(i + 1, degree + 1 if i in (0, 6) else 1)
    poles = Array2_gp_Pnt(1, count, 1, count)
    for i in range(count):
        for j in range(count):
            z = height if i == j == top else 0
            poles.SetValue(i + 1, j + 1, gp_Pnt(places[i], places[j], z))
    surface = Geom_BSplineSurface(poles, ends, ends, times, times, degree, degree)
    return Face(BRepBuilderAPI_MakeFace(surface, 1e-6).Face())


@pytest.mark.parametrize("degree, width", [(3, 10), (3, 20), (3, 40), (5, 10), (5, 20)])
def test_a_bump_that_the_mesher_does_not_see_is_not_missed(degree, width):
    import numpy
    from build123d import Box, Pos, Solid, Vector

    skin = uneven_skin(width, 3, degree)
    top = skin.bounding_box().max.Z
    high = max(skin.position_at(i / 100, i / 100).Z for i in range(101))
    assert 0.5 < high <= top + 1e-6
    body = Solid.extrude(skin, Vector(0, 0, -20))
    plate = (Pos(159, 159, 0.55 * high + 5) * Box(4 * width, 4 * width, 10)).solid()
    assert (body & plate).solids()  # The bump reaches into the plate.
    both = parts(a=body, b=plate)
    assert not both.apart("a", "b")
    assert parts(a=body, b=Pos(0, 0, 12) * plate).apart("a", "b")
    tris, off = triangles(skin)
    true = [skin.position_at(i / 60, i / 60) for i in range(61)]
    ball = numpy.ptp(tris, axis=1).max(1) == 0
    for p in numpy.array([tuple(p) for p in true]):  # Each place lies in a ball or at a triangle.
        if not (numpy.linalg.norm(tris[ball, 0] - p, axis=1) <= off[ball]).any():
            assert distance(p, tris[~ball]) <= off[~ball].max()


def faces_for_balls():
    from build123d import Cone, Cylinder, Face, Sphere, Torus, Vector

    line = range(0, 301, 30)
    wave = [[Vector(x, y, 30 * math.sin(x / 40) * math.cos(y / 30)) for y in line] for x in line]
    round_ones = Cylinder(15, 850), Cone(50, 10, 80), Sphere(40), Torus(50, 10)
    sides = [max(s.faces(), key=lambda f: f.area) for s in round_ones]
    return [Face.make_surface_from_array_of_points(wave), *sides, strip(60)]


@pytest.mark.parametrize("which", range(6))
def test_small_balls_hold_the_whole_surface(which):
    import numpy
    from OCP.BRepAdaptor import BRepAdaptor_Surface

    from ves.buildrules import near

    face = faces_for_balls()[which]
    middle, radius, _ = near._balls_around(face)
    assert 100 < len(radius) <= near.BALLS and radius.max() < 2
    surface = BRepAdaptor_Surface(face.wrapped)
    ends = [(surface.FirstUParameter(), surface.LastUParameter())]
    ends += [(surface.FirstVParameter(), surface.LastVParameter())]
    pick = numpy.random.default_rng(5).random((300, 2))
    for u, v in pick:
        p = surface.Value(*(a + t * (b - a) for t, (a, b) in zip((u, v), ends, strict=True)))
        far = numpy.linalg.norm(middle - (p.X(), p.Y(), p.Z()), axis=1)
        assert (far <= radius).any()


def test_only_the_unclear_triangles_get_balls(monkeypatch):
    """All places of the surface under them are held, and the rest keeps its triangles."""
    import numpy
    from OCP.BRepAdaptor import BRepAdaptor_Surface

    from ves.buildrules import near

    face = faces_for_balls()[0]
    mesh, _, _, corners, _ = mesh_of(face, 0.1)
    unclear = numpy.zeros(len(corners), bool)
    unclear[:: len(corners) // 9] = True
    monkeypatch.setattr(near, "_off_face", lambda f, m, n, c: numpy.where(unclear, 90.0, 0.01))
    tris, off = triangles(face)
    assert len(corners) < len(off) < near.BALLS and off.max() < 2
    middle, radius = tris[len(corners) :, 0], off[len(corners) :]
    flat = [mesh.UVNode(i + 1) for i in range(mesh.NbNodes())]
    flat = numpy.array([(p.X(), p.Y()) for p in flat])[corners[unclear]]
    surface = BRepAdaptor_Surface(face.wrapped)
    share = numpy.random.default_rng(5).dirichlet((1, 1, 1), 40)
    for u, v in (share @ flat).reshape(-1, 2).tolist():
        p = surface.Value(u, v)
        assert (numpy.linalg.norm(middle - (p.X(), p.Y(), p.Z()), axis=1) <= radius).any()


def test_the_pole_of_a_ball_does_not_spoil_the_distance():
    from build123d import Sphere

    assert triangles(Sphere(300))[1].max() < 0.5


def test_a_rough_face_does_not_loosen_the_others(monkeypatch):
    from build123d import Box, Cylinder, Pos

    mesher_keeps(monkeypatch, 3.0)
    part = (Box(400, 400, 40) + Pos(0, 0, 60) * Cylinder(150, 80)).solid()
    off = triangles(part)[1]
    assert off.min() == 0.001 and off.max() > 1.5
    assert parts(a=part, b=Pos(0, 0, -41) * Box(400, 400, 40)).apart("a", "b")


def test_a_surface_of_an_unknown_kind_gives_no_quick_answer(monkeypatch):
    import numpy
    from build123d import Pos, Sphere

    monkeypatch.setattr("ves.buildrules.near._spans", lambda *_: None)
    assert triangles(Sphere(20))[1].max() < 1  # Small balls, because this surface is well known.
    monkeypatch.setattr("ves.buildrules.near._as_spline", lambda *_: None)
    tris, off = triangles(Sphere(20))
    assert tris[-1].tolist() == [tris[-1][0].tolist()] * 3  # A ball instead, which holds it all.
    assert numpy.linalg.norm(tris[:-1] - tris[-1][0], axis=2).max() <= off[-1] < 50
    for x, apart in ((60, False), (100, True)):
        assert parts(a=Sphere(20), b=Pos(x, 0, 0) * Sphere(20)).apart("a", "b") == apart


def test_each_bad_face_has_its_place_and_the_order_stays(monkeypatch):
    from build123d import Box

    spots = [(float(i), 0.0, 0.0) for i in range(25)]
    box = Box(9, 9, 9).solid()
    monkeypatch.setattr(type(box), "is_valid", property(lambda self: False))
    for count, shown in ((3, 3), (25, 20)):
        monkeypatch.setattr("ves.buildrules.kernel.bad_faces", lambda _, n=count: spots[:n])
        found = valid_solid(parts(a=box), ["a"], {}, [])
        rest = [None] if count > shown else []  # The others need an answer of their own.
        assert [f["at_mm"] for f in found] == spots[:shown] + rest
        assert all(f"{count} of its 6 faces are wrong" in f["reason"] for f in found)
        assert ("are shown" in found[0]["reason"]) == (count > shown)


def test_a_free_surface_that_takes_too_long_lies_in_small_balls(monkeypatch):
    import numpy
    from build123d import Face, Vector

    line = numpy.linspace(0, 200, 30)
    wave = [[Vector(x, y, 5 * math.sin(x / 9) * math.cos(y / 7)) for y in line] for x in line]
    skin = Face.make_surface_from_array_of_points(wave)
    monkeypatch.setattr("ves.buildrules.near.MOST", 20_000)
    monkeypatch.setattr("ves.buildrules.near._off_face", lambda f, m, n, c: c[:, 0] * math.inf)
    tris, off = triangles(skin)
    ball = numpy.ptp(tris, axis=1).max(1) == 0
    assert ball.sum() > 100 and off[ball].max() < 25
    pick = numpy.random.default_rng(3).random((500, 2)).tolist()
    for at in numpy.array([tuple(skin.position_at(u, v)) for u, v in pick]):
        assert (numpy.linalg.norm(tris[ball, 0] - at, axis=1) <= off[ball]).any()


def test_one_rough_place_does_not_blur_the_rest_of_its_face(monkeypatch):
    """The distance belongs to each triangle, and only counts where the other part is."""
    from build123d import Box, Pos, Sphere

    from ves.buildrules import near

    real = near._measured

    def far_on_top(surface, tris, spots, at):
        far = real(surface, tris, spots, at)
        far[tris[:, :, 2].min(1) > 90] = 9.0
        return far

    monkeypatch.setattr(near, "_measured", far_on_top)
    skin = triangles(Sphere(100))
    assert skin[1].max() < 1.5  # Small balls there, so that nothing of it is lost.
    assert near.off_where_near(skin, triangles(Pos(0, 0, 105) * Box(60, 60, 10))) < 2
    monkeypatch.setattr(near, "CLOSE", math.inf)
    ball = triangles(Sphere(100))
    assert ball[1].max() == pytest.approx(13.5) and ball[1].min() < 0.5
    plate = Box(60, 60, 10)
    assert near.off_where_near(ball, triangles(Pos(0, 0, -105) * plate)) < 1
    assert near.off_where_near(ball, triangles(Pos(0, 0, 105) * plate)) > 13


def test_the_distance_is_known_too_if_the_parts_are_too_large_to_look_closer(monkeypatch):
    from build123d import Box, Pos

    from ves.buildrules import near

    pair = triangles(Box(500, 500, 9)), triangles(Pos(0, 0, 9) * Box(500, 500, 9))
    assert near.off_where_near(*pair) == pytest.approx(0.2)
    monkeypatch.setattr(near, "MOST", 100)
    assert near.off_where_near(*pair) == pytest.approx(0.2)


def test_a_face_that_the_mesher_leaves_out_is_meshed_alone():
    """A wall 0.005 mm thin: at 0.1 mm the kernel gives the flat face beside it no triangles."""
    from build123d import Box, Cylinder, Pos

    slot = Cylinder(49.995, 10) - Cylinder(45, 10) - Pos(0, -60, 0) * Box(120, 100, 20)
    part = Cylinder(50, 10) - slot
    tris, off = triangles(part)
    across = whole_area(tris)
    assert across == pytest.approx(sum(f.area for f in part.faces()), rel=0.01)
    assert off.max() < 0.5


def whole_area(tris) -> float:
    import numpy

    sides = numpy.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    return float(numpy.linalg.norm(sides, axis=1).sum() / 2)


LONG = range(-300, 301, 50)


def strip(wide: float):
    """A flat strip 600 mm long whose two long edges bend outward."""
    from build123d import Edge, Face, Vector, Wire

    one, two = (
        Edge.make_spline([Vector(x, side * (wide / 2 + 9 * math.cos(x / 191))) for x in LONG])
        for side in (-1, 1)
    )
    return Face(
        Wire([one, Edge.make_line(one @ 1, two @ 1), two, Edge.make_line(two @ 0, one @ 0)])
    )


def mesh_of(face, deflection):
    from OCP.BRepMesh import BRepMesh_IncrementalMesh

    from ves.buildrules import near

    BRepMesh_IncrementalMesh(face.wrapped, deflection, False, 0.5, True)
    return near._mesh_of(face)


def test_a_narrow_strip_that_loses_area_along_its_edges_is_covered(monkeypatch):
    """The rim of a sheet. As a hole it got one ball around the whole face."""
    from ves.buildrules import near

    face = strip(60)
    mesh, _, nodes, corners, whole = mesh_of(face, 20)
    assert whole and whole_area(nodes[corners]) < 0.98 * face.area - 20
    monkeypatch.setattr(near, "DEFLECTION", 20)
    _, off = triangles(face)
    assert len(off) == len(corners) and 1 < off.max() < 60  # Known from the edges, and no ball.


def test_a_hole_in_the_triangles_is_seen_wherever_it_is():
    import numpy
    from build123d import Cylinder, Sphere

    from ves.buildrules import near

    pipe = next(f for f in Cylinder(30, 80).faces() if f.geom_type.name == "CYLINDER")
    for face in (strip(60), pipe, Sphere(40).face(), Cylinder(30, 80).faces().sort_by()[-1]):
        mesh, place, _, corners, whole = mesh_of(face, 0.1)
        assert whole and near._covers(face, mesh, place, corners)
        for gone in range(0, len(corners), max(1, len(corners) // 40)):
            assert not near._covers(face, mesh, place, numpy.delete(corners, gone, 0))
        assert not near._covers(face, mesh, place, corners[: len(corners) // 2])
        assert not near._covers(face, mesh, place, corners[:0])


def test_holes_at_each_kind_of_place():
    import numpy
    from build123d import Box, Cylinder

    from ves.buildrules import near

    plate = Box(100, 100, 4) - Cylinder(20, 9)
    face = max(plate.faces(), key=lambda f: f.center().Z)
    mesh, place, nodes, corners, whole = mesh_of(face, 0.1)
    middle = numpy.linalg.norm(nodes[corners][:, :, :2], axis=2)
    at_opening, outside = (middle < 20.1).sum(1), (abs(nodes[corners][:, :, :2]) > 49.9).any(2)
    kinds = {"opening": at_opening == 2, "outer": outside.sum(1) >= 2, "across": at_opening == 1}
    assert whole and all(kind.any() for kind in kinds.values())
    for kind in kinds.values():
        for gone in numpy.flatnonzero(kind):
            assert not near._covers(face, mesh, place, numpy.delete(corners, gone, 0))


def test_triangles_on_top_of_each_other_do_not_hide_a_hole():
    import numpy
    from build123d import Sphere

    from ves.buildrules import near

    face = Sphere(40).face()
    mesh, place, _, corners, whole = mesh_of(face, 0.1)
    assert whole
    # In the middle, with three neighbours. Doubled, each side of the hole belongs to two.
    shared = [[len(set(c) & set(d)) == 2 for d in corners.tolist()] for c in corners.tolist()]
    gone = next(i for i, s in enumerate(shared) if sum(s) == 3)
    twice = numpy.concatenate((corners, corners[shared[gone]]))
    assert not near._covers(face, mesh, place, numpy.delete(twice, gone, 0))
    # Without a hole they are no proof either, so the face counts as unknown.
    assert not near._covers(face, mesh, place, numpy.concatenate((corners, corners[gone:][:1])))


def test_a_face_of_unknown_distance_does_not_take_ever_smaller_pieces(monkeypatch):
    import numpy
    from build123d import Box

    from ves.buildrules import near

    tris, off = triangles(Box(900, 900, 5))
    asked = []
    real = near._halved
    monkeypatch.setattr(near, "_halved", lambda *a: asked.append(a[2]) or real(*a))
    ball = numpy.zeros((1, 3, 3)), numpy.full(1, 300.0)
    assert near.off_where_near(ball, (tris, off)) > 300
    assert asked == [near.LARGEST] * 2  # After one round it is clear that no other helps.


def test_lines_get_the_whole_distance_of_a_triangle_and_no_balls():
    """The balls hold the bump, but a line does not see them."""
    from ves.buildrules.near import both_views

    held, seen = both_views(uneven_skin(10, 25))
    assert held[1].max() < 1.5 and len(held[0]) > len(seen[0])
    assert 11 < seen[1].max() < 20


def test_a_hole_counts_with_its_size_also_at_its_border():
    import numpy

    from ves.buildrules import near

    flat = numpy.array([(x, y, 0.0) for x in range(-50, 51, 10) for y in range(-50, 51, 10)])
    tris = []
    for x in range(10):
        for y in range(10):
            a, b, c, d = (11 * (x + i) + y + j for i, j in ((0, 0), (1, 0), (1, 1), (0, 1)))
            if not (x in (4, 5) and y in (4, 5)):  # A hole of 20 x 20 mm.
                tris += [flat[[a, b, c]], flat[[a, c, d]]]
    grid = numpy.arange(-50, 50.1, 0.5)
    middle = numpy.array([(x, y, 0.0) for x in grid for y in grid])
    dots, size = near._in_holes(numpy.array(tris), middle, numpy.full(len(middle), 0.36), 141.0)
    for x, y in ((0, 0), (9.5, 0), (9.9, 9.9)):
        beside = numpy.linalg.norm(dots - (x, y, 0), axis=1) <= size
        assert size[beside].max() >= 10
    far = numpy.linalg.norm(dots, axis=1) > 25
    assert far.any() and size[far].max() < 0.5  # The rest of the face stays clear.


def test_a_hole_along_an_edge_inside_a_face_is_seen():
    from build123d import Circle, Face, Rectangle
    from OCP.BRep import BRep_Builder
    from OCP.TopAbs import TopAbs_INTERNAL

    from ves.buildrules import near

    face = Rectangle(100, 100).face()
    ring = Circle(20).wire().wrapped
    face.wrapped.Free(True)
    BRep_Builder().Add(face.wrapped, ring.Oriented(TopAbs_INTERNAL))
    mesh, place, nodes, corners, whole = mesh_of(Face(face.wrapped), 0.1)
    inside = (nodes[corners][:, :, :2] ** 2).sum(2).max(1) < 20.01**2
    assert whole and inside.any() and not inside.all()
    assert not near._covers(face, mesh, place, corners[~inside])
