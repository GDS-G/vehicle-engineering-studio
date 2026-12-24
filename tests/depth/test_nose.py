"""Lines on a nose that curves both ways: their place in three directions."""

from dataclasses import replace

import pytest

np = pytest.importorskip("numpy", reason="Depth needs the cad extra")
pytest.importorskip("scipy", reason="Depth needs the cad extra")
pytest.importorskip("PIL", reason="Depth needs the cad extra")

from parts import rounded  # noqa: E402

from ves.depth.marked import find_all  # noqa: E402
from ves.depth.result import DepthPoints, Sizes  # noqa: E402
from ves.depth.steps import DepthLine, StepMark  # noqa: E402
from ves.depth.views import FRAMES  # noqa: E402

SIZES = Sizes(x=(-600, 600), y=(-400, 400), z=(0, 500))


def pixels(view, across, up, shift=(2, -2)):
    height, width = view.picture.shape
    column = (across - view.centre_mm[0]) * FRAMES[view.name][0][1] / view.mm_per_pixel
    row = (up - view.centre_mm[1]) / view.mm_per_pixel
    return column + (width - 1) / 2 + shift[0], (height - 1) / 2 - row + shift[1]


def lamp(nose, views, shown=("left", "top")):
    top, left, front = views
    corners = [(200, 300), (340, 300), (340, 380), (200, 380)]
    lines = {
        "left": [pixels(left, float(nose(0, z)), z) for z in np.linspace(290, 390, 6)],
        "top": [pixels(top, float(nose(y, 250)), y) for y in np.linspace(190, 350, 6)],
    }
    return StepMark(
        name="lamp", means="edge of the lamp", source="test", view="front",
        outline=[pixels(front, *c) for c in corners],
        depths=[DepthLine(side="outside", view=v, points=lines[v]) for v in shown],
    )  # fmt: skip


def reasons(points):
    return {c.reason for c in points.concerns}


def test_a_lamp_on_a_curved_nose_has_a_place_in_three_directions():
    nose, views = rounded(plan=120, rise=40)
    points, _, _ = find_all(views, [], [lamp(nose, views)], SIZES)
    (step,) = points.steps
    assert (step.open, step.depth_axis, step.unknown) == (None, "x", ["inside"])
    (line,) = step.lines
    assert (line.side, line.views, line.covers) == ("outside", ("left", "top"), 1)
    x, y, z = np.array(line.points).T
    assert (y.min(), y.max(), z.min(), z.max()) == pytest.approx((200, 340, 300, 380), abs=5)
    assert x == pytest.approx(nose(y, z), abs=8)
    assert (abs(x - nose(y, z)) < 2 * np.array(line.errors_mm)).all()
    assert {s.second_to for s in step.surfaces} == {None}  # Neither one counts alone.
    assert x.min() < 520  # Each picture alone says 590, or 513 to 570.
    assert not {"outermost", "conflict"} & reasons(points)
    assert DepthPoints.model_validate_json(points.model_dump_json()) == points


def test_a_lamp_at_the_tail_as_the_rear_view_shows_it():
    nose, views = rounded(plan=120, rise=40)
    front = lamp(nose, views)
    wide = {v.name: v.picture.shape[1] - 1 for v in views}
    turned = [
        replace(v, picture=v.picture[:, ::-1], name="rear" if v.name == "front" else v.name)
        for v in views
    ]
    turn = lambda name, points: [(wide[name] - c, r) for c, r in points]  # noqa: E731
    rear = StepMark(
        name="lamp", means="edge of the lamp", source="test", view="rear",
        outline=turn("front", front.outline),
        depths=[
            line.model_copy(update={"points": turn(line.view, line.points)})
            for line in front.depths
        ],
    )  # fmt: skip
    points, _, _ = find_all(turned, [], [rear], SIZES)
    (line,) = points.steps[0].lines
    x, y, z = np.array(line.points).T
    assert x == pytest.approx(-nose(y, z), abs=8)
    assert (y.min(), y.max()) == pytest.approx((200, 340), abs=5)
    assert "unchecked" in reasons(points)  # Nothing confirms the heights of the rear view.


def test_one_view_alone_shows_only_the_outermost_place():
    nose, views = rounded(plan=120, rise=40)
    for shown in ("left", "top"):
        points, _, _ = find_all(views, [], [lamp(nose, views, [shown])], SIZES)
        assert points.steps[0].lines == []
        (found,) = [c for c in points.concerns if c.reason == "outermost"]
        assert (found.name, found.view, found.side) == ("lamp", "front", "outside")


@pytest.mark.parametrize("tone", [1.0, 0.75])
def test_the_back_edge_of_a_lamp_is_not_the_outer_edge(tone):
    """Also not if its glass is as white as the paper."""
    nose, views = rounded(plan=120, rise=40, glass=(80, tone))
    good = lamp(nose, views)
    left = next(v for v in views if v.name == "left")
    wrong = [pixels(left, float(nose(0, z)) - 80, z) for z in np.linspace(290, 390, 6)]
    side, top = good.depths
    bad = good.model_copy(update={"depths": [side.model_copy(update={"points": wrong}), top]})
    points, _, _ = find_all(views, [], [bad], SIZES)
    seen, above = points.steps[0].surfaces
    assert (seen.outermost, above.outermost) == (False, True)
    assert seen.beside_paper == (tone == 1.0)
    assert points.steps[0].lines == []
    (found,) = [c for c in points.concerns if c.reason == "inner"]
    assert (found.name, found.view, found.side) == ("lamp", "left", "outside")
    points, _, _ = find_all(views, [], [good], SIZES)
    assert len(points.steps[0].lines) == 1
    assert "inner" not in reasons(points)


@pytest.mark.parametrize("corner", [2, 9])
def test_the_error_covers_a_nose_like_a_box_too(corner):
    """Two pictures do not show how the surface runs between them at a corner."""
    nose, views = rounded(plan=150, rise=150, corner=corner)
    points, _, _ = find_all(views, [], [lamp(nose, views)], SIZES)
    (line,) = points.steps[0].lines
    x, y, z = np.array(line.points).T
    off = abs(x - nose(y, z))
    assert (off < 2.5 * np.array(line.errors_mm)).all()
    assert "corner" in reasons(points)
    assert (off.max() > 15) == (corner == 9)
