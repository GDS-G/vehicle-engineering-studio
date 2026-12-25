"""Cuts whose walls stand square to the skin, so that a gap is as wide inside as it looks.

A tool that is pushed straight across the car cuts a leaning skin at an angle, and its two walls
then stand closer together than the edges on the skin. Here each point of the line has a straight
way of its own along the normal of the skin, and the tool is the solid between two planes, one
above and one below the skin.
"""

import bisect
import itertools
import math

from ves.generators import fair, outlines, panels, steps

Flat = tuple[float, float]
EVEN_MM = 300.0  # The way in is a mean over this length to both sides, or the wall would twist.
ABOVE_MM = 10.0  # Over the highest place of the skin inside the line.
LEAST_GAP = 0.9  # Of a gap that a straight cut may leave between its walls.
MOST_ROUNDS = 30
IN_STEP_MM = 0.02
WORTH_IT = 0.8  # Of what was left of the error, at most this much is left after another round.
FINE_MM = 5.0
SMOOTH_MM = 60.0  # To both sides, for the depth of the skin along a line.
# Between the wall and its line at the skin, for points that are left out. The first is for every
# part; the others only for a body that would have too many points.
MISSED_MM = (0.05, 0.1, 0.15, 0.2, 0.3, 0.5)
MOST_POINTS = 4000  # In one recipe; the kernel takes 4096.
CREASE_DEGREES = 8.0  # Between two points that close, the skin turns by more only at a crease.
MIXED_MM = 100.0  # From one line to another their ways are mixed over this length.
ON_IT_MM = 0.01
JOIN_MM = 10.0  # Between the ends of two lines that become one.
SHARES = (1.0, 0.8, 0.6, 0.4, 0.2, 0.0)


def _unit(v):
    size = math.hypot(*v)
    return tuple(a / size for a in v)


def _cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _rotation(u, v, w) -> list[float]:
    """Quaternion (x, y, z, w) that turns the axes of a sketch to these three."""
    m = [[u[i], v[i], w[i]] for i in range(3)]
    parts = [
        (1 + m[0][0] + m[1][1] + m[2][2], 3),
        (1 + m[0][0] - m[1][1] - m[2][2], 0),
        (1 - m[0][0] + m[1][1] - m[2][2], 1),
        (1 - m[0][0] - m[1][1] + m[2][2], 2),
    ]
    size, most = max(parts)
    size = math.sqrt(size) / 2
    k = 0.25 / size
    found = {
        3: ((m[2][1] - m[1][2]) * k, (m[0][2] - m[2][0]) * k, (m[1][0] - m[0][1]) * k, size),
        0: (size, (m[0][1] + m[1][0]) * k, (m[0][2] + m[2][0]) * k, (m[2][1] - m[1][2]) * k),
        1: ((m[0][1] + m[1][0]) * k, size, (m[1][2] + m[2][1]) * k, (m[0][2] - m[2][0]) * k),
        2: ((m[0][2] + m[2][0]) * k, (m[1][2] + m[2][1]) * k, size, (m[1][0] - m[0][1]) * k),
    }[most]
    long = math.hypot(*found)
    return [q / long for q in found]


def _course(at: list[float], values: list[float], s: float) -> float:
    """The value at one place of a line, from the straight line that fits best around it."""
    near = [(1 - ((a - s) / SMOOTH_MM) ** 2) ** 2 if abs(a - s) < SMOOTH_MM else 0.0 for a in at]
    total = math.fsum(near)
    middle, mean = math.sumprod(near, at) / total, math.sumprod(near, values) / total
    wide = math.fsum(n * (a - middle) ** 2 for n, a in zip(near, at, strict=True))
    rise = math.fsum(n * (a - middle) * v for n, a, v in zip(near, at, values, strict=True))
    return mean + (rise / wide * (s - middle) if wide > 1e-6 else 0.0)


def _creases(normals) -> set[int]:
    """The two points beside each place of a line where the skin turns at once."""
    found = set()
    for i, n in enumerate(normals):
        if math.sumprod(normals[i - 1], n) < math.cos(math.radians(CREASE_DEGREES)):
            found |= {(i - 1) % len(normals), i}
    return found


class Ways:
    """The skin along a panel line of one side: its place and the way square to it."""

    def __init__(self, body, seam, side: int):
        self.body, self.seam, self.side = body, seam, side
        self.out = tuple(-v for v in panels.inward(body, seam, side))
        ring = seam.ring if panels.area(seam.ring) > 0 else seam.ring[::-1]
        self.ring = panels._follows(body, seam.view, ring)
        self.along = fair._lengths([*self.ring, self.ring[0]])
        normals = [panels.normal(body, seam, p, side) for p in self.ring]
        self.raw = normals
        self.normals = [self._even(normals, s) for s in self.along[:-1]]
        self.skin = [panels.skin_at(body, seam, p) for p in self.ring]
        # Along a crease the skin leans differently on the two sides of the line.
        self.slopes = {
            way: [
                panels.slopes_beside(body, seam.view, p, q)
                for p, q in zip(self.ring, panels._to_one_side(self.ring, way), strict=True)
            ]
            for way in (1, -1)
        }
        # The depth runs on smoothly only up to a crease of the skin.
        self.corners = sorted({*fair.sharp(self.ring), *_creases(normals)}) or [0]

    def _depth(self, i: int, s: float) -> float:
        """Depth of the skin at a place behind point `i` of the line, without the small steps
        between two stations. The planes of a tool lie far away, so there each step would be a
        kink. At a corner it is the depth itself, so that all lines which meet there agree.
        """
        count, whole = len(self.ring), self.along[-1]
        k = bisect.bisect_right(self.corners, i)
        a = self.corners[k - 1] - (count if k == 0 else 0)
        b = self.corners[k] if k < len(self.corners) else self.corners[0] + count
        s -= whole if k == 0 else 0.0
        at = [self.along[n % count] + whole * (n // count) for n in range(a, b + 1)]
        depths = [self.skin[n % count][0] for n in range(a, b + 1)]
        found = _course(at, depths, s)
        for end, depth in ((at[0], depths[0]), (at[-1], depths[-1])):
            if abs(s - end) < SMOOTH_MM:
                fade = (1 - ((s - end) / SMOOTH_MM) ** 2) ** 2
                found += fade * (depth - _course(at, depths, end))
        return found

    def _even(self, normals, s: float):
        total, whole = [0.0, 0.0, 0.0], self.along[-1]
        for i, n in enumerate(normals):
            away = abs(self.along[i] - s)
            away = min(away, whole - away)
            if away < EVEN_MM:
                near = (
                    self.along[i + 1] - self.along[i - 1]
                    if i
                    else (self.along[1] + whole - self.along[-2])
                )
                share = (1 - (away / EVEN_MM) ** 2) ** 2 * near
                total = [t + share * v for t, v in zip(total, n, strict=True)]
        return _unit(total)

    def at(self, p: Flat):
        """The place on the skin near a point of the line, and the way out there."""
        count, best = len(self.ring), (math.inf, 0, 0.0)
        for i, a in enumerate(self.ring):
            b = self.ring[(i + 1) % count]
            if math.dist(p, a) - (self.along[i + 1] - self.along[i]) > best[0] + 1e-6:
                continue  # No place of this piece is nearer.
            away, q = fair.nearest(p, [a, b])
            best = min(best, (away, i, math.dist(a, q) / (math.dist(a, b) or 1.0)))
        _, i, t = best
        j = (i + 1) % count
        s = self.along[i] + t * (self.along[i + 1] - self.along[i])
        way = self._even(self.raw, s)
        foot = [x + t * (y - x) for x, y in zip(self.ring[i], self.ring[j], strict=True)]
        a, b = self.ring[i], self.ring[j]
        inside = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) > 0
        own = self.slopes[1 if inside else -1]
        slopes = [x + t * (y - x) for x, y in zip(own[i], own[j], strict=True)]
        depth = self._depth(i, s) + math.sumprod(
            slopes, [x - y for x, y in zip(p, foot, strict=True)]
        )
        return panels.placed(self.seam, p, depth, self.side), way

    def needed(self) -> bool:
        """Whether a cut straight down would leave the walls too close together somewhere."""
        return self.seam.view == "side" or min(n[2] for n in self.normals) < LEAST_GAP


def _finer(ring: list[Flat], corners: set[Flat]) -> list[Flat]:
    """The line with points close together, on the same smooth curve."""
    count, found = len(ring), []

    def course(i: int, back: bool) -> Flat:
        """Direction of the parabola through three points, at a corner through those on one side."""
        a, p, b = ring[i - 1], ring[i], ring[(i + 1) % count]
        before, after = math.dist(a, p), math.dist(p, b)
        if p in corners:
            q, size, sign = (a, before, -1) if back else (b, after, 1)
            return tuple(sign * (y - x) / size for x, y in zip(p, q, strict=True))
        return tuple(
            ((p[k] - a[k]) / before * after + (b[k] - p[k]) / after * before) / (before + after)
            for k in (0, 1)
        )

    for i, p in enumerate(ring):
        j = (i + 1) % count
        found.append(p)
        q, size = ring[j], math.dist(p, ring[j])
        pieces = int(size / FINE_MM)
        start, end = course(i, False), course(j, True)
        for k in range(1, pieces):
            s = k / pieces
            found.append(
                tuple(
                    (2 * s**3 - 3 * s**2 + 1) * p[n]
                    + (s**3 - 2 * s**2 + s) * size * start[n]
                    + (3 * s**2 - 2 * s**3) * q[n]
                    + (s**3 - s**2) * size * end[n]
                    for n in (0, 1)
                )
            )
    return found


def _needed(
    rings: list[list[Flat]], near: list[list[float]], marks: list[int], missed: float
) -> tuple[list[int], list[int]]:
    """The points that smooth curves through both planes need to follow all of them, and the marks
    among these. A recipe holds only so many points. `near` says how much of an error in each plane
    arrives at the skin.
    """
    count, kept = len(rings[0]), []
    marks = marks if len(marks) > 1 else steps.halves(marks, count)
    for a, b in zip(marks, [*marks[1:], marks[0] + count], strict=True):
        runs = [[r[i % count] for i in range(a, b + 1)] for r in rings]
        shares = [[n[i % count] for i in range(a, b + 1)] for n in near]
        chosen = sorted({0, *(round((b - a) * k / 4) for k in range(5))})
        while more := set().union(
            *(_missed(*both, chosen, missed) for both in zip(runs, shares, strict=True))
        ) - set(chosen):
            chosen = sorted({*chosen, *more})
        kept += [(a + i) % count for i in chosen[:-1]]
    kept = sorted(kept)
    return kept, [kept.index(i) for i in marks]


def _missed(run: list[Flat], near: list[float], chosen: list[int], missed: float) -> set[int]:
    """For each piece of the curve through the chosen points, the place it misses by the most."""
    found = set()
    pieces = fair.curve([run[i] for i in chosen]) if len(chosen) > 2 else [[run[0], run[-1]]]
    for (a, b), piece in zip(itertools.pairwise(chosen), pieces, strict=True):
        off, i = max(
            ((fair.nearest(run[i], piece)[0] * near[i], i) for i in range(a + 1, b)), default=(0, 0)
        )
        if off > missed:
            # A short piece beside a long one swings, so it is not cut close to its end.
            found.add(min(max(i, a + (b - a) // 4), b - (b - a) // 4) if b - a > 3 else i)
    return found


def _in_step(spots, marks: list[int], levels, u, v, w):
    """The same places, with ways that lean along the line so that both planes divide alike.

    The kernel joins places at the same share of the length in both planes. Where one plane has
    gained on the other, places are joined that do not belong together, and the edge leaves its
    line. Leaning along the line does not move the wall.
    """
    count = len(spots)
    found = list(spots)
    marks = marks if len(marks) > 1 else steps.halves(marks, count)
    for a, b in zip(marks, [*marks[1:], marks[0] + count], strict=True):
        run = [spots[i % count] for i in range(a, b + 1)]
        courses = [
            _unit([y - x for x, y in zip(run[k - 1][0], run[k + 1][0], strict=True)])
            for k in range(1, len(run) - 1)
        ]
        leans, best = [0.0] * len(courses), (math.inf, run)
        for _ in range(MOST_ROUNDS if courses else 0):
            ways = [
                _unit([x + lean * c for x, c in zip(n, course, strict=True)])
                for (_, n), course, lean in zip(run[1:-1], courses, leans, strict=True)
            ]
            run = [
                run[0],
                *((p, way) for (p, _), way in zip(run[1:-1], ways, strict=True)),
                run[-1],
            ]
            lines = [[_on_plane(p, way, level, u, v, w) for p, way in run] for level in levels]
            along = [_shares(line) for line in lines]
            size = sum(math.dist(p, q) for (p, _), (q, _) in itertools.pairwise(run))
            off = [(low - high) * size for low, high in zip(*along, strict=True)][1:-1]
            # Beside a crease of the skin it can run away. A little gain is not worth that.
            if (left := max(map(abs, off))) > WORTH_IT * best[0]:
                break
            best = left, run
            if left < IN_STEP_MM:
                break
            deep = [(levels[1] - levels[0]) / math.sumprod(way, w) for _, way in run[1:-1]]
            leans = [d / far for d, far in zip(off, deep, strict=True)]
        for k in range(1, len(run) - 1):
            found[(a + k) % count] = best[1][k]
    return found


def _on_plane(p, way, level: float, u, v, w) -> Flat:
    far = (level - math.sumprod(p, w)) / math.sumprod(way, w)
    q = [a + far * b for a, b in zip(p, way, strict=True)]
    return math.sumprod(q, u), math.sumprod(q, v)


def _in_planes(spots, levels, u, v, w) -> list[list[Flat]]:
    return [[_on_plane(p, way, level, u, v, w) for p, way in spots] for level in levels]


def _shares(line: list[Flat]) -> list[float]:
    along = [0.0]
    for a, b in itertools.pairwise(line):
        along.append(along[-1] + math.dist(a, b))
    return [s / along[-1] for s in along]


class Together:
    """The ways of several panel lines, each near its own line and mixed where two of them meet."""

    def __init__(self, ways: list[Ways]):
        self.ways = ways
        self.body, self.seam, self.side = ways[0].body, ways[0].seam, ways[0].side
        self.out = ways[0].out

    def at(self, p: Flat):
        found = [(fair.nearest(p, [*w.ring, w.ring[0]])[0], *w.at(p)) for w in self.ways]
        near, total = min(away for away, *_ in found), [0.0, 0.0, 0.0]
        for away, _, way in found:
            share = max(0.0, 1 - (away - near) / MIXED_MM)
            total = [t + share * v for t, v in zip(total, way, strict=True)]
        return min(found)[1], _unit(total)


def joined(fields: list[tuple[list, list[Flat]]]) -> list[tuple[list, list[Flat]]]:
    """Lines that lie in each other as one line round both, each with what belongs to it."""
    left, found = list(fields), []
    while left:
        group, ring = left.pop(0)
        for other in left:
            if (both := _round_both(ring, other[1])) is not None:
                left.remove(other)
                left.insert(0, (group + other[0], both))
                break
        else:
            found.append((group, ring))
    return found


def _round_both(first: list[Flat], second: list[Flat]) -> list[Flat] | None:
    """One line round two that cover each other in one strip, or None."""
    rings = [list(r) if panels.area(r) > 0 else list(r)[::-1] for r in (first, second)]
    runs = []
    for ring, other in (rings, rings[::-1]):
        cut = []
        for a, b in zip(ring, [*ring[1:], ring[0]], strict=True):
            cut += [a, *(p for _, p in sorted(_met(a, b, other)))]
        count = len(cut)
        free = [
            outlines.clearance(
                tuple((x + y) / 2 for x, y in zip(p, cut[(i + 1) % count], strict=True)), other
            )
            > ON_IT_MM
            for i, p in enumerate(cut)
        ]
        found = []
        for start in (i for i in range(count) if free[i] and not free[i - 1]):
            size = next(k for k in range(count) if not free[(start + k) % count])
            found.append([cut[(start + k) % count] for k in range(size + 1)])
        # At the end of the strip the lines can cross once more within a few millimetres.
        found.sort(key=_long)
        if not found or any(_long(run) > JOIN_MM for run in found[:-1]):
            return None
        runs.append(found[-1])
    if any(math.dist(a[-1], b[0]) > JOIN_MM for a, b in (runs, runs[::-1])):
        return None
    line = []
    for run in runs:
        line += [p for p in run if not line or math.dist(p, line[-1]) > 0.01]
    if math.dist(line[0], line[-1]) <= 0.01:
        line.pop()
    # Where both ends lie on one straight line, they are no corner.
    ends = {runs[0][0], runs[0][-1], runs[1][0], runs[1][-1]}
    for p in ends & set(line):
        i = line.index(p)
        if fair.nearest(p, [line[i - 1], line[(i + 1) % len(line)]])[0] < 0.05:
            line.pop(i)
    return line if outlines.crossing([*line, line[0]], True) is None else None


def _long(run: list[Flat]) -> float:
    return sum(math.dist(p, q) for p, q in itertools.pairwise(run))


def _met(a: Flat, b: Flat, ring: list[Flat]) -> list[tuple[float, Flat]]:
    """Where a piece crosses another line, or a point of that line lies on it."""
    size, found = math.dist(a, b), []
    for c, d in zip(ring, [*ring[1:], ring[0]], strict=True):
        across = (b[0] - a[0]) * (d[1] - c[1]) - (b[1] - a[1]) * (d[0] - c[0])
        if abs(across) > 1e-9:
            t = ((c[0] - a[0]) * (d[1] - c[1]) - (c[1] - a[1]) * (d[0] - c[0])) / across
            u = ((c[0] - a[0]) * (b[1] - a[1]) - (c[1] - a[1]) * (b[0] - a[0])) / across
            if 0 < t < 1 and 0 <= u <= 1:
                found.append((t, (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))))
        away, q = fair.nearest(c, [a, b])
        t = math.dist(a, q) / size if size else 0.0
        if away < ON_IT_MM and 0 < t < 1:
            found.append((t, q))
    return found


def tool(name: str, ways, ring: list[Flat], deep: float) -> tuple[dict, float]:
    """The solid inside a line on the skin of one side, down to `deep` below it.

    Also how much of the leaning it has: 1 for square to the skin everywhere, less where the walls
    would cross each other. A cut along one way for the whole panel is always possible.
    """
    corners = {ring[i] for i in fair.sharp(ring)}
    # A straight edge too has to follow the skin.
    ring = _finer(panels._close_set(ring), corners)
    w = ways.out
    u = _unit([(i == 0) - w[0] * w[i] for i in range(3)])
    v = _cross(w, u)
    spots = [ways.at(p) for p in ring]
    heights = [math.sumprod(p, w) for p, _ in spots]
    middle = [math.fsum(p[i] for p in ring) / len(ring) for i in (0, 1)]
    inside = [
        panels.on_skin(
            ways.body,
            ways.seam,
            tuple(m + (a - m) * s for a, m in zip(p, middle, strict=True)),
            ways.side,
        )
        for p in ring[:: max(1, len(ring) // 24)]
        for s in (0.0, 0.25, 0.5, 0.75)
    ]
    levels = min(heights) - deep, max([*heights, *(math.sumprod(p, w) for p in inside)]) + ABOVE_MM
    skin = [panels.normal(ways.body, ways.seam, p, ways.side) for p in ring]
    # One curve across a crease of the skin would swing out on both sides of it.
    marks = sorted({i for i, p in enumerate(ring) if p in corners} | _creases(skin))
    for share in SHARES:
        ways_there = [
            (p, _unit([share * a + (1 - share) * b for a, b in zip(n, w, strict=True)]))
            for p, n in spots
        ]
        rings = _in_planes(ways_there, levels, u, v, w)
        if all(outlines.crossing([*r, r[0]], True) is None for r in rings) and (
            panels.area(rings[0]) * panels.area(rings[1]) > 0
        ):
            break
    high = [(h - levels[0]) / (levels[1] - levels[0]) for h in heights]
    share_in = [[1 - s for s in high], high]
    turned = _rotation(u, v, w)

    def step(missed: float) -> dict:
        kept, cut = _needed(rings, share_in, marks, missed)
        even = _in_step([ways_there[i] for i in kept], cut, levels, u, v, w)
        profiles = steps.alike(_in_planes(even, levels, u, v, w), cut)
        sections = [
            {
                "profile": profile,
                "placement": {
                    "translation_mm": [round(level * a, 6) for a in w],
                    "rotation_xyzw": turned,
                },
            }
            for level, profile in zip(levels, profiles, strict=True)
        ]
        return {"op": "loft", "id": name, "sections": sections, "ruled": True}

    ways.body.coarser[name] = step
    return step(MISSED_MM[0]), share


def fit(body, made: list[dict]) -> float:
    """Gives the walls in a recipe fewer points until it is not too long. Returns what they miss."""
    for missed in MISSED_MM:
        if missed > MISSED_MM[0]:
            made[:] = [
                body.coarser[s["id"]](missed) if s["id"] in body.coarser else s for s in made
            ]
        if _points_in(made) <= MOST_POINTS:
            break
    return missed


def _points_in(value) -> int:
    if isinstance(value, dict):
        own = len(value.get("points", ())) + len(value.get("through", ()))
        own += ("to" in value) + ("start" in value)
        return own + sum(_points_in(v) for v in value.values() if isinstance(v, (dict, list)))
    return sum(map(_points_in, value)) if isinstance(value, list) else 0
