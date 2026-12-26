"""Hollows of the outer skin, on invented sheets seen from the left."""

import pytest

pytest.importorskip("build123d")  # With it come numpy and scipy.
import numpy  # noqa: E402

from ves.buildrules.hollows import hollows  # noqa: E402


def sheet(shape, wide=1200, high=900, step=10, hole=None):
    """Triangles of a skin y = shape(x, z)."""
    x, z = numpy.meshgrid(
        numpy.arange(0, wide + 1, step), numpy.arange(0, high + 1, step), indexing="ij"
    )
    p = numpy.stack([x, 800 + shape(x, z), z], axis=-1).astype(float)
    a, b, c, d = p[:-1, :-1], p[1:, :-1], p[1:, 1:], p[:-1, 1:]
    kept = numpy.ones(a.shape[:2], bool)
    if hole:
        kept[hole] = False
    return numpy.concatenate([numpy.stack(t, axis=2)[kept] for t in ((a, b, c), (a, c, d))])


def bulge(x, z):
    return -((z - 450) ** 2) / 4000.0 - (x - 600) ** 2 / 20000.0


def fold(deep):
    return lambda x, z: bulge(x, z) - deep * numpy.exp(-(((z - 450) / 60.0) ** 2))


def back(wide=1200):
    """A flat far side, so that nobody looks at the skin from behind."""
    return sheet(lambda x, z: 0 * x - 400, wide=wide)


def look(skin, wide=1200, ridges=()):
    body = numpy.concatenate([skin, back(wide)])
    return hollows({"body": body}, [], 3.0, 400.0, ridges)[0]


def test_a_smooth_skin_has_no_hollow():
    assert look(sheet(bulge)) == []


def test_a_fold_is_found_with_its_depth_and_place():
    short = sheet(
        lambda x, z: (
            bulge(x, z) + (fold(20)(x, z) - bulge(x, z)) * numpy.exp(-(((x - 600) / 200.0) ** 2))
        )
    )
    (found,) = look(short)
    assert (found.part, found.view, found.way) == ("body", "left", "skin")
    assert 12 < found.depth <= 20
    assert found.at[2] == pytest.approx(450, abs=15)


def test_a_fold_along_the_whole_vehicle_shows_in_its_outline():
    (found,) = look(sheet(fold(20)))
    assert found.way == "outline"  # Only a drawing can tell whether it is meant.


def test_a_shallow_fold_is_let_pass():
    assert look(sheet(fold(3))) == []


def ridged(x, z):
    """Two ridges of 25 x 5 mm, 200 mm apart."""
    return sum(5 * numpy.clip(1 - abs(z - at) / 12.5, 0, 1) for at in (350, 550))


def test_the_strip_between_two_stated_ridges_is_no_hollow():
    skin = sheet(ridged, step=2.5, wide=300)
    crests = [[(0, 805, at), (300, 805, at)] for at in (350, 550)]
    assert look(skin, 300)  # Nobody stated them.
    assert look(skin, 300, crests) == []


def test_a_fold_between_two_stated_ridges_is_found():
    def both(x, z):
        return ridged(x, z) - 15 * numpy.exp(-(((z - 450) / 25.0) ** 2))

    crests = [[(0, 805, at), (300, 805, at)] for at in (350, 550)]
    (found,) = look(sheet(both, step=2.5, wide=300), 300, crests)
    assert found.depth > 8


def test_a_window_ends_the_line():
    def frame(x, z):  # The skin leans in towards the window from both sides.
        return -numpy.clip(200 - abs(z - 450), 0, 200) / 10.0

    assert look(sheet(frame))
    through = look(sheet(frame, hole=numpy.s_[:, 30:60]))
    assert [h.way for h in through] == ["inside"]  # Only the far side, seen through the hole.


def test_a_skin_behind_another_does_not_count():
    inner = sheet(lambda x, z: fold(20)(x, z) - 100)
    body = numpy.concatenate([inner, back()])
    assert hollows({"body": body}, [], 3.0, 400.0)[0]
    doors = [sheet(bulge), sheet(lambda x, z: 0 * x - 500)]
    found, seen = hollows({"body": body, "door": numpy.concatenate(doors)}, [], 3.0, 400.0)
    assert found == [] and "door" in seen


HOLLOW = {
    "kind": "no_hollow",
    "deepest_mm": 3,
    "over_mm": 400,
    "skin": ["body"],
    "inside": ["trim"],
}


def test_the_check_of_whole_parts():
    from build123d import Box, Pos
    from test_build_near import parts

    from ves.buildrules.kernel import no_hollow

    smooth = Box(600, 100, 600).solid()
    made = parts(a=smooth, b=(Pos(2000, 0, 0) * Box(600, 100, 600)).solid(), c=smooth)
    made.roles = {"a": "body", "b": "wing", "c": "trim"}
    found = no_hollow(made, ["a", "b", "c"], HOLLOW, {})
    said = {f["parts"][0]: (f["status"], f["reason"]) for f in found}
    assert said["a"][0] == "met" and "narrower one can be missed" in said["a"][1]
    assert said["b"][0] == "not_checked" and "kind wing" in said["b"][1]
    assert "c" not in said


@pytest.mark.parametrize("tilt", (0, 35))
@pytest.mark.parametrize(
    ("sides", "wide", "deep"),
    [("sloped", 50, 25), ("sloped", 50, 40), ("upright", 30, 4), ("upright", 80, 70)]
    + [("upright", 200, 200)],
)
def test_no_narrow_or_deep_fold_passes(tilt, sides, wide, deep):
    from build123d import Box, Plane, Polyline, Rot, extrude, make_face
    from test_build_near import parts

    from ves.buildrules.kernel import no_hollow

    low = [(0, 150 - deep)] if sides == "sloped" else [(w / 2, 150 - deep) for w in (wide, -wide)]
    profile = Polyline((-wide / 2, 150), (wide / 2, 150), *low, close=True)
    # Drawn across and up, then carried along the vehicle.
    cut = extrude(make_face(Plane((0, 0, 0), (0, 0, 1), (1, 0, 0)) * profile), 900, both=True)
    body = Box(1200, 300, 900) - Rot(0, tilt, 0) * cut
    made = parts(a=body.solids()[0])
    made.roles = {"a": "body"}
    found = no_hollow(made, ["a"], HOLLOW, {})
    assert found and "met" not in {f["status"] for f in found}
    if (sides, deep, tilt) == ("sloped", 25, 35):  # Its own walls do not hide it.
        assert max(f.get("value", 0) for f in found) == pytest.approx(25, abs=1)


def test_a_part_that_cannot_be_read_is_not_checked():
    from build123d import Box
    from test_build_near import parts

    from ves.buildrules.kernel import no_hollow

    made = parts(a=Box(600, 100, 600).solid())
    made.roles, made.meshes = {"a": "body"}, {"a": None}
    assert [f["status"] for f in no_hollow(made, ["a"], HOLLOW, {})] == ["not_checked"]


def test_a_part_that_nobody_can_see_does_not_pass():
    from build123d import Box
    from test_build_near import parts

    from ves.buildrules.kernel import no_hollow

    made = parts(a=Box(300, 100, 300).solid(), c=Box(600, 200, 600).solid())
    made.roles = {"a": "body", "c": "trim"}
    (found,) = no_hollow(made, ["a", "c"], HOLLOW, {})
    assert found["status"] == "not_checked" and "hide most of it" in found["reason"]


def car(tmp_path, shape, places=()):
    from test_build_checks import subject

    from ves.buildrules.check import check_build
    from ves.buildrules.subject import Subject

    whole = subject(tmp_path, {"body": ("body", shape)})
    whole = Subject(**(whole.model_dump() | {"places": list(places)}))
    (found,) = [r for r in check_build(whole, tmp_path).results if r.rule_id == "S10"]
    return found


def test_a_whole_check_of_a_smooth_and_a_dented_part(tmp_path):
    from build123d import Box, Pos, Sphere

    smooth = Box(1200, 200, 900)
    assert car(tmp_path, smooth.solid()).status == "met"
    # A ball that dips 10 mm into the left side, about 300 mm wide.
    dented = smooth - Pos(100, 100 + 1130 - 10, 50) * Sphere(1130)
    found = car(tmp_path, dented.solid())
    assert found.status == "not_met"
    (fault,) = [f for f in found.findings if f.status == "not_met"]
    assert fault.value == pytest.approx(10, abs=0.5)
    assert fault.at_mm == pytest.approx((100, 90, 50), abs=25)


def test_the_build_states_the_ridges(tmp_path):
    from build123d import Box, Plane, Polyline, extrude, make_face

    from ves.buildrules.subject import Line

    body, lines = Box(1200, 200, 900), []
    for at in (-100, 100):
        foot = (99, at - 12.5), (99, at + 12.5), (105, at)
        ridge = make_face(Plane.YZ * Polyline(*foot, close=True))
        body += extrude(ridge, 300, both=True)
        points = [(-300, 105, at), (300, 105, at)]
        name = f"ridge-{at + 100}"
        look = {"part": "body", "form": "ridge", "outward": (0, 1, 0), "source": "test"}
        lines.append(Line(name=name, points=points, **look))
    assert car(tmp_path, body.solid()).status != "met"
    assert car(tmp_path, body.solid(), lines).status == "met"


def arched(more=None):
    """A body 200 mm thick at the wheel, narrower ahead of it, so that its arch shows from ahead."""
    from build123d import Axis, Box, Cylinder, Pos

    body = Box(1600, 200, 900) - Pos(800, 100, 0) * Box(900, 120, 900)
    body -= Pos(400, 0, -450) * Cylinder(350, 400).rotate(Axis.X, 90)
    return (body - more if more else body).solid()


def arch(**change):
    from ves.buildrules.subject import Arch

    stated = {"name": "arch-front-left", "source": "test", "parts": ["body"]}
    where = {"centre": (400, -450), "radius_mm": 350, "across_mm": (-100, 100)}
    return Arch(**stated | where | change)


def from_ahead(found):
    return [f for f in found.findings if f.status == "not_met"]


def test_the_wall_of_a_stated_wheel_arch_is_no_hollow(tmp_path):
    assert any("the front" in f.reason for f in from_ahead(car(tmp_path, arched())))
    found = car(tmp_path, arched(), [arch()])
    assert from_ahead(found) == []
    (left,) = [f for f in found.findings if "Left out" in f.reason]
    assert "arch-front-left" in left.reason and left.parts == ["body"]


@pytest.mark.parametrize(
    "wrong",
    [{"radius_mm": 340}, {"radius_mm": 400}, {"centre": (-400, -450)}, {"across_mm": (200, 300)}],
)
def test_an_arch_that_is_stated_wrong_hides_nothing(tmp_path, wrong):
    found = car(tmp_path, arched(), [arch(**wrong)])
    assert from_ahead(found)
    assert any("no such wall" in f.reason and f.status == "not_checked" for f in found.findings)


def test_a_dent_beside_a_stated_wheel_arch_is_found(tmp_path):
    """Its middle lies 20 mm outside the rim, above the wheel."""
    from build123d import Pos, Sphere

    dent = Pos(200, 100 + 105 - 10, -450 + 311) * Sphere(105)
    (fault,) = from_ahead(car(tmp_path, arched(dent), [arch()]))
    assert "from the left" in fault.reason and fault.value == pytest.approx(10, abs=0.5)


@pytest.mark.parametrize(
    ("radius", "deep", "centre"),
    [
        (150, 8, (0, 450 + 142)),  # In the top, as in a roof or a hood.
        (400, 12, (0, 450 + 388)),
        (200, 10, (800 + 190, 0)),  # In the front, as in a nose.
        (100, 90, (800 + 10, 0)),  # Nearly half round.
    ],
)
def test_a_round_hollow_is_not_hidden_by_an_arch_that_is_stated_there(
    tmp_path, radius, deep, centre
):
    """The review of the first version found the first three."""
    from build123d import Axis, Box, Cylinder, Pos

    round_one = Pos(centre[0], 0, centre[1]) * Cylinder(radius, 300).rotate(Axis.X, 90)
    body = (Box(1600, 900, 900) - round_one).solid()
    stated = arch(centre=centre, radius_mm=radius, across_mm=(-150, 150))
    before, after = (
        [(f.status, f.value, f.at_mm) for f in found.findings if f.status != "met"]
        for found in (car(tmp_path, body), car(tmp_path, body, [stated]))
    )
    assert before and all(f in after for f in before)


def test_an_arch_that_two_parts_share_is_left_out(tmp_path):
    from build123d import Box, Pos
    from test_build_checks import subject

    from ves.buildrules.check import check_build
    from ves.buildrules.subject import Subject

    behind = Pos(-600, 0, 0) * Box(2000, 400, 900)  # Up to the middle of the wheel.
    body, fender = (arched() & behind).solid(), (arched() - behind).solid()
    whole = subject(tmp_path, {"body": ("body", body), "fender": ("body", fender)})
    whole = whole.model_dump() | {"places": [arch(parts=["body", "fender"])]}
    (found,) = [r for r in check_build(Subject(**whole), tmp_path).results if r.rule_id == "S10"]
    assert from_ahead(found) == [] and not any("no such wall" in f.reason for f in found.findings)


def cowl(dent=None):
    """A hood, the foot of a windshield that curves with the glass, and the pillars beside it.

    Seen from above. The glass itself is missing, as in a body.
    """
    x, y = numpy.meshgrid(numpy.arange(0, 1201, 10), numpy.arange(-700, 701, 10), indexing="ij")
    foot = 600 - (y / 700.0) ** 2 * 30  # At the pillars the bend lies 30 mm further back.
    slope = 15 * numpy.logaddexp(0, (foot - x) / 15) * 0.6  # Up to the roof, towards the rear.
    z = 900 - 0.05 * x + slope - (y / 700.0) ** 2 * 40
    if dent:
        (at_x, at_y), deep = dent
        z = z - deep * numpy.exp(-(((x - at_x) / 40.0) ** 2) - ((y - at_y) / 40.0) ** 2)
    p = numpy.stack([x, y, z], axis=-1).astype(float)
    a, b, c, d = p[:-1, :-1], p[1:, :-1], p[1:, 1:], p[:-1, 1:]
    middle = (a + c) / 2
    line = 600 - (middle[..., 1] / 700.0) ** 2 * 30
    kept = ~((middle[..., 0] < line - 20) & (middle[..., 0] > 150) & (abs(middle[..., 1]) < 560))
    return numpy.concatenate([numpy.stack(t, axis=2)[kept] for t in ((a, b, c), (a, c, d))])


def from_above(tris):
    found = hollows({"body": tris}, [], 3.0, 400.0)[0]
    return [h for h in found if h.view == "top" and h.way in ("skin", "outline")]


def test_the_bend_at_the_foot_of_a_window_belongs_to_the_outline():
    found = from_above(cowl())
    assert {h.way for h in found} == {"outline"}  # Only a drawing can tell. It has its depth.
    assert max(h.depth for h in found) > 20


@pytest.mark.parametrize("deep", [6, 10, 15])
@pytest.mark.parametrize("at", [(850, 300), (850, 630), (700, 300), (560, 630), (590, 300)])
def test_a_dent_at_the_foot_of_a_window_is_found(at, deep):
    """On the hood beside the bend, and in the bend itself where it is deeper than that."""
    found = [h for h in from_above(cowl(dent=(at, deep))) if h.way == "skin"]
    assert found
    assert numpy.hypot(found[0].at[0] - at[0], found[0].at[1] - at[1]) < 60
    assert found[0].depth > 0.8 * deep
