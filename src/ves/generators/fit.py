"""Moves traced outlines so that the vehicle meets its written sizes.

Written sizes stand above drawings. The wheels stay where the wheelbase puts them: nose and tail are
stretched or shortened outside the axles, heights between the ground clearance and the roof, widths
from the centre plane. Every movement is reported; nothing is stretched silently.

Coordinates are those of the blueprint, with the origin below the front axle.
"""

from bisect import bisect_right
from collections.abc import Callable
from dataclasses import dataclass

from .blueprint import SUM_TOLERANCE_MM, Blueprint, Outline
from .curves import built_line, interpolate
from .outlines import plan_line, section_line, side_runs

Flat = tuple[float, float]
Map = Callable[[float], float]
WRITTEN = ("stated", "proposed")  # The others were read from a drawing themselves.
FRONT = "front_view"  # Stands in place of a written size.
BESIDE = "width at "  # A place on the plan outline, followed by the name of a section.
LEAST_MOVE_MM = 0.05
PASSES = 5


@dataclass(frozen=True)
class Moved:
    """How far one end of an outline was moved to meet a written size."""

    outline: str
    view: str
    size: str  # The written size that asked for it.
    place: str
    drawn_mm: float
    used_mm: float
    scale: float  # Of the stretch between the fixed place and this one.
    asked_mm: float | None = None  # What the section shows, if the vehicle is not that wide.


def _written(bp: Blueprint, name: str) -> float | None:
    found = bp.dimensions.get(name)
    return found.value if found is not None and found.basis in WRITTEN else None


def _ends(bp: Blueprint, nose: float, tail: float) -> tuple[float, float] | None:
    """Where nose and tail must lie. Length and wheelbase stand; the overhangs share the rest."""
    wheelbase, length = bp.size("wheelbase"), _written(bp, "length")
    if wheelbase is None:
        return None
    front, rear = _written(bp, "front_overhang"), _written(bp, "rear_overhang")
    drawn = nose, -wheelbase - tail
    if min(drawn) <= 0:
        return None  # The outline does not reach past both axles, so it has no overhangs to fit.
    if length is not None:
        both = length - wheelbase
        if both <= 0:
            return None
        if None in (front, rear) or abs(front + rear - both) > SUM_TOLERANCE_MM:
            front, rear = drawn
        share = front / (front + rear)
        front, rear = both * share, both * (1 - share)
    front, rear = (d if w is None else w for w, d in zip((front, rear), drawn, strict=True))
    return front, -wheelbase - rear


def _along(wheelbase: float, drawn: Flat, wanted: Flat) -> Map:
    """Along the vehicle: unchanged between the axles, stretched evenly ahead and behind."""
    ahead = wanted[0] / drawn[0]
    behind = (wanted[1] + wheelbase) / (drawn[1] + wheelbase)

    def move(x: float) -> float:
        if x > 0:
            return x * ahead
        return -wheelbase + (x + wheelbase) * behind if x < -wheelbase else x

    return move


def _upward(drawn: Flat, wanted: Flat) -> Map:
    scale = (wanted[1] - wanted[0]) / (drawn[1] - drawn[0])
    return lambda z: wanted[0] + (z - drawn[0]) * scale


def _range(values) -> Flat:
    values = list(values)
    return min(values), max(values)


def fitted(bp: Blueprint) -> tuple[Blueprint, list[Moved]]:
    """The blueprint with its outlines moved to the written sizes, and what was moved.

    Through a few points far apart the smooth line changes a little when they move. So the result is
    measured and moved again; the first movement tells how far the drawing was off.
    """
    found, moved = _once(bp)
    for _ in range(PASSES):
        found, more = _once(found)
        if not more:
            break
    found, wider = _to_sections(found)
    return found, moved + wider


def _to_sections(bp: Blueprint) -> tuple[Blueprint, list[Moved]]:
    """The plan outline with the widths that the sections show, because the front view counts.

    Between two sections the correction blends over, and it ends at nose and tail. A section that
    nobody drew changes nothing, and the full width of the vehicle stays.
    """
    plans = bp.traced("silhouette", "plan")
    sections = {n: o for n, o in bp.traced("section").items() if o.basis != "proposed"}
    if len(plans) != 1 or not sections:
        return bp, []
    ((name, plan),) = plans.items()
    line = sorted(plan_line(plan))
    xs, ys = [p[0] for p in line], [p[1] for p in line]
    most = max(ys)
    drawn = {}
    for section, o in sections.items():
        asked = max(y for y, _ in section_line(o))
        if xs[0] < o.x < xs[-1] and asked > drawn.get(o.x, (0.0,) * 4)[3]:
            drawn[o.x] = min(asked, most), interpolate(xs, ys, o.x), section, asked
    if all(abs(asked - given) <= SUM_TOLERANCE_MM / 2 for _, given, _, asked in drawn.values()):
        return bp, []
    stations = sorted(drawn)
    away = {x: 0.0 for x in stations}
    for _ in range(PASSES):  # The smooth line through few points moves a little less than they do.
        line = sorted(plan_line(plan))
        xs, ys = [p[0] for p in line], [p[1] for p in line]
        away = {x: away[x] + drawn[x][0] - interpolate(xs, ys, x) for x in stations}
        knots = [xs[0], *stations, xs[-1]]
        off = [0.0, *away.values(), 0.0]

        def wider(p: Flat, knots=knots, off=off) -> Flat:
            i = min(max(bisect_right(knots, p[0]) - 1, 0), len(knots) - 2)
            t = min(max((p[0] - knots[i]) / (knots[i + 1] - knots[i]), 0.0), 1.0)
            t = t * t * (3 - 2 * t)
            return p[0], min(max(p[1] + off[i] * (1 - t) + off[i + 1] * t, 0.0), most)

        first = bp.outlines[name]
        plan = first.model_copy(update={"points": [wider(p) for p in first.points]})
    moved = [
        Moved(
            name,
            "plan",
            FRONT,
            f"{BESIDE}{at}",
            round(given, 2),
            round(own, 2),
            1.0,
            round(asked, 2) if asked > most + LEAST_MOVE_MM else None,
        )
        for own, given, at, asked in drawn.values()
        if abs(asked - given) > LEAST_MOVE_MM
    ]
    return bp.model_copy(update={"outlines": {**bp.outlines, name: plan}}), moved


def _once(bp: Blueprint) -> tuple[Blueprint, list[Moved]]:
    moved: list[Moved] = []
    maps: dict[str, tuple[Map, Map]] = {}

    def note(name, view, size, place, drawn, used, fixed):
        if abs(used - drawn) > LEAST_MOVE_MM:
            # A line that already lies on the fixed place is moved, not stretched.
            scale = (used - fixed) / (drawn - fixed) if drawn != fixed else 1.0
            values = round(drawn, 2), round(used, 2), round(scale, 5)
            moved.append(Moved(name, view, size, place, *values))

    def stay(value: float) -> float:
        return value

    # Without written heights the front view gives them. At the side depth can show as height.
    front = [p[1] for o in bp.traced("silhouette", "front").values() for p in section_line(o)]
    ends = None
    along_written = any(_written(bp, n) for n in ("length", "front_overhang", "rear_overhang"))
    for view in ("side", "plan"):
        for name, line in bp.traced("silhouette", view).items():
            # The smooth line bulges a little past the points of a rounded end.
            points = (
                [p for run in side_runs(line).runs for p in built_line(run)]
                if view == "side"
                else plan_line(line)
            )
            tail, nose = _range(p[0] for p in points)
            low, high = _range(p[1] for p in points)
            along = across = stay
            # Nose and tail are one place in both views. The side view shows them best.
            if ends is None or not along_written:
                ends = _ends(bp, nose, tail)
            if ends is not None and nose > 0 > tail + bp.size("wheelbase"):
                along = _along(bp.size("wheelbase"), (nose, tail), ends)
                size = "length" if _written(bp, "length") else "overhangs"
                note(name, view, size, "nose", nose, ends[0], 0.0)
                note(name, view, size, "tail", tail, ends[1], -bp.size("wheelbase"))
            if view == "side":
                floor, roof = _written(bp, "ground_clearance"), _written(bp, "height")
                sizes = "ground_clearance", "height"
                if front:
                    sizes = [n if v else FRONT for n, v in zip(sizes, (floor, roof), strict=True)]
                    roof = roof or max(front)
                    if min(front) > low / 2:  # Otherwise it is drawn down to the ground.
                        floor = floor or min(front)
                floor, roof = floor or low, roof or high
                if roof > floor:
                    across = _upward((low, high), (floor, roof))
                    note(name, view, sizes[0], "underside", low, floor, 0.0)
                    note(name, view, sizes[1], "roof", high, roof, floor)
            elif width := _written(bp, "body_width"):
                across = _upward((0.0, high), (0.0, width / 2))
                note(name, view, "body_width", "widest place", high, width / 2, 0.0)
            maps[view] = along, across
    for view in ("front", "rear"):
        for name, line in bp.traced("silhouette", view).items():
            points = section_line(line)
            wide = max(y for y, _ in points)
            low, high = _range(z for _, z in points)
            aside = upward = stay
            if width := _written(bp, "body_width"):
                aside = _upward((0.0, wide), (0.0, width / 2))
                note(name, view, "body_width", "widest place", wide, width / 2, 0.0)
            floor = _written(bp, "ground_clearance") or low
            roof = _written(bp, "height") or high
            if low < floor / 2:
                # Drawn down to the ground, with its wheels. The ground stays where it is.
                floor = low
            if roof > floor:
                upward = _upward((low, high), (floor, roof))
                note(name, view, "ground_clearance", "underside", low, floor, 0.0)
                note(name, view, "height", "roof", high, roof, floor)
            maps[view] = aside, upward
    if not moved:
        return bp, []

    def line(o: Outline) -> Outline:
        if o.view in maps and o.use != "section":
            along, across = maps[o.view]
            return o.model_copy(update={"points": [(along(a), across(b)) for a, b in o.points]})
        # Front and rear views show no length; only the station moves.
        x = o.x if o.x is None or "side" not in maps else maps["side"][0](o.x)
        return o.model_copy(update={"x": x})

    def point(p):
        # A place that was read from the side view moves with it. A written one stays.
        if p.basis in WRITTEN or "side" not in maps:
            return p
        along, up = maps["side"]
        change = {"x": p.x if p.x is None else along(p.x), "z": p.z if p.z is None else up(p.z)}
        return p.model_copy(update=change)

    change = {
        "outlines": {name: line(o) for name, o in bp.outlines.items()},
        "points": {name: point(p) for name, p in bp.points.items()},
    }
    return bp.model_copy(update=change), moved
