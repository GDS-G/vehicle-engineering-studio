"""Curves, picks and mirrored pairs of marks, on small painted pictures."""

import json
import subprocess
import sys

import pytest

np = pytest.importorskip("numpy", reason="Depth needs the cad extra")
ndimage = pytest.importorskip("scipy.ndimage", reason="Depth needs the cad extra")
pytest.importorskip("PIL", reason="Depth needs the cad extra")

from parts import jpeg  # noqa: E402
from PIL import Image  # noqa: E402

from ves.depth.guided import Mark, MarkLine, find_marked  # noqa: E402
from ves.depth.match import DepthError, find_faces  # noqa: E402
from ves.depth.result import Sizes  # noqa: E402
from ves.depth.snap import Edges, pick, snap_curve, snap_level, soft_extent  # noqa: E402
from ves.depth.views import View  # noqa: E402

ROWS, COLUMNS = np.mgrid[:200, :300].astype(float)


def paint(picture, seed=0):
    """Softly painted, on white paper."""
    picture = np.where((ROWS < 10) | (ROWS >= 190), 1.0, picture)
    noise = np.random.default_rng(seed).normal(0, 0.008, picture.shape)
    return jpeg(np.clip(ndimage.gaussian_filter(picture, 1) + noise, 0, 1))


@pytest.mark.parametrize("bend", [5, 12, 25])
def test_a_curve_does_not_slide_along_the_arc(bend):
    """The rim of a round tower, seen a little from above. Its highest point is at row 100."""
    inside = abs(COLUMNS - 150) < 50
    rim = 100 + bend - bend * np.sqrt(np.clip(1 - ((COLUMNS - 150) / 50) ** 2, 0, 1))
    picture = np.where(inside & (ROWS > rim) & (ROWS < 160), 0.45, 0.62)
    picture = np.where(inside & (abs(ROWS - rim) < 1.8), 0.9, picture)
    turns = np.linspace(0.9, 0.1, 7) * np.pi
    rough = np.column_stack([153 + 50 * np.cos(turns), 97 + bend - bend * np.sin(turns)])
    line = MarkLine(view="front", points=rough.tolist(), curve=True)
    for seed in range(3):
        found = snap_curve(Edges(paint(picture, seed)), rough, 8)
        assert found.status == "snapped"
        assert line.level(found.best.points) == pytest.approx(100, abs=1.5)
    side = line.model_copy(update={"level_at": 115.0})
    assert side.level(found.best.points) == pytest.approx(rim[0, 115], abs=1.5)


def two_edges():
    picture = np.where(ROWS < 90, 0.7, np.where(ROWS < 104, 0.5, 0.3))
    return Edges(paint(picture))


def test_a_mark_can_pick_between_listed_edges():
    found = snap_level(two_edges(), np.array([[50.0, 97], [250, 97]]), 15)
    assert found.status == "ambiguous"
    rows = {w: pick(found, w).best.points[:, 1].mean() for w in ("upper", "lower")}
    assert rows == {"upper": pytest.approx(89.5, abs=1), "lower": pytest.approx(103.5, abs=1)}
    assert len(pick(found, "upper").others) == 1
    assert pick(found, "paper").status == "ambiguous"  # Neither lies beside the paper.


def test_a_pick_needs_two_edges_to_choose_from():
    """The lower edge has no contrast; the upper one must not pass for it."""
    picture = np.where(ROWS < 90, 0.7, 0.4)
    found = snap_level(Edges(paint(picture)), np.array([[50.0, 97], [250, 97]]), 15)
    assert (found.status, found.others) == ("snapped", [])
    for wanted in ("upper", "lower"):
        assert pick(found, wanted).status == "ambiguous"
        assert pick(found, wanted).others == [found.best]


@pytest.mark.parametrize(
    "rows, first, panel, drop",
    [
        ([190, 148, 101, 228, 116, 34, 50], 117, 150, 121.5),
        ([184, 176, 150, 199, 186, 45, 40], 125, 120, 129.5),
    ],
)
def test_a_bright_rim_ends_at_the_hard_drop(rows, first, panel, drop):
    """Brightness read from a real file; `panel` is what lies above, which is assumed."""
    picture = np.full(ROWS.shape, panel / 255)
    picture[first:] = rows[-1] / 255
    picture[first : first + len(rows)] = np.array(rows)[:, None] / 255
    picture[:20] = picture[180:] = 1
    for flipped, want in ((picture, drop), (picture[::-1], len(picture) - 1 - drop)):
        found = snap_level(Edges(jpeg(flipped)), np.array([[80.0, want], [230, want]]), 8)
        assert found.best.points[:, 1].mean() == pytest.approx(want, abs=0.8)


def test_a_faint_shadow_in_the_white_is_no_edge():
    """A wide white gap over a bar, with a soft shadow 12 pixels above the bar."""
    white = 1 - 0.08 / (1 + np.exp((118 - ROWS) / 1.5))
    picture = np.where((ROWS >= 60) & (ROWS < 130), white, 0.5)
    found = snap_level(Edges(paint(picture)), np.array([[100.0, 128], [200, 128]]), 20)
    assert (found.status, found.others) == ("snapped", [])
    assert found.best.points[:, 1].mean() == pytest.approx(129.5, abs=1)


@pytest.mark.parametrize("dark", [0.15, 0.43, 0.7])
@pytest.mark.parametrize("quality", [40, 75])
def test_jpeg_traces_beside_a_dark_part_are_not_its_edge(dark, quality):
    """The nearly white traces of the file once pulled the height some pixels into the paper."""
    for row in range(95, 111):  # The traces depend on the place within the blocks of the file.
        part = (ROWS <= row) & (ROWS > row - 60)
        picture = np.where(part, dark + 0.05 * np.sin(COLUMNS / 9), 1.0)
        noise = np.random.default_rng(row).normal(0, 0.004, picture.shape) * part
        picture = np.clip(ndimage.gaussian_filter(picture, 0.4) + noise, 0, 1)
        rough = np.array([[80.0, row + 2], [230, row + 2]])
        found = snap_level(Edges(jpeg(picture, quality)), rough, 6)
        assert found.status == "snapped" and found.best.beside_paper
        assert found.best.points[:, 1].mean() == pytest.approx(row + 0.5, abs=0.5)


def test_a_paper_boundary_with_known_brightness():
    """Rows read from a real file: the part ends between the first two, the rest are traces."""
    rows = [0.439, 0.996, 0.973, 0.969, 0.973, 0.984, 0.996, 0.996]
    picture = np.ones(ROWS.shape)
    picture[60:100] = 0.439
    picture[99:107] = np.array(rows)[:, None]
    edges = Edges(picture)
    found = snap_level(edges, np.array([[80.0, 101], [230, 101]]), 6)
    assert found.best.points[:, 1].mean() == pytest.approx(99.5, abs=0.5)
    line = np.column_stack([np.arange(80.0, 230), np.full(150, 99.5)])
    assert edges.paper_edge(line, np.array([[0.0, 1.0]]), 5) == pytest.approx(0, abs=0.5)


def test_traces_do_not_stretch_the_whole_picture():
    """The range of the part sets the scale of every height in a view."""
    picture = np.where((abs(ROWS - 99.5) < 60) & (abs(COLUMNS - 149.5) < 110), 0.44, 1.0)
    for shift in range(8):
        moved = jpeg(np.roll(picture, (shift, shift), (0, 1)), 40)
        view = View("front", moved, 1.0, (0.0, 0.0))
        across, up = soft_extent(view, *find_faces(view))
        assert np.ptp(across) == pytest.approx(220, abs=1)
        assert np.ptp(up) == pytest.approx(120, abs=1)


@pytest.mark.parametrize("kind", ["sharpened", "gradual"])
def test_a_step_is_not_moved_onto_brighter_shading_beside_it(kind):
    picture = np.where(ROWS < 99.5, 0.7, 0.3)
    if kind == "sharpened":
        picture = picture + 0.6 * (picture - ndimage.gaussian_filter(picture, 2))
    else:
        picture = picture + np.where(ROWS < 99.5, 0.12 * np.exp((ROWS - 99.5) / 8), 0)
    found = snap_level(Edges(paint(picture)), np.array([[80.0, 101], [230, 101]]), 6)
    assert found.best.points[:, 1].mean() == pytest.approx(99.5, abs=0.7)


def front(left_row, right_row, second=None):
    """A body from the front with a dark step on both sides, 1 mm for each pixel."""
    picture = np.where((ROWS >= 20) & (ROWS < 180) & (abs(COLUMNS - 149.5) < 130), 0.65, 1.0)
    for middle, row in ((90, left_row), (210, right_row)):
        picture[(abs(COLUMNS - middle) < 25) & (ROWS >= row) & (ROWS < 150)] = 0.4
    if second:
        picture[(abs(COLUMNS - 210) < 25) & (ROWS >= second) & (ROWS < right_row)] = 0.52
    return View("front", paint(picture), 1.0, (0.0, 80.0))


PLATE = np.where((abs(ROWS - 99.5) < 90) & (abs(COLUMNS - 149.5) < 130), 0.6, 1)
TOP = View("top", paint(PLATE), 260 / 180, (0.0, 0.0))
SIZES = Sizes(y=(-130, 130), z=(0, 160))


def twins(left_row, right_row, agreement_mm=0.0, second=None, reach_px=8):
    marks = [
        Mark(
            name=name, mirror=mirror, means="upper edge", source="test", reach_px=reach_px,
            lines=[MarkLine(view="front", points=[(c - 20, row), (c + 20, row)])],
        )
        for name, mirror, c, row in (
            ("near", "far", 90, left_row + 2), ("far", "near", 210, (second or right_row) + 2)
        )
    ]  # fmt: skip
    views = [TOP, front(left_row, right_row, second)]
    return find_marked(views, marks, SIZES, agreement_mm)[0].marks


def test_twins_get_one_height():
    near, far = twins(100, 101)
    assert near.open is far.open is None
    assert near.z_mm == far.z_mm == pytest.approx(79.5, abs=1.5)
    assert near.mirror_difference_mm == far.mirror_difference_mm < 2


def test_twins_that_differ_stay_open():
    """Also when the pictures may disagree a lot: both lines are in the same picture."""
    for found in twins(100, 105, agreement_mm=20):
        assert (found.open, found.z_mm) == ("uneven", None)
        assert found.mirror_difference_mm == pytest.approx(5, abs=1)
        assert found.lines[0].z_mm is not None


def test_a_clear_twin_settles_an_open_one():
    near, far = twins(100, 112, second=100, reach_px=15)
    assert [m.lines[0].chosen_by for m in (near, far)] == ["edge", "mirror"]
    assert near.z_mm == far.z_mm == pytest.approx(80, abs=1.5)
    assert far.lines[0].others_mm == [pytest.approx(68, abs=2)]


def test_two_open_twins_settle_on_the_only_pair_that_agrees():
    picture = front(100, 112, second=100).picture.copy()
    left = (abs(COLUMNS - 90) < 25) & (ROWS >= 88) & (ROWS < 100)
    picture[left] = 0.52  # Steps at rows 88 and 100 on one side, 100 and 112 on the other.
    marks = [
        Mark(
            name=name, mirror=mirror, means="edge", source="test", reach_px=15,
            lines=[MarkLine(view="front", points=[(c - 20, row), (c + 20, row)])],
        )
        for name, mirror, c, row in (("near", "far", 90, 94), ("far", "near", 210, 106))
    ]  # fmt: skip
    points, _ = find_marked([TOP, View("front", picture, 1.0, (0.0, 80.0))], marks, SIZES)
    assert [m.lines[0].chosen_by for m in points.marks] == ["mirror", "mirror"]
    assert [m.mirror_difference_mm for m in points.marks] == [None, None]  # No check.
    assert [m.z_mm for m in points.marks] == pytest.approx([80, 80], abs=1.5)


def test_edge_errors_do_not_hold_the_disagreement_of_pictures():
    near, _ = twins(100, 100, agreement_mm=20)
    assert near.edge_error_mm < 3 < 20 < near.error_mm
    assert near.lines[0].edge_error_mm == near.edge_error_mm


def test_wrong_requests_are_refused():
    line = {"view": "front", "points": [(10, 10), (40, 10)]}
    with pytest.raises(ValueError, match="Only a curve"):
        MarkLine(**line, level_at="lowest")
    with pytest.raises(ValueError, match="at least three"):
        MarkLine(**line, curve=True)
    with pytest.raises(ValueError, match="lies on the curve"):
        MarkLine(view="front", points=[(10, 10), (20, 8), (40, 10)], curve=True, level_at=50)
    alone = Mark(name="near", mirror="far", means="edge", source="test", lines=[line])
    with pytest.raises(DepthError, match="name each other"):
        find_marked([TOP, front(100, 100)], [alone], SIZES)


def test_grids_count_the_pixels_of_the_file(tmp_path):
    """A dark point at column 150 and row 100 of the file lies where the grid says so."""
    sheet = np.full((400, 400), 255, np.uint8)
    sheet[100, 150] = 0
    Image.fromarray(sheet).save(tmp_path / "sheet.png")
    request = {
        "purpose": "synthetic_test",
        "pictures": [
            {"view": "top", "file": "sheet.png", "mm_per_pixel": 1, "box": [40, 30, 400, 400]}
        ],
    }
    (tmp_path / "request.json").write_text(json.dumps(request), "utf-8")
    done = subprocess.run(
        [sys.executable, "-m", "ves.depth", "--grids", "--request", tmp_path / "request.json"]
        + ["--output", tmp_path / "out"],
        capture_output=True, text=True, timeout=120,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    names = json.loads(done.stdout)["pictures"]
    assert sorted(names) == [
        f"grid-top-{c}-{r}" for c in ("0040", "0320") for r in ("0030", "0310")
    ]
    with Image.open(tmp_path / "out" / "grid-top-0040-0030.png") as image:
        assert image.size == (1200, 1200)
        red = np.asarray(image.convert("RGB"), float)[..., 0]
    row, column = np.unravel_index(ndimage.gaussian_filter(red, 2).argmin(), red.shape)
    assert (column / 4 + 40, row / 4 + 30) == pytest.approx((150.5, 100.5), abs=1)
