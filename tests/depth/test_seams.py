"""Seams drawn on an invented panel: their middle, drawn width, and what covers them."""

import json

import pytest

np = pytest.importorskip("numpy", reason="Depth needs the cad extra")
pytest.importorskip("scipy", reason="Depth needs the cad extra")
pytest.importorskip("PIL", reason="Depth needs the cad extra")

from PIL import Image  # noqa: E402
from scipy import ndimage  # noqa: E402

from ves.depth.check import draw_checks  # noqa: E402
from ves.depth.marked import find_all  # noqa: E402
from ves.depth.match import DepthError  # noqa: E402
from ves.depth.request import run  # noqa: E402
from ves.depth.result import DepthPoints, Sizes  # noqa: E402
from ves.depth.seams import SeamMark  # noqa: E402
from ves.depth.snap import Edges  # noqa: E402
from ves.depth.strips import trace  # noqa: E402
from ves.depth.views import View  # noqa: E402

ROWS, COLUMNS = np.mgrid[:300, :500].astype(float)
WAVE = 150 + 30 * np.sin(COLUMNS / 90)
AWAY = (ROWS - WAVE) / np.hypot(1, np.cos(COLUMNS / 90) / 3)  # From the middle of the seam.
OFF = (1.5, -1.0, 2.0, 0.5, -1.5, 1.0, -0.5, 1.5)  # Marked by someone who does not measure well.


def panel(width=4.0, away=AWAY, one=0.6, two=0.6, seam=0.3, seed=0):
    share = np.clip(width / 2 - abs(away) + 0.5, 0, 1) * (width > 0)
    picture = np.where(away > 0, one, two) * (1 - share) + seam * share
    return picture


def painted(picture, seed=0):
    picture = ndimage.gaussian_filter(picture, 1.0)
    return picture + np.random.default_rng(seed).normal(0, 0.01, picture.shape)


def marked(shift=0.0):
    columns = np.linspace(60, 440, len(OFF))
    return np.column_stack([columns, 150 + 30 * np.sin(columns / 90) + shift + OFF])


def traced(picture, points=None, closed=False, shade="dark", reach=8):
    points = marked() if points is None else points
    return trace(Edges(painted(picture)), points, closed, reach, shade)


def off(points, away=AWAY):
    return abs(ndimage.map_coordinates(away, points.T[::-1], order=1))


@pytest.mark.parametrize("width", [2, 4, 8])
@pytest.mark.parametrize("two", [0.6, 0.45])
def test_a_seam_has_one_middle_line_and_a_drawn_width(width, two):
    found = traced(panel(width, two=two))
    assert found.snap.status == "snapped"
    assert off(found.snap.best.points).max() < 0.4
    assert np.median(found.widths) == pytest.approx(max(width, 3), abs=0.4)
    assert (found.hidden, found.snap.others, found.snap.best.swerves) == ([], [], ())


def test_a_bright_seam_has_to_be_asked_for():
    picture = panel(seam=0.8)
    assert traced(picture).snap.status == "faint"
    assert off(traced(picture, shade="bright").snap.best.points).max() < 0.4


def test_an_edge_or_an_empty_panel_is_no_seam():
    for picture in (panel(0, two=0.4), panel(0)):
        assert traced(picture).snap.status == "faint"


@pytest.mark.parametrize("shade", [0.2, 0.6])
def test_behind_a_handle_the_line_runs_on_and_says_so(shade):
    picture = panel()
    picture[np.hypot(COLUMNS - 250, ROWS - WAVE[0, 250]) < 14] = shade
    found = traced(picture)
    assert off(found.snap.best.points).max() < 1
    (ends,) = found.hidden
    assert np.sort(ends[:, 0]) == pytest.approx([236, 264], abs=5)


def test_a_small_dent_is_evened_out_and_a_larger_one_kept_and_named():
    for depth, long, count in ((1.2, 8, 0), (1.2, 16, 0), (2, 8, 1), (2, 16, 1), (4, 12, 1)):
        dent = depth * np.exp(-(((COLUMNS - 250) / long) ** 2))
        (best,) = [traced(panel(away=AWAY - dent)).snap.best]
        near = best.points[abs(best.points[:, 0] - 250) < 3]
        assert off(near).max() == pytest.approx(depth if count else 0, abs=0.7)
        assert len(best.swerves) == count


@pytest.mark.parametrize("gap", [4, 5, 8])
def test_two_lines_side_by_side_are_not_taken_for_one(gap):
    picture = np.minimum(panel(2), panel(2, away=AWAY - gap))
    found = traced(picture, marked(gap / 2))
    assert (found.snap.status, found.snap.best) == ("ambiguous", None)
    places = sorted(np.median(ndimage.map_coordinates(AWAY, p.points.T[::-1], order=1))
                    for p in found.snap.others[:2])  # fmt: skip
    assert places == pytest.approx([0, gap], abs=0.8)


def test_the_nearer_of_two_lines_counts_and_the_other_is_listed():
    picture = np.minimum(panel(2), panel(2, away=AWAY - 8))
    found = traced(picture, marked(-1))
    assert off(found.snap.best.points).max() < 0.4
    assert found.snap.apart == [pytest.approx(8, abs=0.8)]


def test_a_closed_seam_with_round_corners():
    beyond = np.stack([abs(COLUMNS - 250), abs(ROWS - 150)], -1) - (120, 60)
    outside = np.hypot(*np.maximum(beyond, 0).transpose(2, 0, 1))
    away = 25 - outside - np.minimum(beyond.max(axis=-1), 0)
    corners = [(105, 85), (125, 65), (375, 65), (395, 85), (395, 215), (375, 235), (125, 235),
               (105, 215)]  # fmt: skip
    found = traced(panel(3, away=away), np.array(corners, float) + 1.5, closed=True)
    assert off(found.snap.best.points, away).max() < 0.8
    assert found.hidden == []


def test_a_line_that_goes_over_to_its_neighbour_at_a_cut_corner_is_named():
    beyond = np.stack([COLUMNS - 350, 150 - ROWS], -1)
    outside = np.hypot(*np.maximum(beyond, 0).transpose(2, 0, 1))
    away = 30 - outside - np.minimum(beyond.max(axis=-1), 0)  # A round corner, up and right.
    picture = np.minimum(panel(2, away=away), panel(2, away=away - 8))
    cut = np.array([(60, 120), (330, 120), (380, 170), (380, 290)], float)
    best = traced(picture, cut).snap.best
    assert best is None or off(best.points, away).max() < 1 or best.swerves


@pytest.mark.parametrize("width", [2, 4, 8])
@pytest.mark.parametrize("beyond", [0.1, 0.5, 1.0])
def test_a_seam_reaches_the_edge_that_it_runs_into(width, beyond):
    picture = np.where(COLUMNS >= 400, beyond, panel(width))
    points = marked()
    points[:, 0] = np.linspace(60, 400, len(OFF))
    points[:, 1] = 150 + 30 * np.sin(points[:, 0] / 90) + OFF
    found = traced(picture, points)
    assert found.snap.best.points[-1, 0] == pytest.approx(399.5, abs=2)
    # Against a bright part the last pixels of a wide seam lean a little.
    assert off(found.snap.best.points).max() < 1.6
    assert found.short == []


def bar(end, angle, width, both_ways):
    way = np.array([np.cos(angle), np.sin(angle)])
    along = (COLUMNS - end[0]) * way[0] + (ROWS - end[1]) * way[1]
    beside = (ROWS - end[1]) * way[0] - (COLUMNS - end[0]) * way[1]
    return np.clip(width / 2 - abs(beside) + 0.5, 0, 1) * (both_ways | (along <= 0))


@pytest.mark.parametrize("degrees", [25, 40, 90, 150])
@pytest.mark.parametrize("beyond", [-2, 6, 14])
def test_a_seam_ends_on_the_seam_that_it_runs_into(degrees, beyond):
    angle, end = np.radians(degrees), (300, 160)
    share = np.maximum(bar(end, 0, 4, True), bar(end, angle, 3, False))
    steps = np.array([-150, -100, -50, beyond])
    points = np.array(end) + steps[:, None] * (np.cos(angle), np.sin(angle)) + [[1, 0], [0, 1]] * 2
    found = traced(0.6 - 0.4 * share, points, reach=6)
    line = found.snap.best.points - end
    assert abs(line @ (-np.sin(angle), np.cos(angle))).max() < 1.5
    assert (line @ (np.cos(angle), np.sin(angle))).max() < 2


def test_a_line_that_leaves_the_mark_at_a_corner_is_named():
    share = np.maximum(bar((300, 160), 0, 4, True) * (COLUMNS >= 300), bar((300, 160), 0.7, 3, 0))
    steps = np.array([-150, -100, -50, 10])[:, None]
    found = traced(0.6 - 0.4 * share, (300, 160) + steps * (np.cos(0.7), np.sin(0.7)), reach=6)
    assert found.snap.best.swerves


@pytest.mark.parametrize("gap", [5, 6, 7, 9])
def test_white_paper_beside_a_seam_does_not_move_it(gap):
    away = ROWS - 160
    picture = np.where(away > gap, 1.0, panel(2, away=away))
    points = [(60, 161), (180, 159), (300, 161), (440, 160)]
    picture = ndimage.gaussian_filter(picture, 0.7)
    found = trace(Edges(picture), np.array(points, float), False, 6, "dark")
    assert off(found.snap.best.points, away).max() < 0.4


def test_an_end_that_is_not_seen_is_listed():
    picture = np.where(COLUMNS >= 400, 0.6, panel())
    found = traced(picture)
    ((end, missing),) = found.short
    assert end[0] == pytest.approx(400, abs=5)
    assert missing == pytest.approx(440 - end[0], abs=5)
    points, _, _ = find_all(views(picture), sizes=SIZES, seams=[seam()])
    assert points.seams[0].short_ends[0].missing_mm == pytest.approx(2 * missing, abs=4)
    assert "short_end" in [c.reason for c in points.concerns]


def views(picture=None):
    top = np.ones(ROWS.shape)
    top[100:200, 20:480] = 0.6
    side = np.ones(ROWS.shape)
    side[60:240, 20:480] = painted(panel() if picture is None else picture)[60:240, 20:480]
    noise = np.random.default_rng(1).normal(0, 0.004, ROWS.shape)
    return [
        View("top", np.clip(ndimage.gaussian_filter(top, 1) + noise, 0, 1), 2.0, (0.0, 0.0)),
        View("left", np.clip(side + noise, 0, 1), 2.0, (0.0, 0.0)),
    ]


SIZES = Sizes(x=(-460, 460), y=(-100, 100), z=(0, 360))


def seam(**options):
    data = dict(name="door-front", means="front seam of the door", source="test", view="left")
    return SeamMark(**(data | {"points": marked().tolist()} | options))


def test_a_seam_in_millimetres_with_what_stays_open():
    points, _, shown = find_all(views(), sizes=SIZES, seams=[seam()])
    (found,) = points.seams
    assert (found.status, found.plane, found.closed) == ("snapped", "xz", False)
    assert found.width_mm == pytest.approx(8, abs=1)
    assert not found.width_at_most
    x, z = np.array(found.line).T
    # The left side shows the front, X, on the left.
    assert z == pytest.approx(480 - 2 * np.interp(249.5 - x / 2, COLUMNS[0], WAVE[0]) - 1, abs=3)
    assert [c.reason for c in points.concerns] == ["unknown_distance", "unchecked"]
    assert {c.kind for c in points.concerns} == {"seam"}
    assert DepthPoints.model_validate_json(points.model_dump_json()) == points
    colours = {c for _, c in draw_checks(views()[1], [], {}, shown).getcolors(1 << 24)}
    assert (0, 190, 60) in colours
    known, _, _ = find_all(views(), sizes=SIZES, seams=[seam(depth_mm=(90, 100))])
    assert [c.reason for c in known.concerns] == ["unchecked"]


def test_unclear_seams_are_listed():
    empty = seam(name="empty", points=[(100, 215), (300, 215)])
    points, _, _ = find_all(views(), sizes=SIZES, seams=[empty])
    assert (points.seams[0].status, points.seams[0].line) == ("faint", [])
    assert [(c.kind, c.reason) for c in points.concerns] == [("seam", "faint")]


def test_wrong_seams_are_refused():
    with pytest.raises(ValueError, match="too small"):
        seam(points=[(100, 100), (103, 100)])
    with pytest.raises(ValueError, match="three points"):
        seam(points=[(100, 100), (200, 100)], closed=True)
    with pytest.raises(DepthError, match="missing"):
        find_all(views(), sizes=SIZES, seams=[seam(view="rear")])
    with pytest.raises(DepthError, match="different names"):
        find_all(views(), sizes=SIZES, seams=[seam(), seam()])


def test_a_request_with_a_box_gives_the_same_seam(tmp_path):
    pictures = []
    for view in views():
        sheet = np.ones((340, 560))
        sheet[30:330, 40:540] = view.picture
        file = f"{view.name}.png"
        Image.fromarray((sheet * 255).round().astype(np.uint8)).save(tmp_path / file)
        pictures.append(dict(view=view.name, file=file, mm_per_pixel=2, box=(40, 30, 540, 330)))
    mark = seam(points=(marked() + (40, 30)).tolist())
    request = dict(purpose="synthetic_test", pictures=pictures, sizes=SIZES.model_dump(),
                   seams=[mark.model_dump(mode="json")])  # fmt: skip
    (tmp_path / "request.json").write_text(json.dumps(request), "utf-8")
    found = run(tmp_path / "request.json", tmp_path / "out")
    direct, _, _ = find_all(views(), sizes=SIZES, seams=[seam()])
    ours, theirs = (np.array(p.seams[0].line)[[0, -1]] for p in (found, direct))
    assert ours == pytest.approx(theirs, abs=1)
    box = found.concerns[0].box
    assert box[0] == pytest.approx(60 + 40 - 30, abs=2)
    assert (tmp_path / "out" / "check-left.png").exists()
