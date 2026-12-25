"""The second look at two parts, for when the kernel finds nothing although they overlap."""

import importlib.util
import math
import random

import pytest

from ves.buildrules import kernel
from ves.buildrules.kernel import Parts, _box, no_shared_volume
from ves.buildrules.lines import WIDE, shared
from ves.buildrules.near import covered

pytestmark = [
    pytest.mark.cad,
    pytest.mark.skipif(
        importlib.util.find_spec("build123d") is None, reason="Optional CAD extra absent"
    ),
]


@pytest.fixture
def blind(monkeypatch):
    """The kernel's cut finds nothing and reports no error, as for some free surfaces."""
    monkeypatch.setattr(kernel, "shared_pieces", lambda *_: [])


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
    assert "the kernel finds 0 mm3" in found["reason"]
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
    for said, value in ((20.0, 5000), (4000.0, 4000)):
        monkeypatch.setattr(kernel, "shared_pieces", lambda *_, v=said: [(v, (24, 0, 0))])
        assert check(a, b)[0]["value"] == pytest.approx(value, rel=0.05)


def test_parts_that_touch_are_no_false_alarm():
    from build123d import Box, Cylinder, Pos, Rot, Sphere

    turned = Rot(20, 30, 40)
    pin, block = Cylinder(30, 80), Box(120, 120, 80) - Cylinder(30, 80)
    ball = Sphere(150)
    for a, b in (
        (Box(50, 50, 50), Pos(50, 5, 0) * Box(50, 50, 50)),
        (turned * Box(50, 50, 50), turned * (Pos(50, 5, 0) * Box(50, 50, 50))),
        (turned * pin.solid(), turned * block.solid()),
        (ball, Box(330, 330, 330) - ball),
    ):
        (found,) = check(a, b)
        assert found["status"] == "met", found
        assert "mm deep" in found["reason"]


def test_a_shallow_overlap_at_the_stated_size_is_never_missed(blind):
    from build123d import Box, Pos, Rot

    pick = random.Random(5)
    for _ in range(60):
        depth = 0.26  # Both parts are flat, so the triangles lie 0.1 mm off at most.
        turn = Rot(*(pick.uniform(0, 360) for _ in range(3)))
        by = Pos(*(pick.uniform(-1, 1) for _ in range(3)))
        a = by * turn * Box(40, 40, 40)
        b = by * turn * (Pos(3, 2, 30 - depth) * Box(WIDE, WIDE, 20))
        seen = shared(covered(a), covered(b))
        assert seen.depth <= depth and seen.sure.any()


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
            "not_checked", "The kernel finds no overlap, but lines through both parts do"
        )  # fmt: skip
    with monkeypatch.context() as change:
        change.setattr(kernel, "covered", lambda _: None)
        assert said(touching)[0] == "not_checked"
    with monkeypatch.context() as change:
        change.setattr(kernel, "shared", lambda *_: 1 / 0)
        assert said(touching)[0] == "not_checked"
    with monkeypatch.context() as change:
        rough = covered(a)[0], covered(a)[1] * 0 + 0.6
        change.setattr(kernel, "covered", lambda shape: rough if shape is a else covered(shape))
        assert said(touching)[0] == "met"
        change.setattr(kernel, "UNSEEN_MM", 0.7)
        assert "too uneven" in said(touching)[1]
