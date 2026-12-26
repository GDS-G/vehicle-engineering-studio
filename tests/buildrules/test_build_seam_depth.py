"""How deep one looks into the seam between two invented panels, both 20 mm thick.

The skin lies at z 0 and the seam runs along x. The gap is 3 mm wide, from y 0 to y 3.
"""

import pytest

from ves.buildrules.kernel import Parts, _box, seam_depth
from ves.buildrules.rules import public_rules

pytestmark = pytest.mark.cad
CHECK = next(r for r in public_rules() if r.rule_id == "S8").check.model_dump()
BELOW = 0.4
PLACE = {"name": "s", "parts": ["door", "body"], "depth_mm": BELOW}


def block(x, y, z):
    from build123d import Box, Pos

    size = [b - a for a, b in (x, y, z)]
    return (Pos(*((a + b) / 2 for a, b in (x, y, z))) * Box(*size)).solid()


def places(count=10, **change):
    """What the measurement of the edge says, 10 mm apart."""
    return [
        {
            "at_mm": (5.0 + 10 * i, 0, 0),
            "length_mm": 10.0,
            "gap_mm": 3.0,
            "up": (0, 0, 1),
            "out": (0, 1, 0),
            "middle_mm": (5.0 + 10 * i, 1.5, -BELOW),
        }
        | change
        for i in range(count)
    ]


def looked(others=(), edge=None, wrong=None, door=None):
    parts = Parts([])
    parts.shapes = {
        "door": door or block((0, 100), (-50, 0), (-20, 0)),
        "body": block((0, 100), (3, 50), (-20, 0)),
    } | dict(others)
    parts.boxes = {name: _box(shape) for name, shape in parts.shapes.items()}
    parts.roles = {name: name for name in parts.shapes} | {name: name for name in wrong or {}}
    parts.wrong = wrong or {}
    line = {"faults": [], "spacing_mm": 10.0}
    parts.seams = {"s": {"line": line, "places": edge or places(), "kinks": [], "dents": []}}
    return seam_depth(parts, ["door"], CHECK, [PLACE])


def test_a_gap_with_nothing_behind_it():
    (found,) = looked()
    assert found["status"] == "met" and "Nothing lies within 50 mm" in found["reason"]


@pytest.mark.parametrize(("deep", "status"), [(10, "not_met"), (15.9, "not_met"), (30, "met")])
def test_a_surface_behind_the_gap(deep, status):
    (found,) = looked({"frame": block((0, 100), (-50, 50), (-deep - 5, -deep))})
    assert (found["status"], found["value"]) == (status, pytest.approx(deep))
    assert found["worse"] == "lower" and "frame" in found["reason"]


def test_a_low_place_is_named_with_its_length():
    (found,) = looked({"pillar": block((30, 60), (-50, 50), (-25, -8))})
    assert found["status"] == "not_met" and found["length_mm"] == 30
    assert found["parts"] == ["door", "pillar"] and found["middle_mm"][0] == 45


def test_a_flange_under_half_of_the_gap_counts():
    """It ends before the middle, so a line down the middle alone passes beside it."""
    (found,) = looked({"flange": block((0, 100), (-10, 1), (-9, -8))})
    assert (found["status"], found["value"]) == ("not_met", pytest.approx(8))


def test_a_seal_may_fill_the_gap_and_nothing_else_may():
    plug = block((0, 100), (0.5, 2.5), (-10, 0.5))
    assert [f["status"] for f in looked({"seal": plug})] == ["met"]
    (found,) = looked({"trim": plug})
    assert found["status"] == "not_met" and found["value"] <= 0
    high = block((0, 100), (0.5, 2.5), (-10, 5))  # The line starts inside it.
    (found,) = looked({"trim": high})
    assert (found["status"], found["value"]) == ("not_met", 0)


def test_a_wall_that_leans_across_the_gap_is_no_surface_behind_it():
    from build123d import Plane, Polyline, extrude, make_face

    side = Polyline((-50, 0), (0, 0), (3, -20), (-50, -20), close=True)
    leaning = extrude(make_face(Plane.YZ * side), 100, dir=(1, 0, 0)).solid()
    (found,) = looked(door=leaning)
    assert found["status"] == "not_checked" and "leans across" in found["reason"]


def test_what_could_not_be_looked_at_does_not_pass():
    blind = places(3) + places(1, middle_mm=None, gap_mm=None)
    assert [f["status"] for f in looked(edge=blind)] == ["not_checked", "met"]
    nothing = places(2, up=None, out=None, middle_mm=None)
    assert [f["status"] for f in looked(edge=nothing)] == ["not_checked"]
    old = [{k: v for k, v in p.items() if k in ("at_mm", "length_mm", "gap_mm")} for p in places()]
    assert [f["status"] for f in looked(edge=old)] == ["not_checked"]


def test_a_part_that_is_missing_could_lie_behind():
    doubt, met = looked(wrong={"frame": "It was planned but is not in the build"})
    assert (doubt["status"], doubt["parts"]) == ("not_checked", ["door", "frame"])
    assert met["status"] == "met"
    assert [f["status"] for f in looked(wrong={"seal": "Its file cannot be read"})] == ["met"]
