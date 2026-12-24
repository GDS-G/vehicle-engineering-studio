"""Ridges and pressed beads in the side of an invented body, and the list of unclear places."""

import json
from functools import cache

import pytest

np = pytest.importorskip("numpy", reason="Depth needs the cad extra")
pytest.importorskip("scipy", reason="Depth needs the cad extra")
pytest.importorskip("PIL", reason="Depth needs the cad extra")

from parts import body  # noqa: E402
from PIL import Image  # noqa: E402
from scipy import ndimage  # noqa: E402

from ves.depth.guided import Mark, MarkLine  # noqa: E402
from ves.depth.marked import find_all  # noqa: E402
from ves.depth.match import DepthError  # noqa: E402
from ves.depth.request import run  # noqa: E402
from ves.depth.result import DepthPoints, Sizes  # noqa: E402
from ves.depth.ridges import Light, RidgeMark  # noqa: E402
from ves.depth.steps import StepMark  # noqa: E402
from ves.depth.tilt import StatedTilt  # noqa: E402
from ves.depth.views import View  # noqa: E402

# Middle and size in the plane of the side, height, width of each flank, round.
SHAPES = {
    "level-out": ((-300, -200), (280, 30), 8, 9, False),
    "level-in": ((-300, 150), (280, 30), -8, 9, False),
    "up-out": ((60, 0), (30, 280), 8, 9, False),
    "up-in": ((300, 0), (30, 280), -8, 9, False),
}
LIGHT = Light(view="left", comes_from="above-right", source="test")


@cache
def pictures():
    return body(list(SHAPES.values()))[1]


def pixels(x, z):
    view = pictures()[1]
    height, width = view.picture.shape
    column = -(x - view.centre_mm[0]) / view.mm_per_pixel + (width - 1) / 2
    return column, (height - 1) / 2 - (z - view.centre_mm[1]) / view.mm_per_pixel


def ridge(name, **options):
    (x, y), (length, width), *_ = SHAPES[name]
    along = np.linspace(-120, 120, 5)
    level = length > width
    places = [(x + a, 400 + y) if level else (x, 400 + y + a) for a in along]
    off = (1.5, -1.0, 2.0, 0.5, -1.5)  # Marked by someone who does not measure well.
    points = [np.add(pixels(*p), o).tolist() for p, o in zip(places, off, strict=True)]
    data = {"name": name, "means": "bead", "source": "test", "view": "left"}
    width_px = 30 / pictures()[1].mm_per_pixel + 1.5
    return RidgeMark(**(data | {"points": points, "width_px": width_px} | options))


def test_ridges_have_a_line_a_width_and_a_direction_but_no_height():
    marks = [ridge(name, depth_mm=(100, 110)) for name in SHAPES]
    points, _, shown = find_all(pictures(), ridges=marks, lights=[LIGHT])
    assert len(shown) == 2 * len(marks)
    for found, (name, shape) in zip(points.ridges, SHAPES.items(), strict=True):
        assert (found.open, found.plane) == (None, "xz")
        upright = name.startswith("up")
        middle = shape[0][0] if upright else 400 + shape[0][1]
        across = [p[0] if upright else p[1] for p in found.line]
        assert across == pytest.approx([middle] * len(across), abs=5)
        assert found.width_mm == pytest.approx(30, abs=6)
        assert found.direction == ("raised" if name.endswith("out") else "pressed")
        assert found.direction_support >= 0.8
        assert found.height_mm is None
    # Nothing checks how far this side view is tilted.
    assert {c.reason for c in points.concerns} == {"unknown_height", "unchecked"}
    assert DepthPoints.model_validate_json(points.model_dump_json()) == points


def test_a_direction_needs_light_from_the_side():
    along = Light(view="left", comes_from="left", source="test")
    for lights, reason in (([], "light"), ([along], "light_along")):
        points, _, _ = find_all(pictures(), ridges=[ridge("level-out")], lights=lights)
        (found,) = points.ridges
        assert (found.direction, found.direction_unread) == (None, reason)
        reasons = ["unknown_direction", "unknown_height", "unknown_distance", "unchecked"]
        assert [c.reason for c in points.concerns] == reasons
        assert points.concerns[2].possible_mm == pytest.approx(
            (-108, 108), abs=3
        )  # Out to the beads.


def test_lines_without_shading_have_no_direction():
    """The two sides are drawn, but nothing shows which way the bead goes."""
    rows, _ = np.mgrid[:300, :600].astype(float)
    picture = np.full(rows.shape, 0.6)
    for row in (140, 164):
        picture += 0.25 * np.exp(-(((rows - row) / 1.6) ** 2))
    picture += np.random.default_rng(0).normal(0, 0.01, rows.shape)
    picture[:10] = picture[290:] = picture[:, :10] = picture[:, 590:] = 1

    views = [View("top", np.clip(picture, 0, 1), 1.0, (0.0, 0.0))]
    mark = ridge("level-out").model_copy(
        update={"view": "top", "points": [(100, 153), (300, 151), (500, 153)], "width_px": 25}
    )
    light = Light(view="top", comes_from="above", source="test")
    points, _, _ = find_all(views, ridges=[mark], lights=[light])
    (found,) = points.ridges
    assert (found.open, found.direction, found.direction_unread) == (None, None, "unclear")


def test_wrong_ridges_are_refused():
    mark = ridge("level-out")
    with pytest.raises(ValueError, match="too short"):
        ridge("level-out", width_px=250)
    with pytest.raises(DepthError, match="one light"):
        find_all(pictures(), ridges=[mark], lights=[LIGHT, LIGHT])
    with pytest.raises(DepthError, match="different names"):
        find_all(pictures(), ridges=[mark, mark])
    with pytest.raises(DepthError, match="missing"):
        find_all(pictures(), ridges=[mark.model_copy(update={"view": "rear"})])


def test_unclear_places_say_where_to_look():
    """An empty place, a frame of unknown depth, and a height on which two pictures disagree."""
    empty = [pixels(x, 60) for x in (-100, 100)]
    data = {"source": "test", "view": "left"}
    outline = [pixels(x, z) for x, z in ((-455, 180), (-145, 180), (-145, 220), (-455, 220))]
    steps = [
        StepMark(name="nothing", means="empty", outline=empty, closed=False, reach_px=5, **data),
        StepMark(name="frame", means="bead", outline=outline, **data),
    ]
    middle = pictures()[2].picture.shape[1] / 2
    ends = [pictures()[2].picture.shape[0] - 49, 49]  # Lower end of the front, upper of the side.
    lines = [
        MarkLine(view="front", points=[(middle - 60, ends[0]), (middle + 60, ends[0])]),
        MarkLine(view="left", points=[(300, ends[1]), (600, ends[1])]),
    ]
    mark = Mark(name="edge", means="end of the part", lines=lines, source="test")
    points, _, _ = find_all(pictures(), [mark], steps)
    listed = {(c.name, c.reason, c.side): c for c in points.concerns}
    assert ("nothing", "faint", None) in listed or ("nothing", "ambiguous", None) in listed
    frame = listed["frame", "unknown_depth", "inside"]
    assert frame.place_mm == (pytest.approx(-300, abs=2), None, pytest.approx(200, abs=2))
    left, top, right, bottom = frame.box
    assert left < min(p[0] for p in outline) < max(p[0] for p in outline) < right
    assert top < min(p[1] for p in outline) < max(p[1] for p in outline) < bottom
    conflict = listed["edge", "conflict", None]
    front = next(line for line in points.marks[0].lines if line.view == "front")
    assert (conflict.preferred_view, conflict.preferred_mm) == ("front", front.z_mm)


def test_a_distance_that_no_picture_shows_is_not_filled_in():
    """The front view shows an edge, but not how far along the vehicle it lies."""
    height, width = pictures()[2].picture.shape
    points = [(width / 2 + c, 49) for c in (-60, 60)]  # The upper end of the part.
    line = MarkLine(view="front", points=points)
    mark = Mark(name="bar", means="upper end", lines=[line], source="test")
    known = line.model_copy(update={"depth_mm": (-50, 50)})
    other = mark.model_copy(update={"name": "known", "lines": [known]})
    found, _, _ = find_all(pictures(), [mark, other], sizes=Sizes(x=(-600, 600), z=(0, 800)))
    bar, known = found.marks
    assert bar.z_mm == pytest.approx(800, abs=4)
    assert (bar.x, known.x) == (None, (-50, 50))
    assert bar.y == known.y == pytest.approx((-58, 58), abs=3)  # Without its ends.
    (concern,) = found.concerns
    assert (concern.name, concern.reason) == ("bar", "unknown_distance")
    assert concern.possible_mm == (-600, 600)


def test_a_line_on_a_surface_seen_nearly_edge_on_has_no_depth():
    """A roof rail: above Z = 200 the side leans in by 3 mm for each mm of height."""
    rows, columns = np.mgrid[:400, :700].astype(float)
    z = 350 - rows
    half = np.where(z < 200, 190, 190 - 3 * (z - 200))
    front = np.where((abs(columns - 350) < half) & (z > 0) & (z < 250), 0.5, 1.0)
    left = np.where((abs(columns - 350) < 300) & (z > 0) & (z < 250), 0.5, 1.0)
    left[(z > 0) & (z < 230) & (left < 1)] = 0.7
    left[(z > 0) & (z < 120) & (left < 1)] = 0.4
    top = np.where((abs(columns - 350) < 300) & (abs(rows - 200) < 190), 0.5, 1.0)
    views = []
    for name, picture, up in (("top", top, 0.0), ("left", left, 150.0), ("front", front, 150.0)):
        inside = ndimage.binary_erosion(picture < 1, iterations=3)
        picture = np.where((picture < 1) & ~inside, 0.1, picture)  # A dark line around it.
        views.append(View(name, ndimage.gaussian_filter(picture, 1), 1.0, (0.0, up)))
    edge = [(350 + 190 - 3 * max(v - 200, 0), 350 - v) for v in (20, 100, 200, 220, 245)]
    steps = [
        StepMark(
            name=name, means="line", source="test", view="left", closed=False,
            outline=[(80, 350 - v), (620, 350 - v)],
            depths=[{"side": "below", "view": "front", "points": edge}],
        )
        for name, v in (("rail", 230), ("belt", 120))
    ]  # fmt: skip
    found, _, _ = find_all(views, [], steps, Sizes(x=(-300, 300), y=(-190, 190), z=(0, 250)))
    rail, belt = found.steps
    assert (rail.surfaces[0].open, rail.surfaces[0].covers) == ("tangent", 0)
    assert rail.unknown == ["above", "below"]
    assert (belt.surfaces[0].open, belt.surfaces[0].steep) == (None, [])
    assert belt.surfaces[0].profile[0][1] == pytest.approx(190, abs=4)
    assert rail.surfaces[0].steep[0] == pytest.approx((210, 247), abs=10)
    assert [c.name for c in found.concerns if c.reason == "tangent"] == ["rail"]


def test_a_request_with_ridges_counts_in_pixels_of_the_file(tmp_path):
    view, corner = pictures()[1], (20, 30)
    height, width = view.picture.shape
    sheet = np.ones((height + corner[1], width + corner[0]))
    sheet[corner[1] :, corner[0] :] = view.picture
    Image.fromarray((sheet * 255).round().astype(np.uint8)).save(tmp_path / "left.png")
    top = pictures()[0]
    Image.fromarray((top.picture * 255).round().astype(np.uint8)).save(tmp_path / "top.png")
    mark = ridge("up-in").model_dump(mode="json")
    mark["points"] = [np.add(p, corner).tolist() for p in mark["points"]]
    box = [*corner, width + corner[0], height + corner[1]]
    request = {
        "purpose": "synthetic_test",
        "pictures": [
            {"view": "top", "file": "top.png", "mm_per_pixel": top.mm_per_pixel},
            {"view": "left", "file": "left.png", "mm_per_pixel": view.mm_per_pixel, "box": box},
        ],
        "sizes": {"x": [-600, 600], "z": [0, 800]},
        "ridges": [mark],
        "lights": [LIGHT.model_dump()],
    }
    (tmp_path / "request.json").write_text(json.dumps(request), "utf-8")
    found = run(tmp_path / "request.json", tmp_path / "out")
    assert found.ridges[0].direction == "pressed"
    assert [c.reason for c in found.concerns] == ["unknown_height", "unknown_distance", "unchecked"]
    concern = found.concerns[0]
    columns = [p[0] for p in mark["points"]]
    assert concern.box[0] == int(min(columns)) - corner[0] - 30 + corner[0]
    assert (tmp_path / "out" / "check-left.png").exists()


def test_a_ridge_in_a_tilted_side_view_needs_its_place_across():
    """The near side of a view that looks down is drawn too low, by its place times the slope."""
    tilt = StatedTilt(view="left", degrees=3, error_degrees=0.2, source="test")
    marks = [ridge("level-out", depth_mm=(100, 110)), ridge("level-in")]
    with pytest.raises(DepthError, match="written height"):
        find_all(pictures(), ridges=marks, stated=[tilt])
    sizes = Sizes(x=(-600, 600), z=(0, 800))
    straight, _, _ = find_all(pictures(), ridges=marks, sizes=sizes)
    tilted, _, _ = find_all(pictures(), ridges=marks, sizes=sizes, stated=[tilt])
    assert tilted.tilts[0].corrected
    known, unknown = tilted.ridges
    before = np.mean([p[1] for p in straight.ridges[0].line])
    after = np.mean([p[1] for p in known.line])
    assert 3 < after - before < 7  # 105 mm times the tangent of 3 degrees is 5.5 mm.
    assert known.tilt_error_mm < unknown.tilt_error_mm <= unknown.error_mm
    assert straight.ridges[0].tilt_error_mm is None


@pytest.mark.parametrize("ink", [False, True])
@pytest.mark.parametrize("height", [3, -3])
@pytest.mark.parametrize(("top", "flank"), [(16, 11), (20, 8), (28, 12)])
def test_the_width_of_the_flat_top_gives_no_wrong_direction(top, flank, height, ink):
    """The flanks beside a marked top are shaded; they are not the surface around the ridge."""
    rows, _ = np.mgrid[:300, :600].astype(float)
    away = abs(rows - 150)
    surface = height * np.clip((top / 2 + flank - away) / flank, 0, 1)
    slope = np.gradient(surface, axis=0)
    picture = 0.1 + 0.55 * (0.6 * slope + 0.8) / np.sqrt(1 + slope**2)  # Light from above.
    for edge in (top / 2, top / 2 + flank) if ink else ():
        picture *= 1 - 0.55 * np.exp(-(((away - edge) / 1.1) ** 2))
    picture = ndimage.gaussian_filter(picture, 0.8)
    picture += np.random.default_rng(0).normal(0, 0.01, rows.shape)
    picture[:10] = picture[290:] = picture[:, :10] = picture[:, 590:] = 1
    views = [View("top", np.clip(picture, 0, 1), 1.0, (0.0, 0.0))]
    data = {"means": "bead", "source": "test", "view": "top"}
    points = [(90, 151), (300, 149), (510, 150)]
    marks = [
        RidgeMark(name=name, points=points, width_px=width, **data)
        for name, width in (("outer", top + 2 * flank), ("inner", top))
    ]
    light = Light(view="top", comes_from="above", source="test")
    found, _, _ = find_all(views, ridges=marks, lights=[light])
    outer, inner = found.ridges
    assert outer.direction == ("raised" if height > 0 else "pressed")
    assert (inner.open, inner.direction, inner.direction_unread) == (None, None, "flanks")
    assert ("inner", "unknown_direction") in {(c.name, c.reason) for c in found.concerns}
