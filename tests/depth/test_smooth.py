"""Closed outlines: smooth between their corners, and real steps are kept and reported."""

import pytest

np = pytest.importorskip("numpy", reason="Depth needs the cad extra")
pytest.importorskip("scipy", reason="Depth needs the cad extra")

from scipy import ndimage  # noqa: E402

from ves.depth.smooth import steady_ring  # noqa: E402
from ves.depth.snap import Edges, snap_outline  # noqa: E402

ROWS, COLUMNS = np.mgrid[:500, :700].astype(float)
HALF = np.array([220, 150])  # Of a window with round corners around (350, 250).


def window(radius):
    """Distance to the edge of the window, positive inside."""
    beyond = np.stack([abs(COLUMNS - 350), abs(ROWS - 250)], -1) - (HALF - radius)
    outside = np.hypot(*np.maximum(beyond, 0).transpose(2, 0, 1))
    return radius - outside - np.minimum(beyond.max(axis=-1), 0)


def marked(radius):
    """Its outline as a person marks it, about 2 pixels off."""
    points, random = [], np.random.default_rng(5)
    for k, corner in enumerate(((-1, -1), (1, -1), (1, 1), (-1, 1))):
        angles = np.pi + (k + np.linspace(0, 1, 5)) * np.pi / 2
        around = np.column_stack([np.cos(angles), np.sin(angles)])
        points.append((350, 250) + np.array(corner) * (HALF - radius) + radius * around)
    return np.vstack(points) + 2 + random.normal(0, 1, (20, 2))


def fitted(shade, points, seed=0, mm=None):
    picture = ndimage.gaussian_filter(shade, 1.2)
    picture = picture + np.random.default_rng(seed).normal(0, 0.01, picture.shape)
    picture[:8] = picture[-8:] = 1
    edges = Edges(picture, mm)
    return steady_ring(edges, snap_outline(edges, points, 8).best, points)


def off(place, distance):
    """How far the points lie from the true edge."""
    return abs(ndimage.map_coordinates(distance, place.points.T[::-1], order=1))


@pytest.mark.parametrize("seed", [0, 1])
@pytest.mark.parametrize("radius", [15, 30, 60, 100, 140])
def test_a_round_window_is_smooth_and_keeps_its_shape(radius, seed):
    distance = window(radius)
    place = fitted(np.where(distance > 0, 0.5, 0.7), marked(radius), seed)
    assert off(place, distance).max() < 1.8
    assert place.swerves == ()


@pytest.mark.parametrize("radius", [15, 30, 60, 100, 140])
def test_a_dark_block_does_not_draw_the_outline_in(radius):
    """It lies 5 pixels within the edge, so that the edge has no peak of its own there."""
    distance = window(radius)
    shade = np.where(distance > 0, 0.5, 0.7)
    shade[220:261, 135:160] = 0
    place = fitted(shade, marked(radius))
    assert off(place, distance).max() < 1.8


@pytest.mark.parametrize("length", [40, 80, 170])
@pytest.mark.parametrize("gap", [5, 6, 7])
@pytest.mark.parametrize("radius", [15, 60])
def test_a_dark_seal_within_the_edge_is_left_or_named(radius, gap, length):
    """The outline may lie on the seal only a little, or with a word."""
    distance = window(radius)
    shade = np.where(distance > 0, 0.5, 0.7)
    shade[(abs(ROWS - 100 - gap) <= 1.5) & (abs(COLUMNS - 350) < length / 2)] = 0
    place = fitted(shade, marked(radius))
    assert off(place, distance).max() < (4.5 if place.swerves else 3.1)


@pytest.mark.parametrize("gap", [5, 6, 7])
def test_a_seal_all_around_is_left_and_named(gap):
    """The mark lies on the edge farther out, so that one counts."""
    distance = window(60)
    shade = np.where(distance > 0, 0.5, 0.7)
    shade[abs(distance - gap) < 1.5] = 0
    place = fitted(shade, marked(60))
    assert np.percentile(off(place, distance), 90) < 3.1  # At 5 pixels the two edges blur together.
    assert [s.away for s in place.swerves] == [pytest.approx(gap, abs=1.6)]


@pytest.mark.parametrize("gap", [7, 9])
def test_a_frame_beside_a_white_opening_needs_no_word(gap):
    """The border to the paper is the opening itself, as in a door without its panel."""
    distance = window(60)
    shade = np.where(distance > 0, 1.0, 0.55)
    shade[(distance < -gap) & (COLUMNS < 450)] = 0.75
    place = fitted(shade, marked(60))
    assert off(place, distance).max() < 1.8
    assert place.swerves == ()


def test_seals_that_stay_are_named_once():
    distance = window(30)
    shade = np.where(distance > 0, 0.5, 0.7)
    shade[(abs(distance - 6) < 1.5) & (abs(ROWS - 250) < 100)] = 0  # On the left and the right.
    place = fitted(shade, marked(30))
    assert len([s for s in place.swerves if not s.straightened]) <= 1
    assert off(place, distance).max() < 3.1 or place.swerves


def ringed(radius, gap, width, inside=0.5, outside=0.7):
    """A window with a dark line all around, some pixels outside its edge."""
    distance = window(radius)
    shade = np.where(distance > 0, inside, outside)
    shade[(-distance > gap) & (-distance < gap + width)] = 0.15
    return shade, distance


@pytest.mark.parametrize("radius", [30, 60, 100])
@pytest.mark.parametrize("gap", [4, 5])
def test_a_dark_line_all_around_outside_does_not_draw_the_outline_out(radius, gap):
    shade, distance = ringed(radius, gap, 2.5)
    place = fitted(shade, marked(radius))
    assert np.percentile(off(place, distance), 90) < 2
    assert len(place.swerves) == 1  # Two edges: a person has to look.


def test_a_mark_nearer_to_the_line_outside_says_so():
    shade, distance = ringed(60, 5, 2.5)
    middle = np.array([350, 250])
    ray = marked(60) - middle
    place = fitted(shade, middle + ray + 4 * ray / np.hypot(*ray.T)[:, None])
    assert np.percentile(off(place, distance), 90) < 2 or place.swerves


@pytest.mark.parametrize("half", [1.2, 2])
def test_a_plain_line_drawing_needs_no_word(half):
    distance = window(60)
    place = fitted(np.where(abs(distance) < half, 0.15, 1.0), marked(60))
    assert off(place, distance).max() < 3
    assert place.swerves == ()


@pytest.mark.parametrize("seed", [0, 1])
def test_a_small_opening_with_a_line_within_is_named_or_right(seed):
    beyond = np.stack([abs(COLUMNS - 350), abs(ROWS - 250)], -1) - (8, 4)
    distance = 4 - np.hypot(*np.maximum(beyond, 0).transpose(2, 0, 1))
    distance = distance - np.minimum(beyond.max(axis=-1), 0)  # 24 by 16 pixels.
    shade = np.where(distance > 0, 0.5, 0.6)
    shade[(distance > 5) & (distance < 8)] = 0.15
    points = np.array([(339, 243), (361, 243), (361, 257), (339, 257)], float)
    place = fitted(shade, points, seed)
    assert np.percentile(off(place, distance), 90) < 3 or place.swerves


def test_a_coarse_picture_names_every_dent_of_10_mm():
    assert [Edges(ROWS, mm).reported * mm for mm in (2, 4.5, 5.2)] == pytest.approx([5, 9, 9])


@pytest.mark.parametrize("depth", [3, 7, 10])
@pytest.mark.parametrize("radius", [15, 30, 60, 100, 140])
def test_a_real_step_is_kept_and_reported(radius, depth):
    distance = window(radius)
    notch = (abs(COLUMNS - 330) < 25) & (ROWS < 250)
    distance = np.where(notch, np.minimum(distance, ROWS - 100 - depth), distance)
    place = fitted(np.where(distance > 0, 0.5, 0.7), marked(radius))
    within = (abs(place.points[:, 0] - 330) < 15) & (place.points[:, 1] < 200)
    assert place.points[within, 1] == pytest.approx(99.5 + depth, abs=2)
    assert not any(s.straightened for s in place.swerves)
    assert place.swerves or depth == 3  # Evened out by up to 1.5 pixels, that is not named.


def test_blunt_corners_are_no_swerves():
    corners = np.array([(120, 380), (140, 120), (330, 100), (520, 130), (600, 380), (360, 392)])
    following = np.roll(corners, -1, axis=0)
    along = following - corners
    across = np.column_stack([-along[:, 1], along[:, 0]]) / np.hypot(*along.T)[:, None]
    grid = np.stack([COLUMNS, ROWS], -1)
    distance = np.min([(grid - c) @ a for c, a in zip(corners, across, strict=True)], axis=0)
    place = fitted(np.where(distance > 0, 0.5, 0.7), corners + 2.0)
    assert np.percentile(off(place, distance), 95) < 1
    assert place.swerves == ()


def lamp(faint, rim, gap=6, seed=0):
    """An opening with a faint sloping edge, and a dark slot with a bright rim beside that edge."""
    slope = (COLUMNS + ROWS - 510) / np.sqrt(2)  # Below 0 within the opening.
    inside = np.minimum.reduce([COLUMNS - 80, ROWS - 70, 380 - COLUMNS, 260 - ROWS, -slope])
    along = abs(COLUMNS - ROWS - 120) / np.sqrt(2) < 65
    shade = np.where(inside > 0, 0.6 - faint, 0.6)
    shade[(inside > 0) & (inside < 5) & ((ROWS < 90) | (COLUMNS < 100))] = 0.1  # Strong elsewhere.
    shade[(slope < -gap) & (slope > -gap - 30) & along] = 0.15
    if rim:
        shade[(abs(slope + gap) < 1) & along] = 0.95
    shade = ndimage.gaussian_filter(shade, 1.1)
    shade += np.random.default_rng(seed).normal(0, 0.008, shade.shape)
    points = [(81, 71), (230, 70), (379, 71), (381, 128), (340, 170), (300, 211), (251, 259)]
    shade[:8] = shade[-8:] = 1  # Paper.
    return Edges(shade), np.array([*points, (160, 261), (81, 259), (79, 160)], float), slope


@pytest.mark.parametrize("faint", [0.08, 0.15, 0.25])
@pytest.mark.parametrize("rim", [False, True])
def test_a_faint_edge_at_the_mark_wins_over_a_strong_one_beside_it(faint, rim):
    edges, points, slope = lamp(faint, rim)
    found = steady_ring(edges, snap_outline(edges, points, 8).best, points)
    away = ndimage.map_coordinates(slope, found.points.T[::-1], order=1)
    there = (found.points.sum(axis=1) > 480) & (abs(found.points[:, 1] - 195) < 50)
    assert abs(away[there]).max() < 2.5


def test_a_note_says_where_the_line_was_farthest_away():
    edges, points, slope = lamp(0.08, True)
    found = steady_ring(edges, snap_outline(edges, points, 8).best, points)
    note = max(found.swerves, key=lambda s: s.away)
    assert note.straightened
    away = abs(ndimage.map_coordinates(slope, note.farthest[::-1, None], order=1)[0])
    assert away == pytest.approx(note.away, abs=1.5)


def test_a_rough_mark_does_not_move_a_line_to_another_edge():
    away = window(60)
    shade = np.where(away > 0, 0.5, 0.7)
    shade[abs(away - 6) < 1.5] = 0
    found = fitted(shade, marked(60))
    assert off(found, away).max() < 2.5


@pytest.mark.parametrize("gap", [3.5, 4.5])
@pytest.mark.parametrize("flange", [0.35, 0.8])
def test_a_flange_at_a_rough_mark_does_not_win_over_a_white_opening(gap, flange):
    # The painted edge wobbles, the flange beside it does not.
    away = window(100)
    wobble = 1.5 * np.sin(ROWS / 9) * (abs(ROWS - 250) < 60) * (COLUMNS > 400)
    shade = np.where(away + wobble > 0, 1.0, 0.6)
    shade[(abs(away + gap) < 1) & (COLUMNS > 400)] = flange
    points = marked(100)
    middle = np.array((350, 250))
    right = points[:, 0] > 400
    out = (points - middle) / np.hypot(*(points - middle).T)[:, None]
    points[right] += (gap - 2) * out[right]
    found = fitted(shade, points)
    there = (abs(found.points[:, 1] - 250) < 100) & (found.points[:, 0] > 400)
    assert off(found, away)[there].max() < 2.6


def rounded(radius, inside=1.0):
    """A window with round corners and a mark of only two points in each of them."""
    x, y = abs(COLUMNS - 350) - 220 + radius, abs(ROWS - 250) - 150 + radius
    outside = np.hypot(np.maximum(x, 0), np.maximum(y, 0))
    distance = radius - outside - np.minimum(np.maximum(x, y), 0)
    along, up = 220 - radius, 150 - radius
    points = [(along, 150), (220, up), (220, -up), (along, -150)]
    points += [(-x, y) for x, y in points[::-1]]
    points = np.array(points, float) + (350, 250) + np.array([[1, -1], [-1, 1]] * 4)
    return np.where(distance > 0, inside, 0.6), distance, points


@pytest.mark.parametrize("radius", [40, 70, 106])
@pytest.mark.parametrize("inside", [1.0, 0.3])
def test_a_mark_that_cuts_round_corners_still_gives_the_whole_outline(radius, inside):
    shade, distance, points = rounded(radius, inside)
    place = fitted(shade, points)
    assert off(place, distance).max() < 2.5
    assert place.hidden == ()


def test_a_corner_without_an_edge_is_named():
    shade, distance, points = rounded(80, 0.3)
    fade = np.clip(np.hypot(COLUMNS - 545, ROWS - 125) / 35 - 1, 0, 1)
    place = fitted(0.6 + (shade - 0.6) * fade, points)
    assert place.hidden
    for ends in place.hidden:
        assert np.hypot(*(ends.mean(axis=0) - (535, 135))) < 60


@pytest.mark.parametrize("white", [1.0, 0.3])
def test_a_person_can_say_that_the_faint_edge_at_the_mark_is_meant(white):
    distance = window(60)
    shade = np.where(distance > 0, white, 0.6)
    shade[(distance <= 0) & (distance > -5)] = 0.5  # A flange all around.
    middle = np.array((350, 250))
    points = marked(60) - 2  # Without the shift of these marks.
    points = middle + (points - middle) * (HALF + 5) / HALF
    picture = ndimage.gaussian_filter(shade, 1.0)
    picture += np.random.default_rng(0).normal(0, 0.008, picture.shape)
    picture[:8] = picture[-8:] = 1
    edges = Edges(picture)
    best = snap_outline(edges, points, 8)
    best = best.best or best.others[0]
    found = steady_ring(edges, best, points, at_mark=True)
    assert np.percentile(off(found, distance + 5), 95) < 2


def test_every_stretch_beside_a_second_edge_has_its_own_entry():
    distance = window(60)
    shade = np.where(distance > 0, 0.5, 0.7)
    beside = abs(ROWS - 250) > 60  # Above and below, but not at the middle of both sides.
    shade[(abs(distance - 6) < 1.5) & beside] = 0
    place = fitted(shade, marked(60))
    assert len(place.swerves) >= 2
    for swerve in place.swerves:
        assert swerve.farthest is not None


@pytest.mark.parametrize("seed", [24, 30, 162, 176, 208, 258, 262])
def test_following_a_corner_never_loses_the_rest_of_the_outline(seed):
    """Finding G179-1: it went over to the seal, turned round and met the far end of the outline."""
    rng = np.random.default_rng(seed)
    radius = 106 if seed % 6 == 0 else rng.uniform(30, 110)
    gap = rng.uniform(4, 8)
    along, up = 220 - radius, 150 - radius
    x, y = abs(COLUMNS - 280)[:420, :560] - along, abs(ROWS - 210)[:420, :560] - up
    outside = np.hypot(np.maximum(x, 0), np.maximum(y, 0))
    distance = radius - outside - np.minimum(np.maximum(x, y), 0)
    shade = np.where(distance > 0, rng.choice([0.8, 0.25]), rng.uniform(0.4, 0.65))
    shade[abs(distance + gap) < 1.2] = 0.05
    picture = ndimage.gaussian_filter(shade, 1.0) + rng.normal(0, 0.008, shade.shape)
    picture = np.clip(picture, 0, 1)
    picture[:6] = picture[-6:] = 1
    points = [(220, up), (along, 150), (-along, 150), (-220, up)]
    points += [(-220, -up), (-along, -150), (along, -150), (220, -up)]
    points = np.array(points) + (280, 210) + rng.normal(0, 1, (8, 2))
    edges = Edges(picture)
    snap = snap_outline(edges, points, 8)
    ring = steady_ring(edges, snap.best or snap.others[0], points).points
    for middle in ((280, 60), (280, 360), (60, 210), (500, 210)):  # All four sides are there.
        assert np.hypot(*(ring - middle).T).min() < 12


def test_an_outline_that_does_not_reach_the_mark_it_was_told_to_follow_is_named():
    """Finding G179-2."""
    distance = window(60)
    points = marked(60) - 2
    points = (350, 250) + (points - (350, 250)) * (HALF + 5) / HALF  # No edge is out there.
    edges = Edges(ndimage.gaussian_filter(np.where(distance > 0, 0.3, 0.6), 1.0))
    best = snap_outline(edges, points, 8).best
    assert not steady_ring(edges, best, points).swerves
    (swerve,) = steady_ring(edges, best, points, at_mark=True).swerves
    farthest = -ndimage.map_coordinates(distance, points.T[::-1], order=1).min()
    assert swerve.away == pytest.approx(farthest, abs=1)
    assert not swerve.straightened
