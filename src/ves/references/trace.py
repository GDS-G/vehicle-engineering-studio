"""Follows a drawn line between marked points and refines it to less than a pixel."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy import ndimage
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

from ves.references.sheet import DrawnView, Mark

BAND_PX = 14  # The line may bend this far from the straight way between two marks.
SOFTEN_PX = 1.2
FAINTEST = 0.25  # Share of the line's own strength below which nothing counts as drawn.
LONGEST_GAP_PX = 25  # A longer stretch without a stroke means that the trace has left the line.
NOISE = 8.0  # A line is at least this many times as strong as the middle of the page.
MARK_ERROR_PX = 1.0  # How exactly a person can place the marks of the known length.


@dataclass(frozen=True)
class Traced:
    name: str
    kind: str
    pixels: np.ndarray  # (n, 2), column and row; the centre of the first pixel is 0.5.
    mm: np.ndarray  # (n, 2), right of and below the vehicle origin.
    accuracy_mm: float
    faint: float  # Share of the line where hardly anything is drawn.
    confirmed: bool


def strength(grey: np.ndarray, drawn: str) -> np.ndarray:
    """High along dark strokes, or along the edges of filled areas."""
    dark = 1 - grey.astype(float) / 255
    if drawn == "edge":
        return ndimage.gaussian_gradient_magnitude(dark, SOFTEN_PX)
    rows, columns, mixed = (
        ndimage.gaussian_filter(dark, SOFTEN_PX, order=order) for order in ((2, 0), (0, 2), (1, 1))
    )
    bend = (rows + columns) / 2 - np.sqrt(((rows - columns) / 2) ** 2 + mixed**2)
    return np.maximum(-bend, 0)


def _path(power: np.ndarray, a, b) -> np.ndarray:
    """Strongest way from a to b inside a band around the straight way."""
    low = np.floor(np.minimum(a, b)).astype(int) - BAND_PX
    high = np.ceil(np.maximum(a, b)).astype(int) + BAND_PX + 1
    low, high = np.maximum(low, 0), np.minimum(high, power.shape[::-1])
    part = power[low[1] : high[1], low[0] : high[0]]
    height, width = part.shape
    row, column = np.mgrid[:height, :width]
    centre = np.stack([column + low[0] + 0.5, row + low[1] + 0.5], -1)
    way = np.asarray(b, float) - a
    share = np.clip(((centre - a) @ way) / (way @ way), 0, 1)
    inside = np.linalg.norm(centre - a - share[..., None] * way, axis=-1) <= BAND_PX
    top = np.percentile(part[inside], 98) or 1.0
    cost = np.where(inside, 1 / (0.03 + np.minimum(part / top, 1)), np.inf)
    index = np.arange(height * width).reshape(height, width)
    start, end, weight = [], [], []
    for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
        one = (slice(0, height - dy), slice(max(0, -dx), width - max(0, dx)))
        two = (slice(dy, height), slice(max(0, dx), width - max(0, -dx)))
        value = (cost[one] + cost[two]) / 2 * math.hypot(dx, dy)
        good = np.isfinite(value)
        start.append(index[one][good])
        end.append(index[two][good])
        weight.append(value[good])
    graph = csr_matrix(
        (np.concatenate(weight), (np.concatenate(start), np.concatenate(end))),
        shape=(index.size, index.size),
    )

    def nearest(point) -> int:
        away = np.where(inside, np.linalg.norm(centre - point, axis=-1), np.inf)
        return int(away.argmin())

    first, last = nearest(np.asarray(a, float)), nearest(np.asarray(b, float))
    _, before = dijkstra(graph, directed=False, indices=first, return_predecessors=True)
    way_back = [last]
    while way_back[-1] != first:
        way_back.append(int(before[way_back[-1]]))
        if way_back[-1] < 0:
            raise ValueError("No way between two marks; are they inside the image?")
    return centre.reshape(-1, 2)[way_back[::-1]]


def _smooth(points: np.ndarray, closed: bool, sigma: float) -> np.ndarray:
    mode = "wrap" if closed else "nearest"
    if not closed:  # Mirror the ends through the end points, so that they do not shrink.
        n = min(len(points) - 1, int(4 * sigma) + 1)
        head = 2 * points[0] - points[n:0:-1]
        tail = 2 * points[-1] - points[-2 : -n - 2 : -1]
        longer = ndimage.gaussian_filter1d(np.concatenate([head, points, tail]), sigma, axis=0)
        return longer[n : n + len(points)]
    return ndimage.gaussian_filter1d(points, sigma, axis=0, mode=mode)


def normals(points: np.ndarray) -> np.ndarray:
    along = np.gradient(points, axis=0)
    along /= np.linalg.norm(along, axis=1, keepdims=True) + 1e-12
    return np.stack([-along[:, 1], along[:, 0]], -1)


def _sample(image: np.ndarray, points: np.ndarray) -> np.ndarray:
    where = [points[..., 1] - 0.5, points[..., 0] - 0.5]
    return ndimage.map_coordinates(image, where, order=1, mode="nearest")


def follow(grey: np.ndarray, mark: Mark) -> tuple[np.ndarray, float, float, float]:
    """Refined pixels, their scatter, half the stroke's width, and the share that is faint."""
    size = np.array(grey.shape[::-1])
    marks = [np.asarray(p, float) for p in mark.points]
    if any((p < 0).any() or (p > size).any() for p in marks):
        raise ValueError(f"{mark.name}: a mark lies outside the image")
    power = strength(grey, mark.drawn)
    stops = [*marks, marks[0]] if mark.closed else marks
    parts = [_path(power, a, b) for a, b in zip(stops, stops[1:], strict=False)]
    path = np.concatenate([parts[0], *(p[1:] for p in parts[1:])])
    if mark.closed:
        path = path[:-1]
    guide = _smooth(path, mark.closed, 2.0)
    across = normals(guide)
    steps = np.arange(-3, 3.01, 0.25)
    values = _sample(power, guide[:, None] + steps[None, :, None] * across[:, None])
    best = np.clip(values.argmax(1), 1, len(steps) - 2)
    row = np.arange(len(best))
    before, here, after = (values[row, best + i] for i in (-1, 0, 1))
    bend = before - 2 * here + after
    shift = np.where(bend < 0, (before - after) / (2 * np.where(bend < 0, bend, -1)), 0)
    offset = steps[best] + np.clip(shift, -1, 1) * 0.25
    typical = np.percentile(here, 75)
    clear = here >= FAINTEST * typical
    # Paper noise also has a strongest way through it, so a line must stand out from the page.
    if typical < 0.01 + NOISE * np.median(power):
        raise ValueError(f"{mark.name}: nothing is drawn along the marks")
    runs, count = ndimage.label(~clear)
    if count and (lengths := np.bincount(runs)[1:]).max() > LONGEST_GAP_PX:
        x, y = path[np.flatnonzero(runs == lengths.argmax() + 1).mean().astype(int)]
        raise ValueError(
            f"{mark.name}: no stroke for {lengths.max()} pixels near column {x:.0f}, row {y:.0f}; "
            "place more marks along the line there"
        )
    # Where the line is faint, carry on between the clear places.
    offset = np.interp(row, row[clear], offset[clear])
    refined = guide + offset[:, None] * across
    even = _smooth(refined, mark.closed, 1.5)
    scatter = float(np.percentile(np.linalg.norm(refined - even, axis=1), 95))
    half_width = 0.0
    if mark.drawn == "line":
        dark = 1 - grey.astype(float) / 255
        reach = np.arange(-12, 12.01, 0.25)
        profile = _sample(dark, even[:, None] + reach[None, :, None] * across[:, None])
        middle = len(reach) // 2
        strong = profile >= 0.5 * profile[:, middle : middle + 1]
        ends = [
            np.where(side.all(1), side.shape[1], (~side).argmax(1))
            for side in (strong[:, middle:], strong[:, middle::-1])
        ]
        half_width = float(np.median(ends[0] + ends[1]) * 0.25 / 2)
        # The strongest place wanders inside a wide stroke, so move to the middle of the stroke.
        middle_px = np.clip((ends[0] - ends[1]) * 0.25 / 2, -half_width, half_width)
        middle_px = ndimage.median_filter(middle_px, 9, mode="wrap" if mark.closed else "nearest")
        even = _smooth(even + middle_px[:, None] * across, mark.closed, 1.5)
    return even, scatter, half_width, float(1 - clear.mean())


def trace(grey: np.ndarray, view: DrawnView, mark: Mark) -> Traced:
    pixels, scatter, half_width, faint = follow(grey, mark)
    mm = np.array([view.to_mm(p) for p in pixels])
    farthest = float(np.linalg.norm(mm, axis=1).max())
    scale_error = math.sqrt(2) * MARK_ERROR_PX / view.scale.pixels * farthest
    position = max(view.mm_per_pixel) * math.hypot(MARK_ERROR_PX, half_width, scatter)
    return Traced(
        name=mark.name,
        kind=mark.kind,
        pixels=pixels,
        mm=mm,
        accuracy_mm=round(math.hypot(position, scale_error), 2),
        faint=round(faint, 3),
        confirmed=mark.confirmed_by is not None,
    )
