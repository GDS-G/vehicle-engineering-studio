"""The quick proof that two parts are apart, and the bad faces of a solid, on invented parts."""

import importlib.util
import random

import pytest

from ves.buildrules.kernel import Parts, _box, bad_faces, no_shared_volume, valid_solid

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
    assert "1 pairs lie close enough to share volume; 1 of them do not touch" in found["reason"]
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
    bad, good = valid_solid(parts(a=crossed, b=Box(9, 9, 9).solid()), ["a", "b"], {}, [])
    assert bad["status"] == "not_met"
    assert "2 of its 6 faces are wrong; the first is shown" in bad["reason"]
    assert bad["at_mm"] == pytest.approx((50, 30, 0))
    assert good == {"status": "met", "parts": ["b"], "reason": None, "at_mm": None}
    assert bad_faces(Box(9, 9, 9).solid()) == []
