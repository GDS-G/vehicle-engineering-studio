"""Side pictures that look slightly down: how far, and what that does to the heights."""

import json
import tracemalloc
from functools import cache

import pytest

np = pytest.importorskip("numpy", reason="Depth needs the cad extra")
pytest.importorskip("scipy", reason="Depth needs the cad extra")
pytest.importorskip("PIL", reason="Depth needs the cad extra")

from parts import scene  # noqa: E402
from PIL import Image  # noqa: E402
from scipy import ndimage  # noqa: E402

from ves.depth.guided import Mark, MarkLine  # noqa: E402
from ves.depth.marked import find_all  # noqa: E402
from ves.depth.match import DepthError, fit  # noqa: E402
from ves.depth.request import run  # noqa: E402
from ves.depth.result import DepthPoints, Sizes  # noqa: E402
from ves.depth.snap import Edges  # noqa: E402
from ves.depth.steps import DepthLine, StepMark  # noqa: E402
from ves.depth.suggest import level_pieces  # noqa: E402
from ves.depth.tilt import Seen, StatedTilt, find_tilt  # noqa: E402
from ves.depth.views import FRAMES  # noqa: E402

SIZES = Sizes(x=(-1200, 1200), y=(-750, 750), z=(100, 900))


def both(x, y, z, tone):
    """The same box on both sides of the vehicle."""
    return [(x, y, z, tone), (x, (-y[1], -y[0]), z, tone)]


BOXES = [
    ((-1200, 1200), (-750, 750), (100, 180), 0.35),
    *both((300, 1100), (690, 750), (180, 640), 0.5),  # Fenders.
    *both((600, 800), (450, 620), (180, 780), 0.6),  # Towers.
    ((-500, 100), (-600, 600), (180, 900), 0.45),  # Cabin.
    ((-1100, -600), (-500, 500), (180, 560), 0.55),  # Trunk, which the front view does not show.
]
TRUE = {"fender": 640, "tower": 780, "cabin": 900, "floor": 180, "trunk": 560}


@cache
def pictures(tilt):
    return scene(BOXES, {"left": tilt})


def spot(name, across, z, tilt=0.0, y=0.0):
    """Column and row, two pixels off, of something at Y in a view that looks down by `tilt`."""
    view = next(v for v in pictures(tilt) if v.name == name)
    height, width = view.picture.shape
    if name == "left":
        z = z * np.cos(np.radians(tilt)) - y * np.sin(np.radians(tilt))
    column = (across - view.centre_mm[0]) * FRAMES[name][0][1] / view.mm_per_pixel
    row = (z - view.centre_mm[1]) / view.mm_per_pixel
    return column + (width - 1) / 2 + 1.5, (height - 1) / 2 - row - 1.5


def mark(name, x, y, tilt, at=None, front=True, mirror=None, **options):
    """The upper edge of a box. `y` is its range in the front view, `at` the place of the edge."""
    z, at = TRUE[name.split("-")[0]], y[1] if at is None else at
    lines = [MarkLine(view="left", points=[spot("left", v, z, tilt, at) for v in x], **options)]
    if front:
        lines.append(MarkLine(view="front", points=[spot("front", v, z) for v in y]))
    return Mark(name=name, means="upper edge", source="test", lines=lines, mirror=mirror)


def marks(tilt):
    """A line is seen at the far end of the far boxes, because their tops are seen."""
    return [
        mark("tower-near", (610, 790), (454, 616), tilt, mirror="tower-far"),
        mark("tower-far", (610, 790), (-616, -454), tilt, -620, mirror="tower-near"),
        mark("fender-near", (310, 590), (694, 746), tilt, mirror="fender-far"),
        mark("fender-far", (310, 590), (-746, -694), tilt, -750, mirror="fender-near"),
        mark("cabin", (-480, 80), (400, 590), tilt, 600),
        mark("floor", (-1150, 1150), (640, 680), tilt, 750),
    ]


def trunk(tilt, **options):
    return mark("trunk", (-1090, -610), (480, 500), tilt, 500, front=False, **options)


def left(found):
    return {m.name: m.lines[0] for m in found.marks}


def test_the_tilt_is_found_and_heights_are_corrected():
    free = trunk(3.5).model_copy(update={"name": "trunk-free"})
    given = [*marks(3.5), trunk(3.5, depth_mm=(500, 500)), free]
    points, _, _ = find_all(pictures(3.5), given, [], SIZES, 3.0)
    (tilt,) = points.tilts
    assert tilt.degrees == pytest.approx(3.5, abs=0.4)
    assert (tilt.corrected, tilt.left_out) == (True, [])
    assert tilt.across_mm == pytest.approx(92, abs=10)
    assert {p.view for p in points.pictures if p.warnings == ["tilt"]} == {"left"}
    lines = left(points)
    for name, line in lines.items():
        if name != "trunk-free":
            true = TRUE[name.split("-")[0]]
            assert line.z_mm == pytest.approx(true, abs=12)
            assert abs(line.z_mm - true) < 3 * line.error_mm
    assert abs(lines["cabin"].shown_mm - 900) > 50  # What it would have been.
    # Without a place across the vehicle a height stays unsure, and says so.
    assert lines["trunk-free"].tilt_error_mm > 20 > 5 * lines["trunk"].tilt_error_mm / 2
    assert all(m.open is None for m in points.marks)
    assert DepthPoints.model_validate_json(points.model_dump_json()) == points


def test_a_straight_view_is_left_alone():
    points, _, _ = find_all(pictures(0.0), marks(0.0), [], SIZES, 3.0)
    (tilt,) = points.tilts
    assert (tilt.degrees, tilt.corrected) == (pytest.approx(0, abs=0.2), False)
    assert not any(p.warnings for p in points.pictures)
    for name, line in left(points).items():
        assert (line.shown_mm, line.tilt_error_mm, line.far_side) == (None, None, False)
        assert line.z_mm == pytest.approx(TRUE[name.split("-")[0]], abs=4)


def test_the_upper_outline_of_such_a_view_is_not_the_near_fender():
    x, front = (820, 1090), [spot("front", 750, z) for z in (200, 630)]
    data = {"means": "top of the near fender", "source": "test", "view": "left", "closed": False}
    depths = [DepthLine(side="below", view="front", points=front)]
    steps = [
        StepMark(name=name, outline=[spot("left", v, 640, 3.5, y) for v in x], depths=d, **data)
        for name, y, d in (("near", 750, depths), ("far", -750, depths), ("far-free", -750, []))
    ]
    # The mark of the cabin claims its near edge too, but lies on the outline.
    wrong = mark("cabin", (-480, 80), (400, 590), 3.5, -600)
    given = [m for m in marks(3.5) if m.name != "cabin"]
    points, _, _ = find_all(pictures(3.5), [*given, wrong], steps, SIZES, 3.0)
    near, *far = points.steps
    assert (near.open, near.tilt_error_mm < near.error_mm < 15) == (None, True)
    assert [z for _, z in near.outline] == pytest.approx([640] * len(near.outline), abs=12)
    assert [(s.open, s.outline) for s in far] == [("far_side", [])] * 2
    line = left(points)["cabin"]
    assert (line.far_side, line.z_mm) == (True, None)
    assert points.tilts[0].left_out == ["cabin"]
    assert points.marks[-1].z_mm == pytest.approx(900, abs=5)  # From the front view.


def test_a_stated_tilt_needs_no_marks():
    """A view may look up as well: then the lower outline belongs to the far side."""
    stated = [StatedTilt(view="left", degrees=-3.0, error_degrees=0.3, source="test")]
    given = [trunk(-3.0, depth_mm=(500, 500))]
    points, _, _ = find_all(pictures(-3.0), given, [], SIZES, 3.0, stated=stated)
    (tilt,) = points.tilts
    assert (tilt.stated, tilt.corrected, tilt.compared) == (True, True, [])
    line = left(points)["trunk"]
    assert abs(line.shown_mm - 560) > 20
    assert abs(line.z_mm - 560) < min(3 * line.error_mm, 20)
    with pytest.raises(DepthError, match="stated once"):
        find_all(pictures(-3.0), given, [], SIZES, stated=stated * 2)


def test_one_wrong_mark_makes_no_tilt():
    random = np.random.default_rng(0)
    for _ in range(200):
        seen = []
        for i in range(int(random.integers(5, 9))):
            z, y = random.uniform(150, 850), random.uniform(-700, 700)
            off = random.choice([-60, 60]) if i == 0 else random.normal(0, 4)
            seen.append(Seen(str(i), z + off, 4, y - 5, y + 5, random.uniform(-900, 900), z, 4))
        tilt = find_tilt("left", seen, [], (100, 900), (-750, 750), None)
        assert not tilt.corrected
    assert find_tilt("left", seen[:1], [], (100, 900), (-750, 750), None) is None


def test_a_request_takes_a_tilt(tmp_path):
    files = []
    for view in pictures(3.5):
        Image.fromarray((view.picture * 255).round().astype(np.uint8)).save(
            tmp_path / f"{view.name}.png"
        )
        files.append({"view": view.name, "file": f"{view.name}.png", "mm_per_pixel": 2.0})
    data = {
        "purpose": "synthetic_test",
        "pictures": files,
        "sizes": SIZES.model_dump(),
        "marks": [trunk(3.5, depth_mm=(500, 500)).model_dump()],
        "tilts": [{"view": "left", "degrees": 3.5, "error_degrees": 0.3, "source": "test"}],
    }
    path = tmp_path / "request.json"
    path.write_text(json.dumps(data))
    found = run(path, tmp_path / "out")
    assert found.tilts[0].stated
    assert left(found)["trunk"].z_mm == pytest.approx(560, abs=15)
    path.write_text(json.dumps(data | {"marks": []}))
    with pytest.raises(ValueError, match="Tilts are used with marks only"):
        run(path, tmp_path / "other")


def test_a_likely_tilt_that_is_not_corrected_counts_as_an_error():
    """Four marks show the tilt, but that is too little to correct the heights."""
    names = {"fender-near", "fender-far", "cabin", "floor"}
    given = [m.model_copy(update={"mirror": None}) for m in marks(3.5) if m.name in names]
    points, _, _ = find_all(pictures(3.5), [*given, trunk(3.5)], [], SIZES, 3.0)
    (tilt,) = points.tilts
    assert not tilt.corrected
    assert {p.view for p in points.pictures if p.warnings == ["tilt"]} == {"left"}
    for name, line in left(points).items():
        assert line.z_mm == line.shown_mm
        assert abs(line.z_mm - TRUE[name.split("-")[0]]) < 2 * line.error_mm
    assert left(points)["trunk"].error_mm > 15
    assert [c.name for c in points.concerns if c.reason == "tilt"] == ["trunk"]


@pytest.mark.parametrize("degrees", [3.5, -3.5])
@pytest.mark.parametrize("reach", [(0.95, 0.6), (0.8, 0.3), (0.4, 0.4)])
def test_a_stated_tilt_takes_back_that_the_outline_is_taller(degrees, reach):
    """Without any shared mark: the ends of the outline lie on different sides of the middle."""
    half, slope = 900.0, float(np.tan(np.radians(degrees)))
    side = np.sign(degrees)
    low = 150 - slope * side * reach[0] * half
    high = 1450 + slope * side * reach[1] * half

    def shown(z, near):
        return 150 + (z - slope * near - low) * 1300 / (high - low)

    stated = StatedTilt(view="left", degrees=degrees, error_degrees=0.3, source="Test")
    tilt = find_tilt("left", [], [], (150, 1450), (-half, half), stated)
    assert tilt.corrected
    for z, near in ((300, 850), (800, 850), (1000, -700), (1300, 500)):
        value, error = tilt.height(shown(z, near), near, near)
        assert abs(value - z) < 2 * error
        if reach[0] > 0.7:  # Like the sills and the roof of a car.
            assert abs(value - z) < 12


def test_where_the_zero_of_a_picture_lies_is_no_size_difference():
    axis = fit(2, (-650.0, 650.0), (150.0, 1450.0), "written")
    assert (axis.longer, axis.difference) == (0.0, 800.0)
    assert fit(2, (-690.0, 688.0), (150.0, 1450.0), "written").longer == pytest.approx(78)


def alone(tilt, view):
    """Each mark with its line in this view only."""
    found = []
    for one in marks(tilt):
        lines = [line for line in one.lines if line.view == view]
        found += [one.model_copy(update={"lines": lines, "mirror": None})] if lines else []
    return found


def lies_on(suggestion, line):
    """Whether a mark is on the suggested edge: it is drawn a few pixels beside the true one."""
    (left, row), (right, other) = suggestion.points
    column, rough = np.mean(line.points, axis=0)
    return left - 5 <= column <= right + 5 and abs((row + other) / 2 - rough) <= 6


@pytest.mark.parametrize(("view", "other", "least"), [("left", "front", 5), ("front", "left", 6)])
def test_a_stated_tilt_suggests_where_another_view_shows_a_mark(view, other, least):
    given, truth = alone(3.5, view), {m.name: m for m in marks(3.5)}
    stated = [StatedTilt(view="left", degrees=3.5, error_degrees=0.3, source="test")]
    points, _, _ = find_all(pictures(3.5), given, [], SIZES, 3.0, stated=stated)
    right = 0
    for one in given:
        listed = [s for s in points.suggestions if s.name == one.name]
        assert len(listed) <= 5 and {s.view for s in listed} <= {other}
        assert all(abs(s.difference_mm) <= 2 * s.error_mm for s in listed)
        line = next((v for v in truth[one.name].lines if v.view == other), None)
        right += bool(line and any(lies_on(s, line) for s in listed[:2]))
    assert right >= least
    # Nothing was used: without a line the mark shows in one view as before.
    assert all([line.view for line in m.lines] == [view] for m in points.marks)
    assert points.tilts[0].compared == []


def test_without_a_known_tilt_nothing_is_suggested_and_heights_are_unchecked():
    points, _, _ = find_all(pictures(0.0), alone(0.0, "left"), [], SIZES, 3.0)
    assert (points.tilts, points.suggestions) == ([], [])
    unchecked = {c.name for c in points.concerns if c.reason == "unchecked"}
    assert unchecked == {m.name for m in points.marks if m.z_mm is not None} != set()
    both_views, _, _ = find_all(pictures(0.0), marks(0.0), [], SIZES, 3.0)
    assert not [c for c in both_views.concerns if c.reason == "unchecked"]


def test_a_suggestion_can_be_given_back_as_a_line(tmp_path):
    """Its points count in the pixels of the file, also with a box."""
    entries = []
    for view in pictures(3.5):
        grey = (np.pad(view.picture, ((7, 0), (11, 0)), mode="edge") * 255).round()
        Image.fromarray(grey.astype(np.uint8)).save(tmp_path / f"{view.name}.png")
        rows, columns = grey.shape
        entries.append(
            dict(view=view.name, file=f"{view.name}.png", mm_per_pixel=view.mm_per_pixel,
                 box=(11, 7, columns, rows), centre_mm=view.centre_mm)
        )  # fmt: skip
    mark_ = next(m for m in alone(3.5, "left") if m.name == "fender-near").model_dump(mode="json")
    mark_["lines"][0]["points"] = [(c + 11, r + 7) for c, r in mark_["lines"][0]["points"]]
    request = {
        "purpose": "synthetic_test", "pictures": entries, "sizes": SIZES.model_dump(),
        "agreement_mm": 3.0, "marks": [mark_],
        "tilts": [{"view": "left", "degrees": 3.5, "error_degrees": 0.3, "source": "test"}],
    }  # fmt: skip
    path = tmp_path / "request.json"
    path.write_text(json.dumps(request), "utf-8")
    first = run(path, tmp_path / "first").suggestions[0]
    mark_["lines"].append({"view": first.view, "points": first.points})
    path.write_text(json.dumps(request), "utf-8")
    found = run(path, tmp_path / "second")
    assert {v.view: v.status for v in found.marks[0].lines} == {
        "left": "snapped",
        "front": "snapped",
    }
    assert found.marks[0].z_mm == pytest.approx(640, abs=8)
    assert found.suggestions == []


def test_a_rough_painting_does_not_take_all_the_memory():
    """Its texture has far more edges than any drawing, and all of them are compared."""
    random = np.random.default_rng(0)
    rough = ndimage.gaussian_filter(random.normal(0, 1, (1200, 2400)), 1.2)
    edges = Edges(np.clip(0.5 + 0.12 * rough / rough.std(), 0, 1))
    tracemalloc.start()
    pieces = level_pieces(edges)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert 5000 < len(pieces) <= 20_000
    assert peak < 0.5e9  # Comparing each piece with every other one takes several times that.


def test_a_stated_tilt_with_a_large_error_checks_nothing():
    """The view looks 3.5 degrees down, so heights are up to 66 mm off."""
    given = alone(3.5, "left")
    for error, checked in ((0.3, True), (2.0, False), (15.0, False)):
        stated = StatedTilt(view="left", degrees=0.0, error_degrees=error, source="test")
        points, _, _ = find_all(pictures(3.5), given, [], SIZES, 3.0, stated=[stated])
        unsafe = {c.name for c in points.concerns if c.reason in ("unchecked", "tilt")}
        known = {m.name for m in points.marks if m.z_mm is not None}
        assert known and unsafe == (set() if checked else known)
        assert checked or points.suggestions == []


def test_a_mark_in_both_side_views_gets_each_suggestion_once():
    views = scene(BOXES, {}, names=("top", "left", "front", "right"))
    given = next(m for m in alone(0.0, "left") if m.name == "cabin")
    columns = views[3].picture.shape[1]
    across = [(columns - 1 - c, r) for c, r in given.lines[0].points]
    given = given.model_copy(
        update={"lines": [*given.lines, MarkLine(view="right", points=across)]}
    )
    stated = [
        StatedTilt(view=v, degrees=0.0, error_degrees=0.3, source="test") for v in ("left", "right")
    ]
    points, _, _ = find_all(views, [given], [], SIZES, 3.0, stated=stated)
    assert [v.z_mm is not None for v in points.marks[0].lines] == [True, True]
    listed = [tuple(s.points) for s in points.suggestions]
    assert 1 <= len(listed) == len(set(listed)) <= 5
