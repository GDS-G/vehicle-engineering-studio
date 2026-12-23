"""Curves along the vehicle, in plain Python so that recipes need no CAD kernel."""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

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


def _hermite(x, x0, x1, y0, y1, m0, m1) -> tuple[float, float]:
    """Value and slope."""
    h = x1 - x0
    t = (x - x0) / h
    value = (
        (1 + 2 * t) * (1 - t) ** 2 * y0
        + t * (1 - t) ** 2 * h * m0
        + t * t * (3 - 2 * t) * y1
        + t * t * (t - 1) * h * m1
    )
    slope = 6 * t * (t - 1) * (y0 - y1) / h + (1 - t) * (1 - 3 * t) * m0 + t * (3 * t - 2) * m1
    return value, slope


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
        return _hermite(x, rx[i], rx[i + 1], ry[i], ry[i + 1], rm[i], rm[i + 1])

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
                    return _hermite(x, cx - reach, cx, y0, value, m0, slope)[0]
                y1, m1 = raw(cx + reach, right)
                return _hermite(x, cx, cx + reach, value, y1, slope, m1)[0]
        return raw(x, runs[min(max(bisect_right(starts, x) - 1, 0), len(runs) - 1)])[0]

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


def chords(points: Sequence[tuple[float, float]], parts: int = 8) -> list[tuple[float, float]]:
    """Close-set points on a smooth plane curve through the given points."""
    if len(points) < 3:
        return list(points)
    at = [0.0]
    for a, b in zip(points, points[1:], strict=False):
        at.append(at[-1] + math.dist(a, b))
    columns = []
    for i in range(2):
        v = [p[i] for p in points]
        rise = [(v[k + 1] - v[k]) / (at[k + 1] - at[k]) for k in range(len(v) - 1)]
        slopes = [0.0] * len(v)
        for k in range(1, len(v) - 1):
            h0, h1 = at[k] - at[k - 1], at[k + 1] - at[k]
            slopes[k] = (rise[k - 1] * h1 + rise[k] * h0) / (h0 + h1)
        slopes[0], slopes[-1] = 2 * rise[0] - slopes[1], 2 * rise[-1] - slopes[-2]
        column = []
        for k in range(len(v) - 1):
            for part in range(parts):
                x = at[k] + (at[k + 1] - at[k]) * part / parts
                column.append(
                    _hermite(x, at[k], at[k + 1], v[k], v[k + 1], slopes[k], slopes[k + 1])[0]
                )
        columns.append([*column, v[-1]])
    return list(zip(*columns, strict=True))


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
