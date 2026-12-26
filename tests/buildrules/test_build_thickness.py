"""How thick the metal of invented parts is."""

import pytest

from ves.buildrules.kernel import Parts, sheet_thickness
from ves.buildrules.rules import public_rules

pytestmark = pytest.mark.cad
CHECK = next(r for r in public_rules() if r.rule_id == "S4").check.model_dump()


def measured(shape, role="body", **change):
    parts = Parts([])
    parts.shapes["a"], parts.roles["a"] = shape, role
    return sheet_thickness(parts, ["a"], CHECK | change, [])


def said(shape, role="body", **change):
    """Status and value of the thinnest and the thickest place."""
    return [(f["status"], round(f["value"], 2)) for f in measured(shape, role, **change)]


def shell(wall):
    from build123d import Box

    return (Box(400, 300, 200) - Box(400 - 2 * wall, 300 - 2 * wall, 200 - 2 * wall)).solid()


@pytest.mark.parametrize("wall", [0.8, 1, 1.05, 1.5, 30])
def test_the_wall_of_a_closed_shell(wall):
    thin, thick = said(shell(wall))
    assert thin == ("not_met" if wall < 0.9 else "met", wall)
    assert thick[0] == ("not_met" if wall > 1.1 else "met")
    assert thick[1] == pytest.approx(wall, rel=0.03)


def test_a_rim_is_not_the_width_of_the_sheet():
    from build123d import Box, Rot

    assert said(Box(30, 30, 1).solid()) == [("met", 1), ("met", 1)]
    # Turned, so that no direction in the sheet is one of the axes.
    found = said((Rot(20, 35, 50) * Box(30, 30, 1)).solid())
    assert [f[0] for f in found] == ["met", "met"]


def test_a_curved_sheet():
    from build123d import Cylinder, Sphere

    for shape in (Cylinder(80, 300) - Cylinder(79, 300), Sphere(200) - Sphere(199)):
        assert [f[0] for f in said(shape.solid())] == ["met", "met"]


def test_a_thick_or_thin_area_is_found_where_it_is():
    from build123d import Box, Pos

    pad = (Box(400, 400, 1) + Pos(100, 100, 1) * Box(100, 100, 2)).solid()
    thin, thick = measured(pad)
    assert thin["status"] == "met" and thick["status"] == "not_met"
    assert thick["value"] == pytest.approx(2.5, abs=0.05) and min(thick["at_mm"][:2]) > 49
    worn = (Box(400, 400, 1) - Pos(100, 100, 0.5) * Box(100, 100, 1)).solid()
    thin, thick = measured(worn)
    assert thin["status"] == "not_met" and thick["status"] == "met"
    assert thin["value"] == pytest.approx(0.5) and min(thin["at_mm"][:2]) > 49


def test_one_stray_place_does_not_set_the_value():
    """At the rim a line through the sheet can cut off a corner, beside places that are wrong."""
    import numpy

    from ves.buildrules.near import triangles
    from ves.buildrules.thickness import thicknesses

    tris, _ = triangles(shell(0.8))
    count = iter(range(10**6))

    def hits(start, way):
        return [100.0, 100.1 if next(count) == 300 else 100.8]

    thin = thicknesses(hits, numpy.asarray(tris), 1.0, 0.1)[0]
    assert (thin["status"], round(thin["value"], 2)) == ("not_met", 0.8)


def slanted(width, lean, length=400, thick=1.0):
    """A sheet whose two long rims lean by so many mm."""
    from build123d import Polyline, extrude, make_face

    half = width / 2
    rims = (-half, 0), (half, 0), (half - lean, thick), (-half + lean, thick)
    return extrude(make_face(Polyline(*rims, close=True)), length).solid()


def test_a_slanted_rim_is_no_thin_sheet():
    thin, _ = measured(slanted(400, 2, 2000))
    assert thin["status"] == "met" and "slanted rim" in thin["reason"]


def test_a_thin_sheet_beside_a_slanted_rim_is_still_too_thin():
    from build123d import Box, Pos

    thin, _ = measured(slanted(400, 2, 2000, 0.8))
    assert thin["status"] == "not_met" and thin["value"] == pytest.approx(0.8)
    # Only a strip of 15 mm right beside the rim is thin, on a sheet that is right elsewhere.
    worn = slanted(400, 2, 2000) - Pos(190.5, 0.95, 1000) * Box(15, 0.3, 2000)
    thin, _ = measured(worn.solid())
    assert thin["status"] == "not_met" and thin["value"] == pytest.approx(0.8, abs=0.01)
    assert thin["at_mm"][0] == pytest.approx(190.5, abs=8)


@pytest.mark.parametrize(("wide", "deep"), [(4, 0.9), (4, 0.6), (3, 0.8), (2, 0.6), (1, 0.8)])
def test_a_sharp_nick_is_no_rim(wide, deep):
    """Its sides lean like those of a rim, but the sheet goes on behind it."""
    from build123d import Box, Polyline, Pos, Rot, extrude, make_face

    v = Polyline((-wide / 2, 0.5), (wide / 2, 0.5), (0, 0.5 - deep), close=True)
    cut = extrude(Rot(90, 0, 0) * make_face(v), 600, both=True)
    nicked = Box(1000, 1000, 1) - Pos(120, 0, 0) * cut
    assert len(nicked.solids()) == 1 and nicked.volume < 1e6 - 1
    thin, _ = measured(nicked.solid())
    assert thin["status"] == "not_met" and thin["value"] < 0.9
    assert thin["at_mm"][0] == pytest.approx(120, abs=wide / 2)


def test_a_nick_in_a_sharp_fold_is_no_rim():
    from build123d import Box, Polyline, Pos, Rot, extrude, make_face

    fold = Pos(-200, 0, 0.5) * Box(400, 1000, 1) + Pos(-0.5, 0, -199.5) * Box(1, 1000, 401)
    v = Polyline((-8, 1), (-4, 1), (-6, 0.3), close=True)
    cut = extrude(Rot(90, 0, 0) * make_face(v), 600, both=True)
    thin, _ = measured((fold - cut).solid())
    assert thin["status"] == "not_met"


def test_the_sharp_corner_of_a_thick_curved_wall_is_no_thin_place():
    """The triangles of such a wall lie a little beside its surface, so a line can miss them."""
    from build123d import Cone

    wall = Cone(2000, 2080, 300) - Cone(1970, 2050, 300)
    thin, _ = measured(wall.solid())
    assert thin["status"] == "met" and "slanted rim" in thin["reason"]
    assert "single places" not in thin["reason"]  # Three of them together would be a fault.


def test_a_part_that_is_mostly_slanted_rim_does_not_simply_pass():
    assert "not_checked" in {f["status"] for f in measured(slanted(20, 3))}


@pytest.mark.parametrize("narrow", [6, 10])
def test_a_narrow_thin_strip_is_found(narrow):
    """It has room for a few places only, and these do not lie together."""
    from build123d import Box, Pos

    worn = (Box(400, 400, 1) - Pos(50, 0, 0.5) * Box(narrow, 60, 0.4)).solid()
    thin, _ = measured(worn)
    assert thin["status"] == "not_met"
    assert thin["value"] == pytest.approx(0.8, abs=0.01)
    assert thin["at_mm"][0] == pytest.approx(50, abs=narrow / 2)


def test_a_small_area_shows_on_a_large_part_and_is_no_share_of_it():
    """150 x 150 mm of 8 square metres, a third of a percent."""
    from build123d import Box, Pos

    pad = (Box(2000, 2000, 1) + Pos(500, 500, 1) * Box(150, 150, 2)).solid()
    thick = measured(pad)[1]
    assert thick["status"] == "not_met" and thick["at_mm"][0] == pytest.approx(500, abs=76)


def test_where_two_sheets_meet_the_metal_is_not_thicker():
    from build123d import Box, Pos

    rib = (Box(400, 400, 1) + Pos(0, 0, 25) * Box(1, 400, 50)).solid()
    assert [f[0] for f in said(rib)] == ["met", "met"]


def test_the_frame_is_thicker_than_a_sheet():
    assert said(shell(4), "frame") == [("met", 4)]
    assert said(shell(1), "frame") == [("not_met", 1)]


def test_a_part_of_an_unknown_kind_is_open_and_a_seal_is_no_sheet():
    [found] = measured(shell(1), "roof-rack")
    assert found["status"] == "not_checked" and "roof-rack" in found["reason"]
    assert measured(shell(1), "seal") == []


def test_what_cannot_be_measured_is_no_pass(monkeypatch):
    monkeypatch.setattr(Parts, "hits", lambda *_: [1.0])
    [found] = measured(shell(1))
    assert found["status"] == "not_checked"


def test_a_face_that_nobody_can_see_is_open(monkeypatch):
    from ves.buildrules import near

    real = near._mesh_of
    lost = []

    def without_one(face):
        lost.append(face.area) if not lost else None
        return None if abs(face.area - lost[0]) < 1 and face.center().X < 0 else real(face)

    monkeypatch.setattr(near, "_mesh_of", without_one)
    first = measured(shell(1))[0]
    assert first["status"] == "not_checked" and "percent of its surface" in first["reason"]


def test_a_whole_check(tmp_path):
    from test_build_checks import results

    shapes = {"body": ("body", shell(30)), "seal": ("seal", shell(3))}
    rule = results(tmp_path, shapes)["S4"]
    assert (rule.status, rule.limits_basis) == ("not_met", "proposed")
    assert {f.parts[0] for f in rule.findings} == {"body"}


@pytest.mark.parametrize(
    "value, limit, text",
    [
        (30.0807, 1.1, "30.08"),
        (1.113, 1.1, "1.11"),
        (1.1004, 1.1, "1.1004"),
        (0.8996, 0.9, "0.8996"),
    ],
)
def test_a_value_beyond_its_limit_never_reads_as_the_limit(value, limit, text):
    from ves.buildrules.kernel import beyond

    assert beyond(value, limit) == text


def test_the_reason_names_the_part_the_worst_value_and_a_limit_of_the_program():
    from pathlib import Path

    from ves.buildrules.kernel import NOT_THIN_YET, _in_words

    found = {"status": "not_met", "reason": "200 of 213 places are thicker than 1.1 mm"}
    found |= {"value": 30.0807, "limit": 1.1, "worse": "higher", "at_mm": (236.5, 305.9, 1357.4)}
    text = _in_words("shell", "body", found)
    start = (
        "shell: 200 of 213 places are thicker than 1.1 mm. The worst has 30.08 mm, at X 236, Y 306"
    )
    assert text.startswith(start) and "limit of the program" in text
    assert "limit of the program" not in _in_words("lid", "hood", found)
    assert "limit of the program" not in _in_words("shell", "body", found | {"worse": "lower"})
    assert _in_words("shell", "body", found | {"status": "met"}) == found["reason"]
    # Once the generator makes a thin body, the page changes, and this has to go with it.
    page = Path(__file__).parents[2] / "docs/vehicle-build-rules.md"
    said = "The generator does not reach this yet: it builds the body with a 30 mm wall" in (
        page.read_text("utf-8")
    )
    assert said == (NOT_THIN_YET == {"body"})
