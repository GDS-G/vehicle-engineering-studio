"""Curves along the vehicle, in plain Python so that recipes need no CAD kernel."""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from ves.outline import hermite

Curve = Callable[[float], float]


@dataclass(frozen=True)
class Knot:
    """A value the curve must have at x. A corner may change slope, rounded within `blend` mm."""

    x: float
    value: float
    corner: bool = False
    blend: float = 0.0


def _slopes(xs: Sequence[float], ys: Sequence[float]) -> list[float]:
    """Slopes that never overshoot the given points (Fritsch and Carlson)."""
    steps = [(b - a) / (d - c) for a, b, c, d in zip(ys, ys[1:], xs, xs[1:], strict=False)]
    if len(steps) == 1:
        return [steps[0], steps[0]]
    slopes = [0.0] * len(xs)
    for i in range(1, len(xs) - 1):
        a, b = steps[i - 1], steps[i]
        if a * b > 0:
            h0, h1 = xs[i] - xs[i - 1], xs[i + 1] - xs[i]
            w0, w1 = 2 * h1 + h0, h1 + 2 * h0
            slopes[i] = (w0 + w1) / (w0 / a + w1 / b)
    for end, near, far, h0, h1 in (
        (0, steps[0], steps[1], xs[1] - xs[0], xs[2] - xs[1]),
        (-1, steps[-1], steps[-2], xs[-1] - xs[-2], xs[-2] - xs[-3]),
    ):
        slope = ((2 * h0 + h1) * near - h0 * far) / (h0 + h1)
        if slope * near <= 0:
            slope = 0.0
        elif near * far <= 0 and abs(slope) > 3 * abs(near):
            slope = 3 * near
        slopes[end] = slope
    return slopes


def through(knots: Iterable[Knot]) -> Curve:
    """Curve through every knot. Smooth between corners; each corner is rounded within its blend."""
    knots = sorted(knots, key=lambda k: k.x)
    if len(knots) < 2 or any(b.x - a.x < 1e-6 for a, b in zip(knots, knots[1:], strict=False)):
        raise ValueError("A curve needs at least two knots at different stations")
    xs, ys = [k.x for k in knots], [k.value for k in knots]
    breaks = [0, *(i for i in range(1, len(knots) - 1) if knots[i].corner), len(knots) - 1]
    runs = []
    for a, b in zip(breaks, breaks[1:], strict=False):
        runs.append((xs[a : b + 1], ys[a : b + 1], _slopes(xs[a : b + 1], ys[a : b + 1])))
    starts = [run[0][0] for run in runs]

    def raw(x: float, run) -> tuple[float, float]:
        rx, ry, rm = run
        i = min(max(bisect_right(rx, x) - 1, 0), len(rx) - 2)
        return hermite(x, rx[i], rx[i + 1], ry[i], ry[i + 1], rm[i], rm[i + 1])

    corners = []
    for i, index in enumerate(breaks[1:-1]):
        left, right = runs[i], runs[i + 1]
        x, value = xs[index], ys[index]
        reach = min(knots[index].blend, (x - left[0][0]) / 2, (right[0][-1] - x) / 2)
        slope = (raw(x, left)[1] + raw(x, right)[1]) / 2
        corners.append((x, value, reach, slope, left, right))

    def curve(x: float) -> float:
        x = min(max(x, xs[0]), xs[-1])
        for cx, value, reach, slope, left, right in corners:
            if abs(x - cx) < reach:
                if x <= cx:
                    y0, m0 = raw(cx - reach, left)
                    return hermite(x, cx - reach, cx, y0, value, m0, slope)[0]
                y1, m1 = raw(cx + reach, right)
                return hermite(x, cx, cx + reach, value, y1, slope, m1)[0]
        return raw(x, runs[min(max(bisect_right(starts, x) - 1, 0), len(runs) - 1)])[0]

    return curve


def spline(xs: Sequence[float], ys: Sequence[float], flat: bool = False) -> Curve:
    """Cubic spline, straight on beyond its ends. Flat ends are what a smooth loft makes."""
    last = len(xs) - 1
    gaps = [b - a for a, b in zip(xs, xs[1:], strict=False)]
    rise = [(b - a) / h for a, b, h in zip(ys, ys[1:], gaps, strict=False)]
    # One row (below, middle, above, right side) for the curvature at each point.
    rows = [(0.0, 2 * gaps[0], gaps[0], 6 * rise[0]) if flat else (0.0, 1.0, 0.0, 0.0)]
    for i in range(1, last):
        turn = 6 * (rise[i] - rise[i - 1])
        rows.append((gaps[i - 1], 2 * (gaps[i - 1] + gaps[i]), gaps[i], turn))
    rows.append((gaps[-1], 2 * gaps[-1], 0.0, -6 * rise[-1]) if flat else (0.0, 1.0, 0.0, 0.0))
    share, value = [], []
    for i, (below, middle, above, right) in enumerate(rows):
        pivot = middle - (below * share[i - 1] if i else 0.0)
        share.append(above / pivot)
        value.append((right - (below * value[i - 1] if i else 0.0)) / pivot)
    bend = [0.0] * last + [value[last]]
    for i in range(last - 1, -1, -1):
        bend[i] = value[i] - share[i] * bend[i + 1]
    start = rise[0] - gaps[0] * (2 * bend[0] + bend[1]) / 6
    end = rise[-1] + gaps[-1] * (bend[-2] + 2 * bend[-1]) / 6

    def curve(x: float) -> float:
        if x <= xs[0]:
            return ys[0] + start * (x - xs[0])
        if x >= xs[-1]:
            return ys[-1] + end * (x - xs[-1])
        i = bisect_right(xs, x) - 1
        h, a, b = gaps[i], xs[i + 1] - x, x - xs[i]
        return (
            (bend[i] * a**3 + bend[i + 1] * b**3) / (6 * h)
            + (ys[i] / h - bend[i] * h / 6) * a
            + (ys[i + 1] / h - bend[i + 1] * h / 6) * b
        )

    return curve


def spread(start: float, end: float, spacing: float, least: int, most: int) -> list[float]:
    """Evenly spaced stations including both ends. Uneven ones make a smooth loft overshoot."""
    count = min(max(math.ceil(abs(end - start) / spacing) + 1, least), most)
    return [start + (end - start) * i / (count - 1) for i in range(count)]


def running_median(values: Sequence[float], reach: int) -> list[float]:
    """Removes short jumps, for example where a bracket covers the edge of a traced rail."""
    result = []
    for i in range(len(values)):
        side = min(reach, i, len(values) - 1 - i)
        window = sorted(values[i - side : i + side + 1])
        result.append(window[len(window) // 2])
    return result


def interpolate(xs: Sequence[float], ys: Sequence[float], x: float) -> float:
    """Straight lines between points in rising x, constant beyond the ends."""
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    i = bisect_right(xs, x) - 1
    t = (x - xs[i]) / (xs[i + 1] - xs[i])
    return ys[i] + t * (ys[i + 1] - ys[i])


def offset_inward(ring: Sequence[tuple[float, float]], distances: Sequence[float]):
    """Move each point of an anticlockwise ring inward, measured square to its two edges."""
    result, count = [], len(ring)
    for i, (p, d) in enumerate(zip(ring, distances, strict=True)):
        a, b = ring[i - 1], ring[(i + 1) % count]
        n0, n1 = _normal(a, p), _normal(p, b)
        nx, ny = n0[0] + n1[0], n0[1] + n1[1]
        size = math.hypot(nx, ny) or 1.0
        nx, ny = nx / size, ny / size
        reach = d / max(nx * n0[0] + ny * n0[1], 0.5)
        result.append((p[0] + nx * reach, p[1] + ny * reach))
    return result


def _normal(a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    size = math.hypot(dx, dy) or 1.0
    return -dy / size, dx / size


def corners(
    points: Sequence[tuple[float, float]], closed: bool, reach: float = 40.0, degrees: float = 25.0
) -> list[int]:
    """Points where a line turns sharply, seen over `reach` to both sides.

    A rounded corner spreads its turn over several points; only its sharpest one is returned.
    """
    ring = list(points)
    if closed and ring[0] == ring[-1]:
        ring.pop()
    count = len(ring)

    def away(i, step):
        """The place on the line at the distance `reach` from point i."""
        left, here = reach, ring[i]
        for _ in range(count):
            i += step
            if not closed and not 0 <= i < count:
                return here if left < reach else None
            there = ring[i % count]
            size = math.dist(here, there)
            if size >= left:
                share = left / size
                return tuple(a + (b - a) * share for a, b in zip(here, there, strict=True))
            left, here = left - size, there
        return None

    turns = []
    for i, at in enumerate(ring):
        before, after = away(i, -1), away(i, 1)
        if before is None or after is None:
            turns.append(0.0)
            continue
        a = math.atan2(at[1] - before[1], at[0] - before[0])
        b = math.atan2(after[1] - at[1], after[0] - at[0])
        turns.append(abs(math.degrees(math.remainder(b - a, math.tau))))
    found = []
    for i in sorted((i for i, t in enumerate(turns) if t >= degrees), key=lambda i: -turns[i]):
        if all(math.dist(ring[i], ring[j]) >= reach for j in found):
            found.append(i)
    return sorted(found)


def _end_slope(at: Sequence[float], v: Sequence[float]) -> float:
    """Slope at the first of three or four places, of the polynomial through all of them."""
    table, slope, factor = list(v), 0.0, 1.0
    for order in range(1, len(at)):
        table = [(table[i + 1] - table[i]) / (at[i + order] - at[i]) for i in range(len(table) - 1)]
        slope += factor * table[0]
        factor *= at[0] - at[order]
    return slope


def built_line(points: Sequence[tuple[float, float]], parts: int = 8) -> list[tuple[float, float]]:
    """Close-set points on the spline that the CAD kernel makes through these points.

    `ves.outline.chords` is the line of the drawing window. Through few points far apart the two
    differ by up to a few millimetres, so sizes of the finished body are predicted with this one.
    """
    count = len(points)
    if count < 3:
        return list(points)
    at = [0.0]
    for a, b in zip(points, points[1:], strict=False):
        at.append(at[-1] + math.dist(a, b))
    h = [b - a for a, b in zip(at, at[1:], strict=False)]
    near = min(count, 4)
    columns = []
    for axis in (0, 1):
        v = [p[axis] for p in points]
        first = _end_slope(at[:near], v[:near])
        last = _end_slope(at[: -near - 1 : -1], v[: -near - 1 : -1])
        # Equal second derivatives on both sides of each inner point, solved from front to back.
        slopes, share = [first], [0.0]
        for i in range(1, count - 1):
            right = 3 * (h[i] * (v[i] - v[i - 1]) / h[i - 1] + h[i - 1] * (v[i + 1] - v[i]) / h[i])
            whole = 2 * (h[i - 1] + h[i]) - h[i] * share[-1]
            share.append(h[i - 1] / whole)
            slopes.append((right - h[i] * slopes[-1]) / whole)
        slopes.append(last)
        for i in range(count - 2, 0, -1):
            slopes[i] -= share[i] * slopes[i + 1]
        column = [
            hermite(
                at[i] + h[i] * part / parts, at[i], at[i + 1], v[i], v[i + 1], *slopes[i : i + 2]
            )[0]
            for i in range(count - 1)
            for part in range(parts)
        ]
        columns.append([*column, v[-1]])
    return list(zip(*columns, strict=True))


def _solved(
    rows: list[list[float]], values: list[tuple[float, float]]
) -> list[tuple[float, float]]:
    """Solves a symmetric band matrix. `rows` holds the diagonal and what follows it in each row."""
    rows, found = [list(r) for r in rows], [list(v) for v in values]
    count, band = len(rows), len(rows[0])
    for i in range(count):
        for k in range(1, min(band, count - i)):
            share = rows[i][k] / rows[i][0]
            for m in range(k, band):
                rows[i + k][m - k] -= share * rows[i][m]
            for axis in (0, 1):
                found[i + k][axis] -= share * found[i][axis]
    for i in reversed(range(count)):
        for axis in (0, 1):
            known = sum(rows[i][k] * found[i + k][axis] for k in range(1, min(band, count - i)))
            found[i][axis] = (found[i][axis] - known) / rows[i][0]
    return [tuple(v) for v in found]


FAIR_MM = 25.0  # Between the places at which a line is made fair.
FAIR = 1e3  # Takes away waves shorter than about 400 mm.


def fair(points: Sequence[tuple[float, float]], limit: float) -> list[tuple[float, float]]:
    """An open line without small waves: its bend changes as evenly as it can within `limit` mm.

    Both ends stay, and there are as many points as before. A place that would move further, in a
    tight bend, is held closer to the line, and the rest still becomes smooth.
    """
    along = [0.0]
    for a, b in zip(points, points[1:], strict=False):
        along.append(along[-1] + math.dist(a, b))
    size = along[-1]
    count = max(round(size / FAIR_MM), len(points) - 1) + 1
    if len(points) < 4 or count < 5:
        return list(points)
    at = [size * i / (count - 1) for i in range(count)]
    line = [tuple(interpolate(along, [p[axis] for p in points], t) for axis in (0, 1)) for t in at]
    hold = [1e9 if i in (0, count - 1) else 1.0 for i in range(count)]
    moves = [(0.0, 0.0)] * count
    for _ in range(40):
        rows = [[w, 0.0, 0.0, 0.0] for w in hold]
        for i in range(count - 3):
            for j, a in enumerate((-1, 3, -3, 1)):
                for k, b in enumerate((-1, 3, -3, 1)[j:]):
                    rows[i + j][k] += FAIR * a * b
        smooth = _solved(rows, [(w * p[0], w * p[1]) for w, p in zip(hold, line, strict=True)])
        moves = [(q[0] - p[0], q[1] - p[1]) for p, q in zip(line, smooth, strict=True)]
        far = [math.hypot(*m) for m in moves]
        if max(far) <= limit:
            break
        hold = [
            w * 1.5 * (off / limit) ** 2 if off > limit else w
            for w, off in zip(hold, far, strict=True)
        ]
    else:
        return list(points)
    moves[0] = moves[-1] = (0.0, 0.0)
    dx, dy = zip(*moves, strict=True)
    return [
        (p[0] + interpolate(at, dx, t), p[1] + interpolate(at, dy, t))
        for p, t in zip(points, along, strict=True)
    ]
