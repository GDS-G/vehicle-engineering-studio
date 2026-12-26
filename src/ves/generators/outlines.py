"""Body from traced outlines: a side volume and a width volume, and what both have in common.

The side volume is the traced side outline, lofted across the vehicle. It makes nose, hood,
windshield, roof and tail. The width volume is the front section, scaled along the vehicle by the
plan outline. It makes the sides. A view that is missing is replaced by an assumption.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import cached_property
from itertools import accumulate

from ves.generators import fair, panels, square, steps
from ves.generators.blueprint import FEATURE_LINES, Blueprint, Outline
from ves.generators.body_shape import (
    ARCH_MM,
    SHAPE,
    WALL,
    BodyShape,
    Gap,
    Line,
    section_curve,
)
from ves.generators.curves import (
    Curve,
    Knot,
    built_line,
    corners,
    interpolate,
    offset_inward,
    spline,
    spread,
    through,
)
from ves.generators.inputs import Inputs, MissingInput
from ves.generators.ruled import role
from ves.outline import ACROSS_MM, PARTS, chords, crossing, curve, half_widths

Flat = tuple[float, float]
Place = tuple[float, float, float]
PILLAR_REACH = 400.0  # A side opening further behind the glass leaves more than a pillar.
CUT_MARGIN = 45.0  # Nothing is measured this close to an opening.
BESIDE_MM = 35.0  # Beside a window the skin is looked at this far from the side of the body.
CUT_EDGE = 12.0  # Places on a traced outline may lie closer to it.
STRETCH = 20.0  # Of the outline, for finding its height at a place.
TURN = 1.8  # Slope of the plan outline at which nose and tail hand over to the sides.
PLANNED = "planned width"  # Compared like an outline. No slug has a space.
OUTLINE_CLOSE_MM = 10.0  # The body and its drawings may be this far apart.
MOST_OPENING_POINTS = 120
OUTSIDE = "an outline that lies on the body"
# The curve through the chosen points stays this close to the traced ones. An outline that then
# still needs too many points gets the next tolerance, which changes it only where it is uneven.
RUN_TOLERANCES = (1.0, 1.5, 2.0, 3.0, 4.0)
HALF_OFF_MM = 1.0  # A half that ends further from the centre than this is worth a look.
STATIONS = 32  # As many as a recipe allows; even ones, because uneven ones make a loft bulge.
SKIN_SLICES = 17  # Of the side volume. The roof's curve needs all of them, so they never change.
ROOM_SLICES = (17, 13, 9)  # The cavity gets as many as the points allow.
SIDE_POINTS = 2200  # Of skin and cavity together. The whole recipe may hold 4096.
MOST_POINTS = 3250  # Of skin and cavity with their width sections. The rest is for the openings.
SLICE_ENDS = 10  # Points that a slice needs besides those of the outline.
SPARE_POINTS = 12  # Of a slice, kept for `_followed`. Without them a hood sank by 10 mm.
HEIGHTS = 14
SHARE_ERROR = 1e-12
UNDERSIDE = 0.35  # The underside always ends below this share of the height.
FRONT_SHARE = 0.9  # Stations at least this wide, against the widest, follow the front view.
LEAN = 0.5  # The cavity leaves the body no flatter than this, or its lip meets the frame.
FLAT = 0.577  # Slope of 30 degrees.
UNDERSIDE_STEP = 40.0  # The underside also ends where the outline rises steeply by more than this.
SILL_SLOPE = 0.25  # Seen from the front, a line that rises less than this per mm is the underside.
BESIDE = 45.0  # Both volumes reach this far past the body.
SNAP = 300.0  # A window line moves to a corner of the outline within this distance.
END_BLEND = 700.0  # The rounding of the nose and tail fades out over at least this length.
CROWN_MM = 60.0  # Hood and trunk fall this far to the side when no section shows them,
DECK = 0.92  # measured at this share of the largest half width.
PILLAR_BLEND = 150.0  # Height over which the width passes from the lower body to the pillars.
HOLLOW_OVER = 400.0  # Build rule S10 lays straight lines of at most this length on the skin,
HOLLOW_MM = 3.0  # and the skin may lie this deep below them.
GAP_MM = 300.0  # Between traced points further apart, the smooth line is compared
SAG_MM = 20.0  # with the straight one, and a larger difference is named.
CLICKED_MM = 75.0  # Points further apart than this on average were clicked by a person.
CLOSE_MM = 20.0  # Between the points that then stand for the line of the drawing window.
STRAY_MM = 3.0  # Beside the centre plane the side line gets more points until it is this close.
PAST_MM = 2.0
DIP_MM = 5.0  # The underside may sink this far below two clicked points between them.


def _smooth(t: float) -> float:
    t = min(max(t, 0.0), 1.0)
    return t * t * (3 - 2 * t)


def _runs(ring: list[Flat], marks: list[int]) -> list[list[Flat]]:
    """The ring from corner to corner. A ring needs at least two runs."""
    marks = sorted(set(marks))
    if len(marks) < 2:
        far = min(range(len(ring)), key=lambda i: ring[i][0] + ring[i][1])
        near = max(range(len(ring)), key=lambda i: ring[i][0] - ring[i][1])
        marks = sorted({*marks, far, near})
    found = []
    for a, b in zip(marks, [*marks[1:], marks[0] + len(ring)], strict=True):
        found.append([ring[i % len(ring)] for i in range(a, b + 1)])
    return found


def _shares(points: list[Flat]) -> list[float]:
    """Where each point lies on the line through all of them, from 0 to 1."""
    at = [0.0]
    for a, b in zip(points, points[1:], strict=False):
        at.append(at[-1] + math.dist(a, b))
    return [a / at[-1] for a in at]


def _even(run: list[Flat], count: int) -> list[Flat]:
    """Points at even distances along a run, ends included."""
    line = chords(run)
    at = [0.0]
    for a, b in zip(line, line[1:], strict=False):
        at.append(at[-1] + math.dist(a, b))
    wanted = [at[-1] * i / (count - 1) for i in range(count)]
    inner = [tuple(interpolate(at, [p[k] for p in line], w) for k in (0, 1)) for w in wanted[1:-1]]
    return [run[0], *inner, run[-1]]


def _far(run: list[Flat], line: list[Flat]) -> tuple[float, int]:
    """The traced point farthest from a line of close-set points: distance and index."""
    worst = (0.0, 0)
    for i, (x, z) in enumerate(run):
        best = math.inf
        for (ax, az), (bx, bz) in zip(line, line[1:], strict=False):
            dx, dz = bx - ax, bz - az
            size = dx * dx + dz * dz
            t = min(max(((x - ax) * dx + (z - az) * dz) / size, 0), 1) if size else 0
            best = min(best, math.hypot(x - ax - t * dx, z - az - t * dz))
        worst = max(worst, (best, i))
    return worst


def _few(run: list[Flat], tolerance: float) -> list[list[Flat]]:
    """As few even points as follow the run; many points make the kernel very slow.

    A run that still strays has a bend too slight to count as a corner. It is split there.
    """
    for count in (3, 4, 5, 7, 9):
        points = _even(run, count)
        away, at = _far(run, built_line(points))
        if away <= tolerance:
            return [points]
    if not 1 < at < len(run) - 2:
        at = len(run) // 2
    if len(run) < 7:
        return [run]
    return _few(run[: at + 1], tolerance) + _few(run[at:], tolerance)


@dataclass(frozen=True)
class Wall:
    """One traced section, split into the side of the body and the roof above it."""

    x: float
    widest: float
    reach: float  # Height up to which the section shows the side.
    width: Curve  # Height to half width, as a share of the widest place.
    drop: float  # How far the roof falls from the centre to its edge.
    edge: float  # Half width of the roof at that edge.
    steep: float  # Slope at that edge. The fall runs straight on past it.
    roof: Curve  # Distance from the centre to the fall, up to that edge.
    bulge: float  # Height of the widest place.
    share: float = 1.0  # Width of the body at this station, as a share of the section's own.

    def half(self, z: float) -> float:
        """Half width as drawn."""
        return self.width(z) * self.widest

    def fall(self, y: float) -> float:
        y = y / self.share
        return self.roof(abs(y)) + self.steep * max(abs(y) - self.edge, 0.0)


def side_from(line: list[Flat]) -> int:
    """Where a line seen from the front or rear leaves the underside and becomes the side.

    Such a view is often drawn closed along the bottom, from the centre plane outward. That run is
    no side: read as one it says that the body comes to a point at the bottom. The side begins at
    the lower outer corner, which is the place furthest out and down when a rise of SILL_SLOPE
    counts as level. A line that begins at the sill begins there.
    """
    widest = max(range(len(line)), key=lambda i: line[i][0])
    low = min(z for _, z in line[: widest + 1])
    return max(range(widest + 1), key=lambda i: line[i][0] - (line[i][1] - low) / SILL_SLOPE)


def wall(points: list[Flat], x: float, rail: Flat | None = None) -> Wall:
    """`rail` is the edge of the roof. Without it the roof starts where the line turns inward."""
    line = [points[0]]
    for p in points[1:]:
        if math.dist(p, line[-1]) > 1:
            line.append(p)
    widest = max(range(len(line)), key=lambda i: line[i][0])
    end = len(line) - 1
    for i in range(widest, len(line) - 1):
        (y0, z0), (y1, z1) = line[i], line[i + 1]
        if z1 - z0 < y0 - y1:
            end = max(i, 1)
            break
    if rail is not None:
        end = min(range(len(line)), key=lambda i: math.dist(line[i], rail))
    # Of several half widths at one height only the largest shows from outside.
    side: list[Flat] = []
    for y, z in line[: end + 1]:
        if not side or z > side[-1][1] + 0.5:
            side.append((y, z))
        elif y > side[-1][0] and z > side[-1][1] - 0.5:
            side[-1] = (y, side[-1][1])
    size = line[widest][0]
    zs, ys = [z for _, z in side], [y / size for y, _ in side]
    low = next((i for i, z in enumerate(zs) if z >= zs[-1] - 100), 0)
    low = min(low, len(zs) - 2)
    slope = (ys[-1] - ys[low]) / (zs[-1] - zs[low])
    slope = min(max(slope, -0.5 / size), 0.0)

    def width(z: float) -> float:
        if z > zs[-1]:
            return max(ys[-1] + slope * (z - zs[-1]), 0.2)
        return interpolate(zs, ys, z)

    roof, (edge, edge_z) = line[end:], line[end]
    # Hung from its highest place, which a shaky hand does not always put into the middle.
    top = max(z for _, z in roof)
    drop = max(top - edge_z, 2.0)
    falls = {y: top - z for y, z in roof if y < edge} | {0.0: 0.0, edge: drop}
    out = sorted(falls)
    down = [falls[y] for y in out]
    near = 0.9 * edge
    steep = min((drop - interpolate(out, down, near)) / (edge - near), 0.8)
    return Wall(
        x,
        size,
        zs[-1],
        width,
        drop,
        edge,
        steep,
        lambda y: interpolate(out, down, y),
        line[widest][1],
    )


def _heights(traced: Traced) -> list[float]:
    """A few heights through which a spline follows every section, closest where they bend."""
    low, high = traced.low - 100, traced.high + 100
    chosen, tries = spread(low, high, 1, 6, 6), spread(low, high, 10, 2, 400)
    wanted = {}
    # Between the drawn sections the shapes blend, and beside a windshield they bend elsewhere.
    for x in sorted({w.x for w in traced.walls} | set(traced.xs)):
        if traced.tail < x < traced.nose:
            # Above hood, glass and roof there is no body, so only the shape below them counts.
            widths = {z: traced.wanted(x, z) for z in tries if z < traced.top(x) + 30}
            wanted[x] = {z: y for z, y in widths.items() if z < traced.upper(x, y) + 30}
    while len(chosen) < HEIGHTS:
        off = {}
        for x, widths in wanted.items():
            curve = spline(chosen, [traced.wanted(x, z) for z in chosen])
            for z, width in widths.items():
                if min(abs(z - c) for c in chosen) >= 30:
                    off[z] = max(off.get(z, 0.0), abs(width - curve(z)))
        chosen = sorted([*chosen, max(off, key=off.get)])
    return chosen


class NoSection(MissingInput):
    """The widths at one station give no outline that the kernel can loft. `traced` is the body."""

    def __init__(self, traced: Traced):
        super().__init__("body", ["a section outline without sharp bends"])
        self.traced = traced


@dataclass(frozen=True)
class Traced:
    """The two volumes as functions, for the recipe and for the checks alike."""

    ring: list[Flat]  # The side outline as traced.
    runs: list[list[Flat]]  # The points used from it, from corner to corner.
    fine: list[list[Flat]]  # Close-set points on the curves through those.
    derived: list[Flat]  # Corners that were found, not marked in the file.
    marked: list[Flat]
    nose: float
    tail: float
    low: float
    high: float
    heights: list[float]  # Of the points of each width section.
    xs: list[float]  # Stations of the width sections.
    half: float
    plan: Curve  # Half width at the widest place of each station.
    walls: list[Wall]
    belt: float
    setbacks: tuple[Curve, Curve]  # How far nose and tail fall back at each half width.
    face: Wall | None = None  # Half width of the whole body, as seen from the front.
    scale: float = 1.0  # Of all widths, because a curve through a few heights misses the widest.
    flat: float = FLAT  # The open underside runs flatter than this slope.
    rises: float = 1.0  # How far up the underside may reach, as a share of the usual limits.
    _levels: dict[float, Curve] = field(default_factory=dict)
    # Answers of `upper` and `side_skin`. The panel lines ask for the same places again and again.
    _uppers: dict[Flat, float] = field(default_factory=dict, init=False, repr=False, compare=False)
    _sides: dict[Flat, float] = field(default_factory=dict, init=False, repr=False, compare=False)

    @property
    def floor_line(self) -> float:
        """The outline below this height is the open underside."""
        return self.low + 0.06 * (self.high - self.low)

    @cached_property
    def _underside(self) -> list[tuple[Flat, float]]:
        """Rear and front end of the open underside, followed along the outline from its bottom.

        As long as the line runs flatter than 30 degrees, it is underside and not yet nose or tail,
        also where it rises towards the bumper. A small step in it does not end it. The second
        value says how far the outline runs along x per mm of height just above that end.
        """
        line = [p for run in self.fine for p in run[:-1]]
        lowest = min(range(len(line)), key=lambda i: line[i][1])
        limit, ends = self.low + self.rises * UNDERSIDE * (self.high - self.low), []
        for step in (1, -1):
            way = [line[(lowest + step * i) % len(line)] for i in range(len(line))]
            end = 0
            for i in range(1, len(way)):
                (x0, z0), (x, z) = way[i - 1], way[i]
                if z > limit or z - way[end][1] > self.rises * UNDERSIDE_STEP:
                    break
                if abs(z - z0) < self.flat * abs(x - x0):
                    end = i
            after = next(p for p in way[end + 1 :] if math.dist(p, way[end]) >= 10)
            rise = after[1] - way[end][1]
            lean = (after[0] - way[end][0]) / rise if rise > 0 else 0.0
            ends.append((way[end], min(max(lean, -LEAN), LEAN)))
        return sorted(ends)

    def under(self, p: Flat) -> bool:
        """Whether a point of the outline belongs to the open underside."""
        return p[1] < self.floor_line or self._flat(p)

    def _flat(self, p: Flat) -> bool:
        (rear, _), (front, _) = (end for end, _ in self._underside)
        return rear <= p[0] <= front and p[1] < self.bottom(p[0]) + 2

    def ends_at(self, y: float, z: float) -> tuple[float, float]:
        """How far the open underside leaves room to the rear and to the front at one height."""
        found = []
        for ((x, high), _), setback, sign in zip(
            self._underside, self.setbacks[::-1], (1, -1), strict=True
        ):
            back = setback(y) + WALL + LEAN * max(high - z, 0.0)
            found.append(x + sign * back if z < high + WALL else -sign * math.inf)
        return found[0], found[1]

    def rear_room(self, y: float, low: float, high: float) -> float:
        """Where the room inside begins at the rear, for a part from the middle out to y."""
        heights = [low + (high - low) * i / 5 for i in range(6)]
        return max(self.rear(z) for z in heights) + self.setbacks[1](y) + 1.5 * WALL

    def front_room(self, y: float, low: float, high: float) -> float:
        heights = [low + (high - low) * i / 5 for i in range(6)]
        return min(self.front(z) for z in heights) - self.setbacks[0](y) - 1.5 * WALL

    @cached_property
    def _pieces(self) -> dict[int, list[tuple[Flat, Flat]]]:
        """Pieces of the outline by the stretch of the car they reach, to find them quickly."""
        found: dict[int, list[tuple[Flat, Flat]]] = {}
        for run in self.fine:
            for a, b in zip(run, run[1:], strict=False):
                first, last = sorted((math.floor(a[0] / STRETCH), math.floor(b[0] / STRETCH)))
                for key in range(first, last + 1):
                    found.setdefault(key, []).append((a, b))
        return found

    def _heights(self, x: float) -> tuple[float, float]:
        x = min(max(x, self.tail + 5), self.nose - 5)
        found = [
            z0 + (z1 - z0) * ((x - x0) / (x1 - x0)) if x1 != x0 else z0
            for (x0, z0), (x1, z1) in self._pieces[math.floor(x / STRETCH)]
            if min(x0, x1) <= x <= max(x0, x1)
        ]
        return min(found), max(found)

    def bottom(self, x: float) -> float:
        return self._heights(x)[0]

    def top(self, x: float) -> float:
        return self._heights(x)[1]

    def front(self, z: float) -> float:
        """Foremost place of the outline at one height."""
        return self._ends(z)[1]

    def rear(self, z: float) -> float:
        return self._ends(z)[0]

    def _ends(self, z: float) -> tuple[float, float]:
        found = [
            x0 + (x1 - x0) * ((z - z0) / (z1 - z0))
            for run in self.fine
            for (x0, z0), (x1, z1) in zip(run, run[1:], strict=False)
            if z0 != z1 and min(z0, z1) <= z <= max(z0, z1)
        ]
        return min(found), max(found)

    @cached_property
    def _kinds(self) -> tuple[list[Wall], list[Wall], list[Wall]]:
        """Sections through the roof, and the lower ones ahead of them and behind them."""
        highest = max(w.reach for w in self.walls)
        level = min(self.belt + (highest - self.belt) / 2, highest)
        roofs = [w for w in self.walls if w.reach >= level]
        low = [w for w in self.walls if w.reach < level]
        middle = math.fsum(w.x for w in roofs) / len(roofs)
        return roofs, [w for w in low if w.x > middle], [w for w in low if w.x <= middle]

    def _mix(self, walls: list[Wall], x: float, value) -> float:
        """A section's value, blended smoothly between the stations of the sections."""
        i = bisect_right([w.x for w in walls], x) - 1
        if i < 0 or i == len(walls) - 1:
            return value(walls[max(i, 0)])
        share = _smooth((x - walls[i].x) / (walls[i + 1].x - walls[i].x))
        return value(walls[i]) * (1 - share) + value(walls[i + 1]) * share

    def _roof(self, x: float) -> float:
        """1 where the outline is as high as the roof, 0 where it is no higher than the belt."""
        middle = min(self._kinds[0], key=lambda w: abs(w.x - x)).x
        above = max(self.top(middle) - self.belt, 1.0)
        return min(max((self.top(x) - self.belt) / above, 0.0), 1.0)

    def wanted(self, x: float, z: float) -> float:
        """Half width from the outlines, so that the body fills the front view and stays in it."""
        own = self._sections(x, z)
        if self.face is None:
            return own
        widest, factor = self._factor(z)
        # Only what makes up the front view changes; a narrower station keeps its width.
        least = min(FRONT_SHARE, factor - 0.1)
        near = _smooth((own / widest - least) / (1 - least))
        return own * (1 + (factor - 1) * near)

    def _factor(self, z: float) -> Flat:
        """Widest place of the sections at a height, and its share of the front view."""
        levels, widths, factors = self._factors
        return interpolate(levels, widths, z), interpolate(levels, factors, z)

    @cached_property
    def _factors(self) -> tuple[list[float], list[float], list[float]]:
        low, high = self.low, self.face.reach
        levels = [low + (high - low) * i / 60 for i in range(61)]
        widths = []
        for z in levels:
            there = [x for x in self.xs if self.tail <= x <= self.nose and self.top(x) > z]
            widths.append(max(self._sections(x, z) for x in there or self.xs))
        # Below the first drawn place and above the edge of the roof the view shows no width.
        factors = [self.face.half(z) / w for z, w in zip(levels, widths, strict=True)]
        return levels, widths, [min(max(f, 0.7), 1.4) for f in factors]

    def furthest_from_front(self) -> Place:
        """Height at which the front view is furthest from the other drawings, and both widths."""
        levels, widths, _ = self._factors
        drawn = [self.face.half(z) for z in levels]
        i = max(range(len(levels)), key=lambda i: abs(drawn[i] - widths[i]))
        return levels[i], drawn[i], widths[i]

    @cached_property
    def _widest_so_far(self) -> tuple[list[float], list[float], list[float]]:
        """The widest place of the plan from the tail up to each station, and from the nose."""
        xs = [self.tail + (self.nose - self.tail) * i / 200 for i in range(201)]
        plan = [self.plan(x) for x in xs]
        return xs, list(accumulate(plan, max)), list(accumulate(reversed(plan), max))[::-1]

    def _without_waist(self, x: float) -> float:
        """Half width of the plan, where a place between two wider ones counts as wide as they."""
        xs, behind, ahead = self._widest_so_far
        return min(interpolate(xs, behind, x), interpolate(xs, ahead, x))

    def _deck_bend(self, w: Wall, x: float) -> float:
        """Height at which the side has bent in to hood or trunk, at any station.

        It lies as much higher than in the section as the vehicle is taller. Above the belt the
        pillars begin, and a section through hood or trunk says nothing there.
        """
        return max(min(w.reach + self.top(x) - self.top(w.x), self.belt), w.reach)

    def _beside_deck(self, w: Wall, roof: Wall, x: float, z: float) -> float:
        """Width of a section through hood or trunk at another station, as a share of its widest.

        The side bends in to the hood just below it. Where the vehicle is taller, that bend lies
        higher too, and beside the cabin there is none. At the old height it would run on as a
        groove along the side.
        """
        bend = self._deck_bend(w, x)
        if z <= w.bulge or bend <= w.reach:
            return w.width(z)
        own = w.width(w.bulge + (z - w.bulge) * (w.reach - w.bulge) / (bend - w.bulge))
        taller = _smooth((self.top(x) - self.top(w.x)) / PILLAR_BLEND)
        return own + taller * max(roof.width(z) - own, 0.0)

    def _sections(self, x: float, z: float) -> float:
        """Half width from plan outline and sections.

        Below the belt a section follows the plan outline. Pillars and roof keep the width of the
        nearest section that shows them; one through hood or trunk says nothing about them.
        """
        plan, roofs, high = self.plan(x), self._kinds[0], self._roof(x)

        def beside(w: Wall, z: float) -> float:
            # Beside the cabin the side runs on into the pillars, without the rounded edge.
            bend = self._deck_bend(w, x)
            missing = max(
                _smooth((z - bend) / PILLAR_BLEND),
                high * _smooth((z - bend) / PILLAR_BLEND + 1),
            )
            roof = min(roofs, key=lambda r: abs(r.x - w.x))
            own = self._beside_deck(w, roof, x, z) * plan
            return own * (1 - missing) + cabin(roof, z) * missing if missing else own

        def cabin(w: Wall, z: float) -> float:
            above = _smooth((z - self.belt) / PILLAR_BLEND)
            own = w.width(z) * plan
            # The cabin is not narrower where the plan outline has a waist, so above the belt the
            # drawn width counts. At nose and tail the plan is narrower than the roof, which ends
            # before them. Where the roof runs on to the end, as on a van, it narrows with the plan.
            wide = w.widest * (1 - high) + min(w.widest, self._without_waist(x)) * high
            kept = w.width(z) * min(wide, 1.2 * plan)
            return own * (1 - above) + kept * above

        def one(w: Wall) -> float:
            if w in roofs:
                return cabin(w, z)
            # Up to its upper edge the side does not bend in and out again. That edge can lie above
            # the bend, where the side outline shows a higher hood than the section.
            edge = max(min(self.top(x) - w.drop, self.belt), w.reach)
            return max(beside(w, z), beside(w, edge)) if w.bulge < z < edge else beside(w, z)

        return self._mix(self.walls, x, one)

    @cached_property
    def _rows(self) -> list[Curve]:
        return [spline(self.heights, [self.wanted(x, z) for z in self.heights]) for x in self.xs]

    def width(self, x: float, z: float) -> float:
        """Half width of the loft through the chosen stations and heights."""
        if z not in self._levels:
            self._levels[z] = spline(self.xs, [row(z) for row in self._rows], flat=True)
        return self.scale * self._levels[z](x)

    def reached(self, arches: list[tuple[Flat, float]]) -> float:
        """Largest half width of the loft where no wheel arch cuts it away.

        Read at the stations of the loft, where the built body has the planned width. Between
        two of them a curve through the widths can rise higher than the built skin does, and a
        body made to reach the written width there came out narrower.
        """
        xs = [x for x in self.xs if self.tail < x < self.nose]
        zs = [self.low + 10 * i for i in range(1, int((self.high - self.low) / 10))]
        widest = max(self.plan(x) for x in xs)
        xs = [x for x in xs if self.plan(x) > 0.99 * widest]
        spots = [(x, z) for z in zs for x in xs]
        kept = [p for p in spots if all(math.dist(p, at) > radius for at, radius in arches)]
        return max(self.width(*p) for p in kept or spots)

    def section(self, x: float, depth: float = 0.0) -> list[Flat]:
        """(half width, height) of one width section, moved inward by `depth`.

        The points lie at the same shares of the line's length in every section. Otherwise the
        kernel's loft keeps the points of all sections apart and makes a surface with some 240
        pieces instead of 12, which makes every later step slow.
        """
        wanted, heights = self._shares, list(self.heights)
        for _ in range(60):
            points = [(self.width(x, z) - depth, z) for z in heights]
            found = _shares(points)
            if max(abs(a - b) for a, b in zip(found, wanted, strict=True)) < SHARE_ERROR:
                return points
            heights = [interpolate(found, heights, w) for w in wanted]
        raise NoSection(self)

    @cached_property
    def _shares(self) -> list[float]:
        middle = self.xs[len(self.xs) // 2]
        return _shares([(self.width(middle, z), z) for z in self.heights])

    def fall(self, x: float, y: float) -> float:
        """How far the top at y lies below the centre: that of the roof, or of hood or trunk."""
        roofs, ahead, behind = self._kinds
        roof = self._roof(x)
        found = roof * self._mix(roofs, x, lambda w: w.fall(y)) if roof else 0.0
        if roof < 1:
            deck = ahead if x > roofs[len(roofs) // 2].x else behind
            if deck:
                low = self._mix(deck, x, lambda w: w.fall(y))
            else:
                # Not the plan at x: at the nose it shrinks fast, and the outline would fold.
                low = CROWN_MM * (abs(y) / (DECK * self.half)) ** 2
            found += (1 - roof) * low
        return found

    @cached_property
    def _blends(self) -> tuple[float, float]:
        """Lengths of the rounded ends, long enough that the outline never folds over itself."""
        return tuple(max(END_BLEND, 2 * f(self.half + BESIDE)) for f in self.setbacks)

    def moved(self, x: float, z: float, y: float, inset: float = 0.0) -> Flat:
        """A point of the side outline at the distance y from the centre plane.

        With the inset of the cavity, a slanting nose or tail keeps its full wall.
        """
        share = _smooth((z - self.low) / (0.4 * (self.high - self.low)))
        front, rear = (f(y) for f in self.setbacks)
        if inset:
            slopes = [(f(abs(y) + 20) - f(max(abs(y) - 20, 0))) / 40 for f in self.setbacks]
            front, rear = (
                back + inset * (min(math.hypot(1, slope), 2.0) - 1)
                for back, slope in zip((front, rear), slopes, strict=True)
            )
        ahead = _smooth(1 - (self.nose - x) / self._blends[0])
        behind = _smooth(1 - (x - self.tail) / self._blends[1])
        at = x - front * ahead + rear * behind
        if not inset and self._flat((x, z)):
            # The rounded end stands on the underside and does not pull that along with it, and
            # the fall of the roof to the sides ends above it.
            return at, z + self.bottom(at) - self.bottom(x)
        if z > self.top(x) - 2 * inset - 2 and z > self.belt - 0.3 * (self.high - self.low):
            # Hood and trunk slope. Their surface stays where it is, and only the end moves.
            z += (1 - ahead) * (1 - behind) * (self.top(at) - self.top(x))
            x = at
        return at, z - share * self.fall(x, y)

    def upper(self, x: float, y: float) -> float:
        """Height of hood, glass and roof, with the ends falling back towards the sides."""
        if (x, y) not in self._uppers:
            self._uppers[x, y] = self._upper(x, y)
        return self._uppers[x, y]

    def _upper(self, x: float, y: float) -> float:
        front, rear = (f(y) for f in self.setbacks)
        at, ahead, behind = x, 0.0, 0.0
        for _ in range(12):
            ahead = _smooth(1 - (self.nose - at) / self._blends[0])
            behind = _smooth(1 - (at - self.tail) / self._blends[1])
            at = x + front * ahead - rear * behind
        kept = (1 - ahead) * (1 - behind)
        return self.top(at) + kept * (self.top(x) - self.top(at)) - self.fall(x, y)

    def left_points(self, x: float) -> list[Flat]:
        """(y, z) from the rocker to the centre, two for each feature line but the last."""
        x = min(max(x, self.tail + 20), self.nose - 20)
        low, top = self._heights(x)
        rail = top
        for _ in range(40):
            rail = (rail + self.upper(x, self.width(x, rail))) / 2
        rail = max(rail, low + 60)
        glass = min(self.belt, rail - 0.18 * (rail - low))
        shoulder = glass - min(70.0, 0.2 * (glass - low))
        heights = [low, low + 0.32 * (shoulder - low), shoulder, glass, rail]
        points = []
        for a, b in zip(heights, heights[1:], strict=False):
            points += [(self.width(x, z), z) for z in (a, (a + b) / 2)]
        edge = self.width(x, rail)
        middle = 0.55 * edge
        return [*points, (edge, rail), (middle, self.upper(x, middle)), (0.0, top)]


def assumed_section(body: BodyShape, x: float) -> list[Flat]:
    rail, centre = body.at("roof_rail", x), body.at("centre", x)
    crown = (0.55 * rail[0], centre[1] - 0.3 * (centre[1] - rail[1]))
    return [*(body.at(n, x) for n in FEATURE_LINES[:-1]), crown, centre]


def _sags(ring: list[Flat], runs: list[list[Flat]]) -> list[tuple[Flat, Flat, float]]:
    """Wide gaps between traced points where the smooth line leaves the straight one."""
    fine, found = [p for run in runs for p in built_line(run)], []
    for a, b in zip(ring, [*ring[1:], ring[0]], strict=True):
        size = math.dist(a, b)
        if size < GAP_MM:
            continue
        first, last = (min(range(len(fine)), key=lambda i: math.dist(fine[i], p)) for p in (a, b))
        between = fine[first : last + 1] if first <= last else fine[first:] + fine[: last + 1]
        ux, uz = (b[0] - a[0]) / size, (b[1] - a[1]) / size
        away = [abs((x - a[0]) * uz - (z - a[1]) * ux) for x, z in between]
        if away and max(away) > SAG_MM:
            found.append((a, b, max(away)))
    return found


def _setback(end: list[Flat], half: float) -> tuple[Curve, float]:
    """How far one end falls back at each half width, from (distance from the end, half width).

    The second value is that distance where the plan outline has turned as far as TURN. From there
    on the curve is straight, and the width volume makes the side of the body.
    """
    line = [(max(back, 0.0), y) for back, y in end if back < 900]
    line.sort(key=lambda p: p[1])
    ys = [y for _, y in line]
    backs = [back for back, _ in line]

    def traced(y: float) -> float:
        if y < ys[0]:
            return backs[0] * (y / ys[0]) ** 2
        return interpolate(ys, backs, y) if y > 1 else 0.0

    turn = next(
        (y for y in range(100, int(half) - 40, 5) if traced(y + 30) - traced(y - 30) > 60 * TURN),
        half - 40,
    )
    steep = max((traced(turn) - traced(turn - 40)) / 40, 1.0)

    def setback(y: float) -> float:
        y = abs(y)
        return traced(y) if y <= turn else traced(turn) + steep * (y - turn)

    return setback, max(traced(turn), 20.0)


def _slices(half: float) -> list[float]:
    """Distances from the centre plane at which the side volume has its sections."""
    reach = half + BESIDE
    return [-reach + 2 * reach * i / (SKIN_SLICES - 1) for i in range(SKIN_SLICES)]


def _not_past(setback: Curve, half: float) -> Curve:
    """The same, a little further back where the loft through the sections would swing past the end.

    Where the end begins to fall back, a smooth surface first bulges by some tenths of a mm.
    """
    ys = _slices(half)
    line = spline(ys, [setback(y) for y in ys], flat=True)
    past = max(0.0, *(-line(half * i / 200) for i in range(101)))
    return lambda y: setback(y) + min(past, PAST_MM)


def _followed(traced: Traced, place: float) -> Traced:
    """The same outline, with more points where its sections beside the centre plane need them.

    The points were chosen on the centre plane. Towards the sides nose and tail fall back, and a
    long run then bends in one part only. `place` is how far they fall back in the side volume.
    """
    ys = [y for y in _slices(traced.half) if y >= 0 and max(f(y) for f in traced.setbacks) <= place]
    most = SIDE_POINTS // (SKIN_SLICES + ROOM_SLICES[-1]) - SLICE_ENDS
    runs, done = [list(r) for r in traced.runs], set()

    def strays(i: int, run: list[Flat]) -> tuple[float, int]:
        """The largest distance between the wanted line and the one through the points."""
        if len(run) < 3:
            return 0.0, 0
        return max(
            _far(wanted[i][k], built_line([traced.moved(*p, y) for p in run]))
            for k, y in enumerate(ys)
        )

    wanted = [[[traced.moved(*p, y) for p in line] for y in ys] for line in traced.fine]
    found = {i: strays(i, run) for i, run in enumerate(runs)}
    while sum(map(len, runs)) < most and len(done) < len(runs):
        i = max((i for i in found if i not in done), key=lambda i: found[i][0])
        off, at = found[i]
        if off <= STRAY_MM:
            break
        fine, tries = traced.fine[i], [_even(traced.fine[i], len(runs[i]) + 1)]
        if all(math.dist(p, fine[at]) >= CLOSE_MM for p in runs[i]):
            places = [
                min(range(len(fine)), key=lambda k, p=p, f=fine: math.dist(f[k], p))
                for p in runs[i]
            ]
            j = next(j for j, k in enumerate(places) if k > at)
            tries.append([*runs[i][:j], fine[at], *runs[i][j:]])
        less, more = min((strays(i, run), run) for run in tries)
        if less[0] < 0.9 * off:
            runs[i], found[i] = more, less
        else:
            done.add(i)
    return replace(traced, runs=runs, fine=[built_line(r) for r in runs], _levels={})


@dataclass(frozen=True)
class SideLine:
    """A side silhouette as it is built."""

    ring: list[Flat]  # The points of the drawing.
    runs: list[list[Flat]]  # Smooth pieces from corner to corner, one spline each.
    corners: list[Flat]
    bends: list[Flat]  # Where a smooth piece was split.
    dips: list[tuple[Flat, Flat, float]]  # Where the underside is straight instead of sinking.


def seen_line(ring: list[Flat], marks: list[int]) -> tuple[list[Flat], list[int], list]:
    """The line of the drawing window through a few clicked points, as points close together.

    A person clicks many points in bends and few on straights. Any other curve through them leaves
    the line that they saw, by 100 mm and more. Only between two clicks on the underside it may sink
    far below both, even into the ground; there it is straight. Returns also the corners and those
    places with their depth.
    """
    line = curve(ring, True, marks)
    low, high = min(z for _, z in ring), max(z for _, z in ring)
    level = low + UNDERSIDE * (high - low)
    found, breaks, dips = [], set(), []
    for i, a in enumerate(ring):
        b = ring[(i + 1) % len(ring)]
        between = line[i * PARTS + 1 : (i + 1) * PARTS]
        if i in marks:
            breaks.add(len(found))
        depth = min(a[1], b[1]) - min(z for _, z in between)
        if math.dist(a, b) > GAP_MM and max(a[1], b[1]) < level and depth > DIP_MM:
            dips.append((a, b, depth))
            breaks |= {len(found), len(found) + 1}
            between = []
        found.append(a)
        for p in between:
            if min(math.dist(p, found[-1]), math.dist(p, b)) >= CLOSE_MM:
                found.append(p)
    return found, sorted({i % len(found) for i in breaks}), dips


def _clicked(line: list[Flat]) -> bool:
    """Whether a person clicked these points one by one, so that they lie far apart."""
    size = sum(math.dist(a, b) for a, b in zip(line, line[1:], strict=False))
    return size > CLICKED_MM * (len(line) - 1)


def plan_line(plan: Outline) -> list[Flat]:
    """A plan outline as it is built: through a few clicked points as the drawing window shows."""
    points = [tuple(p) for p in plan.points]
    if not _clicked(points):
        return points
    try:
        return half_widths(points, plan.corners or ())
    except ValueError:  # The smooth line turns back somewhere.
        return points


def _drawn_line(section: Outline) -> list[Flat]:
    points = [tuple(p) for p in section.points]
    marks = section.corners
    if marks is None:
        marks = corners(points, closed=False) if len(points) > 2 else []
    line, each = points, 1
    if _clicked(points):  # Through a few clicked points as the drawing window shows.
        line, each = curve(points, False, marks), PARTS
    return [(max(y, 0.0), z) for y, z in fair.open_line(line, [i * each for i in marks])]


def section_line(section: Outline) -> list[Flat]:
    """A section or front view as it is built, from bottom to top: smooth between its corners.

    Without the underside, if the line begins with one. Heights and widths are read from the side
    alone, so a belly that the view shows lower than the sill moves nothing.
    """
    line = _drawn_line(section)
    return line[side_from(line) :]


def unused_view(name: str, view: str, place: Place) -> tuple[str, str]:
    """What is wrong with a view from the front or rear that was left out, and what is done."""
    z, drawn, others = place
    return (
        f"The outline {name}, drawn from the {view}, is not used: with it the widths of the body "
        f"give no outline that can be built. It is furthest from the other drawings {z:.0f} mm "
        f"above the ground, where it shows a half width of {drawn:.0f} mm and plan outline and "
        f"sections give {others:.0f} mm.",
        "The body is built from the other drawings",
    )


def underside(section: Outline) -> Flat | None:
    """The lower outer corner at which the side begins, if the line shows the underside before."""
    line = _drawn_line(section)
    start = side_from(line)
    return line[start] if start and line[start][0] - line[0][0] > 1 else None


def side_runs(side: Outline) -> SideLine:
    ring = list(side.points)
    marks = list(side.corners) if side.corners is not None else corners(ring, closed=True)
    corner_points = [ring[i] for i in marks]
    if ring[0] == ring[-1]:
        ring.pop()
        marks = [i % len(ring) for i in marks]
    area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1], strict=True))
    if area < 0:
        ring.reverse()
        marks = [len(ring) - 1 - i for i in marks]
    line, dips = ring, []
    if _clicked([*ring, ring[0]]):
        line, marks, dips = seen_line(ring, marks)
    most = SIDE_POINTS // (SKIN_SLICES + ROOM_SLICES[-1]) - SLICE_ENDS
    # The side volume needs some more points later, where nose and tail fall back at the sides.
    # They are kept if the line still follows the drawing closely without them.
    spared = [(most - SPARE_POINTS, t) for t in RUN_TOLERANCES[:2]]
    for limit, tolerance in [*spared, *((most, t) for t in RUN_TOLERANCES)]:
        split = [_few(r, tolerance) for r in _runs(line, marks)]
        if sum(len(r) for parts in split for r in parts) <= limit:
            break
    bends = [r[0] for parts in split for r in parts[1:]]
    return SideLine(ring, [r for parts in split for r in parts], corner_points, bends, dips)


# What the plain proportions of the body describe, but a side outline replaces with its own line.
REPLACED = ("a_pillar_base.z", "hood_crease", "hood_front_height", "hood_line_share")
REPLACED += ("nose_underside_lift", "tail_underside_lift", "pillar_foot_step")
BY_DECK = ("rear_closure_hinge.x", "rear_closure_hinge.z")  # Not where the hinge ends the roof.
# A section through the cabin, or a front view, replaces these too, and a plan outline the last.
BY_SECTION = ("a_pillar_base.y", "lower_crease_width_share", "rocker_width_share", "roof_crown")
BY_SECTION += ("roof_end_z", "roof_line_shares", "roof_peak.x", "roof_rail_below_centre")
BY_SECTION += ("roof_rail_drop", "roof_width", "section_swell", "side_line_heights")
BY_PLAN = ("front_width_share", "nose_width_share", "rear_width_share", "tail_width_share")


def read(bp: Blueprint, inputs: Inputs, body: BodyShape) -> Traced:
    (side,) = bp.traced("silhouette", "side").values()
    drawn = side_runs(side)
    ring, runs, corner_points, bends = drawn.ring, drawn.runs, drawn.corners, drawn.bends
    if drawn.dips:
        inputs.assume(
            "underside_straight",
            round(max(depth for _, _, depth in drawn.dips), 1),
            "Between points far apart the smooth line sinks this far below them; the underside is "
            "straight there",
        )
    if (sum(map(len, runs)) + SLICE_ENDS) * (SKIN_SLICES + ROOM_SLICES[-1]) > SIDE_POINTS:
        raise MissingInput("body", ["a side outline with fewer bends or less noise"])
    fine = [built_line(r) for r in runs]
    xs, zs = ([p[axis] for run in fine for p in run] for axis in (0, 1))
    nose, tail, low, high = max(xs), min(xs), min(zs), max(zs)
    half = (inputs.find("side_width") or inputs.find("body_width")) / 2

    plans = list(bp.traced("silhouette", "plan").values())
    if plans:
        line = sorted(plan_line(plans[0]))
        px, py = [p[0] for p in line], [p[1] for p in line]
        half = max(py)
    else:
        px = [tail + (nose - tail) * i / 24 for i in range(25)]
        py = [body.at("shoulder", x)[0] for x in px]
    walls = [wall(section_line(s), s.x) for s in bp.traced("section").values()]
    # The front view stands above the rear one, and both above the plan outline.
    views = [*bp.traced("silhouette", "front").items(), *bp.traced("silhouette", "rear").items()]
    for name, line in [*bp.traced("section").items(), *views]:
        if (corner := underside(line)) is not None:
            inputs.assume(
                f"{name}_underside_not_used",
                round(corner[0], 1),
                f"The outline {name} begins with the underside of the vehicle, out to this "
                f"distance from the centre plane, where the side begins {corner[1]:.0f} mm above "
                f"the ground. Seen from the {line.view}, a line gives the side from its lower "
                "corner up, so that run is not used",
            )
    front = wall(section_line(views[0][1]), 0.0) if views else None
    if walls:
        inputs.assume(
            "section_between_stations",
            "Below the belt a section keeps its shape and follows the plan width; pillars and roof "
            "keep their width",
            "No view shows the section elsewhere",
            "text",
        )
    belt, idle = body.at("glass_base", body.windshield[1][0])[1], {*REPLACED, *BY_SECTION}
    idle |= set(BY_PLAN if plans else ())
    idle |= set(BY_DECK if bp.body_type in ("three_box", "pickup") else ())
    if all(w.reach < belt + 0.3 * (high - belt) for w in walls):
        x = (body.windshield[1][0] + body.cab_end) / 2
        assumed = "roof_section" if walls else "section"
        if front is not None and front.reach >= belt + 0.3 * (high - belt):
            # The highest and widest place of the cabin is what a front view shows of it.
            walls.append(replace(front, x=x))
            text = f"The outline {views[0][0]}, in the middle of the cabin"
            inputs.assume(assumed, text, "No section shows the roof", "text")
        else:
            walls.append(wall(assumed_section(body, x), x, body.at("roof_rail", x)))
            inputs.assume(assumed, "The assumed feature lines in the middle of the cabin", SHAPE)
            idle -= set(BY_SECTION)
    inputs.drop(idle)
    for a, b, away in _sags(ring, runs):
        middle = (a[0] + b[0]) / 2
        inputs.assume(
            f"side_line_near_{'minus_' if middle < 0 else ''}{abs(middle):.0f}",
            round(away, 1),
            f"The smooth line leaves the straight one between two points {math.dist(a, b):.0f} mm "
            "apart; add points there or mark a corner",
        )

    # At nose and tail the plan outline turns across the vehicle. There the side volume follows it,
    # and elsewhere the width volume. Each runs straight on past the place where they meet.
    setbacks, ends = [], []
    for sign, end in ((1, nose), (-1, tail)):
        if plans:
            setback, place = _setback(
                [(sign * (end - x), y) for x, y in zip(px, py, strict=True)], half
            )
        else:
            setback, place = (lambda y: 110.0 * (y / half) ** 2), 0.85**2 * 110 + 40
        setbacks.append(setback)
        ends.append(end - sign * place)
    if not plans:
        inputs.assume("end_bow", 110.0, SHAPE)
    kept = [(x, w) for x, w in zip(px, py, strict=True) if ends[1] < x < ends[0]]
    for i, sign in ((0, -1), (-1, 1)):
        x, w = kept[i]
        place = (tail if sign < 0 else nose) + sign * 100
        reach = abs(place - x)
        if plans:
            # Straight on, outside the plan outline. The side volume cuts the body there.
            kept.insert(0 if i == 0 else len(kept), (place, w - reach / TURN))
        else:
            fall = min(max((interpolate(px, py, x - sign * 50) - w) / 50, 0.0), 1.6)
            kept.insert(0 if i == 0 else len(kept), (place, w - fall * reach))
    knots, last = [], -math.inf
    for x, w in kept:
        if x - last >= 40 or (x, w) == kept[-1]:
            knots.append(Knot(x, w))
            last = x
    found = bends if side.corners is not None else corner_points + bends
    plan = through(knots)
    traced = Traced(
        ring=ring,
        runs=runs,
        fine=fine,
        derived=found,
        marked=corner_points if side.corners is not None else [],
        nose=nose,
        tail=tail,
        low=low,
        high=high,
        heights=[],
        xs=spread(tail - 60, nose + 60, 1, STATIONS, STATIONS),
        half=half,
        plan=plan,
        walls=[
            replace(w, share=min(max(plan(w.x) / w.widest, 0.8), 1.2))
            for w in sorted(walls, key=lambda w: w.x)
        ],
        belt=belt,
        setbacks=tuple(_not_past(f, half) for f in setbacks),
        face=front,
    )
    traced = _followed(traced, max(nose - ends[0], ends[1] - tail))
    roofs = {w.x for w in traced._kinds[0]}
    traced = replace(
        traced, walls=[replace(w, share=1.0) if w.x in roofs else w for w in traced.walls]
    )
    if front is not None:
        levels, widths, factors = traced._factors
        off = [w * (f - 1) for w, f in zip(widths, factors, strict=True)]
        i = max(range(len(off)), key=lambda i: abs(off[i]))
        if abs(off[i]) > 1:
            inputs.assume(
                "width_corrected_to_the_front_view",
                round(off[i], 1),
                f"Largest correction of the half width, {levels[i]:.0f} mm above the ground. The "
                f"outline {views[0][0]} stands above plan outline and sections",
            )
    traced = replace(traced, heights=_heights(traced), _levels={})
    share = half / traced.reached(_arches(inputs))
    return replace(traced, scale=min(max(share, 0.99), 1.01), _levels={})


def _arches(inputs: Inputs) -> list[tuple[Flat, float]]:
    """Centre (x, z) and radius of the wheel arches, if the wheels are known."""
    try:
        (diameter,) = inputs.require("wheels", "tyre_diameter")
        axles = inputs.axles("wheels")
    except MissingInput:
        return []
    return [((x, diameter / 2), diameter / 2 + ARCH_MM) for x in axles]


def reshape(inputs: Inputs, body: BodyShape) -> BodyShape:
    """The same description of a body, with its lines on the traced surface."""
    traced = read(inputs.blueprint, inputs, body)
    if inputs.blueprint.feature_lines:
        inputs.skip("feature-lines", ["either traced outlines or feature lines"], needed=False)
    upper = sorted({p[0] for p in traced.derived + traced.marked if p[1] > traced.top(p[0]) - 5})

    def snapped(x: float) -> Flat:
        near = min(upper, key=lambda c: abs(c - x), default=x)
        x = near if abs(near - x) <= SNAP else x
        return x, traced.top(x)

    for name, (x, z) in (("windshield_base", body.windshield[0]),):
        inputs.fit(
            f"{name}.z", traced.top(x), "The side outline is used", "blueprint_contradiction"
        )
        del z
    lines = {}
    for i, name in enumerate(FEATURE_LINES):
        lines[name] = Line(
            lambda x, i=i: traced.left_points(x)[2 * i][0],
            lambda x, i=i: traced.left_points(x)[2 * i][1],
            name == "roof_rail",
            True,
        )
    breaks = [traced.nose]
    for x in reversed(upper):
        if breaks[-1] - x > 250 and x - traced.tail > 250:
            breaks.append(x)
    breaks.append(traced.tail)
    pair = tuple(snapped(p[0]) for p in body.windshield)
    back = tuple(snapped(p[0]) for p in body.backlight) if body.backlight else None
    return replace(
        body,
        lines=lines,
        nose=traced.nose,
        tail=traced.tail,
        spans=[spread(a, b, 300, 3, 9) for a, b in zip(breaks, breaks[1:], strict=False)],
        windshield=pair,
        backlight=back if back and back[1][0] - back[0][0] > 50 else None,
        cab_end=traced.tail if body.roof_end else (back[0][0] if back else body.cab_end),
        roof_end=None,
        openings={},
        panels={},
        accents={},
        traced=traced,
    )


def _cavity(traced: Traced, inset: float) -> list[list[Flat]]:
    """The side outline moved inward, from corner to corner, with an open underside.

    Where the underside ends, both ends run straight on, steeply, to below the body. A bend there
    would break through the bumper or fold the outline.
    """
    ring = [p for run in traced.runs for p in run[:-1]]
    starts = {run[0] for run in traced.runs}
    moved = offset_inward(ring, [inset] * len(ring))
    level = traced.low - 60
    (rear, _), (front, _) = traced._underside
    feet = []
    for (x, z), lean in traced._underside:
        inward = 1 if (x, z) == rear else -1
        size = math.hypot(1, lean)
        # Square to the outline: it runs along (lean, 1).
        x, z = x + inward * inset / size, z - inward * lean * inset / size
        feet.append([(x, z), (x - lean * (z - level), level)])
    kept = [
        not (rear[0] <= x <= front[0] and z < traced.bottom(x) + 2)
        and min(math.dist((x, z), rear), math.dist((x, z), front)) > inset
        for x, z in ring
    ]
    if all(kept):  # Nothing is traced of the underside but its two ends.
        low = [i for i in range(len(ring)) if max(ring[i - 1][1], ring[i][1]) < traced.belt]
        first = max(low, key=lambda i: abs(ring[i][0] - ring[i - 1][0]))
    else:
        first = next(i for i in range(len(ring)) if kept[i] and not kept[i - 1])
    order = [(first + i) % len(ring) for i in range(len(ring))]
    order = [i for i in order if kept[i]]
    if math.dist(ring[order[0]], rear) < math.dist(ring[order[0]], front):
        behind, ahead = feet
    else:
        ahead, behind = feet
    runs, run = [behind[::-1]], [behind[0]]
    for i in order:
        run.append(moved[i])
        if ring[i] in starts:
            runs.append(run)
            run = [moved[i]]
    runs.append([*run, ahead[0]])
    return [*runs, ahead, [ahead[1], behind[1]]]


def _depth(traced: Traced, x: float, inset: float) -> float:
    """How far the cavity stays behind the skin across the car, for a wall of `inset`."""
    slope = (traced.plan(x + 20) - traced.plan(x - 20)) / 40
    return inset * min(math.hypot(1, slope), 2.0)


def volumes(traced: Traced, name: str, inset: float = 0.0) -> list[dict]:
    """The two lofts and what they share, moved inward by `inset` and open below if inset."""
    runs = _cavity(traced, inset) if inset else traced.runs
    volume, wanted = "outer surface", "a section"
    if inset:
        volume, wanted = f"cavity {inset:.0f} mm inside the skin", "a smoother side outline"

    def side(y: float) -> dict:
        def at(p: Flat) -> Flat:
            x, z = traced.moved(*p, y, inset)
            return round(x, 4), round(-z, 4)

        placed = [[at(p) for p in run] for run in runs]
        line = [p for run in placed for p in (built_line(run) if len(run) > 2 else run)[:-1]]
        if (place := crossing(line, True)) is not None:
            raise MissingInput(
                "body",
                [
                    f"{wanted} near x = {place[0]:.0f}: with the falls and roundings taken from "
                    f"the other views, the {volume} folds over itself at y = {y:.0f}"
                ],
            )
        profile = {
            "kind": "curve",
            "start": placed[0][0],
            "segments": [
                {"kind": "spline", "through": r[1:-1], "to": r[-1]}
                if len(r) > 2
                else {"kind": "line", "to": r[1]}
                for r in placed
            ],
        }
        placement = {"translation_mm": [0, round(y, 4), 0], "rotation_xyzw": steps.FACING_Y}
        return {"profile": profile, "placement": placement}

    def across(x: float) -> dict:
        depth = _depth(traced, x, inset)
        left = [(round(y, 11), round(z, 11)) for y, z in traced.section(x, depth)]
        right = [(-y, z) for y, z in reversed(left)]
        segments = [
            {"kind": "spline", "through": left[1:-1], "to": left[-1]},
            {"kind": "line", "to": right[0]},
            {"kind": "spline", "through": right[1:-1], "to": right[-1]},
            {"kind": "line", "to": left[0]},
        ]
        return steps.section({"kind": "curve", "start": left[0], "segments": segments}, x)

    reach, across_points = traced.half + BESIDE, 2 * len(traced.heights) + 1
    points = sum(map(len, traced.runs)) + SLICE_ENDS
    left = SIDE_POINTS - SKIN_SLICES * points
    rooms = (n for n in ROOM_SLICES if n * points <= left)
    count = next(rooms, ROOM_SLICES[-1]) if inset else SKIN_SLICES
    ys = [-reach + 2 * reach * i / (count - 1) for i in range(count)]
    # The cavity needs the stations of the skin, or the wall is thin where the skin bends between
    # them. Only an outline with very many points leaves too little room for all.
    skin, room = (sum(len(r) - 1 for r in lines) + 1 for lines in (traced.runs, runs))
    used = SKIN_SLICES * skin + count * room + STATIONS * across_points
    most = min(max((MOST_POINTS - used) // across_points, STATIONS * 2 // 3), STATIONS)
    xs = spread(traced.xs[0], traced.xs[-1], 1, most, most) if inset else traced.xs
    return [
        {"op": "loft", "id": f"{name}-side", "sections": [side(y) for y in ys]},
        {"op": "loft", "id": f"{name}-width", "sections": [across(x) for x in xs]},
        steps.combine("intersect", name, f"{name}-width", [f"{name}-side"]),
    ]


@dataclass(frozen=True)
class Cut:
    """An opening as cut: its outline in its own view, and from where to where along x.

    One seen from above has its outline in (x, y) and reaches down to `low`.
    """

    view: str
    ring: list[Flat]
    rear: float
    front: float
    name: str = ""
    low: float = -math.inf
    glass: bool = False

    def near(self, point, margin: float) -> bool:
        x, y, z = point
        if not self.rear - margin < x < self.front + margin:
            return False
        if self.view == "plan":
            return z > self.low - margin and clearance((x, y), self.ring) < margin
        return clearance((x if self.view == "side" else y, z), self.ring) < margin


def symmetric(ring: list[Flat]) -> list[Flat]:
    """A hand-traced outline across the centre plane, with both halves made equal.

    Each point moves halfway to the mirrored line. The left half is then mirrored.
    """
    mirrored = [(-y, z) for y, z in ring]
    even = []
    for p in ring:
        _, near = nearest(p, mirrored)
        y = (p[0] + near[0]) / 2
        even.append((y if abs(y) >= 1 else 0.0, (p[1] + near[1]) / 2))
    crossings = [i for i in range(len(even)) if (even[i - 1][0] >= 0) != (even[i][0] >= 0)]
    if len(crossings) != 2:
        return ring
    left = []
    for i in range(len(even)):
        a, b = even[i - 1], even[i]
        if (a[0] >= 0) != (b[0] >= 0):
            left.append((0.0, a[1] + (b[1] - a[1]) * a[0] / (a[0] - b[0])))
        if b[0] >= 0:
            left.append(b)
    # A point traced on the centre plane is also where the outline crosses it.
    left = [p for i, p in enumerate(left) if math.dist(p, left[i - 1]) >= 1]
    first = next(i for i in range(len(left)) if left[i][0] == 0 and left[i - 1][0] == 0)
    left = left[first:] + left[:first]
    return left + [(-y, z) for y, z in reversed(left[1:-1])]


def _half_of(body: BodyShape, step: str, points: list[Flat]) -> list[Flat] | None:
    """The whole opening if only its left half was drawn; ends beside the centre are noted."""
    whole = _both_halves(points)
    if (
        whole is not None
        and (off := max(abs(y) for y, _ in points if y <= ACROSS_MM)) > HALF_OFF_MM
    ):
        body.halves[step] = off
    return whole


def _is_left_half(across: list[float]) -> bool:
    """Whether an outline ends on the centre plane; drawn ends may lie a little beyond it."""
    low = min(across)
    # A small opening in the middle also reaches only a little to the other side.
    return 0 <= low <= ACROSS_MM or (-ACROSS_MM <= low < 0 and max(across) > 3 * ACROSS_MM)


def _both_halves(ring: list[Flat]) -> list[Flat] | None:
    """One outline from a left half (y, x) that ends on the centre plane; None if it does not."""
    if not _is_left_half([p[0] for p in ring]):
        return None
    ring = [(0.0 if y <= ACROSS_MM else y, x) for y, x in ring]
    starts = [i for i in range(len(ring)) if ring[i - 1][0] > 0 and ring[i][0] == 0]
    if len(starts) != 1:
        return None
    ring = ring[starts[0] :] + ring[: starts[0]]
    count = next(i for i, p in enumerate(ring) if p[0] > 0)
    if count < 2:
        return None  # It touches the centre plane in one point only.
    left = [ring[count - 1], *ring[count:], ring[0]]
    return left + [(-y, x) for y, x in reversed(left[1:-1])]


def _beside(traced: Traced, p: Flat, z: float) -> float:
    """Material between a place of an opening from above and the outside, at one height."""
    x, y = p[0], abs(p[1])
    front_back, rear_back = traced.setbacks
    return min(
        traced.width(min(max(x, traced.tail + 20), traced.nose - 20), z) - y,
        traced.front(z) - front_back(y) - x,
        x - traced.rear(z) - rear_back(y),
    )


def _still_inside(traced: Traced, ring: list[Flat], start: float, wanted: float) -> float:
    """How far down a cut can go before it leaves less than a wall beside it.

    One that is too close to the outside already at the start is not raised; the check reports it.
    """
    last = start
    for z in spread(start, max(wanted, traced.floor_line), 10, 2, 200):
        if min(_beside(traced, p, z) for p in ring) < WALL:
            return wanted if z == start else last
        last = z
    return wanted


def _from_above(inputs: Inputs, body: BodyShape, step: str, line, points: list[Flat]) -> list[dict]:
    """Cuts the skin inside an outline of the plan view, down to its depth."""
    traced = body.traced
    turned = [(y, x) for x, y in points]
    whole = _half_of(body, step, turned)
    if whole is None and min(p[0] for p in turned) < 0:
        whole = _evened(inputs, body, step, turned)
    if whole is not None:
        rings = [[(x, y) for y, x in whole]]
    else:
        rings = [points, [(x, -y) for x, y in reversed(points)]]

    def skin(p: Flat) -> float:
        x = min(max(p[0], traced.tail + 20), traced.nose - 20)
        return traced.upper(x, min(abs(p[1]), traced.plan(x)))

    ring = rings[0]
    rim = [
        skin((a[0] + (b[0] - a[0]) * i / 8, a[1] + (b[1] - a[1]) * i / 8))
        for a, b in zip(ring, [*ring[1:], ring[0]], strict=True)
        for i in range(8)
    ]
    least = 2 * WALL  # Through the skin also where it slopes.
    if line.depth is None:
        depth = inputs.assume(
            f"{step}_depth", least, "The drawing gives none; only the skin is cut"
        )
    else:
        inputs.used[f"{step}_depth"] = line.depth
        depth = inputs.fit(
            f"{step}_depth", max(line.depth, least), "It must pass the skin", "generator_limit"
        )
    low, made = _still_inside(traced, ring, min(rim) - least, min(rim) - depth), []
    if low > min(rim) - depth:
        depth = min(rim) - low
        reason = "Deeper down it would cut through nose, tail or sides, which draw in there"
        inputs.fit(f"{step}_depth", depth, reason, "generator_limit")
    for outline, suffix in zip(rings, ("", "-right"), strict=False):
        made.append(steps.along_z(step + suffix, steps.smooth(outline), low, traced.high + 100))
        xs = [p[0] for p in outline]
        body.cuts.append(Cut("plan", outline, min(xs), max(xs), step, low))
    x = (min(p[0] for p in ring) + max(p[0] for p in ring)) / 2
    y = 0.0 if whole is not None else math.fsum(p[1] for p in ring) / len(ring)
    body.openings[step] = (x, y, skin((x, y)))
    body.room[step] = -clearance((x, y), ring)
    return made


def _evened(inputs: Inputs, body: BodyShape, step: str, points: list[Flat]) -> list[Flat]:
    """An outline across the centre plane with equal halves; the difference is written down."""
    mirrored = [(-y, z) for y, z in points]
    body.uneven[step] = max(nearest(p, mirrored)[0] for p in points)
    if body.uneven[step] > 0.05:
        inputs.assume(
            f"{step}_evened",
            round(body.uneven[step], 1),
            "Largest difference between the left and right half; their mean is used",
        )
    # A line that lies almost only on the right is treated like the same line on the left.
    if -min(y for y, _ in points) > 2 * max(y for y, _ in points):
        points = mirrored[::-1]
    return symmetric(points)


def _glass_foot(traced: Traced, head: float, sign: int) -> Flat:
    """Where the outline leaves the glass for hood or trunk, seen from the upper edge."""
    x, z = head, traced.top(head)
    while traced.tail + 50 < x < traced.nose - 50:
        ahead = x + 10 * sign
        if z - traced.top(ahead) < 1.5 and z < traced.belt + 100:
            break
        x, z = ahead, traced.top(ahead)
    return x, z


def _covers(cut: Cut, glass: Line) -> bool:
    """Whether an opening from above takes a window and the panel at its foot along."""
    (foot, _), (head, _) = glass
    rear, front = sorted((foot, head))
    shared = min(cut.front, front) - max(cut.rear, rear)
    return shared > 0.75 * (front - rear) and cut.rear < foot - 50 < cut.front


def _span(ring: list[Flat], axis: int) -> float:
    """How wide an opening is with its mirror image, if it was drawn on one side alone."""
    low, high = min(p[axis] for p in ring), max(p[axis] for p in ring)
    return high - low if low < 0 < high else 2 * max(high, -low)


def _drawn_twice(cut: Cut, glass: Line, window: list[Flat]) -> bool:
    """Whether an opening from above is the window itself, drawn a second time."""
    rear, front = sorted(p[0] for p in glass)
    shared = min(cut.front, front) - max(cut.rear, rear)
    along = shared > 0.75 * (cut.front - cut.rear) and shared > 0.4 * (front - rear)
    wide = sorted((_span(cut.ring, 1), _span(window, 0)))
    return along and wide[0] > 0.6 * wide[1]


def _dense(ring: list[Flat], step: float = 20.0) -> list[Flat]:
    """A closed outline with more points on its straight pieces."""
    found = []
    for a, b in zip(ring, ring[1:] + ring[:1], strict=True):
        count = max(1, math.ceil(math.dist(a, b) / step))
        found += [
            (a[0] + (b[0] - a[0]) * i / count, a[1] + (b[1] - a[1]) * i / count)
            for i in range(count)
        ]
    return found


def _twins_apart(traced: Traced, glass: Line, points: list[Flat], cut: Cut) -> tuple[float, Place]:
    """Largest distance, seen from above, between a window (y, z) and the same one from above."""
    (foot, _), (head, _) = glass
    end = head + math.copysign(150, head - foot)  # The cut runs on into the roof.
    places = [foot + (end - foot) * i / 200 for i in range(201)]
    seen = []
    for y, z in _dense(points):
        # Where the glass has this height at this distance from the centre plane.
        seen.append((min(places, key=lambda x, y=y, z=z: abs(traced.upper(x, abs(y)) - z)), y))
    found = (0.0, (foot, 0.0, traced.top(foot)))
    for line, other in ((seen, cut.ring), (_dense(cut.ring), seen)):
        for p in line:
            off = nearest(p, [*other, other[0]])[0]
            if off > found[0]:
                x = min(max(p[0], traced.tail + 20), traced.nose - 20)
                found = off, (p[0], p[1], traced.upper(x, abs(p[1])))
    return found


def _apart(traced: Traced, glass: Line, points: list[Flat], cut: Cut) -> tuple[float, Place]:
    """Largest sideways distance between a window (y, z) and an opening from above, and where."""
    foot, head = sorted(p[0] for p in glass)
    found = (0.0, ((foot + head) / 2, 0.0, traced.top((foot + head) / 2)))
    for y, z in points:
        # Where the slope of the glass has this height at this distance from the centre plane.
        x = min(
            (foot + (head - foot) * i / 100 for i in range(101)),
            key=lambda x: abs(traced.upper(x, abs(y)) - z),
        )
        if cut.rear < x < cut.front and abs(traced.upper(x, abs(y)) - z) < 20:
            off = abs(_reach(cut.ring, x) - abs(y))
            if off > found[0]:
                found = off, (x, y, z)
    return found


def _confirm(inputs: Inputs, body: BodyShape, step: str, points: list[Flat], cut: Cut):
    """A rear window inside an opening from above is not cut again; both edges are compared."""
    body.apart[step] = _apart(body.traced, body.backlight, points, cut)
    apart = body.joined[cut.name, step] = body.apart[step][0]
    inputs.assume(
        f"{step}_part_of",
        round(apart, 1),
        f"{cut.name} already opens this window and the panel at its foot, so it is not cut again; "
        "the value is the largest sideways distance between the two edges",
    )


def _thinned(line: list[Flat], tolerance: float) -> list[Flat]:
    """The points of an open line that its straight pieces need to stay this close to it."""
    (x0, y0), (x1, y1) = line[0], line[-1]
    size = math.hypot(x1 - x0, y1 - y0)
    far, at = 0.0, 0
    for i, (x, y) in enumerate(line[1:-1], 1):
        away = (
            abs((x1 - x0) * (y - y0) - (y1 - y0) * (x - x0)) / size
            if size > 1e-9
            else math.hypot(x - x0, y - y0)
        )
        if away > far:
            far, at = away, i
    if far <= tolerance:
        return [line[0], line[-1]]
    return _thinned(line[: at + 1], tolerance)[:-1] + _thinned(line[at:], tolerance)


def opening_line(line) -> list[Flat]:
    """A traced opening as it is cut: smooth between its corners, as points close together."""
    points = [tuple(p) for p in line.points]
    marks = corners(points, closed=True) if line.corners is None else list(line.corners)
    if points[0] == points[-1]:
        points.pop()
        marks = sorted({i % len(points) for i in marks})
    side = {"plan": 1, "front": 0, "rear": 0}.get(line.view)
    if side is not None and min(abs(p[side]) for p in points) <= ACROSS_MM:
        # Where a left half ends on the centre plane, the other half goes on.
        ends = {i for i, p in enumerate(points) if abs(p[side]) <= ACROSS_MM}
        if min(p[side] for p in points) >= -ACROSS_MM or max(p[side] for p in points) <= ACROSS_MM:
            marks = sorted({*marks, *ends})
    if len(points) < 4 or len(marks) == len(points):
        return points
    smooth = curve(points, True, marks)[:-1]
    if crossing(smooth, True) is not None:
        return points
    [(finished, _, _)] = fair.together([(smooth, [i * PARTS for i in marks])])
    if len(finished) <= MOST_OPENING_POINTS and crossing([*finished, finished[0]], True) is None:
        return finished
    # Thinned in two halves, because a closed line has no two ends.
    middle = max(range(len(smooth)), key=lambda i: math.dist(smooth[i], smooth[0]))
    for tolerance in (0.2, 0.5, 1.0, 2.0, 5.0):
        first = _thinned(smooth[: middle + 1], tolerance)
        kept = first[:-1] + _thinned([*smooth[middle:], smooth[0]], tolerance)[:-1]
        if len(kept) <= MOST_OPENING_POINTS:
            break
    return kept


def panel_seams(inputs: Inputs, body: BodyShape) -> list:
    """The closed panel lines that become parts of their own."""
    found = []
    for name, line in sorted(inputs.blueprint.traced("panel").items()):
        if not line.closed or line.view not in ("side", "plan"):
            continue  # Said by `Plan.left_out`.
        ring, sides = opening_line(line), (1, -1)
        if line.view == "plan":
            ring = _to_the_middle(inputs, name, ring)
            whole = _both_halves([(y, x) for x, y in ring])
            if whole is None and min(p[1] for p in ring) < 0:
                whole = _evened(inputs, body, f"opening-{name}", [(y, x) for x, y in ring])
            if whole is not None:
                ring, sides = [(x, y) for y, x in whole], (0,)
        a, b = (math.fsum(p[i] for p in ring) / len(ring) for i in (0, 1))
        if not _on_body(body.traced, line.view, a, b):
            inputs.skip(f"panel-{name}", [OUTSIDE])
            continue
        if panels.area(ring) < 0:
            ring = ring[::-1]
        gap = inputs.rules.gap(role(line.panel)) if inputs.rules else Gap()
        found.append(panels.Seam(name, line.panel, line.view, ring, sides, gap=gap))
    found = _one_line(inputs, body, _one_each(inputs, body, found))
    _made_smooth(inputs, body, found)
    for seam in found:
        for other in found if inputs.rules else ():
            if other is seam or other.view != seam.view or not panels.meet(seam, other):
                continue
            gap = inputs.rules.gap(role(seam.kind), role(other.kind))
            seam.beside += panels.beside(seam, other, gap)
            if seam.name < other.name and "the mean of" in gap.words:
                inputs.assume(
                    f"{seam.name}_{other.name}_gap",
                    gap.width,
                    f"Between {seam.name} and {other.name} there is only one gap, and two rules "
                    f"of the same rank count for it: {gap.words}",
                )
    return [seam for seam in found if _can_be_set_back(inputs, body, seam)]


def _to_the_middle(inputs: Inputs, name: str, ring: list[Flat]) -> list[Flat]:
    """A half seen from above, on the left side, with its inner edge on the centre plane.

    A traced inner edge wavers to both sides, and would otherwise count as a whole panel.
    """
    if max(y for _, y in ring) < MIDDLE_EDGE_MM:
        ring = [(x, -y) for x, y in reversed(ring)]
    low, high = min(y for _, y in ring), max(y for _, y in ring)
    if low <= -MIDDLE_EDGE_MM or low >= MIDDLE_EDGE_MM or high < 10 * MIDDLE_EDGE_MM:
        return ring
    inner = [abs(y) for _, y in ring if y < MIDDLE_EDGE_MM]
    if max(inner) > ACROSS_MM:
        inputs.assume(
            f"{name}_to_the_middle",
            round(max(inner), 1),
            "The inner edge was drawn up to this far from the centre plane and is moved onto it",
        )
    return [(x, 0.0 if y < MIDDLE_EDGE_MM else y) for x, y in ring]


def _made_smooth(inputs: Inputs, body: BodyShape, seams: list) -> None:
    """Takes small dips out of the panel lines. What stays, and how far a line moved, is said."""
    for view in ("side", "plan"):
        there = [s for s in seams if s.view == view]
        rings = []
        for seam in there:
            drawn = inputs.blueprint.outlines[seam.name]
            points = [tuple(p) for p in drawn.points]
            marks = drawn.corners
            if marks is None:
                marks = corners(points, closed=True)
            marks = [points[i] for i in marks]
            if view == "plan":
                marks += [(x, -y) for x, y in marks]
            ring = panels.thinned(seam.ring)
            rings.append((ring, fair.corners(ring, marks, ONE_LINE_MM)))
        for seam, (ring, off, dips) in zip(there, fair.together(rings), strict=True):
            smooth = [*ring, ring[0]]
            if len(ring) < 3 or crossing(smooth, True) is not None:
                continue  # A very small or tangled line stays as drawn.
            seam.ring = ring
            if off >= 0.5:
                inputs.assume(
                    f"{seam.name}_smoothed",
                    round(off, 1),
                    "Largest distance from the drawn line. It is one smooth curve from corner to "
                    "corner, without the small dips of the drawing",
                )
            if dips:
                inputs.assume(
                    f"{seam.name}_dips",
                    dips,
                    "Small dips left in the line, because it would have to move too far to lose "
                    "them, or another panel shares only part of it",
                )


def _can_be_set_back(inputs: Inputs, body: BodyShape, seam) -> bool:
    """One line that cannot be used leaves out its panel, never the whole car."""
    seam.ring = panels.thinned(seam.ring)
    moved = [(panels.edge(body, seam, side), 0.8) for side in (1, -1)]
    if seam.view == "side":
        moved.append((panels.through(body, seam), 0.1))  # The hole inside its flange.
    for ring, least in moved:
        if (
            len(ring) < 3
            or crossing([*ring, ring[0]], True) is not None
            or not least < panels.area(ring) / panels.area(seam.ring) < 1.25
        ):
            missing = "a line with room for the gap on both sides, that does not cross itself"
            inputs.skip(f"panel-{seam.name}", [missing], False)
            body.unusable.append(seam)
            return False
    return True


def _one_line(inputs: Inputs, body: BodyShape, seams: list) -> list:
    """Two panels drawn a few millimetres apart share one line, or a sliver of body would stay."""
    for i, first in enumerate(seams):
        for second in seams[i + 1 :]:
            if first.view != second.view:
                continue
            one, other, apart = panels.as_one(first.ring, second.ring, ONE_LINE_MM)
            for ring, beside in ((one, other), (other, one)):
                deep, at = max((-clearance(p, beside), p) for p in panels._close_set(ring))
                known = body.overlap.get((first.name, second.name), (0,))[0]
                if deep > max(first.gap.width, second.gap.width, known):
                    body.overlap[first.name, second.name] = deep, at
            if wide := panels.strip(one, other, NARROW_MM):
                gap = (first.gap.width + second.gap.width) / 2
                body.narrow[first.name, second.name] = wide - gap
            if apart < 0:
                inputs.assume(
                    f"{first.name}_{second.name}_as_drawn",
                    round(-apart, 1),
                    "The two panels were drawn up to this far apart. One line for both would cross "
                    "itself there, so each keeps its own",
                )
            if apart < 0.01:
                continue
            first.ring, second.ring = one, other
            inputs.assume(
                f"{first.name}_{second.name}_one_line",
                round(apart, 1),
                "The lines of the two panels were drawn up to this far apart, with room "
                "between them or overlapping. They share the line in the middle",
            )
    return seams


def _one_each(inputs: Inputs, body: BodyShape, seams: list) -> list:
    """One line for each panel. A second one, or a panel inside another, would be built twice."""

    def rank(seam) -> tuple:
        # Doors are drawn best from the side, hood and trunk lid from above.
        away = seam.kind in HOME_VIEW and HOME_VIEW[seam.kind] != seam.view
        return away, -abs(panels.area(seam.ring)), seam.name

    kept: list = []
    for seam in sorted(seams, key=rank):
        middle = tuple(math.fsum(p[i] for p in seam.ring) / len(seam.ring) for i in (0, 1))
        twin = next(
            (
                k
                for k in kept
                if (k.kind == seam.kind and seam.kind not in (None, "other"))
                or (k.view == seam.view and clearance(middle, k.ring) < 0)
            ),
            None,
        )
        if twin is None:
            kept.append(seam)
            continue
        body.twice[seam.name] = twin, seam
        inputs.skip(f"panel-{seam.name}", [f"a panel of its own, {twin.name} is there"], False)
    return sorted(kept, key=lambda s: s.name)


def _in_panel(inputs: Inputs, body: BodyShape, seam, name: str, line) -> bool:
    """Whether an opening lies inside a panel, or is the same one drawn as an opening too."""
    if line.view != seam.view:
        return False
    ring = opening_line(line)
    if line.view == "plan" and (whole := _both_halves([(y, x) for x, y in ring])):
        ring = [(x, y) for y, x in whole]
    middle = tuple(math.fsum(p[i] for p in ring) / len(ring) for i in (0, 1))
    if clearance(middle, seam.ring) > 0:
        return False
    share = abs(panels.area(ring) / panels.area(seam.ring))
    if share > 1 / 0.6:
        return False  # An opening of its own that the panel closes in part.
    if share > 0.6:
        edge = [*seam.ring, seam.ring[0]]
        off, place = max((nearest(p, edge)[0], p) for p in ring)
        body.apart[f"opening-{name}"] = off, panels.on_skin(body, seam, place, 1)
        body.closed_by[f"opening-{name}"] = seam.name
        inputs.assume(
            f"opening-{name}_same_as",
            round(off, 1),
            f"It is the panel {seam.name}, whose line counts; the value is the largest distance "
            "between the two",
        )
        return True
    if max(clearance(p, seam.ring) for p in ring) >= 0:
        return False
    seam.windows[f"window-{name}"] = ring
    return True


def _on_body(traced: Traced, view: str, a: float, b: float) -> bool:
    """Whether the middle of an opening lies on the body at all, as seen in its view."""
    if view == "side":
        return traced.tail < a < traced.nose and traced.bottom(a) < b < traced.top(a)
    if view == "plan":
        return traced.tail < a < traced.nose and abs(b) < traced.half
    return abs(a) < traced.half and traced.low < b < traced.high


def cut_openings(inputs: Inputs, body: BodyShape) -> tuple[list[dict], set[str], set[str]]:
    """A prism for each traced opening, and the views that need no assumed window any more.

    The third result names the prisms that cut the skin alone, before floor, firewall and wheel
    housings are added: openings from above, and those in nose and tail. So they cannot harm them.
    """
    made, views, traced, alone = [], set(), body.traced, set()
    body.relief.update(inputs.relief)
    openings = list(inputs.blueprint.traced("opening").items())
    seams = panel_seams(inputs, body)
    for seam in seams:
        openings = [(n, o) for n, o in openings if not _in_panel(inputs, body, seam, n, o)]
    whole_rear, rear_lid, twice = None, None, []
    glazed = {}
    if body.windshield:
        glazed["front"] = body.windshield
    if body.backlight:
        glazed["rear"] = body.backlight
    drawn = {}
    for name, line in openings:
        ring = [tuple(p) for p in line.points]
        a, b = (math.fsum(p[i] for p in ring) / len(ring) for i in (0, 1))
        if (
            line.view in glazed
            and b > glazed[line.view][0][1]
            and _on_body(traced, line.view, a, b)
        ):
            drawn[name] = line.view, ring
    for seam in seams:
        # The body ends half a gap outside the line, and the panel half a gap inside it.
        step, ring = (
            f"opening-{seam.name}",
            panels.edge(body, seam, -1),
        )
        if seam.view == "side":
            wide = traced.half + 80
            # Right through only inside the flange that the door closes against.
            through = panels.through(body, seam)
            made.append(steps.along_y(step, through, -wide, wide))
            body.cuts.append(Cut("side", ring, traced.tail, traced.nose, step))
            a, b = (math.fsum(p[i] for p in ring) / len(ring) for i in (0, 1))
            body.openings[step] = a, traced.width(a, b), b
            body.room[step] = -clearance((a, b), through)
        else:
            line = inputs.blueprint.outlines[seam.name]
            if line.depth is None:
                # The opening that the panel closes in part says how deep the bay is.
                line = next((bay for n, bay in openings if _lid_in(body, seam, bay)), line)
            cutters = _from_above(inputs, body, step, line, ring)
            if square.Ways(body, seam, seam.sides[0]).needed():
                # Square to the skin through the wall, and straight down inside that.
                inner = panels.set_back(body, "plan", ring, WALL)
                rings = [inner, [(x, -y) for x, y in reversed(inner)]]
                for side, below, cutter in zip(seam.sides, rings, list(cutters), strict=False):
                    ways = square.Ways(body, seam, side)
                    cutter["profile"] = steps.smooth(below)
                    cutters.append(square.tool(f"{cutter['id']}-wall", ways, ring, 2 * WALL)[0])
            made += cutters
            alone |= {c["id"] for c in cutters}
    body.seams.extend(seams)
    # Those from above come first, because one of them can take the place of the rear window.
    for name, line in sorted(openings, key=lambda item: (item[1].view != "plan", item[0])):
        points = opening_line(line)
        step = f"opening-{name}"
        side = {"plan": 1, "front": 0, "rear": 0}.get(line.view)
        if side is not None and (
            max(p[side] for p in points) <= 0 or _is_left_half([-p[side] for p in points])
        ):
            # Drawn on the right side alone. It is the same opening as its mirror image.
            points = [(p[0], -p[1]) if side else (-p[0], p[1]) for p in reversed(points)]
        a = sum(p[0] for p in points) / len(points)
        b = sum(p[1] for p in points) / len(points)
        wide = traced.half + 80
        if not _on_body(traced, line.view, a, b):
            inputs.skip(step, [OUTSIDE])
            continue
        if line.view == "side":
            made.append(steps.smooth_y(step, points, -wide, wide))
            body.cuts.append(Cut("side", points, traced.tail, traced.nose, step))
            at = (a, traced.width(a, b), b)
        elif line.view == "plan":
            xs = [p[0] for p in points]
            seen = Cut("plan", points, min(xs), max(xs), step)
            same = [
                n for n, (v, ring) in sorted(drawn.items()) if _drawn_twice(seen, glazed[v], ring)
            ]
            if same:  # The view from the front or rear gives the edge of the glass.
                twice.append((same[0], seen))
                continue
            if lid := next((s for s in seams if _lid_in(body, s, line)), None):
                points = _before_the_lid(inputs, body, step, points, lid)
            cutters = _from_above(inputs, body, step, line, points)
            made += cutters
            alone |= {c["id"] for c in cutters}
            if body.backlight and (lid or _covers(body.cuts[-1], body.backlight)):
                whole_rear, rear_lid = body.cuts[-1], lid
                views.add("rear")
            continue
        else:
            front = line.view == "front"
            sign = 1 if front else -1
            glass = body.windshield if front else body.backlight
            end = traced.nose + 100 if front else traced.tail - 100
            place = traced.front(b) if front else traced.rear(b)
            window = glass and b > glass[0][1]
            if window and not front and whole_rear:
                _confirm(inputs, body, step, points, whole_rear)
                continue
            for seen in [c for n, c in twice if n == name]:
                whole = _both_halves(points) or points
                if min(p[0] for p in whole) >= 0:  # The other half is a window of its own.
                    whole = [*whole, *((-y, z) for y, z in reversed(whole))]
                off = body.apart[seen.name] = _twins_apart(traced, glass, whole, seen)
                inputs.assume(
                    f"{seen.name}_same_as",
                    round(off[0], 1),
                    f"It is the same window as {step}, which counts, so it is not cut again; the "
                    "value is the largest distance between the two edges, seen from above",
                )
            stop = glass[1][0] - sign * 150 if window else place - sign * 300
            if window:
                # Cut from the end of the vehicle, a low edge would leave a groove in the deck.
                foot, level = _glass_foot(traced, glass[1][0], sign)
                end = foot + sign * 10
                hidden = level - min(p[1] for p in points)
                if hidden > 0:
                    points = [(y, max(z, level + 1)) for y, z in points]
                    points = [p for i, p in enumerate(points) if p != points[i - 1]]
                    if hidden > 5:
                        inputs.assume(
                            f"{step}_hidden",
                            round(hidden, 1),
                            "The outline reaches this far below the hood or trunk in front of it. "
                            f"The glass is cut only as far as x = {foot:.0f}, where the slope of "
                            "the side outline turns",
                        )
            if (whole := _half_of(body, step, points)) is not None:
                points, a = whole, 0.0
            sides = [points]
            if min(p[0] for p in points) >= 0 and a > 60:
                sides.append([(-y, z) for y, z in reversed(points)])
            else:
                points, a = _evened(inputs, body, step, points), 0.0
                sides = [points]
            for ring, suffix in zip(sides, ("", "-right"), strict=False):
                made.append(steps.smooth_x(step + suffix, ring, end, stop))
                ends = sorted((end, stop))
                body.cuts.append(Cut("front", ring, *ends, step, glass=bool(window)))
                if not window:
                    alone.add(step + suffix)
            at = (place, a, b)
        body.openings[step] = at
        body.room[step] = -clearance((a, b), points)
        if line.view == "side" or window:
            views.add(line.view)
    if any(seam.view == "side" and seam.windows for seam in seams):
        views.add("side")  # Drawn inside a door, so they are cut into that panel.
    if whole_rear is not None:
        _rear_bar(inputs, body, whole_rear, rear_lid)
        _shared_with_the_bar(body, whole_rear, made)
    for cutter in _trunk_to_the_sill(inputs, body):
        made.append(cutter)
        alone.add(cutter["id"])
    return made, views, alone


def _upper_edge(ring: list[Flat], tolerance: float = 0.5) -> list[Flat]:
    """The right half of the upper edge of an opening (y, z), from the middle until it falls away.

    It ends where the outline turns steeper than 45 degrees, in a rounded corner or at a side.
    """
    edges = list(zip(ring, ring[1:] + ring[:1], strict=True))

    def top(y: float) -> float:
        found = []
        for (y0, z0), (y1, z1) in edges:
            if min(y0, y1) <= y <= max(y0, y1):
                found += [z0, z1] if y0 == y1 else [z0 + (z1 - z0) * (y - y0) / (y1 - y0)]
        return max(found)

    reach = max(y for y, _ in ring)
    places = {y for y, _ in ring if y > 0} | {5.0 * i for i in range(int(reach / 5) + 1)}
    line = [(0.0, top(0.0))]
    for y in sorted(places - {0.0}):
        if line[-1][1] - top(y) > y - line[-1][0]:
            break
        line.append((y, top(y)))
    return _thinned(line, tolerance) if len(line) > 1 else line


def _side_at(ring: list[Flat], x: float) -> float:
    """How far an outline seen from above reaches to its positive side at x."""
    return max(
        a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0])
        for a, b in zip(ring, [*ring[1:], ring[0]], strict=True)
        if a[0] != b[0] and min(a[0], b[0]) <= x <= max(a[0], b[0])
    )


def _lid_in(body: BodyShape, seam, line) -> bool:
    """Whether a trunk lid closes the rear part of an opening for window and trunk."""
    if not body.backlight or line.view != "plan" or seam.view != "plan" or seam.sides != (0,):
        return False
    ring = opening_line(line)
    if (whole := _both_halves([(y, x) for x, y in ring])) is not None:
        ring = [(x, y) for y, x in whole]
    xs = [p[0] for p in ring]
    seen = Cut("plan", ring, min(xs), max(xs), "")
    middle = math.fsum(p[0] for p in seam.ring) / len(seam.ring)
    return (
        _covers(seen, body.backlight)
        and middle < body.backlight[0][0]
        and clearance((middle, 0.0), ring) < 0
    )


def _lid_edges(body: BodyShape, seam) -> dict[int, list[Flat]]:
    """The body's edge in front of a trunk lid, (y, x) on each side, from the middle outward."""
    ring = panels.edge(body, seam, -1)
    # Finer than elsewhere, because the gap between bar and lid depends on it.
    return {side: _upper_edge([(side * y, x) for x, y in ring], 0.05) for side in (1, -1)}


def _before_the_lid(inputs: Inputs, body: BodyShape, step: str, ring: list[Flat], lid) -> list:
    """The part of an opening before the lid. Beside and behind it the lid's own line counts.

    Otherwise a hole would stay wherever the opening was drawn a little wider than the lid.
    """
    rear = min(x for edge in _lid_edges(body, lid).values() for _, x in edge)
    edge = [*lid.ring, lid.ring[0]]
    behind = [(x, abs(y)) for x, y in _dense(ring) if x < rear and abs(y) > ACROSS_MM]
    if behind:
        off, place = max((nearest(p, edge)[0], p) for p in behind)
        body.apart[step] = off, panels.on_skin(body, lid, place, 1)
        body.closed_by[step] = lid.name
        inputs.assume(
            f"{step}_behind",
            round(off, 1),
            f"Behind the bar below the rear window the line of {lid.name} counts; the value is "
            "the largest distance between the two",
        )
    kept = []
    for a, b in zip(ring, ring[1:] + ring[:1], strict=True):
        if a[0] >= rear:
            kept.append(a)
        if (a[0] - rear) * (b[0] - rear) < 0:
            kept.append((rear, a[1] + (b[1] - a[1]) * (rear - a[0]) / (b[0] - a[0])))
    return kept


def _rear_bar(inputs: Inputs, body: BodyShape, bay: Cut, lid) -> None:
    """The bar across at the base of the rear window, where one opening takes window and trunk.

    The window stands on it and the trunk lid ends at it. Its ends lie on the edge of the opening,
    so they touch the body. The drawings show its front edge, and its rear edge only with a lid.
    """
    front, step = body.backlight[0][0], "rear-window-bar"
    if lid is not None:
        # The lid's front edge on each side, from the middle to where it turns back.
        edges = _lid_edges(body, lid)
        rear = min(x for edge in edges.values() for _, x in edge)
        nearest = max(x for edge in edges.values() for _, x in edge)
        inputs.used[f"{step}_width"] = front - nearest
    else:
        width = inputs.assume(
            f"{step}_width", REAR_BAR_MM, "The drawings do not show where the trunk lid begins"
        )
        rear = nearest = front - width
        edges = {1: [], -1: []}
    if front - nearest < LEAST_BAR_MM:
        inputs.skip(step, ["room between the rear window and the trunk lid"], needed=False)
        return

    halves, touching = {}, []
    for side in (1, -1):
        # The very corners of the opening on this side, so that both edges are one line.
        own = [(x, side * y) for x, y in bay.ring]
        ends = [(x, _side_at(own, x)) for x in (rear, front)]
        between = sorted(p for p in own if p[1] > 0 and rear + 0.1 < p[0] < front - 0.1)
        behind = [(x, y) for y, x in edges[side] if 1 < y < ends[0][1] - 20]
        halves[side] = [(x, side * y) for x, y in (*behind, ends[0], *between, ends[1])]
        touching += [(x, side * _side_at(own, x)) for x in spread(rear, front, 20, 5, 9)[1:-1]]
    middle = [(edges[1][0][1], 0.0)] if lid is not None else []
    ring = [*middle, *halves[1], *reversed(halves[-1])]
    if panels.area(ring) < 0:
        ring = ring[::-1]
    body.added.append(panels.Seam(step, None, "plan", ring, (0,), touching=touching))


def _shared_with_the_bar(body: BodyShape, bay: Cut, made: list[dict]) -> None:
    """Lets the curves of the opening end where the bar ends, so that both have the same edge."""
    if not body.added:
        return
    bar, ring = body.added[-1].ring, list(bay.ring)
    ends = []
    for side in (1, -1):
        there = [p for p in bar if side * p[1] > 0 and _on_line(p, ring) < 0.001]
        for p in (min(there), max(there)):
            near = [i for i, q in enumerate(ring) if math.dist(p, q) < 0.2]
            if near:
                ring[near[0]] = p
            else:
                count = len(ring)
                i = min(range(count), key=lambda k: _on_line(p, [ring[k], ring[(k + 1) % count]]))
                ring.insert(i + 1, p)
            ends.append(p)
    bay.ring[:] = ring
    step = next(s for s in made if s["id"] == bay.name)
    step["profile"] = steps.smooth(ring, ends)


def _on_line(p: Flat, ring: list[Flat]) -> float:
    return fair.nearest(p, [*ring, ring[0]])[0]


def _trunk_to_the_sill(inputs: Inputs, body: BodyShape) -> list[dict]:
    """Takes away the bar between a trunk open from above and an opening in the tail below it.

    A trunk opening runs from the rear window to the rear sill and is open above and behind. Two
    views draw it as two outlines, and between them only a narrow bar would stay. Only what lies
    straight above the upper edge of the opening in the tail is taken away.
    """
    traced, made = body.traced, []
    cuts = {(c.name, c.view): c for c in body.cuts if not c.glass}
    lengths = _strip_lengths(body)
    for (bay_name, tail_name), (left, _) in sorted(strips(body).items()):
        bay, tail = cuts.get((bay_name, "plan")), cuts.get((tail_name, "front"))
        if bay is None or tail is None or tail.front > 0 or not 1 <= left < BAR_MM:
            continue
        if min(p[0] for p in tail.ring) >= 0:
            continue  # A lamp on each side.
        edge = _upper_edge(tail.ring)
        (wide, level), tall = edge[-1], edge[0][1] - min(z for _, z in tail.ring)
        above = max(abs(y) for x, y in bay.ring if x < bay.rear + BAR_MM)
        # Towards the sides both edges can bend away from the bar, which is highest there.
        left = max((v for v, y in lengths[bay_name, tail_name] if y <= wide), default=left)
        if wide < 0.6 * above or tall < left or left >= BAR_MM:
            continue  # A lock or a number plate, a strip of lamps, or much skin at the sides.
        # The trunk's rear edge is bowed. The cut runs to its foremost place, so that nothing stays.
        rears = [_upper_edge([(side * y, -x) for x, y in bay.ring]) for side in (1, -1)]
        start = max(-x for edge_of in rears for y, x in edge_of if y <= wide + 5)
        # A little lower than the edge, so that both cuts are one.
        low = [(y, z - 5) for y, z in edge]
        low = [(-y, z) for y, z in reversed(low[1:])] + low
        high = traced.high + 100
        ring = [*low, (wide, high), (-wide, high)]
        step, ends = f"{tail_name}-up", (traced.tail - 100, start + 20)
        made.append(steps.along_x(step, ring, *ends))
        body.cuts.append(Cut("front", ring, *ends, tail_name))
        body.bars[tail_name] = (bay_name, left, wide - above, (bay.rear, 0.0, level))
        inputs.assume(
            f"{tail_name}_joined",
            round(left, 1),
            f"At most this much skin would stay between it and {bay_name}. A trunk is one "
            "opening down to the rear sill, so the bar is left out",
        )
    return made


HOME_VIEW = {"front_door": "side", "rear_door": "side", "hood": "plan", "trunk": "plan"}
ONE_LINE_MM = 12.0  # Between two panels. With 3 mm for the gap, less than 9 mm of skin is left.
MIDDLE_EDGE_MM = 12.0  # Closer to the centre plane, a point seen from above lies on it.
NARROW_MM = 23.0  # With 3 mm for the gap, less than 20 mm of skin is left, which is listed.
REAR_BAR_MM = 120.0  # Along the car, below the rear window.
LEAST_BAR_MM = 40.0
BAR_MM = 250.0  # Of skin between trunk and tail opening. A wider one is a panel of its own.
NEIGHBOURS = 500.0  # Openings further apart need no check of the skin between them.
OPEN_SHARE = 0.25  # Of the area of hood or trunk. A smaller opening is a vent, not the bay.


def _within(ring: list[Flat], rear: float, front: float) -> list[Flat]:
    """The part of an outline seen from above that lies between two stations."""
    for limit, sign in ((rear, 1), (front, -1)):
        kept = []
        for a, b in zip(ring, [*ring[1:], *ring[:1]], strict=True):
            in_a, in_b = sign * (a[0] - limit) >= 0, sign * (b[0] - limit) >= 0
            if in_a:
                kept.append(a)
            if in_a != in_b:
                t = (limit - a[0]) / (b[0] - a[0])
                kept.append((limit, a[1] + (b[1] - a[1]) * t))
        ring = kept
    return ring


def _area(ring: list[Flat]) -> float:
    pairs = zip(ring, [*ring[1:], *ring[:1]], strict=True)
    return abs(math.fsum(a[0] * b[1] - b[0] * a[1] for a, b in pairs)) / 2


def closed_over(body: BodyShape, body_type: str) -> list[str]:
    """Hood and trunk that the body covers because no drawing shows them open."""
    regions = {"hood": (body.windshield[0][0], body.nose)}
    if body_type == "three_box" and body.backlight:
        regions["trunk"] = (body.tail, body.backlight[0][0])
    closed = []
    for name, (rear, front) in regions.items():
        middle = (rear + front) / 2
        open_area = 0.0
        for cut in body.cuts:
            if cut.view == "plan":
                open_area += _area(_within(cut.ring, rear, front))
        if open_area < OPEN_SHARE * (front - rear) * 2 * body.at("shoulder", middle)[0]:
            closed.append(name)
    return closed


def _close_set(traced: Traced, step: float) -> list[Flat]:
    """Places on the side outline with at most this distance between them."""
    line = []
    for run in traced.fine:
        for a, b in zip(run, run[1:], strict=False):
            count = max(1, math.ceil(math.dist(a, b) / step))
            line += [
                (a[0] + (b[0] - a[0]) * i / count, a[1] + (b[1] - a[1]) * i / count)
                for i in range(count)
            ]
    return line


def strips(body: BodyShape) -> dict[tuple[str, str], tuple[float, float]]:
    """Least skin between an opening from above and the next one in nose, tail or glass.

    Found for each pair: the length of skin that stays, and at which distance from the centre
    plane. 0 means that the two openings are one.
    """
    found = {}
    for pair, places in _strip_lengths(body).items():
        least = min(places)
        if least[0] < NEIGHBOURS:
            found[pair] = least
    return found


def _strip_lengths(body: BodyShape) -> dict[tuple[str, str], list[tuple[float, float]]]:
    """The skin between two openings, followed along the upper outline at several distances.

    For each pair: the least length of skin at each distance from the centre plane, and that.
    """
    traced, found = body.traced, {}
    if not any(c.view == "plan" for c in body.cuts):
        return found
    line = _close_set(traced, 5)
    lowest = min(range(len(line)), key=lambda i: line[i][1])
    line = line[lowest:] + line[:lowest]
    cuts = [c for c in body.cuts if c.view != "side"]
    for y in spread(0, 0.8 * traced.half, 40, 2, 40):
        last, length, before = None, 0.0, None
        for p in line:
            x, z = traced.moved(*p, y)
            here = [c for c in cuts if c.near((x, y, z), 0)]
            length += math.dist(before, (x, z)) if before else 0.0
            before = (x, z)
            for c in here:
                if last is not None and c is not last and "plan" in (c.view, last.view):
                    if c.view != last.view:
                        pair = (c, last) if c.view == "plan" else (last, c)
                        here_least = found.setdefault((pair[0].name, pair[1].name), {})
                        here_least[y] = min(length, here_least.get(y, math.inf))
                last, length = c, 0.0
    return {pair: [(v, y) for y, v in least.items()] for pair, least in found.items()}


def rims(body: BodyShape) -> dict[str, tuple[float, Flat]]:
    """Least material between an opening from above and the outside of the body, level by level.

    The edge itself is not counted: a straight cut through a steep skin always leaves it bevelled.
    """
    traced, found = body.traced, {}
    if traced is None:  # Only traced bodies have openings from above.
        return found
    for cut in body.cuts:
        if cut.view != "plan":
            continue
        for x, y in cut.ring:
            inside = min(max(x, traced.tail + 20), traced.nose - 20)
            high = traced.upper(inside, min(abs(y), traced.plan(inside))) - 2 * WALL
            for z in spread(max(cut.low, traced.floor_line), high, 40, 2, 40):
                if any(c is not cut and c.near((x, y, z), 1) for c in body.cuts):
                    continue  # Another opening meets this one here.
                left = _beside(traced, (x, y), z)
                if left < found.get(cut.name, (math.inf, (0.0, 0.0)))[0]:
                    found[cut.name] = (left, (x, y))
    return found


def ends_left(body: BodyShape) -> Flat:
    """How much the openings in nose and tail take off the length of the body at each end."""
    traced, taken = body.traced, []
    line = _close_set(traced, 1)
    for tip, sign in ((traced.nose, 1), (traced.tail, -1)):
        best = -math.inf
        for p in line:
            if abs(p[0] - tip) > 200:
                continue
            for y in spread(0, traced.half, 4, 2, 400):
                x, z = traced.moved(*p, y)
                if sign * x <= best and y:
                    break  # The ends fall back towards the sides.
                if y > traced.width(min(max(x, traced.tail + 5), traced.nose - 5), z):
                    break
                if sign * x > best and not any(c.near((x, y, z), 0) for c in body.cuts):
                    best = sign * x
        taken.append(max(sign * tip - best, 0.0) if math.isfinite(best) else 0.0)
    return taken[0], taken[1]


@dataclass(frozen=True)
class Spot:
    """A place on a traced outline and the direction in which it faces outward.

    With `along`, the outline of the whole body is compared, seen along that axis. Without it, the
    skin at that place. `why` says what stands in the way when it cannot be measured. `reduced`:
    an opening takes the outline itself away, and the place lies beside it, further in or lower.
    """

    at: Place
    out: Place
    along: str = ""
    why: str = ""
    reduced: bool = False
    part: str = ""  # The panel that closes the opening here, if the place lies on one.


def _gone(body: BodyShape, point: Place) -> str:
    """Whether an opening in nose or tail takes the outermost place away."""
    cuts = (c for c in body.cuts if c.view == "front" and not c.glass)
    return "opening" if any(c.near(point, CUT_EDGE) for c in cuts) else ""


def _open_above(body: BodyShape, x: float) -> bool:
    """Whether an opening drawn from above takes the skin on the centre plane away."""
    for cut in body.cuts:
        if cut.view == "plan" and cut.rear < x < cut.front:
            ends = [
                a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0])
                for a, b in zip(cut.ring, [*cut.ring[1:], cut.ring[0]], strict=True)
                if min(a[0], b[0]) <= x < max(a[0], b[0])
            ]
            if min(ends) < 1 and max(ends) > -1:
                return True
    return False


def _tip(traced: Traced, x: float) -> float:
    """Height at which nose or tail, whichever is nearer, reaches furthest."""
    sign = 1 if x > (traced.nose + traced.tail) / 2 else -1
    return max(traced.ring, key=lambda p: sign * p[0])[1]


def _outward(line: list[Flat], i: int, closed: bool) -> Flat:
    """Direction square to a line at one of its points, to the right of its course."""
    last = len(line) - 1
    a = line[i - 1] if closed or i else line[0]
    b = line[(i + 1) % len(line)] if closed or i < last else line[last]
    size = math.dist(a, b) or 1.0
    return (b[1] - a[1]) / size, (a[0] - b[0]) / size


def comparison(
    bp: Blueprint, body: BodyShape, blocked: Callable[[Place], str], arches: list[Flat]
) -> dict[str, dict[str, Spot]]:
    """Every place of the traced outlines that the built body must meet, as traced.

    blocked says what changes the skin at a place, if anything. arches are ranges along x.
    """
    traced = body.traced
    found: dict[str, dict[str, Spot]] = {"side": {}}
    glass = [g for g in (body.windshield, body.backlight) if g]
    lids = {f"opening-{s.name}" for s in body.seams if s.view == "plan" and s.sides == (0,)}
    for i, (x, z) in enumerate(traced.ring):
        nx, nz = _outward(traced.ring, i, True)
        if traced.under((x, z)):
            # The sides of the body end on this line, but not where a wheel arch cuts them.
            why = "wheel arch" if any(a < x < b for a, b in arches) else ""
            found["side"][str(i)] = Spot((x, 0.0, z), (nx, 0.0, nz), "y", why)
            continue
        y = 0.0
        if any(min(a[0], b[0]) - 30 < x < max(a[0], b[0]) + 30 for a, b in glass):
            # The window is open in the middle, so the pillar beside it is measured.
            y = body.at("roof_rail", x)[0] - BESIDE_MM
        elif (
            any(c.name in lids and c.rear < x < c.front for c in body.cuts) and z > traced.belt / 2
        ):
            # The closed hood or trunk lid has the drawn line itself. `build` looks at that part.
            found["side"][str(i)] = Spot((x, 0.0, z), (nx, 0.0, nz), "", "opening")
            continue
        elif bays := [c for c in body.cuts if c.view == "plan" and c.rear < x < c.front]:
            # The hood or trunk is open in the middle, so the skin beside the opening is measured.
            y = max(_reach(c.ring, x) for c in bays) + CUT_MARGIN + 5
            if z < traced.belt - 200 or y > body.at("roof_rail", x)[0] - 10:
                y = 0.0
        at = traced.moved(x, z, y)
        for _ in range(3):
            # A steep tail is narrower at this height than the edge of the roof is there.
            wide = traced.wanted(*at)
            if not y or y <= wide - BESIDE_MM / 2:
                break
            y = max(wide - BESIDE_MM, 0.0)
            at = traced.moved(x, z, y)
        place = (at[0], y, at[1])
        why = blocked(place) if y else _gone(body, place)
        if not y and nz > steps.HALF and _open_above(body, x):
            why = "opening"  # Its edge is lower than the line, and no skin is left beside it.
        found["side"][str(i)] = Spot(place, (nx, 0.0, nz), "" if y else "y", why, y > 0)
    doors = [
        (min(p[0] for p in c.ring) - CUT_EDGE, max(p[0] for p in c.ring) + CUT_EDGE)
        for c in body.cuts
        if c.view == "side"
    ]
    for line in bp.traced("silhouette", "plan").values():
        found["plan"], points = {}, list(line.points)
        for i, (x, y) in enumerate(points):
            nx, ny = _outward(points, i, False)
            out = (nx, ny, 0.0) if ny > 0 or ny == 0 and nx * (x - (points[-1][0])) > 0 else None
            out = out or (-nx, -ny, 0.0)
            inside = min(max(x, traced.tail + 20), traced.nose - 20)
            low, high = traced.bottom(inside) + 20, traced.left_points(inside)[8][1]
            heights = [traced.low + (traced.high - traced.low) * k / 60 for k in range(2, 60)]
            widths = {z: traced.wanted(inside, z) for z in heights if low < z < high}
            if not widths:
                continue
            widest = max(widths, key=widths.get)
            if not any(a < x < b for a, b in arches + doors):
                tip = widest if abs(ny) > abs(nx) else _tip(traced, x)
                found["plan"][str(i)] = Spot((x, y, widest), out, "z", _gone(body, (x, y, tip)))
                continue
            # Where an opening takes the widest place, the section gives the width beside it.
            places = [
                (x, y * w / widths[widest], z)
                for z, w in sorted(widths.items(), key=lambda item: -item[1])
                if w > 0.85 * widths[widest]
            ]
            free = next((p for p in places if not blocked(p)), None)
            why = "" if free else blocked(places[0])
            place = free or places[0]
            found["plan"][str(i)] = Spot(place, out, "", why, place[1] < y - 1)
    for name, line in bp.traced("section").items():
        drawn = section_line(line)
        x, shown = line.x, wall(drawn, line.x)
        narrow, highest = traced.plan(x) / shown.widest, max(z for _, z in drawn)
        roof = any(w.x == x for w in traced._kinds[0])
        # Evenly spread along the line, because few points may be traced, or many in one bend.
        size = sum(math.dist(a, b) for a, b in zip(drawn, drawn[1:], strict=False))
        points = _even(drawn, max(24, min(80, int(size / 30))))
        for i, (y, z) in enumerate(points):
            if z < traced.bottom(x) + 40:
                continue
            ny, nz = _outward(points, i, False)
            if z > shown.reach:
                # Hood and roof hang from the side outline, whatever height this view gives them.
                z += traced.top(x) - highest
            share = narrow
            if roof and narrow < 1.2:
                share += (1 - narrow) * _smooth((z - traced.belt) / PILLAR_BLEND)
            place = (x, y * share, z)
            above = z <= shown.reach and z > traced.upper(x, y * share) + 1
            why = "above the side outline" if above else blocked(place)
            found.setdefault(name, {})[str(i)] = Spot(place, (0.0, ny, nz), "", why)
    if between := _between_sections(traced, blocked):
        found[PLANNED] = between
    return found


def hollow_along(traced: Traced, first: float, last: float) -> Place:
    """How deep the planned side lies below a straight line along the car, and x and z of it.

    As build rule S10 looks at the built skin: a line is at most HOLLOW_OVER long, at one height,
    and both its ends lie on the side between `first` and `last`. The rounded edge of hood, glass
    and roof ends the side. Wheel arches and openings are not known here.
    """
    first, last = max(first, traced.tail + 20), min(last, traced.nose - 20)
    count = max(round((last - first) / 20), 1)
    xs = [first + (last - first) * i / count for i in range(count + 1)]
    deepest = (0.0, first, traced.low)
    for z in range(int(traced.low) + 60, int(traced.high), 20):
        run: list[Flat] = []
        for x in [*xs, None]:
            if x is not None and traced.bottom(x) + 40 < z < traced.top(x):
                y = traced.width(x, z)
                if z < traced.upper(x, y) - 10:
                    run.append((x, y))
                    continue
            for i, (x0, y0) in enumerate(run):
                for j in range(i + 2, len(run)):
                    x1, y1 = run[j]
                    if x1 - x0 > HOLLOW_OVER:
                        break
                    for at, y in run[i + 1 : j]:
                        depth = y0 + (y1 - y0) * (at - x0) / (x1 - x0) - y
                        deepest = max(deepest, (depth, at, float(z)))
            run = []
    return deepest


def _between_sections(traced: Traced, blocked: Callable[[Place], str]) -> dict[str, Spot]:
    """Places of the sides where no drawn section stands, as wide as the drawings together give.

    Only places are named that can be measured. Doors may leave few of them.
    """
    found = {}
    front_back, rear_back = traced.setbacks
    for a, b in zip(traced.xs, traced.xs[1:], strict=False):
        x = (a + b) / 2
        if not traced.tail + 20 < x < traced.nose - 20:
            continue
        for z in spread(traced.bottom(x) + 40, traced.top(x) - 40, 60, 2, 40):
            y = traced.wanted(x, z)
            slope = (traced.wanted(x, z + 5) - traced.wanted(x, z - 5)) / 10
            # Roof, nose and tail end the side where they lie further in.
            ends = traced.front(z) - front_back(y) - x, x - traced.rear(z) - rear_back(y)
            place = (x, y, z)
            if traced.upper(x, y) < z + 20 or min(ends) < 20 or blocked(place):
                continue
            size = math.hypot(1, slope)
            found[f"{x:.0f}/{z:.0f}"] = Spot(place, (0.0, 1 / size, -slope / size))
    return found


@dataclass(frozen=True)
class Seen:
    """One place of the front or rear outline, and what it is compared with.

    Across: the largest half width of the whole body at this height. Up: its highest place at this
    distance from the centre plane.
    """

    up: bool
    at: float  # The height, or the distance from the centre plane.
    drawn: float
    slant: float  # Turns the difference into the distance from the outline.
    cut: str  # Why the body may be smaller here, because an opening took its widest place.


def seen_from_ends(
    bp: Blueprint, body: BodyShape, blocked: Callable[[Place], str]
) -> dict[str, dict[str, Seen]]:
    """Places of the outlines from the front and the rear that the whole body must fill."""
    traced, found = body.traced, {}
    xs = [traced.tail + 25 + 50 * i for i in range(int((traced.nose - traced.tail) / 50))]
    for view in ("front", "rear"):
        for name, line in bp.traced("silhouette", view).items():
            drawn = section_line(line)
            shown = wall(drawn, 0.0)
            size = sum(math.dist(a, b) for a, b in zip(drawn, drawn[1:], strict=False))
            points = _even(drawn, max(24, min(80, int(size / 30))))
            found[name] = {}
            for i, (y, z) in enumerate(points):
                if z < traced.low + 40:
                    continue
                ny, nz = _outward(points, i, False)
                up = z > shown.reach
                if up:
                    level = max(traced.top(x) for x in xs) - 15
                    places = [(x, y, z) for x in xs if traced.top(x) > level]
                    seen = Seen(True, y, z, abs(nz), "")
                else:
                    y = shown.half(z)
                    places = [
                        (x, y, z) for x in xs if traced.top(x) > z and traced.wanted(x, z) > y - 3
                    ]
                    seen = Seen(False, z, y, abs(ny), "")
                whys = [blocked(p) for p in places]
                if whys and all(whys):
                    seen = replace(seen, cut=whys[0])
                found[name][str(i)] = seen
    return found


def _reach(ring: list[Flat], x: float) -> float:
    """Largest distance from the centre plane that an outline seen from above has at x."""
    return max(
        (
            abs(a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0]))
            for a, b in zip(ring, [*ring[1:], ring[0]], strict=True)
            if a[0] != b[0] and min(a[0], b[0]) <= x <= max(a[0], b[0])
        ),
        default=0.0,
    )


def in_opening(body: BodyShape, point: Place, margin: float = CUT_MARGIN) -> bool:
    return any(cut.near(point, margin) for cut in body.cuts)


def side_skin(body: BodyShape, x: float, z: float) -> float | None:
    """Half width of the outer skin at one place along the car and height; None above the car."""
    if body.traced is None:
        curve = section_curve(body, x)
        if z >= curve[-1][1]:
            return None
        return max(
            a[0] + (b[0] - a[0]) * (z - a[1]) / (b[1] - a[1])
            for a, b in zip(curve, curve[1:], strict=False)
            if a[1] != b[1] and min(a[1], b[1]) <= z <= max(a[1], b[1])
        )
    traced = body.traced
    if (x, z) in traced._sides:
        return traced._sides[x, z]
    if traced.top(x) <= z:
        return None
    inner, outer = 0.0, traced.width(x, z)
    if traced.upper(x, outer) < z:
        for _ in range(20):
            y = (inner + outer) / 2
            inner, outer = (y, outer) if traced.upper(x, y) > z else (inner, y)
    traced._sides[x, z] = outer
    return outer


def pillars(body: BodyShape) -> dict[str, tuple[float, float, Place | None]]:
    """Least material between a window at the front or rear and the next side opening.

    At each height the skin is followed from the centre of the glass round to the side. Found for
    each window: the length of skin that stays, the height, and the place where the glass ends
    there. Skin without an end counts as long as it was followed. A height of 0 means that the
    window was not met, so nothing was measured.
    """
    found = {}
    ends = {"windshield": (body.windshield, -1), "backlight": (body.backlight, 1)}
    sides = [c for c in body.cuts if c.view == "side"]
    for name, (glass, inward) in ends.items():
        if glass is None:
            continue
        (foot, low), (head, high) = glass
        middle = (foot + head) / 2
        cuts = [c for c in body.cuts if c.view in ("front", "plan") and c.rear < middle < c.front]
        for z in spread(low + 20, high - 20, 40, 2, 30) if cuts and sides else ():
            line = []
            for i in range(int((abs(head - foot) + PILLAR_REACH) / 4)):
                x = foot + inward * 4 * i
                if body.tail < x < body.nose and (y := side_skin(body, x, z)) is not None:
                    line.append((x, y, z))
            kept, length, glazed, start = [], 0.0, False, None
            for i, point in enumerate(line):
                if any(c.near(point, 0) for c in cuts):
                    glazed, length, start = True, 0.0, None
                elif any(c.near(point, 0) for c in sides):
                    if glazed:
                        kept.append(length)
                        start = start or point
                    break
                elif i:
                    length += math.dist(point, line[i - 1])
                    start = start or point
            if glazed and not kept:
                kept.append(length)
            if kept and kept[0] < found.get(name, (math.inf, 0.0))[0]:
                found[name] = (kept[0], z, start)
        if cuts and sides:
            found.setdefault(name, (0.0, 0.0, None))
    return found


def nearest(p: Flat, ring: list[Flat]) -> tuple[float, Flat]:
    """Distance to a closed line with straight pieces, and the place on it."""
    best = (math.inf, ring[0])
    for a, b in zip(ring, [*ring[1:], ring[0]], strict=True):
        dx, dy = b[0] - a[0], b[1] - a[1]
        size = dx * dx + dy * dy
        t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / size if size else 0.0
        t = min(max(t, 0.0), 1.0)
        at = (a[0] + t * dx, a[1] + t * dy)
        best = min(best, (math.dist(p, at), at))
    return best


def clearance(p: Flat, ring: list[Flat]) -> float:
    """Distance to a closed line, negative inside it."""
    inside = False
    for a, b in zip(ring, [*ring[1:], ring[0]], strict=True):
        if (a[1] > p[1]) != (b[1] > p[1]):
            inside ^= p[0] < a[0] + (b[0] - a[0]) * (p[1] - a[1]) / (b[1] - a[1])
    away = nearest(p, ring)[0]
    return -away if inside else away


def apart(first: list[Flat], second: list[Flat]) -> float:
    """Least distance between two closed lines with straight pieces; 0 where they meet."""

    def turn(a: Flat, b: Flat, c: Flat) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    pieces = [list(zip(r, [*r[1:], r[0]], strict=True)) for r in (first, second)]
    for a, b in pieces[0]:
        for c, d in pieces[1]:
            if turn(a, b, c) * turn(a, b, d) < 0 and turn(c, d, a) * turn(c, d, b) < 0:
                return 0.0
    least = [clearance(p, second) for p in first] + [clearance(p, first) for p in second]
    return max(min(least), 0.0)
