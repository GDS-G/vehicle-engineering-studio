"""How thick the metal of invented parts is."""

import pytest

from ves.buildrules.kernel import Parts
from ves.buildrules.near import triangles
from ves.buildrules.thickness import ends, thicknesses

pytestmark = pytest.mark.cad


def measured(shape, wanted=1.0):
    parts = Parts([])
    parts.shapes["a"] = shape
    tris, _ = triangles(shape)
    straight, slanted, _ = thicknesses(lambda start, way: parts.hits("a", start, way), tris, wanted)
    assert len(straight) > 150
    return tuple(place[0] for place in ends(straight, slanted))


def shell(wall):
    from build123d import Box

    return (Box(400, 300, 200) - Box(400 - 2 * wall, 300 - 2 * wall, 200 - 2 * wall)).solid()


@pytest.mark.parametrize("wall", [1, 1.5, 30])
def test_the_wall_of_a_closed_shell(wall):
    assert measured(shell(wall)) == pytest.approx((wall, wall), rel=0.03)


def test_a_rim_is_not_the_width_of_the_sheet():
    from build123d import Box, Rot

    assert measured(Box(30, 30, 1).solid()) == pytest.approx((1, 1), abs=0.03)
    # Turned, so that no direction in the sheet is one of the axes.

    thin, thick = measured((Rot(20, 35, 50) * Box(30, 30, 1)).solid())
    assert thin == pytest.approx(1, abs=0.03) and thick < 1.05


def test_a_curved_sheet():
    from build123d import Cylinder, Sphere

    pipe = (Cylinder(80, 300) - Cylinder(79, 300)).solid()
    assert measured(pipe) == pytest.approx((1, 1), abs=0.05)
    assert measured((Sphere(200) - Sphere(199)).solid()) == pytest.approx((1, 1), abs=0.05)


def test_a_thick_or_thin_area_is_found():
    from build123d import Box, Pos

    pad = (Box(400, 400, 1) + Pos(100, 100, 1) * Box(100, 100, 2)).solid()
    thin, thick = measured(pad)
    assert thin == pytest.approx(1, abs=0.01) and thick == pytest.approx(2.5, abs=0.05)
    worn = (Box(400, 400, 1) - Pos(100, 100, 0.5) * Box(100, 100, 1)).solid()
    assert measured(worn) == pytest.approx((0.5, 1), abs=0.02)


def test_where_two_sheets_meet_the_metal_is_not_thicker():
    from build123d import Box, Pos

    rib = (Box(400, 400, 1) + Pos(0, 0, 25) * Box(1, 400, 50)).solid()
    assert measured(rib) == pytest.approx((1, 1), abs=0.05)
