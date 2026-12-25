"""The second look at two parts, for when the kernel finds nothing although they overlap."""

import importlib.util
import lzma
import math
import random
from pathlib import Path

import pytest

from ves.buildrules import kernel, lines
from ves.buildrules.kernel import Parts, _box, no_shared_volume
from ves.buildrules.lines import WIDE, second_look, shared
from ves.buildrules.near import both_views, triangles

pytestmark = [
    pytest.mark.cad,
    pytest.mark.skipif(
        importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
    ),
]


DATA = Path(__file__).parent / "data"


@pytest.fixture
def blind(monkeypatch):
    """The kernel's cut finds nothing and reports no error, as for some free surfaces."""
    monkeypatch.setattr(kernel, "shared_pieces", lambda *_: [])


def inside(shape, at) -> bool:
    parts = Parts([])
    parts.shapes = {"p": shape}
    return parts.holds("p", at)


def check(a, b):
    parts = Parts([])
    parts.shapes = {"a": a, "b": b}
    parts.boxes = {name: _box(shape) for name, shape in parts.shapes.items()}
    return no_shared_volume(parts, ["a", "b"], {"noise_mm3": 10}, [])


def test_an_overlap_that_the_kernel_does_not_see_is_found(blind):
    from build123d import Box, Pos, Sphere

    ball, plate = Sphere(200).solid(), Pos(0, 0, 208) * Box(300, 300, 20)
    found, *rest = check(ball, plate)
    cap = math.pi * 2**2 * (3 * 200 - 2) / 3
    assert found["status"] == "not_met" and found["parts"] == ["a", "b"]
    assert found["value"] == pytest.approx(cap, rel=0.15)
    assert found["at_mm"] == pytest.approx((0, 0, 199), abs=3)
    assert "About; the kernel finds 0 mm3" in found["reason"]
    assert [f["status"] for f in rest] == ["met"]


def test_a_part_wholly_in_another_is_found_where_it_touches_its_skin(blind):
    from build123d import Box, Pos

    found = check(Box(60, 60, 60), Pos(20, 0, 0) * Box(20, 20, 20))
    assert found[0]["value"] == pytest.approx(8000, rel=0.1)


def test_a_long_overlap_is_one_place_and_two_are_two(blind):
    from build123d import Box, Pos

    plate, bar = Box(600, 100, 10), Pos(0, 0, 9.5) * Box(500, 6, 10)  # 0.5 mm deep.
    (found, _) = check(plate, bar)
    assert found["value"] == pytest.approx(1500, rel=0.05)
    posts = [Pos(x, 0, 9) * Box(10, 10, 10) for x in (-200, 200)]
    two = check(plate, posts[0] + posts[1] + Pos(0, 0, 20) * Box(410, 10, 12.1))
    assert [round(f["at_mm"][0], -2) for f in sorted(two[:2], key=lambda f: f["at_mm"])] == [
        -200,
        200,
    ]


def test_a_much_too_small_answer_of_the_kernel_is_not_kept(monkeypatch):
    from build123d import Box, Pos

    a, b = Box(50, 50, 50), Pos(48, 0, 0) * Box(50, 50, 50)  # They share 5000 mm3.
    for said, value in ((20.0, 5000), (4000.0, 5000), (5100.0, 5100)):
        monkeypatch.setattr(kernel, "shared_pieces", lambda *_, v=said: [(v, (24, 0, 0))])
        found = check(a, b)[0]
        assert found["value"] == pytest.approx(value, rel=0.03)
        assert ("About" in (found.get("reason") or "")) == (said < 5000)


def test_a_place_that_the_kernel_loses_is_not_hidden_by_another(monkeypatch):
    from build123d import Box, Pos

    plate = Box(600, 100, 10)
    comb = Pos(0, 0, 20) * Box(500, 10, 12)
    for x, deep in ((-200, 9), (200, 1)):  # 900 and 100 mm3, so the volumes differ by a tenth.
        comb += Pos(x, 0, 12.5 - deep / 2) * Box(10, 10, 15 + deep)
    assert len(comb.solids()) == 1
    whole = sum(p[0] for p in kernel.shared_pieces(plate, comb))
    first = max(kernel.shared_pieces(plate, comb))
    monkeypatch.setattr(kernel, "shared_pieces", lambda *_: [first])
    places = [f["at_mm"][0] for f in check(plate, comb) if f["status"] == "not_met"]
    assert whole > first[0] and sorted(round(x, -2) for x in places) == [-200, 200]


def test_a_door_in_the_body_that_the_kernel_misses(tmp_path):
    """Cut out of an invented car, the door pushed 6 mm forward. The kernel finds nothing here."""
    from build123d import Pos, import_brep

    parts = []
    for name in ("body", "door"):
        file = tmp_path / f"{name}.brep"
        file.write_bytes(lzma.decompress((DATA / f"overlap-{name}.brep.xz").read_bytes()))
        parts.append(import_brep(file))
    body, door = parts
    found = check(body, door)[0]
    assert found["status"] == "not_met" and found["value"] == pytest.approx(247, rel=0.05)
    assert [f["status"] for f in check(body, Pos(-6, 0, 0) * door)] == ["met"]


def test_a_strip_along_the_lines_has_the_right_volume():
    from build123d import Box, Pos

    plate = Box(100, 100, 10)
    for wide in (3.05, 3.5, 3.95):
        for size in ((80, wide, 10), (wide, 80, 10)):
            seen = shared(triangles(plate), triangles(Pos(0, 0, 9) * Box(*size)))
            assert sum(p.volume for p in seen.pieces) == pytest.approx(80 * wide, rel=0.04)


def test_parts_that_touch_are_no_false_alarm():
    from build123d import Box, Cylinder, Pos, Rot, Sphere, Torus

    turned = Rot(20, 30, 40)
    pin, block = Cylinder(30, 80), Box(120, 120, 80) - Cylinder(30, 80)
    ball = Sphere(150)
    for a, b in (
        (Box(50, 50, 50), Pos(50, 5, 0) * Box(50, 50, 50)),
        (turned * Box(50, 50, 50), turned * (Pos(50, 5, 0) * Box(50, 50, 50))),
        (turned * pin.solid(), turned * block.solid()),
        (ball, Box(330, 330, 330) - ball),
        (Cylinder(60, 20) - Torus(60, 8), Torus(60, 8)),
    ):
        (found,) = check(a, b)
        assert found["status"] == "met", found
        assert "mm deep" in found["reason"]
    assert "the solids deny it" in found["reason"]  # The ring, whose triangles cross the groove.


def test_a_shallow_overlap_at_the_stated_size_is_never_missed(blind):
    from build123d import Box, Pos, Rot

    pick = random.Random(5)
    for _ in range(60):
        depth = 0.26  # Both parts are flat, so the triangles lie 0.1 mm off at most.
        turn = Rot(*(pick.uniform(0, 360) for _ in range(3)))
        by = Pos(*(pick.uniform(-1, 1) for _ in range(3)))
        a = by * turn * Box(40, 40, 40)
        b = by * turn * (Pos(3, 2, 30 - depth) * Box(WIDE, WIDE, 20))
        seen = shared(triangles(a), triangles(b))
        assert seen.depth <= depth and len(seen.at)
        assert any(all(inside(p, at) for p in (a, b)) for at in seen.at.tolist())


def test_a_look_that_fails_or_disagrees_is_no_pass(blind, monkeypatch):
    from build123d import Box, Pos

    a, b = Box(50, 50, 50), Pos(49, 0, 0) * Box(50, 50, 50)
    touching = Pos(50, 0, 0) * Box(50, 50, 50)

    def said(two):
        found = check(a, two)[0]
        return found["status"], found.get("reason")

    assert said(touching)[0] == "met" and said(b)[0] == "not_met"
    with monkeypatch.context() as change:
        change.setattr(Parts, "holds", lambda *_: False)
        assert said(b) == (
            "not_checked", "Lines find about 2501 mm3 in both parts that the solids do not confirm"
        )  # fmt: skip
    with monkeypatch.context() as change:
        change.setattr(kernel, "both_views", lambda _: None)
        assert said(touching)[0] == "not_checked"
    with monkeypatch.context() as change:
        change.setattr(lines, "shared", lambda *_: 1 / 0)
        assert said(touching)[0] == "not_checked"
    with monkeypatch.context() as change:
        rough = triangles(a)[0], triangles(a)[1] * 0 + 0.6
        views = lambda shape: (rough, rough) if shape is a else both_views(shape)  # noqa: E731
        change.setattr(kernel, "both_views", views)
        assert said(touching)[0] == "met"
        change.setattr(lines, "UNSEEN_MM", 0.7)
        assert "too uneven" in said(touching)[1]


def test_a_little_that_only_the_lines_find_is_met_with_its_volume(blind, monkeypatch):
    from build123d import Box, Pos

    monkeypatch.setattr(Parts, "holds", lambda *_: False)  # The solids say that it is not shared.
    for deep, status in ((0.6, "met"), (1.6, "not_checked")):  # 5.4 and 14.4 mm3.
        found = check(Box(50, 50, 50), Pos(35 - deep, 0, 0) * Box(20, 3, 3))[0]
        assert found["status"] == status
    assert check(Box(50, 50, 50), Pos(34.4, 0, 0) * Box(20, 3, 3))[0]["value"] > 3


def test_an_error_is_named_in_the_log_and_the_result(monkeypatch, capsys):
    from build123d import Box, Pos

    def fails(*_):
        raise MemoryError("no room")

    monkeypatch.setattr(kernel, "shared_pieces", fails)
    found = check(Box(50, 50, 50), Pos(49, 0, 0) * Box(50, 50, 50))[0]
    assert found["reason"].endswith("there was not enough memory")
    assert "a / b: stopped, MemoryError: no room" in capsys.readouterr().out


def test_a_part_that_needs_too_much_memory_is_named(blind, monkeypatch, capsys):
    from build123d import Box, Pos

    a, b = Box(50, 50, 50), Pos(50, 0, 0) * Box(50, 50, 50)

    def fails(shape):
        if shape is b:
            raise MemoryError("no room")
        return triangles(shape)

    monkeypatch.setattr(kernel, "both_views", fails)
    found = check(a, b)[0]
    assert found["status"] == "not_checked"
    assert found["reason"].endswith("b could not be measured, there was not enough memory")
    assert "b: no triangles, MemoryError: no room" in capsys.readouterr().out


def test_the_second_look_works_for_two_solids_alone(monkeypatch):
    """As `ves.generators` uses it: without files, and without what the rules know of the parts."""
    from build123d import Box, Pos

    a = Box(50, 50, 50)
    look = second_look(a, Pos(48, 0, 0) * Box(50, 50, 50), 10)
    assert look.doubt is None and sum(p[0] for p in look.pieces) == pytest.approx(5000, rel=0.03)
    touching = second_look(a, Pos(50, 0, 0) * Box(50, 50, 50), 10)
    assert touching.pieces == [] and touching.doubt is None and touching.depth < 0.5
    monkeypatch.setattr(lines, "both_views", lambda _: 1 / 0)
    assert "ZeroDivisionError" in second_look(a, a, 10).doubt


def hollow_and_box():
    """Of a review: the middle of the thickest stretch lies on the inner surface of the ball."""
    from build123d import Box, Location, Sphere

    turn = (283.5818994449538, 90, 0)
    at = (33.41139318661226, -21.321898507067854, -33.702387959147615)
    return Sphere(47.606071) - Sphere(44.606071), Location(at, turn) * Box(115.22, 118.3, 103.79)


def test_a_large_place_in_sheet_metal_is_not_lost_beside_a_small_one(blind):
    found = check(*hollow_and_box())
    assert sum(f["value"] for f in found if f["status"] == "not_met") == pytest.approx(
        34280, rel=0.1
    )


def test_the_kernels_answer_is_not_replaced_by_a_smaller_part_of_it():
    found = check(*hollow_and_box())
    assert max(f["value"] for f in found if f["status"] == "not_met") > 30000


def test_a_large_place_that_the_solids_do_not_confirm_is_a_doubt_with_its_place(monkeypatch):
    """Beside a confirmed one, with and without an answer of the kernel."""
    from build123d import Box, Pos

    plate = Box(600, 100, 10)
    comb = Pos(0, 0, 20) * Box(500, 10, 12)
    for x in (-200, 200):
        comb += Pos(x, 0, 12) * Box(10, 10, 20)
    real = Parts.holds
    monkeypatch.setattr(Parts, "holds", lambda self, n, at: at[0] < 0 and real(self, n, at))
    whole = kernel.shared_pieces(plate, comb)
    assert len(whole) == 2
    for said in (whole, whole[:1], []):
        monkeypatch.setattr(kernel, "shared_pieces", lambda *_, s=said: s)
        found = check(plate, comb)
        (doubt,) = (f for f in found if f["status"] == "not_checked")
        assert "do not confirm" in doubt["reason"] and doubt["at_mm"][0] == pytest.approx(
            200, abs=6
        )
        assert len([f for f in found if f["status"] == "not_met"]) == max(1, len(said))


def test_a_place_that_only_one_direction_shows_is_kept(blind):
    """A wide shallow place gives most lines along Z, a deep narrow one elsewhere is its own."""
    from build123d import Box, Pos

    block = Box(400, 100, 50)
    post = Pos(150, 0, 29.5) * Box(60, 60, 10) + Pos(150, 0, 60) * Box(4, 4, 60)
    post += Pos(-20, 0, 80) * Box(400, 4, 10) + Pos(-190, 0, 45) * Box(2, 2, 70)
    assert len(post.solids()) == 1
    places = [f["at_mm"][0] for f in check(block, post) if f["status"] == "not_met"]
    assert sorted(round(x, -1) for x in places)[0] == -190


def test_what_is_small_is_counted_with_all_that_is_found_for_the_pair(blind, monkeypatch):
    """6 mm3 that the solids confirm and 5 that they deny are no two small amounts."""
    from build123d import Box, Pos

    block = Box(400, 100, 50)
    two = Pos(0, 0, 60) * Box(300, 7, 10)
    for x, long in ((-140, 6), (140, 5)):
        two += Pos(x, 0, 39.5) * Box(long, 1, 31) + Pos(x, 0, 40.5) * Box(7, 7, 31)
    real = Parts.holds
    assert check(block, two)[0]["status"] == "not_met"  # 11 mm3 together.
    monkeypatch.setattr(Parts, "holds", lambda self, n, at: at[0] < 0 and real(self, n, at))
    assert "not_checked" in [f["status"] for f in check(block, two)]


def test_lines_in_portions_give_the_same_answer(monkeypatch):
    import numpy

    from ves.buildrules import lines
    from ves.buildrules.near import triangles

    build123d = pytest.importorskip("build123d")
    one = triangles(build123d.Sphere(20))
    two = triangles(build123d.Pos(30, 3, 2) * build123d.Sphere(20))
    low, high = numpy.array([5.0, -20, -20]), numpy.array([25.0, 20, 20])
    for axis in range(3):
        whole = lines._along(axis, *one, *two, low, high)
        with monkeypatch.context() as small:
            small.setattr(lines, "LINES", 50)
            parts = lines._along(axis, *one, *two, low, high)
        assert len(whole[0]) > 100 and whole[4:] == parts[4:]
        for a, b in zip(whole[:4], parts[:4], strict=True):
            assert numpy.array_equal(a, b)


@pytest.mark.parametrize(("width", "above"), [(4, 6.7), (7, 6.7), (10, 6.7), (10, 2.2), (10, 10.8)])
def test_a_bump_that_the_triangles_miss_is_no_pass(blind, width, above):
    """Balls hold the bump, but lines through the triangles do not see it.

    In the last case the plate meets the bump low on its side, where the surface is near the
    triangles, and yet it holds nearly the whole bump.
    """
    from build123d import Box, Pos, Solid, Vector
    from test_build_near import uneven_skin

    skin = uneven_skin(width, 25, 3)
    top = max(skin.position_at(0.53 + i / 2000, 0.53 + i / 2000).Z for i in range(1, 11))
    body = Solid.extrude(skin, Vector(0, 0, -20))
    plate = (Pos(159, 159, top - above + 5) * Box(40, 40, 10)).solid()
    assert (body & plate).solids()
    found = check(body, plate)
    assert found[0]["status"] == "not_checked" and "too uneven" in found[0]["reason"]


@pytest.mark.parametrize("size", [12, 19.4])
def test_what_comes_in_through_a_hole_in_the_triangles_is_no_pass(blind, monkeypatch, size):
    """Also if it fills the hole up to its border, where the triangles are near."""
    from build123d import Box, Pos, Rectangle
    from OCP.BRepMesh import BRepMesh_IncrementalMesh

    from ves.buildrules import near

    real = near._mesh_of

    def with_hole(face):
        got = real(face)
        middle = tuple(face.center())
        if got is None or middle != pytest.approx((0, 0, 30), abs=1e-3) or face.area < 9000:
            return got
        rim = (Pos(0, 0, 30) * Rectangle(100, 100) - Pos(0, 0, 30) * Rectangle(20, 20)).face()
        BRepMesh_IncrementalMesh(rim.wrapped, 0.1, False, 0.5, True)
        return *real(rim)[:4], False

    monkeypatch.setattr(near, "_mesh_of", with_hole)
    block, rod = Box(100, 100, 60).solid(), (Pos(0, 0, 40) * Box(size, size, 60)).solid()
    found = check(block, rod)
    assert found[0]["status"] == "not_met"  # Lines along the plate see it from the side.


@pytest.mark.parametrize("width", [4, 10])
def test_a_dent_that_the_triangles_miss_is_no_overlap(blind, width):
    """The triangles run across the dent, so lines find metal where there is none."""
    from build123d import Box, Pos, Solid, Vector
    from test_build_near import uneven_skin

    body = Solid.extrude(uneven_skin(width, 25, 3), Vector(0, 0, 20))
    peg = (Pos(159, 159, 1) * Box(width / 4, width / 4, 6)).solid()
    assert not (body & peg).solids()
    assert check(body, peg)[0]["status"] == "not_checked"
    deeper = (Pos(159, 159, 10) * Box(width / 4, width / 4, 40)).solid()  # This one gets to metal.
    assert (body & deeper).solids()
    assert check(body, deeper)[0]["status"] in ("not_met", "not_checked")


def test_a_surface_with_a_gap_is_named_as_the_reason(blind, monkeypatch):
    from build123d import Box, Pos

    real = lines.shared
    monkeypatch.setattr(lines, "shared", lambda *two: real(*two)._replace(lost=0.04))
    found = check(Box(50, 50, 50), Pos(50, 0, 0) * Box(50, 50, 50))[0]
    assert found["status"] == "not_checked" and "has a gap" in found["reason"]


def test_a_whole_part_that_only_the_kernel_puts_in_the_other_is_left_open(monkeypatch):
    from build123d import Box, Pos

    block, plate = Box(50, 50, 50).solid(), (Pos(0, 0, 30.5) * Box(20, 10, 11)).solid()
    beside = (Pos(0, 0, 30.5) * Box(20, 10, 11)).solid()  # It stands on the block.
    real, whole = kernel.shared_pieces, [(20 * 10 * 11, (0, 0, 30.5))]
    monkeypatch.setattr(kernel, "shared_pieces", lambda *_: whole)
    found = check(block, beside)[0]
    assert found["status"] == "not_checked" and "whole solid" in found["reason"]
    assert found["at_mm"] == (0, 0, 30.5)
    monkeypatch.setattr(kernel, "shared_pieces", real)
    assert check(block, plate)[0]["status"] == "met"
    for wide in (20, 1.2):  # Really inside. The second is thin for the lines.
        inside = (Pos(0.2, 0.2, 0.2) * Box(wide, wide, 11)).solid()
        assert check(block, inside)[0]["status"] == "not_met"


@pytest.mark.parametrize("height", [12, 25])
def test_a_bump_that_the_tight_box_cuts_off_does_not_skip_the_pair(height):
    """The tight box of the kernel ends far below the bump, so the parts looked far apart."""
    from build123d import Box, Pos, Solid, Vector
    from test_build_near import uneven_skin

    skin = uneven_skin(3.3, height, 2)
    body = Solid.extrude(skin, Vector(0, 0, -20))
    top = max(skin.position_at(0.5 + i / 9000, 0.5 + i / 9000).Z for i in range(900))
    assert _box(body)[2][1] >= top > body.bounding_box().max.Z + 1
    plate = (Pos(159, 159, top - 5 + 5) * Box(20, 20, 10)).solid()
    assert check(body, plate)[0]["status"] != "met"


def any_surface(kind: str, r):
    """A large untrimmed surface of each kind that the kernel knows, and where to cut it."""
    from OCP.collections import Array2_double, Array2_gp_Pnt
    from OCP.GC import GC_MakeArcOfCircle
    from OCP.Geom import (
        Geom_BezierSurface,
        Geom_ConicalSurface,
        Geom_CylindricalSurface,
        Geom_OffsetSurface,
        Geom_Plane,
        Geom_SphericalSurface,
        Geom_SurfaceOfLinearExtrusion,
        Geom_SurfaceOfRevolution,
        Geom_ToroidalSurface,
    )
    from OCP.GeomConvert import GeomConvert
    from OCP.gp import gp_Ax1, gp_Ax3, gp_Dir, gp_Pnt

    u, size, around = r.uniform, r.uniform(20, 300), (0, 2 * math.pi)

    def poles():
        net = Array2_gp_Pnt(1, 5, 1, 4)
        weights = Array2_double(1, 5, 1, 4)
        for i in range(5):
            for j in range(4):
                net.SetValue(i + 1, j + 1, gp_Pnt(60 * i, 70 * j, u(-90, 90)))
                weights.SetValue(i + 1, j + 1, u(0.3, 3))
        return Geom_BezierSurface(net, weights)

    def line():
        bow = [gp_Pnt(size + x, 0, z) for x, z in ((0, -80), (u(20, 90), 0), (0, 80))]
        return GeomConvert.CurveToBSplineCurve_s(GC_MakeArcOfCircle(*bow).Value())

    if kind == "plane":
        return Geom_Plane(gp_Ax3()), (-200, 200, -200, 200)
    if kind == "cylinder":
        return Geom_CylindricalSurface(gp_Ax3(), size), (*around, -200, 200)
    if kind == "cone":
        return Geom_ConicalSurface(gp_Ax3(), u(0.1, 1.2), size), (*around, 0, 300)
    if kind == "sphere":
        return Geom_SphericalSurface(gp_Ax3(), size), (*around, -math.pi / 2, math.pi / 2)
    if kind == "torus":
        return Geom_ToroidalSurface(gp_Ax3(), size + 90, u(9, 80)), around * 2
    if kind == "extrusion":
        way = gp_Dir(u(-0.3, 0.3), 1, 0)
        return Geom_SurfaceOfLinearExtrusion(made := line(), way), (*ends(made), -200, 200)
    if kind == "revolution":
        axis = gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1))
        return Geom_SurfaceOfRevolution(made := line(), axis), (*around, *ends(made))
    if kind == "bezier":
        return poles(), (0, 1, 0, 1)
    made = GeomConvert.SurfaceToBSplineSurface_s(poles())
    if kind == "offset":
        return Geom_OffsetSurface(made, u(-30, 30)), (0, 1, 0, 1)
    return made, (0, 1, 0, 1)


def ends(curve):
    return curve.FirstParameter(), curve.LastParameter()


KINDS = {
    "plane": "Plane", "cylinder": "Cylinder", "cone": "Cone", "sphere": "Sphere",
    "torus": "Torus", "extrusion": "SurfaceOfExtrusion", "revolution": "SurfaceOfRevolution",
    "bezier": "BezierSurface", "spline": "BSplineSurface", "offset": "OffsetSurface",
}  # fmt: skip


@pytest.mark.parametrize("kind", KINDS)
def test_the_box_holds_every_kind_of_surface(kind):
    """In random tilted places, whole and cut out of a larger one."""
    from build123d import Face, Location
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace

    r = random.Random(kind)
    for turn in range(30):
        surface, (a, b, c, d) = any_surface(kind, r)
        if turn % 3:
            a, b = sorted(a + (b - a) * share for share in (r.random(), r.random()))
            c, d = sorted(c + (d - c) * share for share in (r.random(), r.random()))
        if min(b - a, d - c) < 1e-3:
            continue
        face = Face(BRepBuilderAPI_MakeFace(surface, a, b, c, d, 1e-6).Face())
        at = [r.uniform(-900, 900) for _ in range(3)], [r.uniform(0, 360) for _ in range(3)]
        face = face.moved(Location(*at))
        seen = BRepAdaptor_Surface(face.wrapped)
        assert seen.GetType().name == f"GeomAbs_{KINDS[kind]}"
        low, high = zip(*_box(face), strict=True)
        assert all(math.isfinite(v) for v in (*low, *high))
        for i in range(31):
            for j in range(31):
                p = seen.Value(a + (b - a) * i / 30, c + (d - c) * j / 30)
                p = p.X(), p.Y(), p.Z()
                assert all(x <= y <= z for x, y, z in zip(low, p, high, strict=True))


def test_a_tilted_ring_is_not_skipped_because_of_its_box(blind):
    from build123d import Box, Location, Pos, Torus

    ring = (Location((0, 0, 0), (239.6, 48.0, 179.2)) * Torus(311, 148)).solid()
    plate = (Pos(0, 0, 437.88 + 20) * Box(1200, 1200, 40)).solid()
    found = check(ring, plate)[0]
    assert found["status"] == "not_met" and 5000 < found["value"] < 9000


def test_a_part_without_a_known_box_is_looked_at(blind, monkeypatch):
    from build123d import Box, Pos

    from ves.buildrules import near

    monkeypatch.setattr("ves.cad.kernel._outer_box", lambda _: ((-math.inf,) * 3, (math.inf,) * 3))
    monkeypatch.setattr(near, "_as_spline", lambda *_: None)
    block, other = Box(50, 50, 50).solid(), (Pos(40, 0, 0) * Box(50, 50, 50)).solid()
    assert not math.isfinite(_box(block)[0][0])
    assert check(block, other)[0]["status"] == "not_met"
    assert check(block, (Pos(99, 0, 0) * Box(9, 9, 9)).solid())[0]["status"] == "met"
    # Lines that look down start from a fixed height then.
    parts = Parts([])
    parts.shapes, parts.roles, parts.boxes = {"b": block}, {"b": "body"}, {"b": _box(block)}
    place = {"name": "trunk", "outline": [(-20, -20), (20, -20), (20, 20), (-20, 20)]}
    rule = {"closed_by": [], "spacing_mm": 10, "margin_mm": 2}
    for down_to, status in ((20, "not_met"), (26, "met")):
        found = kernel.free_opening(parts, ["b"], rule, [place | {"free_down_to_mm": down_to}])[0]
        assert found["status"] == status


def test_the_boxes_of_the_kernel_are_a_second_safety(monkeypatch):
    from build123d import Box

    monkeypatch.setattr("ves.cad.kernel._outer_box", lambda _: ((-1,) * 3, (1,) * 3))
    assert all(low <= -25 and high >= 25 for low, high in _box(Box(50, 50, 50).solid()))


def test_the_volume_beside_a_dent_that_the_mesher_misses_is_not_too_large():
    from build123d import Cylinder, Face, Pos, Solid, Vector
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.collections import Array1_double, Array1_int, Array2_gp_Pnt
    from OCP.Geom import Geom_BSplineSurface
    from OCP.gp import gp_Pnt

    along = (
        [0, 24.913, 36.535, 48.156, 59.777, 71.398, 85.85, 89.924, 93.999, 98.073, 102.147,
         253.101, 258.67, 264.238, 269.806, 275.375, 300],
        [0, 53.808, 62.024, 70.241, 78.458, 81.949, 86.674, 93.216, 104.484, 115.752, 300],
    )  # fmt: skip
    ends, times, places = [], [], []
    for knots in along:
        own, often = Array1_double(1, len(knots)), Array1_int(1, len(knots))
        for i, knot in enumerate(knots):
            own.SetValue(i + 1, knot)
            often.SetValue(i + 1, 3 if knot in (0, 300) else 1)
        full = [0, 0, *knots, 300, 300]
        ends.append(own)
        times.append(often)
        places.append([(a + b) / 2 for a, b in zip(full[1:-2], full[2:-1], strict=True)])
    heights = {(6, 8): -20.865, (11, 2): 4.244, (16, 7): 13.372}
    poles = Array2_gp_Pnt(1, len(places[0]), 1, len(places[1]))
    for i, x in enumerate(places[0]):
        for j, y in enumerate(places[1]):
            poles.SetValue(i + 1, j + 1, gp_Pnt(x, y, heights.get((i, j), 0)))
    skin = Face(
        BRepBuilderAPI_MakeFace(Geom_BSplineSurface(poles, *ends, *times, 2, 2), 1e-6).Face()
    )
    part = Solid.extrude(skin, Vector(0, 0, -60))
    tool = (Pos(73.664, 96.936, -4.686 + 40) * Cylinder(10.9, 80)).solid()
    found = check(part, tool)[0]
    assert found["status"] == "not_met"
    assert found["value"] == pytest.approx(573, rel=0.1)  # By points of the exact surface.
