"""Rear views whose heights are shifted or that look slightly down."""

import pytest

np = pytest.importorskip("numpy", reason="Depth needs the cad extra")
pytest.importorskip("scipy", reason="Depth needs the cad extra")
pytest.importorskip("PIL", reason="Depth needs the cad extra")

from functools import cache  # noqa: E402

from parts import scene  # noqa: E402
from test_tilt import BOXES, SIZES  # noqa: E402

from ves.depth.guided import Mark, MarkLine  # noqa: E402
from ves.depth.marked import find_all  # noqa: E402
from ves.depth.rear import find_shift  # noqa: E402
from ves.depth.result import DepthPoints  # noqa: E402
from ves.depth.ridges import RidgeMark  # noqa: E402
from ves.depth.steps import StepMark  # noqa: E402
from ves.depth.tilt import Seen  # noqa: E402
from ves.depth.views import FRAMES  # noqa: E402

DOWN = 3.5  # Degrees that the rear view looks down.
# Upper edges: range along X in the side view, range across in the end views, height, place of the
# edge across for the left view, and along the vehicle for the rear view.
EDGES = {
    "cabin": ((-480, 80), (560, 594), 900, 600, -500),
    "floor": ((-1190, -1110), (700, 744), 180, 750, -1200),
    "trunk": ((-1090, -610), (440, 494), 560, 500, -1100),
    "fender": ((310, 590), (695, 745), 640, 750, 300),
}


@cache
def pictures(down=DOWN):
    return scene(BOXES, {"rear": down}, names=("top", "left", "front", "rear"))


def spot(view, across, z, along, down=DOWN):
    """Where a point shows, marked a little beside it. `along` is its X, for the rear view."""
    if view == "rear":
        z = z * np.cos(np.radians(down)) + along * np.sin(np.radians(down))
    picture = next(v for v in pictures(down) if v.name == view)
    rows, columns = picture.picture.shape
    sign = FRAMES[view][0][1] / picture.mm_per_pixel
    return (
        (across - picture.centre_mm[0]) * sign + (columns - 1) / 2 + 1.5,
        (rows - 1) / 2 - (z - picture.centre_mm[1]) / picture.mm_per_pixel - 1.5,
    )


def line(name, view, down=DOWN):
    x, y, z, _, along = EDGES[name]
    points = [spot(view, v, z, along, down) for v in (x if view == "left" else y)]
    return MarkLine(view=view, points=points, depth_mm=(along, along) if view == "rear" else None)


def mark(name, *views, called=None, down=DOWN):
    lines = [line(name, view, down) for view in views]
    return Mark(name=called or name, means="upper edge", source="test", lines=lines)


def measure(names, front=True):
    """Marks that show the side view to be straight, details of the rear view, and one alone."""
    marks = [mark(n, "left", "front", called=f"{n}-front") for n in ("cabin", "floor", "fender")]
    marks = (marks if front else []) + [mark(n, "left", "rear") for n in names]
    alone = mark("trunk", "rear", called="alone")
    points, _, _ = find_all(pictures(), [*marks, alone], [], SIZES, 3.0)
    return points, {m.name: next(v for v in m.lines if v.view == "rear") for m in points.marks[-1:]}


def test_a_rear_view_is_corrected_by_details_that_the_side_view_shows():
    points, rear = measure(EDGES)
    (shift,) = points.shifts
    assert (shift.checked, shift.corrected, shift.left_out) == (True, True, [])
    assert shift.degrees is None or shift.degrees == pytest.approx(DOWN, abs=1)
    assert (shift.x[0], shift.x[1]) == pytest.approx((-1200, 300), abs=10)
    assert {p.view for p in points.pictures if "shift" in p.warnings} == {"rear"}
    alone = rear["alone"]
    assert abs(alone.shown_mm - 560) > 25
    assert abs(alone.z_mm - 560) < 6 < alone.error_mm < 15
    assert not [c for c in points.concerns if c.reason in ("unchecked", "conflict")]
    assert DepthPoints.model_validate_json(points.model_dump_json()) == points


def test_the_front_view_alone_gives_a_height_that_the_rear_view_shows_too():
    marks = [mark(n, "left", "front", called=f"{n}-front") for n in ("cabin", "floor", "fender")]
    marks += [mark(n, "left", "rear") for n in EDGES]
    points, _, _ = find_all(pictures(), [*marks, mark("cabin", "front", "rear", called="both")],
                            [], SIZES, 3.0)  # fmt: skip
    found = next(m for m in points.marks if m.name == "both")
    ahead, behind = (next(v for v in found.lines if v.view == name) for name in ("front", "rear"))
    assert behind.z_mm is not None and behind.z_mm != ahead.z_mm
    assert (found.z_mm, found.error_mm) == pytest.approx((ahead.z_mm, ahead.error_mm))


def test_two_details_correct_nothing_but_are_listed():
    points, rear = measure(["cabin", "trunk"])
    (shift,) = points.shifts
    assert (shift.checked, shift.corrected, shift.bottom_mm) == (False, False, None)
    assert abs(rear["alone"].z_mm - 560) < 1.2 * rear["alone"].error_mm
    assert ("alone", "unchecked") in {(c.name, c.reason) for c in points.concerns}


def test_a_side_view_that_nobody_checked_does_not_check_the_rear_view():
    points, _ = measure(EDGES, front=False)
    assert (points.shifts[0].checked, points.shifts[0].compared) == (False, [])
    assert ("alone", "unchecked") in {(c.name, c.reason) for c in points.concerns}
    conflicts = [c for c in points.concerns if (c.name, c.reason) == ("trunk", "conflict")]
    assert {c.view for c in conflicts} == {"left", "rear"}
    shown = {c.view: c.shown_mm for c in conflicts}
    assert shown["left"] == pytest.approx(560, abs=5)
    assert shown["left"] - shown["rear"] > 25


def details(random, count, wrong=0):
    """Read 180 mm too low at the bottom and right at the top, as if scaled to a nearer part."""
    found = []
    for i in range(count):
        z, x = random.uniform(250, 1300), random.uniform(1700, 2300)
        off = random.choice([-60, 60]) if i < wrong else 0
        shown = z - 180 * (1400 - z) / 1250 + off + random.normal(0, 5)
        found.append(Seen(str(i), shown, 5, x - 5, x + 5, 0, z + random.normal(0, 5), 5))
    return found


def test_a_shift_and_a_stretch_are_found_and_errors_hold():
    random = np.random.default_rng(0)
    for count in (4, 6, 8):
        shifts = [
            find_shift("rear", details(random, count), (150, 1400), (-2300, 2300))
            for _ in range(60)
        ]
        assert np.mean([s.corrected for s in shifts]) > 0.9
        for shift in (s for s in shifts if s.corrected):
            z = random.uniform(400, 1200)
            value, error = shift.settle(z - 180 * (1400 - z) / 1250, 2000, 2000)
            assert abs(value - z) < 3 * np.hypot(error, 5)
            # Far from the details the unknown tilt makes a height unsure.
            assert shift.height(z, -2000, -2000)[1] > 60 or shift.data().degrees is not None


def test_a_wrong_detail_is_left_out_or_shows_in_the_error():
    random = np.random.default_rng(1)
    right = 0
    for _ in range(60):
        shift = find_shift("rear", details(random, 8, wrong=1), (150, 1400), (-2300, 2300))
        right += shift.left_out == ("0",)
    assert right > 45
    for _ in range(60):  # Among four it can hide.
        shift = find_shift("rear", details(random, 4, wrong=1), (150, 1400), (-2300, 2300))
        if shift.corrected:
            z = random.uniform(400, 1200)
            value, error = shift.settle(z - 180 * (1400 - z) / 1250, 2000, 2000)
            assert abs(value - z) < 6 * np.hypot(error, 5)


@pytest.mark.parametrize("down", [0.0, DOWN])
@pytest.mark.parametrize("count", [0, 1, 2, 4])
def test_steps_and_ridges_in_a_rear_view(count, down):
    """The top of the trunk as a step, and the end of a fender as an upright ridge."""
    marks = [
        mark(n, "left", "front", called=f"{n}-front", down=down)
        for n in ("cabin", "floor", "fender")
    ]
    marks += [mark(n, "left", "rear", down=down) for n in list(EDGES)[:count]]
    data = {"means": "test", "source": "test", "view": "rear"}
    top = [spot("rear", y, 560, -1100, down) for y in (-440, 440)]
    step = StepMark(name="trunk-top", outline=top, closed=False, depth_mm=(-1100, -1100), **data)
    middle = [spot("rear", 720, z, 300, down) for z in (260, 600)]
    ridge = RidgeMark(name="fender-end", points=middle, width_px=30, depth_mm=(300, 300), **data)
    points, _, _ = find_all(pictures(down), marks, [step], SIZES, 3.0, ridges=[ridge])
    (shift,), (step,), (ridge,) = points.shifts, points.steps, points.ridges
    assert (step.open, ridge.open, shift.checked) == (None, None, count == 4)
    off = max(abs(z - 560) for _, z in step.outline)
    listed = {c.name for c in points.concerns if c.reason == "unchecked"}
    if count == 4:
        assert off < 2 * step.tilt_error_mm and off < 12
        assert ridge.tilt_error_mm > 0 and not listed & {"trunk-top", "fender-end"}
    else:
        assert {"trunk-top", "fender-end"} <= listed
        if not down or count == 0:  # Nothing tells of a shift.
            assert (step.tilt_error_mm, ridge.tilt_error_mm) == (None, None)
