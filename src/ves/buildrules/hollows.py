"""Hollows of the outer skin, such as an unwanted fold, measured under straight lines across it.

Each part is seen from the left, the right, above, the front and the rear as a map of heights. A
straight line lies on the skin at both ends, and what sinks below it is a hollow. The line ends
where the skin ends: at the edge of the part, a window or a wheel arch.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy
from scipy import ndimage
from scipy.spatial import KDTree

STEP = 10.0  # Between two places of the map, in mm.
STEEP = 1.5  # Skin that leans more is seen better from another side: the steepest way is 1.42.
SLACK = 1.0  # Two places hang together if their heights fit the slopes of both to this, in mm.
STEP_DOWN = 150.0  # Deeper than this between walls is told as an opening or a deep fold.
OPEN_WAYS = 6  # Of nine ways out of a place. Behind a window or a door most are blocked.
RIDGE_MM = 20.0  # Skin this near the crest of a stated ridge belongs to it.
ARCH_MM = 3.0  # The wall of a wheel arch lies this near to where it is stated,
FACES = 0.9  # and faces the middle of the arch: the cosine of 26 degrees.
UPWARD = 0.5  # An arch opens downward. Its wall can go on a little below the middle of the wheel.
ROUND = 12  # Steps of ten degrees over the wheel, of 18, that make a wall the wall of an arch.
BESIDE_MM = 30.0  # A bend beside a missing window may lie so far along from the one in the outline.
SHOWN = 0.2  # A part shows from one side if this share of it is in front of all others.
SAME_MM = 20.0  # Places this near each other are the same, seen from two sides.

# From where: the two axes of the map, the axis of the heights, and its sign towards the eye.
VIEWS = {
    "left": (0, 2, 1, 1),
    "right": (0, 2, 1, -1),
    "top": (0, 1, 2, 1),
    "front": (1, 2, 0, 1),
    "rear": (1, 2, 0, -1),
}


class Map(NamedTuple):
    axes: tuple  # Positions along both axes.
    height: numpy.ndarray  # -inf where the part is not.
    slopes: tuple  # Along both axes.


class Hollow(NamedTuple):
    part: str
    view: str
    depth: float
    at: tuple
    # `skin`, `outline` where the whole vehicle has it, `steps` with walls or steep sides, or
    # `inside` where it is very deep or most ways out are blocked, as behind an open window.
    way: str
    size: tuple  # Of the box round it, along the axes of the map.


def heights(tris, view: str, step: float = STEP) -> Map:
    """The outermost surface as seen from one side."""
    u, v, w, sign = VIEWS[view]
    tris = tris * numpy.where(numpy.arange(3) == w, sign, 1.0)
    low, high = tris.min((0, 1)), tris.max((0, 1))
    # A little beside the round numbers, where edges of parts like to lie.
    along = [
        numpy.arange(numpy.floor(low[i] / step), numpy.ceil(high[i] / step) + 1) * step + off
        for i, off in ((u, 0.0137), (v, 0.0211))
    ]
    shape = tuple(map(len, along))
    height, by_u, by_v = numpy.full(shape, -numpy.inf), numpy.zeros(shape), numpy.zeros(shape)
    a, b, c = tris[:, 0], tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]
    turn = b[:, u] * c[:, v] - b[:, v] * c[:, u]
    first = [
        numpy.searchsorted(p, tris[:, :, i].min(1)) for p, i in zip(along, (u, v), strict=True)
    ]
    last = [
        numpy.searchsorted(p, tris[:, :, i].max(1), "right")
        for p, i in zip(along, (u, v), strict=True)
    ]
    seen = (abs(turn) > 1e-9) & (last[0] > first[0]) & (last[1] > first[1])
    for n in numpy.flatnonzero(seen):
        box = numpy.s_[first[0][n] : last[0][n], first[1][n] : last[1][n]]
        x, y = along[0][box[0], None] - a[n, u], along[1][None, box[1]] - a[n, v]
        s = (x * c[n, v] - y * c[n, u]) / turn[n]
        t = (b[n, u] * y - b[n, v] * x) / turn[n]
        level = a[n, w] + s * b[n, w] + t * c[n, w]
        better = (s >= -1e-9) & (t >= -1e-9) & (s + t <= 1 + 1e-9) & (level > height[box])
        height[box][better] = level[better]
        by_u[box][better] = (c[n, v] * b[n, w] - b[n, v] * c[n, w]) / turn[n]
        by_v[box][better] = (b[n, u] * c[n, w] - c[n, u] * b[n, w]) / turn[n]
    return Map(tuple(along), height, (by_u, by_v))


def under_lines(height, slope, seen, ends, step: float, reach: float, jump: float = 0.0):
    """How far each place lies below the best straight line along the second axis of the map."""
    rows, count = height.shape
    level = numpy.where(numpy.isfinite(height), height, 0.0)
    rise = level[:, 1:] - level[:, :-1]
    low = numpy.minimum(slope[:, 1:], slope[:, :-1]) * step - SLACK
    high = numpy.maximum(slope[:, 1:], slope[:, :-1]) * step + SLACK
    fits = seen[:, 1:] & seen[:, :-1] & (((rise >= low) & (rise <= high)) | (abs(rise) < jump))
    back, ahead = numpy.zeros((rows, count), int), numpy.zeros((rows, count), int)
    for i in range(1, count):
        back[:, i] = numpy.where(fits[:, i - 1], back[:, i - 1] + 1, 0)
        ahead[:, -1 - i] = numpy.where(fits[:, -i], ahead[:, -i] + 1, 0)
    depth, most = numpy.zeros((rows, count)), int(reach / step)
    # A line that cuts through the skin does no harm: a shorter one then lies higher there.
    for a in range(1, most):
        for b in range(1, min(most - a, count - a - 1) + 1):
            here, left, right = (numpy.s_[:, a : count - b], numpy.s_[:, : count - a - b],
                                 numpy.s_[:, a + b :])  # fmt: skip
            under = (b * level[left] + a * level[right]) / (a + b) - level[here]
            good = (back[here] >= a) & (ahead[here] >= b) & ends[left] & ends[right]
            depth[here] = numpy.maximum(depth[here], numpy.where(good, under, 0.0))
    return depth


def open_ways(blocking, at, out) -> int:
    """In how many of nine ways round `out` nothing lies between a place and the far outside.

    Asked from the level of the line over a hollow: its own walls hide the bottom of a deep one.
    """
    out = out / numpy.linalg.norm(out)
    side = numpy.cross(out, [1.0, 0, 0] if abs(out[0]) < 0.7 else [0, 1.0, 0])
    side /= numpy.linalg.norm(side)
    other = numpy.cross(out, side)
    turns = numpy.arange(8) * numpy.pi / 4
    around = [out + numpy.cos(t) * side + numpy.sin(t) * other for t in turns]
    corner, b = blocking[:, 0], blocking[:, 1] - blocking[:, 0]
    c, free = blocking[:, 2] - corner, 0
    start = at + out - corner  # One mm above the skin.
    for way in (out, *around):
        across = numpy.cross(way, c)
        size = numpy.einsum("ij,ij->i", b, across)
        turned = numpy.cross(start, b)
        with numpy.errstate(divide="ignore", invalid="ignore"):
            s = numpy.einsum("ij,ij->i", start, across) / size
            t = turned @ way / size
            far = numpy.einsum("ij,ij->i", c, turned) / size
            meets = (abs(size) > 1e-9) & (s >= 0) & (t >= 0) & (s + t <= 1) & (far > 0)
        free += not meets.any()
    return free


def hollows(skins: dict, others: list, limit: float, reach: float, ridges=(), arches=(), left=None):
    """All that are deeper than the limit, the deepest first, and the parts seen from outside.

    skins and others are triangles: the parts looked at, and what else can stand before them.
    ridges are the crests of stated ridges as lists of points, arches the stated wheel arches.
    left gets how many places were left out at each arch, by part and arch.
    """
    blocking, found = numpy.concatenate([*skins.values(), *others]), []
    crests, visible = _dense(ridges), set()
    for view, (u, v, w, sign) in VIEWS.items():
        step, maps = STEP, {}
        for part, tris in skins.items():
            maps[part] = heights(tris, view, step)
        behind = [heights(tris, view, step) for tris in others]
        front = _in_front(maps, behind, step)
        shown = {
            n for n, m in maps.items() if front[n].sum() > SHOWN * (m.height > -numpy.inf).sum()
        }
        outlines = _outlines(maps.values(), step, reach)
        for part, one in maps.items():
            places = numpy.stack(
                [*numpy.meshgrid(*one.axes, indexing="ij"), sign * one.height], axis=-1
            )[..., numpy.argsort((u, v, w))]
            # A line ends where another part begins, and at the wall of a wheel arch.
            every = front[part] & ~_arch_walls(places, one, view, part, arches, left)
            seen = every & (numpy.hypot(*one.slopes) < STEEP)
            if part in shown and _room_for_a_line(seen):
                visible.add(part)
            ends = seen.copy()
            if crests is not None and seen.any():
                ends[seen] = crests.query(places[seen])[0] > RIDGE_MM
            depths = {}
            passes = ("skin", seen, 0.0), ("steps", every, STEP_DOWN), ("deep", every, numpy.inf)
            for way, among, jump in passes:
                across = [
                    under_lines(h, s, f, e, step, reach, jump)
                    for h, s, f, e in (
                        (one.height.T, one.slopes[0].T, among.T, ends.T),
                        (one.height, one.slopes[1], among, ends),
                    )
                ]
                depths[way] = across[0].T, across[1]
            drawn = [outlines[0][_index(one.axes[0], step)][:, None],
                     outlines[1][_index(one.axes[1], step)][None, :]]  # fmt: skip
            smooth, steps, deep = (numpy.maximum(*depths[way]) for way in ("skin", "steps", "deep"))
            own = numpy.maximum(*(d - o for d, o in zip(depths["skin"], drawn, strict=True)))
            kinds = {
                "skin": own,
                "outline": numpy.where(own > limit, 0, smooth),
                "steps": numpy.where(smooth > limit, 0, steps),
                "inside": numpy.where(deep > STEP_DOWN, deep, 0),
            }
            for kind, depth in kinds.items():
                names, count = ndimage.label(depth > limit, numpy.ones((3, 3)))
                for number, box in enumerate(ndimage.find_objects(names), 1):
                    way = kind
                    inside = names[box] == number
                    deepest = numpy.where(inside, depth[box], 0)
                    i, j = numpy.unravel_index(deepest.argmax(), deepest.shape)
                    i, j = i + box[0].start, j + box[1].start
                    straight, across = numpy.zeros(3), numpy.zeros(3)
                    straight[w] = sign
                    across[[u, v, w]] = -one.slopes[0][i, j], -one.slopes[1][i, j], sign
                    line = places[i, j] + straight * depth[i, j]
                    if max(open_ways(blocking, line, o) for o in (straight, across)) < OPEN_WAYS:
                        way = "inside"
                    size = tuple(float(s.stop - s.start) * step for s in box)
                    at = tuple(map(float, places[i, j]))
                    hollow = Hollow(part, view, float(depth[i, j]), at, way, size)
                    found.append((hollow, places[box][inside]))
    return _once(found), visible


def wall_round(tris, arch) -> set[int]:
    """Where a part has the wall that is stated, seen from inside the arch.

    As steps of ten degrees over the wheel, from -9 at the rear over the top to 8 at the front.
    """
    middle = numpy.array(arch["centre"])
    normal = numpy.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    inward = middle - tris.mean(1)[:, [0, 2]]
    corners = tris[..., [0, 2]] - middle
    low, high = arch["across_mm"]
    size = numpy.linalg.norm(normal, axis=1) * numpy.linalg.norm(inward, axis=1)
    there = (abs(numpy.linalg.norm(corners, axis=-1) - arch["radius_mm"]) < ARCH_MM).all(1)
    there &= (tris[..., 1].min(1) < high) & (tris[..., 1].max(1) > low)
    there &= (normal[:, [0, 2]] * inward).sum(1) > FACES * size
    angles = numpy.degrees(numpy.arctan2(corners[there, :, 0], corners[there, :, 1]))
    first, last = angles.min(1), angles.max(1)
    near = last - first < 90  # Others lie across the lowest point, where the angle jumps.
    steps = numpy.arange(-9, 9)
    reached = (first[near, None] < 10 * steps + 10) & (last[near, None] > 10 * steps)
    return {int(step) for step in steps[reached.any(0)]}


def _arch_walls(places, one: Map, view: str, part: str, arches, left):
    """Which places lie on the inner wall of a stated wheel arch, and face its middle."""
    u, v, w, sign = VIEWS[view]
    walls = numpy.zeros(one.height.shape, bool)
    out = numpy.empty_like(places)
    out[..., u], out[..., v], out[..., w] = -one.slopes[0], -one.slopes[1], sign
    out /= numpy.linalg.norm(out, axis=-1)[..., None]
    with numpy.errstate(invalid="ignore"):  # Places without a height.
        for arch in arches:
            if part not in arch["parts"]:
                continue
            inward = [arch["centre"][0], arch["centre"][1]] - places[..., [0, 2]]
            far = numpy.linalg.norm(inward, axis=-1)
            low, high = arch["across_mm"]
            wall = (
                (abs(far - arch["radius_mm"]) < ARCH_MM)
                & (places[..., 1] > low - ARCH_MM)
                & (places[..., 1] < high + ARCH_MM)
                & ((inward * out[..., [0, 2]]).sum(-1) > FACES * far)
                & (out[..., 2] < UPWARD)
            )
            walls |= wall
            if left is not None:
                key = part, arch["name"]
                left[key] = left.get(key, 0) + int(wall.sum())
    return walls


def _room_for_a_line(seen) -> bool:
    """Whether three places lie in a row, so that a line has something below it."""
    down, along = seen[:-2] & seen[1:-1] & seen[2:], seen[:, :-2] & seen[:, 1:-1] & seen[:, 2:]
    return bool(down.any() or along.any())


def _in_front(maps: dict, others: list, step: float) -> dict:
    """For each part where it is in front of all others."""
    every = [*maps.values(), *others]
    low, size = _frame(every, step)
    top = numpy.full(size, -numpy.inf)
    for one in every:
        spot = _spot(one, low, step)
        top[spot] = numpy.maximum(top[spot], one.height)
    return {
        name: numpy.isfinite(one.height) & (one.height >= top[_spot(one, low, step)])
        for name, one in maps.items()
    }


def _index(axis, step: float):
    return numpy.round(axis / step).astype(int)


class _Line(dict):
    """Depths by the number of the place along an axis, zero elsewhere."""

    def __getitem__(self, numbers):
        return numpy.array([self.get(int(n), 0.0) for n in numbers])


def _outlines(maps, step: float, reach: float) -> list[_Line]:
    """Hollows of the outline of the whole vehicle, along each axis of the map.

    The outline goes straight across a gap in the skin, such as the opening for the windshield,
    instead of falling to whatever stands beside it. Where such a gap is in reach of a line, each
    place takes the deepest hollow within `BESIDE_MM`, because a drawn bend curves with the glass.
    """
    maps = list(maps)
    low, size = _frame(maps, step)
    top = numpy.full(size, -numpy.inf)
    for one in maps:
        spot = _spot(one, low, step)
        top[spot] = numpy.maximum(top[spot], one.height)
    found, near = [], round(BESIDE_MM / step)
    for axis in (0, 1):
        lines = top if axis else top.T  # Each runs along the axis.
        level = numpy.array([_bridged(line) for line in lines]).max(0)[None]
        across = level[0] > lines.max(0)  # Nothing but the straight way over a gap is so high.
        seen = numpy.isfinite(level)
        flat = numpy.zeros_like(level)
        depth = under_lines(level, flat, seen, seen, step, reach, jump=numpy.inf)[0]
        in_reach = ndimage.maximum_filter1d(across, 2 * round(reach / step) + 1, mode="constant")
        beside = ndimage.maximum_filter1d(depth, 2 * near + 1, mode="constant")
        depth = numpy.where(in_reach, beside, depth)
        found.append(_Line(zip(range(low[axis], low[axis] + len(depth)), depth, strict=True)))
    return found


def _bridged(line):
    """The heights along a line, with each gap between two of them filled straight."""
    there = numpy.flatnonzero(numpy.isfinite(line))
    if not len(there):
        return line
    places = numpy.arange(len(line))
    return numpy.interp(places, there, line[there], left=-numpy.inf, right=-numpy.inf)


def _frame(maps, step: float):
    """The lowest number along both axes of the maps, and how many places all of them span."""
    axes = [numpy.concatenate([_index(m.axes[i], step) for m in maps]) for i in (0, 1)]
    low = [int(a.min()) for a in axes]
    return low, [int(a.max()) - i + 1 for a, i in zip(axes, low, strict=True)]


def _spot(one: Map, low, step: float):
    return numpy.ix_(*(_index(a, step) - i for a, i in zip(one.axes, low, strict=True)))


def _dense(lines) -> KDTree | None:
    points = []
    for line in lines:
        for a, b in zip(line, line[1:], strict=False):
            a, b = numpy.array(a, float), numpy.array(b, float)
            count = int(numpy.linalg.norm(b - a) / 5) + 2
            points.append(a + (b - a) * numpy.linspace(0, 1, count)[:, None])
    return KDTree(numpy.concatenate(points)) if points else None


def _once(found: list) -> list[Hollow]:
    """A hollow that two views show counts once, with the greater depth."""
    order = {"skin": 0, "outline": 1, "steps": 2, "inside": 3}
    found.sort(key=lambda f: (order[f[0].way], -f[0].depth))
    kept: list = []
    for hollow, places in found:
        for other, tree in kept:
            if other.part == hollow.part:
                near = tree.query(places)[0] < SAME_MM
                if near.mean() > 0.5:
                    break
        else:
            kept.append((hollow, KDTree(places)))
    return [hollow for hollow, _ in kept]
