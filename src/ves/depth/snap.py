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
TRACES = 0.04  # Below white; twice this share of the contrast beside a dark part.
WHITISH = 0.12  # Nearly the brightness of the paper.
SMOOTH = 0.6  # Share of an open line that must lie on one smooth course to look for swerves.
SWERVE = 1.5  # Pixels off that course.
BEND = 0.005  # What each pixel of bend of the course costs, against an edge strength of 1.
REPORTED = 2.5  # Pixels; a smaller swerve that was laid back is within the stated error.
REPORTED_MM = 9.0  # The same for coarse pictures: 10 mm, less what the fit to the sizes may add.
GRAINY = 0.0045  # Spread of the paper, of 1, from which a part may be measured wrongly.
BESIDE = 12  # Pixels of the frame of a picture in which the paper is judged.
BORDER = 3.0  # Pixels; a part that comes nearer to the edge of its picture may be cut off.
STEEPEST = 0.05  # Rise over run that a level line may have in a picture.


@dataclass(frozen=True)
class Swerve:
    """A short stretch where an open line left its smooth course, beside a hole for example."""

    ends: np.ndarray  # Two points, (column, row).
    away: float  # Pixels.
    straightened: bool  # Laid back on the smooth course, because there is an edge there too.
    farthest: np.ndarray | None = None  # The point (column, row) where `away` was measured.


@dataclass(frozen=True)
class Place:
    """One possible place of a marked line."""

    points: np.ndarray  # (column, row).
    support: float  # Share of the line that lies on an edge.
    score: float
    error: float = 0.0  # Pixels across the line, one standard deviation.
    near: float = 1.0  # 1 at the mark itself, falling with the distance from it.
    strength: float = 0.0  # Usual strength of the edge itself.
    ghost: bool = False  # Nearly white on both sides.
    beside_paper: bool = False  # An outer edge, or something seen through an opening.
    swerves: tuple[Swerve, ...] = ()
    hidden: tuple[np.ndarray, ...] = ()  # Both ends of each stretch without an edge under it.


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

    def __init__(self, picture: np.ndarray, mm_per_pixel: float | None = None):
        self.shape = picture.shape
        self.reported = min(REPORTED, REPORTED_MM / mm_per_pixel) if mm_per_pixel else REPORTED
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
        # The traces of a JPEG file beside a strong edge are not quite white, but nearly.
        traces = max(self.unlike, TRACES, TRACES * 2 * (self.paper - values.min()))
        solid = values < self.paper - traces
        if not solid.any():
            return None
        first = int(np.argmax(solid))
        inside = values[min(first + 8, len(values) - 1)]  # Two pixels further in.
        k = first + int(np.argmax(values[first:] <= max((self.paper + inside) / 2, values.min())))
        if abs(offsets[k]) > most:
            return None
        before, after = (
            np.median(self.strength(points + move * across, np.broadcast_to(across, points.shape)))
            for move in (0.0, offsets[k])
        )
        return float(offsets[k]) if after >= before / 4 else 0.0  # Never onto a far weaker edge.

    def strip(self, points: np.ndarray, across: np.ndarray) -> tuple[float, float]:
        """Offset of the edge, if a strip brighter or darker than both sides lies there, and width.

        Between two sides that are alike, as on a rounded bend, the edge is the middle of the strip.
        A rim beside a far darker side ends at the drop, not at its middle. The width says how
        unsure this is. Shading that grows toward a step, and the seam of a sharpened picture, stand
        out little against the step itself; they are no strips. In between, the places are mixed.
        """
        offsets = np.arange(-8, 8.25, 0.25)
        values = self.profile(points, across, offsets)
        middle, best = len(offsets) // 2, (self.unlike, 0.0, 0.0)
        for sign in (1, -1):
            line = sign * values
            k = middle - 8 + int(np.argmax(line[middle - 8 : middle + 9]))  # Within two pixels.
            sides = line[k - 20 : k - 11].mean(), line[k + 12 : k + 21].mean()
            higher, step = line[k] - max(sides), abs(sides[0] - sides[1])
            share = higher / max(higher + step, 1e-9)
            clear = np.clip((share - 0.15) / 0.1, 0, 1)
            alike = np.clip(max((share - 0.6) / 0.15, (0.25 - step) / 0.1), 0, 1)
            if higher <= best[0] or not clear:
                continue

            def ends(level, line=line, k=k):
                low = line < level
                left, right = np.flatnonzero(low[:k]), np.flatnonzero(low[k:])
                return (
                    float(offsets[left[-1]]) if len(left) else -8.0,
                    float(offsets[k + right[0]]) if len(right) else 8.0,
                )

            strip = ends(max(sides) + higher / 2)
            drop = ends((line[k] + min(sides)) / 2)[int(np.argmin(sides))]
            place = alike * sum(strip) / 2 + (1 - alike) * drop
            best = (higher, float(clear * place), float(clear * (strip[1] - strip[0])))
        return best[1], best[2]

    def ghost(self, points: np.ndarray, across: np.ndarray) -> bool:
        """Whether a line has nearly white on both sides, like a soft shadow on the paper."""
        values = self.profile(points, across, np.arange(-4, 4.5, 0.5))
        return bool(values.min() > self.paper - WHITISH)


def soft_extent(view: View, faces, dark) -> tuple | None:
    """Range of the whole part across and upward, out to its outermost places.

    In a painting the bright rim of the part runs into the paper, so the faces end inside it. An end
    may be curved or pointed, so its boundary is looked for in short pieces, not as one line.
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
            outer = outermost(edges, solid, axis, end, last)
            if outer is None:  # Too much grain for short pieces: a typical place of the end.
                beyond = edges.paper_edge(grid[k], direction, 5.0)
                outer = steps[k] + end * (beyond or 0.0)
            both.append(float(place(outer)))
        ends.append((min(both), max(both)))
    return ends[0], ends[1]


def warnings(view: View, size: tuple | None) -> list[str]:
    """What makes the size of the part in this picture unsure."""
    found = []
    if grain(view.picture) > GRAINY:
        found.append("grain")
    if size:
        height, width = view.picture.shape
        ends = (view.across(np.array([0, width - 1])), view.upward(np.array([0, height - 1])))
        near = BORDER * view.mm_per_pixel
        if any(
            min(own) < min(end) + near or max(own) > max(end) - near
            for own, end in zip(size, ends, strict=True)
        ):
            found.append("border")
    return found


def grain(picture: np.ndarray) -> float:
    """How far the paper around the part spreads downward, as one standard deviation.

    Spots wider than a pixel count, because averaging along an edge does not remove them.
    """
    soft = ndimage.uniform_filter(picture, 3)
    frame = np.ones(soft.shape, bool)
    frame[BESIDE:-BESIDE, BESIDE:-BESIDE] = False
    paper = float(np.median(soft[frame]))  # The part hardly reaches the outer frame.
    part = ndimage.binary_opening(soft < paper - WHITISH / 2, np.ones((5, 5)))
    beside = soft[frame & ~ndimage.binary_dilation(part, iterations=3)]
    below = np.minimum(beside - np.median(beside), 0) if len(beside) else np.zeros(1)
    # Lettering and dimension lines are no grain, so the darkest twentieth does not count.
    below = below[below >= np.percentile(below, 5)]
    return float(np.sqrt(2 * np.mean(below**2)))


def outermost(edges: Edges, solid: np.ndarray, axis: int, end: int, last: int) -> float | None:
    """Row or column where the part ends farthest out, or nothing if grain could pass for the part.

    Each short piece of the end is searched from the paper inward, because a bright rim may be
    nearly as white as the paper. What counts has to be darker than any grain in the paper beside
    it. The more grain, the longer the pieces.
    """
    away = np.arange(-14, 14.25, 0.25)  # Outward from the last place that is surely part.
    near = solid.take(last - end * np.arange(9), axis=axis).any(axis=axis)
    along = np.flatnonzero(near)
    grid = np.meshgrid(along, last + end * away, indexing="ij")
    where = grid if axis == 1 else grid[::-1]
    values = ndimage.map_coordinates(edges.picture, where, order=1, mode="nearest")
    for length in (5, 10, 20):
        pieces = np.array_split(values, max(len(along) // length, 1))
        lines = np.array([np.median(piece, axis=0) for piece in pieces])
        beside = lines[:, away >= 9]
        paper = float(np.median(beside))
        grain = paper - float(beside.min())  # White hides half of the spread, not the dark spots.
        contrast = paper - float(np.median(lines[:, away <= -4]))
        level = max(edges.unlike, TRACES, TRACES * 2 * (paper - lines.min()), 1.5 * grain)
        if grain <= contrast / 8:
            break
    if level > contrast / 2:
        return None
    found = []
    for line in lines:
        k = len(away) - 1
        while k >= 0:
            if line[k] >= paper - level:
                k -= 1
                continue
            half = (paper + line[max(k - 8, 0)]) / 2  # Two pixels further in.
            while k > 0 and line[k] > half:
                k -= 1
            inward = line[: k + 1][away[: k + 1] >= 0] > paper - level / 2
            if not inward.any():  # No paper lies between this place and the part.
                found.append(away[k])
                break
            k = int(np.flatnonzero(inward)[-1]) + int(np.argmax(away >= 0))
    return last + end * max(found) if found else None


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
    # A faint line in the white is no edge if there is a far stronger one.
    strongest = max((p.strength for p in kept), default=0.0)
    kept = [p for p in kept if not (p.ghost and p.strength < strongest / 4)]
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
            error = spread(edges, line)
            beside, width = edges.strip(line, across)
            line, error = line + beside * across, float(np.hypot(error, width / 2))
        else:
            line = line + paper * across
            error = spread(edges, line)
        near = float(np.exp(-0.5 * (shift / (1.2 * reach)) ** 2))
        share = float(best[k])
        sides = np.broadcast_to(across, line.shape)
        places.append(
            Place(
                line,
                share,
                share * near,
                error,
                near,
                float(np.median(edges.strength(line, sides))),
                edges.ghost(line, sides),
                paper is not None,
            )
        )
    # A slanted line can run from one edge to the next, so it meets each of them only in part.
    places = [
        p for p in places if not any(p.support < q.support and crossing(p, q) for q in places)
    ]
    return choose(places, lambda p, q: abs(p.points[:, 1].mean() - q.points[:, 1].mean()))


def crossing(one: Place, other: Place) -> bool:
    """Whether two level lines cross clear of their ends, and lie apart by more than one edge."""
    away = one.points[:, 1] - other.points[:, 1]
    kept = away[len(away) // 10 : len(away) - len(away) // 10]
    return bool(kept.min() < 0 < kept.max() and np.ptp(away) > APART)


def snap_curve(edges: Edges, points: np.ndarray, reach: float) -> Snap:
    """An open curve, such as the arc of a round rim: moved, bent more or less, then fitted."""
    line = resample(points, False)
    middle, across = line.mean(axis=0), normals(line, closed=False)
    steps = np.arange(-reach, reach + 0.5, 1.0)
    moves = np.array([(c, r, b) for c in steps[::2] for r in steps for b in (0.6, 0.8, 1, 1.25)])

    def moved(p):
        p = np.asarray(p, float)
        bent = np.stack([np.ones_like(p[..., 2]), p[..., 2]], -1)
        return middle + p[..., None, :2] + (line - middle) * bent[..., None, :]

    support = np.concatenate(
        [
            edges.at(where, np.broadcast_to(across, where.shape)).mean(axis=-1)
            for where in (moved(part) for part in np.array_split(moves, len(moves) // 500 + 1))
        ]
    )
    near = np.exp(-0.5 * np.sum((moves[:, :2] / (1.2 * reach)) ** 2, axis=1))

    def distance(a, b):
        gap, _ = spatial.cKDTree(resample(b.points, False, 0.5)).query(a.points)
        return float(np.percentile(gap, 80))

    places: list[Place] = []
    for k in np.argsort(-support * near)[:60]:
        place = Place(moved(moves[k]), 0.0, 0.0, near=float(near[k]))
        for most in (3.0, 2.0):
            place = follow(edges, place, most, closed=False)
        if any(distance(place, other) <= 1 for other in places):
            continue
        change = place.points - line
        away = float(np.sqrt(np.mean(np.sum((change - change.mean(axis=0)) ** 2, axis=1))))
        shape = float(np.exp(-0.5 * (away / (1 + reach / 4)) ** 2))  # Like the marked shape.
        sides = normals(place.points, closed=False)
        paper = edges.paper_edge(place.points, sides, 5.0)
        pieces = np.array_split(np.arange(len(sides)), max(len(sides) // 8, 1))
        strips = np.array([edges.strip(place.points[i], sides[i]) for i in pieces])
        width = float(np.median(strips[:, 1]))
        beside = np.interp(np.arange(len(sides)), [i.mean() for i in pieces], strips[:, 0])
        places.append(
            replace(
                place,
                points=place.points
                + (beside if paper is None else beside * 0 + paper)[:, None] * sides,
                score=place.support * place.near * shape,
                error=0.5 if paper is not None else float(np.hypot(0.5, width / 2)),
                strength=float(np.median(edges.strength(place.points, sides))),
                ghost=edges.ghost(place.points, sides),
                beside_paper=paper is not None,
            )
        )
    return choose(places, distance)


def steady(edges: Edges, place: Place) -> Place:
    """Find the swerves of an open line that is smooth otherwise, and lay it back where it can be.

    A stronger edge that comes near, such as the rim of a hole, draws the line aside. Whether the
    line really bends there cannot be told from the line alone, so every larger one is reported.
    """
    columns, rows = place.points.T
    order = np.argsort(columns)
    if np.mean(np.diff(columns) * (columns[-1] - columns[0]) > 0) < 0.95:
        return place  # It turns back, so it is no line across the picture.
    x, y = columns[order], rows[order]
    weights = np.ones(len(x))
    for _ in range(30):  # A course that stretches off it hardly pull.
        course = np.polynomial.Polynomial.fit(x, y, 3, w=np.sqrt(weights))
        weights = 1 / (1 + ((y - course(x)) / 0.5) ** 2) ** 2
    course = refined(edges, x, course)
    off = y - course(x)
    if np.mean(abs(off) <= SWERVE) < SMOOTH:
        return place
    runs, count = ndimage.label(ndimage.binary_closing(abs(off) > 0.75, np.ones(3)))
    y, swerves = y.copy(), []
    for part in ndimage.find_objects(runs, count):
        run = part[0]
        away = float(abs(off[run]).max())
        if away <= SWERVE:
            continue
        moves = np.arange(-1.5, 1.75, 0.25)
        grid = np.stack([np.broadcast_to(x[run], (len(moves), run.stop - run.start))] * 2, -1)
        grid[..., 1] = course(x[run]) + moves[:, None]
        across = normals(np.column_stack([x, course(x)]), closed=False)[run]
        sides = np.broadcast_to(across, grid.shape)
        strength = edges.strength(grid, sides).mean(axis=1)
        k = int(strength.argmax())
        there = 0 < k < len(moves) - 1 and edges.at(grid[k], across).mean() >= LEAST_SUPPORT
        ends = np.column_stack([x, course(x)])[[run.start, run.stop - 1]]
        if away > edges.reported or not there:
            k = run.start + int(off[run].argmax())
            swerves.append(Swerve(ends, away, bool(there), np.array([x[k], course(x[k])])))
        if there:
            y[run] = course(x[run])
    points = np.empty_like(place.points)
    points[order] = np.column_stack([x, y])
    return replace(place, points=points, swerves=tuple(swerves))


def refined(edges: Edges, x: np.ndarray, course) -> np.polynomial.Polynomial:
    """The smooth course that has the most edge under it along its whole length."""
    nodes = np.linspace(x[0], x[-1], 4)
    at = np.array(course(nodes))
    offsets = np.arange(-8, 8.25, 0.5)
    across = normals(np.column_stack([x, course(x)]), closed=False)
    grid = np.stack(np.broadcast_arrays(x, course(x) + offsets[:, None]), -1)
    strength = edges.strength(grid, np.broadcast_to(across, grid.shape))
    near = abs(offsets) <= APART
    strength = strength / np.maximum(strength[near].max(axis=0), edges.usual)
    # Both sides of a rim count for its middle, so that the course does not hop between them.
    strength = ndimage.gaussian_filter1d(strength, 3, axis=0)
    start, columns = course(x), np.arange(len(x))

    def value(rows):
        moved = np.polynomial.Polynomial.fit(nodes, rows, 3)(x) - start
        where = [(moved - offsets[0]) / 0.5, columns]
        bent = abs(np.diff(rows, 2)).sum()  # A bend needs clear evidence.
        return ndimage.map_coordinates(strength, where, order=1).mean() - BEND * bent

    best = value(at)
    for step in (2.0, 1.0, 0.5, 0.25):
        better = True
        while better:
            better = False
            for move in np.vstack([np.eye(4), -np.eye(4), np.ones(4), -np.ones(4)]) * step:
                new = value(at + move)
                if new > best + 1e-6 and max(abs(at + move - course(nodes))) <= APART:
                    at, best, better = at + move, new, True
    return np.polynomial.Polynomial.fit(nodes, at, 3)


def pick(snap: Snap, wanted: str) -> Snap:
    """The listed edge that the mark asks for, if it is clear which one that is."""
    listed = [snap.best, *snap.others] if snap.best else snap.others
    if snap.status == "faint":
        return snap
    if wanted == "paper":
        fitting = [p for p in listed if p.beside_paper]
        if len(fitting) != 1:
            return Snap("ambiguous", None, listed)
        chosen = fitting[0]
    else:
        if len(listed) < 2:  # The other edge was not found, so this may be the wrong one.
            return Snap("ambiguous", None, listed)
        order = sorted(listed, key=lambda p: p.points[:, 1].mean())
        chosen = order[0] if wanted == "upper" else order[-1]
    return Snap("snapped", chosen, [p for p in listed if p is not chosen])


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


def normals(ring: np.ndarray, closed: bool = True) -> np.ndarray:
    if closed:
        along = np.roll(ring, -2, axis=0) - np.roll(ring, 2, axis=0)
    else:
        padded = np.pad(ring, ((2, 2), (0, 0)), mode="edge")
        along = padded[4:] - padded[:-4]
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


def follow(edges: Edges, place: Place, most: float = 6.0, closed: bool = True) -> Place:
    """Let each piece of a line move across itself to the edge, without jumps."""
    ring = place.points
    across = normals(ring, closed)
    offsets = np.arange(-most, most + 0.25, 0.5)
    grid = ring[None] + offsets[:, None, None] * across[None]
    wide = np.broadcast_to(across, grid.shape)
    sure = edges.at(grid, wide)
    strength = edges.strength(grid, wide)
    strength = strength / np.maximum(strength.max(axis=0), edges.usual)  # Its peak, not its size.
    jump = 0.3 * (offsets[:, None] - offsets[None]) ** 2
    cost = -strength
    if closed:  # Twice round, so that the ends meet.
        cost = np.concatenate([cost, cost], axis=1)
    total, back = cost[:, 0], []
    for column in cost.T[1:]:
        ways = total[None] + jump
        back.append(ways.argmin(axis=1))
        total = ways.min(axis=1) + column
    path = [int(total.argmin())]
    for step in reversed(back):
        path.append(int(step[path[-1]]))
    count = len(ring)
    chosen = np.array(path[::-1])
    if closed:
        chosen = np.roll(chosen[count // 2 : count // 2 + count], count // 2)
    moved = ring + offsets[chosen][:, None] * across
    share = float(sure[chosen, np.arange(count)].mean())
    return replace(place, points=moved, support=share)
