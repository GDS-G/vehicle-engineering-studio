"""The gap along a joint of two invented parts."""

import pytest

from ves.buildrules.kernel import Parts, joint_width

pytestmark = pytest.mark.cad


def looked(one, other, points, may_touch=False):
    parts = Parts([])
    parts.shapes = {"a": one, "b": other}
    place = {"name": "rear", "parts": ["a", "b"], "points": points}
    check = {"gap_mm": 3.0, "tolerance_mm": 0.5, "may_touch": may_touch}
    return joint_width(parts, ["a", "b"], check, [place])


def boxes(gap, pocket=0.0, bump=0.0):
    """Two bars along X with a gap in Z. A pocket makes it wider and a bump narrower for 100 mm."""
    from build123d import Box, Pos

    low, high = Pos(0, 0, -10) * Box(600, 30, 20), Pos(0, 0, gap + 10) * Box(600, 30, 20)
    if pocket:
        high -= Pos(150, 0, gap + pocket / 2) * Box(100, 30, pocket)
    if bump:
        low += Pos(-150, 0, bump / 2) * Box(100, 30, bump)
    return low.solid(), high.solid()


LINE = [(-295, 0, 1.5), (0, 0, 1.5), (295, 0, 1.5)]


def states(found):
    return [(f["status"], round(f["value"], 2)) for f in found]


def test_an_even_joint_is_met_even_if_the_line_lies_a_little_off():
    for off in (0, 1, -1):
        line = [(x, y + off, z + off) for x, y, z in LINE]
        assert states(looked(*boxes(3), line)) == [("met", 3), ("met", 3)]


def test_each_uneven_stretch_is_one_finding():
    found = looked(*boxes(3, pocket=2, bump=1), LINE)
    assert states(found) == [("not_met", 2), ("not_met", 5)]
    narrow, wide = found
    assert narrow["length_mm"] == pytest.approx(100, abs=12) and wide["length_mm"] > 80
    assert narrow["middle_mm"][0] == pytest.approx(-150, abs=10)
    assert wide["middle_mm"][0] == pytest.approx(150, abs=10)
    # The ends of the line are not neighbours.
    from build123d import Box, Pos

    low, high = boxes(3)
    for x in (-250, 250):
        high -= Pos(x, 0, 4) * Box(100, 30, 2)
    wide = [f for f in looked(low, high.solid(), LINE) if f["status"] == "not_met"]
    assert len(wide) == 2


def test_parts_that_touch_are_met_only_where_they_may():
    touching = boxes(0)
    line = [(x, y, 0) for x, y, _ in LINE]
    assert states(looked(*touching, line)) == [("not_met", 0), ("met", 0)]
    assert {f["status"] for f in looked(*touching, line, may_touch=True)} == {"met"}
    # A gap between touching stretches is no seam of the set width.
    found = looked(*boxes(0, pocket=1), line, may_touch=True)
    assert ("not_met", 1) in states(found)


def test_a_line_beside_the_parts_is_not_checked():
    (one,) = looked(*boxes(3), [(x, 60, z) for x, _, z in LINE])
    assert one["status"] == "not_checked" and "60 of 60" in one["reason"]
    past = looked(*boxes(3), [(0, 0, 1.5), (400, 0, 1.5)])
    assert [f["status"] for f in past] == ["not_checked", "met", "met"]
