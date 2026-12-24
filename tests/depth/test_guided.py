"""Rough marks on soft painted pictures of invented parts, measured at the real edges."""

import json
import subprocess
import sys
from dataclasses import replace
from functools import cache

import pytest

np = pytest.importorskip("numpy", reason="Depth needs the cad extra")
pytest.importorskip("scipy", reason="Depth needs the cad extra")
pytest.importorskip("PIL", reason="Depth needs the cad extra")

from parts import draw, part  # noqa: E402
from PIL import Image  # noqa: E402
from scipy import ndimage  # noqa: E402

from ves.depth.check import draw_checks, free_box  # noqa: E402
from ves.depth.guided import Mark, MarkLine, Station, find_marked  # noqa: E402
from ves.depth.marked import find_all  # noqa: E402
from ves.depth.match import DepthError  # noqa: E402
from ves.depth.result import Sizes  # noqa: E402
from ves.depth.views import FRAMES  # noqa: E402

BOX = ((250, 0), (200, 160), 90, 0, False)  # Middle, size, height, flank width, round.
TOWER = ((-300, -200), (160, 160), 150, 0, True)
PIT = ((-250, 200), (240, 160), -40, 30, False)
SIZES = Sizes(x=(-600, 600), y=(-400, 400), z=(0, 250))
LOW = Sizes(x=SIZES.x, y=SIZES.y, z=(0, 190))  # Without the tower the box is highest.
PIXELS = 985
SHIFT = (11, -9)  # Pixels that the marks are off.


@cache
def painting(*shapes, name, **options):
    return draw(part(shapes=list(shapes)), name, pixels=PIXELS, painted=True, **options)


def views(*shapes, names=("top", "front", "left")):
    return [painting(*shapes, name=name) for name in names]


def pixels(view, across, up):
    """Column and row of project coordinates."""
    height, width = view.picture.shape
    column = (across - view.centre_mm[0]) * FRAMES[view.name][0][1] / view.mm_per_pixel
    row = (up - view.centre_mm[1]) / view.mm_per_pixel
    return column + (width - 1) / 2, (height - 1) / 2 - row


def corners(shape):
    (x, y), (length, width), *_, round_ = shape
    if round_:
        turns = np.arange(10) * np.pi / 5
        return [(x + length / 2 * np.cos(t), y + width / 2 * np.sin(t)) for t in turns]
    signs = ((-1, -1), (1, -1), (1, 1), (-1, 1))
    return [(x + a * length / 2, y + b * width / 2) for a, b in signs]


def mark(shape, pictures, shift=SHIFT, height=None, name="shape", **options):
    """The marks of someone who sees the shape but does not measure well."""
    height = 100 + shape[2] if height is None else height
    lines = []
    for view in pictures:
        rough = []
        axis = FRAMES[view.name][0][0]
        if view.name == "top":
            outline = [np.add(pixels(view, *p), shift).tolist() for p in corners(shape)]
            continue
        for end in (-1, 1):
            place = pixels(view, shape[0][axis] + end * shape[1][axis] / 2, height)
            rough.append(np.add(place, (shift[0], shift[1] + end)).tolist())
        lines.append(MarkLine(view=view.name, points=rough))
    data = {"name": name, "means": "top edge", "source": "test", "outline": outline}
    data["reach_px"] = 25
    return Mark(**(data | {"lines": lines} | options))


def test_rough_marks_give_exact_heights():
    pictures = views(BOX, TOWER, PIT)
    marks = [mark(BOX, pictures, name="box"), mark(TOWER, pictures, name="tower")]
    points, _ = find_marked(pictures, marks, SIZES)
    for found, shape in zip(points.marks, (BOX, TOWER), strict=True):
        assert found.open is None
        assert found.z_mm == pytest.approx(100 + shape[2], abs=3)
        assert abs(found.z_mm - 100 - shape[2]) <= 3 * found.error_mm
        assert {line.view: line.status for line in found.lines} == {
            "front": "snapped",
            "left": "snapped",
        }
        feature = next(f for f in points.features if f.id == found.name)
        ends = [m + e * s / 2 for m, s in zip(*shape[:2], strict=True) for e in (-1, 1)]
        assert (*feature.x, *feature.y) == pytest.approx(ends, abs=2 * feature.error_mm)
        assert 3 <= len(feature.outline) <= 200
        assert (feature.kind, feature.levels[0].basis) == ("marked", "marked")


def test_a_place_from_a_stretched_top_view_has_a_larger_error():
    top, *others = views(TOWER)
    top = replace(top, picture=ndimage.zoom(top.picture, (0.9, 1), order=1))
    rough = mark(TOWER, [top, *others], name="tower", outline=[])
    turns = np.arange(10) * np.pi / 5
    outline = [
        pixels(top, -300 + 80 * np.cos(t), 0.9 * (-200 + 80 * np.sin(t))) for t in turns
    ]  # fmt: skip
    marks = [rough.model_copy(update={"outline": outline}), rough.model_copy(update={"name": "b"})]
    points, _, _ = find_all([top, *others], marks, sizes=SIZES)
    seen, lines = points.marks
    assert (seen.x_view, seen.y_view) == ("top", "top")
    assert seen.y == pytest.approx((-280, -120), abs=6)  # Ten corners for a circle.
    assert seen.y_error_mm == pytest.approx(280 / 9, abs=4)
    assert seen.x_error_mm < 10
    assert points.features[0].error_mm == seen.y_error_mm
    (found,) = [c for c in points.concerns if c.reason == "stretched"]
    assert (found.name, found.view) == ("tower", "top")
    assert found.stretch_mm == pytest.approx(280 / 9, abs=4)
    assert found.stretch_along == "y"
    assert (lines.x_view, lines.y_view) == ("left", "front")  # Their ends are only marked.
    assert lines.y_error_mm >= lines.edge_error_mm


def test_a_mark_without_an_edge_stays_open():
    """The rough mark is never passed off as a measurement."""
    pictures = views(BOX)
    empty = ((-300, 0), (160, 160), 60, 0, False)  # Nothing stands there.
    points, _ = find_marked(pictures, [mark(empty, pictures, reach_px=10)], LOW)
    (found,) = points.marks
    assert (found.z_mm, found.open, points.features) == (None, "unmeasured", [])
    assert all(line.status == "faint" and line.z_mm is None for line in found.lines)


def test_a_stronger_edge_does_not_win_over_a_closer_one():
    low = ((250, 60), (200, 100), 90, 0, False)
    high = ((250, -60), (200, 100), 105, 0, False)
    pictures = views(low, high, names=("top", "left"))
    marked = mark(low, pictures, shift=(0, 0), height=190, outline=[])
    points, _ = find_marked(pictures, [marked], Sizes(x=SIZES.x, y=SIZES.y, z=(0, 205)))
    (line,) = points.marks[0].lines
    assert (line.status, line.z_mm) == ("ambiguous", None)
    assert sorted(line.others_mm) == pytest.approx([190, 205], abs=6)


def test_a_parallel_edge_within_reach_is_reported():
    """Seen from the left, the lower box stands in front of the higher one."""
    low = ((250, 60), (200, 100), 90, 0, False)
    high = ((250, -60), (200, 100), 105, 0, False)
    pictures = views(low, high, names=("top", "left"))
    sizes = Sizes(x=SIZES.x, y=SIZES.y, z=(0, 205))
    near = mark(high, pictures, shift=(0, 0), outline=[])
    points, snaps = find_marked(pictures, [near], sizes)
    (line,) = points.marks[0].lines
    assert (line.status, line.z_mm) == ("snapped", pytest.approx(205, abs=3))
    assert min(abs(z - 190) for z in line.others_mm) < 6
    blue = (0, 110, 255)
    colours = {c for _, c in draw_checks(pictures[1], [near], snaps).getcolors(1 << 24)}
    assert blue in colours
    near = mark(high, pictures, shift=(0, 0), outline=[], reach_px=5)
    points, _ = find_marked(pictures, [near], sizes)
    assert points.marks[0].lines[0].others_mm == []


def test_the_other_line_of_a_flank_is_reported():
    slope = ((0, 0), (400, 300), 60, 28, False)  # Foot and top edge are 23 pixels apart.
    pictures = views(slope, names=("top", "front"))
    sizes = Sizes(x=SIZES.x, y=SIZES.y, z=(0, 160))
    foot = mark(slope, pictures, shift=(1, -1), height=100, side="outside", reach_px=22)
    points, _ = find_marked(pictures, [foot], sizes)
    assert points.marks[0].outline == "snapped"
    assert min(abs(d - 28) for d in points.marks[0].outline_others_mm) < 4


def test_pictures_that_disagree_are_a_conflict():
    pictures = [*views(BOX, names=("top", "front"))]
    pictures.append(painting((*BOX[:2], 140, *BOX[3:]), name="left"))
    marked = mark(BOX, pictures, shift=(6, 5), reach_px=12)
    line = mark((*BOX[:2], 140, *BOX[3:]), pictures, shift=(6, 5)).lines[1]
    marked = marked.model_copy(update={"lines": [marked.lines[0], line]})
    points, _ = find_marked(pictures, [marked], Sizes(x=SIZES.x, y=SIZES.y))
    (found,) = points.marks
    assert (found.open, found.z_mm) == ("conflict", None)
    assert [line.z_mm for line in found.lines] == pytest.approx([190, 240], abs=4)


def test_marks_of_different_features_are_noticed():
    pictures = views(BOX, TOWER)
    wrong = mark(BOX, pictures).model_copy(update={"lines": mark(TOWER, pictures).lines})
    points, _ = find_marked(pictures, [wrong], SIZES)
    assert (points.marks[0].open, points.marks[0].z_mm) == ("misplaced", None)


def test_an_edge_beside_white_is_named():
    pictures = views(BOX, TOWER, names=("top", "front"))
    outer = mark(TOWER, pictures, name="outer")
    foot = mark(BOX, pictures, name="foot", height=100, side="outside", outline=[], reach_px=12)
    points, _ = find_marked(pictures, [outer, foot], SIZES)
    assert [m.lines[0].beside_paper for m in points.marks] == [True, False]


def test_written_stations_correct_uneven_stretching():
    """The art is right at both ends, but its axle is drawn 40 mm too far forward."""
    pictures = views(BOX, names=("top", "front"))
    top = pictures[0]
    station = Station(axis="x", written_mm=100, pixels={"top": pixels(top, 140, 0)[0]})
    before, _ = find_marked(pictures, [mark(BOX, pictures)], LOW)
    after, _ = find_marked(pictures, [mark(BOX, pictures)], LOW, stations=[station])

    def written(x):  # From 140..600 as drawn to 100..600 as written.
        return 100 + (x - 140) * 500 / 460

    assert after.features[0].x == pytest.approx([written(x) for x in before.features[0].x], abs=1)
    assert after.features[0].y == before.features[0].y
    (shown,) = after.pictures[0].stations
    assert (shown.written_mm, shown.shown_mm) == (100, pytest.approx(140, abs=3))
    turned = [station, Station(axis="x", written_mm=300, pixels={"top": 300.0})]
    with pytest.raises(DepthError, match="do not rise"):
        find_marked(pictures, [mark(BOX, pictures)], LOW, stations=turned)


def test_wrong_marks_are_refused():
    pictures = views(BOX)
    good = mark(BOX, pictures)
    with pytest.raises(DepthError, match="own name"):
        find_marked(pictures, [good, good], LOW)
    with pytest.raises(DepthError, match="outside the front view"):
        far = MarkLine(view="front", points=[(10, 10), (5000, 10)])
        find_marked(pictures, [good.model_copy(update={"lines": [far]})], LOW)
    with pytest.raises(DepthError, match="missing"):
        find_marked(pictures[:2], [good], LOW)
    with pytest.raises(ValueError, match="runs across"):
        mark(BOX, pictures, lines=[MarkLine(view="front", points=[(100, 10), (102, 90)])])
    with pytest.raises(ValueError, match="too small"):
        mark(BOX, pictures, outline=[(10, 10), (12, 10), (12, 12)])


def test_command_line_measures_marks_and_draws_them(tmp_path):
    """Both views on one sheet, so the marks count from the corner of the sheet."""
    top, front = views(BOX, names=("top", "front"))
    drop = top.picture.shape[0]
    sheet = np.ones((drop + front.picture.shape[0], top.picture.shape[1]))
    sheet[:drop] = top.picture
    sheet[drop:, : front.picture.shape[1]] = front.picture
    Image.fromarray((sheet * 255).round().astype(np.uint8)).save(tmp_path / "sheet.png")
    marked = mark(BOX, [top, front]).model_dump(mode="json")
    marked["lines"][0]["points"] = [(c, r + drop) for c, r in marked["lines"][0]["points"]]
    boxes = (0, 0, sheet.shape[1], drop), (0, drop, front.picture.shape[1], sheet.shape[0])
    request = {
        "purpose": "synthetic_test",
        "pictures": [
            {"view": v.name, "file": "sheet.png", "mm_per_pixel": v.mm_per_pixel, "box": box}
            for v, box in zip((top, front), boxes, strict=True)
        ],
        "sizes": {"x": SIZES.x, "y": SIZES.y, "z": (0, 190)},
        "marks": [marked],
    }
    (tmp_path / "request.json").write_text(json.dumps(request), "utf-8")
    done = subprocess.run(
        [sys.executable, "-m", "ves.depth", "--request", tmp_path / "request.json"]
        + ["--output", tmp_path / "out"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["marks"]["shape"] == pytest.approx(190, abs=3)
    for view in (top, front):
        with Image.open(tmp_path / "out" / f"check-{view.name}.png") as image:
            assert image.size == (2 * view.picture.shape[1], 2 * view.picture.shape[0])
            colours = {c for _, c in image.getcolors(1 << 24)}
        assert (255, 150, 0) in colours and (0, 190, 60) in colours


def test_a_label_moves_off_the_lines():
    covered = np.zeros((200, 300), np.uint8)
    covered[100, 20:280] = 1
    along, down = free_box(covered, (50, 95, 110, 107))
    assert not covered[95 + down : 108 + down, 50 + along : 111 + along].any()
    assert abs(along) + abs(down) <= 12
    assert free_box(covered, (50, 20, 110, 32)) == (0, 0)


@pytest.mark.parametrize("letters", [118, 119, 120, 121, 400])
def test_a_label_wider_than_the_picture_does_no_harm(letters):
    pictures = views(BOX)
    near = mark(BOX, pictures, means="m" * letters)
    draw_checks(pictures[0], [near], {})
    covered = np.zeros((200, 300), np.uint8)
    assert free_box(covered, (10, 20, 10 + 6 * letters, 32)) == (0, 0)
