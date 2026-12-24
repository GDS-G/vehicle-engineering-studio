"""Closed outlines in the top view: a hood that slopes and has a crown, on an invented vehicle."""

import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy", reason="Depth needs the cad extra")
pytest.importorskip("scipy", reason="Depth needs the cad extra")
pytest.importorskip("PIL", reason="Depth needs the cad extra")

from PIL import Image  # noqa: E402
from scipy import ndimage  # noqa: E402

from ves.depth.marked import find_all  # noqa: E402
from ves.depth.plan import EndLine, leans  # noqa: E402
from ves.depth.request import run  # noqa: E402
from ves.depth.result import DepthPoints, Sizes  # noqa: E402
from ves.depth.steps import DepthLine, StepMark  # noqa: E402
from ves.depth.tilt import StatedTilt  # noqa: E402
from ves.depth.views import FRAMES, View  # noqa: E402

SIZES = Sizes(x=(-600, 600), y=(-400, 400), z=(0, 500))
HOOD = ((150, 500), (-300, 300))  # Along X and Y.
CROWN = (50, 50)  # Lower at the side of the vehicle, at the rear and the front edge of the hood.
PIXEL = 2.0


def ridge(x):
    """Height of the vehicle in its middle plane."""
    return np.interp(x, [-600, -500, 0, 100, 560, 600], [300, 480, 500, 330, 240, 200])


def surface(x, y):
    return ridge(x) - np.interp(x, HOOD[0], CROWN) * (np.asarray(y) / 400) ** 2


def grid(across, up, middle=0.0):
    columns = np.arange(-across, across, PIXEL) + PIXEL / 2
    rows = np.arange(-up, up, PIXEL)[::-1] + PIXEL / 2 + middle
    return np.meshgrid(columns, rows)


def finish(name, solid, lines, middle, tone=0.6):
    shade = np.where(solid, tone, 1.0)
    shade[solid & (ndimage.distance_transform_edt(solid) * PIXEL < 5)] = 0.25
    shade[lines & solid] = 0.2
    picture = ndimage.gaussian_filter(shade, 0.8)
    picture += np.random.default_rng(1).normal(0, 0.008, picture.shape)
    return View(name, np.clip(picture, 0, 1), PIXEL, middle)


def vehicle(top_hood=HOOD, tilt=0.0, fender=0):
    """Top, left and front pictures. `top_hood` is where the top picture draws the hood.

    `fender` is by how much the side view shows something higher beside the hood, everywhere or as
    a function of X.
    """
    (x0, x1), (y0, y1) = HOOD
    x, y = grid(720, 520)
    (a, b), (c, d) = top_hood
    away = np.minimum(np.minimum(x - a, b - x), np.minimum(y - c, d - y))
    top = finish("top", (abs(x) < 600) & (abs(y) < 400), abs(away) < 3, (0.0, 0.0))
    across, z = grid(720, 380, 250)
    x = -across
    slope = np.tan(np.radians(tilt))
    # Seen a little from above, a place shows the lower the nearer it is to the viewer (left, +Y).
    sides = np.linspace(-400, 400, 81)
    upper = np.max([surface(x[0], s) - slope * s for s in sides], axis=0)
    fender = fender if callable(fender) else lambda x, high=fender: high * ((x > 100) & (x < 560))
    upper = upper + fender(x[0])
    solid = (abs(x) < 600) & (z < upper) & (z > -slope * 400)
    edges = [(abs(x - e) < 3) & (abs(z - ridge(e) + 60) < 60) for e in (x0, x1)]
    left = finish("left", solid, edges[0] | edges[1], (0.0, 250.0))
    y, z = grid(520, 380, 250)
    solid = (abs(y) < 400) & (z > 0) & (z < surface(0, y))
    rear = (abs(z - surface(x0, y)) < 3) | (abs(z - surface(x1, y)) < 3)
    rear &= (y > y0) & (y < y1)
    low, high = surface(x1, y0), surface(x0, y0)
    flanks = ((abs(y - y0) < 3) | (abs(y - y1) < 3)) & (z > low) & (z < high)
    front = finish("front", solid, rear | flanks, (0.0, 250.0))
    return [top, left, front]


def pixels(views, name, across, up, shift=(2, -2)):
    view = next(v for v in views if v.name == name)
    height, width = view.picture.shape
    column = (across - view.centre_mm[0]) * FRAMES[name][0][1] / view.mm_per_pixel
    row = (up - view.centre_mm[1]) / view.mm_per_pixel
    return column + (width - 1) / 2 + shift[0], (height - 1) / 2 - row + shift[1]


def end(views, side, off=0):
    (x0, x1), (y0, y1) = HOOD
    if side in ("left", "right"):
        y = y1 if side == "left" else y0
        points = [(y + off, z) for z in (surface(x1, y) + 8, surface(x0, y) - 8)]
        view = "front"
    else:
        x = x1 if side == "ahead" else x0
        points, view = [(x + off, ridge(x) - v) for v in (110, 15)], "left"
    return EndLine(side=side, view=view, points=[pixels(views, view, *p) for p in points])


def along(views, fender=0, **options):
    """The upper edge of the hood in the side view."""
    points = [pixels(views, "left", x, ridge(x) + fender) for x in (140, 260, 380, 510)]
    return DepthLine(side="inside", view="left", points=points, **options)


def across(views, at="behind", **options):
    """The rear or the front edge of the hood in the front view."""
    x = HOOD[0][at == "ahead"]
    points = [pixels(views, "front", y, surface(x, y)) for y in np.linspace(-295, 295, 9)]
    where = options or {"at": at}
    return DepthLine(side="inside", view="front", points=points, **where)


def hood(views, drawn=HOOD, ends=("ahead", "behind", "left", "right"), depths=None, **options):
    (a, b), (c, d) = drawn
    corners = [(a, c), (b, c), (b, d), (a, d)]
    data = dict(
        name="hood", means="gap around the hood", source="test", view="top",
        outline=[pixels(views, "top", *p) for p in corners],
        ends=[end(views, side) if isinstance(side, str) else side for side in ends],
        depths=[along(views), across(views)] if depths is None else depths,
    )  # fmt: skip
    return StepMark(**(data | options))


def measure(views, step, **options):
    points, _, shown = find_all(views, [], [step], SIZES, **options)
    assert DepthPoints.model_validate_json(points.model_dump_json()) == points
    return points.steps[0], points.concerns, shown


def extent(step):
    return np.array([np.min(step.outline, axis=0), np.max(step.outline, axis=0)]).T.ravel()


def reasons(concerns):
    return {(c.reason, c.side) for c in concerns}


def test_a_hood_has_its_place_in_three_directions():
    views = vehicle()
    step, concerns, shown = measure(views, hood(views))
    assert (step.view, step.plane, step.depth_axis, step.toward) == ("top", "xy", "z", 1)
    assert step.open is None
    assert extent(step) == pytest.approx([150, 500, -300, 300], abs=5)
    assert [e.open for e in step.ends] == [None] * 4
    (line,) = step.lines
    assert (line.views, line.covers) == (("front", "left"), 1)
    x, y, z = np.array(line.points).T
    assert z == pytest.approx(surface(x, y), abs=6)
    assert (abs(z - surface(x, y)) < 2 * np.array(line.errors_mm)).all()
    assert {s.second_to for s in step.surfaces} == {None}  # Each shows what the other does not.
    assert step.unknown == ["outside"]
    assert len(shown) == 7  # The outline, two heights and four ends, for the check pictures.
    assert not {r for r, _ in reasons(concerns)} & {"conflict", "outermost", "inner", "stretched"}


def test_the_front_view_counts_for_the_width_and_the_difference_is_reported():
    drawn = ((150, 500), (-330, 330))
    views = vehicle(drawn)
    step, concerns, _ = measure(views, hood(views, drawn))
    assert extent(step) == pytest.approx([150, 500, -300, 300], abs=5)
    ends = {e.side: e for e in step.ends}
    assert ends["left"].place_mm == pytest.approx(300, abs=4)
    assert ends["left"].shown_mm == pytest.approx(330, abs=5)
    assert [ends[s].open for s in ("ahead", "behind", "left", "right")] == [
        None, None, "conflict", "conflict",
    ]  # fmt: skip
    (found,) = (c for c in concerns if (c.reason, c.side) == ("conflict", "left"))
    assert (found.view, found.preferred_view) == ("front", "front")
    assert found.preferred_mm == ends["left"].place_mm
    assert found.shown_mm == ends["left"].shown_mm
    x, y, z = np.array(step.lines[0].points).T  # The heights follow the corrected places.
    assert z == pytest.approx(surface(x, y), abs=6)


def test_an_end_that_no_other_view_shows_stays_and_is_named():
    drawn = ((150, 500), (-330, 330))
    views = vehicle(drawn)
    step, concerns, _ = measure(views, hood(views, drawn, ends=("left",)))
    assert extent(step) == pytest.approx([150, 500, -330, 300], abs=5)
    expected = {("unchecked", side) for side in ("ahead", "behind", "right")}
    assert expected <= reasons(concerns)
    step, concerns, _ = measure(views, hood(views, drawn, ends=()))
    assert extent(step) == pytest.approx([150, 500, -330, 330], abs=5)
    assert ("unchecked", None) in reasons(concerns)


def test_an_end_without_an_edge_changes_nothing_and_is_named():
    views = vehicle()
    nowhere = EndLine(
        side="ahead", view="left", points=[pixels(views, "left", 330, z) for z in (120, 60)]
    )
    step, concerns, _ = measure(views, hood(views, ends=(nowhere, "behind")))
    assert extent(step) == pytest.approx([150, 500, -300, 300], abs=5)
    assert step.ends[0].open == "unmeasured"
    assert step.ends[0].place_mm is None
    assert ("faint", "ahead") in reasons(concerns)


def test_ends_that_pass_each_other_are_not_used():
    views = vehicle()
    wrong = end(views, "ahead").model_copy(update={"side": "behind"})
    other = end(views, "behind").model_copy(update={"side": "ahead"})
    step, concerns, _ = measure(views, hood(views, ends=(wrong, other)))
    assert extent(step) == pytest.approx([150, 500, -300, 300], abs=5)
    assert {("misplaced", "ahead"), ("misplaced", "behind")} <= reasons(concerns)


def test_one_view_of_the_height_is_not_the_whole_height():
    views = vehicle()
    for depth in (along(views), across(views)):
        step, concerns, _ = measure(views, hood(views, depths=[depth]))
        assert step.lines == []
        assert ("outermost", "inside") in reasons(concerns)


def test_two_views_that_disagree_about_the_height_are_reported():
    views = vehicle()
    roof = DepthLine(
        side="inside", view="front", at="behind",
        points=[pixels(views, "front", y, surface(0, y)) for y in np.linspace(-295, 295, 9)],
    )  # fmt: skip
    step, concerns, _ = measure(views, hood(views, depths=[along(views), roof]))
    assert step.open == "conflict"
    (found,) = (c for c in concerns if c.reason == "conflict")
    assert found.preferred_view == "front"


def heights(step):
    x, y, z = np.array(step.lines[0].points).T
    return z - surface(x, y), np.array(step.lines[0].errors_mm)


@pytest.mark.parametrize("fender", (15, 30, 60))
def test_a_fender_above_the_hood_is_found_with_the_front_view(fender):
    views = vehicle(fender=fender)
    step, concerns, _ = measure(views, hood(views, depths=[along(views, fender), across(views)]))
    away, errors = heights(step)
    assert abs(away).max() < 8  # The front view counts.
    assert (abs(away) < 2 * errors).all()
    assert (step.open == "conflict") == (fender > 15)
    assert ("conflict" in {c.reason for c in concerns}) == (fender > 15)


@pytest.mark.parametrize("crown", ((10, 50), (20, 80), (80, 20)))
def test_a_crown_that_changes_along_the_hood(monkeypatch, crown):
    monkeypatch.setitem(globals(), "CROWN", crown)
    views = vehicle()
    one, concerns, _ = measure(views, hood(views))
    away, errors = heights(one)
    assert (abs(away) < 2 * errors).all()
    assert one.lines[0].corner_mm > 10
    assert ("corner", "inside") in reasons(concerns)
    lines = [along(views), across(views), across(views, "ahead")]
    both, concerns, _ = measure(views, hood(views, depths=lines))
    away, errors = heights(both)
    assert abs(away).max() < 8
    assert (abs(away) < 2 * errors).all()
    assert both.open is None
    assert [s.at for s in both.surfaces] == [None, "behind", "ahead"]
    assert ("corner", "inside") not in reasons(concerns)


def test_a_fender_that_rises_only_between_the_edges():
    def fender(x):
        return 35 * np.clip(1 - ((x - 325) / 150) ** 2, 0, None)

    views = vehicle(fender=fender)
    places = np.linspace(145, 505, 13)
    upper = along(views).model_copy(
        update={"points": [pixels(views, "left", x, ridge(x) + fender(x)) for x in places]}
    )
    edges = [upper, across(views), across(views, "ahead")]
    step, concerns, _ = measure(views, hood(views, depths=edges))
    assert step.lines[0].unchecked == pytest.approx(1, abs=0.05)
    assert ("side_view_only", "inside") in reasons(concerns)  # No picture shows that it is wrong.
    front = views[2].picture.copy()  # A line across the middle of the hood.
    y, z = grid(520, 380, 250)
    front[(abs(z - surface(325, y)) < 3) & (abs(y) < 300)] = 0.2
    views[2] = replace(views[2], picture=front)
    points = [pixels(views, "front", y, surface(325, y)) for y in np.linspace(-295, 295, 9)]
    middle = DepthLine(side="inside", view="front", points=points, depth_mm=(320, 330))
    for lines in ([*edges, middle], [middle, *edges]):
        step, concerns, _ = measure(views, hood(views, depths=lines))
        away, errors = heights(step)
        assert abs(away).max() < 15
        assert (abs(away) < 2 * errors).mean() > 0.95
        assert step.open == "conflict"
        assert step.lines[0].unchecked == pytest.approx(0.5, abs=0.05)
        assert ("side_view_only", "inside") not in reasons(concerns)


def test_a_line_across_the_hood_may_lie_at_a_stated_place():
    views = vehicle()
    line = across(views, depth_mm=(145, 155))
    step, _, _ = measure(views, hood(views, depths=[along(views), line]))
    assert step.surfaces[1].at_mm == (145, 155)
    assert abs(heights(step)[0]).max() < 8
    wrong = across(views, at="behind").model_copy(update={"at": "ahead"})
    step, _, _ = measure(views, hood(views, depths=[along(views), wrong]))
    assert step.open == "conflict"  # The rear edge does not lie at the front one.


def test_heights_from_a_side_view_that_looks_down_are_corrected():
    views = vehicle(tilt=3.5)
    stated = [StatedTilt(view="left", degrees=3.5, error_degrees=0.3, source="test")]
    marks = [pixels(views, "left", x, ridge(x) + 0.0612 * 60) for x in (140, 260, 380, 510)]
    line = DepthLine(side="inside", view="left", points=marks, depth_mm=(-120, 0))
    step, concerns, _ = measure(views, hood(views, depths=[line, across(views)]), stated=stated)
    x, y, z = np.array(step.lines[0].points).T
    assert z == pytest.approx(surface(x, y), abs=15)
    wide = line.model_copy(update={"depth_mm": None})
    loose, _, _ = measure(views, hood(views, depths=[wide, across(views)]), stated=stated)
    assert loose.surfaces[0].error_mm > step.surfaces[0].error_mm


def test_a_rear_view_shows_the_width_with_left_and_right_the_right_way_round():
    drawn = ((150, 500), (-300, 340))  # Only its left side is wrong.
    views = vehicle(drawn)
    rear = replace(views[2], name="rear", picture=views[2].picture[:, ::-1])
    views = [*views[:2], rear]
    ends = []
    for side, y in (("left", 300), ("right", -300)):
        points = [pixels(views, "rear", y, z) for z in (surface(500, y) + 8, surface(150, y) - 8)]
        ends.append(EndLine(side=side, view="rear", points=points))
    step, _, _ = measure(views, hood(views, drawn, ends=ends, depths=[along(views)]))
    assert extent(step) == pytest.approx([150, 500, -300, 300], abs=5)
    assert [e.open for e in step.ends] == ["conflict", None]


def test_a_request_counts_the_ends_from_the_corner_of_each_box(tmp_path):
    views, corner = vehicle(), (20, 30)
    entries = []
    for view in views:
        height, width = view.picture.shape
        sheet = np.ones((height + corner[1], width + corner[0]))
        sheet[corner[1] :, corner[0] :] = view.picture
        Image.fromarray((sheet * 255).round().astype(np.uint8)).save(tmp_path / f"{view.name}.png")
        box = [*corner, width + corner[0], height + corner[1]]
        entry = {"view": view.name, "file": f"{view.name}.png", "box": box}
        entries.append(entry | {"mm_per_pixel": view.mm_per_pixel})
    data = hood(views).model_dump(mode="json")
    data["outline"] = [np.add(p, corner).tolist() for p in data["outline"]]
    for line in (*data["ends"], *data["depths"]):
        line["points"] = [np.add(p, corner).tolist() for p in line["points"]]
    request = {
        "purpose": "synthetic_test", "pictures": entries, "sizes": SIZES.model_dump(),
        "steps": [data],
    }  # fmt: skip
    (tmp_path / "request.json").write_text(json.dumps(request), "utf-8")
    (step,) = run(tmp_path / "request.json", tmp_path / "out").steps
    assert extent(step) == pytest.approx([150, 500, -300, 300], abs=5)
    assert len(step.lines) == 1
    assert (tmp_path / "out" / "check-front.png").exists()


def test_a_flank_that_still_leans_outward_at_its_end():
    picture = SimpleNamespace(to_mm=np.asarray, view=SimpleNamespace(mm_per_pixel=2.0))
    up = np.linspace(0, 90, 40)

    def line(out):
        return SimpleNamespace(points=np.column_stack([out, up]))

    assert leans(picture, line(200 + up / 3), 1)
    assert leans(picture, line(-200 - up / 3), -1)
    assert leans(picture, line(200 - up / 3), 1)  # At its lower end.
    assert not leans(picture, line(200 + 0 * up), 1)
    assert not leans(picture, line(200 - ((up - 45) / 10) ** 2), 1)  # Farthest in its middle.


def test_wrong_marks_are_refused():
    views = vehicle()
    good = hood(views).model_dump()
    line = end(views, "left").model_dump()
    for change, match in (
        ({"closed": False}, "seam"),
        ({"ends": [line, line]}, "once"),
        ({"ends": [line | {"view": "left"}]}, "does not show"),
        ({"ends": [line | {"points": [(100, 100), (200, 101)]}]}, "runs up"),
        ({"view": "left", "depths": []}, "top view"),
        ({"depths": [across(views).model_dump() | {"at": None}]}, "where a line across"),
        ({"depths": [along(views).model_dump() | {"at": "ahead"}]}, "end view"),
    ):
        with pytest.raises(ValueError, match=match):
            StepMark.model_validate(good | change)
