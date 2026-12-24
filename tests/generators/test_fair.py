import math
import random

import pytest

from ves.generators import fair, steps


def wavering(line, size, seed=3):
    """The line as a hand draws it, up to `size` to either side. Its ends stay."""
    rng = random.Random(seed)
    middle = [tuple(v + rng.uniform(-size, size) for v in p) for p in line[1:-1]]
    return [line[0], *middle, line[-1]]


def arc(radius, start, end, count, x=0.0, y=0.0):
    ways = [math.radians(start + (end - start) * i / count) for i in range(count + 1)]
    return [(x + radius * math.cos(w), y + radius * math.sin(w)) for w in ways]


def test_small_dips_go_and_the_line_stays_where_it_was_drawn():
    meant = arc(2000, 60, 100, 40)
    drawn = wavering(meant, 1.5)
    assert len(fair._dips(fair.even(drawn, 280))) > 5
    smooth = fair.open_line(drawn, [])
    assert not fair._dips(smooth)
    assert smooth[0] == drawn[0] and smooth[-1] == drawn[-1]
    assert max(fair.nearest(p, smooth)[0] for p in meant) < 3


def test_a_bend_that_was_meant_stays():
    left = arc(600, -90, -60, 10)
    x, y = left[-1]
    turned = arc(600, 120, 90, 10, x + 300, y - 600 * math.sin(math.radians(120)))
    drawn = [*left, *turned[1:]]
    smooth = fair.open_line(wavering(drawn, 0.3), [])
    ways = [turn for turn, deep in fair.bends(smooth) if deep > 1]
    assert [round(math.copysign(1, w)) for w in ways] == [1, -1]
    assert max(fair.nearest(p, smooth)[0] for p in drawn) < 1


def test_straight_line_and_corners_stay_exact():
    square = [(0.0, 0.0), (800.0, 0.0), (800.0, 500.0), (0.0, 500.0)]
    [(ring, off, dips)] = fair.together([(square, fair.corners(square, [], 5))])
    assert ring == square and off < 1e-6 and not dips


def test_round_line_without_corners_is_smooth_where_it_begins():
    ring = arc(400, 0, 360, 60)[:-1]
    [(found, off, _)] = fair.together([(ring, [])])
    assert off < 0.6 and not fair.sharp(found)
    assert max(fair.turns(found)) < 2 * min(fair.turns(found))


@pytest.mark.parametrize("turned", [False, True])
def test_two_lines_that_share_an_edge_still_share_it(turned):
    shared = wavering([(3 * math.sin(z / 90), float(z)) for z in range(0, 1001, 40)], 0.8)
    left = [*shared, (-700.0, 1000.0), (-700.0, 0.0)]
    right = [(900.0, 0.0), (900.0, 1200.0), (0.0, 1200.0), *shared[::-1]]
    rings = [left[::-1] if turned else left, right]
    marks = [[i for i, p in enumerate(r) if p not in shared[1:-1]] for r in rings]
    one, other = (ring for ring, _, _ in fair.together(list(zip(rings, marks, strict=True))))
    edge = [p for p in one if p[0] > -300]
    assert len(edge) > 10
    assert max(fair.nearest(p, [*other, other[0]])[0] for p in edge) < 0.25


def test_smooth_line_is_one_curve_from_corner_to_corner():
    ring = [*arc(500, 0, 90, 20), (0.0, 0.0)]
    profile = steps.smooth(ring)
    assert [s["kind"] for s in profile["segments"]] == ["spline", "line", "line"]
    assert steps.smooth(arc(500, 0, 360, 80)[:-1])["kind"] == "closed_spline"
    square = [(0, 0), (800, 0), (800, 500), (0, 500)]
    assert steps.smooth(square) == steps.polygon(square)


def test_a_long_straight_piece_beside_a_curve_does_not_make_it_swing():
    ring = [(0.0, 0.0), (900.0, 0.0), *arc(300, -90, 90, 20, 900, 300)[1:], (0.0, 600.0)]
    profile = steps.smooth(ring)
    kinds = [s["kind"] for s in profile["segments"]]
    assert kinds.count("spline") == 1 and kinds.count("line") == 3
