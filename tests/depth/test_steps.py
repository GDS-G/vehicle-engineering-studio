"""Steps in the side of an invented vehicle body: door frames, rockers and their depths."""

import json
from dataclasses import replace
from functools import cache

import pytest

np = pytest.importorskip("numpy", reason="Depth needs the cad extra")
pytest.importorskip("scipy", reason="Depth needs the cad extra")
pytest.importorskip("PIL", reason="Depth needs the cad extra")

from parts import body  # noqa: E402
from PIL import Image  # noqa: E402
from scipy import ndimage  # noqa: E402

from ves.depth.guided import Station, fit_marked  # noqa: E402
from ves.depth.marked import find_all  # noqa: E402
from ves.depth.match import DepthError, find_faces  # noqa: E402
from ves.depth.request import run  # noqa: E402
from ves.depth.result import DepthPoints, Sizes  # noqa: E402
from ves.depth.snap import Edges, snap_level, soft_extent  # noqa: E402
from ves.depth.steps import DepthLine, StepMark, snap_open  # noqa: E402
from ves.depth.views import FRAMES, View  # noqa: E402

# Middle and size in the plane of the side, step out of the skin, flank width, round.
OUTER = ((-50, 50), (420, 440), -15, 0, False)  # From Z = 230 to 670.
INNER = ((-50, 50), (360, 380), -40, 0, False)
ROCKER = ((0, -350), (1300, 100), -30, 0, False)  # Along the whole side, up to Z = 100.
SKIN = 100  # Distance of the side from the middle plane.
CROWN = 25


@cache
def pictures(crown=0):
    return body([OUTER, INNER, ROCKER], crown=crown)[1]


def silhouette(z, crown=0):
    return SKIN + crown * (1 - ((z - 400) / 400) ** 2)


def sizes(crown=0):
    y = SKIN + crown
    return Sizes(x=(-600, 600), y=(-y, y), z=(0, 800))


def pixels(name, across, up, crown=0, shift=(3, -3)):
    """Column and row, a few pixels off, as from someone who does not measure well."""
    view = next(v for v in pictures(crown) if v.name == name)
    height, width = view.picture.shape
    column = (across - view.centre_mm[0]) * FRAMES[name][0][1] / view.mm_per_pixel
    row = (up - view.centre_mm[1]) / view.mm_per_pixel
    return column + (width - 1) / 2 + shift[0], (height - 1) / 2 - row + shift[1]


def frame(shape, name, crown=0, **options):
    (x, y), (length, width) = shape[:2]
    signs = ((-1, -1), (1, -1), (1, 1), (-1, 1))
    outline = [pixels("left", x + a * length / 2, 400 + y + b * width / 2, crown) for a, b in signs]
    data = {"name": name, "means": "edge", "source": "test", "view": "left", "outline": outline}
    return StepMark(**(data | options))


def side(which, low, high, off=0, crown=0, **options):
    """The outer edge of the front picture between two heights."""
    heights = np.linspace(low, high, 9 if crown else 2)
    points = [pixels("front", silhouette(z, crown) + off, z, crown) for z in heights]
    return DepthLine(side=which, view="front", points=points, **options)


def rocker(*depths, crown=0):
    outline = [pixels("left", x, 100, crown) for x in (-590, 590)]
    data = {"name": "rocker", "means": "top of the rocker", "source": "test", "view": "left"}
    return StepMark(outline=outline, closed=False, depths=depths, **data)


def test_a_door_frame_has_two_outlines_and_only_the_depth_that_is_seen():
    steps = [
        frame(OUTER, "outer", depths=[side("outside", 230, 670)]),
        frame(INNER, "inner", within="outer"),
    ]
    points, _, _ = find_all(pictures(), [], steps, sizes())
    for found, shape in zip(points.steps, (OUTER, INNER), strict=True):
        assert (found.open, found.plane, found.depth_axis, found.toward) == (None, "xz", "y", 1)
        low, high = np.min(found.outline, axis=0), np.max(found.outline, axis=0)
        (x, y), (length, width) = shape[:2]
        assert low == pytest.approx([x - length / 2, 400 + y - width / 2], abs=6)
        assert high == pytest.approx([x + length / 2, 400 + y + width / 2], abs=6)
    outer, inner = points.steps
    assert inner.within_gap_mm == pytest.approx(30, abs=6)
    assert outer.unknown == ["inside"]  # No picture shows how deep the frame lies.
    assert inner.unknown == ["inside", "outside"]
    (skin,) = outer.surfaces
    assert (skin.open, skin.along, skin.covers) == (None, "z", 1)
    assert [d for _, d in skin.profile] == pytest.approx([SKIN] * 2, abs=2)
    assert DepthPoints.model_validate_json(points.model_dump_json()) == points


def test_a_curved_side_has_its_depth_at_the_line_itself():
    pictures_, step = pictures(CROWN), frame(OUTER, "outer", CROWN)
    step = step.model_copy(update={"depths": [side("outside", 230, 670, crown=CROWN)]})
    points, _, _ = find_all(pictures_, [], [step], sizes(CROWN))
    (skin,) = points.steps[0].surfaces
    assert len(skin.profile) > 2
    for z, depth in skin.profile:
        assert 224 < z < 676
        assert depth == pytest.approx(silhouette(z, CROWN), abs=4)


def test_a_rocker_has_a_depth_above_and_below():
    step = rocker(side("above", 102, 700), side("below", 6, 98, off=-30))
    points, _, shown = find_all(pictures(), [], [step], sizes())
    (found,) = points.steps
    assert (found.closed, found.open, found.unknown) == (False, None, [])
    assert [z for _, z in found.outline] == pytest.approx([100] * len(found.outline), abs=3)
    above, below = found.surfaces
    for surface, depth in ((above, SKIN), (below, SKIN - 30)):
        ((z, there),) = surface.profile  # One place: the line runs level.
        assert (z, there) == (pytest.approx(100, abs=3), pytest.approx(depth, abs=2.5))
    assert len(shown) == 3  # The line and two depths, for the check pictures.


PILLAR = [((x, 50), (300, 400), -20, 0, False) for x in (190, -190)]  # Between X = -40 and 40.


@cache
def doors():
    return body(PILLAR, crown=0)[1]


def test_a_pillar_has_a_surface_ahead_and_behind():
    """Both edges run up. The face of the pillar is seen from the front, the doors are not."""
    pictures_, steps = doors(), []
    for name, x, face in (("front-edge", 40, "behind"), ("rear-edge", -40, "ahead")):
        outline = [pixels("left", x, z) for z in (260, 640)]
        data = {"name": name, "means": "edge of the pillar", "source": "test", "view": "left"}
        depths = [side(face, 250, 650)]
        steps.append(StepMark(outline=outline, closed=False, depths=depths, **data))
    points, _, _ = find_all(pictures_, [], steps, sizes())
    for found, x, missing in zip(points.steps, (40, -40), ("ahead", "behind"), strict=True):
        assert (found.open, found.unknown) == (None, [missing])
        assert [a for a, _ in found.outline] == pytest.approx([x] * len(found.outline), abs=3)
        assert [d for _, d in found.surfaces[0].profile] == pytest.approx([SKIN] * 2, abs=2.5)


def test_a_square_beside_a_long_line_does_not_draw_it_aside():
    square = ((21, 40), (30, 60), -10, 0, False)  # Its edge lies 4 mm beside that of the pillar.
    pictures_ = body([*PILLAR, square], crown=0, seed=1)[1]
    outline = [pixels("left", 40, z) for z in np.linspace(265, 635, 8)]
    data = {"name": "edge", "means": "edge of the pillar", "source": "test", "view": "left"}
    points, _, _ = find_all(
        pictures_, [], [StepMark(outline=outline, closed=False, **data)], sizes()
    )
    (found,) = points.steps
    assert [a for a, _ in found.outline] == pytest.approx([40] * len(found.outline), abs=3)
    assert any(s.straightened and abs(s.ends[0][1] - 440) < 60 for s in found.swerves)
    assert found.edge_error_mm == found.error_mm  # No disagreement of the pictures was stated.


@pytest.mark.parametrize("height", [0, 6])
def test_a_line_that_really_steps_aside_is_reported_and_not_straightened(height):
    rows, columns = np.mgrid[:200, :600].astype(float)
    edge = 100 + np.where((columns > 260) & (columns < 330), height, 0)
    picture = np.where(rows > edge, 0.5, 0.7)
    picture[:8] = picture[-8:] = 1
    points = np.column_stack([np.linspace(60, 540, 14), np.full(14, 101.0)])
    best = snap_open(Edges(picture), points, 8, False, None).best
    assert [s.straightened for s in best.swerves] == [False] * (height > 0)
    middle = abs(best.points[:, 0] - 295) < 25
    assert best.points[middle, 1] == pytest.approx(99.5 + height, abs=1)


def test_a_line_between_two_edges_can_be_picked():
    """The two edges of a narrow strip lie equally far from the mark."""
    rows, _ = np.mgrid[:200, :700].astype(float)
    picture = np.where((rows > 90) & (rows < 107), 0.65, 0.45)
    picture[:10] = picture[190:] = 1
    points = np.array([[50.0, 98.5], [650, 98.5]])
    assert snap_open(Edges(picture), points, 15, False, None).best is None
    for wanted, row in (("upper", 90.5), ("lower", 106.5)):
        best = snap_open(Edges(picture), points, 15, False, wanted).best
        assert best.points[:, 1].mean() == pytest.approx(row, abs=1)
        data = {"name": "s", "means": "strip", "source": "test", "view": "left"}
        StepMark(outline=points.tolist(), closed=False, pick=wanted, **data)
        with pytest.raises(ValueError, match="Pick left or right"):
            StepMark(outline=points[:, ::-1].tolist(), closed=False, pick=wanted, **data)


def test_two_pictures_that_disagree_about_a_depth_are_reported():
    """The same edge, and wrongly the lower part of the side as well."""
    both = [side("above", 102, 700), side("above", 6, 98, off=-30)]
    points, _, _ = find_all(pictures(), [], [rocker(*both)], sizes())
    assert points.steps[0].open == "conflict"
    points, _, _ = find_all(pictures(), [], [rocker(both[0], both[0])], sizes())
    assert points.steps[0].open is None


def test_a_depth_from_another_height_does_not_count():
    points, _, _ = find_all(pictures(), [], [rocker(side("above", 300, 700))], sizes())
    (found,) = points.steps
    assert [s.open for s in found.surfaces] == ["misplaced"]
    assert found.unknown == ["above", "below"]


def test_a_depth_can_hold_for_a_part_of_the_outline():
    front = [pixels("left", x, 0)[0] for x in (400, 0)]  # Forward is to the left.
    step = frame(OUTER, "outer", depths=[side("outside", 230, 670, only=front)])
    points, _, _ = find_all(pictures(), [], [step], sizes())
    (skin,) = points.steps[0].surfaces
    assert skin.between == pytest.approx((-3.7, 396.3), abs=2)
    assert 0.3 < skin.covers < 0.6


def test_nested_outlines_on_the_same_edge_are_reported():
    steps = [frame(OUTER, "outer"), frame(OUTER, "inner", within="outer")]
    points, _, _ = find_all(pictures(), [], steps, sizes())
    assert [s.open for s in points.steps] == [None, "crosses"]


def test_the_edge_at_the_mark_is_only_for_closed_outlines():
    data = rocker().model_dump()
    assert data["edge"] == "strongest"
    with pytest.raises(ValueError, match="pick"):
        StepMark.model_validate(data | {"edge": "at_mark"})
    outline = [*data["outline"], (300, 200)]
    StepMark.model_validate(data | {"edge": "at_mark", "closed": True, "outline": outline})


def test_wrong_marks_are_refused():
    line = side("outside", 230, 670)
    for depth in (
        line.model_copy(update={"side": "above"}),  # A closed outline has an inside.
        line.model_copy(update={"view": "right"}),  # It looks along the depth.
        line.model_copy(update={"view": "top"}),  # There the edge would run across.
        line.model_copy(update={"pick": "upper"}),  # The edge runs up.
    ):
        with pytest.raises(ValueError):
            frame(OUTER, "outer", depths=[depth.model_dump()])
    with pytest.raises(DepthError, match="no such outline"):
        find_all(pictures(), [], [frame(INNER, "inner", within="outer")], sizes())
    with pytest.raises(DepthError, match="missing"):
        find_all(pictures()[:2], [], [frame(OUTER, "outer", depths=[line])], sizes())


def test_a_request_with_steps_writes_depths_and_check_pictures(tmp_path):
    """The files show more than one view, so every pixel is counted from the corner of its box."""
    entries, corner = [], (20, 30)
    for view in pictures():
        height, width = view.picture.shape
        sheet = np.ones((height + corner[1], width + corner[0]))
        sheet[corner[1] :, corner[0] :] = view.picture
        Image.fromarray((sheet * 255).round().astype(np.uint8)).save(tmp_path / f"{view.name}.png")
        box = [*corner, width + corner[0], height + corner[1]]
        entry = {"view": view.name, "file": f"{view.name}.png", "box": box}
        entries.append(entry | {"mm_per_pixel": view.mm_per_pixel})
    only = [pixels("left", x, 0)[0] for x in (400, 0)]
    step = frame(OUTER, "outer", depths=[side("outside", 230, 670, only=only)])
    data = step.model_dump(mode="json")
    data["outline"] = [np.add(p, corner).tolist() for p in data["outline"]]
    (depth,) = data["depths"]
    depth["points"] = [np.add(p, corner).tolist() for p in depth["points"]]
    depth["only"] = [c + corner[0] for c in only]
    station = Station(
        axis="x", written_mm=0, pixels={"left": pixels("left", 0, 0, shift=(0, 0))[0]}
    )
    station = station.model_copy(update={"pixels": {"left": station.pixels["left"] + corner[0]}})
    request = {
        "purpose": "synthetic_test", "pictures": entries, "sizes": sizes().model_dump(),
        "steps": [data], "stations": [station.model_dump()],
    }  # fmt: skip
    (tmp_path / "request.json").write_text(json.dumps(request), "utf-8")
    found = run(tmp_path / "request.json", tmp_path / "out")
    (skin,) = found.steps[0].surfaces
    assert skin.between == pytest.approx((-3.7, 396.3), abs=2)
    assert [d for _, d in skin.profile] == pytest.approx([SKIN] * 2, abs=2)
    assert {p.name for p in (tmp_path / "out").glob("check-*.png")} == {
        "check-top.png",
        "check-left.png",
        "check-front.png",
    }


def test_a_slanted_line_between_two_edges_is_no_edge():
    """A band 17 pixels high; a line from its lower to its upper edge crosses both in part."""
    rows, _ = np.mgrid[:200, :700].astype(float)
    picture = np.where((rows > 90) & (rows < 107), 0.65, 0.45)
    picture[:10] = picture[190:] = 1
    found = snap_level(Edges(picture), np.array([[50.0, 99], [650, 99]]), 15)
    listed = [found.best, *found.others] if found.best else found.others
    assert len(listed) == 2
    assert all(abs(np.ptp(p.points[:, 1])) < 2 for p in listed)


@pytest.mark.parametrize("shape", ["box", "ellipse"])
@pytest.mark.parametrize("tone", [0.5, 0.88])
def test_coarse_grain_does_not_make_the_part_larger(shape, tone):
    """Grain wider than a pixel, as in a scan or a painting; its dark spots are not the part."""
    rows, columns = np.mgrid[:280, :400] - np.array([139.5, 199.5])[:, None, None]
    part = (abs(columns) < 160) & (abs(rows) < 100)
    if shape == "ellipse":
        part = (columns / 160) ** 2 + (rows / 100) ** 2 < 1
    errors = []
    for seed in range(12):
        grain = ndimage.gaussian_filter(np.random.default_rng(seed).normal(size=rows.shape), 1)
        picture = ndimage.gaussian_filter(np.where(part, tone, 1.0), 1) + 0.03 * grain / grain.std()
        view = View("front", np.clip(picture, 0, 1), 1.0, (0.0, 0.0))
        across, up = soft_extent(view, *find_faces(view))
        errors.append((np.ptp(across) - 320, np.ptp(up) - 200))
    # In a pale part the longer pieces make a curved end a little short instead.
    assert np.median(errors, axis=0).max() < 1.5
    assert np.median(errors, axis=0).min() > -2.5


def test_grainy_paper_and_a_part_at_the_border_are_warned_of():
    def seen(change):
        pictures_ = list(pictures())
        front = pictures_[2]
        pictures_[2] = View("front", change(front.picture), front.mm_per_pixel, front.centre_mm)
        points, _, _ = find_all(pictures_, [], [frame(OUTER, "outer")], sizes())
        return {p.view: p.warnings for p in points.pictures}

    def grainy(picture):
        grain = ndimage.gaussian_filter(np.random.default_rng(0).normal(size=picture.shape), 1)
        return np.clip(picture + 0.03 * grain / grain.std(), 0, 1)

    clean = {"top": [], "left": [], "front": []}
    assert seen(lambda picture: picture) == clean
    assert seen(grainy) == clean | {"front": ["grain"]}
    margin = np.flatnonzero((pictures()[2].picture < 0.8).any(axis=0))[0]
    cut = seen(lambda picture: picture[:, margin : picture.shape[1] - margin])
    assert "border" in cut["front"]


def test_a_pointed_end_counts_to_its_outermost_point():
    """The rocker stands out of a curved side, so the front view is widest at one corner of it."""
    shape, views = body([((0, -360), (1300, 80), 25, 0, False)], crown=30)
    across, up = soft_extent(views[2], *find_faces(views[2]))
    assert np.ptp(across) == pytest.approx(2 * np.nanmax(shape.z), abs=2.5)
    assert np.ptp(up) == pytest.approx(800, abs=2.5)


def narrow(share=0.88, both=False):
    """The same pictures, but the top one is drawn too narrow, or only its stated scale is wrong."""
    top, *others = pictures()
    if both:
        return [replace(top, mm_per_pixel=top.mm_per_pixel * share), *others]
    picture = ndimage.zoom(top.picture, (share, 1), order=1)
    return [replace(top, picture=picture), *others]


def from_above(share=0.88, **options):
    """The outer edge of the side in the narrow top picture."""
    ((top, *_), size) = narrow(share), pictures()[0].mm_per_pixel
    middle = [(n - 1) / 2 for n in top.picture.shape]
    points = [(middle[1] + x / size, middle[0] - share * SKIN / size) for x in (-500, 500)]
    return DepthLine(side="above", view="top", points=points, **options)


def test_the_front_view_counts_before_a_top_view_that_was_stretched():
    front = side("above", 102, 700)
    points, _, _ = find_all(narrow(), [], [rocker(from_above(), front)], sizes())
    above, ahead = points.steps[0].surfaces
    assert points.steps[0].open is None
    assert (above.second_to, ahead.second_to) == ("front", None)
    assert above.outermost and ahead.outermost
    assert above.stretch_mm == pytest.approx(0.12 / 0.88 * SKIN, abs=2)
    assert above.error_mm > above.stretch_mm
    assert ahead.stretch_mm < 1
    assert "stretched" not in {c.reason for c in points.concerns}


def test_a_front_view_of_a_part_of_the_outline_leaves_the_rest_to_the_stretched_view():
    for high, known in ((300, False), (670, True)):
        step = frame(OUTER, "outer")
        above = from_above().model_copy(update={"side": "outside"})
        step = step.model_copy(update={"depths": [above, side("outside", 230, high)]})
        points, _, _ = find_all(narrow(), [], [step], sizes())
        seen, ahead = points.steps[0].surfaces
        assert (seen.second_to, seen.covers) == ("front", 1)
        assert seen.alone == pytest.approx(1 - ahead.covers, abs=0.01)
        assert ("stretched" not in {c.reason for c in points.concerns}) == known


def test_a_taller_side_view_does_not_excuse_that_it_is_too_long():
    """A tilt makes it taller by itself."""
    top, *others = pictures()
    left = next(v for v in others if v.name == "left")
    for taller in (1, 1.04, 1.08):
        picture = ndimage.zoom(left.picture, (taller, 1.08), order=1)
        views = [top, replace(left, picture=picture)]
        fitted = fit_marked(views, sizes(), 0.0, [])[1]["left"]
        assert fitted.stretch(0, 500) == pytest.approx(37, abs=3)


def test_a_depth_that_only_a_stretched_view_shows_is_reported():
    points, _, _ = find_all(narrow(), [], [rocker(from_above())], sizes())
    (found,) = [c for c in points.concerns if c.reason == "stretched"]
    assert (found.name, found.view, found.side) == ("rocker", "top", "above")
    assert found.stretch_along == "y"
    assert found.stretch_mm == points.steps[0].surfaces[0].stretch_mm
    assert DepthPoints.model_validate_json(points.model_dump_json()) == points


def test_a_wrong_scale_of_the_whole_picture_is_no_stretch():
    ((column, row), (last, _)) = from_above(1.0).points
    line = DepthLine(side="above", view="top", points=[(column, row), (last, row)])
    points, _, _ = find_all(narrow(0.9, both=True), [], [rocker(line)], sizes())
    (above,) = points.steps[0].surfaces
    assert above.open is None
    assert above.stretch_mm < 1


def test_stations_keep_the_places_beside_them_safe():
    """Along the vehicle the picture is 10 % too short; one written place is known."""
    top, *others = pictures()
    left = next(v for v in others if v.name == "left")
    picture = ndimage.zoom(left.picture, (1, 0.9), order=1)
    views = [top, replace(left, picture=picture)]
    fitted = fit_marked(views, sizes(), 0.0, [])[1]["left"]
    assert fitted.stretch(0, 0) < 2
    assert fitted.stretch(0, [100, -500]) == pytest.approx(55, abs=3)
    assert (fitted.stretch(1, 90), fitted.stretch(2, 90)) == (0, 0)
    column = (picture.shape[1] - 1) / 2 - 0.9 * 400 / left.mm_per_pixel
    station = Station(axis="x", written_mm=400, pixels={"left": column})
    fitted = fit_marked(views, sizes(), 0.0, [station])[1]["left"]
    assert fitted.stretch(0, 400) < 1
    assert fitted.stretch(0, 300) == pytest.approx(11, abs=2)


def test_a_picture_that_is_too_narrow_is_safe_along_the_vehicle():
    known = [Station(axis="x", written_mm=x, pixels={"top": 0.0}) for x in (-400, 400)]
    for stations in ([], known):
        views = narrow(0.9)
        middle = (views[0].picture.shape[1] - 1) / 2
        placed = [
            s.model_copy(update={"pixels": {"top": middle + s.written_mm / views[0].mm_per_pixel}})
            for s in stations
        ]
        fitted = fit_marked(views, sizes(), 0.0, placed)[1]["top"]
        assert fitted.stretch(0, [-590, -500, 0, 300, 590]) < 3
        assert fitted.stretch(1, 90) == pytest.approx(10, abs=1)


def test_a_nose_drawn_too_long_is_safe_at_its_tip():
    """The length is right, but the axle is drawn 30 mm too far back."""
    top = pictures()[0]
    column = (top.picture.shape[1] - 1) / 2 + 370 / top.mm_per_pixel
    station = Station(axis="x", written_mm=400, pixels={"top": column})
    fitted = fit_marked(pictures(), sizes(), 0.0, [station])[1]["top"]
    assert fitted.stretch(0, [400, 598]) < 3
    assert fitted.stretch(0, 500) == pytest.approx(13, abs=3)  # In the middle, 100 of 230 mm.
