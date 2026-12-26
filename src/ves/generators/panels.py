"""Doors, hood and other panels as parts of their own, cut from the same skin as the body.

A panel is a closed line in one view: the middle of the gap around it. The panel ends half a gap
inside that line and the body half a gap outside it, both measured along the skin. So two
neighbours share one line and can neither overlap nor drift apart. For now a panel is its outer
sheet alone; folded edges, inner panels and hinges are missing.
"""

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import NamedTuple

from ves.generators import accents, fair, outlines, square, steps
from ves.generators.body_shape import WALL, BodyShape, Gap
from ves.generators.curves import offset_inward, spread
from ves.generators.inputs import Inputs

Flat = tuple[float, float]
Ring = list[Flat]
FLANGE_MM = 30.0  # Seen from the side, from the line of a door inward.
STEP_MM = 20.0  # Of the 30 mm wall, so that 10 mm stay as the flange.
CORNER = 0.8  # Cosine of the turn from which a line has a corner.
CORNER_MM = 5.0  # From a corner to the places where its gap is measured.
BESIDE_MM = 100.0  # Lines closer together over less than this only meet.
MOST_POINTS = 240  # In one line; the kernel takes 256.
LEAST_EDGE_MM = 5.0  # Of a panel line. Half a gap is set back from it on either side.
SHEET_MM = 1.0
# Said wherever the result is off for a reason that no drawing can change.
BUILDER = "This is a known limit of the builder, not a fault of the design"
# Said of an edge whose neighbour is the body, where the body is the part that is missing.
NO_BODY = "The body was not built, so most of the edge has no neighbour"
# Of a sheet that is not 1 mm everywhere. See `sheet_way`.
ONE_WAY = (
    "The inner side is the skin moved one way for the whole panel, so the sheet is thicker where "
    "the skin faces that way and thinner where it leans away"
)
SHARED_MM = 0.02  # Nearer to the line of a neighbour, a place lies on the line of both.
CHANGE_MM = 12.0  # Between two points where an edge moves.
FADE_MM = 120.0  # Where the width of the gap changes, an edge that runs on moves over this length.
STEEPEST = 3.0  # Steeper skin than this is not measured by its slope; the drawing hardly shows it.
ASIDE_MM = 1.5  # Half a gap: from a panel line to where the skin of its own side is looked at.
CLOSE_MM = 40.0  # Pieces of a panel line in which the slope of the skin is looked at.
CLOSEST_MM = 5.0  # The same, where the share of a gap that a view shows changes by more than
TURNS_BY = 0.03
UNEVEN_MM = 0.03
MIDDLE_MM = 40.0  # A panel of one side ends this far from the centre plane.
TITLES = {
    "hood": "Hood",
    "trunk": "Trunk lid",
    "front_door": "Front door",
    "rear_door": "Rear door",
    "front_bumper": "Front bumper",
    "rear_bumper": "Rear bumper",
}


class Beside(NamedTuple):
    """A panel that shares a part of the line, where the gap is not as wide everywhere."""

    ring: Ring
    gap: Gap  # Between the two panels.
    own: float  # Width of the gap between that panel and the body.
    ends: list[tuple[Flat, str | None]]  # Of the shared part, and whose edge runs on there.


@dataclass
class Seam:
    """One closed panel line on the skin, and what else opens the panel inside it."""

    name: str  # Of the outline.
    kind: str | None
    view: str  # "side" or "plan".
    ring: Ring  # Middle of the gap, anticlockwise.
    sides: tuple[int, ...]  # 1 left, -1 right, 0 one part across the centre plane.
    windows: dict[str, Ring] = field(default_factory=dict)
    # A part that belongs to the body ends on the line itself and touches the body at these places.
    touching: list[Flat] = field(default_factory=list)
    gap: Gap = Gap()
    beside: list[Beside] = field(default_factory=list)
    called: str | None = None  # Name of the part, if the name of the outline is taken.

    def part(self, side: int) -> str:
        return (self.called or self.name) + {1: "-left", -1: "-right", 0: ""}[side]

    def title(self, side: int) -> str:
        title = TITLES.get(self.kind) or self.name.replace("-", " ").capitalize()
        return title + {1: ", left", -1: ", right", 0: ""}[side]


def named(seams: list[Seam], taken: set[str]) -> dict[str, str]:
    """Gives every part a name of its own, and returns the outlines whose name was taken.

    A hood drawn as `body` would otherwise take the place of the body, and one drawn as
    `front-door-left` that of a door.
    """
    changed, taken = {}, set(taken)
    for seam in seams:
        while taken & {seam.part(side) for side in seam.sides}:
            seam.called = f"panel-{seam.called or seam.name}"
            changed[seam.name] = seam.called
        taken |= {seam.part(side) for side in seam.sides}
    return changed


def _pairs(ring: Ring) -> list[tuple[Flat, Flat]]:
    return list(zip(ring, ring[1:] + ring[:1], strict=True))


def _against(way: Flat, run: Flat) -> bool:
    """Whether two edges run against each other, as the shared edges of two panels do.

    Both lines go round their panel the same way. The top edges of two doors then run the same
    way too, so they never count, even where the doors overlap and their tops lie on each other.
    """
    return math.sumprod(way, run) < -0.5 * math.hypot(*way) * math.hypot(*run)


def _nearest_on(p: Flat, edges: Iterable[tuple[Flat, Flat]]) -> tuple[float, Flat]:
    found = [(math.inf, p)]
    for a, b in edges:
        way = b[0] - a[0], b[1] - a[1]
        size = way[0] ** 2 + way[1] ** 2
        t = ((p[0] - a[0]) * way[0] + (p[1] - a[1]) * way[1]) / size if size else 0.0
        at = tuple(v + min(max(t, 0.0), 1.0) * w for v, w in zip(a, way, strict=True))
        found.append((math.dist(p, at), at))
    return min(found)


def _beside(ring: Ring, edges: list[tuple[Flat, Flat]], near: float) -> dict[int, Flat]:
    """For each point of `ring` that runs along the edges within `near`, the place beside it."""
    count, found = len(ring), {}
    for i, p in enumerate(ring):
        ways = [
            (b[0] - a[0], b[1] - a[1]) for a, b in ((ring[i - 1], p), (p, ring[(i + 1) % count]))
        ]
        close = [e for e in edges if min(math.dist(p, q) for q in e) <= near + CLOSE_MM]
        there = [
            (a, b)
            for a, b in close
            if any(_against(way, (b[0] - a[0], b[1] - a[1])) for way in ways)
        ]
        away, at = _nearest_on(p, there)
        if away <= near:
            found[i] = at
    # In a rough line single points may turn away; they belong to their neighbours.
    for i in list(found):
        gap, long = [], 0.0
        for k in range(1, count):
            j = (i + k) % count
            long += math.dist(ring[j - 1], ring[j])
            if j in found or long > 2 * CLOSE_MM:
                break
            gap.append(j)
        if j in found and long <= 2 * CLOSE_MM:
            more = {g: _nearest_on(ring[g], edges) for g in gap}
            if all(away <= 2 * near for away, _ in more.values()):
                found |= {g: at for g, (_, at) in more.items()}
    size = math.fsum(math.dist(ring[i], ring[i - 1]) for i in found if (i - 1) % count in found)
    # Two lines that only cross or meet in a point stay as they are.
    return found if size > BESIDE_MM else {}


def _moved(ring: Ring, to: dict[int, Flat]) -> tuple[Ring, list[tuple[Flat, Flat]]]:
    """The ring with these points moved, and the edges between moved points.

    A point just past the end of the moved stretch is left out if the end moved over it, or the
    line would run back on itself.
    """
    count, gone = len(ring), set()
    for i in to:
        for step in (-1, 1):
            j = (i + step) % count
            while j not in to and math.dist(ring[i], ring[j]) <= math.dist(ring[i], to[i]) + 0.5:
                gone.add(j)
                j = (j + step) % count
    edges = [(to[i], to[(i + 1) % count]) for i in to if (i + 1) % count in to]
    return [to.get(i, p) for i, p in enumerate(ring) if i not in gone], edges


def _missed(ring: Ring, i: int) -> float:
    """How far the line misses a point that is left out."""
    a, p, b = ring[i - 1], ring[i], ring[(i + 1) % len(ring)]
    size = math.dist(a, b)
    if size < 1e-6:
        return math.dist(a, p)
    return abs((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])) / size


def thinned(ring: Ring) -> Ring:
    """The line without edges shorter than the gap can follow.

    Of the two ends of such an edge, the one goes that the line misses least, so corners stay. It
    is compared with the line as it was, or the loss would add up in a round corner of many points.
    """
    ring, gone = list(ring), [[] for _ in ring]  # Points left out between each one and the next.

    def missed(i: int) -> float:
        a, b = ring[i - 1], ring[(i + 1) % len(ring)]
        return max(_nearest_on(p, [(a, b)])[0] for p in (*gone[i - 1], ring[i], *gone[i]))

    while len(ring) > 3:
        long, i = min((math.dist(ring[i - 1], p), i) for i, p in enumerate(ring))
        if long >= LEAST_EDGE_MM:
            break
        k = min(((i - 1) % len(ring), i), key=missed)
        gone[k - 1] = [*gone[k - 1], ring[k], *gone[k]]
        del ring[k], gone[k]
    return ring


def as_one(first: Ring, second: Ring, near: float) -> tuple[Ring, Ring, float]:
    """Two lines that run side by side within `near`, joined to one line there, and the distance.

    The panels may leave room between them or overlap. If the joined line would cross itself, both
    stay as they are, and the distance comes back below zero.
    """

    def with_corners(ring: Ring, other: Ring) -> Ring:
        """The line bends exactly where the corners of the other one are, not beside them."""
        found = []
        for a, b in _pairs(ring):
            on_it = set()
            for p, q in _pairs(other):
                if _against((b[0] - a[0], b[1] - a[1]), (q[0] - p[0], q[1] - p[1])):
                    on_it |= {
                        at for d, at in (_nearest_on(v, [(a, b)]) for v in (p, q)) if d <= near
                    }
            on_it = {at for at in on_it if min(math.dist(at, a), math.dist(at, b)) > 1}
            found += [a, *sorted(on_it, key=lambda at: math.dist(a, at))]
        return _close_set(found)

    turned = [area(ring) < 0 for ring in (first, second)]
    one, two = (r[::-1] if t else list(r) for r, t in zip((first, second), turned, strict=True))
    one, two = with_corners(one, two), with_corners(two, one)
    beside = _beside(one, _pairs(two), near)
    if not beside:
        return first, second, 0.0
    apart = max(math.dist(one[i], at) for i, at in beside.items())
    middle = {
        i: tuple((v + w) / 2 for v, w in zip(one[i], at, strict=True)) for i, at in beside.items()
    }
    one, shared = _moved(one, middle)
    two, _ = _moved(two, _beside(two, shared, near))
    one, two = thinned(one), thinned(two)
    if len(unfolded(one)) != len(one) or len(unfolded(two)) != len(two):
        return first, second, -apart
    return (*(r[::-1] if t else r for r, t in zip((one, two), turned, strict=True)), apart)


def strip(first: Ring, second: Ring, most: float) -> float:
    """Widest place of the skin left between two lines where they run side by side within `most`."""
    ring, wide, size = _close_set(first), 0.0, 0.0
    for a, b in zip(ring, ring[1:] + ring[:1], strict=True):
        middle, way = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), (b[0] - a[0], b[1] - a[1])
        long = math.hypot(*way)
        for c, d in zip(second, second[1:] + second[:1], strict=True):
            run = d[0] - c[0], d[1] - c[1]
            far = math.hypot(*run)
            if not long or not far or abs(math.sumprod(way, run)) < 0.95 * long * far:
                continue  # Round a corner the lines are close, but not beside each other.
            along = math.sumprod((middle[0] - c[0], middle[1] - c[1]), run) / far**2
            away = abs((middle[0] - c[0]) * run[1] - (middle[1] - c[1]) * run[0]) / far
            if 0 <= along <= 1 and 0.05 < away < most:
                wide, size = max(wide, away), size + long
                break
    return wide if size > BESIDE_MM else 0.0


def area(ring: Ring) -> float:
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1], strict=True))


def _planned(body: BodyShape, view: str, p: Flat) -> float:
    """Where the outer skin is planned behind a point of a view: half width, or height."""
    traced = body.traced
    x = min(max(p[0], traced.tail + 20), traced.nose - 20)
    if view == "plan":
        return traced.upper(x, min(abs(p[1]), traced.plan(x)))
    found = outlines.side_skin(body, x, p[1])
    return 0.0 if found is None else found


def _name(view: str, p: Flat) -> str:
    return f"{view} {p[0]:.3f} {p[1]:.3f}"


def _skin(body: BodyShape, view: str, p: Flat) -> tuple[float, float, float]:
    """Place of the skin behind a point of a view and its two slopes, as built if known."""
    if (found := body.relief.get(_name(view, p))) is not None:
        return found
    ahead, behind, up, down = (
        _planned(body, view, (p[0] + a, p[1] + b)) for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1))
    )
    return _planned(body, view, p), (ahead - behind) / 2, (up - down) / 2


def on_skin(body: BodyShape, seam: Seam, p: Flat, side: int) -> tuple[float, float, float]:
    return placed(seam, p, skin_at(body, seam, p)[0], side)


def skin_at(body: BodyShape, seam: Seam, p: Flat) -> tuple[float, float, float]:
    """Depth of the skin behind a point of the seam's view, and its two slopes there."""
    return _skin(body, seam.view, p)


def placed(seam: Seam, p: Flat, depth: float, side: int) -> tuple[float, float, float]:
    if seam.view == "plan":  # Drawn on the left; the right part is its mirror image.
        return p[0], -p[1] if side < 0 else p[1], depth
    return p[0], side * depth, p[1]


def _to_one_side(ring: Ring, way: int) -> Ring:
    """A place a little to one side of each point. Along a crease the two sides lean differently."""
    return offset_inward(ring, [way * ASIDE_MM] * len(ring))


def slopes_beside(body: BodyShape, view: str, p: Flat, beside: Flat) -> Flat:
    """Slopes of the skin between a line and a place beside it, also with a crease in between."""
    (depth, *_), (there, along, up) = _skin(body, view, p), _skin(body, view, beside)
    size = math.dist(p, beside)
    x, y = ((b - a) / size for a, b in zip(p, beside, strict=True))
    across, climb = (there - depth) / size, up * x - along * y
    return across * x - climb * y, across * y + climb * x


def _lean(slopes: Flat, way: Flat) -> float:
    """Share of a way along the skin that a view shows, in one direction."""
    along, up = slopes
    size = math.hypot(*way) or 1.0
    slope = min(abs(along * way[0] + up * way[1]) / size, STEEPEST)
    # An edge that itself climbs along the skin is not square to the way across it in the view.
    climb = (up * way[0] - along * way[1]) / size
    return 1 / math.hypot(1, slope / math.hypot(1, min(abs(climb), STEEPEST)))


def _close_set(ring: Ring) -> Ring:
    """The same line with points close enough to follow a skin that turns along a straight piece."""
    found = []
    for a, b in zip(ring, ring[1:] + ring[:1], strict=True):
        count = max(1, math.ceil(math.dist(a, b) / CLOSE_MM))
        found += [
            tuple(p + (q - p) * k / count for p, q in zip(a, b, strict=True)) for k in range(count)
        ]
    return found


def _follows(body: BodyShape, view: str, ring: Ring) -> Ring:
    """The close points of a line, and closer ones where the skin beside it leans differently.

    They come from the planned skin, so that they are the same before and after it was looked at.
    From above the skin hardly leans, and closer points would only give the line small kinks.
    """
    if view != "side":
        return _close_set(ring)
    known: dict[Flat, tuple[float, ...]] = {}

    def leans(p: Flat, run: Flat) -> tuple[float, ...]:
        if p not in known:
            found, here = [], _planned(body, view, p)
            for x, y in ((-run[1], run[0]), (run[1], -run[0])):
                there = _planned(body, view, (p[0] + x * ASIDE_MM, p[1] + y * ASIDE_MM))
                found.append(1 / math.hypot(1, min(abs(there - here) / ASIDE_MM, STEEPEST)))
            known[p] = tuple(found)
        return known[p]

    def between(a: Flat, b: Flat, run: Flat) -> Ring:
        if math.dist(a, b) < 2 * CLOSEST_MM:
            return []
        middle = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        one, two, half = (leans(p, run) for p in (a, b, middle))
        if all(
            max(x, y, z) - min(x, y, z) < TURNS_BY for x, y, z in zip(one, two, half, strict=True)
        ):
            return []
        return [*between(a, middle, run), middle, *between(middle, b, run)]

    found = []
    for a, b in _pairs(_close_set(ring)):
        size = math.dist(a, b)
        found += [a, *between(a, b, ((b[0] - a[0]) / size, (b[1] - a[1]) / size))]
    return found


def _meet(a: Flat, b: Flat, c: Flat, d: Flat) -> Flat | None:
    """Where two straight pieces cross."""
    u, v, w = ((q[0] - p[0], q[1] - p[1]) for p, q in ((a, b), (c, d), (a, c)))
    turn = u[0] * v[1] - u[1] * v[0]
    if abs(turn) < 1e-9:
        return None
    s, t = (w[0] * v[1] - w[1] * v[0]) / turn, (w[0] * u[1] - w[1] * u[0]) / turn
    return (a[0] + s * u[0], a[1] + s * u[1]) if 0 <= s <= 1 and 0 <= t <= 1 else None


def unfolded(ring: Ring) -> Ring:
    """A closed line without the small loops that a tight corner leaves when it is moved inward."""
    ring = list(ring)
    i = 0
    while i < (count := len(ring)):
        for k in range(count - 2, 1, -1):  # The largest loop first.
            j = (i + k) % count
            at = _meet(ring[i], ring[(i + 1) % count], ring[j], ring[(j + 1) % count])
            if at is None:
                continue
            inside = [ring[(i + 1 + n) % count] for n in range(k)]
            outside = [ring[(j + 1 + n) % count] for n in range(count - k)]
            ring = max(([at, *inside], [at, *outside]), key=lambda r: abs(area(r)))
            i = -1
            break
        i += 1
    return [p for n, p in enumerate(ring) if math.dist(p, ring[n - 1]) > 0.01]


def _needed_there(ring: Ring) -> set[Flat]:
    """The points of a line without those on a straight piece from one corner to the next."""
    marks = fair.sharp(ring)
    if not marks:
        return set(ring)
    count, kept = len(ring), {ring[i] for i in marks}
    for a, b in zip(marks, [*marks[1:], marks[0] + count], strict=True):
        run = [ring[i % count] for i in range(a, b + 1)]
        if max(_nearest_on(p, [(run[0], run[-1])])[0] for p in run) > UNEVEN_MM:
            kept |= set(run)
    return kept


def _corner(a: Flat, p: Flat, b: Flat, before: float, after: float) -> Flat:
    """A corner moved inward so that each of its two pieces moves by its own distance."""
    ways = [(-(v[1] - u[1]), v[0] - u[0]) for u, v in ((a, p), (p, b))]
    (m, n), (o, q) = ((x / math.hypot(x, y), y / math.hypot(x, y)) for x, y in ways)
    turn = m * q - n * o
    x, y = (before * q - after * n) / turn, (after * m - before * o) / turn
    # A very sharp corner would move far along its middle.
    share = min(1.0, 2 * max(abs(before), abs(after)) / (math.hypot(x, y) or 1.0))
    return p[0] + share * x, p[1] + share * y


def edge(body: BodyShape, seam: Seam, way: int) -> Ring:
    """One side of the gap round a panel: 1 the panel itself, -1 the opening in the body."""
    ring, more = _with_changes(seam)
    return set_back(body, seam.view, ring, lambda p: way * steps_back(seam, p)[way < 0], more)


def _with_changes(seam: Seam) -> tuple[Ring, set[Flat]]:
    """The line with points close together where an edge moves slowly, and these points."""
    places = [at for near in seam.beside for at, runs_on in near.ends if runs_on]
    if not places:
        return seam.ring, set()
    ring, more = [], set()
    for a, b in _pairs(seam.ring):
        ring.append(a)
        if min(fair.nearest(p, [a, b])[0] for p in places) >= FADE_MM:
            continue
        count = math.ceil(math.dist(a, b) / CHANGE_MM)
        for k in range(1, count):
            p = tuple(v + (w - v) * k / count for v, w in zip(a, b, strict=True))
            if min(math.dist(p, q) for q in places) < FADE_MM + CHANGE_MM:
                ring.append(p)
                more.add(p)
    return ring, more


def meet(one: Seam, other: Seam) -> bool:
    """Whether two panels share a part of their line."""
    close = [p for p in one.ring if outlines.nearest(p, [*other.ring, other.ring[0]])[0] < 0.01]
    return len(close) > 1


def beside(one: Seam, other: Seam, gap: Gap) -> list[Beside]:
    """What `one` needs to know about `other`, or nothing if all gaps there have one width."""
    if one.gap.width == gap.width == other.gap.width or not meet(one, other):
        return []
    line, ends = [*other.ring, other.ring[0]], []
    shared = [outlines.nearest(p, line)[0] < SHARED_MM for p in one.ring]
    corners = [{s.ring[i] for i in fair.sharp(s.ring)} for s in (one, other)]
    for i, p in enumerate(one.ring):
        if shared[i] and not (shared[i - 1] and shared[(i + 1) % len(shared)]):
            turns = [any(math.dist(p, q) < 1.0 for q in found) for found in corners]
            # Two panels with a corner each lie on one line of the body, which has none there.
            ends.append((p, "body" if all(turns) else None if turns[0] else "panel"))
    return [Beside(other.ring, gap, other.gap.width, ends)]


def steps_back(seam: Seam, p: Flat) -> tuple[float, float]:
    """How far the panel and the part opposite step back from their line. Together it is the gap.

    Usually each has half. Where the width changes, an edge that runs on without a corner may not
    jump. It moves slowly, and the other one has what is missing, so the gap keeps its width.
    """
    for near in seam.beside:
        if outlines.nearest(p, [*near.ring, near.ring[0]])[0] < SHARED_MM:
            return near.gap.width / 2, near.gap.width / 2
    width = seam.gap.width
    more = 0.0
    for near in seam.beside:
        for at, runs_on in near.ends:
            t = min(math.dist(p, at) / FADE_MM, 1.0)
            left = 1 - t * t * (3 - 2 * t)
            if runs_on == "panel":
                more += (near.gap.width - width) / 2 * left
            elif runs_on == "body":  # Halfway between both panels at the end of their line.
                more -= (near.own - width) / 4 * left
    return width / 2 + more, width / 2 - more


def gap_at(seam: Seam, p: Flat) -> float:
    """Width of the gap at a place of the line."""
    return math.fsum(steps_back(seam, p))


def counting_at(seam: Seam, p: Flat) -> list[Gap]:
    """The gaps that can count beside the edge of a panel here. Near the end of a line that two
    panels share these are both, because the shortest way over the gap can lead to either part."""
    for near in seam.beside:
        wide = max(near.gap.width, near.own, seam.gap.width)
        if any(math.dist(p, at) < 2 * wide for at, _ in near.ends):
            return [seam.gap, near.gap]
        if outlines.nearest(p, [*near.ring, near.ring[0]])[0] < wide:
            return [near.gap]
    return [seam.gap]


def _towards(p: Flat, q: Flat) -> Flat:
    """A place 1 mm further, or halfway."""
    share = min(0.5, 1.0 / math.dist(p, q))
    return p[0] + share * (q[0] - p[0]), p[1] + share * (q[1] - p[1])


def set_back(
    body: BodyShape,
    view: str,
    ring: Ring,
    distance: float | Callable[[Flat], float],
    keep: Iterable[Flat] = (),
) -> Ring:
    """The line moved inward (or outward, if negative) by a distance along the skin."""
    if area(ring) < 0:
        ring = ring[::-1]
    corners, marks = _needed_there(ring) | set(keep), {ring[i] for i in fair.sharp(ring)}
    ring = _follows(body, view, ring)
    count = len(ring)
    inner = offset_inward(ring, [1.0] * count)
    far = distance if callable(distance) else lambda p: distance
    beside = _to_one_side(ring, 1 if far(ring[0]) > 0 else -1)

    def leans(p: Flat, at: Flat, a: Flat, b: Flat, way: Flat) -> tuple[float, float]:
        """For the piece before a point and the one after it. Only at a corner they differ."""
        if p not in marks:
            return (_lean(at, way),) * 2
        return tuple(_lean(at, (u[1] - v[1], v[0] - u[0])) for u, v in ((a, p), (p, b)))

    found = [
        leans(
            p,
            slopes_beside(body, view, p, beside[i]),
            ring[i - 1],
            ring[(i + 1) % count],
            (q[0] - p[0], q[1] - p[1]),
        )
        for i, (p, q) in enumerate(zip(ring, inner, strict=True))
    ]
    moved = []
    for i, p in enumerate(ring):
        a, b = ring[i - 1], ring[(i + 1) % count]
        (before, after), last, following = found[i], found[i - 1][1], found[(i + 1) % count][0]
        # A gap in the skin turns gently also where the skin has an edge.
        if p in marks:  # Its two sides can lie at gaps of different widths.
            one, two = (far(_towards(p, q)) for q in (a, b))
            moved.append(
                _corner(a, p, b, one * (last + 3 * before) / 4, two * (3 * after + following) / 4)
            )
        else:
            moved += offset_inward([a, p, b], [0, far(p) * (last + 2 * before + following) / 4, 0])[
                1:2
            ]
    # A point between two others that a straight line gives as well only costs faces.
    kept = []
    for i, p in enumerate(moved):
        a, b = kept[-1] if kept else moved[i - 1], moved[(i + 1) % count]
        size = math.dist(a, b)
        off = abs((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])) / size
        if ring[i] in corners or off > UNEVEN_MM:
            kept.append(p)
    ring = unfolded(kept)
    while len(ring) > MOST_POINTS:
        del ring[min(range(len(ring)), key=lambda k: _missed(ring, k))]
    return ring


def normal(body: BodyShape, seam: Seam, p: Flat, side: int) -> tuple[float, float, float]:
    """Outward from the skin at one place."""
    _, *along = _skin(body, seam.view, p)
    # Square to the skin, so a slope counts against the way it rises.
    a, b = (-min(max(v, -STEEPEST), STEEPEST) for v in along)
    size = math.hypot(a, b, 1)
    if seam.view == "plan":
        return a / size, (-b if side < 0 else b) / size, 1 / size
    return a / size, side / size, b / size


def inward(body: BodyShape, seam: Seam, side: int) -> list[float]:
    """The way from the skin into the vehicle, as the mean over the panel."""
    middle = [math.fsum(p[i] for p in seam.ring) / len(seam.ring) for i in (0, 1)]
    spots = [
        tuple(m + (v - m) * share for v, m in zip(p, middle, strict=True))
        for p in seam.ring
        for share in (0.3, 0.6, 0.9)
    ]
    found = [normal(body, seam, p, side) for p in spots]
    mean = [math.fsum(n[i] for n in found) for i in range(3)]
    if len(seam.sides) == 1:
        mean[1] = 0.0
    size = math.hypot(*mean)
    return [-v / size for v in mean]


def sheet_way(body: BodyShape, seam: Seam, side: int) -> tuple[list[float], float]:
    """The way in which the skin is moved for the inner side of a sheet of 1, and how far.

    A copy moved one way lies nearer to the skin where that leans. This way has the smallest
    largest lean to any place of the panel, and the length has as much too little there as it has
    too much where the skin looks straight along it.
    """
    ring = _close_set(seam.ring)
    middle = [math.fsum(p[i] for p in ring) / len(ring) for i in (0, 1)]
    normals = [
        normal(body, seam, tuple(m + (v - m) * share for v, m in zip(p, middle, strict=True)), side)
        for p in ring
        for share in (0.3, 0.6, 0.9, 1.0)
    ]
    out = [-v for v in inward(body, seam, side)]
    # Always a little towards the place that leans most; the steps get shorter.
    for step in range(2, 2000):
        far = min(normals, key=lambda n: math.sumprod(n, out))
        out = [a + (b - a) / step for a, b in zip(out, far, strict=True)]
        if len(seam.sides) == 1:
            out[1] = 0.0
        out = [v / math.hypot(*out) for v in out]
    least = min(math.sumprod(n, out) for n in normals)
    return [-v for v in out], 2 / (1 + least)


def thinnest(body: BodyShape, seam: Seam, side: int) -> float:
    """Share of the sheet that is left where the skin leans most against the way it was moved."""
    way, far = sheet_way(body, seam, side)
    return min(-far * math.sumprod(way, normal(body, seam, p, side)) for p in seam.ring)


def skin_steps(inputs: Inputs, body: BodyShape) -> tuple[list[dict], str]:
    """The outer skin with its pressed lines, and the ID of its last step."""
    extra, last = accents.recipe_steps(inputs, body, "skin")
    return [*outlines.volumes(body.traced, "skin"), *extra], last


def recipe_steps(inputs: Inputs, body: BodyShape, seam: Seam, side: int) -> list[dict]:
    """One panel: the skin inside its line, less everything deeper than the sheet."""
    traced = body.traced
    if seam.touching:
        ring = set_back(body, seam.view, seam.ring, 0.0)
        sheet = inputs.assume("wall_thickness", WALL, "The same wall as the body beside it")
    else:
        ring = edge(body, seam, 1)
        if seam.gap.rule is None:
            inputs.assume("panel_gap", seam.gap.width, "Between two parts, measured along the skin")
        else:
            inputs.used["panel_gap"] = seam.gap.width
        sheet = inputs.assume(
            "sheet_thickness", SHEET_MM, "Outer sheet of a panel, without its edges"
        )
    made, skin = skin_steps(inputs, body)
    # A copy of the skin moved inward has every line of it and can never stand out through it,
    # which a second loft with other sections does.
    way, more = (inward(body, seam, side), 1.0) if seam.touching else sheet_way(body, seam, side)
    made += [steps.moved("deeper", skin, [sheet * more * v for v in way])]
    far = traced.half + 100
    # From above only the upper skin belongs to the panel, not the underside of the vehicle.
    low = min(_skin(body, seam.view, p)[0] for p in ring) - 2 * WALL if seam.view == "plan" else 0.0

    def tool(name: str, line: Ring) -> dict:
        if seam.view == "plan":
            if side < 0:
                line = [(x, -y) for x, y in reversed(line)]
            return steps.along_z(name, steps.smooth(line), low, traced.high + 100)
        return steps.smooth_y(name, line, *sorted((side * MIDDLE_MM, side * far)))

    seam_tool = tool("seam", ring)
    if not seam.touching and (ways := square.Ways(body, seam, side)).needed():
        seam_tool, share = square.tool("seam", ways, ring, 5 * sheet)
        if share < 1:
            inputs.assume(
                "edge_square_to_skin",
                share,
                "Square to the skin its edges would cross each other, so they follow only this "
                "share of the way there and the gap is narrower inside than at the skin",
            )
    made += [
        seam_tool,
        steps.combine("intersect", "field", skin, ["seam"]),
        steps.combine("cut", "sheet", "field", ["deeper"]),
    ]
    holes = [tool(name, line) for name, line in seam.windows.items()]
    if seam.view == "side":
        for name, (x, z, radius) in body.arches.items():
            if outlines.clearance((x, z), ring) < radius:
                holes.append(
                    steps.axle_cylinder(
                        f"arch-{name}", x, z, radius, *sorted((side * MIDDLE_MM, side * far))
                    )
                )
    if holes:
        made += [*holes, steps.combine("cut", "panel", "sheet", [h["id"] for h in holes])]
    return made


def door_way(body: BodyShape, side: int) -> list[float]:
    """The way into the vehicle, one for all doors of a side, so that their steps are level."""
    seams = [s for s in body.seams if s.view == "side"]
    total = [math.fsum(v) for v in zip(*(inward(body, s, side) for s in seams), strict=True)]
    return [v / math.hypot(*total) for v in total]


def jamb_steps(inputs: Inputs, body: BodyShape, skin: str) -> tuple[list[dict], list[str]]:
    """The step round each door opening, and the IDs of what has to be cut from the body.

    Up to the line of the door only the outer part of the wall is cut away. Inside it a flange
    stays, which the door closes against, so a pillar between two doors has a step to each. Two
    doors with one line between them get one step: two tools would lie in each other along it.
    """
    made, cutters = [], []
    seams = [s for s in body.seams if s.view == "side"]
    if not seams:
        return made, cutters
    deep = inputs.assume("door_step", STEP_MM, "Room behind the edge of a door for its inner part")
    inputs.assume("door_flange", FLANGE_MM, "Width of the flange round a door opening")
    ways = {side: [deep * v for v in door_way(body, side)] for side in (1, -1)}
    fields = [([s], edge(body, s, -1)) for s in seams]
    for group, ring in square.joined(fields):
        for side in (1, -1):
            part = f"doors-{'left' if side > 0 else 'right'}"
            if len(group) == 1:
                part = group[0].part(side)
            name, way = f"step-{part}", ways[side]
            along = square.Together([square.Ways(body, s, side) for s in group])
            field_, _ = square.tool(f"{name}-field", along, ring, 2 * WALL)
            made += [
                field_,
                steps.moved(f"{name}-floor", skin, way),
                steps.combine("cut", name, f"{name}-field", [f"{name}-floor"]),
            ]
            cutters.append(name)
    return made, cutters


def through(body: BodyShape, seam: Seam) -> Ring:
    """The hole inside the flange of a door opening, seen from the side.

    The flange lies deep in the wall. Where the skin leans, it is further down there than at the
    skin, and a hole cut straight across the vehicle has to leave that much more.
    """
    ring = _close_set(seam.ring if area(seam.ring) > 0 else seam.ring[::-1])
    count = len(ring)
    ways = []  # Of each piece from one point to the next.
    for p, q in zip(ring, ring[1:] + ring[:1], strict=True):
        ways.append((-(q[1] - p[1]) / math.dist(p, q), (q[0] - p[0]) / math.dist(p, q)))
    bends = [i for i in range(count) if math.sumprod(ways[i - 1], ways[i]) < CORNER]
    if not bends:
        bends = [0]
    line = []
    # Each side between two corners is moved on its own. Where two sides cross is the new corner.
    for start, end in zip(bends, [*bends[1:], bends[0] + count], strict=True):
        side = []
        for i in range(start, end + 1):
            before, after = ways[max(i - 1, start) % count], ways[min(i, end - 1) % count]
            way = [u + v for u, v in zip(before, after, strict=True)]
            way = [v / math.hypot(*way) for v in way]
            at = ring[i % count]
            out = normal(body, seam, at, 1)
            down = -(out[0] * way[0] + out[2] * way[1])
            wide = FLANGE_MM * _lean(_skin(body, "side", at)[1:], way) + WALL * max(down, 0.0)
            side.append((at, way, wide))
        # Even along the side, because the skin can turn sharply at one place.
        last = len(side) - 1
        for i, (at, way, _) in enumerate(side):
            near = [side[min(max(i + n, 0), last)][2] for n in range(-2, 3)]
            wide = math.fsum(near) / len(near)
            line.append((at[0] + way[0] * wide, at[1] + way[1] * wide))
    return _needed(thinned(unfolded(line)))


def _needed(ring: Ring) -> Ring:
    """The line without points that a straight piece gives as well."""
    kept: Ring = []
    for i, p in enumerate(ring):
        a, b = kept[-1] if kept else ring[i - 1], ring[(i + 1) % len(ring)]
        off = abs((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])) / math.dist(a, b)
        if off > 0.3:
            kept.append(p)
    return kept


def flange_places(body: BodyShape, seam: Seam) -> dict[str, tuple]:
    """Rays from outside through the middle of the flange round a door opening, left side.

    They run the way that the step is moved in, so that its depth is read off along them.
    """
    doors = {f"opening-{s.name}": s for s in body.seams if s.view == "side"}
    holes = [
        through(body, doors[c.name]) if c.name in doors else c.ring
        for c in body.cuts
        if c.view == "side"
    ]
    found, out = {}, tuple(-v for v in door_way(body, 1))
    for i, p in enumerate(_close_set(unfolded(set_back(body, "side", seam.ring, FLANGE_MM / 2)))):
        if any(outlines.clearance(p, hole) < FLANGE_MM / 6 for hole in holes):
            continue
        if any(math.dist(p, (x, z)) < r + FLANGE_MM for x, z, r in body.arches.values()):
            continue
        found[f"flange {seam.name} {i}"] = on_skin(body, seam, p, 1), out
    return found


def places(body: BodyShape, seam: Seam, side: int) -> dict[str, tuple]:
    """Points on the skin along the line of a panel, where nothing else cuts its edge away."""
    if seam.touching:
        return {f"{i}": (on_skin(body, seam, p, side), p) for i, p in enumerate(seam.touching)}
    spots, ring = {}, seam.ring
    size = sum(math.dist(a, b) for a, b in zip(ring, ring[1:] + ring[:1], strict=True))
    for i, (a, b) in enumerate(zip(ring, ring[1:] + ring[:1], strict=True)):
        count = max(1, round(24 * math.dist(a, b) / size))
        for t in spread(0, 1, 1, count + 2, count + 2)[1:-1]:
            spots[f"{i}-{t:.2f}"] = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
    for i, p in enumerate(ring):
        before, after = ring[i - 1], ring[(i + 1) % len(ring)]
        ways = [(q[0] - p[0], q[1] - p[1]) for q in (before, after)]
        sizes = [math.hypot(*w) for w in ways]
        if -math.sumprod(*ways) / math.prod(sizes) < CORNER:
            for name, way, long in zip("ab", ways, sizes, strict=True):
                near = min(CORNER_MM, long / 2) / long
                spots[f"corner-{i}{name}"] = p[0] + way[0] * near, p[1] + way[1] * near
    arches = body.arches.values() if seam.view == "side" else ()
    found = {}
    for name, p in spots.items():
        if any(math.dist(p, (x, z)) < r + 2 * seam.gap.width for x, z, r in arches):
            continue
        if any(outlines.clearance(p, w) < 2 * seam.gap.width for w in seam.windows.values()):
            continue
        found[name] = on_skin(body, seam, p, side), p
    return found


def known(body: BodyShape, seam: Seam) -> Ring:
    """The points of a line where the built skin gets known, the same for everyone who asks."""
    ring, _ = _with_changes(seam)
    return _follows(body, seam.view, ring if area(ring) > 0 else ring[::-1])


def looked_at(body: BodyShape, seam: Seam) -> dict[str, list]:
    """Places where the built skin must be known: along the line, and where gaps are measured."""
    ring = known(body, seam)
    spots = [
        *ring,
        *_to_one_side(ring, 1),
        *_to_one_side(ring, -1),
        *(flat for _, flat in places(body, seam, 1).values()),
    ]
    return {_name(seam.view, p): [seam.view, list(p)] for p in spots}
