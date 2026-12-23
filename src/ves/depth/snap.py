"""Move a roughly marked line onto the edge that it means, in drawings and in soft paintings."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import numpy as np
from scipy import ndimage, spatial

from .contours import whole
from .regions import noise_level
from .views import View

WIDTH = 1.5  # Pixels; blur of the edge filter. A bright strip up to about 5 pixels is one edge.
LEAST_SUPPORT = 0.5  # Share of a line that must lie on an edge.
CLOSER = 0.6  # The same for a place that lies closer to the mark than the best one.
NEARLY = 0.85  # Another place with this share of the best score leaves the mark open.
APART = 4.0  # Pixels; nearer places are the same edge.
PARALLEL = 0.5  # Share of an outline that must have another edge beside it to report that edge.
STEEPEST = 0.05  # Rise over run that a level line may have in a picture.


@dataclass(frozen=True)
class Place:
    """One possible place of a marked line."""

    points: np.ndarray  # (column, row).
    support: float  # Share of the line that lies on an edge.
    score: float
    error: float = 0.0  # Pixels across the line, one standard deviation.
    near: float = 1.0  # 1 at the mark itself, falling with the distance from it.
    beside_paper: bool = False  # An outer edge, or something seen through an opening.


@dataclass(frozen=True)
class Snap:
    status: str  # snapped, ambiguous or faint.
    best: Place | None
    # Snapped: other edges within reach, which a rough mark cannot tell apart from the best one.
    # Otherwise the edges between which the choice is open, or the best place of a faint mark.
    others: list[Place] = field(default_factory=list)
    apart: list[float] = field(default_factory=list)  # Pixels from the best place to each other.


class Edges:
    """Edge strength of a picture at any place and across any direction."""

    def __init__(self, picture: np.ndarray):
        self.shape = picture.shape
        # A strip and a step both peak in the middle: the slope sees the step, the bend the strip.
        orders = {"r": (1, 0), "c": (0, 1), "rr": (2, 0), "rc": (1, 1), "cc": (0, 2)}
        self.parts = {
            k: ndimage.gaussian_filter(picture, WIDTH, order=o) * WIDTH ** sum(o)
            for k, o in orders.items()
        }
        noise = noise_level(picture)
        self.usual = max(0.012, 3 * noise / WIDTH)
        self.picture, self.paper = picture, float(np.percentile(picture, 99))
        self.unlike = max(0.02, 4 * noise)  # Darker than paper by this much is not paper.

    def at(self, points: np.ndarray, across: np.ndarray) -> np.ndarray:
        """Whether there is an edge, 0 to 1. A faint edge counts nearly as much as a strong one."""
        strength = self.strength(points, across)
        return strength**2 / (strength**2 + self.usual**2)

    def strength(self, points: np.ndarray, across: np.ndarray) -> np.ndarray:
        """For points (..., column and row) with unit directions of the same shape."""
        where = [points[..., 1], points[..., 0]]
        p = {
            k: ndimage.map_coordinates(v, where, order=1, mode="nearest")
            for k, v in self.parts.items()
        }
        c, r = across[..., 0], across[..., 1]
        slope = p["r"] * r + p["c"] * c
        bend = p["rr"] * r * r + 2 * p["rc"] * r * c + p["cc"] * c * c
        return np.hypot(slope, bend)

    def profile(self, points: np.ndarray, across: np.ndarray, offsets: np.ndarray) -> np.ndarray:
        """Usual brightness beside a line, for each offset across it."""
        grid = points[None] + offsets[:, None, None] * across
        where = [grid[..., 1], grid[..., 0]]
        return np.median(ndimage.map_coordinates(self.picture, where, order=1), axis=1)

    def paper_edge(self, points: np.ndarray, across: np.ndarray, most: float) -> float | None:
        """Offset to the boundary of the paper, if there is paper on exactly one side."""
        offsets = np.arange(-most - 6, most + 6.1, 0.25)
        values = self.profile(points, across, offsets)
        paper = values > self.paper - self.unlike
        ends = paper[:16].all(), paper[-16:].all()  # Four pixels.
        if ends[0] == ends[1]:
            return None
        if ends[1]:
            offsets, values, paper = offsets[::-1], values[::-1], paper[::-1]
        first = int(np.argmin(paper))
        inside = values[min(first + 8, len(values) - 1)]  # Two pixels further in.
        half = (self.paper + inside) / 2
        k = max(int(np.argmax(values < half)), 1) if inside < self.paper else first
        return float(offsets[k]) if abs(offsets[k]) <= most else None

    def strip_width(self, points: np.ndarray, across: np.ndarray) -> float:
        """Width in pixels of a strip along a line that is brighter or darker than both sides."""
        offsets = np.arange(-8, 8.25, 0.25)
        values = self.profile(points, across, offsets)
        middle = len(offsets) // 2
        sides = values[: middle - 12].mean(), values[middle + 13 :].mean()
        here = values[middle - 2 : middle + 3].mean()
        if (here - sides[0]) * (here - sides[1]) <= 0:
            return 0.0  # A step.
        side = min(sides, key=lambda v: abs(here - v))
        if abs(here - side) < self.unlike:
            return 0.0
        beyond = abs(values - side) < abs(here - side) / 2
        left = np.flatnonzero(beyond[:middle])
        right = np.flatnonzero(beyond[middle:])
        start = offsets[left[-1]] if len(left) else -8.0
        return float((offsets[middle + right[0]] if len(right) else 8.0) - start)


def soft_extent(view: View, faces, dark) -> tuple | None:
    """Range of the whole part across and upward, at the middle of its outer edge.

    In a painting the bright rim of the part runs into the paper, so the faces end inside it.
    """
    solid = whole(view, faces)
    if not solid.any():
        return None
    edges, box = Edges(view.picture), ndimage.find_objects(solid.astype(int))[0]
    ends = []
    for axis, place in ((1, view.across), (0, view.upward)):
        both = []
        for end in (-1, 1):
            last = box[axis].start if end < 0 else box[axis].stop - 1
            near = solid.take(last - end * np.arange(3), axis=axis).any(axis=axis)
            along = np.flatnonzero(near).astype(float)
            steps = last + end * np.arange(-3, 8.25, 0.25)
            grid = np.zeros((len(steps), len(along), 2))
            grid[..., 1 - axis], grid[..., axis] = steps[:, None], along
            across = np.zeros(2)
            across[1 - axis] = 1
            strength = edges.strength(grid, np.broadcast_to(across, grid.shape)).mean(axis=1)
            k = int(strength.argmax())
            direction = across * end
            beyond = edges.paper_edge(grid[k], direction, 5.0)
            both.append(float(place(steps[k] + end * (beyond or 0.0))))
        ends.append((min(both), max(both)))
    return ends[0], ends[1]


def resample(points: np.ndarray, closed: bool, step: float = 1.5) -> np.ndarray:
    ring = np.vstack([points, points[:1]]) if closed else points
    run = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(ring, axis=0).T))])
    count = max(int(run[-1] / step), 8)
    t = np.linspace(0, run[-1], count, endpoint=not closed)
    return np.column_stack([np.interp(t, run, ring[:, i]) for i in (0, 1)])


def choose(places: list[Place], distance) -> Snap:
    """The best place, unless it is faint or another one is nearly as good."""
    ranked = sorted(places, key=lambda p: -p.score)
    kept: list[Place] = []
    for place in ranked:
        if all(distance(place, other) > APART for other in kept):
            kept.append(place)
    kept = [p for p in kept if p.support >= LEAST_SUPPORT]
    if not kept:
        return Snap("faint", None, ranked[:1])
    # A strong edge does not win over a weaker one that lies closer to the mark.
    rivals = [
        p
        for p in kept[1:]
        if p.score >= (NEARLY if p.near < kept[0].near + 0.02 else CLOSER) * kept[0].score
    ]
    if rivals:
        return Snap("ambiguous", None, [kept[0], *rivals])
    return Snap("snapped", kept[0], kept[1:], [distance(p, kept[0]) for p in kept[1:]])


def snap_level(edges: Edges, points: np.ndarray, reach: float) -> Snap:
    """A line of one height in a side or end picture. Only its height and its tilt change."""
    left, right = points[:, 0].min(), points[:, 0].max()
    trim = 0.1 * (right - left)
    columns = np.arange(left + trim, right - trim + 1)
    row = float(np.interp(columns, *points[np.argsort(points[:, 0])].T).mean())
    offsets = np.arange(-reach, reach + 0.25, 0.5)
    middle = columns.mean()
    across = np.array([0.0, 1.0])
    rows = row + offsets[:, None] + np.zeros(len(columns))
    grid = np.stack([np.broadcast_to(columns, rows.shape), rows], -1)
    strength = edges.at(grid, np.broadcast_to(across, grid.shape))
    tilts = np.linspace(-STEEPEST, STEEPEST, 21)
    support = np.array(
        [
            ndimage.map_coordinates(
                strength,
                [
                    np.arange(len(offsets))[:, None] + 2 * t * (columns - middle),
                    np.broadcast_to(np.arange(len(columns)), rows.shape),
                ],
                order=1,
                cval=0.0,
            ).mean(axis=1)
            for t in tilts
        ]
    )
    at = support.argmax(axis=0)
    best = support.max(axis=0)
    peaks = np.flatnonzero(best == ndimage.maximum_filter1d(best, 5))
    places = []
    for k in peaks:
        tilt, shift = tilts[at[k]], offsets[k]
        if 0 < k < len(best) - 1:
            a, b, c = support[at[k], k - 1 : k + 2]
            if a - 2 * b + c < 0:
                shift += 0.25 * (a - c) / (a - 2 * b + c)
        line = np.column_stack([columns, row + shift + tilt * (columns - middle)])
        paper = edges.paper_edge(line, across, 5.0)
        if paper is None:
            error = float(np.hypot(spread(edges, line), edges.strip_width(line, across) / 2))
        else:
            line = line + paper * across
            error = spread(edges, line)
        near = float(np.exp(-0.5 * (shift / (1.2 * reach)) ** 2))
        share = float(best[k])
        places.append(Place(line, share, share * near, error, near, paper is not None))
    return choose(places, lambda p, q: abs(p.points[:, 1].mean() - q.points[:, 1].mean()))


def spread(edges: Edges, line: np.ndarray) -> float:
    """How far short pieces of a level line lie from it, as an error of its mean."""
    offsets = np.arange(-3, 3.25, 0.5)
    pieces = []
    for piece in np.array_split(line, max(len(line) // 12, 2)):
        grid = np.stack(
            [
                np.broadcast_to(piece[:, 0], (len(offsets), len(piece))),
                piece[:, 1] + offsets[:, None],
            ],
            -1,
        )
        total = edges.at(grid, np.broadcast_to([0.0, 1.0], grid.shape)).mean(axis=1)
        pieces.append(offsets[int(np.argmax(total))])
    return float(np.hypot(0.4, np.std(pieces) / np.sqrt(len(pieces))))


def normals(ring: np.ndarray) -> np.ndarray:
    along = np.roll(ring, -2, axis=0) - np.roll(ring, 2, axis=0)
    along = along / np.maximum(np.hypot(*along.T), 1e-9)[:, None]
    return np.column_stack([along[:, 1], -along[:, 0]])


def snap_outline(edges: Edges, points: np.ndarray, reach: float) -> Snap:
    """A closed outline: first moved and stretched as a whole, then fitted piece by piece."""
    ring = resample(points, True)
    if len(ring) > 160:
        ring = ring[:: len(ring) // 120]
    across, middle = normals(ring), (ring.min(axis=0) + ring.max(axis=0)) / 2
    half = np.maximum((ring.max(axis=0) - ring.min(axis=0)) / 2, 4)

    def moved(p):  # Shift and growth of half the size, in pixels along both axes.
        p = np.asarray(p, float)
        grow = 1 + p[..., 2:] / half
        return middle + p[..., None, :2] + (ring - middle) * grow[..., None, :]

    def support(p):
        where = moved(p)
        return edges.at(where, np.broadcast_to(across, where.shape)).mean(axis=-1)

    def prior(p):
        p = np.asarray(p, float)
        return np.exp(-0.5 * np.sum((p / (1.2 * reach)) ** 2, axis=-1))

    shifts = np.arange(-reach, reach + 1, 2.0)
    grows = np.arange(-min(reach, 0.4 * half.min()), min(reach, 0.4 * half.min()) + 0.1, 3.0)
    dx, gx = np.meshgrid(shifts, grows, indexing="ij")
    # The two axes are nearly independent, so they are searched in turns.
    starts = {}
    for first in (0, 1):
        for gy0 in (0.0,):
            p = np.zeros((dx.size, 4))
            p[:, first], p[:, first + 2] = dx.ravel(), gx.ravel()
            p[:, 3 - first] += gy0
            value = support(p) * prior(p)
            for i in np.argsort(-value)[:12]:
                q = np.repeat(p[i][None], dx.size, axis=0)
                other = 1 - first
                q[:, other], q[:, other + 2] = dx.ravel(), gx.ravel()
                v = support(q) * prior(q)
                for j in np.argsort(-v)[:4]:
                    starts[tuple(q[j])] = v[j]
    places: list[Place] = []

    def distance(a, b):  # A few stray points do not make another outline.
        near, _ = spatial.cKDTree(resample(b.points, True, 0.5)).query(a.points)
        return float(np.percentile(near, 80))

    for start in sorted(starts, key=lambda k: -starts[k])[:40]:
        near = float(prior(start))
        place = Place(moved(start), 0.0, near, near=near)
        for most in (6.0, 3.0):  # Once more, with directions that fit the edge.
            place = follow(edges, place, most)
        place = replace(place, score=place.score * place.support)
        if all(distance(place, other) > 1 for other in places):
            places.append(place)
    snap = choose(places, distance)
    if snap.best:
        for place, apart in parallel(edges, snap.best, reach):
            if all(distance(place, other) > APART for other in snap.others):
                snap.others.append(place)
                snap.apart.append(apart)
    return snap


def parallel(edges: Edges, place: Place, reach: float) -> list[tuple[Place, float]]:
    """Edges that run beside most of an outline, inside or outside it, and how far away."""
    across = normals(place.points)
    offsets = np.arange(-reach, reach + 0.25, 0.5)
    grid = place.points[None] + offsets[:, None, None] * across[None]
    strength = edges.at(grid, np.broadcast_to(across, grid.shape))
    strength = ndimage.maximum_filter1d(strength, 5, axis=0)  # The line is not exactly parallel.
    support = strength.mean(axis=1)
    peaks = support == ndimage.maximum_filter1d(support, 2 * int(2 * APART) + 1)
    found = []
    for k in np.flatnonzero(peaks & (support >= PARALLEL) & (abs(offsets) > APART)):
        if not found or offsets[k] - found[-1][1] > APART:  # A flat peak counts once.
            line = replace(place, points=grid[k], support=float(support[k]))
            found.append((line, float(offsets[k])))
    return [(line, abs(offset)) for line, offset in found]


def follow(edges: Edges, place: Place, most: float = 6.0) -> Place:
    """Let each piece of an outline move across itself to the edge, without jumps."""
    ring = place.points
    across = normals(ring)
    offsets = np.arange(-most, most + 0.25, 0.5)
    grid = ring[None] + offsets[:, None, None] * across[None]
    wide = np.broadcast_to(across, grid.shape)
    sure = edges.at(grid, wide)
    strength = edges.strength(grid, wide)
    strength = strength / np.maximum(strength.max(axis=0), edges.usual)  # Its peak, not its size.
    jump = 0.3 * (offsets[:, None] - offsets[None]) ** 2
    cost = -np.concatenate([strength, strength], axis=1)  # Twice round, so that the ends meet.
    total, back = cost[:, 0], []
    for column in cost.T[1:]:
        ways = total[None] + jump
        back.append(ways.argmin(axis=1))
        total = ways.min(axis=1) + column
    path = [int(total.argmin())]
    for step in reversed(back):
        path.append(int(step[path[-1]]))
    count = len(ring)
    chosen = np.roll(np.array(path[::-1])[count // 2 : count // 2 + count], count // 2)
    moved = ring + offsets[chosen][:, None] * across
    share = float(sure[chosen, np.arange(count)].mean())
    return replace(place, points=moved, support=share)
