"""Heights from pictures of invented parts whose heights are known."""

import json
import subprocess
import sys
from functools import cache

import pytest

np = pytest.importorskip("numpy", reason="Depth needs the cad extra")
pytest.importorskip("scipy", reason="Depth needs the cad extra")

from parts import draw, part, random_shapes  # noqa: E402

from ves.depth.contours import crosses  # noqa: E402
from ves.depth.match import DepthError, find_points  # noqa: E402
from ves.depth.result import Decision, Sizes  # noqa: E402
from ves.depth.views import FRAMES, View  # noqa: E402

VIEWS = ("top", "front", "rear", "left")
WRITTEN = {"x": (-600, 600), "y": (-400, 400)}
BOX = ((200, 0), (200, 100), 90, 0, False)  # Middle, size, height, flank width, round.
TOWER = ((-300, -200), (120, 120), 150, 0, True)
LOW_TOWER = ((-300, 200), (120, 120), 60, 0, True)


@cache
def pictures(*shapes, views=VIEWS, **options):
    shape = part(shapes=list(shapes))
    return tuple(draw(shape, name, **options) for name in views)


def feature(points, middle, size, tolerance=8):
    """The found line with this place, or None."""
    want = [c + s * d / 2 for c, d in zip(middle, size, strict=True) for s in (-1, 1)]
    for f in points.features:
        if max(abs(a - b) for a, b in zip((*f.x, *f.y), want, strict=True)) <= tolerance:
            return f
    return None


def heights(f):
    return {level.side: level.z_mm for level in f.levels}


def mistakes(points, lines, tolerance=8):
    """Count of heights on known lines, and those outside three times their stated error."""
    count, wrong = 0, []
    for middle, size, inside, outside in lines:
        f = feature(points, middle, size, tolerance)
        for level in f.levels if f else ():
            true = inside if level.side == "inside" else outside
            count += 1
            if abs(level.z_mm - true) > 3 * level.error_mm + 1:
                wrong.append((f.id, level.side, level.z_mm, true))
    return count, wrong


def test_known_heights_of_towers_and_plate():
    points = find_points(pictures(BOX, TOWER, LOW_TOWER))
    for shape in (BOX, TOWER, LOW_TOWER):
        found = heights(feature(points, *shape[:2]))
        assert found == pytest.approx({"inside": 100 + shape[2], "outside": 100}, abs=3)
    assert heights(feature(points, (0, 0), (1200, 800))) == pytest.approx(
        {"inside": 100, "outside": 0}, abs=3
    )
    for f in points.features:
        assert all(level.seen_in and level.confidence >= 0.8 for level in f.levels)


@pytest.mark.parametrize("options", [{}, {"noise": 0.03}, {"blur": 1.0}, {"pixels": 400}])
def test_a_full_part_has_no_wrong_height(options):
    """Slopes, a recessed floor, ribs, holes and a round tower, in good and in poor pictures."""
    shape = part("full")
    points = find_points([draw(shape, name, **options) for name in VIEWS], Sizes(**WRITTEN))
    count, wrong = mistakes(points, shape.lines)
    assert not wrong
    assert count >= (3 if options else 12)


def test_layouts_that_were_not_used_to_tune_the_method():
    total = 0
    for seed in (201, 202):
        shape = part(shapes=random_shapes(seed))
        points = find_points([draw(shape, name) for name in VIEWS], Sizes(**WRITTEN))
        count, wrong = mistakes(points, shape.lines)
        assert not wrong
        total += count
    assert total >= 20


def test_views_that_disagree_by_five_percent_are_fitted_to_the_written_sizes():
    shape = part(shapes=[BOX, TOWER, LOW_TOWER])
    stretch = {"top": (1.0, 1.05), "left": (0.93, 1.06), "front": (1.04, 0.95)}
    views = [draw(shape, n, stretch=stretch.get(n, (1.0, 1.0))) for n in VIEWS]
    points = find_points(views, Sizes(**WRITTEN, z=(0, 250)))
    count, wrong = mistakes(points, shape.lines)
    assert (count, wrong) == (8, [])
    fits = {(p.view, f.axis): f for p in points.pictures for f in p.fits}
    assert fits["top", "y"].scale == pytest.approx(1 / 1.05, abs=0.004)
    assert fits["left", "x"].scale == pytest.approx(1 / 0.93, abs=0.004)
    assert fits["front", "z"].scale == pytest.approx(1 / 0.95, abs=0.02)
    assert fits["left", "x"].against == "written"


def test_a_picture_too_far_from_the_sizes_is_not_used():
    views = (*pictures(BOX), pictures(BOX, views=("right",), stretch=(0.8, 1.0))[0])
    points = find_points(views, Sizes(**WRITTEN))
    used = {p.view: p.used for p in points.pictures}
    assert used == {"top": True, "front": True, "rear": True, "left": True, "right": False}


def crossbar():
    """The side view shows the bar 350 mm higher than the front and rear views do."""
    low, high = (((300, 0), (100, 500), height, 0, False) for height in (60, 410))
    return (*pictures(low, views=("top", "front", "rear")), *pictures(high, views=("left",)))


def decide(action, z_mm, **more):
    return Decision(action=action, x=(250, 350), y=(-250, 250), z_mm=z_mm, source="test", **more)


def test_views_with_different_heights_give_a_conflict_with_all_candidates():
    bar = feature(find_points(crossbar(), Sizes(**WRITTEN)), (300, 0), (100, 500))
    assert "inside" not in heights(bar)
    (gap,) = bar.open
    assert (gap.side, gap.reason) == ("inside", "conflict")
    shown = {c.view: c.z_mm for c in gap.candidates}
    assert shown == pytest.approx({"front": 160, "rear": 160, "left": 510}, abs=4)


def test_a_decision_settles_a_conflict_and_keeps_its_source():
    for decision in (decide("confirm", 160), decide("add", 160, error_mm=4)):
        points = find_points(crossbar(), Sizes(**WRITTEN), [decision])
        bar = feature(points, (300, 0), (100, 500))
        (inside,) = [level for level in bar.levels if level.side == "inside"]
        assert inside.z_mm == pytest.approx(160, abs=3)
        assert (inside.source, inside.confidence) == ("test", None)
        assert inside.basis == ("by_hand" if decision.action == "add" else "confirmed")
        assert not bar.open


def test_a_rejected_height_is_no_candidate():
    points = find_points(crossbar(), Sizes(**WRITTEN), [decide("reject", 510)])
    bar = feature(points, (300, 0), (100, 500))
    shown = {c.view for gap in bar.open for c in gap.candidates}
    assert "left" not in shown | {c.view for v in bar.levels for c in v.seen_in if v.z_mm > 300}


def test_a_height_can_be_added_where_no_line_was_found():
    extra = Decision(
        action="add", x=(0, 40), y=(300, 340), z_mm=130, error_mm=5, source="read by a person"
    )
    points = find_points(pictures(BOX), decisions=[extra])
    (added,) = [f for f in points.features if f.kind == "by_hand"]
    assert (added.x, added.levels[0].z_mm) == ((0, 40), 130)


def test_wrong_decisions_are_refused():
    sizes = Sizes(**WRITTEN)
    nowhere = Decision(action="confirm", x=(0, 40), y=(300, 340), z_mm=130, source="test")
    for decisions, text in (
        ([decide("confirm", 300)], "no candidate"),
        ([nowhere], "not found"),
        ([decide("confirm", 160), decide("add", 170, error_mm=1)], "earlier decision"),
    ):
        with pytest.raises(DepthError, match=text):
            find_points(crossbar(), sizes, decisions)
    with pytest.raises(ValueError, match="needs its error"):
        decide("add", 160)


def test_two_shapes_that_look_alike_from_one_side_stay_open():
    """Both towers have the same place along X, so the side view alone cannot tell them apart."""
    top, _, _, left = pictures(TOWER, LOW_TOWER)
    points = find_points([top, left])
    for shape in (TOWER, LOW_TOWER):
        f = feature(points, *shape[:2])
        assert "inside" not in heights(f)
        assert "inside" in {gap.side for gap in f.open}


def test_nothing_is_said_without_a_second_picture_or_on_a_flat_one():
    top = pictures(BOX)[0]
    points = find_points([top])
    assert points.features
    assert not any(f.levels or f.open for f in points.features)
    empty = View("front", np.ones((200, 300)), 2.0, (0.0, 0.0))
    points = find_points([top, empty])
    assert not any(f.levels for f in points.features)
    assert [p.used for p in points.pictures] == [True, False]
    with pytest.raises(DepthError, match="No closed line"):
        find_points([View("top", np.full((200, 300), 0.5), 2.0, (0.0, 0.0))])


def test_brightness_alone_never_gives_a_height():
    """A painted patch looks like a step in the top picture, but no other picture shows it."""
    shape = part(shapes=[BOX])
    paint = np.ones(shape.z.shape)
    paint[300:400, 200:400] = 0.6
    points = find_points([draw(shape, name, paint=paint) for name in VIEWS])
    count, wrong = mistakes(points, shape.lines)
    assert (count, wrong) == (4, [])
    assert sum(len(f.levels) for f in points.features) == 4


def test_unusable_sets_of_views_are_refused():
    top, front, *_ = pictures(BOX)
    under = View("under", top.picture, top.mm_per_pixel, top.centre_mm)
    for views, text in (((front,), "top"), ((top, top), "once"), ((top, under), "below")):
        with pytest.raises(DepthError, match=text):
            find_points(views)
    with pytest.raises(DepthError, match="agreement"):
        find_points([top], agreement_mm=float("nan"))


@pytest.mark.parametrize("name", FRAMES)
def test_right_up_and_toward_the_viewer_form_a_right_handed_frame(name):
    right, up, toward = np.zeros((3, 3))
    for vector, (axis, sign) in zip((right, up, toward), FRAMES[name], strict=True):
        vector[axis] = sign
    assert np.array_equal(np.cross(right, up), toward)


def test_outlines_fit_a_recipe():
    """3 to 200 points, counter-clockwise, at least 1 mm apart, and no crossings."""
    points = find_points([draw(part("full"), name) for name in VIEWS])
    for f in points.features:
        ring = np.array(f.outline)
        if not len(ring):  # A sliver of a flank.
            assert not f.level_line and not f.levels
            continue
        assert 3 <= len(ring) <= 200
        assert not crosses(ring)
        after = np.roll(ring, -1, axis=0)
        assert np.hypot(*(after - ring).T).min() >= 1
        assert np.sum(ring[:, 0] * after[:, 1] - after[:, 0] * ring[:, 1]) > 0
    tower = np.array(feature(points, (-420, -220), (140, 140)).outline)
    assert abs(np.hypot(*(tower - (-420, -220)).T) - 70).max() < 3  # One and a half pixels.


def test_crossing_lines_are_noticed():
    square = np.array([(0, 0), (10, 0), (10, 10), (0, 10)], float)
    assert not crosses(square)
    assert crosses(square[[0, 2, 1, 3]])
    touching = np.array([(0, 0), (10, 0), (10, 10), (5, 0), (0, 10)], float)
    assert crosses(touching)


def test_left_and_right_halves_name_each_other():
    right = ((-300, -200), (120, 120), 60, 0, True)
    points = find_points(pictures(BOX, right, LOW_TOWER))
    one, other = (feature(points, *shape[:2]) for shape in (right, LOW_TOWER))
    assert (one.pair, other.pair) == (other.id, one.id)
    assert feature(points, *BOX[:2]).pair is None
    points = find_points(pictures(BOX, TOWER, LOW_TOWER))  # The same place, another height.
    assert feature(points, *TOWER[:2]).pair is None


def write_request(folder, **changes):
    image = pytest.importorskip("PIL.Image")
    entries = []
    for view in pictures(BOX, TOWER):
        grey = (view.picture * 255).round().astype("uint8")
        image.fromarray(grey).save(folder / f"{view.name}.png")
        entries.append(
            {
                "view": view.name,
                "file": f"{view.name}.png",
                "mm_per_pixel": view.mm_per_pixel,
                "centre_mm": view.centre_mm,
            }
        )
    data = {"pictures": entries, "purpose": "synthetic_test", "sizes": WRITTEN, **changes}
    path = folder / "request.json"
    path.write_text(json.dumps(data), "utf-8")
    return path


def command(request, output):
    return subprocess.run(
        [sys.executable, "-m", "ves.depth", "--request", request, "--output", output],
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_command_line_writes_heights_and_their_source(tmp_path):
    request, output = write_request(tmp_path), tmp_path / "out"
    done = command(request, output)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["heights"] == 6
    data = json.loads((output / "depth.json").read_text("utf-8"))
    assert data["format"] == "ves.depth.v1"
    source = json.loads((output / "source.json").read_text("utf-8"))
    assert set(source["sha256"]) == set(VIEWS)
    again = command(request, output)
    assert again.returncode == 1
    assert "already exists" in again.stderr


def test_command_line_keeps_private_output_out_of_a_git_checkout(tmp_path):
    (tmp_path / "checkout" / ".git").mkdir(parents=True)
    request = write_request(tmp_path, purpose="private")
    done = command(request, tmp_path / "checkout" / "deep" / "out")
    assert done.returncode == 1
    assert "outside any Git checkout" in done.stderr
    assert not (tmp_path / "checkout" / "deep").exists()


def test_a_box_outside_the_picture_is_refused(tmp_path):
    request = write_request(tmp_path)
    data = json.loads(request.read_text("utf-8"))
    data["pictures"][0]["box"] = [0, 0, 99999, 50]
    request.write_text(json.dumps(data), "utf-8")
    done = command(request, tmp_path / "out")
    assert done.returncode == 1
    assert "does not lie in its picture" in done.stderr


def test_hidden_parts_in_rows_stay_open():
    """A hidden box fits one edge of its row and one of its column, both equally high."""
    columns, rows = {-300: 160, 100: 200, 400: 120}, {-250: 120, 0: 160, 250: 100}
    heights = {(-300, -250): 45, (400, -250): 150, (-300, 250): 150, (100, 0): 95, (400, 250): 75}
    boxes = [
        ((x, y), (length, width), heights.get((x, y), 60), 0, False)
        for x, length in columns.items()
        for y, width in rows.items()
    ]
    pictures = [draw(part(shapes=boxes), name) for name in ("top", "front", "left")]
    points = find_points(pictures, Sizes(x=(-600, 600), y=(-400, 400), z=(0, 250)))
    (hidden,) = [f for f in points.features if abs(f.x[0] + 380) < 5 and abs(f.y[0] + 310) < 5]
    assert [v.z_mm for v in hidden.levels if v.side == "inside"] == []  # Its real height is 145.
    (found,) = [o for o in hidden.open if o.side == "inside"]
    assert found.reason == "shared"
    assert [c.z_mm for c in found.candidates] == pytest.approx([250, 250], abs=3)
