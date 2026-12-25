"""Smooth lines through points drawn by hand, which waver a little, with real corners kept.

A hand sets points a few millimetres to either side of the line it means. A curve through all of
them dips in and out. Here a line between two corners is made as smooth as it needs to be to lose
the small dips, and no smoother, so a bend that was meant stays.
"""

import itertools
import math
from bisect import bisect_right
from dataclasses import dataclass, field

Flat = tuple[float, float]
Line = list[Flat]
FINE_MM = 5.0  # Between two places of a line while it is worked on,
MOST_PLACES = 800  # or more on a very long one.
WAVE_MM = 50.0  # Waves shorter than this are taken out everywhere,
STIFFER = 1.4  # and longer ones step by step around a dip, until it is gone
MOST_ROUNDS = 40  # or this many steps are done.
DIP_MM = 3.0  # A bend the other way that is flatter than this was not meant.
FLAT_MM = 0.02  # Nobody sees a dip flatter than this.
FARTHEST_MM = 10.0  # From the drawn line.
SAME_MM = 0.5  # Two lines closer than this are one.
BESIDE_MM = 100.0  # Two lines closer together over less than this only meet.
APART_MM = 40.0  # Between two points of the finished line on a curve,
TURN_DEGREES = 8.0  # which turns no more than this at one point
BULGE_MM = 0.2  # and stands out no more than this between two.
SWING_MM = 0.5  # A curve that stands out more would leave the line.
CURVE_PLACES = 8  # Looked at between two points of a curve.
CORNER_DEGREES = 25.0  # A turn at one point from which it is a corner in any case,
DRAWN_DEGREES = 10.0  # and one from which it is where the drawing marks a corner.


@dataclass
class Run:
    """The part of a closed line from one corner to the next."""

    line: Line  # As drawn.
    faired: Line = field(default_factory=list)
    off: float = 0.0  # Largest distance from the drawn line.
    dips: int = 0  # Small ones that are left.


def turn(a: Flat, p: Flat, b: Flat) -> float:
    """Degrees to the left at p."""
    u, v = (p[0] - a[0], p[1] - a[1]), (b[0] - p[0], b[1] - p[1])
    return math.degrees(math.atan2(u[0] * v[1] - u[1] * v[0], math.sumprod(u, v)))


def turns(ring: Line) -> list[float]:
    count = len(ring)
    return [turn(ring[i - 1], ring[i], ring[(i + 1) % count]) for i in range(count)]


def _lengths(line: Line) -> list[float]:
    found = [0.0]
    for a, b in zip(line, line[1:], strict=False):
        found.append(found[-1] + math.dist(a, b))
    return found


def even(line: Line, count: int) -> Line:
    """The same open line with `count` pieces of equal length."""
    along, last, found = _lengths(line), len(line) - 2, []
    for k in range(count + 1):
        s = along[-1] * k / count
        i = min(max(bisect_right(along, s) - 1, 0), last)
        t = (s - along[i]) / (along[i + 1] - along[i]) if along[i + 1] > along[i] else 0.0
        found.append(tuple(p + (q - p) * t for p, q in zip(line[i], line[i + 1], strict=True)))
    return [line[0], *found[1:-1], line[-1]]


def nearest(p: Flat, line: Line) -> tuple[float, Flat]:
    """Distance to an open line, and the place on it."""
    best = math.inf, line[0]
    for a, b in zip(line, line[1:], strict=False):
        way = b[0] - a[0], b[1] - a[1]
        size = math.sumprod(way, way)
        t = math.sumprod((p[0] - a[0], p[1] - a[1]), way) / size if size else 0.0
        t = min(max(t, 0.0), 1.0)
        at = a[0] + t * way[0], a[1] + t * way[1]
        best = min(best, (math.dist(p, at), at))
    return best


def _smoothed(line: Line, waves: list[float], step: float) -> Line:
    """The evenly spaced line without waves shorter than `waves` at each place; its ends stay.

    Least squares with a penalty on how fast the bend changes: straight lines and round arcs cost
    nothing.
    """
    count = len(line)
    if count < 5:
        return line
    weights = [(wave / (math.tau * step)) ** 6 for wave in waves]
    # One row for each place: itself and the three after it. The matrix is symmetric.
    rows = [[1.0, 0.0, 0.0, 0.0] for _ in line]
    third = (-1.0, 3.0, -3.0, 1.0)
    for i in range(count - 3):
        weight = (weights[i + 1] + weights[i + 2]) / 2
        for j in range(4):
            for k in range(j, 4):
                rows[i + j][k - j] += weight * third[j] * third[k]
    hold = 1e9 * (1 + max(weights))
    values = [list(p) for p in line]
    for i in (0, count - 1):
        rows[i][0] += hold
        values[i] = [v * (1 + hold) for v in line[i]]
    for i in range(count):
        own = list(rows[i])
        for k in range(1, 4):
            if i + k >= count:
                break
            share = own[k] / own[0]
            for j in range(k, 4):
                rows[i + k][j - k] -= share * own[j]
            for axis in (0, 1):
                values[i + k][axis] -= share * values[i][axis]
    found: list = [None] * count
    for i in reversed(range(count)):
        found[i] = tuple(
            (
                values[i][axis]
                - math.fsum(rows[i][k] * found[i + k][axis] for k in range(1, 4) if i + k < count)
            )
            / rows[i][0]
            for axis in (0, 1)
        )
    return [line[0], *found[1:-1], line[-1]]


def _stretches(line: Line) -> list[tuple[float, float, int, int]]:
    """Each stretch that turns one way: how far, how deep it is, and its first and last place."""
    ways = [turn(*line[i - 1 : i + 2]) for i in range(1, len(line) - 1)]
    found, start = [], 0
    for i in range(1, len(ways) + 1):
        if i < len(ways) and (ways[i] > 0) == (ways[start] > 0):
            continue
        part = line[start : i + 2]
        a, b = part[0], part[-1]
        size = math.dist(a, b) or 1.0
        deep = max(
            abs((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])) / size for p in part
        )
        found.append((math.fsum(ways[start:i]), deep, start, i + 1))
        start = i
    return found


def bends(line: Line) -> list[tuple[float, float]]:
    """How far each stretch of an open line turns, to the left if positive, and how deep it is."""
    return [s[:2] for s in _stretches(line)]


def _dips(line: Line) -> list[tuple[int, int]]:
    """The first and last place of each stretch that was not meant."""
    found = [s for s in _stretches(line) if s[1] > FLAT_MM]
    return [s[2:] for s in found if s[1] < DIP_MM] if len(found) > 1 else []


def _faired(run: Run, closed: bool) -> None:
    long = _lengths(run.line)[-1]
    count = max(4, min(MOST_PLACES, math.ceil(long / FINE_MM)))
    line, step = even(run.line, count), long / count
    if len(run.line) == 2:
        run.faired = line
        return
    best, waves = None, [WAVE_MM] * len(line)
    for _ in range(MOST_ROUNDS):
        if closed:  # Once more before and after, so that both ends meet smoothly.
            thrice = [*waves[:-1], *waves[:-1], *waves]
            found = _smoothed([*line[:-1], *line[:-1], *line], thrice, step)[count : 2 * count]
            found.append(found[0])
        else:
            found = _smoothed(line, waves, step)
        off = max(math.dist(p, q) for p, q in zip(found, line, strict=True))
        if off > FARTHEST_MM and best:
            break
        dips = _dips(found)
        if best is None or len(dips) < best[0]:
            best = len(dips), off, found
        if not dips:
            break
        stiffer = set()
        for a, b in dips:
            near = max(b - a, math.ceil(waves[(a + b) // 2] / step / 2))
            around = range(a - near, b + near + 1)
            stiffer |= {k % count if closed else k for k in around if closed or 0 <= k <= count}
        waves = [w * STIFFER if k in stiffer else w for k, w in enumerate(waves)]
        if closed:
            waves[-1] = waves[0]
    run.dips, run.off, run.faired = best


def open_line(points: Line, marks: list[int]) -> Line:
    """An open line made smooth between its corners, as points close together."""
    last = len(points) - 1
    ends = {0, last, *(i % (last + 1) for i in marks)}
    ends |= {i for i in range(1, last) if abs(turn(*points[i - 1 : i + 2])) >= CORNER_DEGREES}
    ends = sorted(ends)
    found: Line = []
    for a, b in zip(ends, ends[1:], strict=False):
        run = Run(points[a : b + 1])
        _faired(run, False)
        found += run.faired[:-1]
    return [*found, points[-1]]


def curve(points: Line) -> list[Line]:
    """The curve that the kernel lays through these points: a few places on each piece.

    It is a cubic spline over the lengths of the pieces. Its direction at both ends is that of the
    cubic through the four points there.
    """
    along = _lengths(points)
    if len(points) < 3 or min(b - a for a, b in itertools.pairwise(along)) <= 0:
        return [[a, b] for a, b in itertools.pairwise(points)]
    sizes = [b - a for a, b in itertools.pairwise(along)]
    slopes = []
    for axis in (0, 1):
        values = [p[axis] for p in points]
        rises = [(b - a) / h for a, b, h in zip(values, values[1:], sizes, strict=False)]
        first = _slope(along[:4], values[:4])
        last = -_slope([-s for s in along[:-5:-1]], values[:-5:-1])
        # Each inner point: the bend is the same on both sides of it.
        found, factors = [first], [0.0]
        for i in range(1, len(points) - 1):
            before, after = sizes[i - 1], sizes[i]
            right = 3 * (after * rises[i - 1] + before * rises[i])
            size = 2 * (before + after) - after * factors[-1]
            factors.append(before / size)
            found.append((right - after * found[-1]) / size)
        found.append(last)
        for i in range(len(points) - 2, 0, -1):
            found[i] -= factors[i] * found[i + 1]
        slopes.append(found)
    pieces = []
    for i, h in enumerate(sizes):
        piece = []
        for k in range(CURVE_PLACES + 1):
            t = k / CURVE_PLACES
            shares = (
                (2 * t**3 - 3 * t**2 + 1, points[i]),
                ((t**3 - 2 * t**2 + t) * h, [s[i] for s in slopes]),
                (3 * t**2 - 2 * t**3, points[i + 1]),
                ((t**3 - t**2) * h, [s[i + 1] for s in slopes]),
            )
            piece.append(tuple(sum(share * v[axis] for share, v in shares) for axis in (0, 1)))
        pieces.append(piece)
    return pieces


def _slope(along: list[float], values: list[float]) -> float:
    """Slope at the first of a few places, of the polynomial through all of them."""
    total = 0.0
    for i, (s, v) in enumerate(zip(along, values, strict=True)):
        others = [o for k, o in enumerate(along) if k != i]
        below = math.prod(s - o for o in others)
        above = sum(
            math.prod(along[0] - o for m, o in enumerate(others) if m != skip)
            for skip in range(len(others))
        )
        total += v * above / below
    return total


def swung(points: Line) -> int | None:
    """An inner point at which the curve through these points has to end, if it leaves them.

    Between the points of a finished curve it stands out by `BULGE_MM`. Where it does so by more, it
    was bent out of a straight piece beside a corner.
    """
    if len(points) < 3:
        return None
    pieces = zip(curve(points), itertools.pairwise(points), strict=True)
    off = [max(nearest(p, list(ends))[0] for p in piece) for piece, ends in pieces]
    worst = max(range(len(off)), key=lambda i: off[i])
    if off[worst] <= SWING_MM:
        return None
    inner = [i for i in (worst, worst + 1) if 0 < i < len(points) - 1]
    return max(inner, key=lambda i: abs(turn(*points[i - 1 : i + 2])))


def corners(ring: Line, drawn: Line, near: float) -> list[int]:
    """The points of a closed line that are corners. `drawn` are the corners in the drawing."""
    ways = turns(ring)
    found = {i for i, t in enumerate(ways) if abs(t) >= CORNER_DEGREES}
    for mark in drawn:
        away, i = min((math.dist(p, mark), i) for i, p in enumerate(ring))
        if away <= near and abs(ways[i]) >= DRAWN_DEGREES:
            found.add(i)
    return sorted(found)


def sharp(ring: Line) -> list[int]:
    """The corners of a finished line. On a curve the points beside one turn as much as it does."""
    ways, count = turns(ring), len(ring)
    return [
        i
        for i, t in enumerate(ways)
        if abs(t) >= CORNER_DEGREES
        or abs(t) > (TURN_DEGREES + DRAWN_DEGREES) / 2
        and max(ways[i - 1] / t, ways[(i + 1) % count] / t) < 0.5
    ]


def _cut(ring: Line, marks: list[int]) -> list[Run]:
    count = len(ring)
    marks = marks or [0]
    ends = zip(marks, [*marks[1:], marks[0] + count], strict=True)
    return [Run([ring[i % count] for i in range(a, b + 1)]) for a, b in ends]


def _shifted(line: Line, start: Flat, end: Flat) -> Line:
    """The line with its ends moved, fading out along it so that no kink appears."""
    along = _lengths(line)
    moves = [(q[0] - p[0], q[1] - p[1]) for p, q in ((line[0], start), (line[-1], end))]
    found = []
    for p, s in zip(line, along, strict=True):
        x, y = p
        for (dx, dy), away in zip(moves, (s, along[-1] - s), strict=True):
            t = max(0.0, 1 - away / (along[-1] / 2))
            share = t * t * (3 - 2 * t)
            x, y = x + share * dx, y + share * dy
        found.append((x, y))
    return [start, *found[1:-1], end]


def _spaced(line: Line) -> Line:
    """Points of the finished line, as close as a smooth curve through them needs."""
    size = math.dist(line[0], line[-1])
    if size and max(nearest(p, [line[0], line[-1]])[0] for p in line) < FLAT_MM:
        return [line[0], line[-1]]
    along = _lengths(line)
    ways = [abs(turn(*line[i - 1 : i + 2])) for i in range(1, len(line) - 1)]
    # Each piece costs its share of the way and of the turn; all pieces then cost the same.
    costs = [0.0]
    for i in range(1, len(line)):
        near = ways[max(i - 2, 0) : i]
        bend = max(near) if near else 0.0
        long = along[i] - along[i - 1]
        bulge = math.sqrt(math.radians(bend) * long / (8 * BULGE_MM))
        costs.append(costs[-1] + max(long / APART_MM, bend / TURN_DEGREES, bulge))
    count, found = max(2, math.ceil(costs[-1])), [line[0]]
    for k in range(1, count):
        cost = costs[-1] * k / count
        i = min(bisect_right(costs, cost) - 1, len(line) - 2)
        t = (cost - costs[i]) / (costs[i + 1] - costs[i])
        found.append(tuple(p + (q - p) * t for p, q in zip(line[i], line[i + 1], strict=True)))
    return [*found, line[-1]]


def together(rings: list[tuple[Line, list[int]]]) -> list[tuple[Line, float, int]]:
    """Closed lines made smooth between their corners: the line, how far it moved, dips left.

    Where two of them run on each other they stay one line. The longer one is made smooth, and the
    other one is laid on it.
    """
    cut = [_cut(ring, marks) for ring, marks in rings]
    order = [(owner, run) for owner, runs in enumerate(cut) for run in runs]
    order.sort(key=lambda item: -_lengths(item[1].line)[-1])
    done: list[tuple[int, Run]] = []
    for owner, run in order:
        long = _lengths(run.line)[-1]
        fine = even(run.line, max(4, min(MOST_PLACES, math.ceil(long / FINE_MM))))
        for other, before in done:
            if other == owner:
                continue
            on_it = [nearest(p, before.line)[0] <= SAME_MM for p in fine]
            if all(on_it):
                run.faired = [nearest(p, before.faired)[1] for p in fine]
                break
            if sum(on_it) / len(fine) * long > BESIDE_MM:  # Each goes on alone at one end.
                run.faired, run.dips = fine, len(_dips(fine))
                before.faired = even(before.line, len(before.faired) - 1)
                before.dips, before.off = len(_dips(before.faired)), 0.0
                break
        if not run.faired:
            _faired(run, not rings[owner][1])
        done.append((owner, run))
    found = []
    for runs, (_, marks) in zip(cut, rings, strict=True):
        if marks:
            for i, run in enumerate(runs):  # Of two ends at a corner, the one that moved counts.
                after = runs[(i + 1) % len(runs)]
                corner = run.line[-1]
                ends = run.faired[-1], after.faired[0]
                at = max(ends, key=lambda p: math.dist(p, corner))
                run.faired = _shifted(run.faired, run.faired[0], at)
                after.faired = _shifted(after.faired, at, after.faired[-1])
        ring = [p for run in runs for p in _spaced(run.faired)[:-1]]
        off = max(nearest(p, run.line)[0] for run in runs for p in run.faired)
        found.append((ring, off, sum(run.dips for run in runs)))
    return found
