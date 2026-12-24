"""Takes the depth out of heights in a side drawing that looks slightly down or up.

In such a drawing whatever lies nearer to the viewer shows lower when it looks down. So the top line
is that of the far side and shows too high, and the bottom line is that of the near side and shows
too low, by the tangent of the tilt times the distance from the centre plane. The body is alike on
both sides, so its outline changes in the same way whether the view looks down or up.

How far out each line lies depends on the body, and the body on the lines. So the body is planned,
the drawing is corrected by it, and that is repeated until nothing moves any more.
"""

import math
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field, replace
from functools import partial

from .blueprint import Blueprint, Outline, Tilt
from .curves import corners, fair, interpolate
from .fit import WRITTEN, fitted
from .outlines import FLAT, Traced

CERTAIN = 3.0  # Standard deviations from zero before heights are corrected, as in ves.depth.
LEAST_MM = 5.0  # Over the whole width. Below it a tilt is left alone.
UNSURE_MM = 10.0  # A height that can be further off is worth a look.
PASSES = 8
HALVINGS = 3  # Ways back to the last lines that gave a body.
SMOOTH_MM = 3.0  # The corrected line may move this far to lose small waves.
SETTLED_MM = 1.0  # Each pass leaves about a tenth of what the one before moved.
# The tilt makes the rising underside look steeper. While the drawing is corrected, the underside
# may rise by this much more. With as much less it ends elsewhere, and what that changes is unsure.
STEEPER = 0.15
# Slope and height up to which the lower edge counts as underside, from the least to the most.
READINGS = ((0.05, 1.0), (FLAT - STEEPER, 1.0), (FLAT + STEEPER, 1.0), (1.2, 2.0))
BESIDE_MM = 100.0  # The bend that a wrong end gives the smooth line reaches this much further.
ACROSS = 16  # Places across half the body that are looked at.
DOWN = (0.0, 0.01, 0.03, 0.07, 0.15, 0.3)  # Shares of the height, from its ends inward.
END_MM = 400.0  # Of nose and tail, where stations lie closer together.


@dataclass
class Straightened:
    """What became of the tilt of one side outline."""

    outline: str
    degrees: float
    error_degrees: float
    corrected: bool
    unsure_mm: float  # How far a height at the side of the body can still be off.
    top_mm: float = 0.0  # Largest movements, in millimetres of the drawing.
    bottom_mm: float = 0.0
    moved: dict[str, float] = field(default_factory=dict)  # Other lines of the side view.
    smoothed_mm: float = 0.0  # How far the corrected silhouette moved to lose its small waves.
    unsettled_mm: float = 0.0  # What the last pass still moved, or could not move any more.
    stopped: bool = False  # The full correction gives no body, so an earlier pass is used.
    alone: list[str] = field(default_factory=list)  # Side lines without a tilt of their own.
    alone_mm: float = 0.0  # How far those can be off.
    # Along the bottom line, in the project frame: rear end, front end, largest error left.
    stretches: list[tuple[float, float, float]] = field(default_factory=list)


def _slope(tilt: Tilt) -> float:
    return math.tan(math.radians(tilt.degrees))


def _certain(tilt: Tilt, half: float) -> bool:
    return (
        abs(tilt.degrees) > CERTAIN * tilt.error_degrees and 2 * half * abs(_slope(tilt)) > LEAST_MM
    )


def _reach(traced: Traced, x: float) -> float:
    """How far out the body still is at a station: nose and tail fall back towards the sides."""
    room = traced.nose - x, x - traced.tail
    low, high = 0.0, traced.half
    if all(back(high) <= r for back, r in zip(traced.setbacks, room, strict=True)):
        return high
    for _ in range(30):
        y = (low + high) / 2
        if all(back(y) <= r for back, r in zip(traced.setbacks, room, strict=True)):
            low = y
        else:
            high = y
    return low


class _Beyond:
    """How far above its top line and below its bottom line a tilted view shows the body."""

    def __init__(self, traced: Traced, slope: float):
        self.traced, slope = traced, abs(slope)
        length = traced.nose - traced.tail - 1
        ends = [END_MM * (i / 30) ** 1.5 for i in range(30)]
        stations = [*ends, *(length - e for e in ends)]
        stations += [END_MM + 30 * i for i in range(int((length - 2 * END_MM) / 30) + 1)]
        self.xs = sorted(traced.tail + 0.5 + e for e in stations)
        self.above, self.below = [0.0] * len(self.xs), [0.0] * len(self.xs)
        line = [p for run in traced.fine for p in run]
        for i in range(1, ACROSS + 1):
            y = traced.half * i / ACROSS
            for k, low, high in self._cut([traced.moved(x, z, y) for x, z in line]):
                x = self.xs[k]
                for share in DOWN:
                    d = share * (high - low)
                    up = high - d + slope * min(y, self._width(x, high - d)) - traced.top(x)
                    down = traced.bottom(x) - low - d + slope * min(y, self._width(x, low + d))
                    self.above[k] = max(self.above[k], up)
                    self.below[k] = max(self.below[k], down)

    def _width(self, x: float, z: float) -> float:
        # Every new height costs a spline along the car, and the width hardly changes in 5 mm.
        return self.traced.width(x, 5 * round(z / 5))

    def _cut(self, line: list) -> list[tuple[int, float, float]]:
        """Lowest and highest place of a closed line at each station that it reaches."""
        found: dict[int, tuple[float, float]] = {}
        for a, b in zip(line, line[1:] + line[:1], strict=True):
            (x0, z0), (x1, z1) = sorted((a, b))
            for k in range(bisect_left(self.xs, x0), bisect_right(self.xs, x1)):
                z = z0 if x0 == x1 else z0 + (z1 - z0) * (self.xs[k] - x0) / (x1 - x0)
                low, high = found.get(k, (z, z))
                found[k] = min(low, z), max(high, z)
        return [(k, *ends) for k, ends in found.items()]

    def shift(self, x: float, z: float) -> float:
        """What to add to the height of a point on the side outline."""
        x = min(max(x, self.xs[0]), self.xs[-1])
        low, top = self.traced.bottom(x), self.traced.top(x)
        share = min(max((z - low) / (top - low), 0.0), 1.0) if top - low > 1 else 0.5
        above, below = (interpolate(self.xs, d, x) for d in (self.above, self.below))
        return below * (1 - share) - above * share


def _stretches(traced: Traced, slope: float) -> list[tuple[float, float, float]]:
    """Where the underside can be read in several ways, from rear to front, and by how much.

    A tilted view does not show where the flat underside ends: where the lower edge first rises, or
    only where it is steep. Between those two places nobody knows it, also where readings cross.
    """
    reads = [
        _Beyond(replace(traced, flat=flat, rises=rises, _levels={}), slope)
        for flat, rises in READINGS
    ]
    ends = [[end[0] for end, _ in b.traced._underside] for b in reads]
    between = [(min(place), max(place)) for place in zip(*ends, strict=True)]
    found, run = [], []
    for x, *all_below in zip(reads[0].xs, *(b.below for b in reads), strict=True):
        off = max(all_below) - min(all_below)
        if off > UNSURE_MM / 2 or any(rear <= x <= front for rear, front in between):
            run.append((x, off))
        elif run:
            found.append(run)
            run = []
    found = [
        (r[0][0] - BESIDE_MM, r[-1][0] + BESIDE_MM, max(off for _, off in r))
        for r in [*found, run]
        if r
    ]
    return [r for r in found if r[2] > UNSURE_MM]


def _seen(bp: Blueprint, trace):
    """The body from these lines, or None where they give none."""
    try:
        return trace(fitted(bp)[0])
    except (ValueError, ArithmeticError):
        return None


def _apart(new: list, old: list) -> float:
    """How far a line moved square to itself; along a steep end a height may move freely."""
    most = 0.0
    for i, (a, b) in enumerate(zip(new, old, strict=True)):
        before, after = new[max(i - 1, 0)], new[min(i + 1, len(new) - 1)]
        size = math.dist(before, after)
        share = abs(after[0] - before[0]) / size if size else 1.0
        most = max(most, abs(a[1] - b[1]) * share)
    return most


def _between(one: Blueprint, two: Blueprint) -> Blueprint:
    """Lines halfway between two corrections of the same drawing."""
    lines = {}
    for name, a in one.outlines.items():
        pairs = zip(a.points, two.outlines[name].points, strict=True)
        points = [(p[0], (p[1] + q[1]) / 2) for p, q in pairs]
        lines[name] = a.model_copy(update={"points": points}) if a != two.outlines[name] else a
    points = {
        n: p if p.z == two.points[n].z else p.model_copy(update={"z": (p.z + two.points[n].z) / 2})
        for n, p in one.points.items()
    }
    return one.model_copy(update={"outlines": lines, "points": points})


def _calm(moves: list[float], before: dict) -> list[float]:
    """The next correction; where the last one is about to be taken back, half of it."""
    last, change = before.get("moves"), before.get("change")
    if last is not None:
        steps = [m - v for m, v in zip(moves, last, strict=True)]
        if change is not None:
            steps = [s / 2 if s * c < 0 else s for s, c in zip(steps, change, strict=True)]
        moves = [v + s for v, s in zip(last, steps, strict=True)]
        before["change"] = steps
    before["moves"] = moves
    return moves


def _alone(bp: Blueprint, corrected: set[str]) -> list[str]:
    """Side lines of unknown tilt that stay as drawn beside others that are corrected."""
    used = [
        n
        for n, o in bp.outlines.items()
        if o.view == "side" and o.use in ("silhouette", "opening") and o.tilt is None
    ]
    return sorted(used) if corrected else []


def _skin_shift(traced: Traced, slope: float, x: float, z: float) -> float:
    """What to add to the height of a point on the side of the body toward the viewer."""
    x = min(max(x, traced.tail + 0.5), traced.nose - 0.5)
    z = min(max(z, traced.bottom(x)), traced.top(x))
    return slope * min(traced.width(x, z), _reach(traced, x))


def _faired(drawn: Outline, points: list) -> list:
    """The corrected silhouette, smooth between the corners that it has in the drawing."""
    ring, first = [tuple(p) for p in points], list(drawn.points)
    marks = drawn.corners if drawn.corners is not None else corners(first, closed=True)
    again = len(first) - 1 if first[0] == first[-1] else len(first)  # Repeats its first point.
    marks = sorted({i % again for i in marks}) or [0]
    for a, b in zip(marks, [*marks[1:], marks[0] + again], strict=True):
        run = [i % again for i in range(a, b + 1)]
        for i, p in zip(run, fair([ring[i] for i in run], SMOOTH_MM), strict=True):
            ring[i] = p
    return ring if again == len(ring) else [*ring[:-1], ring[0]]


def _heights(line: Outline) -> tuple[float, float]:
    return min(p[1] for p in line.points), max(p[1] for p in line.points)


def straightened(bp: Blueprint, trace) -> tuple[Blueprint, Straightened | None]:
    """The blueprint with the lines of its side view as seen from exactly beside the vehicle.

    `trace` gives the body of a fitted blueprint and that blueprint in the project frame, or None if
    there is no body.
    """
    sides = bp.traced("silhouette", "side")
    name, line = next(iter(sides.items()), (None, None))
    tilts = {n: o.tilt for n, o in bp.outlines.items() if o.view == "side" and o.tilt is not None}
    if line is None or not tilts:
        return bp, None
    found, result, beyond, before = bp, None, None, {}
    good = None  # The last lines that give a body, with that body.
    for _ in range(PASSES):
        wanted, seen = found, _seen(found, trace)
        for _ in range(HALVINGS if good else 0):
            if seen is not None:
                break
            found = _between(good[0], found)
            seen = _seen(found, trace)
        if seen is None:
            found = wanted
            break
        traced, placed = seen
        good = found, traced
        if result is None:
            own = tilts.get(name)
            corrected = {n for n, t in tilts.items() if _certain(t, traced.half)}
            errors = [t.error_degrees for t in tilts.values()]
            # A tilt that is not corrected can be off by all of it.
            errors += [abs(t.degrees) for n, t in tilts.items() if n not in corrected]
            result = Straightened(
                name,
                own.degrees if own else 0.0,
                own.error_degrees if own else 0.0,
                name in corrected,
                math.tan(math.radians(max(errors))) * traced.half,
                alone=_alone(bp, corrected),
                alone_mm=traced.half * max((abs(_slope(tilts[n])) for n in corrected), default=0),
            )
            if not corrected:
                return bp, result
        low, high = _heights(placed.outlines[name])
        drawn_low, drawn_high = _heights(found.outlines[name])
        scale = (high - low) / (drawn_high - drawn_low)
        reading = replace(traced, flat=FLAT + STEEPER, _levels={})
        beyond = _Beyond(reading, _slope(tilts[name])) if name in corrected else None
        lines, points, most = dict(bp.outlines), dict(bp.points), 0.0
        for n in corrected:
            slope, first = _slope(tilts[n]), bp.outlines[n]
            shift = beyond.shift if n == name else partial(_skin_shift, traced, slope)
            moves = [shift(x, z) / scale for x, z in placed.outlines[n].points]
            if n == name:
                moves = _calm(moves, before)
            new = [(x, z + d) for (x, z), d in zip(first.points, moves, strict=True)]
            if n == name:
                faired = _faired(first, new)
                result.smoothed_mm = max(map(math.dist, new, faired))
                new = faired
            most = max(most, _apart(new, found.outlines[n].points))
            lines[n] = first.model_copy(update={"points": new})
            if n == name:
                result.top_mm, result.bottom_mm = -min(0.0, *moves), max(0.0, *moves)
            else:
                result.moved[n] = max(moves, key=abs)
        if name in corrected:
            for n, p in bp.points.items():
                at = placed.points[n]
                if p.basis not in WRITTEN and None not in (at.x, at.z):  # Read from the side view.
                    d = beyond.shift(at.x, at.z) / scale
                    points[n] = p.model_copy(update={"z": p.z + d})
        found = bp.model_copy(update={"outlines": lines, "points": points})
        result.unsettled_mm = most
        if most < SETTLED_MM:
            break
    if good is None:
        return bp, None
    if (last := _seen(found, trace)) is not None:
        good = found, last[0]
    else:
        # The last correction gives no body, so the one before it stays, and what is missing of
        # it stays in the heights.
        result.stopped = True
        lines = found.outlines[name].points, good[0].outlines[name].points
        result.unsettled_mm = _apart(*lines)
        for n in corrected:
            pairs = zip(good[0].outlines[n].points, bp.outlines[n].points, strict=True)
            moves = [a[1] - b[1] for a, b in pairs]
            if n == name:
                result.top_mm, result.bottom_mm = -min(0.0, *moves), max(0.0, *moves)
            else:
                result.moved[n] = max(moves, key=abs)
    found, traced = good
    if name in corrected:
        result.stretches = _stretches(traced, _slope(tilts[name]))
    return found, result
