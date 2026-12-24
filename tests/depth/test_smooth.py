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


def fitted(shade, points, seed=0):
    picture = ndimage.gaussian_filter(shade, 1.2)
    picture = picture + np.random.default_rng(seed).normal(0, 0.01, picture.shape)
    picture[:8] = picture[-8:] = 1
    edges = Edges(picture)
    return steady_ring(edges, snap_outline(edges, points, 8).best)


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
    wide = radius > 30  # Beside wide roundings the straight piece is short, so it may only be told.
    distance = window(radius)
    shade = np.where(distance > 0, 0.5, 0.7)
    shade[220:261, 135:160] = 0
    place = fitted(shade, marked(radius))
    ends = np.array([s.ends[:, 1] for s in place.swerves])
    assert ends.min() < 230 < 250 < ends.max()
    if not wide:
        assert off(place, distance).max() < 1.8
        assert [s.straightened for s in place.swerves] == [True]
    assert off(place, distance).max() < 6


@pytest.mark.parametrize("radius", [15, 30, 60, 100, 140])
def test_a_real_step_is_kept_and_reported(radius):
    distance = window(radius)
    notch = (abs(COLUMNS - 330) < 25) & (ROWS < 250)
    distance = np.where(notch, np.minimum(distance, ROWS - 107), distance)
    place = fitted(np.where(distance > 0, 0.5, 0.7), marked(radius))
    within = (abs(place.points[:, 0] - 330) < 15) & (place.points[:, 1] < 200)
    assert place.points[within, 1] == pytest.approx(106.5, abs=1.5)
    assert place.swerves and not any(s.straightened for s in place.swerves)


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
